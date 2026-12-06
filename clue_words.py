"""Marathi Clue-Word Identification, Extraction, Acoustic Comparison & Verification Module.

- Supports Devanagari Unicode NFC normalization and exact + phonetic/fuzzy candidate search.
- Never automatically marks a clue word as Verified (always starts as 'Pending').
- Extracts exact WAV clips for independent playback and Multi-Speech V4 / GoldWave inspection.
"""
from __future__ import annotations

import unicodedata
import uuid
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from scipy import signal

from .audio_io import extract_segment, save_wav, to_mono


@dataclass
class ClueWordCandidate:
    candidate_id: str
    source: str  # "Q" or "C"
    speaker_id: str
    clue_word: str
    matched_text: str
    start: float
    end: float
    duration: float
    confidence: Optional[float]
    text_similarity: float
    match_type: str  # "EXACT", "FUZZY_DEVANAGARI", "MANUAL"
    verification: str = "Pending"  # "Pending" | "Verified" | "Rejected"
    examiner_observation: str = ""
    clip_path: str = ""


def normalize_devanagari(text: str) -> str:
    """Normalize Devanagari text (NFC, strip punctuation/whitespace and [UNCLEAR] tag)."""
    cleaned = text.replace("[UNCLEAR]", "").strip()
    cleaned = unicodedata.normalize("NFC", cleaned)
    for ch in ".,!?;:\"'()[]।॥-–—":
        cleaned = cleaned.replace(ch, "")
    return cleaned.strip().lower()


def search_clue_words(
    target_word: str,
    transcript_words: List[Dict[str, Any]],
    source: str,
    fuzzy_threshold: float = 0.72,
) -> List[Dict[str, Any]]:
    """Search Q or C transcript for target Marathi clue word (exact + fuzzy Devanagari)."""
    norm_target = normalize_devanagari(target_word)
    if not norm_target:
        raise ValueError("Target clue word cannot be empty.")

    candidates: List[Dict[str, Any]] = []
    for tok in transcript_words:
        norm_tok = normalize_devanagari(tok.get("word", ""))
        if not norm_tok:
            continue
        if norm_tok == norm_target:
            sim = 1.0
            mtype = "EXACT"
        elif norm_target in norm_tok or norm_tok in norm_target:
            sim = round(SequenceMatcher(None, norm_target, norm_tok).ratio(), 4)
            mtype = "SUBSTRING_DEVANAGARI"
        else:
            sim = round(SequenceMatcher(None, norm_target, norm_tok).ratio(), 4)
            if sim < fuzzy_threshold:
                continue
            mtype = "FUZZY_DEVANAGARI"

        cand = ClueWordCandidate(
            candidate_id=f"{source.upper()}_CW_{uuid.uuid4().hex[:8]}",
            source=source.upper(),
            speaker_id=tok.get("speaker_id", f"{source.upper()} Speaker Unassigned"),
            clue_word=target_word.strip(),
            matched_text=tok.get("word", ""),
            start=round(float(tok["start"]), 4),
            end=round(float(tok["end"]), 4),
            duration=round(float(tok["end"]) - float(tok["start"]), 4),
            confidence=tok.get("confidence"),
            text_similarity=sim,
            match_type=mtype,
            verification="Pending",  # NEVER auto-verified
        )
        candidates.append(asdict(cand))

    candidates.sort(key=lambda c: (c["start"]))
    return candidates


def compute_acoustic_envelope_similarity(
    clip_q: np.ndarray,
    sr_q: int,
    clip_c: np.ndarray,
    sr_c: int,
) -> Dict[str, Any]:
    """Compute secondary spectral-envelope cosine similarity between two word clips.

    Explicitly NOT a speaker-identification metric; serves only as a coarse acoustic
    screening aid alongside phonetic and formant examination.
    """
    q_m = to_mono(clip_q)
    c_m = to_mono(clip_c)
    if len(q_m) < 32 or len(c_m) < 32:
        return {"spectral_cosine_similarity": None, "note": "Clip too short for spectral comparison."}

    fq, pq = signal.welch(q_m, fs=sr_q, nperseg=min(256, len(q_m)))
    fc, pc = signal.welch(c_m, fs=sr_c, nperseg=min(256, len(c_m)))
    grid = np.linspace(100.0, min(3500.0, sr_q / 2.0, sr_c / 2.0), 64)
    vq = np.log10(np.interp(grid, fq, pq) + 1e-12)
    vc = np.log10(np.interp(grid, fc, pc) + 1e-12)
    vq -= np.mean(vq)
    vc -= np.mean(vc)
    denom = float(np.linalg.norm(vq) * np.linalg.norm(vc))
    cos = float(np.dot(vq, vc) / denom) if denom > 1e-12 else 0.0
    return {
        "spectral_cosine_similarity": round(cos, 4),
        "note": "Coarse spectral screening indicator only; not a speaker identification metric.",
    }


def export_clue_word_clip(
    samples: np.ndarray,
    sample_rate: int,
    candidate: Dict[str, Any],
    output_dir: str | Path,
    context_pad_sec: float = 0.0,
) -> Path:
    """Export an individual clue-word clip as 16-bit PCM WAV."""
    start = max(0.0, candidate["start"] - context_pad_sec)
    end = min(samples.shape[0] / sample_rate, candidate["end"] + context_pad_sec)
    clip = extract_segment(samples, sample_rate, start, end)
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    safe_spk = candidate["speaker_id"].replace(" ", "_")
    suffix = f"_ctx{context_pad_sec:.2f}s" if context_pad_sec > 0 else ""
    fname = f"{candidate['source']}_{safe_spk}_{candidate['candidate_id']}_{candidate['start']:.2f}s-{candidate['end']:.2f}s{suffix}.wav"
    fpath = save_wav(out_root / fname, clip, sample_rate)
    if context_pad_sec == 0.0:
        candidate["clip_path"] = str(fpath)
    return fpath


def set_verification_status(
    candidate: Dict[str, Any],
    status: str,
    observation: Optional[str] = None,
    new_start: Optional[float] = None,
    new_end: Optional[float] = None,
    corrected_word: Optional[str] = None,
) -> Dict[str, Any]:
    """Examiner-controlled verification, boundary adjustment, and observation logging."""
    if status not in ("Pending", "Verified", "Rejected"):
        raise ValueError("Verification status must be 'Pending', 'Verified', or 'Rejected'.")
    candidate["verification"] = status
    if observation is not None:
        candidate["examiner_observation"] = observation
    if new_start is not None:
        candidate["start"] = round(float(new_start), 4)
    if new_end is not None:
        candidate["end"] = round(float(new_end), 4)
    if candidate["end"] <= candidate["start"]:
        raise ValueError("End time must exceed start time.")
    candidate["duration"] = round(candidate["end"] - candidate["start"], 4)
    if corrected_word is not None:
        candidate["matched_text"] = corrected_word.strip()
    return candidate
