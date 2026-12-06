"""Configuration and forensic defaults for the Marathi Forensic Audio Examination System."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

SOFTWARE_NAME = "Marathi Forensic Audio Examination & Waveform Analysis System"
SOFTWARE_VERSION = "1.0.0"

DEFAULT_CONFIG: Dict[str, Any] = {
    "workspace_root": str(Path.cwd() / "forensic_cases"),
    "goldwave_paths": [
        r"C:\Program Files\GoldWave\GoldWave.exe",
        r"C:\Program Files (x86)\GoldWave\GoldWave.exe",
    ],
    "goldwave_custom_path": "",
    "asr": {
        "engine": "faster-whisper",
        "model_size": "medium",
        "language": "mr",
        "device": "auto",
        "compute_type": "int8",
        "low_confidence_threshold": 0.45,
    },
    "diarization": {
        "engine": "pyannote/speaker-diarization-3.1",
        "hf_token_env": "HF_TOKEN",
        "min_speakers": 1,
        "max_speakers": 6,
    },
    "formant_presets": {
        "male_default": {
            "label": "Male Voice Reference (Non-Binding Default)",
            "max_formant_hz": 5000.0,
            "lpc_order": 12,
            "pre_emphasis": 0.97,
            "frame_length_ms": 25.0,
            "frame_shift_ms": 10.0,
            "target_sr": 10000,
        },
        "female_default": {
            "label": "Female Voice Reference (Non-Binding Default)",
            "max_formant_hz": 5500.0,
            "lpc_order": 12,
            "pre_emphasis": 0.97,
            "frame_length_ms": 25.0,
            "frame_shift_ms": 10.0,
            "target_sr": 11000,
        },
    },
}


def load_config(config_path: str | Path | None = None) -> Dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    path = Path(config_path) if config_path else Path("config/settings.json")
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            user_cfg = json.load(f)
        for k, v in user_cfg.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    return cfg
