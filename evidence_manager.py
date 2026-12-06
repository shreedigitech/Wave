"""Forensic evidence integrity manager: SHA-256 hashing, read-only preservation, working copies, audit logs."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .audio_io import AudioMetadata, load_audio
from .config import SOFTWARE_NAME, SOFTWARE_VERSION


def compute_sha256(filepath: str | Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with Path(filepath).open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


@dataclass
class AuditEntry:
    timestamp_utc: str
    operation: str
    target: str
    parameters: Dict[str, Any]
    output_label: str = "ORIGINAL_UNMODIFIED"
    examiner_note: str = ""


@dataclass
class EvidenceRecord:
    role: str  # "Q" or "C"
    exhibit_label: str
    original_filename: str
    original_path: str
    working_copy_path: str
    sha256_original: str
    sha256_working_copy: str
    file_size_bytes: int
    sample_rate: int
    bit_depth: int
    channels: int
    duration_sec: float
    format_name: str
    imported_utc: str
    is_processed: bool = False


class ForensicCaseManager:
    """Manages a single forensic examination case while preserving original evidence."""

    def __init__(self, case_id: str, workspace_root: str | Path):
        self.case_id = case_id
        self.case_dir = Path(workspace_root) / case_id
        self.subdirs = {
            "original": self.case_dir / "Original_Reference",
            "working": self.case_dir / "Working_Copies",
            "processed": self.case_dir / "Processed_Audio",
            "speakers": self.case_dir / "Speaker_Segments",
            "clue_words": self.case_dir / "Clue_Words",
            "waveforms": self.case_dir / "Waveforms",
            "spectrograms": self.case_dir / "Spectrograms",
            "formants": self.case_dir / "Formant_Analysis",
            "reports": self.case_dir / "Reports",
            "exported": self.case_dir / "Exported_Data",
        }
        for p in self.subdirs.values():
            p.mkdir(parents=True, exist_ok=True)

        self.evidence: Dict[str, EvidenceRecord] = {}
        self.audit_log: List[AuditEntry] = []
        self.case_metadata: Dict[str, Any] = {
            "case_number": case_id,
            "police_station": "",
            "crime_number": "",
            "examiner_name": "",
            "examination_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "exhibit_number": "",
            "software_name": SOFTWARE_NAME,
            "software_version": SOFTWARE_VERSION,
        }

    def log_operation(
        self,
        operation: str,
        target: str,
        parameters: Dict[str, Any],
        output_label: str = "PROCESSED",
        examiner_note: str = "",
    ) -> AuditEntry:
        entry = AuditEntry(
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            operation=operation,
            target=target,
            parameters=parameters,
            output_label=output_label,
            examiner_note=examiner_note,
        )
        self.audit_log.append(entry)
        self._save_audit_log()
        return entry

    def _save_audit_log(self) -> None:
        log_path = self.subdirs["exported"] / "forensic_audit_log.json"
        with log_path.open("w", encoding="utf-8") as f:
            json.dump([asdict(e) for e in self.audit_log], f, indent=2, ensure_ascii=False)

    def import_evidence(
        self,
        role: str,
        source_path: str | Path,
        exhibit_label: str = "",
    ) -> EvidenceRecord:
        role = role.upper()
        if role not in ("Q", "C"):
            raise ValueError("Role must be 'Q' (Questioned) or 'C' (Control).")

        src = Path(source_path)
        if not src.exists():
            raise FileNotFoundError(f"Source evidence file not found: {src}")

        sha_orig = compute_sha256(src)
        orig_copy = self.subdirs["original"] / f"{role}_ORIGINAL_{src.name}"
        if orig_copy.exists():
            os.chmod(orig_copy, stat.S_IWRITE | stat.S_IREAD)
        shutil.copy2(src, orig_copy)
        # Mark preserved original copy read-only to prevent accidental overwrite
        os.chmod(orig_copy, stat.S_IREAD)

        working_copy = self.subdirs["working"] / f"{role}_WORKING_{src.name}"
        shutil.copy2(src, working_copy)
        sha_work = compute_sha256(working_copy)

        if sha_orig != sha_work:
            raise RuntimeError("Forensic integrity error: working copy SHA-256 mismatch!")

        _, meta = load_audio(working_copy)
        rec = EvidenceRecord(
            role=role,
            exhibit_label=exhibit_label or f"Exhibit_{role}",
            original_filename=src.name,
            original_path=str(orig_copy.resolve()),
            working_copy_path=str(working_copy.resolve()),
            sha256_original=sha_orig,
            sha256_working_copy=sha_work,
            file_size_bytes=meta.file_size_bytes,
            sample_rate=meta.sample_rate,
            bit_depth=meta.bit_depth,
            channels=meta.channels,
            duration_sec=meta.duration_sec,
            format_name=meta.format_name,
            imported_utc=datetime.now(timezone.utc).isoformat(),
            is_processed=False,
        )
        self.evidence[role] = rec
        self.log_operation(
            operation="IMPORT_EVIDENCE",
            target=role,
            parameters={
                "original_filename": src.name,
                "sha256": sha_orig,
                "sample_rate": meta.sample_rate,
                "bit_depth": meta.bit_depth,
                "channels": meta.channels,
                "duration_sec": round(meta.duration_sec, 4),
            },
            output_label="ORIGINAL_PRESERVED_WORKING_COPY_CREATED",
        )
        return rec

    def verify_integrity(self, role: str) -> Dict[str, Any]:
        role = role.upper()
        if role not in self.evidence:
            raise KeyError(f"No evidence imported for role '{role}'.")
        rec = self.evidence[role]
        current_orig = compute_sha256(rec.original_path)
        current_work = compute_sha256(rec.working_copy_path)
        return {
            "role": role,
            "original_intact": current_orig == rec.sha256_original,
            "working_copy_matches_original": current_work == rec.sha256_original,
            "sha256_recorded": rec.sha256_original,
            "sha256_current_original": current_orig,
        }
