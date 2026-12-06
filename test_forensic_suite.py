"""Automated Forensic Verification & Integration Test Suite.

Synthesizes acoustic test fixtures (male/female formant vowels, two-speaker speech,
overlapping speech, background noise, telephone 8 kHz audio, stereo/mono, silence)
and verifies every backend module end-to-end.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
import zipfile
from dataclasses import asdict
from pathlib import Path

import numpy as np
from docx import Document
from scipy import signal

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.asr_marathi import add_manual_word, transcribe_marathi
from backend.audio_io import extract_segment, load_audio, save_wav, to_mono
from backend.audio_processing import (
    apply_butterworth_filter,
    detect_voice_activity,
    normalize_audio,
    resample_audio,
    save_spectrogram_plot,
    save_waveform_plot,
    spectral_noise_reduction,
)
from backend.clue_words import (
    compute_acoustic_envelope_similarity,
    export_clue_word_clip,
    search_clue_words,
    set_verification_status,
)
from backend.diarization import (
    export_speaker_segments,
    run_diarization,
    separate_overlapping_band_filter,
    update_segment,
)
from backend.evidence_manager import ForensicCaseManager
from backend.export_manager import create_case_zip, export_csv, export_json, export_txt_notes
from backend.formant_analysis import (
    FormantConfig,
    analyze_formants,
    compare_qc_formants,
    save_formant_comparison_plot,
)
from backend.goldwave_bridge import detect_goldwave, open_in_goldwave
from backend.multispeech_workflow import generate_multispeech_package
from backend.report_generator import generate_forensic_docx_report


def synth_vowel(sr: int, duration: float, f0: float, formants: tuple, bws: tuple = (80, 110, 140)) -> np.ndarray:
    """Synthesize a voiced vowel via glottal pulse train filtered by 3 cascaded all-pole resonators."""
    n = int(sr * duration)
    t = np.arange(n) / sr
    # Band-limited impulse/sawtooth glottal excitation
    exc = signal.sawtooth(2 * np.pi * f0 * t)
    y = exc.copy()
    for f, bw in zip(formants, bws):
        r = np.exp(-np.pi * bw / sr)
        w = 2 * np.pi * f / sr
        a = [1.0, -2.0 * r * np.cos(w), r * r]
        y = signal.lfilter([1.0], a, y)
    y = y / (np.max(np.abs(y)) + 1e-9) * 0.75
    return y


class TestForensicAudioSystem(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="forensic_test_"))
        self.sr = 16000

        # Synthesize Questioned (Q): Stereo 16 kHz, 2 speakers + silence + noise
        sil = np.zeros(int(0.4 * self.sr))
        spk1_word1 = synth_vowel(self.sr, 0.55, f0=125.0, formants=(700, 1220, 2550))  # Male-like /a/
        spk2_word1 = synth_vowel(self.sr, 0.60, f0=215.0, formants=(850, 1520, 2900))  # Female-like
        overlap = 0.5 * spk1_word1[: int(0.4 * self.sr)] + 0.5 * spk2_word1[: int(0.4 * self.sr)]
        rng = np.random.default_rng(42)
        q_mono = np.concatenate([sil, spk1_word1, sil, spk2_word1, sil, overlap, sil])
        q_noisy = q_mono + rng.normal(0, 0.015, size=len(q_mono))
        q_stereo = np.column_stack([q_noisy, q_noisy * 0.92])
        self.q_wav = save_wav(self.tmp / "Q_sample_stereo_16k.wav", q_stereo, self.sr)

        # Synthesize Control (C): Mono 8 kHz telephone-band-like male vowel
        c_sr = 8000
        c_sil = np.zeros(int(0.35 * c_sr))
        c_word = synth_vowel(c_sr, 0.60, f0=128.0, formants=(715, 1240, 2580))
        c_mono = np.concatenate([c_sil, c_word, c_sil])
        self.c_wav = save_wav(self.tmp / "C_sample_mono_8k.wav", c_mono, c_sr)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_01_evidence_import_sha256_and_integrity(self):
        cm = ForensicCaseManager("Case_2026_001", self.tmp / "workspace")
        rec_q = cm.import_evidence("Q", self.q_wav, "Exhibit_Q1")
        rec_c = cm.import_evidence("C", self.c_wav, "Exhibit_C1")

        self.assertEqual(len(rec_q.sha256_original), 64)
        self.assertEqual(rec_q.channels, 2)
        self.assertEqual(rec_q.sample_rate, 16000)
        self.assertEqual(rec_c.channels, 1)
        self.assertEqual(rec_c.sample_rate, 8000)
        self.assertTrue(cm.verify_integrity("Q")["original_intact"])
        self.assertTrue(cm.verify_integrity("C")["original_intact"])

    def test_02_audio_processing_and_vad(self):
        samples, meta = load_audio(self.q_wav)
        hp, p_hp = apply_butterworth_filter(samples, meta.sample_rate, "highpass", cutoff_low=100.0)
        lp, p_lp = apply_butterworth_filter(samples, meta.sample_rate, "lowpass", cutoff_high=3400.0)
        bp, p_bp = apply_butterworth_filter(samples, meta.sample_rate, "bandpass", 300.0, 3400.0)
        nr, p_nr = spectral_noise_reduction(samples, meta.sample_rate, 0.0, 0.3)
        nm, p_nm = normalize_audio(to_mono(samples), target_dbfs=-3.0, mode="peak")
        rs, p_rs = resample_audio(to_mono(samples), meta.sample_rate, 10000)
        vad = detect_voice_activity(samples, meta.sample_rate)

        self.assertEqual(p_hp["label"], "PROCESSED_AUDIO")
        self.assertEqual(p_bp["filter_type"], "bandpass")
        self.assertEqual(len(nr), len(samples))
        self.assertAlmostEqual(np.max(np.abs(nm)), 10 ** (-3.0 / 20.0), places=2)
        self.assertEqual(p_rs["target_sr"], 10000)
        self.assertGreaterEqual(len(vad["speech_segments"]), 2)
        self.assertGreaterEqual(len(vad["silence_segments"]), 2)

    def test_03_lpc_formant_accuracy_and_qc_comparison(self):
        # Male vowel synthesized at F1=700, F2=1220, F3=2550 Hz
        male_v = synth_vowel(16000, 0.5, f0=125.0, formants=(700, 1220, 2550))
        q_fmt = analyze_formants(male_v, 16000, FormantConfig(target_sr=10000, lpc_order=12, max_formant_hz=5000))
        self.assertIsNotNone(q_fmt["summary"]["F1"]["median"])
        self.assertIsNotNone(q_fmt["summary"]["F2"]["median"])
        self.assertIsNotNone(q_fmt["summary"]["F3"]["median"])
        self.assertLess(abs(q_fmt["summary"]["F1"]["median"] - 700), 120)
        self.assertLess(abs(q_fmt["summary"]["F2"]["median"] - 1220), 150)
        self.assertLess(abs(q_fmt["summary"]["F3"]["median"] - 2550), 200)

        # Female vowel synthesized at F1=850, F2=1520, F3=2900 Hz
        fem_v = synth_vowel(16000, 0.5, f0=215.0, formants=(850, 1520, 2900))
        f_fmt = analyze_formants(fem_v, 16000, FormantConfig(target_sr=11000, lpc_order=12, max_formant_hz=5500))
        self.assertLess(abs(f_fmt["summary"]["F1"]["median"] - 850), 140)
        self.assertLess(abs(f_fmt["summary"]["F2"]["median"] - 1520), 180)

        comp = compare_qc_formants(q_fmt, f_fmt)
        self.assertEqual(len(comp["comparison_table"]), 3)

    def test_04_diarization_manual_edit_and_separation_label(self):
        samples, meta = load_audio(self.q_wav)
        diar = run_diarization(self.q_wav, samples, meta.sample_rate, "Q", num_speakers=2, prefer_pyannote=False)
        self.assertGreaterEqual(len(diar["segments"]), 2)
        seg0 = diar["segments"][0]
        updated = update_segment(diar["segments"], seg0["segment_id"], new_speaker_id="Q Speaker 1 (Verified)")
        self.assertTrue(updated["manually_edited"])

        exported = export_speaker_segments(samples, meta.sample_rate, diar["segments"], self.tmp / "spk_out")
        self.assertEqual(len(exported), len(diar["segments"]))
        self.assertTrue(Path(exported[0]["filepath"]).is_file())

        sep = separate_overlapping_band_filter(samples, meta.sample_rate, self.tmp / "sep_out", "Q")
        self.assertEqual(sep["status"], "ALGORITHMICALLY_PROCESSED_OUTPUT")
        self.assertEqual(len(sep["outputs"]), 2)

    def test_05_marathi_asr_fallback_and_clue_word_workflow(self):
        asr_res = transcribe_marathi(self.q_wav, "Q")
        # In environments without faster-whisper, must report gracefully without fabricating words
        if not asr_res["available"]:
            self.assertEqual(asr_res["words"], [])
            self.assertIn("faster-whisper", asr_res["error"])

        q_words = []
        c_words = []
        add_manual_word(q_words, "Q", "Q Speaker 1", "तुम्हाला", 0.40, 0.95)
        add_manual_word(q_words, "Q", "Q Speaker 2", "कुठे", 1.35, 1.95)
        add_manual_word(c_words, "C", "C Speaker 1", "तुम्हाला", 0.35, 0.95)

        q_cands = search_clue_words("तुम्हाला", q_words, "Q")
        c_cands = search_clue_words("तुम्हाला", c_words, "C")
        self.assertEqual(len(q_cands), 1)
        self.assertEqual(len(c_cands), 1)
        # Must NEVER be auto-verified
        self.assertEqual(q_cands[0]["verification"], "Pending")

        set_verification_status(q_cands[0], "Verified", observation="Clear articulation in Q")
        self.assertEqual(q_cands[0]["verification"], "Verified")

        q_samples, q_meta = load_audio(self.q_wav)
        c_samples, c_meta = load_audio(self.c_wav)
        q_clip_p = export_clue_word_clip(q_samples, q_meta.sample_rate, q_cands[0], self.tmp / "cw")
        c_clip_p = export_clue_word_clip(c_samples, c_meta.sample_rate, c_cands[0], self.tmp / "cw")
        self.assertTrue(q_clip_p.is_file())
        self.assertTrue(c_clip_p.is_file())

        q_clip, _ = load_audio(q_clip_p)
        c_clip, _ = load_audio(c_clip_p)
        sim = compute_acoustic_envelope_similarity(q_clip, q_meta.sample_rate, c_clip, c_meta.sample_rate)
        self.assertIsNotNone(sim["spectral_cosine_similarity"])

    def test_06_goldwave_multispeech_docx_and_zip_export(self):
        cm = ForensicCaseManager("Case_2026_001", self.tmp / "workspace")
        rec_q = cm.import_evidence("Q", self.q_wav, "Q1")
        rec_c = cm.import_evidence("C", self.c_wav, "C1")

        gw = detect_goldwave(custom_path="/nonexistent/GoldWave.exe")
        self.assertFalse(gw["available"])
        gw_open = open_in_goldwave(self.q_wav, "/nonexistent/GoldWave.exe")
        self.assertFalse(gw_open["launched"])

        q_samples, q_meta = load_audio(rec_q.working_copy_path)
        c_samples, c_meta = load_audio(rec_c.working_copy_path)

        q_wf = save_waveform_plot(q_samples, q_meta.sample_rate, cm.subdirs["waveforms"] / "Q_wave.png", "Q Waveform")
        c_wf = save_waveform_plot(c_samples, c_meta.sample_rate, cm.subdirs["waveforms"] / "C_wave.png", "C Waveform", "#34d399")
        q_fmt = analyze_formants(extract_segment(q_samples, q_meta.sample_rate, 0.4, 0.95), q_meta.sample_rate)
        c_fmt = analyze_formants(extract_segment(c_samples, c_meta.sample_rate, 0.35, 0.95), c_meta.sample_rate)
        comp = compare_qc_formants(q_fmt, c_fmt)
        comp["label"] = "तुम्हाला (/a/)"
        q_sp = save_spectrogram_plot(extract_segment(q_samples, q_meta.sample_rate, 0.4, 0.95), q_meta.sample_rate, cm.subdirs["spectrograms"] / "Q_spec.png", "Q Spectrogram", formant_tracks=q_fmt["tracks"])
        c_sp = save_spectrogram_plot(extract_segment(c_samples, c_meta.sample_rate, 0.35, 0.95), c_meta.sample_rate, cm.subdirs["spectrograms"] / "C_spec.png", "C Spectrogram", formant_tracks=c_fmt["tracks"])
        fc_p = save_formant_comparison_plot(comp, cm.subdirs["formants"] / "QC_formants.png", "तुम्हाला")

        # Multi-Speech V4 package
        msv4 = generate_multispeech_package(
            cm.subdirs["exported"], "Case_2026_001",
            [{"source": "Q", "candidate_id": "Q1", "speaker_id": "Q Speaker 1", "clue_word": "तुम्हाला", "matched_text": "तुम्हाला", "start": 0.4, "end": 0.95, "duration": 0.55, "verification": "Verified"}],
            [{"source": "C", "candidate_id": "C1", "speaker_id": "C Speaker 1", "clue_word": "तुम्हाला", "matched_text": "तुम्हाला", "start": 0.35, "end": 0.95, "duration": 0.60, "verification": "Verified"}],
        )
        self.assertTrue(Path(msv4["timestamps_csv"]).is_file())
        self.assertTrue(Path(msv4["formant_worksheet_csv"]).is_file())
        self.assertTrue(Path(msv4["sop_txt"]).is_file())

        # DOCX Report
        docx_path = generate_forensic_docx_report(
            out_path=cm.subdirs["reports"] / "Case_2026_001_Report.docx",
            case_metadata=cm.case_metadata,
            evidence_q=asdict(rec_q),
            evidence_c=asdict(rec_c),
            q_segments=[{"role": "Q", "speaker_id": "Q Speaker 1", "start": 0.4, "end": 0.95, "duration": 0.55, "method": "manual", "overlapping": False}],
            c_segments=[{"role": "C", "speaker_id": "C Speaker 1", "start": 0.35, "end": 0.95, "duration": 0.60, "method": "manual", "overlapping": False}],
            q_transcript=[{"role": "Q", "speaker_id": "Q Speaker 1", "word": "तुम्हाला", "start": 0.4, "end": 0.95, "duration": 0.55, "confidence": "Manual"}],
            c_transcript=[{"role": "C", "speaker_id": "C Speaker 1", "word": "तुम्हाला", "start": 0.35, "end": 0.95, "duration": 0.60, "confidence": "Manual"}],
            clue_words=[{"source": "Q", "speaker_id": "Q Speaker 1", "clue_word": "तुम्हाला", "matched_text": "तुम्हाला", "start": 0.4, "end": 0.95, "duration": 0.55, "verification": "Verified", "examiner_observation": "Clear"}],
            qc_comparisons=[{"word": "तुम्हाला", "q_speaker": "Q Speaker 1", "q_start": 0.4, "q_end": 0.95, "c_speaker": "C Speaker 1", "c_start": 0.35, "c_end": 0.95, "observation": "Equivalent vowel context"}],
            formant_results=[comp],
            examiner_notes={"similarities": "Comparable F1/F2 vowel trajectory.", "differences": "Telephone bandwidth limit in C (8 kHz)."},
            audit_log=[asdict(a) for a in cm.audit_log],
            figure_paths={"q_waveform": q_wf, "c_waveform": c_wf, "q_spectrogram": q_sp, "c_spectrogram": c_sp, "formant_comparison": fc_p},
        )
        self.assertTrue(docx_path.is_file())
        doc = Document(str(docx_path))
        full_text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("FORENSIC AUDIO EXAMINATION", full_text)
        self.assertIn("EXAMINER TO COMPLETE", full_text)
        self.assertGreaterEqual(len(doc.inline_shapes), 5)

        # CSV, JSON, TXT & ZIP export (Original_Reference excluded by default)
        export_csv(cm.subdirs["exported"] / "clue_words.csv", ["source", "clue_word"], [{"source": "Q", "clue_word": "तुम्हाला"}])
        export_json(cm.subdirs["exported"] / "case.json", {"case": "Case_2026_001"})
        export_txt_notes(cm.subdirs["exported"] / "notes.txt", cm.case_metadata, {"similarities": "Test"})

        z_no_orig = create_case_zip(cm.case_dir, self.tmp / "export_no_orig.zip", include_original_audio=False)
        with zipfile.ZipFile(z_no_orig) as zf:
            names = zf.namelist()
            self.assertFalse(any("Original_Reference" in n for n in names))
            self.assertTrue(any("Case_2026_001_Report.docx" in n for n in names))

        z_with_orig = create_case_zip(cm.case_dir, self.tmp / "export_with_orig.zip", include_original_audio=True)
        with zipfile.ZipFile(z_with_orig) as zf:
            self.assertTrue(any("Original_Reference" in n for n in zf.namelist()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
