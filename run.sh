#!/bin/bash
# Start Winston on a Mac (or Linux). Run ./setup.sh once first.
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "Winston isn't set up yet. Run ./setup.sh first."
  exit 1
fi
exec .venv/bin/python -m winston --window "$@"
