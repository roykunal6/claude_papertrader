#!/bin/bash
# Double-click (or run) to start the Plan A2 bot by hand. Keeps the Mac awake while it runs.
# Paper or live is set in config.toml ([a2] mode + [live] enabled). Create a file named STOP here to stop it.
cd "$(dirname "$0")/.." || exit 1
exec caffeinate -i -s ./.venv/bin/python run.py a2
