# Installs the skill for Claude Code on Windows and its Python dependencies.
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$dest = Join-Path $env:USERPROFILE ".claude\skills\animated-history-video"
if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
New-Item -ItemType Directory -Force -Path (Split-Path $dest) | Out-Null
Copy-Item -Recurse $here $dest
Get-ChildItem $dest -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
python -m pip install --user -r (Join-Path $dest "requirements.txt")
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) { Write-Host "NOTE: FFmpeg not found. Run: winget install Gyan.FFmpeg" }
Write-Host "Installed to $dest"
Write-Host "Next: put GEMINI_API_KEY and ELEVENLABS_API_KEY in a .env in your work folder (see .env.example)."
