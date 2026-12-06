/**
 * Client-Side Forensic DSP Engine (Web Audio API + Pure JS Signal Processing).
 * - Real SHA-256 hashing via Web Crypto API
 * - 16-bit PCM WAV encoder for lossless clip export
 * - Radix-2 FFT + Spectrogram renderer
 * - Autocorrelation + Levinson-Durbin LPC + Durand-Kerner polynomial root solver for F1/F2/F3
 * - OfflineAudioContext Butterworth filtering, normalisation, mono conversion, and energy VAD
 */

export async function computeSHA256(arrayBuffer) {
  const hashBuffer = await crypto.subtle.digest("SHA-256", arrayBuffer);
  return Array.from(new Uint8Array(hashBuffer))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

export function getMonoData(audioBuffer, channelIndex = null) {
  const len = audioBuffer.length;
  const numCh = audioBuffer.numberOfChannels;
  if (channelIndex !== null && channelIndex >= 0 && channelIndex < numCh) {
    return new Float32Array(audioBuffer.getChannelData(channelIndex));
  }
  if (numCh === 1) return new Float32Array(audioBuffer.getChannelData(0));
  const mono = new Float32Array(len);
  for (let c = 0; c < numCh; c++) {
    const ch = audioBuffer.getChannelData(c);
    for (let i = 0; i < len; i++) mono[i] += ch[i] / numCh;
  }
  return mono;
}

export function extractBufferSlice(audioCtx, audioBuffer, startSec, endSec) {
  const sr = audioBuffer.sampleRate;
  const sIdx = Math.max(0, Math.floor(startSec * sr));
  const eIdx = Math.min(audioBuffer.length, Math.ceil(endSec * sr));
  const frameCount = Math.max(1, eIdx - sIdx);
  const out = audioCtx.createBuffer(audioBuffer.numberOfChannels, frameCount, sr);
  for (let c = 0; c < audioBuffer.numberOfChannels; c++) {
    const src = audioBuffer.getChannelData(c);
    out.copyToChannel(src.subarray(sIdx, eIdx), c);
  }
  return out;
}

export function encodeWAV(audioBuffer) {
  const numCh = audioBuffer.numberOfChannels;
  const sr = audioBuffer.sampleRate;
  const numFrames = audioBuffer.length;
  const bytesPerSample = 2;
  const blockAlign = numCh * bytesPerSample;
  const dataSize = numFrames * blockAlign;
  const buf = new ArrayBuffer(44 + dataSize);
  const view = new DataView(buf);

  const writeStr = (off, str) => {
    for (let i = 0; i < str.length; i++) view.setUint8(off + i, str.charCodeAt(i));
  };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + dataSize, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, numCh, true);
  view.setUint32(24, sr, true);
  view.setUint32(28, sr * blockAlign, true);
  view.setUint16(32, blockAlign, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, dataSize, true);

  const channels = [];
  for (let c = 0; c < numCh; c++) channels.push(audioBuffer.getChannelData(c));
  let offset = 44;
  for (let i = 0; i < numFrames; i++) {
    for (let c = 0; c < numCh; c++) {
      const s = Math.max(-1, Math.min(1, channels[c][i]));
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
      offset += 2;
    }
  }
  return new Blob([buf], { type: "audio/wav" });
}

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Radix-2 Cooley-Tukey FFT (in-place)
function fftRadix2(re, im) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      [re[i], re[j]] = [re[j], re[i]];
      [im[i], im[j]] = [im[j], im[i]];
    }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = (-2 * Math.PI) / len;
    const wlenRe = Math.cos(ang);
    const wlenIm = Math.sin(ang);
    for (let i = 0; i < n; i += len) {
      let wRe = 1, wIm = 0;
      for (let j = 0; j < len / 2; j++) {
        const uRe = re[i + j], uIm = im[i + j];
        const vRe = re[i + j + len / 2] * wRe - im[i + j + len / 2] * wIm;
        const vIm = re[i + j + len / 2] * wIm + im[i + j + len / 2] * wRe;
        re[i + j] = uRe + vRe;
        im[i + j] = uIm + vIm;
        re[i + j + len / 2] = uRe - vRe;
        im[i + j + len / 2] = uIm - vIm;
        const nextWRe = wRe * wlenRe - wIm * wlenIm;
        wIm = wRe * wlenIm + wIm * wlenRe;
        wRe = nextWRe;
      }
    }
  }
}

