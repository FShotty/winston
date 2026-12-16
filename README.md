# Opendive Claude

A voice assistant for Windows, powered by Claude. Hold a key and talk: it answers out loud,
opens apps and websites, drives the mouse and keyboard, and builds things for you.
Speech recognition and speech output run entirely on your PC.

## Status

| Piece | State |
|---|---|
| Hold-to-talk dictation into any app | Built; speech round trip tested |
| Read selected text aloud | Built |
| Hands-free (open mic) mode | Built |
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

## Controls

| Keys | What happens |
|---|---|
| Hold `Ctrl+Alt` | Talk to Claude. Release to send. |
| Hold `Ctrl+Win` | Dictate. Release and the text is typed into the focused app. |
| `Ctrl+Alt+R` | Read the selected text aloud. |
| `Ctrl+Alt+H` | Toggle hands-free mode: just talk, a pause ends each utterance. |
| `Ctrl+Alt+N` | Start a new conversation. |
| `Esc` | Stop: cuts off speech, cancels a recording, halts Claude mid-task. |

Throwing the mouse into a corner of the screen also halts Claude.

Settings (hotkeys, voice, model, effort, workspace folder) are in `config.json`, created on
first run. Defaults and explanations are in `opendive/config.py`.

## What Claude can do

- See the primary display and use the mouse and keyboard.
- Open websites, files and programs directly.
- Read and write files. Projects it builds go in `~/OpendiveProjects`.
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

## Tests

```powershell
.\.venv\Scripts\python.exe tests\test_offline.py
.\run.bat --selftest
```

The first needs no API key, microphone or speakers. The second synthesizes a sentence and
transcribes it back.

## How it works

- `opendive/audio.py`: microphone capture and pause detection
- `opendive/stt.py`: speech to text with [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
- `opendive/tts.py`: text to speech with [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) via kokoro-onnx
- `opendive/brain.py`: the Claude agent loop (Messages API, streaming, tool use)
- `opendive/computer.py`: executes Claude's screen actions (`computer_toolset_20260801`)
- `opendive/tools.py`: open, PowerShell, file tools and the confirmation gate
- `opendive/hotkeys.py`, `inject.py`, `overlay.py`, `app.py`: hotkeys, typing, status pill, glue

Inspired by Freefall, Parrot, Valen open-skydive and Wispr Flow.
