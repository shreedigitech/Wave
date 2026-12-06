"""Case Export Manager: CSV, JSON, TXT, WAV, PNG, DOCX, and structured ZIP archive.

Excludes Original_Reference/ from ZIP exports unless explicitly selected by the examiner.
"""
from __future__ import annotations

import csv
import json
import zipfile
from pathlib import Path
from typing import Any, Dict, List


def export_csv(filepath: str | Path, fieldnames: List[str], rows: List[Dict[str, Any]]) -> Path:
    out = Path(filepath)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
    return out


def export_json(filepath: str | Path, data: Any) -> Path:
    out = Path(filepath)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    return out


def export_txt_notes(filepath: str | Path, case_metadata: Dict[str, Any], notes: Dict[str, str]) -> Path:
    out = Path(filepath)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "FORENSIC AUDIO EXAMINATION NOTES",
        "=" * 60,
        f"Case Number: {case_metadata.get('case_number', '')}",
        f"Police Station: {case_metadata.get('police_station', '')}",
        f"Crime Number: {case_metadata.get('crime_number', '')}",
        f"Examiner: {case_metadata.get('examiner_name', '')}",
        f"Date: {case_metadata.get('examination_date', '')}",
        "=" * 60,
        "",
    ]
    for k, v in notes.items():
        lines.append(f"[{k.upper()}]")
        lines.append(v or "(Not entered)")
        lines.append("")
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def create_case_zip(
    case_dir: str | Path,
    zip_path: str | Path,
    include_original_audio: bool = False,
) -> Path:
    """Package case outputs into a structured ZIP archive.

    Original_Reference/ and Working_Copies/ are excluded by default per forensic policy.
    """
    cdir = Path(case_dir)
    zpath = Path(zip_path)
    zpath.parent.mkdir(parents=True, exist_ok=True)

    excluded_dirs = {"Working_Copies"}
    if not include_original_audio:
        excluded_dirs.add("Original_Reference")

    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(cdir.rglob("*")):
            if file_path.is_dir():
                continue
            rel = file_path.relative_to(cdir)
            if rel.parts and rel.parts[0] in excluded_dirs:
                continue
            if file_path.resolve() == zpath.resolve():
                continue
            zf.write(file_path, arcname=str(Path(cdir.name) / rel))
    return zpath
