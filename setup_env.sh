#!/usr/bin/env bash
set -euo pipefail

# setup_env.sh — create conda env and install system dependencies (Ubuntu/Debian)
# Usage: sudo may be required for installing system packages. Run from repo root.

ENV_FILE="environment.yml"
ENV_NAME="sonar_sdk"

echo "--- Sonar SDK environment installer ---"

# Check for conda
if ! command -v conda &> /dev/null; then
  echo "ERROR: 'conda' not found. Install Miniconda or Anaconda and retry." >&2
  exit 2
fi

# Install system packages if apt-get is available (Debian/Ubuntu)
if command -v apt-get &> /dev/null; then
  echo "Detected apt-get; installing system packages (ffmpeg, libgtk)..."
  sudo apt-get update
  sudo apt-get install -y ffmpeg libgtk-3-0
  echo "System packages installed."
else
  echo "apt-get not found; skipping system package installation."
  echo "If you need GUI or video support, install ffmpeg and GTK for your platform."
fi

# Create or update the conda environment
if conda env list | grep -q "^$ENV_NAME\b"; then
  echo "Conda environment '$ENV_NAME' already exists — updating from $ENV_FILE"
  conda env update -n "$ENV_NAME" -f "$ENV_FILE" --prune
else
  echo "Creating conda environment '$ENV_NAME' from $ENV_FILE"
  conda env create -f "$ENV_FILE"
fi

cat <<-EOF

Done.
To activate the environment, run:

  conda activate $ENV_NAME

Then run the collector or streamer as shown earlier, for example:

  python 02_collect_data.py --show-live --sonar-ip 192.168.1.45 --output-dir coleta1

EOF
