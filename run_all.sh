#!/usr/bin/env bash
# Rebuild everything from scratch: download + verify raw data -> cleaning -> notebooks (executed in place).
set -euo pipefail
cd "$(dirname "$0")"
python src/download_data.py
python src/clean.py                  # stops if a validation check fails
python src/build_notebooks.py
python src/run_notebooks.py           # notebook 05 builds the dashboard page and runs the browser check; 06 runs src/impact.py
