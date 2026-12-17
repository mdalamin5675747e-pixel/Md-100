#!/usr/bin/env bash
# Linux/Mac: ./start.sh
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt
[ -f .env ] || { cp .env.example .env; echo '.env তৈরি হয়েছে। ৩টি মান বসিয়ে আবার চালান।'; exit 1; }
python check_env.py || exit 1
python main.py
