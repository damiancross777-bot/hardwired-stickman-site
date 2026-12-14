#!/usr/bin/env bash
# Installs the skill for Claude Code and its Python dependencies.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
dest="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}/animated-history-video"
mkdir -p "$(dirname "$dest")"
rm -rf "$dest"
cp -R "$here" "$dest"
rm -rf "$dest/.git" "$dest/__pycache__" "$dest/tests/__pycache__" "$dest/.pytest_cache"
python3 -m pip install -r "$dest/requirements.txt" 2>/dev/null \
  || python3 -m pip install --user -r "$dest/requirements.txt" 2>/dev/null \
  || python3 -m pip install --user --break-system-packages -r "$dest/requirements.txt" \
  || echo "pip failed: run: pip install -r $dest/requirements.txt (a virtualenv is fine)"
command -v ffmpeg >/dev/null || echo "NOTE: FFmpeg not found (brew install ffmpeg / apt install ffmpeg)."
echo "Installed to $dest"
echo "Next: put GEMINI_API_KEY and ELEVENLABS_API_KEY in a .env in your work folder (see $dest/.env.example)."
