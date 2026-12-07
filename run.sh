#!/bin/bash
# Starts HR Assist. The first run sets up the Python environment and builds the policy index.
cd "$(dirname "$0")" || exit 1
if ! .venv/bin/python -c "import streamlit, chromadb, fastembed, anthropic" 2>/dev/null; then
  echo "Setting up the Python environment (first run only, a few minutes)..."
  rm -rf .venv && python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt || exit 1
fi
if [ ! -f data/chunks.json ]; then
  echo "Building the policy index..."
  .venv/bin/python -m hr_assist.index || exit 1
fi
exec .venv/bin/streamlit run app.py --server.port "${PORT:-8501}" --server.headless true --browser.gatherUsageStats false
