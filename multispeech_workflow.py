"""PENTAX Multi-Speech V4 Forensic Workflow Support Module.

Prepares standardized 16-bit PCM WAV clue-word clips, CSV measurement worksheets,
word-level timestamp sheets, formant verification templates, and documented SOP.
Does NOT falsely claim undocumented direct automation of Multi-Speech V4.
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Dict, List


def generate_multispeech_package(
    output_dir: str | Path,
    case_number: str,
    q_candidates: List[Dict[str, Any]],
    c_candidates: List[Dict[str, Any]],
    formant_rows: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Create CSV worksheets and SOP files ready for PENTAX Multi-Speech V4 analysis."""
    out = Path(output_dir) / "MultiSpeech_V4_Package"
    out.mkdir(parents=True, exist_ok=True)

    # 1. Word-level timestamp sheet
    ts_path = out / f"{case_number}_word_timestamps.csv"
    with ts_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow([
            "Source", "Candidate_ID", "Speaker_ID", "Clue_Word", "Matched_Text",
            "Start_Sec", "End_Sec", "Duration_Sec", "Verification", "WAV_Clip_Path", "Examiner_Notes"
        ])
        for item in q_candidates + c_candidates:
            writer.writerow([
                item.get("source", ""),
                item.get("candidate_id", ""),
                item.get("speaker_id", ""),
                item.get("clue_word", ""),
                item.get("matched_text", ""),
                item.get("start", ""),
                item.get("end", ""),
                item.get("duration", ""),
                item.get("verification", "Pending"),
                item.get("clip_path", ""),
                item.get("examiner_observation", ""),
            ])

    # 2. Formant measurement & Multi-Speech V4 manual verification worksheet
    fmt_path = out / f"{case_number}_multispeech_formant_worksheet.csv"
    with fmt_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow([
            "Clue_Word", "Vowel_Context", "Q_Clip_File", "C_Clip_File",
            "App_Q_F1_Hz", "App_Q_F2_Hz", "App_Q_F3_Hz",
            "App_C_F1_Hz", "App_C_F2_Hz", "App_C_F3_Hz",
            "MSV4_Q_F1_Hz", "MSV4_Q_F2_Hz", "MSV4_Q_F3_Hz",
            "MSV4_C_F1_Hz", "MSV4_C_F2_Hz", "MSV4_C_F3_Hz",
            "LPC_Order_Used", "Channel_Limitation_Note", "Examiner_Verification"
        ])
        for row in (formant_rows or []):
            writer.writerow([
                row.get("clue_word", ""),
                row.get("vowel_context", ""),
                row.get("q_clip", ""),
                row.get("c_clip", ""),
                row.get("q_f1", ""), row.get("q_f2", ""), row.get("q_f3", ""),
                row.get("c_f1", ""), row.get("c_f2", ""), row.get("c_f3", ""),
                "", "", "", "", "", "",
                row.get("lpc_order", 12),
                row.get("channel_note", ""),
                "Pending_MSV4_Verification",
            ])

    # 3. Documented Multi-Speech V4 SOP
    sop_path = out / "PENTAX_MultiSpeech_V4_Workflow_SOP.txt"
    sop_text = f"""PENTAX MULTI-SPEECH V4 FORENSIC EXAMINATION WORKFLOW
Case Number: {case_number}
====================================================================

IMPORTANT NOTICE:
PENTAX Multi-Speech V4 does not expose a documented public automation API.
This package prepares standardized 16-bit PCM WAV clips and CSV verification
worksheets for manual import and independent verification in Multi-Speech V4.

STEP-BY-STEP WORKFLOW:
1. Launch PENTAX Multi-Speech V4 on the Windows 11 laboratory workstation.
2. Open the exported Questioned (Q) clue-word WAV clip in Window A (File -> Load Signal Data).
3. Open the corresponding Control (C) clue-word WAV clip in Window B.
4. Confirm both clips contain acoustically equivalent Marathi phonetic/vowel contexts.
5. Configure Analysis -> Formant History / LPC Options:
   - Match LPC order (typically 10-12 for 10 kHz analysis bandwidth; adjust per speaker).
   - Enable Spectrogram + Formant Tracks overlay.
6. Place cursors on the steady-state vowel nucleus (avoiding transitions, noise, and voiceless regions).
7. Record Multi-Speech V4 numerical F1, F2, F3 values in:
   {fmt_path.name}
8. Cross-check against the Python LPC estimates and note any discrepancies or channel-bandwidth limits.
9. Save Multi-Speech V4 screenshots into the case Spectrograms/ folder if required for court exhibits.
"""
    sop_path.write_text(sop_text, encoding="utf-8")

    return {
        "package_dir": str(out),
        "timestamps_csv": str(ts_path),
        "formant_worksheet_csv": str(fmt_path),
        "sop_txt": str(sop_path),
    }
