#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
echo "Step 1 of 4: Checking Python 3.10 or newer..."
PYTHON="$(command -v python3 || true)"
if [ -z "$PYTHON" ] || ! "$PYTHON" -c 'import sys; raise SystemExit(sys.version_info < (3,10))'; then
  echo "Install Python 3.10 or newer from https://www.python.org/downloads/ and run setup.sh again."
  exit 1
fi
echo "Step 2 of 4: Creating a private Python space..."
[ -x .venv/bin/python ] || "$PYTHON" -m venv .venv
echo "Step 3 of 4: Installing app files..."
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
[ -f .env ] || cp .env.example .env
[ ! -d claude_setup ] || { mkdir -p .claude; cp -R claude_setup/. .claude/; }
echo "Step 4 of 4: Opening the app..."
.venv/bin/python main.py open
echo "Keep this computer on and the app running to publish on time. For background checks, add a crontab or launchd job yourself."
