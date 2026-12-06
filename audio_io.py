"""Unified forensic audio I/O supporting WAV natively and MP3/M4A/FLAC via soundfile or FFmpeg."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Tuple

import numpy as np

try:
    import soundfile as sf
    HAS_SOUNDFILE = True
except ImportError:
    sf = None
    HAS_SOUNDFILE = False


@dataclass
class AudioMetadata:
    filename: str
    filepath: str
    file_size_bytes: int
    sample_rate: int
    bit_depth: int
    channels: int
    num_frames: int
    duration_sec: float
    format_name: str


def _load_wav_stdlib(path: Path) -> Tuple[np.ndarray, int, int, int]:
    with wave.open(str(path), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sr = wf.getframerate()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)

    if sampwidth == 1:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
    elif sampwidth == 2:
        data = np.frombuffer(raw, dtype=np.int16).astype(np.float64) / 32768.0
    elif sampwidth == 3:
        arr = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        signed = (
            arr[:, 0].astype(np.int32)
            | (arr[:, 1].astype(np.int32) << 8)
            | (arr[:, 2].astype(np.int32) << 16)
        )
        signed = np.where(signed >= 0x800000, signed - 0x1000000, signed)
        data = signed.astype(np.float64) / 8388608.0
    elif sampwidth == 4:
        data = np.frombuffer(raw, dtype=np.int32).astype(np.float64) / 2147483648.0
    else:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth} bytes")

    if channels > 1:
        data = data.reshape(-1, channels)
    else:
        data = data.reshape(-1, 1)
    return data, sr, sampwidth * 8, channels


def _decode_via_ffmpeg(path: Path) -> Tuple[np.ndarray, int, int, int]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(
            f"Cannot decode '{path.name}': install 'soundfile' or ensure 'ffmpeg' is on PATH."
        )
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        cmd = [
            ffmpeg, "-y", "-i", str(path),
            "-acodec", "pcm_s16le", str(tmp_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"FFmpeg decode failed: {res.stderr.strip()}")
        return _load_wav_stdlib(tmp_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


def load_audio(filepath: str | Path) -> Tuple[np.ndarray, AudioMetadata]:
    """Load audio as float64 array of shape (num_frames, channels) in [-1.0, 1.0]."""
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"Audio file not found: {path}")

    ext = path.suffix.lower()
    if HAS_SOUNDFILE and ext in {".wav", ".flac", ".ogg", ".aiff", ".aif"}:
        info = sf.info(str(path))
        data, sr = sf.read(str(path), dtype="float64", always_2d=True)
        bit_depth = 16
        if "24" in info.subtype:
            bit_depth = 24
        elif "32" in info.subtype:
            bit_depth = 32
        elif "8" in info.subtype:
            bit_depth = 8
        channels = data.shape[1]
        fmt = info.format
    elif ext == ".wav":
        data, sr, bit_depth, channels = _load_wav_stdlib(path)
        fmt = "WAV"
    else:
        data, sr, bit_depth, channels = _decode_via_ffmpeg(path)
        fmt = ext.lstrip(".").upper() or "UNKNOWN"

    num_frames = data.shape[0]
    meta = AudioMetadata(
        filename=path.name,
        filepath=str(path.resolve()),
        file_size_bytes=path.stat().st_size,
        sample_rate=int(sr),
        bit_depth=int(bit_depth),
        channels=int(channels),
        num_frames=int(num_frames),
        duration_sec=float(num_frames / sr) if sr > 0 else 0.0,
        format_name=fmt,
    )
    return data, meta


def save_wav(filepath: str | Path, samples: np.ndarray, sample_rate: int, bit_depth: int = 16) -> Path:
    """Save float audio array [-1.0, 1.0] as uncompressed PCM WAV."""
    out = Path(filepath)
    out.parent.mkdir(parents=True, exist_ok=True)
    arr = np.asarray(samples, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, np.newaxis]
    arr = np.clip(arr, -1.0, 1.0)
    channels = arr.shape[1]

    if HAS_SOUNDFILE:
        subtype = "PCM_16" if bit_depth == 16 else ("PCM_24" if bit_depth == 24 else "PCM_32")
        sf.write(str(out), arr, int(sample_rate), subtype=subtype)
        return out

    if bit_depth != 16:
        bit_depth = 16
    pcm16 = np.round(arr * 32767.0).astype("<i2")
    with wave.open(str(out), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm16.tobytes())
    return out


def to_mono(samples: np.ndarray, channel_index: int | None = None) -> np.ndarray:
    """Convert (N, C) audio to 1D mono float64 array."""
    arr = np.asarray(samples, dtype=np.float64)
    if arr.ndim == 1:
        return arr
    if channel_index is not None:
        if 0 <= channel_index < arr.shape[1]:
            return arr[:, channel_index].copy()
        raise IndexError(f"Channel {channel_index} out of range for {arr.shape[1]} channels.")
    return np.mean(arr, axis=1)


def extract_segment(
    samples: np.ndarray,
    sample_rate: int,
    start_sec: float,
    end_sec: float,
) -> np.ndarray:
    """Extract [start_sec, end_sec] accurately with bounds validation."""
    if start_sec < 0:
        start_sec = 0.0
    total_sec = samples.shape[0] / sample_rate
    if end_sec > total_sec:
        end_sec = total_sec
    if end_sec <= start_sec:
        raise ValueError(f"Invalid interval: start={start_sec:.4f}s >= end={end_sec:.4f}s")
    s_idx = int(round(start_sec * sample_rate))
    e_idx = int(round(end_sec * sample_rate))
    return samples[s_idx:e_idx].copy()
