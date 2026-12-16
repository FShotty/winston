# Winston

A hands-off voice assistant for Windows, powered by Claude. Say "Hey Winston, open my Google
Calendar" and it answers out loud, opens apps and websites, drives the mouse and keyboard, and
builds things for you. Speech recognition and speech output run entirely on your PC.

## Status

| Piece | State |
|---|---|
| Hold-to-talk dictation into any app | Built; speech round trip tested |
| Read selected text aloud | Built |
| "Hey Winston" wake word | Built; tested with synthesized speech, not a real microphone |
| Claude conversation and computer control | Built; tested offline against a simulated API, not yet against the real one |

## Setup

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

## Talking to Winston

No keys needed. The microphone listens all the time and everything it hears is transcribed
on your PC. Only what you say after the name is sent to Claude.

| Say | What happens |
|---|---|
| "Hey Winston, open my Google Calendar" | Winston does it and tells you how it went. |
| "Winston?" | A beep, then it waits for your request. |
| (a reply within 8 seconds of Winston finishing) | Follow-ups need no name. |
| "Winston, stop" | Halts whatever it is doing. |
| "Yes" / "No" | Answers an Allow/Deny question. |

Winston can't hear you while it is speaking unless you wear headphones and set `barge_in`
to `true`; use `Esc` to cut it off. Change the name with `wake_word` in `config.json`.

## Keys

| Keys | What happens |
|---|---|
| Hold `Ctrl+Alt` | Talk to Claude. Release to send. |
| Hold `Ctrl+Win` | Dictate. Release and the text is typed into the focused app. |
| `Ctrl+Alt+R` | Read the selected text aloud. |
| `Ctrl+Alt+H` | Turn the always-listening microphone off or on. |
| `Ctrl+Alt+N` | Start a new conversation. |
| `Esc` | Stop: cuts off speech, cancels a recording, halts Claude mid-task. |

Throwing the mouse into a corner of the screen also halts Claude.

Settings (hotkeys, voice, model, effort, workspace folder) are in `config.json`, created on
first run. Defaults and explanations are in `winston/config.py`.

## What Claude can do

- See the primary display and use the mouse and keyboard.
- Open websites, files and programs directly.
- Read and write files. Projects it builds go in `~/WinstonProjects`.
- Run PowerShell commands.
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
- In the 8 seconds after a reply, anything said near the microphone is treated as a follow-up
  and sent to Claude. Set `followup_seconds` to `0` to always require the name.

## Tests

```powershell
.\.venv\Scripts\python.exe tests\test_offline.py
.\run.bat --selftest
```

The first needs no API key, microphone or speakers. The second synthesizes a sentence and
transcribes it back.

## How it works

- `winston/audio.py`: microphone capture and pause detection
- `winston/wake.py`: wake word, stop and yes/no detection on the transcribed text
- `winston/stt.py`: speech to text with [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
- `winston/tts.py`: text to speech with [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) via kokoro-onnx
- `winston/brain.py`: the Claude agent loop (Messages API, streaming, tool use)
- `winston/computer.py`: executes Claude's screen actions (`computer_toolset_20260801`)
- `winston/tools.py`: open, PowerShell, file tools and the confirmation gate
- `winston/hotkeys.py`, `inject.py`, `overlay.py`, `app.py`: hotkeys, typing, status pill, glue

Inspired by Freefall, Parrot, Valen open-skydive and Wispr Flow.
