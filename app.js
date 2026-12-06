/**
 * Main Forensic Application Controller (15-View Laboratory Interface).
 * Every control performs a real browser-local or Windows 11 Python backend action.
 */
import { AppState, logAudit } from "./state.js";
import {
  computeSHA256,
  encodeWAV,
  extractBufferSlice,
  downloadBlob,
  renderSpectrogram,
  analyzeFormantsClient,
  processAudioClient,
  detectVadClient,
} from "./dsp.js";
import { WaveformController } from "./waveform.js";
import {
  checkBackendHealth,
  uploadEvidenceToBackend,
  requestBackendDiarization,
  requestBackendTranscription,
  requestGoldWaveOpen,
  requestDocxReport,
} from "./api.js";

const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
const waves = {};

function $(id) { return document.getElementById(id); }

function fmtTime(sec) { return Number(sec || 0).toFixed(4); }

function csvEscape(v) {
  const s = String(v ?? "");
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function downloadText(content, filename, mime = "text/plain;charset=utf-8") {
  downloadBlob(new Blob([content], { type: mime }), filename);
}

function playSlice(role, startSec, endSec) {
  const ev = AppState.evidence[role];
  if (!ev) return alert(`Import ${role} audio first.`);
  if (audioCtx.state === "suspended") audioCtx.resume();
  const src = audioCtx.createBufferSource();
  src.buffer = ev.audioBuffer;
  src.connect(audioCtx.destination);
  const s = Math.max(0, startSec);
  const d = Math.max(0.02, Math.min(ev.duration, endSec) - s);
  src.start(0, s, d);
}

function playBufferDirect(buf) {
  if (!buf) return;
  if (audioCtx.state === "suspended") audioCtx.resume();
  const src = audioCtx.createBufferSource();
  src.buffer = buf;
  src.connect(audioCtx.destination);
  src.start(0);
}

function updateTopbarStatus() {
  const bBadge = $("badge-backend");
  if (AppState.backendOnline) {
    bBadge.textContent = "Backend: Connected (Windows 11 Local)";
    bBadge.className = "badge ok";
  } else {
    bBadge.textContent = "Backend: Offline (GitHub Pages Browser Mode)";
    bBadge.className = "badge warn";
  }
  $("badge-q").textContent = AppState.evidence.Q
    ? `Q: ${AppState.evidence.Q.filename} (${AppState.evidence.Q.duration.toFixed(2)}s)`
    : "Q: Not Loaded";
  $("badge-c").textContent = AppState.evidence.C
    ? `C: ${AppState.evidence.C.filename} (${AppState.evidence.C.duration.toFixed(2)}s)`
    : "C: Not Loaded";
  renderDashboard();
}

function renderDashboard() {
  $("dash-case").textContent = AppState.caseMeta.case_number;
  $("dash-q-hash").textContent = AppState.evidence.Q ? AppState.evidence.Q.sha256 : "Not imported";
  $("dash-c-hash").textContent = AppState.evidence.C ? AppState.evidence.C.sha256 : "Not imported";
  $("dash-counts").textContent =
    `Segments: Q(${AppState.segments.Q.length}) / C(${AppState.segments.C.length}) | ` +
    `Transcript Words: Q(${AppState.transcript.Q.length}) / C(${AppState.transcript.C.length}) | ` +
    `Clue Words: ${AppState.clueWords.length} | Audit Entries: ${AppState.auditLog.length}`;
}

async function handleImport(role, file) {
  if (!file) return;
  const arrBuf = await file.arrayBuffer();
  const sha256 = await computeSHA256(arrBuf);
  const decoded = await audioCtx.decodeAudioData(arrBuf.slice(0));

  AppState.evidence[role] = {
    file,
    filename: file.name,
    fileSize: file.size,
    sha256,
    audioBuffer: decoded,
    sampleRate: decoded.sampleRate,
    channels: decoded.numberOfChannels,
    duration: decoded.duration,
    bitDepthEstimate: "Decoded 32-bit float (PCM WAV export: 16-bit)",
  };
  AppState.selection[role] = { start: 0, end: Math.min(1.0, decoded.duration) };
  logAudit("IMPORT_EVIDENCE", role, { filename: file.name, sha256, sr: decoded.sampleRate, ch: decoded.numberOfChannels, dur: +decoded.duration.toFixed(4) }, "ORIGINAL_PRESERVED");

  // Populate metadata card
  const metaEl = $(`meta-${role.toLowerCase()}`);
  metaEl.innerHTML = `
    <div class="meta-box"><div class="k">Filename</div><div class="v">${file.name}</div></div>
    <div class="meta-box"><div class="k">Size</div><div class="v">${(file.size / 1024).toFixed(1)} KB</div></div>
    <div class="meta-box"><div class="k">Duration</div><div class="v">${decoded.duration.toFixed(4)} s</div></div>
    <div class="meta-box"><div class="k">Sample Rate</div><div class="v">${decoded.sampleRate} Hz</div></div>
    <div class="meta-box"><div class="k">Channels</div><div class="v">${decoded.numberOfChannels}</div></div>
    <div class="meta-box"><div class="k">SHA-256 (Original)</div><div class="v hash-code">${sha256}</div></div>
  `;

  waves[role].setBuffer(decoded);
  if (AppState.backendOnline) {
    try { await uploadEvidenceToBackend(role, file, `Exhibit_${role}`); } catch (e) { console.warn("Backend upload warning:", e); }
  }
  updateTopbarStatus();
}

function setupWaveformView(role) {
  const r = role.toLowerCase();
  const canvas = $(`canvas-wave-${r}`);
  const color = role === "Q" ? "#38bdf8" : "#34d399";
  waves[role] = new WaveformController(canvas, role, color, (s, e) => {
    AppState.selection[role] = { start: s, end: e };
    $(`sel-start-${r}`).value = s.toFixed(4);
    $(`sel-end-${r}`).value = e.toFixed(4);
    $(`sel-dur-${r}`).textContent = `${Math.max(0, e - s).toFixed(4)} s`;
  });

  $(`btn-play-${r}`).onclick = () => waves[role].play();
  $(`btn-pause-${r}`).onclick = () => waves[role].pause();
  $(`btn-stop-${r}`).onclick = () => waves[role].stop(true);
  $(`btn-playsel-${r}`).onclick = () => {
    const { start, end } = AppState.selection[role];
    if (end > start) waves[role].play(start, end);
  };
  $(`btn-zoom-in-${r}`).onclick = () => waves[role].setZoom(waves[role].zoom * 1.5);
  $(`btn-zoom-out-${r}`).onclick = () => waves[role].setZoom(waves[role].zoom / 1.5);
  $(`scroll-${r}`).oninput = (e) => waves[role].setScroll(parseFloat(e.target.value));
  $(`speed-${r}`).onchange = (e) => { waves[role].playbackRate = parseFloat(e.target.value); };
  $(`sel-start-${r}`).onchange = () => waves[role].setSelection(parseFloat($(`sel-start-${r}`).value), parseFloat($(`sel-end-${r}`).value));
  $(`sel-end-${r}`).onchange = () => waves[role].setSelection(parseFloat($(`sel-start-${r}`).value), parseFloat($(`sel-end-${r}`).value));

  $(`btn-exportsel-${r}`).onclick = () => {
    const ev = AppState.evidence[role];
    if (!ev) return alert(`Import ${role} audio first.`);
    const { start, end } = AppState.selection[role];
    if (end <= start) return alert("Drag over the waveform to select an interval first.");
    const slice = extractBufferSlice(audioCtx, ev.audioBuffer, start, end);
    const wav = encodeWAV(slice);
    const fname = `${AppState.caseMeta.case_number}_${role}_selection_${start.toFixed(2)}s-${end.toFixed(2)}s.wav`;
    downloadBlob(wav, fname);
    logAudit("EXPORT_WAV_SELECTION", role, { start, end, filename: fname }, "CLIP_FROM_WORKING_BUFFER");
    renderDashboard();
  };
}

// --- Speaker Segmentation ---
function renderSpeakerTables() {
  for (const role of ["Q", "C"]) {
    const tbody = $(`tbody-spk-${role.toLowerCase()}`);
    tbody.innerHTML = "";
    AppState.segments[role].forEach((seg, idx) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td><input type="text" value="${seg.speaker_id}" data-idx="${idx}" data-role="${role}" class="spk-edit-id" style="width:120px"></td>
        <td><input type="number" step="0.01" value="${seg.start}" data-idx="${idx}" data-role="${role}" class="spk-edit-start" style="width:82px"></td>
        <td><input type="number" step="0.01" value="${seg.end}" data-idx="${idx}" data-role="${role}" class="spk-edit-end" style="width:82px"></td>
        <td>${(seg.end - seg.start).toFixed(3)}s</td>
        <td>${seg.method}</td>
        <td>
          <button class="btn" data-act="play">Play</button>
          <button class="btn" data-act="wav">WAV</button>
          <button class="btn danger" data-act="del">Del</button>
        </td>
      `;
      tr.querySelector('[data-act="play"]').onclick = () => playSlice(role, seg.start, seg.end);
      tr.querySelector('[data-act="wav"]').onclick = () => {
        const ev = AppState.evidence[role];
        if (!ev) return;
        downloadBlob(encodeWAV(extractBufferSlice(audioCtx, ev.audioBuffer, seg.start, seg.end)), `${seg.speaker_id.replace(/\s+/g, "_")}_${seg.start.toFixed(2)}s-${seg.end.toFixed(2)}s.wav`);
      };
      tr.querySelector('[data-act="del"]').onclick = () => {
        AppState.segments[role].splice(idx, 1);
        renderSpeakerTables();
      };
      tr.querySelector(".spk-edit-id").onchange = (e) => { seg.speaker_id = e.target.value; seg.manually_edited = true; };
      tr.querySelector(".spk-edit-start").onchange = (e) => { seg.start = parseFloat(e.target.value); seg.duration = +(seg.end - seg.start).toFixed(4); seg.manually_edited = true; renderSpeakerTables(); };
      tr.querySelector(".spk-edit-end").onchange = (e) => { seg.end = parseFloat(e.target.value); seg.duration = +(seg.end - seg.start).toFixed(4); seg.manually_edited = true; renderSpeakerTables(); };
      tbody.appendChild(tr);
    });
  }
  renderDashboard();
}

// --- Marathi Transcription ---
function renderTranscriptTables() {
  for (const role of ["Q", "C"]) {
    const tbody = $(`tbody-tr-${role.toLowerCase()}`);
    tbody.innerHTML = "";
    AppState.transcript[role].forEach((w, idx) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${w.speaker_id}</td>
        <td><input type="text" value="${w.word}" class="tr-word-edit" style="width:140px"></td>
        <td>${fmtTime(w.start)}</td>
        <td>${fmtTime(w.end)}</td>
        <td>${fmtTime(w.duration)}</td>
        <td>${w.confidence ?? "Manual"}</td>
        <td>
          <button class="btn" data-act="play">Play</button>
          <button class="btn danger" data-act="del">Del</button>
        </td>
      `;
      tr.querySelector(".tr-word-edit").onchange = (e) => { w.word = e.target.value; w.manually_corrected = true; };
      tr.querySelector('[data-act="play"]').onclick = () => playSlice(role, w.start, w.end);
      tr.querySelector('[data-act="del"]').onclick = () => { AppState.transcript[role].splice(idx, 1); renderTranscriptTables(); };
      tbody.appendChild(tr);
    });
  }
  renderDashboard();
}