export function renderSpectrogram(canvas, audioBuffer, startSec = 0, endSec = null, maxFreqHz = 5500, formantTracks = []) {
  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;
  ctx.fillStyle = "#070b14";
  ctx.fillRect(0, 0, W, H);
  if (!audioBuffer) return;

  const sr = audioBuffer.sampleRate;
  const mono = getMonoData(audioBuffer);
  const sIdx = Math.max(0, Math.floor(startSec * sr));
  const eIdx = Math.min(mono.length, Math.ceil((endSec ?? audioBuffer.duration) * sr));
  const seg = mono.subarray(sIdx, eIdx);
  if (seg.length < 256) return;

  const fftSize = 512;
  const hop = Math.max(32, Math.floor((seg.length - fftSize) / Math.max(1, W - 50)));
  const maxBin = Math.min(fftSize / 2, Math.floor((maxFreqHz / (sr / 2)) * (fftSize / 2)));

  const win = new Float32Array(fftSize);
  for (let i = 0; i < fftSize; i++) win[i] = 0.5 * (1 - Math.cos((2 * Math.PI * i) / (fftSize - 1)));

  const cols = [];
  let maxDb = -120;
  for (let pos = 0; pos + fftSize <= seg.length; pos += hop) {
    const re = new Float64Array(fftSize);
    const im = new Float64Array(fftSize);
    for (let i = 0; i < fftSize; i++) re[i] = seg[pos + i] * win[i];
    fftRadix2(re, im);
    const magDb = new Float32Array(maxBin);
    for (let b = 0; b < maxBin; b++) {
      const m = Math.sqrt(re[b] * re[b] + im[b] * im[b]) + 1e-9;
      const db = 20 * Math.log10(m);
      magDb[b] = db;
      if (db > maxDb) maxDb = db;
    }
    cols.push(magDb);
  }

  const plotX = 48;
  const plotW = W - plotX - 10;
  const plotH = H - 24;
  const colW = Math.max(1, plotW / Math.max(1, cols.length));

  for (let c = 0; c < cols.length; c++) {
    const col = cols[c];
    const x = plotX + (c / cols.length) * plotW;
    for (let b = 0; b < maxBin; b++) {
      const norm = Math.max(0, Math.min(1, (col[b] - (maxDb - 65)) / 65));
      const r = Math.floor(255 * Math.min(1, norm * 1.8));
      const g = Math.floor(255 * Math.max(0, (norm - 0.35) * 1.5));
      const bl = Math.floor(255 * Math.max(0, 0.6 - Math.abs(norm - 0.35) * 1.8));
      ctx.fillStyle = `rgb(${r},${g},${bl})`;
      const y = plotH - ((b + 1) / maxBin) * plotH;
      const bh = Math.max(1, plotH / maxBin + 0.6);
      ctx.fillRect(x, y, colW + 0.6, bh);
    }
  }

  // Frequency axis
  ctx.fillStyle = "#94a3b8";
  ctx.font = "10px monospace";
  const actualMaxF = Math.min(maxFreqHz, sr / 2);
  for (let f = 0; f <= actualMaxF; f += 1000) {
    const y = plotH - (f / actualMaxF) * plotH;
    ctx.fillText(`${f}`, 4, Math.max(10, y + 3));
  }

  // Overlay formant tracks if provided
  if (formantTracks && formantTracks.length > 0) {
    const dur = Math.max(1e-6, (endSec ?? audioBuffer.duration) - startSec);
    const colors = { f1_hz: "#38bdf8", f2_hz: "#4ade80", f3_hz: "#facc15" };
    for (const key of ["f1_hz", "f2_hz", "f3_hz"]) {
      ctx.fillStyle = colors[key];
      for (const tr of formantTracks) {
        const val = tr[key];
        if (!val || val > actualMaxF) continue;
        const x = plotX + ((tr.time_sec - startSec) / dur) * plotW;
        const y = plotH - (val / actualMaxF) * plotH;
        ctx.fillRect(x - 1.5, y - 1.5, 3, 3);
      }
    }
  }
}

