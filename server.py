"""Local Windows 11 FastAPI Backend for the Marathi Forensic Audio Examination System.

Run locally with:
    uvicorn backend.server:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import shutil
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .asr_marathi import HAS_FASTER_WHISPER, transcribe_marathi
from .audio_io import extract_segment, load_audio, save_wav
from .audio_processing import (
    apply_butterworth_filter,
    detect_voice_activity,
    normalize_audio,
    save_spectrogram_plot,
    save_waveform_plot,
    spectral_noise_reduction,
)
from .clue_words import export_clue_word_clip, search_clue_words
from .config import SOFTWARE_NAME, SOFTWARE_VERSION, load_config
from .diarization import HAS_PYANNOTE, run_diarization
from .evidence_manager import ForensicCaseManager
from .export_manager import create_case_zip, export_csv, export_json
from .formant_analysis import (
    FormantConfig,
    analyze_formants,
    compare_qc_formants,
    save_formant_comparison_plot,
)
from .goldwave_bridge import detect_goldwave, open_in_goldwave
from .multispeech_workflow import generate_multispeech_package
from .report_generator import generate_forensic_docx_report

cfg = load_config()
app = FastAPI(title=SOFTWARE_NAME, version=SOFTWARE_VERSION)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

CASES: Dict[str, ForensicCaseManager] = {}


def _get_case(case_id: str) -> ForensicCaseManager:
    if case_id not in CASES:
        CASES[case_id] = ForensicCaseManager(case_id, cfg["workspace_root"])
    return CASES[case_id]


@app.get("/api/health")
def health() -> Dict[str, Any]:
    gw = detect_goldwave(cfg.get("goldwave_custom_path", ""), cfg.get("goldwave_paths"))
    return {
        "status": "ok",
        "software": SOFTWARE_NAME,
        "version": SOFTWARE_VERSION,
        "capabilities": {
            "faster_whisper_marathi": HAS_FASTER_WHISPER,
            "pyannote_diarization": HAS_PYANNOTE,
            "goldwave_detected": gw["available"],
            "goldwave_path": gw["executable_path"],
            "docx_reporting": True,
            "lpc_formants": True,
        },
    }


@app.post("/api/cases/{case_id}/import/{role}")
async def import_evidence_endpoint(
    case_id: str,
    role: str,
    file: UploadFile = File(...),
    exhibit_label: str = Form(""),
) -> Dict[str, Any]:
    cm = _get_case(case_id)
    with tempfile.NamedTemporaryFile(delete=False, suffix=Path(file.filename or "audio.wav").suffix) as tmp:
        shutil.copyfileobj(file.file, tmp)
        tmp_path = Path(tmp.name)
    try:
        # Preserve original filename in a temp subdir
        named_dir = Path(tempfile.mkdtemp())
        named_path = named_dir / (file.filename or f"{role}.wav")
        shutil.move(str(tmp_path), str(named_path))
        rec = cm.import_evidence(role, named_path, exhibit_label=exhibit_label)
        return {"evidence": asdict(rec)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


@app.post("/api/cases/{case_id}/diarize/{role}")
def diarize_endpoint(case_id: str, role: str, num_speakers: Optional[int] = None) -> Dict[str, Any]:
    cm = _get_case(case_id)
    role = role.upper()
    if role not in cm.evidence:
        raise HTTPException(status_code=404, detail=f"Evidence '{role}' not imported.")
    ev = cm.evidence[role]
    samples, meta = load_audio(ev.working_copy_path)
    res = run_diarization(ev.working_copy_path, samples, meta.sample_rate, role, num_speakers=num_speakers)
    cm.log_operation("DIARIZATION", role, {"method": res["method"], "num_speakers": num_speakers}, "ANALYSIS_RESULT")
    return res


@app.post("/api/cases/{case_id}/transcribe/{role}")
def transcribe_endpoint(
    case_id: str,
    role: str,
    model_size: str = "medium",
    speaker_segments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    cm = _get_case(case_id)
    role = role.upper()
    if role not in cm.evidence:
        raise HTTPException(status_code=404, detail=f"Evidence '{role}' not imported.")
    ev = cm.evidence[role]
    res = transcribe_marathi(ev.working_copy_path, role, speaker_segments=speaker_segments, model_size=model_size)
    cm.log_operation("MARATHI_ASR", role, {"model_size": model_size, "available": res["available"]}, "ANALYSIS_RESULT")
    return res


class FormantRequest(BaseModel):
    role: str
    start_sec: float
    end_sec: float
    target_sr: int = 10000
    pre_emphasis: float = 0.97
    lpc_order: int = 12
    frame_length_ms: float = 25.0
    frame_shift_ms: float = 10.0
    max_formant_hz: float = 5000.0


@app.post("/api/cases/{case_id}/formants")
def formants_endpoint(case_id: str, req: FormantRequest) -> Dict[str, Any]:
    cm = _get_case(case_id)
    role = req.role.upper()
    if role not in cm.evidence:
        raise HTTPException(status_code=404, detail=f"Evidence '{role}' not imported.")
    ev = cm.evidence[role]
    samples, meta = load_audio(ev.working_copy_path)
    seg = extract_segment(samples, meta.sample_rate, req.start_sec, req.end_sec)
    fcfg = FormantConfig(
        target_sr=req.target_sr,
        pre_emphasis=req.pre_emphasis,
        lpc_order=req.lpc_order,
        frame_length_ms=req.frame_length_ms,
        frame_shift_ms=req.frame_shift_ms,
        max_formant_hz=req.max_formant_hz,
    )
    res = analyze_formants(seg, meta.sample_rate, config=fcfg, start_offset_sec=req.start_sec)
    cm.log_operation("FORMANT_LPC", role, {"start": req.start_sec, "end": req.end_sec, "lpc_order": req.lpc_order}, "ANALYSIS_RESULT")
    return res


class GoldWaveLaunchRequest(BaseModel):
    role: str
    start_sec: float
    end_sec: float
    custom_exe_path: str = ""


@app.post("/api/cases/{case_id}/goldwave/open")
def goldwave_open_endpoint(case_id: str, req: GoldWaveLaunchRequest) -> Dict[str, Any]:
    cm = _get_case(case_id)
    role = req.role.upper()
    if role not in cm.evidence:
        raise HTTPException(status_code=404, detail=f"Evidence '{role}' not imported.")
    ev = cm.evidence[role]
    samples, meta = load_audio(ev.working_copy_path)
    seg = extract_segment(samples, meta.sample_rate, req.start_sec, req.end_sec)
    wav_path = save_wav(
        cm.subdirs["clue_words"] / f"{role}_goldwave_{req.start_sec:.2f}s-{req.end_sec:.2f}s.wav",
        seg, meta.sample_rate,
    )
    gw = detect_goldwave(req.custom_exe_path or cfg.get("goldwave_custom_path", ""), cfg.get("goldwave_paths"))
    if not gw["available"]:
        return {"launched": False, "exported_wav": str(wav_path), "error": gw["message"]}
    return open_in_goldwave(wav_path, gw["executable_path"])


class ReportRequest(BaseModel):
    case_metadata: Dict[str, Any] = {}
    q_segments: List[Dict[str, Any]] = []
    c_segments: List[Dict[str, Any]] = []
    q_transcript: List[Dict[str, Any]] = []
    c_transcript: List[Dict[str, Any]] = []
    clue_words: List[Dict[str, Any]] = []
    qc_comparisons: List[Dict[str, Any]] = []
    formant_results: List[Dict[str, Any]] = []
    examiner_notes: Dict[str, str] = {}


@app.post("/api/cases/{case_id}/report/docx")
def generate_report_endpoint(case_id: str, req: ReportRequest):
    cm = _get_case(case_id)
    cm.case_metadata.update(req.case_metadata)
    figs: Dict[str, Path] = {}
    for role, key, col in [("Q", "q_waveform", "#38bdf8"), ("C", "c_waveform", "#34d399")]:
        if role in cm.evidence:
            samples, meta = load_audio(cm.evidence[role].working_copy_path)
            figs[key] = save_waveform_plot(
                samples, meta.sample_rate,
                cm.subdirs["waveforms"] / f"{role}_waveform.png",
                title=f"{role} Exhibit Waveform — {meta.filename}", color=col,
            )
            figs[f"{role.lower()}_spectrogram"] = save_spectrogram_plot(
                samples, meta.sample_rate,
                cm.subdirs["spectrograms"] / f"{role}_spectrogram.png",
                title=f"{role} Exhibit Spectrogram — {meta.filename}",
            )

    out_docx = cm.subdirs["reports"] / f"{case_id}_Forensic_Audio_Report.docx"
    generate_forensic_docx_report(
        out_path=out_docx,
        case_metadata=cm.case_metadata,
        evidence_q=asdict(cm.evidence["Q"]) if "Q" in cm.evidence else None,
        evidence_c=asdict(cm.evidence["C"]) if "C" in cm.evidence else None,
        q_segments=req.q_segments,
        c_segments=req.c_segments,
        q_transcript=req.q_transcript,
        c_transcript=req.c_transcript,
        clue_words=req.clue_words,
        qc_comparisons=req.qc_comparisons,
        formant_results=req.formant_results,
        examiner_notes=req.examiner_notes,
        audit_log=[asdict(a) for a in cm.audit_log],
        figure_paths=figs,
    )
    return FileResponse(
        path=str(out_docx),
        filename=out_docx.name,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
