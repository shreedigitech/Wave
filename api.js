/**
 * Optional Local Windows 11 Python Backend Connector.
 * Auto-detects http://127.0.0.1:8000 without blocking GitHub Pages browser-only workflows.
 */
import { AppState } from "./state.js";

export async function checkBackendHealth() {
  try {
    const res = await fetch(`${AppState.backendUrl}/api/health`, { method: "GET" });
    if (!res.ok) throw new Error("Backend unhealthy");
    const data = await res.json();
    AppState.backendOnline = true;
    AppState.backendCapabilities = data.capabilities || {};
    return data;
  } catch (_) {
    AppState.backendOnline = false;
    AppState.backendCapabilities = {};
    return null;
  }
}

export async function uploadEvidenceToBackend(role, file, exhibitLabel) {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("exhibit_label", exhibitLabel || `Exhibit_${role}`);
  const res = await fetch(
    `${AppState.backendUrl}/api/cases/${encodeURIComponent(AppState.caseMeta.case_number)}/import/${role}`,
    { method: "POST", body: fd }
  );
  if (!res.ok) throw new Error(await res.text());
  return await res.json();
}

export async function requestBackendDiarization(role, numSpeakers = null) {
  const q = numSpeakers ? `?num_speakers=${numSpeakers}` : "";
  const res = await fetch(
    `${AppState.backendUrl}/api/cases/${encodeURIComponent(AppState.caseMeta.case_number)}/diarize/${role}${q}`,
    { method: "POST" }
  );
  if (!res.ok) throw new Error(await res.text());
  return await res.json();
}

export async function requestBackendTranscription(role, modelSize = "medium", speakerSegments = []) {
  const res = await fetch(
    `${AppState.backendUrl}/api/cases/${encodeURIComponent(AppState.caseMeta.case_number)}/transcribe/${role}?model_size=${encodeURIComponent(modelSize)}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(speakerSegments),
    }
  );
  if (!res.ok) throw new Error(await res.text());
  return await res.json();
}

export async function requestGoldWaveOpen(role, startSec, endSec, customExePath = "") {
  const res = await fetch(
    `${AppState.backendUrl}/api/cases/${encodeURIComponent(AppState.caseMeta.case_number)}/goldwave/open`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ role, start_sec: startSec, end_sec: endSec, custom_exe_path: customExePath }),
    }
  );
  if (!res.ok) throw new Error(await res.text());
  return await res.json();
}

export async function requestDocxReport() {
  const res = await fetch(
    `${AppState.backendUrl}/api/cases/${encodeURIComponent(AppState.caseMeta.case_number)}/report/docx`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        case_metadata: AppState.caseMeta,
        q_segments: AppState.segments.Q,
        c_segments: AppState.segments.C,
        q_transcript: AppState.transcript.Q,
        c_transcript: AppState.transcript.C,
        clue_words: AppState.clueWords,
        qc_comparisons: AppState.qcComparisons,
        formant_results: AppState.formantResults,
        examiner_notes: AppState.notes,
      }),
    }
  );
  if (!res.ok) throw new Error(await res.text());
  return await res.blob();
}