// Levinson-Durbin LPC + Durand-Kerner complex root finder for client-side F1/F2/F3
function levinsonDurbin(r, order) {
  const a = new Float64Array(order + 1);
  const prev = new Float64Array(order + 1);
  a[0] = 1.0;
  let err = r[0];
  if (err <= 1e-12) return null;
  for (let i = 1; i <= order; i++) {
    let acc = r[i];
    for (let j = 1; j < i; j++) acc += a[j] * r[i - j];
    const k = -acc / err;
    if (!Number.isFinite(k) || Math.abs(k) >= 0.9999) return null;
    prev.set(a);
    a[i] = k;
    for (let j = 1; j < i; j++) a[j] = prev[j] + k * prev[i - j];
    err *= 1 - k * k;
    if (err <= 1e-12) return null;
  }
  return a;
}

function polyRootsDurandKerner(coeffs) {
  const n = coeffs.length - 1;
  const roots = [];
  for (let i = 0; i < n; i++) {
    const ang = (2 * Math.PI * i) / n + 0.13;
    roots.push({ re: 0.7 * Math.cos(ang), im: 0.7 * Math.sin(ang) });
  }
  const evalPoly = (z) => {
    let re = coeffs[0], im = 0;
    for (let i = 1; i <= n; i++) {
      const nr = re * z.re - im * z.im + coeffs[i];
      const ni = re * z.im + im * z.re;
      re = nr; im = ni;
    }
    return { re, im };
  };
  for (let iter = 0; iter < 60; iter++) {
    let maxStep = 0;
    for (let i = 0; i < n; i++) {
      const p = evalPoly(roots[i]);
      let dRe = 1, dIm = 0;
      for (let j = 0; j < n; j++) {
        if (i === j) continue;
        const diffRe = roots[i].re - roots[j].re;
        const diffIm = roots[i].im - roots[j].im;
        const nr = dRe * diffRe - dIm * diffIm;
        const ni = dRe * diffIm + dIm * diffRe;
        dRe = nr; dIm = ni;
      }
      const denom = dRe * dRe + dIm * dIm + 1e-18;
      const stepRe = (p.re * dRe + p.im * dIm) / denom;
      const stepIm = (p.im * dRe - p.re * dIm) / denom;
      roots[i].re -= stepRe;
      roots[i].im -= stepIm;
      maxStep = Math.max(maxStep, Math.hypot(stepRe, stepIm));
    }
    if (maxStep < 1e-7) break;
  }
  return roots;
}

