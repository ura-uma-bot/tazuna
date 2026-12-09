#!/bin/bash
# Copied to ~/workspace/run.sh on the server (entry point of the `app` service).
cd "$(dirname "$0")/tazuna/bot"
exec ../../.venv/bin/python -u main.py
