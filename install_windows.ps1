# Windows 11 Installation Script — Marathi Forensic Audio Examination System
# Run in PowerShell: .\install_windows.ps1

$ErrorActionPreference = "Stop"
Write-Host "=== Marathi Forensic Audio Examination System (Windows 11 Setup) ===" -ForegroundColor Cyan

python --version
if ($LASTEXITCODE -ne 0) {
    Write-Error "Python 3.11+ is required. Install from https://www.python.org/downloads/"
}

if (!(Test-Path ".venv")) {
    python -m venv .venv
}

.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt

Write-Host ""
Write-Host "Optional: To enable automatic Marathi ASR (Faster-Whisper), run:" -ForegroundColor Yellow
Write-Host "  .\.venv\Scripts\pip install faster-whisper"
Write-Host "Optional: To enable automatic Pyannote speaker diarization, run:" -ForegroundColor Yellow
Write-Host "  .\.venv\Scripts\pip install pyannote.audio"
Write-Host "  `$env:HF_TOKEN='your_huggingface_token'"
Write-Host ""
Write-Host "Setup complete. Launch the system with .\start_windows.bat" -ForegroundColor Green
