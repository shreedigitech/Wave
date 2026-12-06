"""Forensic audio enhancement, filtering, VAD, resampling, and spectrogram generation.

Every processing function returns a new array and a structured parameter log.
Original evidence files are never modified.
"""
from __future__ import annotations

from math import gcd
from pathlib import Path
from typing import Any, Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy import signal

from .audio_io import to_mono


def apply_butterworth_filter(
    samples: np.ndarray,
    sample_rate: int,
    filter_type: str,
    cutoff_low: float | None = None,
    cutoff_high: float | None = None,
    order: int = 4,
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Apply zero-phase Butterworth SOS filter (highpass, lowpass, or bandpass)."""
    nyq = sample_rate / 2.0
    ft = filter_type.lower()
    if ft == "highpass":
        if cutoff_low is None or not (0 < cutoff_low < nyq):
            raise ValueError(f"Invalid high-pass cutoff {cutoff_low} Hz for Nyquist {nyq} Hz.")
        wn = cutoff_low / nyq
        sos = signal.butter(order, wn, btype="highpass", output="sos")
    elif ft == "lowpass":
        if cutoff_high is None or not (0 < cutoff_high < nyq):
            raise ValueError(f"Invalid low-pass cutoff {cutoff_high} Hz for Nyquist {nyq} Hz.")
        wn = cutoff_high / nyq
        sos = signal.butter(order, wn, btype="lowpass", output="sos")
    elif ft == "bandpass":
        if cutoff_low is None or cutoff_high is None or not (0 < cutoff_low < cutoff_high < nyq):
            raise ValueError(
                f"Invalid band-pass cutoffs ({cutoff_low}, {cutoff_high}) Hz for Nyquist {nyq} Hz."
            )
        wn = [cutoff_low / nyq, cutoff_high / nyq]
        sos = signal.butter(order, wn, btype="bandpass", output="sos")
    else:
        raise ValueError(f"Unsupported filter_type: {filter_type}")

    arr = np.asarray(samples, dtype=np.float64)
    filtered = signal.sosfiltfilt(sos, arr, axis=0)
    params = {
        "operation": "butterworth_filter",
        "filter_type": ft,
        "cutoff_low_hz": cutoff_low,
        "cutoff_high_hz": cutoff_high,
        "order": order,
        "sample_rate": sample_rate,
        "label": "PROCESSED_AUDIO",
    }
    return filtered, params


def spectral_noise_reduction(
    samples: np.ndarray,
    sample_rate: int,
    noise_start_sec: float = 0.0,
    noise_end_sec: float = 0.25,
    reduction_strength: float = 1.2,
    spectral_floor: float = 0.1,
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Stationary spectral subtraction noise reduction using a reference noise profile."""
    mono = to_mono(samples)
    nperseg = min(512, max(128, int(0.032 * sample_rate)))
    noverlap = nperseg // 2

    ns_start = max(0, int(noise_start_sec * sample_rate))
    ns_end = min(len(mono), max(ns_start + nperseg, int(noise_end_sec * sample_rate)))
    noise_clip = mono[ns_start:ns_end]

    _, _, Z_noise = signal.stft(noise_clip, fs=sample_rate, nperseg=nperseg, noverlap=noverlap)
    noise_mag = np.mean(np.abs(Z_noise), axis=1, keepdims=True)

    _, _, Z = signal.stft(mono, fs=sample_rate, nperseg=nperseg, noverlap=noverlap)
    mag = np.abs(Z)
    phase = np.angle(Z)
    clean_mag = np.maximum(mag - reduction_strength * noise_mag, spectral_floor * mag)
    Z_clean = clean_mag * np.exp(1j * phase)
    _, cleaned = signal.istft(Z_clean, fs=sample_rate, nperseg=nperseg, noverlap=noverlap)
    cleaned = cleaned[: len(mono)]

    params = {
        "operation": "spectral_noise_reduction",
        "noise_start_sec": noise_start_sec,
        "noise_end_sec": noise_end_sec,
        "reduction_strength": reduction_strength,
        "spectral_floor": spectral_floor,
        "sample_rate": sample_rate,
        "label": "PROCESSED_AUDIO",
    }
    return cleaned, params


def normalize_audio(
    samples: np.ndarray,
    target_dbfs: float = -3.0,
    mode: str = "peak",
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Peak or RMS normalisation to target dBFS."""
    arr = np.asarray(samples, dtype=np.float64)
    target_linear = 10.0 ** (target_dbfs / 20.0)
    if mode == "peak":
        peak = float(np.max(np.abs(arr))) if arr.size else 0.0
        gain = (target_linear / peak) if peak > 1e-12 else 1.0
    elif mode == "rms":
        rms = float(np.sqrt(np.mean(arr ** 2))) if arr.size else 0.0
        gain = (target_linear / rms) if rms > 1e-12 else 1.0
    else:
        raise ValueError(f"Unsupported normalisation mode: {mode}")

    out = np.clip(arr * gain, -1.0, 1.0)
    params = {
        "operation": "normalize",
        "mode": mode,
        "target_dbfs": target_dbfs,
        "applied_gain_linear": round(gain, 6),
        "label": "PROCESSED_AUDIO",
    }
    return out, params


def resample_audio(
    samples: np.ndarray,
    orig_sr: int,
    target_sr: int,
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Polyphase resampling preserving anti-aliasing."""
    if orig_sr == target_sr:
        return samples.copy(), {
            "operation": "resample",
            "orig_sr": orig_sr,
            "target_sr": target_sr,
            "label": "PROCESSED_AUDIO",
        }
    g = gcd(int(orig_sr), int(target_sr))
    up = int(target_sr) // g
    down = int(orig_sr) // g
    resampled = signal.resample_poly(samples, up, down, axis=0)
    params = {
        "operation": "resample",
        "orig_sr": orig_sr,
        "target_sr": target_sr,
        "label": "PROCESSED_AUDIO",
    }
    return resampled, params


def detect_voice_activity(
    samples: np.ndarray,
    sample_rate: int,
    frame_ms: float = 30.0,
    hop_ms: float = 15.0,
    energy_threshold_db: float = -35.0,
    min_speech_sec: float = 0.15,
    min_silence_sec: float = 0.20,
) -> Dict[str, Any]:
    """Energy-based Voice Activity Detection (VAD) and silence segmentation."""
    mono = to_mono(samples)
    frame_len = max(1, int(sample_rate * frame_ms / 1000.0))
    hop_len = max(1, int(sample_rate * hop_ms / 1000.0))

    if len(mono) < frame_len:
        return {"speech_segments": [], "silence_segments": [], "threshold_db": energy_threshold_db}

    n_frames = 1 + (len(mono) - frame_len) // hop_len
    rms_db = np.zeros(n_frames)
    for i in range(n_frames):
        seg = mono[i * hop_len : i * hop_len + frame_len]
        rms = np.sqrt(np.mean(seg ** 2) + 1e-12)
        rms_db[i] = 20.0 * np.log10(rms)

    peak_db = float(np.max(rms_db)) if n_frames else -100.0
    noise_floor_db = float(np.percentile(rms_db, 15)) if n_frames else -100.0
    # Adaptive threshold: must exceed both relative-to-peak floor AND noise floor + 6 dB
    rel_thresh = max(peak_db + energy_threshold_db, noise_floor_db + 6.0)
    is_speech = rms_db >= rel_thresh

    # Group contiguous speech frames
    raw_segments: List[Tuple[float, float]] = []
    in_seg = False
    start_t = 0.0
    for i, active in enumerate(is_speech):
        t = (i * hop_len) / sample_rate
        if active and not in_seg:
            in_seg = True
            start_t = t
        elif not active and in_seg:
            in_seg = False
            raw_segments.append((start_t, t))
    if in_seg:
        raw_segments.append((start_t, len(mono) / sample_rate))

    # Merge short gaps
    merged: List[List[float]] = []
    for s, e in raw_segments:
        if merged and (s - merged[-1][1]) < min_silence_sec:
            merged[-1][1] = e
        else:
            merged.append([s, e])

    speech_segments = [
        {"start": round(s, 4), "end": round(e, 4), "duration": round(e - s, 4)}
        for s, e in merged
        if (e - s) >= min_speech_sec
    ]

    # Derive silence intervals
    total_dur = len(mono) / sample_rate
    silence_segments: List[Dict[str, float]] = []
    cursor = 0.0
    for seg in speech_segments:
        if seg["start"] - cursor >= min_silence_sec:
            silence_segments.append({
                "start": round(cursor, 4),
                "end": round(seg["start"], 4),
                "duration": round(seg["start"] - cursor, 4),
            })
        cursor = seg["end"]
    if total_dur - cursor >= min_silence_sec:
        silence_segments.append({
            "start": round(cursor, 4),
            "end": round(total_dur, 4),
            "duration": round(total_dur - cursor, 4),
        })

    return {
        "speech_segments": speech_segments,
        "silence_segments": silence_segments,
        "peak_rms_db": round(peak_db, 2),
        "effective_threshold_db": round(rel_thresh, 2),
    }


def save_waveform_plot(
    samples: np.ndarray,
    sample_rate: int,
    out_path: str | Path,
    title: str = "Waveform",
    color: str = "#38bdf8",
) -> Path:
    mono = to_mono(samples)
    times = np.arange(len(mono)) / sample_rate
    fig, ax = plt.subplots(figsize=(10, 2.8), dpi=150)
    fig.patch.set_facecolor("#0f172a")
    ax.set_facecolor("#0b1220")
    ax.plot(times, mono, color=color, linewidth=0.6)
    ax.set_title(title, color="#e2e8f0", fontsize=10, fontweight="bold")
    ax.set_xlabel("Time (s)", color="#94a3b8", fontsize=8)
    ax.set_ylabel("Amplitude", color="#94a3b8", fontsize=8)
    ax.tick_params(colors="#94a3b8", labelsize=8)
    ax.grid(True, color="#1e293b", linestyle="--", linewidth=0.5)
    ax.set_ylim(-1.05, 1.05)
    fig.tight_layout()
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=fig.get_facecolor())
    plt.close(fig)
    return out


def save_spectrogram_plot(
    samples: np.ndarray,
    sample_rate: int,
    out_path: str | Path,
    title: str = "Spectrogram",
    max_freq_hz: float = 5500.0,
    formant_tracks: List[Dict[str, Any]] | None = None,
) -> Path:
    mono = to_mono(samples)
    nperseg = min(512, max(64, int(0.025 * sample_rate)))
    noverlap = int(nperseg * 0.75)
    freqs, times, Sxx = signal.spectrogram(
        mono, fs=sample_rate, window="hann", nperseg=nperseg, noverlap=noverlap
    )
    Sxx_db = 10.0 * np.log10(Sxx + 1e-12)
    mask = freqs <= min(max_freq_hz, sample_rate / 2.0)

    fig, ax = plt.subplots(figsize=(10, 3.4), dpi=150)
    fig.patch.set_facecolor("#0f172a")
    ax.set_facecolor("#0b1220")
    pcm = ax.pcolormesh(
        times, freqs[mask], Sxx_db[mask, :],
        shading="gouraud", cmap="inferno",
        vmin=float(np.max(Sxx_db) - 65.0), vmax=float(np.max(Sxx_db))
    )
    if formant_tracks:
        t_vals = [f["time_sec"] for f in formant_tracks]
        for key, col in [("f1_hz", "#38bdf8"), ("f2_hz", "#4ade80"), ("f3_hz", "#facc15")]:
            y_vals = [f[key] if f.get(key) is not None else np.nan for f in formant_tracks]
            ax.scatter(t_vals, y_vals, s=10, color=col, label=key.upper().replace("_HZ", ""), zorder=4)
        ax.legend(loc="upper right", fontsize=8, facecolor="#0f172a", edgecolor="#334155", labelcolor="#e2e8f0")

    cbar = fig.colorbar(pcm, ax=ax, pad=0.01)
    cbar.set_label("Power (dB)", color="#94a3b8", fontsize=8)
    cbar.ax.yaxis.set_tick_params(color="#94a3b8", labelcolor="#94a3b8", labelsize=7)
    ax.set_title(title, color="#e2e8f0", fontsize=10, fontweight="bold")
    ax.set_xlabel("Time (s)", color="#94a3b8", fontsize=8)
    ax.set_ylabel("Frequency (Hz)", color="#94a3b8", fontsize=8)
    ax.tick_params(colors="#94a3b8", labelsize=8)
    fig.tight_layout()
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=fig.get_facecolor())
    plt.close(fig)
    return out
