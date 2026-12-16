"""Wake word detection on transcribed text: is this utterance addressed to the assistant?"""
from __future__ import annotations

import difflib
import re

_GREETINGS = {"hey", "hi", "hello", "ok", "okay", "yo", "oh", "so", "and", "um", "uh", "well", "alright"}
_STOP_COMMANDS = {"stop", "cancel", "never mind", "nevermind", "be quiet", "quiet", "shut up", "stop talking",
                  "that's enough", "thats enough", "stop it"}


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


def is_stop(command: str) -> bool:
    return re.sub(r"[^a-z' ]", "", command.lower()).strip() in _STOP_COMMANDS
