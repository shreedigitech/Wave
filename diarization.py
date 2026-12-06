"""Speaker Diarization & Segmentation Module.

Clearly distinguishes:
1. Automatic Speaker Diarization (who spoke when) via pyannote.audio when installed + HF_TOKEN set.
2. Acoustic Clustering Fallback (VAD + spectral/pitch feature k-means) explicitly labeled as heuristic.
3. Manual Examiner Segmentation & Boundary Correction / Speaker Label Reassignment.
4. Optional Source Separation (clearly labeled as ALGORITHMICALLY_PROCESSED_OUTPUT, never original evidence).
"""
from __future__ import annotations

import os
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from scipy import signal

from .audio_io import extract_segment, save_wav, to_mono
from .audio_processing import detect_voice_activity

try:
    from pyannote.audio import Pipeline as PyannotePipeline
    HAS_PYANNOTE = True
except ImportError:
    PyannotePipeline = None
    HAS_PYANNOTE = False


@dataclass
class SpeakerSegment:
    segment_id: str
    role: str  # "Q" or "C"
    speaker_id: str  # e.g., "Q Speaker 1"
    start: float
    end: float
    duration: float
    confidence: Optional[float]
    method: str  # "pyannote", "acoustic_heuristic", "manual"
    overlapping: bool = False
    manually_edited: bool = False
    notes: str = ""


def _extract_segment_feature(seg_mono: np.ndarray, sr: int) -> np.ndarray:
    """Extract compact spectral-centroid, rolloff, bandwidth, ZCR, and low/mid/high band energy features."""
    if len(seg_mono) < 64:
        return np.zeros(7, dtype=np.float64)
    nperseg = min(512, len(seg_mono))
    freqs, psd = signal.welch(seg_mono, fs=sr, nperseg=nperseg)
    psd_sum = float(np.sum(psd)) + 1e-12
    centroid = float(np.sum(freqs * psd) / psd_sum)
    bandwidth = float(np.sqrt(np.sum(((freqs - centroid) ** 2) * psd) / psd_sum))
    cumsum = np.cumsum(psd)
    rolloff_idx = int(np.searchsorted(cumsum, 0.85 * psd_sum))
    rolloff = float(freqs[min(rolloff_idx, len(freqs) - 1)])
    zcr = float(np.mean(np.abs(np.diff(np.signbit(seg_mono)))))
    low_e = float(np.sum(psd[(freqs >= 80) & (freqs < 400)]) / psd_sum)
    mid_e = float(np.sum(psd[(freqs >= 400) & (freqs < 1800)]) / psd_sum)
    high_e = float(np.sum(psd[(freqs >= 1800) & (freqs <= 4000)]) / psd_sum)
    return np.array([centroid / 4000.0, bandwidth / 4000.0, rolloff / 4000.0, zcr, low_e, mid_e, high_e])


def _kmeans_2d(features: np.ndarray, k: int, max_iter: int = 30) -> np.ndarray:
    n = features.shape[0]
    k = max(1, min(k, n))
    if k == 1:
        return np.zeros(n, dtype=int)
    # Deterministic initialization spread along first principal axis / norm
    order = np.argsort(features[:, 0])
    indices = np.linspace(0, n - 1, k, dtype=int)
    centers = features[order[indices]].copy()
    labels = np.zeros(n, dtype=int)
    for _ in range(max_iter):
        dists = np.linalg.norm(features[:, None, :] - centers[None, :, :], axis=2)
        new_labels = np.argmin(dists, axis=1)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for j in range(k):
            pts = features[labels == j]
            if len(pts) > 0:
                centers[j] = np.mean(pts, axis=0)
    return labels


def run_diarization(
    audio_path: str | Path,
    samples: np.ndarray,
    sample_rate: int,
    role: str,
    num_speakers: Optional[int] = None,
    hf_token: Optional[str] = None,
    prefer_pyannote: bool = True,
) -> Dict[str, Any]:
    """Run speaker diarization independently on Q or C audio."""
    role = role.upper()
    token = hf_token or os.environ.get("HF_TOKEN")

    if prefer_pyannote and HAS_PYANNOTE and token:
        try:
            pipeline = PyannotePipeline.from_pretrained(
                "pyannote/speaker-diarization-3.1", use_auth_token=token
            )
            diar = pipeline(str(audio_path), num_speakers=num_speakers)
            label_map: Dict[str, str] = {}
            segments: List[SpeakerSegment] = []
            for turn, _, spk in diar.itertracks(yield_label=True):
                if spk not in label_map:
                    label_map[spk] = f"{role} Speaker {len(label_map) + 1}"
                s = round(float(turn.start), 4)
                e = round(float(turn.end), 4)
                segments.append(
                    SpeakerSegment(
                        segment_id=f"{role}_SEG_{uuid.uuid4().hex[:8]}",
                        role=role,
                        speaker_id=label_map[spk],
                        start=s,
                        end=e,
                        duration=round(e - s, 4),
                        confidence=None,
                        method="pyannote",
                    )
                )
            _flag_overlaps(segments)
            return {
                "role": role,
                "method": "pyannote/speaker-diarization-3.1",
                "is_automatic": True,
                "warning": (
                    "Speaker diarization identifies who spoke when; it does NOT produce isolated "
                    "single-speaker audio. Verify all segment boundaries manually."
                ),
                "segments": [asdict(seg) for seg in segments],
            }
        except Exception as exc:
            fallback_reason = f"pyannote.audio failed ({exc}); using acoustic VAD+clustering fallback."
    else:
        fallback_reason = (
            "pyannote.audio not installed or HF_TOKEN not set; using heuristic VAD + spectral "
            "clustering fallback. Manual verification and boundary adjustment are required."
        )

    # Heuristic VAD + acoustic feature clustering fallback
    mono = to_mono(samples)
    vad = detect_voice_activity(mono, sample_rate)
    speech_segs = vad["speech_segments"]
    if not speech_segs:
        return {
            "role": role,
            "method": "acoustic_heuristic",
            "is_automatic": False,
            "warning": fallback_reason + " No speech activity detected above threshold.",
            "segments": [],
        }

    feats = []
    for seg in speech_segs:
        clip = extract_segment(mono, sample_rate, seg["start"], seg["end"])
        feats.append(_extract_segment_feature(clip, sample_rate))
    feat_mat = np.vstack(feats)

    k = num_speakers if (num_speakers and num_speakers >= 1) else (2 if len(speech_segs) >= 2 else 1)
    labels = _kmeans_2d(feat_mat, k=k)

    segments = []
    for seg, lbl in zip(speech_segs, labels):
        segments.append(
            SpeakerSegment(
                segment_id=f"{role}_SEG_{uuid.uuid4().hex[:8]}",
                role=role,
                speaker_id=f"{role} Speaker {int(lbl) + 1}",
                start=seg["start"],
                end=seg["end"],
                duration=seg["duration"],
                confidence=None,
                method="acoustic_heuristic",
            )
        )
    _flag_overlaps(segments)
    return {
        "role": role,
        "method": "acoustic_heuristic",
        "is_automatic": False,
        "warning": fallback_reason,
        "segments": [asdict(seg) for seg in segments],
    }


