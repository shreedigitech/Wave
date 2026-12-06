"""Forensic LPC Formant Analysis (F1, F2, F3 & Bandwidths) with reliability flags.

Uses autocorrelation / Levinson-Durbin Linear Predictive Coding (LPC) with pre-emphasis,
Hamming windowing, and polynomial root extraction. Never fabricates values or alters
formants to force a match; explicitly flags unstable tracks, low-energy frames, and
voiceless intervals.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.linalg import solve_toeplitz

from .audio_io import to_mono
from .audio_processing import resample_audio


@dataclass
class FormantConfig:
    target_sr: int = 10000
    pre_emphasis: float = 0.97
    lpc_order: int = 12
    frame_length_ms: float = 25.0
    frame_shift_ms: float = 10.0
    min_formant_hz: float = 200.0
    max_formant_hz: float = 5000.0
    max_bandwidth_hz: float = 450.0
    min_energy_rel_db: float = -30.0


@dataclass
class FrameFormant:
    frame_index: int
    time_sec: float
    f1_hz: Optional[float]
    f2_hz: Optional[float]
    f3_hz: Optional[float]
    b1_hz: Optional[float]
    b2_hz: Optional[float]
    b3_hz: Optional[float]
    rms_db: float
    zcr: float
    flags: List[str] = field(default_factory=list)
    manually_corrected: bool = False


def _lpc_coefficients(frame: np.ndarray, order: int) -> Optional[np.ndarray]:
    """Compute LPC polynomial [1, a1, ..., ap] via autocorrelation + Levinson/Toeplitz."""
    n = len(frame)
    if n <= order + 1:
        return None
    r = np.correlate(frame, frame, mode="full")[n - 1 : n + order]
    if r[0] <= 1e-12:
        return None
    try:
        a = solve_toeplitz((r[:order], r[:order]), -r[1 : order + 1])
    except Exception:
        return None
    if not np.all(np.isfinite(a)):
        return None
    return np.concatenate(([1.0], a))


def analyze_formants(
    samples: np.ndarray,
    sample_rate: int,
    config: Optional[FormantConfig] = None,
    start_offset_sec: float = 0.0,
) -> Dict[str, Any]:
    """Run frame-by-frame LPC formant extraction and summary statistics."""
    cfg = config or FormantConfig()
    mono = to_mono(samples)
    if len(mono) == 0:
        raise ValueError("Cannot run formant analysis on empty audio.")

    if sample_rate != cfg.target_sr:
        mono, _ = resample_audio(mono, sample_rate, cfg.target_sr)
        sr = cfg.target_sr
    else:
        sr = sample_rate

    # Pre-emphasis filter: y[n] = x[n] - alpha * x[n-1]
    if cfg.pre_emphasis > 0:
        emph = np.append(mono[0], mono[1:] - cfg.pre_emphasis * mono[:-1])
    else:
        emph = mono.copy()

    frame_len = max(32, int(round(sr * cfg.frame_length_ms / 1000.0)))
    hop_len = max(16, int(round(sr * cfg.frame_shift_ms / 1000.0)))
    window = np.hamming(frame_len)

    n_frames = max(1, 1 + (len(emph) - frame_len) // hop_len)
    # Pre-compute frame energies to establish relative threshold
    frame_rms_db = []
    for i in range(n_frames):
        s = i * hop_len
        seg = mono[s : s + frame_len]
        if len(seg) < frame_len:
            seg = np.pad(seg, (0, frame_len - len(seg)))
        rms = np.sqrt(np.mean(seg ** 2) + 1e-12)
        frame_rms_db.append(float(20.0 * np.log10(rms)))
    peak_db = max(frame_rms_db) if frame_rms_db else -100.0

    tracks: List[FrameFormant] = []
    for i in range(n_frames):
        s = i * hop_len
        t_center = start_offset_sec + (s + frame_len / 2.0) / sr
        raw_seg = mono[s : s + frame_len]
        emph_seg = emph[s : s + frame_len]
        if len(emph_seg) < frame_len:
            raw_seg = np.pad(raw_seg, (0, frame_len - len(raw_seg)))
            emph_seg = np.pad(emph_seg, (0, frame_len - len(emph_seg)))

        rms_db = frame_rms_db[i]
        zcr = float(np.mean(np.abs(np.diff(np.signbit(raw_seg)))))
        flags: List[str] = []

        if rms_db < peak_db + cfg.min_energy_rel_db:
            flags.append("LOW_ENERGY")
        if zcr > 0.35:
            flags.append("VOICELESS_OR_FRICATIVE")

        a = _lpc_coefficients(emph_seg * window, cfg.lpc_order)
        if a is None:
            flags.append("UNRELIABLE_LPC")
            tracks.append(
                FrameFormant(i, round(t_center, 4), None, None, None, None, None, None, round(rms_db, 2), round(zcr, 4), flags)
            )
            continue

        roots = np.roots(a)
        roots = roots[np.imag(roots) >= 0.001]
        angles = np.arctan2(np.imag(roots), np.real(roots))
        freqs = angles * (sr / (2.0 * np.pi))
        bws = -0.5 * (sr / (2.0 * np.pi)) * np.log(np.clip(np.abs(roots), 1e-9, 0.999999))

        candidates: List[Tuple[float, float]] = []
        for f, bw in zip(freqs, bws):
            if cfg.min_formant_hz <= f <= cfg.max_formant_hz and 0 < bw <= cfg.max_bandwidth_hz:
                candidates.append((float(f), float(bw)))
        candidates.sort(key=lambda x: x[0])
        # Merge/deduplicate spurious split poles within 220 Hz by keeping the sharper (narrower-bandwidth) pole
        merged_cands: List[Tuple[float, float]] = []
        for f, bw in candidates:
            if merged_cands and (f - merged_cands[-1][0]) < 220.0:
                if bw < merged_cands[-1][1]:
                    merged_cands[-1] = (f, bw)
            else:
                merged_cands.append((f, bw))
        candidates = merged_cands

        f1, b1 = candidates[0] if len(candidates) >= 1 else (None, None)
        f2, b2 = candidates[1] if len(candidates) >= 2 else (None, None)
        f3, b3 = candidates[2] if len(candidates) >= 3 else (None, None)

        if len(candidates) < 3:
            flags.append("INCOMPLETE_FORMANTS")

        tracks.append(
            FrameFormant(
                frame_index=i,
                time_sec=round(t_center, 4),
                f1_hz=round(f1, 1) if f1 is not None else None,
                f2_hz=round(f2, 1) if f2 is not None else None,
                f3_hz=round(f3, 1) if f3 is not None else None,
                b1_hz=round(b1, 1) if b1 is not None else None,
                b2_hz=round(b2, 1) if b2 is not None else None,
                b3_hz=round(b3, 1) if b3 is not None else None,
                rms_db=round(rms_db, 2),
                zcr=round(zcr, 4),
                flags=flags,
            )
        )

    # Check frame-to-frame jump instability (> 400 Hz jump in F1 or > 650 Hz in F2)
    for idx in range(1, len(tracks)):
        prev, cur = tracks[idx - 1], tracks[idx]
        if prev.f1_hz and cur.f1_hz and abs(cur.f1_hz - prev.f1_hz) > 400:
            if "UNSTABLE_TRACK" not in cur.flags:
                cur.flags.append("UNSTABLE_TRACK")
        if prev.f2_hz and cur.f2_hz and abs(cur.f2_hz - prev.f2_hz) > 650:
            if "UNSTABLE_TRACK" not in cur.flags:
                cur.flags.append("UNSTABLE_TRACK")

    # Compute summary over reliable frames (no LOW_ENERGY or VOICELESS_OR_FRICATIVE)
    reliable = [
        t for t in tracks
        if "LOW_ENERGY" not in t.flags and "VOICELESS_OR_FRICATIVE" not in t.flags
    ]
    if not reliable:
        reliable = tracks

    def _stats(vals: List[float]) -> Dict[str, Optional[float]]:
        clean = [v for v in vals if v is not None]
        if not clean:
            return {"mean": None, "median": None, "std": None, "count": 0}
        return {
            "mean": round(float(np.mean(clean)), 1),
            "median": round(float(np.median(clean)), 1),
            "std": round(float(np.std(clean)), 1),
            "count": len(clean),
        }

    summary = {
        "F1": _stats([t.f1_hz for t in reliable]),
        "F2": _stats([t.f2_hz for t in reliable]),
        "F3": _stats([t.f3_hz for t in reliable]),
        "B1": _stats([t.b1_hz for t in reliable]),
        "B2": _stats([t.b2_hz for t in reliable]),
        "B3": _stats([t.b3_hz for t in reliable]),
        "total_frames": len(tracks),
        "reliable_frames": len(reliable),
    }

    return {
        "config": asdict(cfg),
        "summary": summary,
        "tracks": [asdict(t) for t in tracks],
        "forensic_disclaimer": (
            "Formant measurements (F1/F2/F3) are sensitive to vowel context, coarticulation, "
            "recording channel bandwidth (e.g., telephone 300-3400 Hz), background noise, and "
            "LPC order. Do NOT draw a definitive speaker identification conclusion from formant "
            "values alone."
        ),
    }


def compare_qc_formants(q_result: Dict[str, Any], c_result: Dict[str, Any]) -> Dict[str, Any]:
    """Compare Q and C formant summary measurements without claiming speaker identity."""
    rows = []
    for key in ("F1", "F2", "F3"):
        q_med = q_result["summary"][key]["median"]
        c_med = c_result["summary"][key]["median"]
        diff = round(q_med - c_med, 1) if (q_med is not None and c_med is not None) else None
        rows.append({
            "parameter": key,
            "q_median_hz": q_med,
            "q_mean_hz": q_result["summary"][key]["mean"],
            "c_median_hz": c_med,
            "c_mean_hz": c_result["summary"][key]["mean"],
            "difference_hz": diff,
            "abs_difference_hz": abs(diff) if diff is not None else None,
        })
    return {
        "comparison_table": rows,
        "q_config": q_result["config"],
        "c_config": c_result["config"],
        "forensic_note": (
            "Comparison is valid only for acoustically equivalent phonetic/vowel segments. "
            "Examiner must evaluate recording-channel differences and report uncertainty."
        ),
    }


def save_formant_comparison_plot(
    comparison: Dict[str, Any],
    out_path: str | Path,
    word_label: str = "Clue Word",
) -> Path:
    rows = comparison["comparison_table"]
    labels = [r["parameter"] for r in rows]
    q_vals = [r["q_median_hz"] or 0.0 for r in rows]
    c_vals = [r["c_median_hz"] or 0.0 for r in rows]

    x = np.arange(len(labels))
    width = 0.34
    fig, ax = plt.subplots(figsize=(7.5, 3.6), dpi=150)
    fig.patch.set_facecolor("#0f172a")
    ax.set_facecolor("#0b1220")
    b1 = ax.bar(x - width / 2, q_vals, width, label="Questioned (Q)", color="#38bdf8")
    b2 = ax.bar(x + width / 2, c_vals, width, label="Control (C)", color="#34d399")

    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            if h > 0:
                ax.annotate(
                    f"{h:.0f} Hz",
                    xy=(bar.get_x() + bar.get_width() / 2, h),
                    xytext=(0, 3),
                    textcoords="offset points",
                    ha="center", va="bottom", color="#e2e8f0", fontsize=8,
                )

    ax.set_ylabel("Median Frequency (Hz)", color="#94a3b8", fontsize=9)
    safe_lbl = word_label.encode("ascii", "ignore").decode("ascii").strip() or "Clue Word"
    ax.set_title(f"Q vs C Formant Comparison - {safe_lbl}", color="#e2e8f0", fontsize=10, fontweight="bold")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, color="#e2e8f0", fontsize=9)
    ax.tick_params(colors="#94a3b8", labelsize=8)
    ax.legend(facecolor="#0f172a", edgecolor="#334155", labelcolor="#e2e8f0", fontsize=8)
    ax.grid(axis="y", color="#1e293b", linestyle="--", linewidth=0.5)
    fig.tight_layout()
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=fig.get_facecolor())
    plt.close(fig)
    return out
