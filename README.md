# Marathi Forensic Audio Examination & Waveform Analysis System

A dual-mode (Browser / GitHub Pages + Windows 11 Local Python Backend) digital forensic audio examination and voice comparison system designed for forensic speech laboratories analysing Marathi Questioned (Q) and Control (C) audio recordings.

## Architecture & Capability Separation

| Capability | GitHub Pages (Browser-Only) | Windows 11 Local Python Backend |
|---|---|---|
| Q & C Audio Import + SHA-256 Hashing | Yes (Web Crypto API) | Yes (immutable read-only preservation + working copies) |
| Waveform Display, Zoom, Scroll, Drag Selection, Playback Speed | Yes (Web Audio API + Canvas) | Served via browser UI |
| Exact WAV Clip Export | Yes (16-bit PCM WAV encoder) | Yes (`audio_io.save_wav`) |
| Speaker Segmentation | Manual + Energy VAD fallback | Pyannote.audio 3.1 (with `HF_TOKEN`) + acoustic fallback + manual |
| Marathi Speech-to-Text (Devanagari + Word Timestamps) | Manual Devanagari word editor | Faster-Whisper (`language="mr"`, word timestamps, `[UNCLEAR]` flagging) |
| Clue-Word Extraction, Individual Playback & Verification | Yes (Pending/Verified/Rejected) | Yes + acoustic spectral-envelope screening |
| Q/C Side-by-Side Comparison (Play Q/C, A/B, Sync, Spectrogram) | Yes | Yes + high-res Matplotlib figures |
| Formant Analysis (F1, F2, F3 & Bandwidths, LPC) | Yes (Client-side Levinson-Durbin LPC) | Yes (SciPy Toeplitz LPC + quality flags + Matplotlib plots) |
| Audio Processing (HP/LP/BP Filters, Normalisation, Mono, Noise Reduction) | Yes (Web Audio Biquad/Offline) | Yes (SciPy zero-phase Butterworth SOS + spectral subtraction) |
| GoldWave Integration | Manual WAV export | Optional auto-detect & safe launch (`goldwave_bridge.py`) |
| PENTAX Multi-Speech V4 Workflow | CSV worksheet + WAV clips | Full clip package + CSV worksheets + SOP (`multispeech_workflow.py`) |
| Microsoft Word (.docx) Forensic Report | JSON/CSV/TXT/PNG export | Automated `.docx` with embedded waveforms, spectrograms & tables |

> **Important:** GitHub Pages hosts static HTML/CSS/JavaScript only. It cannot run Python, Faster-Whisper, Pyannote, or launch Windows desktop applications. For those features, run the local Windows 11 Python backend alongside the browser UI.

## Forensic Integrity & Scientific Limitations

- **Original Evidence Preservation:** Imported Q and C recordings are hashed (SHA-256) immediately; the backend saves a read-only original reference copy and performs all work on verified working copies.
- **No Fabricated Outputs:** Low-confidence Marathi ASR words are flagged `[UNCLEAR]`. Unreliable LPC frames are flagged (`LOW_ENERGY`, `VOICELESS_OR_FRICATIVE`, `UNSTABLE_TRACK`, `UNRELIABLE_LPC`).
- **Examiner Control:** Clue words always start as `Pending` (never auto-verified). Word reports leave the **Forensic Conclusion** blank for examiner completion.
- **Diarization vs. Source Separation:** Diarization identifies *who spoke when* and does not isolate clean audio. Any band-separated output is explicitly labeled `ALGORITHMICALLY_PROCESSED_OUTPUT` and must not be used for formant measurements.
- **Formant Caution:** F1/F2/F3 measurements are affected by vowel context, coarticulation, noise, and telephone-channel bandwidth (300–3400 Hz). Never draw a definitive speaker identification conclusion from formant values alone.

## Quick Start — GitHub Pages Deployment

1. Push this repository to GitHub (default branch `main`).
2. Open **Settings → Pages** in your GitHub repository.
3. Under **Build and deployment → Source**, select **GitHub Actions**.
4. The workflow `.github/workflows/deploy-pages.yml` deploys `index.html`, `css/`, and `js/` automatically.
5. Open your GitHub Pages URL (`https://<username>.github.io/<repo-name>/`).

## Quick Start — Windows 11 Laboratory Installation

1. Install **Python 3.11+** (check *Add Python to PATH*) and **FFmpeg** (for MP3/M4A decoding).
2. Open PowerShell in the project folder and run:
   ```powershell
   .\install_windows.ps1
   ```
3. *(Optional)* Install Faster-Whisper for automatic Marathi ASR:
   ```powershell
   .\.venv\Scripts\pip install faster-whisper
   ```
4. *(Optional)* Install Pyannote.audio for neural speaker diarization and set your HuggingFace token:
   ```powershell
   .\.venv\Scripts\pip install pyannote.audio
   $env:HF_TOKEN="hf_your_token_here"
   ```
5. Double-click `start_windows.bat` to start the local backend (`http://127.0.0.1:8000`) and open the laboratory UI.

## Running Automated Tests

```bash
python -m unittest tests/test_forensic_suite.py -v
```

## Troubleshooting

- **Backend shows Offline in browser:** Ensure `start_windows.bat` is running and port `8000` is not blocked by Windows Firewall.
- **MP3/M4A import fails in Python backend:** Install FFmpeg (`winget install Gyan.FFmpeg`) and restart your terminal.
- **GoldWave does not launch:** Verify `GoldWave.exe` path in `config/settings.json` or enter the path in the GoldWave tab.
- **Marathi Devanagari text looks garbled in Excel:** CSV files are exported with UTF-8 BOM (`utf-8-sig`) so Microsoft Excel on Windows 11 renders Devanagari properly.