def _flag_overlaps(segments: List[SpeakerSegment]) -> None:
    segments.sort(key=lambda s: s.start)
    for i in range(len(segments)):
        for j in range(i + 1, len(segments)):
            if segments[j].start < segments[i].end:
                if segments[i].speaker_id != segments[j].speaker_id:
                    segments[i].overlapping = True
                    segments[j].overlapping = True
            else:
                break


def update_segment(
    segments: List[Dict[str, Any]],
    segment_id: str,
    new_speaker_id: Optional[str] = None,
    new_start: Optional[float] = None,
    new_end: Optional[float] = None,
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    """Allow examiner manual reassignment of speaker labels and boundary corrections."""
    for seg in segments:
        if seg["segment_id"] == segment_id:
            if new_speaker_id is not None:
                seg["speaker_id"] = new_speaker_id
            if new_start is not None:
                seg["start"] = round(float(new_start), 4)
            if new_end is not None:
                seg["end"] = round(float(new_end), 4)
            if seg["end"] <= seg["start"]:
                raise ValueError("Segment end time must be greater than start time.")
            seg["duration"] = round(seg["end"] - seg["start"], 4)
            if notes is not None:
                seg["notes"] = notes
            seg["manually_edited"] = True
            return seg
    raise KeyError(f"Segment not found: {segment_id}")


def export_speaker_segments(
    samples: np.ndarray,
    sample_rate: int,
    segments: List[Dict[str, Any]],
    output_dir: str | Path,
) -> List[Dict[str, Any]]:
    """Export individual speaker segments as WAV files without modifying original audio."""
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    exported = []
    for idx, seg in enumerate(segments, start=1):
        clip = extract_segment(samples, sample_rate, seg["start"], seg["end"])
        safe_spk = seg["speaker_id"].replace(" ", "_")
        fname = f"{safe_spk}_seg{idx:03d}_{seg['start']:.2f}s-{seg['end']:.2f}s.wav"
        fpath = save_wav(out_root / fname, clip, sample_rate)
        exported.append({
            "segment_id": seg["segment_id"],
            "speaker_id": seg["speaker_id"],
            "filepath": str(fpath),
            "start": seg["start"],
            "end": seg["end"],
            "duration": seg["duration"],
            "label": "SEGMENT_FROM_WORKING_COPY",
        })
    return exported


def separate_overlapping_band_filter(
    samples: np.ndarray,
    sample_rate: int,
    output_dir: str | Path,
    role: str,
    low_band_hz: tuple = (80.0, 1200.0),
    high_band_hz: tuple = (1200.0, 3800.0),
) -> Dict[str, Any]:
    """Optional frequency-band assistive separation for overlapping speech.

    Explicitly labeled as ALGORITHMICALLY_PROCESSED_OUTPUT, never original evidence.
    """
    from .audio_processing import apply_butterworth_filter

    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    nyq = sample_rate / 2.0
    low_hi = min(low_band_hz[1], nyq - 50.0)
    high_hi = min(high_band_hz[1], nyq - 50.0)

    low_sig, _ = apply_butterworth_filter(samples, sample_rate, "bandpass", low_band_hz[0], low_hi, order=4)
    high_sig, _ = apply_butterworth_filter(samples, sample_rate, "bandpass", high_band_hz[0], high_hi, order=4)

    low_path = save_wav(out_root / f"{role}_PROCESSED_SEPARATED_low_band.wav", low_sig, sample_rate)
    high_path = save_wav(out_root / f"{role}_PROCESSED_SEPARATED_high_band.wav", high_sig, sample_rate)

    return {
        "status": "ALGORITHMICALLY_PROCESSED_OUTPUT",
        "disclaimer": (
            "Algorithmically processed band-separated audio for listening assistance ONLY. "
            "NOT original evidence; do NOT use for formant (F1/F2/F3) measurements."
        ),
        "outputs": [str(low_path), str(high_path)],
    }
