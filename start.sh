#!/bin/sh
set -e
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || python3 -m venv .venv || { echo "Python 3.11 or newer (with venv) is needed."; exit 1; }
if ! cmp -s requirements.txt .venv/installed.txt; then
  echo "Setting up Jdtrix. This happens once and takes a minute..."
  .venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt
  cp requirements.txt .venv/installed.txt
fi
exec .venv/bin/python -m jdtrix "$@"
