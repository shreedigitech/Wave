"""Marathi Speech-to-Text Transcription Module (Devanagari + Word-Level Timestamps).

Uses faster-whisper (Whisper multilingual) with language='mr' when installed.
Never fabricates words or timestamps. Segments below the confidence threshold
are explicitly flagged as [UNCLEAR] for manual examiner transcription.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from faster_whisper import WhisperModel
    HAS_FASTER_WHISPER = True
except ImportError:
    WhisperModel = None
    HAS_FASTER_WHISPER = False


@dataclass
class WordToken:
    word_id: str
    role: str
    speaker_id: str
    word: str
    start: float
    end: float
    duration: float
    confidence: Optional[float]
    unclear: bool = False
    manually_corrected: bool = False
    original_asr_word: str = ""


def _match_speaker(start: float, end: float, speaker_segments: List[Dict[str, Any]], role: str) -> str:
    mid = 0.5 * (start + end)
    best_spk = f"{role} Speaker Unassigned"
    best_overlap = 0.0
    for seg in speaker_segments:
        ov = max(0.0, min(end, seg["end"]) - max(start, seg["start"]))
        if ov > best_overlap:
            best_overlap = ov
            best_spk = seg["speaker_id"]
        elif seg["start"] <= mid <= seg["end"] and best_overlap == 0.0:
            best_spk = seg["speaker_id"]
    return best_spk


def transcribe_marathi(
    audio_path: str | Path,
    role: str,
    speaker_segments: Optional[List[Dict[str, Any]]] = None,
    model_size: str = "medium",
    device: str = "auto",
    compute_type: str = "int8",
    low_confidence_threshold: float = 0.45,
) -> Dict[str, Any]:
    """Transcribe Marathi speech in Devanagari with word-level timestamps."""
    role = role.upper()
    spk_segs = speaker_segments or []

    if not HAS_FASTER_WHISPER:
        return {
            "role": role,
            "engine": "faster-whisper",
            "available": False,
            "error": (
                "faster-whisper is not installed in this Python environment. "
                "Install with: pip install faster-whisper. Manual Marathi transcription remains available."
            ),
            "words": [],
            "segments": [],
        }

    model = WhisperModel(model_size, device=device, compute_type=compute_type)
    segments_iter, info = model.transcribe(
        str(audio_path),
        language="mr",
        task="transcribe",
        word_timestamps=True,
        vad_filter=True,
    )

    words_out: List[Dict[str, Any]] = []
    segs_out: List[Dict[str, Any]] = []
    idx = 0
    for s_idx, seg in enumerate(segments_iter, start=1):
        seg_spk = _match_speaker(seg.start, seg.end, spk_segs, role)
        segs_out.append({
            "segment_index": s_idx,
            "speaker_id": seg_spk,
            "text": seg.text.strip(),
            "start": round(float(seg.start), 4),
            "end": round(float(seg.end), 4),
            "duration": round(float(seg.end - seg.start), 4),
            "avg_logprob": round(float(getattr(seg, "avg_logprob", 0.0)), 4),
        })
        if seg.words:
            for w in seg.words:
                idx += 1
                prob = float(getattr(w, "probability", 0.0))
                w_start = round(float(w.start), 4)
                w_end = round(float(w.end), 4)
                is_unclear = prob < low_confidence_threshold
                word_text = w.word.strip()
                tok = WordToken(
                    word_id=f"{role}_W{idx:05d}",
                    role=role,
                    speaker_id=_match_speaker(w_start, w_end, spk_segs, role),
                    word=word_text if not is_unclear else f"{word_text} [UNCLEAR]",
                    start=w_start,
                    end=w_end,
                    duration=round(max(0.0, w_end - w_start), 4),
                    confidence=round(prob, 4),
                    unclear=is_unclear,
                    manually_corrected=False,
                    original_asr_word=word_text,
                )
                words_out.append(asdict(tok))

    return {
        "role": role,
        "engine": f"faster-whisper ({model_size})",
        "available": True,
        "detected_language": getattr(info, "language", "mr"),
        "language_probability": round(float(getattr(info, "language_probability", 0.0)), 4),
        "low_confidence_threshold": low_confidence_threshold,
        "words": words_out,
        "segments": segs_out,
        "forensic_note": (
            "Automatic Marathi ASR output may contain errors on noisy, telephone-band, or "
            "dialectal speech. Examiner must verify every transcript entry and word timestamp."
        ),
    }


def add_manual_word(
    words: List[Dict[str, Any]],
    role: str,
    speaker_id: str,
    word: str,
    start: float,
    end: float,
) -> Dict[str, Any]:
    """Add an examiner-transcribed Marathi word with exact manually verified timestamps."""
    if end <= start:
        raise ValueError("Word end time must be strictly greater than start time.")
    tok = WordToken(
        word_id=f"{role.upper()}_MW{len(words) + 1:05d}",
        role=role.upper(),
        speaker_id=speaker_id,
        word=word.strip(),
        start=round(float(start), 4),
        end=round(float(end), 4),
        duration=round(float(end - start), 4),
        confidence=None,
        unclear=False,
        manually_corrected=True,
        original_asr_word="",
    )
    entry = asdict(tok)
    words.append(entry)
    words.sort(key=lambda x: x["start"])
    return entry
