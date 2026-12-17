"""Wake word detection on transcribed text: is this utterance addressed to the assistant?"""
from __future__ import annotations

import difflib
import re

_GREETINGS = {"hey", "hi", "hello", "ok", "okay", "yo", "oh", "so", "and", "um", "uh", "well", "alright"}
_STOP_COMMANDS = {"stop", "cancel", "never mind", "nevermind", "be quiet", "quiet", "shut up", "stop talking",
                  "that's enough", "thats enough", "stop it", "wait", "hold on", "wait stop", "stop stop", "pause"}


def _clean(word: str) -> str:
    return re.sub(r"[^a-z0-9']", "", word.lower())


def _sounds_like(word: str, wake: str) -> bool:
    word = word.removesuffix("'s")
    if word == wake:
        return True
    # Speech recognition misspells names ("Winstin", "Wynston"); accept near misses of similar length.
    return (abs(len(word) - len(wake)) <= 2 and word[:1] == wake[:1]
            and difflib.SequenceMatcher(None, word, wake).ratio() >= 0.8)


def extract_command(text: str, wake_word: str) -> str | None:
    """If the utterance starts by addressing the assistant, return what follows the name
    ('' when only the name was said). Otherwise None.

    "Hey Winston, open my calendar" -> "open my calendar"
    "Winston?"                      -> ""
    "I saw Winston yesterday"       -> None   (name is not at the start)
    """
    wake = _clean(wake_word)
    words = text.split()
    for index, raw in enumerate(words[:3]):  # allow up to two lead-in words: "okay, hey Winston"
        word = _clean(raw)
        if _sounds_like(word, wake):
            return " ".join(words[index + 1:]).strip(" ,.!?-:;")
        if word not in _GREETINGS:
            return None
    return None


_YES = {"yes", "yeah", "yep", "yes please", "allow", "allow it", "go ahead", "do it", "sure", "okay", "ok", "approve"}
_NO = {"no", "nope", "no thanks", "deny", "deny it", "don't", "dont", "do not", "cancel", "stop", "never mind", "nevermind"}


def yes_or_no(text: str) -> str | None:
    """'yes' / 'no' when the whole utterance is a clear answer, else None. Deliberately strict:
    a spoken approval should never be read into a longer sentence."""
    said = re.sub(r"[^a-z' ]", "", text.lower()).strip()
    return "yes" if said in _YES else "no" if said in _NO else None


_GOODBYES = {"goodbye", "bye", "bye bye", "that's all", "thats all", "that's it", "thats it", "that is all",
             "thanks that's all", "thank you that's all", "go to sleep", "stop listening", "we're done", "were done",
             "i'm done", "im done", "thanks", "thank you", "thanks winston", "thank you winston", "goodnight", "good night"}

# Words nobody ends a finished request on: the speaker has paused mid-thought. Kept short on purpose:
# many words that look unfinished end real requests ("the page I'm on", "turn it up", "thank you"), and
# Claude judges the rest itself (it replies "(wait)").
_TRAILING = {"uh", "um", "er", "erm", "hmm", "and", "but", "or", "because", "the", "a", "an", "my", "your"}


def is_goodbye(command: str) -> bool:
    """The user is ending the conversation; go back to waiting for the wake word."""
    return re.sub(r"[^a-z' ]", "", command.lower()).strip() in _GOODBYES


def trails_off(text: str) -> bool:
    """True when the utterance looks unfinished ("could you open, uh"), so more is probably coming."""
    stripped = text.strip()
    if not stripped:
        return False
    if stripped.endswith(("...", "\u2026", ",", "-")):
        return True
    words = stripped.split()
    return _clean(words[-1]) in _TRAILING


# Said over Winston while she talks, these mean "got it, you can stop", not a new request.
_ACKS = {"okay", "ok", "okay okay", "ok ok", "yeah", "yeah yeah", "yep", "yes", "got it", "i got it", "alright",
         "all right", "right", "sure", "cool", "fine", "mm hmm", "mhm", "mmhmm", "uh huh", "i know", "okay thanks",
         "ok thanks", "okay got it", "yeah got it", "understood", "perfect", "great", "nice", "good"}


def is_ack(command: str) -> bool:
    return " ".join(re.sub(r"[^a-z' ]", " ", command.lower()).split()) in _ACKS


def is_stop(command: str) -> bool:
    said = re.sub(r"[^a-z' ]", "", command.lower()).strip()
    if said in _STOP_COMMANDS:
        return True
    words = said.split()
    return len(words) >= 2 and set(words) <= {"no", "stop", "wait"}  # "no no no", "stop stop", "wait no"


_WINDOW_VERB = r"(open|show|pull up|bring up|launch|display|see)"
_WINDOW_NOUN = r"(settings|window|app|ui|interface|dashboard|usage|menu|control panel|home ?page|screen)"


def wants_window(command: str, name: str = "Winston") -> bool:
    """True for a short request to see Winston's own window: "open your settings",
    "show me the Winston app", "pull up my usage". Not "open Windows settings"."""
    text = re.sub(r"[^a-z' ]", " ", command.lower())
    if len(text.split()) > 12 or not re.search(rf"\b{_WINDOW_VERB}\b", text):
        return False
    own = rf"(your|yourself|{re.escape(name.lower())}(?:'s)?)"
    if re.search(rf"\b{own}\b.*\b{_WINDOW_NOUN}\b", text):
        return True
    return bool(re.search(r"\b(my|the) usage\b", text))