export function analyzeFormantsClient(audioBuffer, startSec, endSec, opts = {}) {
  const srOrig = audioBuffer.sampleRate;
  const targetSr = opts.target_sr || 10000;
  const preEmph = opts.pre_emphasis ?? 0.97;
  const order = opts.lpc_order || 12;
  const frameMs = opts.frame_length_ms || 25;
  const shiftMs = opts.frame_shift_ms || 10;
  const maxFormant = opts.max_formant_hz || 5000;

  const monoFull = getMonoData(audioBuffer);
  const sIdx = Math.max(0, Math.floor(startSec * srOrig));
  const eIdx = Math.min(monoFull.length, Math.ceil(endSec * srOrig));
  const slice = monoFull.subarray(sIdx, eIdx);

  // Linear downsample to targetSr for stable LPC formant tracking
  const ratio = srOrig / targetSr;
  const outLen = Math.max(1, Math.floor(slice.length / ratio));
  const mono = new Float64Array(outLen);
  for (let i = 0; i < outLen; i++) {
    const pos = i * ratio;
    const idx = Math.floor(pos);
    const frac = pos - idx;
    const v0 = slice[idx] || 0;
    const v1 = slice[Math.min(idx + 1, slice.length - 1)] || 0;
    mono[i] = v0 + frac * (v1 - v0);
  }

  const emph = new Float64Array(outLen);
  emph[0] = mono[0];
  for (let i = 1; i < outLen; i++) emph[i] = mono[i] - preEmph * mono[i - 1];

  const frameLen = Math.max(32, Math.round((targetSr * frameMs) / 1000));
  const hopLen = Math.max(16, Math.round((targetSr * shiftMs) / 1000));
  const nFrames = Math.max(1, Math.floor((outLen - frameLen) / hopLen) + 1);
  const win = new Float64Array(frameLen);
  for (let i = 0; i < frameLen; i++) win[i] = 0.54 - 0.46 * Math.cos((2 * Math.PI * i) / (frameLen - 1));

  let peakDb = -120;
  const rmsList = [];
  for (let f = 0; f < nFrames; f++) {
    const s = f * hopLen;
    let sumSq = 0;
    for (let i = 0; i < frameLen && s + i < outLen; i++) sumSq += mono[s + i] * mono[s + i];
    const db = 20 * Math.log10(Math.sqrt(sumSq / frameLen + 1e-12));
    rmsList.push(db);
    if (db > peakDb) peakDb = db;
  }

  const tracks = [];
  for (let f = 0; f < nFrames; f++) {
    const s = f * hopLen;
    const tCenter = startSec + (s + frameLen / 2) / targetSr;
    const frame = new Float64Array(frameLen);
    let zc = 0;
    for (let i = 0; i < frameLen && s + i < outLen; i++) {
      frame[i] = emph[s + i] * win[i];
      if (i > 0 && (mono[s + i] >= 0) !== (mono[s + i - 1] >= 0)) zc++;
    }
    const zcr = zc / frameLen;
    const flags = [];
    if (rmsList[f] < peakDb - 30) flags.push("LOW_ENERGY");
    if (zcr > 0.35) flags.push("VOICELESS_OR_FRICATIVE");

    const r = new Float64Array(order + 1);
    for (let lag = 0; lag <= order; lag++) {
      let acc = 0;
      for (let i = 0; i < frameLen - lag; i++) acc += frame[i] * frame[i + lag];
      r[lag] = acc;
    }
    const a = levinsonDurbin(r, order);
    if (!a) {
      flags.push("UNRELIABLE_LPC");
      tracks.push({ frame_index: f, time_sec: +tCenter.toFixed(4), f1_hz: null, f2_hz: null, f3_hz: null, b1_hz: null, b2_hz: null, b3_hz: null, rms_db: +rmsList[f].toFixed(1), flags });
      continue;
    }

    const roots = polyRootsDurandKerner(a);
    const cands = [];
    for (const rt of roots) {
      if (rt.im < 0.001) continue;
      const freq = Math.atan2(rt.im, rt.re) * (targetSr / (2 * Math.PI));
      const mag = Math.min(0.999999, Math.max(1e-9, Math.hypot(rt.re, rt.im)));
      const bw = -0.5 * (targetSr / (2 * Math.PI)) * Math.log(mag);
      if (freq >= 200 && freq <= maxFormant && bw > 0 && bw <= 450) {
        cands.push({ freq, bw });
      }
    }
    cands.sort((x, y) => x.freq - y.freq);
    const mergedCands = [];
    for (const c of cands) {
      if (mergedCands.length && (c.freq - mergedCands[mergedCands.length - 1].freq) < 220) {
        if (c.bw < mergedCands[mergedCands.length - 1].bw) mergedCands[mergedCands.length - 1] = c;
      } else {
        mergedCands.push(c);
      }
    }
    cands.length = 0;
    cands.push(...mergedCands);
    tracks.push({
      frame_index: f,
      time_sec: +tCenter.toFixed(4),
      f1_hz: cands[0] ? +cands[0].freq.toFixed(1) : null,
      f2_hz: cands[1] ? +cands[1].freq.toFixed(1) : null,
      f3_hz: cands[2] ? +cands[2].freq.toFixed(1) : null,
      b1_hz: cands[0] ? +cands[0].bw.toFixed(1) : null,
      b2_hz: cands[1] ? +cands[1].bw.toFixed(1) : null,
      b3_hz: cands[2] ? +cands[2].bw.toFixed(1) : null,
      rms_db: +rmsList[f].toFixed(1),
      flags,
    });
  }

  const reliable = tracks.filter((t) => !t.flags.includes("LOW_ENERGY") && !t.flags.includes("VOICELESS_OR_FRICATIVE"));
  const pool = reliable.length ? reliable : tracks;
  const median = (arr) => {
    const v = arr.filter((x) => x !== null).sort((a, b) => a - b);
    if (!v.length) return null;
    const m = Math.floor(v.length / 2);
    return +(v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2).toFixed(1);
  };

  return {
    config: { target_sr: targetSr, pre_emphasis: preEmph, lpc_order: order, frame_length_ms: frameMs, frame_shift_ms: shiftMs, max_formant_hz: maxFormant },
    summary: {
      F1: { median: median(pool.map((t) => t.f1_hz)) },
      F2: { median: median(pool.map((t) => t.f2_hz)) },
      F3: { median: median(pool.map((t) => t.f3_hz)) },
      B1: { median: median(pool.map((t) => t.b1_hz)) },
      B2: { median: median(pool.map((t) => t.b2_hz)) },
      B3: { median: median(pool.map((t) => t.b3_hz)) },
      total_frames: tracks.length,
      reliable_frames: reliable.length,
    },
    tracks,
  };
}

