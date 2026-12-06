"""Optional Windows 11 GoldWave Integration Module.

Detects GoldWave installation, supports manual executable configuration,
exports WAV clips, and launches GoldWave cleanly without assuming undocumented CLI flags.
"""
from __future__ import annotations

import os
import platform
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional


def detect_goldwave(custom_path: str = "", default_paths: Optional[List[str]] = None) -> Dict[str, Any]:
    candidates = []
    if custom_path:
        candidates.append(custom_path)
    candidates.extend(default_paths or [
        r"C:\Program Files\GoldWave\GoldWave.exe",
        r"C:\Program Files (x86)\GoldWave\GoldWave.exe",
    ])
    for p in candidates:
        if p and Path(p).is_file():
            return {
                "available": True,
                "executable_path": str(Path(p).resolve()),
                "platform": platform.system(),
                "message": "GoldWave executable detected.",
            }
    return {
        "available": False,
        "executable_path": "",
        "platform": platform.system(),
        "message": (
            "GoldWave executable not found. Configure the path manually in Settings or "
            "export WAV clips and open them manually in GoldWave."
        ),
    }


def open_in_goldwave(wav_path: str | Path, executable_path: str) -> Dict[str, Any]:
    """Launch GoldWave with a single exported WAV file (never the original evidence file)."""
    wav = Path(wav_path)
    if not wav.is_file():
        return {"launched": False, "error": f"WAV file not found: {wav}"}
    if not executable_path or not Path(executable_path).is_file():
        return {
            "launched": False,
            "error": (
                "GoldWave executable is not configured or does not exist. "
                "You may still open the exported WAV file manually in GoldWave."
            ),
        }
    try:
        subprocess.Popen([executable_path, str(wav.resolve())])
        return {
            "launched": True,
            "executable_path": executable_path,
            "opened_file": str(wav.resolve()),
            "note": "Opened exported working WAV clip in GoldWave. Original evidence remains untouched.",
        }
    except Exception as exc:
        return {"launched": False, "error": f"Failed to launch GoldWave: {exc}"}
