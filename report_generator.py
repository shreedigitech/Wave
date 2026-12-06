"""Forensic Examination Word Report (.docx) Generator using python-docx.

Inserts actual metadata, SHA-256 hashes, waveforms, spectrograms, formant graphs,
speaker segments, Marathi transcripts, clue-word tables, LPC parameters, and audit log.
Never fabricates measurements or forensic conclusions.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

from .config import SOFTWARE_NAME, SOFTWARE_VERSION


def _add_styled_table(doc: Document, headers: List[str], rows: List[List[Any]]) -> None:
    table = doc.add_table(rows=1, cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"
    hdr_cells = table.rows[0].cells
    for i, h in enumerate(headers):
        hdr_cells[i].text = str(h)
        for p in hdr_cells[i].paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(9)
    for row in rows:
        cells = table.add_row().cells
        for i, val in enumerate(row):
            cells[i].text = "" if val is None else str(val)
            for p in cells[i].paragraphs:
                for r in p.runs:
                    r.font.size = Pt(8.5)
    doc.add_paragraph("")


def generate_forensic_docx_report(
    out_path: str | Path,
    case_metadata: Dict[str, Any],
    evidence_q: Optional[Dict[str, Any]],
    evidence_c: Optional[Dict[str, Any]],
    q_segments: List[Dict[str, Any]],
    c_segments: List[Dict[str, Any]],
    q_transcript: List[Dict[str, Any]],
    c_transcript: List[Dict[str, Any]],
    clue_words: List[Dict[str, Any]],
    qc_comparisons: List[Dict[str, Any]],
    formant_results: List[Dict[str, Any]],
    examiner_notes: Dict[str, str],
    audit_log: List[Dict[str, Any]],
    figure_paths: Optional[Dict[str, str | Path]] = None,
) -> Path:
    """Generate and save a complete forensic examination Word report (.docx)."""
    doc = Document()
    figs = figure_paths or {}

    # Base style
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)

    # 1. Title Page
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = title_p.add_run("FORENSIC AUDIO EXAMINATION & VOICE COMPARISON REPORT\n")
    r.bold = True
    r.font.size = Pt(18)
    r.font.color.rgb = RGBColor(15, 23, 42)

    sub_p = doc.add_paragraph()
    sub_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sr = sub_p.add_run(
        f"Marathi Speech Analysis, Clue-Word Comparison & Acoustic Formant Examination\n"
        f"Generated with {SOFTWARE_NAME} v{SOFTWARE_VERSION}"
    )
    sr.font.size = Pt(11)
    sr.font.color.rgb = RGBColor(51, 65, 85)

    doc.add_paragraph("")

    # Case Details Table
    doc.add_heading("1. Case & Administrative Details", level=1)
    _add_styled_table(
        doc,
        ["Field", "Details"],
        [
            ["Case Number", case_metadata.get("case_number", "")],
            ["Police Station", case_metadata.get("police_station", "")],
            ["Crime / FIR Number", case_metadata.get("crime_number", "")],
            ["Exhibit Number(s)", case_metadata.get("exhibit_number", "")],
            ["Examiner Name", case_metadata.get("examiner_name", "")],
            ["Examination Date", case_metadata.get("examination_date", "")],
            ["Report Generated (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")],
        ],
    )

    # 2. Objective & Methodology
    doc.add_heading("2. Objective of Examination & Methodology", level=1)
    doc.add_paragraph(
        examiner_notes.get(
            "objective",
            "To examine the Questioned (Q) and Control (C) audio exhibits, preserve forensic integrity "
            "via SHA-256 hashing, perform speaker segmentation, Marathi speech transcription, clue-word "
            "extraction, auditory/visual comparison, and acoustic formant (F1/F2/F3) measurement.",
        )
    )
    doc.add_paragraph(
        f"Software & Tools Used: {SOFTWARE_NAME} v{SOFTWARE_VERSION} (Python/SciPy/NumPy LPC & DSP, "
        "Web Audio Waveform Workspace, optional Faster-Whisper Marathi ASR, optional Pyannote diarization, "
        "optional GoldWave and PENTAX Multi-Speech V4 verification workflow)."
    )

    # 3. Description of Exhibits & SHA-256 Hashes
    doc.add_heading("3. Description of Exhibits & Forensic Integrity (SHA-256)", level=1)
    exhibit_rows = []
    for role_lbl, ev in [("Questioned (Q)", evidence_q), ("Control (C)", evidence_c)]:
        if ev:
            exhibit_rows.append([
                role_lbl,
                ev.get("original_filename", ""),
                f"{ev.get('sample_rate', '')} Hz / {ev.get('bit_depth', '')}-bit / {ev.get('channels', '')} ch",
                f"{ev.get('duration_sec', 0):.3f} s",
                ev.get("sha256_original", ""),
            ])
        else:
            exhibit_rows.append([role_lbl, "Not Imported", "-", "-", "-"])
    _add_styled_table(
        doc,
        ["Exhibit", "Original Filename", "Audio Properties", "Duration", "SHA-256 Hash"],
        exhibit_rows,
    )

    # 4. Waveforms
    doc.add_heading("4. Questioned (Q) & Control (C) Waveforms", level=1)
    for key, caption in [("q_waveform", "Figure 1: Questioned (Q) Recording Waveform"),
                         ("c_waveform", "Figure 2: Control (C) Recording Waveform")]:
        p = figs.get(key)
        if p and Path(p).is_file():
            doc.add_picture(str(p), width=Inches(6.2))
            cap = doc.add_paragraph(caption)
            cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cap.runs[0].italic = True
            cap.runs[0].font.size = Pt(9)

    # 5. Speaker Segmentation Results
    doc.add_heading("5. Speaker Segmentation & Diarization Results", level=1)
    seg_rows = [
        [s.get("role", ""), s.get("speaker_id", ""), s.get("start", ""), s.get("end", ""),
         s.get("duration", ""), s.get("method", ""), "Yes" if s.get("overlapping") else "No"]
        for s in (q_segments + c_segments)
    ]
    if seg_rows:
        _add_styled_table(
            doc,
            ["Source", "Speaker ID", "Start (s)", "End (s)", "Duration (s)", "Method", "Overlap"],
            seg_rows,
        )
    else:
        doc.add_paragraph("No speaker segments recorded.")

    # 6. Marathi Speech Transcription
    doc.add_heading("6. Marathi Transcription (Word-Level Timestamps)", level=1)
    tr_rows = [
        [w.get("role", ""), w.get("speaker_id", ""), w.get("word", ""),
         w.get("start", ""), w.get("end", ""), w.get("duration", ""), w.get("confidence", "Manual")]
        for w in (q_transcript + c_transcript)
    ]
    if tr_rows:
        _add_styled_table(
            doc,
            ["Source", "Speaker", "Word (Devanagari)", "Start (s)", "End (s)", "Duration (s)", "Confidence"],
            tr_rows[:250],
        )
    else:
        doc.add_paragraph("No Marathi transcript entries recorded.")

    # 7. Clue-Word Extraction & Q/C Comparison
    doc.add_heading("7. Clue-Word Extraction & Q/C Comparison", level=1)
    cw_rows = [
        [c.get("source", ""), c.get("speaker_id", ""), c.get("clue_word", ""),
         c.get("matched_text", ""), c.get("start", ""), c.get("end", ""),
         c.get("duration", ""), c.get("verification", "Pending"), c.get("examiner_observation", "")]
        for c in clue_words
    ]
    if cw_rows:
        _add_styled_table(
            doc,
            ["Source", "Speaker", "Target Word", "Matched", "Start (s)", "End (s)", "Duration (s)", "Verification", "Observation"],
            cw_rows,
        )
    else:
        doc.add_paragraph("No clue words extracted.")

    if qc_comparisons:
        doc.add_heading("7.1 Side-by-Side Q/C Clue-Word Pairs", level=2)
        comp_rows = [
            [p.get("word", ""), p.get("q_speaker", ""), f"{p.get('q_start', '')}-{p.get('q_end', '')} s",
             p.get("c_speaker", ""), f"{p.get('c_start', '')}-{p.get('c_end', '')} s", p.get("observation", "")]
            for p in qc_comparisons
        ]
        _add_styled_table(
            doc,
            ["Word", "Q Speaker", "Q Interval", "C Speaker", "C Interval", "Examiner Observation"],
            comp_rows,
        )

    # 8. Acoustic Formant Analysis (F1, F2, F3) & Spectrograms
    doc.add_heading("8. Spectrograms & Formant Frequency Analysis (F1, F2, F3)", level=1)
    for key, caption in [("q_spectrogram", "Figure 3: Questioned (Q) Spectrogram with Formant Tracks"),
                         ("c_spectrogram", "Figure 4: Control (C) Spectrogram with Formant Tracks"),
                         ("formant_comparison", "Figure 5: Q vs C Formant Frequency Comparison")]:
        p = figs.get(key)
        if p and Path(p).is_file():
            doc.add_picture(str(p), width=Inches(6.0))
            cap = doc.add_paragraph(caption)
            cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cap.runs[0].italic = True
            cap.runs[0].font.size = Pt(9)

    if formant_results:
        for fr in formant_results:
            doc.add_paragraph(f"Segment / Word: {fr.get('label', 'N/A')}")
            cfg = fr.get("q_config", {})
            doc.add_paragraph(
                f"LPC Parameters: Target SR={cfg.get('target_sr', '')} Hz, "
                f"Pre-emphasis={cfg.get('pre_emphasis', '')}, LPC Order={cfg.get('lpc_order', '')}, "
                f"Frame={cfg.get('frame_length_ms', '')} ms, Shift={cfg.get('frame_shift_ms', '')} ms, "
                f"Max Formant={cfg.get('max_formant_hz', '')} Hz."
            )
            f_rows = [
                [r["parameter"], r.get("q_median_hz", ""), r.get("c_median_hz", ""), r.get("difference_hz", "")]
                for r in fr.get("comparison_table", [])
            ]
            _add_styled_table(doc, ["Parameter", "Q Median (Hz)", "C Median (Hz)", "Difference (Q - C) Hz"], f_rows)
    else:
        doc.add_paragraph("No formant comparisons recorded.")

    # 9. Processing History / Forensic Audit Log
    doc.add_heading("9. Processing History & Chain of Operations", level=1)
    log_rows = [
        [a.get("timestamp_utc", ""), a.get("operation", ""), a.get("target", ""),
         a.get("output_label", ""), str(a.get("parameters", {}))[:120]]
        for a in audit_log
    ]
    if log_rows:
        _add_styled_table(doc, ["UTC Timestamp", "Operation", "Target", "Output Label", "Parameters"], log_rows)
    else:
        doc.add_paragraph("No processing operations logged.")

    # 10. Examiner Observations & Limitations
    doc.add_heading("10. Examiner Observations & Methodological Limitations", level=1)
    doc.add_paragraph(f"Similarities Observed: {examiner_notes.get('similarities', '[To be completed by Examiner]')}")
    doc.add_paragraph(f"Differences Observed: {examiner_notes.get('differences', '[To be completed by Examiner]')}")
    doc.add_paragraph(f"Unclear Portions: {examiner_notes.get('unclear_portions', '[To be completed by Examiner]')}")
    doc.add_paragraph(
        f"Limitations & Recording-Channel Factors: "
        f"{examiner_notes.get('limitations', 'ASR, automatic diarization, source separation, and LPC formant tracking are affected by noise, reverberation, telephone bandwidth compression (300-3400 Hz), and overlapping speech. F1/F2/F3 values alone cannot establish definitive speaker identity.')}"
    )

    # 11. Conclusion (Strictly Blank for Examiner Completion)
    doc.add_heading("11. Forensic Conclusion (For Examiner Completion)", level=1)
    doc.add_paragraph(
        examiner_notes.get(
            "conclusion",
            "[EXAMINER TO COMPLETE: This software is an examination-support tool and does not "
            "automatically generate a speaker-identification opinion or conclusion.]",
        )
    )

    doc.add_paragraph("\n\n________________________________________          ________________________")
    doc.add_paragraph("Signature & Name of Forensic Audio Examiner          Date & Laboratory Seal")

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out