export async function processAudioClient(audioBuffer, op, params = {}) {
  const sr = audioBuffer.sampleRate;
  const outCh = op === "mono" ? 1 : audioBuffer.numberOfChannels;
  const offline = new OfflineAudioContext(outCh, audioBuffer.length, sr);
  const src = offline.createBufferSource();
  src.buffer = audioBuffer;

  if (op === "highpass" || op === "lowpass" || op === "bandpass") {
    const filter = offline.createBiquadFilter();
    filter.type = op;
    if (op === "bandpass") {
      const lo = params.lowHz || 300;
      const hi = params.highHz || 3400;
      filter.frequency.value = Math.sqrt(lo * hi);
      filter.Q.value = filter.frequency.value / Math.max(10, hi - lo);
    } else {
      filter.frequency.value = params.cutoffHz || (op === "highpass" ? 120 : 3400);
      filter.Q.value = 0.707;
    }
    src.connect(filter);
    filter.connect(offline.destination);
  } else if (op === "normalize") {
    const gain = offline.createGain();
    let peak = 0;
    for (let c = 0; c < audioBuffer.numberOfChannels; c++) {
      const d = audioBuffer.getChannelData(c);
      for (let i = 0; i < d.length; i++) peak = Math.max(peak, Math.abs(d[i]));
    }
    const targetLin = Math.pow(10, (params.targetDbfs ?? -3) / 20);
    gain.gain.value = peak > 1e-6 ? targetLin / peak : 1.0;
    src.connect(gain);
    gain.connect(offline.destination);
  } else {
    src.connect(offline.destination);
  }
  src.start(0);
  return await offline.startRendering();
}

export function detectVadClient(audioBuffer, thresholdDb = -32, minSpeechSec = 0.15) {
  const sr = audioBuffer.sampleRate;
  const mono = getMonoData(audioBuffer);
  const frameLen = Math.max(1, Math.round(sr * 0.03));
  const hopLen = Math.max(1, Math.round(sr * 0.015));
  const nFrames = Math.floor((mono.length - frameLen) / hopLen);
  const rmsDb = [];
  let peakDb = -120;
  for (let i = 0; i < nFrames; i++) {
    let s = 0;
    const off = i * hopLen;
    for (let j = 0; j < frameLen; j++) s += mono[off + j] * mono[off + j];
    const db = 20 * Math.log10(Math.sqrt(s / frameLen + 1e-12));
    rmsDb.push(db);
    if (db > peakDb) peakDb = db;
  }
  const thresh = peakDb + thresholdDb;
  const segs = [];
  let active = false, start = 0;
  for (let i = 0; i < nFrames; i++) {
    const t = (i * hopLen) / sr;
    if (rmsDb[i] >= thresh && !active) { active = true; start = t; }
    else if (rmsDb[i] < thresh && active) {
      active = false;
      if (t - start >= minSpeechSec) segs.push({ start: +start.toFixed(4), end: +t.toFixed(4), duration: +(t - start).toFixed(4) });
    }
  }
  if (active) {
    const end = audioBuffer.duration;
    if (end - start >= minSpeechSec) segs.push({ start: +start.toFixed(4), end: +end.toFixed(4), duration: +(end - start).toFixed(4) });
  }
  return segs;
}
