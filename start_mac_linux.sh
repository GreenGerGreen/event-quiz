#!/bin/sh
cd "$(dirname "$0")"
python3 -m venv .venv || exit 1
. .venv/bin/activate
python -m pip install -r requirements.txt || exit 1
python server.py