// --- Clue Words ---
function renderClueWordTable() {
  const tbody = $("tbody-cluewords");
  tbody.innerHTML = "";
  AppState.clueWords.forEach((c, idx) => {
    const pillClass = c.verification === "Verified" ? "pill-verified" : c.verification === "Rejected" ? "pill-rejected" : "pill-pending";
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><span class="badge ${c.source === "Q" ? "q" : "c"}">${c.source}</span></td>
      <td>${c.speaker_id}</td>
      <td><strong>${c.clue_word}</strong><br><small style="color:var(--text-muted)">${c.matched_text}</small></td>
      <td><input type="number" step="0.01" value="${c.start}" class="cw-s" style="width:74px"></td>
      <td><input type="number" step="0.01" value="${c.end}" class="cw-e" style="width:74px"></td>
      <td>${(c.end - c.start).toFixed(3)}s</td>
      <td>${c.confidence ?? c.text_similarity}</td>
      <td>
        <select class="cw-ver ${pillClass}">
          <option value="Pending" ${c.verification === "Pending" ? "selected" : ""}>Pending</option>
          <option value="Verified" ${c.verification === "Verified" ? "selected" : ""}>Verified</option>
          <option value="Rejected" ${c.verification === "Rejected" ? "selected" : ""}>Rejected</option>
        </select>
      </td>
      <td><input type="text" value="${c.examiner_observation || ""}" class="cw-obs" placeholder="Observation..." style="width:130px"></td>
      <td>
        <button class="btn" data-act="play" title="Play exact word">Play</button>
        <button class="btn" data-act="ctx" title="Play with ±0.5s context">±0.5s</button>
        <button class="btn" data-act="wav" title="Export WAV">WAV</button>
      </td>
    `;
    tr.querySelector(".cw-s").onchange = (e) => { c.start = parseFloat(e.target.value); c.duration = +(c.end - c.start).toFixed(4); renderClueWordTable(); };
    tr.querySelector(".cw-e").onchange = (e) => { c.end = parseFloat(e.target.value); c.duration = +(c.end - c.start).toFixed(4); renderClueWordTable(); };
    tr.querySelector(".cw-ver").onchange = (e) => { c.verification = e.target.value; logAudit("CLUE_WORD_VERIFY", c.source, { word: c.clue_word, status: c.verification }, "EXAMINER_VERIFICATION"); renderClueWordTable(); };
    tr.querySelector(".cw-obs").onchange = (e) => { c.examiner_observation = e.target.value; };
    tr.querySelector('[data-act="play"]').onclick = () => playSlice(c.source, c.start, c.end);
    tr.querySelector('[data-act="ctx"]').onclick = () => playSlice(c.source, Math.max(0, c.start - 0.5), c.end + 0.5);
    tr.querySelector('[data-act="wav"]').onclick = () => {
      const ev = AppState.evidence[c.source];
      if (!ev) return;
      downloadBlob(encodeWAV(extractBufferSlice(audioCtx, ev.audioBuffer, c.start, c.end)), `${c.source}_${c.clue_word}_${c.start.toFixed(2)}s-${c.end.toFixed(2)}s.wav`);
    };
    tbody.appendChild(tr);
  });
  populateComparisonSelectors();
  renderDashboard();
}

function populateComparisonSelectors() {
  const selQ = $("comp-select-q");
  const selC = $("comp-select-c");
  selQ.innerHTML = "";
  selC.innerHTML = "";
  AppState.clueWords.filter((c) => c.source === "Q").forEach((c) => {
    const o = document.createElement("option");
    o.value = c.candidate_id;
    o.textContent = `${c.clue_word} (${c.speaker_id} | ${c.start.toFixed(2)}-${c.end.toFixed(2)}s) [${c.verification}]`;
    selQ.appendChild(o);
  });
  AppState.clueWords.filter((c) => c.source === "C").forEach((c) => {
    const o = document.createElement("option");
    o.value = c.candidate_id;
    o.textContent = `${c.clue_word} (${c.speaker_id} | ${c.start.toFixed(2)}-${c.end.toFixed(2)}s) [${c.verification}]`;
    selC.appendChild(o);
  });
}

function initNavigation() {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.onclick = () => {
      document.querySelectorAll(".nav-item").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
      btn.classList.add("active");
      const target = btn.dataset.view;
      $(`view-${target}`).classList.add("active");
      $("topbar-view-title").textContent = btn.textContent.trim();
    };
  });
}

function bindEvents() {
  // Import
  $("file-q").onchange = (e) => handleImport("Q", e.target.files[0]);
  $("file-c").onchange = (e) => handleImport("C", e.target.files[0]);
  $("btn-check-backend").onclick = async () => { await checkBackendHealth(); updateTopbarStatus(); };

  // Speaker Segmentation
  for (const role of ["Q", "C"]) {
    const r = role.toLowerCase();
    $(`btn-add-spk-${r}`).onclick = () => {
      const { start, end } = AppState.selection[role];
      if (!AppState.evidence[role] || end <= start) return alert(`Select an interval on the ${role} Waveform first.`);
      const spkName = $(`input-spk-name-${r}`).value.trim() || `${role} Speaker 1`;
      AppState.segments[role].push({
        segment_id: `${role}_M_${Date.now()}`,
        role,
        speaker_id: spkName,
        start: +start.toFixed(4),
        end: +end.toFixed(4),
        duration: +(end - start).toFixed(4),
        method: "manual",
        overlapping: false,
      });
      logAudit("ADD_SPEAKER_SEGMENT", role, { speaker_id: spkName, start, end }, "MANUAL_SEGMENTATION");
      renderSpeakerTables();
    };

    $(`btn-vad-spk-${r}`).onclick = async () => {
      const ev = AppState.evidence[role];
      if (!ev) return alert(`Import ${role} audio first.`);
      if (AppState.backendOnline) {
        try {
          const res = await requestBackendDiarization(role);
          AppState.segments[role] = res.segments || [];
          alert(`Backend diarization (${res.method}): ${res.warning}`);
          renderSpeakerTables();
          return;
        } catch (e) { console.warn("Falling back to browser VAD:", e); }
      }
      const segs = detectVadClient(ev.audioBuffer);
      AppState.segments[role] = segs.map((s, i) => ({
        segment_id: `${role}_VAD_${i + 1}`,
        role,
        speaker_id: `${role} Speaker 1`,
        start: s.start,
        end: s.end,
        duration: s.duration,
        method: "browser_vad_fallback",
        overlapping: false,
      }));
      alert(`Detected ${segs.length} speech interval(s) using browser energy VAD. Reassign speaker labels manually or connect the local Python backend for pyannote.audio diarization.`);
      renderSpeakerTables();
    };
  }

  // Marathi Transcription
  for (const role of ["Q", "C"]) {
    const r = role.toLowerCase();
    $(`btn-add-word-${r}`).onclick = () => {
      const word = $(`input-word-${r}`).value.trim();
      const spk = $(`input-word-spk-${r}`).value.trim() || `${role} Speaker 1`;
      const { start, end } = AppState.selection[role];
      if (!word) return alert("Enter a Marathi word (Devanagari).");
      if (end <= start) return alert(`Select the word interval on the ${role} Waveform first.`);
      AppState.transcript[role].push({
        word_id: `${role}_W_${Date.now()}`,
        role,
        speaker_id: spk,
        word,
        start: +start.toFixed(4),
        end: +end.toFixed(4),
        duration: +(end - start).toFixed(4),
        confidence: null,
        manually_corrected: true,
      });
      $(`input-word-${r}`).value = "";
      renderTranscriptTables();
    };

    $(`btn-asr-${r}`).onclick = async () => {
      if (!AppState.backendOnline) {
        return alert("Automatic Marathi ASR (Faster-Whisper) requires the local Windows 11 Python backend. Start the backend via start_windows.bat or add Marathi words manually using the waveform selection.");
      }
      const model = $("asr-model-select").value;
      try {
        const res = await requestBackendTranscription(role, model, AppState.segments[role]);
        if (!res.available) return alert(res.error);
        AppState.transcript[role] = res.words || [];
        renderTranscriptTables();
      } catch (e) {
        alert(`ASR Error: ${e.message}`);
      }
    };
  }

  // Clue-word search
  $("btn-search-clue").onclick = () => {
    const target = $("input-clue-search").value.trim().normalize("NFC");
    if (!target) return alert("Enter a Marathi clue word (e.g., तुम्हाला, कुठे, काय).");
    let found = 0;
    for (const role of ["Q", "C"]) {
      for (const w of AppState.transcript[role]) {
        const norm = w.word.replace("[UNCLEAR]", "").trim().normalize("NFC");
        if (norm === target || norm.includes(target) || target.includes(norm)) {
          AppState.clueWords.push({
            candidate_id: `${role}_CW_${Date.now()}_${Math.random().toString(16).slice(2, 6)}`,
            source: role,
            speaker_id: w.speaker_id,
            clue_word: target,
            matched_text: w.word,
            start: w.start,
            end: w.end,
            duration: w.duration,
            confidence: w.confidence,
            text_similarity: norm === target ? 1.0 : 0.8,
            verification: "Pending", // Never auto-verified
            examiner_observation: "",
          });
          found++;
        }
      }
    }
    if (!found) alert(`No matching occurrences of "${target}" found in Q/C transcripts. Add transcript words first.`);
    renderClueWordTable();
  };

  // Q/C Comparison
  const getSelectedPair = () => {
    const q = AppState.clueWords.find((c) => c.candidate_id === $("comp-select-q").value);
    const c = AppState.clueWords.find((c) => c.candidate_id === $("comp-select-c").value);
    return { q, c };
  };
  $("btn-comp-load").onclick = () => {
    const { q, c } = getSelectedPair();
    if (!q || !c) return alert("Select both a Q clue word and a C clue word.");
    $("comp-summary-table").innerHTML = `
      <tr><td>Word</td><td>${q.clue_word}</td><td>${c.clue_word}</td></tr>
      <tr><td>Speaker</td><td>${q.speaker_id}</td><td>${c.speaker_id}</td></tr>
      <tr><td>Start / End</td><td>${q.start.toFixed(4)}s – ${q.end.toFixed(4)}s</td><td>${c.start.toFixed(4)}s – ${c.end.toFixed(4)}s</td></tr>
      <tr><td>Duration</td><td>${q.duration.toFixed(4)}s</td><td>${c.duration.toFixed(4)}s</td></tr>
    `;
    renderSpectrogram($("canvas-comp-spec-q"), AppState.evidence.Q.audioBuffer, q.start, q.end);
    renderSpectrogram($("canvas-comp-spec-c"), AppState.evidence.C.audioBuffer, c.start, c.end);
  };
  $("btn-comp-play-q").onclick = () => { const { q } = getSelectedPair(); if (q) playSlice("Q", q.start, q.end); };
  $("btn-comp-play-c").onclick = () => { const { c } = getSelectedPair(); if (c) playSlice("C", c.start, c.end); };
  $("btn-comp-ab").onclick = () => {
    const { q, c } = getSelectedPair();
    if (!q || !c) return;
    playSlice("Q", q.start, q.end);
    setTimeout(() => playSlice("C", c.start, c.end), Math.round((q.duration + 0.35) * 1000));
  };
  $("btn-comp-sync").onclick = () => {
    const { q, c } = getSelectedPair();
    if (!q || !c) return;
    playSlice("Q", q.start, q.end);
    playSlice("C", c.start, c.end);
  };
  $("btn-comp-save").onclick = () => {
    const { q, c } = getSelectedPair();
    if (!q || !c) return alert("Select Q and C clue words first.");
    AppState.qcComparisons.push({
      word: q.clue_word, q_speaker: q.speaker_id, q_start: q.start, q_end: q.end,
      c_speaker: c.speaker_id, c_start: c.start, c_end: c.end,
      observation: $("comp-obs").value.trim(),
    });
    alert("Q/C comparison pair saved to case notes & report.");
  };

  // Formant Analysis (F1, F2, F3)
  $("fmt-preset").onchange = (e) => {
    if (e.target.value === "female") { $("fmt-max").value = 5500; $("fmt-sr").value = 11000; }
    else { $("fmt-max").value = 5000; $("fmt-sr").value = 10000; }
  };

  $("btn-run-formants").onclick = () => {
    if (!AppState.evidence.Q || !AppState.evidence.C) return alert("Import both Q and C audio to run Q/C formant comparison.");
    const opts = {
      target_sr: parseInt($("fmt-sr").value, 10),
      pre_emphasis: parseFloat($("fmt-pre").value),
      lpc_order: parseInt($("fmt-order").value, 10),
      frame_length_ms: parseFloat($("fmt-win").value),
      frame_shift_ms: parseFloat($("fmt-shift").value),
      max_formant_hz: parseFloat($("fmt-max").value),
    };
    const qSel = AppState.selection.Q;
    const cSel = AppState.selection.C;
    if (qSel.end <= qSel.start || cSel.end <= cSel.start) {
      return alert("Select vowel/word intervals on both Q and C waveforms before running formant analysis.");
    }
    const qRes = analyzeFormantsClient(AppState.evidence.Q.audioBuffer, qSel.start, qSel.end, opts);
    const cRes = analyzeFormantsClient(AppState.evidence.C.audioBuffer, cSel.start, cSel.end, opts);

    renderSpectrogram($("canvas-fmt-spec-q"), AppState.evidence.Q.audioBuffer, qSel.start, qSel.end, opts.max_formant_hz, qRes.tracks);
    renderSpectrogram($("canvas-fmt-spec-c"), AppState.evidence.C.audioBuffer, cSel.start, cSel.end, opts.max_formant_hz, cRes.tracks);

    const rows = ["F1", "F2", "F3"].map((k) => {
      const qv = qRes.summary[k].median;
      const cv = cRes.summary[k].median;
      const diff = (qv !== null && cv !== null) ? +(qv - cv).toFixed(1) : null;
      return { parameter: k, q_median_hz: qv, c_median_hz: cv, difference_hz: diff };
    });

    $("tbody-formants").innerHTML = rows.map((r) => `
      <tr>
        <td><strong>${r.parameter}</strong></td>
        <td>${r.q_median_hz ?? "Unreliable"} Hz</td>
        <td>${r.c_median_hz ?? "Unreliable"} Hz</td>
        <td>${r.difference_hz !== null ? `${r.difference_hz} Hz` : "-"}</td>
      </tr>
    `).join("");

    AppState.formantResults.push({
      label: $("fmt-label").value.trim() || `Q(${qSel.start.toFixed(2)}-${qSel.end.toFixed(2)}s) vs C(${cSel.start.toFixed(2)}-${cSel.end.toFixed(2)}s)`,
      q_config: opts,
      c_config: opts,
      comparison_table: rows,
    });
    logAudit("FORMANT_LPC_COMPARISON", "Q_AND_C", opts, "ANALYSIS_RESULT");
    renderDashboard();
  };

  // Audio Processing
  $("btn-apply-proc").onclick = async () => {
    const role = $("proc-role").value;
    const op = $("proc-op").value;
    const ev = AppState.evidence[role];
    if (!ev) return alert(`Import ${role} audio first.`);
    const params = {
      cutoffHz: parseFloat($("proc-cutoff").value),
      lowHz: parseFloat($("proc-low").value),
      highHz: parseFloat($("proc-high").value),
      targetDbfs: parseFloat($("proc-dbfs").value),
    };
    const outBuf = await processAudioClient(ev.audioBuffer, op, params);
    AppState.processed[role] = { audioBuffer: outBuf, label: `PROCESSED_${op.toUpperCase()}`, params };
    logAudit("AUDIO_PROCESSING", role, { op, ...params }, `PROCESSED_${op.toUpperCase()}`);
    $("proc-status").textContent = `Created PROCESSED_${op.toUpperCase()} buffer for ${role}. Original evidence remains untouched.`;
    renderDashboard();
  };
  $("btn-play-orig-proc").onclick = () => {
    const role = $("proc-role").value;
    if (AppState.evidence[role]) playBufferDirect(AppState.evidence[role].audioBuffer);
  };
  $("btn-play-mod-proc").onclick = () => {
    const role = $("proc-role").value;
    if (AppState.processed[role]) playBufferDirect(AppState.processed[role].audioBuffer);
    else alert("Run a processing operation first.");
  };
  $("btn-export-mod-proc").onclick = () => {
    const role = $("proc-role").value;
    const pr = AppState.processed[role];
    if (!pr) return alert("Run a processing operation first.");
    downloadBlob(encodeWAV(pr.audioBuffer), `${AppState.caseMeta.case_number}_${role}_${pr.label}.wav`);
  };

  // GoldWave
  $("btn-gw-open").onclick = async () => {
    const role = $("gw-role").value;
    const { start, end } = AppState.selection[role];
    if (!AppState.evidence[role] || end <= start) return alert(`Import ${role} audio and select an interval first.`);
    if (!AppState.backendOnline) {
      return alert("Direct GoldWave launch requires the local Windows 11 Python backend. In browser-only mode, export the WAV clip and open it manually in GoldWave.");
    }
    try {
      const res = await requestGoldWaveOpen(role, start, end, $("gw-path").value.trim());
      $("gw-status").textContent = res.launched ? `Opened in GoldWave: ${res.opened_file}` : `GoldWave notice: ${res.error}`;
    } catch (e) {
      $("gw-status").textContent = `Error: ${e.message}`;
    }
  };

  // Multi-Speech V4 CSV Worksheets
  $("btn-msv4-csv").onclick = () => {
    const header = ["Source", "Speaker_ID", "Clue_Word", "Start_Sec", "End_Sec", "Duration_Sec", "Verification", "MSV4_F1_Hz", "MSV4_F2_Hz", "MSV4_F3_Hz", "Examiner_Notes"];
    const lines = [header.join(",")];
    for (const c of AppState.clueWords) {
      lines.push([c.source, c.speaker_id, c.clue_word, c.start, c.end, c.duration, c.verification, "", "", "", c.examiner_observation].map(csvEscape).join(","));
    }
    downloadText("\uFEFF" + lines.join("\n"), `${AppState.caseMeta.case_number}_MultiSpeech_V4_Worksheet.csv`, "text/csv;charset=utf-8");
  };

  // Examination Notes Sync
  const syncNotes = () => {
    AppState.caseMeta.case_number = $("note-case").value.trim() || "Case_2026_001";
    AppState.caseMeta.police_station = $("note-ps").value.trim();
    AppState.caseMeta.crime_number = $("note-crime").value.trim();
    AppState.caseMeta.examiner_name = $("note-examiner").value.trim();
    AppState.caseMeta.examination_date = $("note-date").value;
    AppState.caseMeta.exhibit_number = $("note-exhibit").value.trim();
    AppState.notes.similarities = $("note-sim").value;
    AppState.notes.differences = $("note-diff").value;
    AppState.notes.unclear_portions = $("note-unclear").value;
    AppState.notes.limitations = $("note-limits").value;
    AppState.notes.conclusion = $("note-conclusion").value;
    renderDashboard();
  };
  $("btn-save-notes").onclick = () => { syncNotes(); alert("Examination notes updated in case state."); };

  // Report Preview & DOCX Generation
  $("btn-preview-report").onclick = () => {
    syncNotes();
    $("report-preview").textContent = JSON.stringify({
      case_metadata: AppState.caseMeta,
      evidence_Q: AppState.evidence.Q ? { filename: AppState.evidence.Q.filename, sha256: AppState.evidence.Q.sha256, duration: AppState.evidence.Q.duration } : null,
      evidence_C: AppState.evidence.C ? { filename: AppState.evidence.C.filename, sha256: AppState.evidence.C.sha256, duration: AppState.evidence.C.duration } : null,
      segments_count: { Q: AppState.segments.Q.length, C: AppState.segments.C.length },
      clue_words: AppState.clueWords,
      formant_results: AppState.formantResults,
      examiner_notes: AppState.notes,
      audit_log_entries: AppState.auditLog.length,
    }, null, 2);
  };

  $("btn-gen-docx").onclick = async () => {
    syncNotes();
    if (!AppState.backendOnline) {
      return alert("Generating a Microsoft Word (.docx) report with embedded Matplotlib figures requires the local Windows 11 Python backend (python-docx). Start start_windows.bat, or export JSON/CSV/TXT from the Export Case tab.");
    }
    try {
      const blob = await requestDocxReport();
      downloadBlob(blob, `${AppState.caseMeta.case_number}_Forensic_Audio_Report.docx`);
    } catch (e) {
      alert(`DOCX Generation Error: ${e.message}`);
    }
  };

  // Exports
  $("btn-exp-json").onclick = () => {
    syncNotes();
    const payload = {
      caseMeta: AppState.caseMeta,
      evidence: {
        Q: AppState.evidence.Q ? { filename: AppState.evidence.Q.filename, sha256: AppState.evidence.Q.sha256, sampleRate: AppState.evidence.Q.sampleRate, duration: AppState.evidence.Q.duration } : null,
        C: AppState.evidence.C ? { filename: AppState.evidence.C.filename, sha256: AppState.evidence.C.sha256, sampleRate: AppState.evidence.C.sampleRate, duration: AppState.evidence.C.duration } : null,
      },
      segments: AppState.segments,
      transcript: AppState.transcript,
      clueWords: AppState.clueWords,
      qcComparisons: AppState.qcComparisons,
      formantResults: AppState.formantResults,
      notes: AppState.notes,
      auditLog: AppState.auditLog,
    };
    downloadText(JSON.stringify(payload, null, 2), `${AppState.caseMeta.case_number}_case_data.json`, "application/json");
  };

  $("btn-exp-cw-csv").onclick = () => {
    const hdr = ["Source", "Speaker_ID", "Clue_Word", "Matched_Text", "Start_Sec", "End_Sec", "Duration_Sec", "Verification", "Observation"];
    const rows = AppState.clueWords.map((c) => [c.source, c.speaker_id, c.clue_word, c.matched_text, c.start, c.end, c.duration, c.verification, c.examiner_observation].map(csvEscape).join(","));
    downloadText("\uFEFF" + [hdr.join(","), ...rows].join("\n"), `${AppState.caseMeta.case_number}_clue_words.csv`, "text/csv;charset=utf-8");
  };

  $("btn-exp-fmt-csv").onclick = () => {
    const hdr = ["Label", "Parameter", "Q_Median_Hz", "C_Median_Hz", "Difference_Hz"];
    const rows = [];
    for (const fr of AppState.formantResults) {
      for (const r of fr.comparison_table) {
        rows.push([fr.label, r.parameter, r.q_median_hz, r.c_median_hz, r.difference_hz].map(csvEscape).join(","));
      }
    }
    downloadText("\uFEFF" + [hdr.join(","), ...rows].join("\n"), `${AppState.caseMeta.case_number}_formants.csv`, "text/csv;charset=utf-8");
  };

  $("btn-exp-txt").onclick = () => {
    syncNotes();
    const txt = `FORENSIC AUDIO EXAMINATION NOTES\nCase: ${AppState.caseMeta.case_number}\nExaminer: ${AppState.caseMeta.examiner_name}\nDate: ${AppState.caseMeta.examination_date}\n\nQ SHA-256: ${AppState.evidence.Q?.sha256 || "N/A"}\nC SHA-256: ${AppState.evidence.C?.sha256 || "N/A"}\n\nSIMILARITIES:\n${AppState.notes.similarities}\n\nDIFFERENCES:\n${AppState.notes.differences}\n\nLIMITATIONS:\n${AppState.notes.limitations}\n\nCONCLUSION (EXAMINER):\n${AppState.notes.conclusion}\n`;
    downloadText(txt, `${AppState.caseMeta.case_number}_examination_notes.txt`);
  };

  $("btn-exp-png-q").onclick = () => $("canvas-wave-q").toBlob((b) => downloadBlob(b, `${AppState.caseMeta.case_number}_Q_waveform.png`));
  $("btn-exp-png-c").onclick = () => $("canvas-wave-c").toBlob((b) => downloadBlob(b, `${AppState.caseMeta.case_number}_C_waveform.png`));
}

window.addEventListener("DOMContentLoaded", async () => {
  initNavigation();
  setupWaveformView("Q");
  setupWaveformView("C");
  bindEvents();
  await checkBackendHealth();
  updateTopbarStatus();
});
