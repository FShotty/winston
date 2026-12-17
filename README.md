<p align="center"><img src="docs/logo.png" width="96" alt="Winston logo: a gold bow tie"></p>

# Winston

A hands-off voice assistant for Windows and Mac, powered by Claude. Say "Hey Winston, open my Google
Calendar" and it answers out loud, opens apps and websites, drives the mouse and keyboard, and
builds things for you. Speech recognition and speech output run entirely on your computer.

![The Winston window: status, today's usage and the conversation so far](docs/home.png)

![Choosing the Claude model and thinking effort](docs/settings.png)

The figures and conversation in the screenshots are sample data.

## Status

| Piece | State |
|---|---|
| Hold-to-talk dictation into any app | Built; speech round trip tested |
| Read selected text aloud | Built |
| "Hey Winston" wake word | Built; tested with synthesized speech, not a real microphone |
| Claude conversation and computer control | Built; tested offline against a simulated API, not yet against the real one |
| Mac version | The offline checks and an interface smoke test (status pill, window, menu bar icon) pass on GitHub's macOS test machines. Nobody has used it on a real Mac yet, so the microphone, voice, hotkeys and screen control there are unproven |

## Setup on Windows

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
```

Open `.env` and paste your Claude API key ([create one here](https://platform.claude.com/keys/api-keys)).
API usage is billed to your Claude Console account, separately from a claude.ai subscription.

```powershell
.\run.bat
```

The first run downloads the speech models (about 800 MB) into `models/`.

## Setup on a Mac

You need Python 3.10 to 3.13 with tkinter. The installer from
[python.org](https://www.python.org/downloads/) includes it; with Homebrew use
`brew install python@3.12 python-tk@3.12`. Then, in Terminal, from this folder:

```bash
./setup.sh
```

Open `.env` and paste your Claude API key, as above. Then:

```bash
./run.sh
```

macOS will not let a program listen, watch the screen or press keys until you allow it. The
permission goes to the app you start Winston from, which is Terminal. The first time, macOS
asks for some of these; add the rest by hand in System Settings, Privacy & Security:

| Permission | What needs it |
|---|---|
| Microphone | Hearing you |
| Accessibility | Moving the mouse, typing, and the hotkeys |
| Input Monitoring | The hotkeys and Esc |
| Screen Recording | Letting Claude see the screen (without it, screenshots show only the wallpaper) |

Quit and reopen Terminal after changing them, then run `./run.sh` again.

What is different on a Mac:

- Winston's icon sits in the menu bar at the top of the screen, not by the clock.
- In the hotkeys, `Alt` is Option and `Win` is Cmd: hold `Ctrl+Option` to talk, `Ctrl+Cmd` to dictate,
  `Ctrl+Option+S` for the window.
- Claude runs zsh commands, not PowerShell, and each one still asks you first.
- Speech recognition runs on the processor (NVIDIA acceleration is Windows only), so expect
  about a second per sentence on Apple silicon.
- "Add to desktop" in the App page puts a `Winston.command` file on your desktop; double-click
  it to start Winston in a Terminal window. To start it when you log in, add that file under
  System Settings, General, Login Items.
- The status pill has square corners.

## The app

Winston lives as a bow tie icon by the clock (in the menu bar on a Mac). Click it (or press `Ctrl+Alt+S`) for the Winston window:

- **Home**: what Winston is doing right now, the conversation so far, and buttons for the
  microphone, a new conversation and stop.
- **Usage**: requests, tokens and estimated cost for today, the week and all time, a 14-day
  chart and a per-model breakdown. Estimates use list prices; your real bill is in the Claude
  Console.
- **Conversation / Voice / Intelligence**: the settings, including the name, the voice, the
  model, thinking effort and fast mode. "Save and restart" applies them.
- **App**: keyboard shortcuts, add Winston to the Start menu and desktop (it then starts with
  no console window), open the log, restart, quit.

The window is a web page shown in a native window (Edge WebView2, which ships with Windows 11; WebKit on a Mac).
It is served by Winston itself on `127.0.0.1` only, and every request needs a random token that
only the window is given, so nothing else on the computer or the network can read or change it.

Right-click the icon to mute the microphone or quit.

## Talking to Winston

No keys needed. Say the name once to start a conversation, then just talk.

| Say | What happens |
|---|---|
| "Hey Winston, open my Google Calendar" | A beep, then Winston does it and tells you how it went. |
| (anything, for 45 seconds after Winston last spoke) | The conversation stays open: no name needed. |
| (start talking while Winston is speaking) | Winston stops and listens, and doesn't pick up where she left off. A short noise (a cough, a door) doesn't count. |
| "Okay" / "Got it" (while Winston is speaking) | She just stops. |
| "Stop" / "Wait" | Halts whatever it is doing. |
| "That's all" / "Thanks" / "Goodbye" | Ends the conversation; Winston waits for its name again. |
| "Yes" / "No" | Answers an Allow/Deny question. |

When Winston puts on a video or a song, she says one short sentence and then goes quiet once it
starts playing, so she doesn't talk over it. The conversation closes at the same time, so the
video's voices aren't taken for yours: say "Hey Winston" to get her attention again. Anything
else she had to say is shown in the window instead. On Windows she can tell when playback has
started (from the media controls Windows shows by the volume); on a Mac she goes by the address
she opened, so a video started by clicking on a page isn't noticed there. Set
`quiet_during_media` to `false` to switch this off.

A blue "Listening. Just talk." pill shows while the conversation is open. If you stop
mid-sentence ("make me a..."), Winston waits for the rest instead of asking "make you what?", and if
the rest never comes she answers what she has after a few seconds. Anything you say while she is
thinking, working or talking stops her at once, and all of it is sent as one message, so pieces of a
sentence aren't answered one by one. A pause of one
second ends your turn; raise "Pause that ends your turn" in the Conversation settings if she still
jumps in.

Everything the microphone hears is transcribed on your PC. Outside a conversation, only speech
that starts with the name is sent to Claude. During one, everything said near the microphone is
sent, and Claude is told to ignore what clearly isn't meant for it.

Cutting in works by loudness: you have to be clearly louder at the microphone than Winston's own
voice coming out of the speakers. If Winston keeps pausing by itself, raise `barge_ratio`, turn
the speakers down, or use headphones; if it never hears you cut in, lower `barge_ratio`. Set
`barge_in` to `false` to switch it off.

## Speed

- Speech recognition uses an NVIDIA graphics card when there is one (about 0.2 s per sentence
  instead of 1.5 s on the CPU).
- `claude_effort` is `low` by default. `medium` thinks longer and is slower.
- `claude_fast: true` turns on Claude's fast mode: noticeably quicker replies at about twice
  the price.
- `claude_model` can be `claude-sonnet-5-5` or `claude-haiku-5-5` for quicker, cheaper, less
  capable replies.
- After each batch of screen actions Winston sends Claude a fresh screenshot unasked, and Claude
  is told to chain several actions per turn. Screen control is still several seconds per step,
  so bulk jobs in a website are the slowest thing it does.

## Keys

| Keys | What happens |
|---|---|
| Hold `Ctrl+Alt` | Talk to Claude. Release to send. |
| Hold `Ctrl+Win` | Dictate. Release and the text is typed into the focused app. |
| `Ctrl+Alt+R` | Read the selected text aloud. |
| `Ctrl+Alt+H` | Turn the always-listening microphone off or on. |
| `Ctrl+Alt+N` | Start a new conversation. |
| `Ctrl+Alt+S` | Open the settings and usage window. |
| `Esc` | Stop: cuts off speech, cancels a recording, halts Claude mid-task. |

Throwing the mouse into a corner of the screen also halts Claude.

To change a setting, add it to `config.json` (created on first run). Every setting, its
default and what it does is listed in `winston/config.py`.

## What Claude can do

- See the primary display and use the mouse and keyboard.
- Open websites, files and programs directly.
- Read and write files. Projects it builds go in `~/WinstonProjects`.
- Run PowerShell commands (zsh commands on a Mac).
- Search the web.

## Safety

Claude is acting on your real PC with your real accounts, so:

- Every PowerShell command is shown to you for Allow/Deny first (`confirm_shell`).
- Writing a file outside the workspace asks first.
- Claude is instructed to ask before sending, posting, deleting, paying, installing or changing
  settings, and never to type passwords. That part is an instruction to the model, not a hard
  block, so keep an eye on it and use `Esc`.
- Screenshots of your screen are sent to Anthropic's API while Claude is working. Close
  anything you don't want it to see.
- Unanswered confirmation dialogs count as Deny after 60 seconds.
- Allow/Deny can be answered by voice. Any voice the microphone picks up saying exactly "yes"
  while a question is open would approve it, including a video playing. Set `voice_confirm`
  to `false` to require a click.
- While a conversation is open, anything said near the microphone is sent to Claude. Set
  `conversation_seconds` to `0` to always require the name.

## Tests

```powershell
.\.venv\Scripts\python.exe tests\test_offline.py
.\run.bat --selftest
```

On a Mac: `.venv/bin/python tests/test_offline.py` and `./run.sh --selftest`.

The first needs no API key, microphone or speakers. The second synthesizes a sentence and
transcribes it back. `tests/smoke_interface.py` opens the status pill, the window and the menu
bar icon for a few seconds each. GitHub runs the first and third on a Mac and on Windows for
every push.

## How it works

- `winston/audio.py`: microphone capture and pause detection
- `winston/wake.py`: wake word, stop and yes/no detection on the transcribed text
- `winston/stt.py`: speech to text with [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
- `winston/tts.py`: text to speech with [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) via kokoro-onnx
- `winston/brain.py`: the Claude agent loop (Messages API, streaming, tool use)
- `winston/computer.py`: executes Claude's screen actions (`computer_toolset_20260801`)
- `winston/tools.py`: open, shell commands, file tools and the confirmation gate
- `winston/system.py`: everything that differs between Windows and macOS
- `winston/hotkeys.py`, `inject.py`, `overlay.py`, `app.py`: hotkeys, typing, status pill, glue

Inspired by Freefall, Parrot, Valen open-skydive and Wispr Flow.
