#!/bin/bash
# One-time setup on a Mac: makes a private Python environment in .venv and installs what Winston needs.
set -e
cd "$(dirname "$0")"

PY=""
for candidate in python3.12 python3.13 python3.11 python3.10; do
  if command -v "$candidate" >/dev/null 2>&1; then PY="$candidate"; break; fi
done
if [ -z "$PY" ]; then
  echo "Python 3.10 to 3.13 is needed. Install it from https://www.python.org/downloads/ (or: brew install python@3.12 python-tk@3.12) and run this again."
  exit 1
fi
if ! "$PY" -c "import tkinter" >/dev/null 2>&1; then
  echo "$PY has no tkinter, which Winston's status pill needs."
  echo "With Homebrew: brew install python-tk@3.12   (the python.org installer already includes it)"
  exit 1
fi

echo "Using $("$PY" --version)"
"$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env. Open it and paste your Claude API key."
fi
echo "Done. Start Winston with ./run.sh"
