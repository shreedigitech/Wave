/**
 * Forensic Case State Store & Immutable Evidence / Audit Log Manager.
 */
export const AppState = {
  backendUrl: "http://127.0.0.1:8000",
  backendOnline: false,
  backendCapabilities: {},

  caseMeta: {
    case_number: "Case_2026_001",
    police_station: "",
    crime_number: "",
    examiner_name: "",
    examination_date: new Date().toISOString().slice(0, 10),
    exhibit_number: "Q1 / C1",
  },

  // Original evidence buffers are never overwritten.
  evidence: {
    Q: null, // { file, filename, fileSize, sha256, audioBuffer, sampleRate, channels, duration, bitDepthEstimate }
    C: null,
  },

  // Optional processed buffers (clearly labeled as PROCESSED_AUDIO)
  processed: {
    Q: null, // { audioBuffer, label, params }
    C: null,
  },

  // Active selection intervals on Q and C waveforms
  selection: {
    Q: { start: 0, end: 0 },
    C: { start: 0, end: 0 },
  },

  segments: { Q: [], C: [] },
  transcript: { Q: [], C: [] },
  clueWords: [],       // Candidate objects across Q and C
  qcComparisons: [],   // Paired Q/C clue-word comparison entries
  formantResults: [],  // Saved Q/C formant comparison tables

  notes: {
    objective: "Forensic audio examination and voice comparison of Questioned (Q) and Control (C) Marathi speech recordings.",
    similarities: "",
    differences: "",
    unclear_portions: "",
    limitations: "Automatic ASR, diarization, and LPC formant tracking are affected by noise, channel bandwidth (e.g., telephone 300-3400 Hz), and overlapping speech. Formant measurements alone cannot establish definitive speaker identity.",
    conclusion: "",
  },

  auditLog: [],
};

export function logAudit(operation, target, parameters = {}, outputLabel = "ANALYSIS") {
  AppState.auditLog.push({
    timestamp_utc: new Date().toISOString(),
    operation,
    target,
    parameters,
    output_label: outputLabel,
  });
}
