/**
 * High-DPI Canvas Forensic Waveform Workspace.
 * Supports: Play/Pause/Stop/Seek, Zoom In/Out, Horizontal Scroll, Playback Speed,
 * Drag-to-Select interval with Start/End/Duration, Play Selection, and WAV Export.
 */
import { getMonoData } from "./dsp.js";

export class WaveformController {
  constructor(canvas, role, color, onSelectionChange) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.role = role;
    this.color = color;
    this.onSelectionChange = onSelectionChange;

    this.audioCtx = null;
    this.audioBuffer = null;
    this.mono = null;
    this.zoom = 1.0;       // 1.0 = full audio visible
    this.scrollFrac = 0.0; // 0.0 to 1.0
    this.playbackRate = 1.0;

    this.selStart = 0;
    this.selEnd = 0;
    this.isDragging = false;
    this.dragAnchorSec = 0;

    this.sourceNode = null;
    this.isPlaying = false;
    this.playStartCtxTime = 0;
    this.playOffsetSec = 0;
    this.playStopAtSec = null;
    this.cursorSec = 0;
    this.rafId = null;

    this._bindMouse();
    this.draw();
  }

  _ensureCtx() {
    if (!this.audioCtx) {
      this.audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    }
    if (this.audioCtx.state === "suspended") this.audioCtx.resume();
    return this.audioCtx;
  }

  setBuffer(audioBuffer) {
    this.stop();
    this.audioBuffer = audioBuffer;
    this.mono = audioBuffer ? getMonoData(audioBuffer) : null;
    this.zoom = 1.0;
    this.scrollFrac = 0.0;
    this.cursorSec = 0;
    this.selStart = 0;
    this.selEnd = audioBuffer ? Math.min(1.0, audioBuffer.duration) : 0;
    if (this.onSelectionChange) this.onSelectionChange(this.selStart, this.selEnd);
    this.draw();
  }

  getVisibleWindow() {
    if (!this.audioBuffer) return { viewStart: 0, viewEnd: 1 };
    const dur = this.audioBuffer.duration;
    const span = dur / this.zoom;
    const maxStart = Math.max(0, dur - span);
    const viewStart = maxStart * this.scrollFrac;
    return { viewStart, viewEnd: viewStart + span };
  }

  xToSec(x) {
    const rect = this.canvas.getBoundingClientRect();
    const frac = Math.max(0, Math.min(1, (x - rect.left) / rect.width));
    const { viewStart, viewEnd } = this.getVisibleWindow();
    return viewStart + frac * (viewEnd - viewStart);
  }

  _bindMouse() {
    this.canvas.addEventListener("mousedown", (e) => {
      if (!this.audioBuffer) return;
      const t = this.xToSec(e.clientX);
      this.isDragging = true;
      this.dragAnchorSec = t;
      this.cursorSec = t;
      this.selStart = t;
      this.selEnd = t;
      this.draw();
    });

    window.addEventListener("mousemove", (e) => {
      if (!this.isDragging || !this.audioBuffer) return;
      const t = this.xToSec(e.clientX);
      this.selStart = Math.min(this.dragAnchorSec, t);
      this.selEnd = Math.max(this.dragAnchorSec, t);
      if (this.onSelectionChange) this.onSelectionChange(this.selStart, this.selEnd);
      this.draw();
    });

    window.addEventListener("mouseup", () => {
      if (!this.isDragging) return;
      this.isDragging = false;
      if (this.onSelectionChange) this.onSelectionChange(this.selStart, this.selEnd);
      this.draw();
    });
  }

  setZoom(factor) {
    this.zoom = Math.max(1.0, Math.min(64.0, factor));
    this.draw();
  }

  setScroll(frac) {
    this.scrollFrac = Math.max(0.0, Math.min(1.0, frac));
    this.draw();
  }

  setSelection(start, end) {
    if (!this.audioBuffer) return;
    this.selStart = Math.max(0, Math.min(this.audioBuffer.duration, start));
    this.selEnd = Math.max(this.selStart, Math.min(this.audioBuffer.duration, end));
    this.cursorSec = this.selStart;
    if (this.onSelectionChange) this.onSelectionChange(this.selStart, this.selEnd);
    this.draw();
  }

  play(fromSec = null, toSec = null) {
    if (!this.audioBuffer) return;
    const ctx = this._ensureCtx();
    this.stop(false);

    const start = fromSec !== null ? Math.max(0, fromSec) : this.cursorSec;
    const end = toSec !== null ? Math.min(this.audioBuffer.duration, toSec) : this.audioBuffer.duration;
    const dur = Math.max(0.01, end - start);

    const src = ctx.createBufferSource();
    src.buffer = this.audioBuffer;
    src.playbackRate.value = this.playbackRate;
    src.connect(ctx.destination);
    src.start(0, start, dur);

    this.sourceNode = src;
    this.isPlaying = true;
    this.playStartCtxTime = ctx.currentTime;
    this.playOffsetSec = start;
    this.playStopAtSec = end;

    src.onended = () => {
      if (this.sourceNode === src) {
        this.isPlaying = false;
        this.sourceNode = null;
        this.draw();
      }
    };
    this._tick();
  }

  pause() {
    if (!this.isPlaying || !this.audioCtx) return;
    this.cursorSec = this.playOffsetSec + (this.audioCtx.currentTime - this.playStartCtxTime) * this.playbackRate;
    this.stop(false);
  }

  stop(resetCursor = true) {
    if (this.sourceNode) {
      try { this.sourceNode.stop(); } catch (_) {}
      this.sourceNode = null;
    }
    this.isPlaying = false;
    if (this.rafId) cancelAnimationFrame(this.rafId);
    if (resetCursor) this.cursorSec = 0;
    this.draw();
  }

  _tick() {
    if (!this.isPlaying || !this.audioCtx) return;
    this.cursorSec = this.playOffsetSec + (this.audioCtx.currentTime - this.playStartCtxTime) * this.playbackRate;
    if (this.playStopAtSec !== null && this.cursorSec >= this.playStopAtSec) {
      this.cursorSec = this.playStopAtSec;
      this.isPlaying = false;
      this.draw();
      return;
    }
    this.draw();
    this.rafId = requestAnimationFrame(() => this._tick());
  }

  draw() {
    const ctx = this.ctx;
    const W = this.canvas.width;
    const H = this.canvas.height;
    const rulerH = 22;
    const waveH = H - rulerH;
    const midY = rulerH + waveH / 2;

    ctx.fillStyle = "#070b14";
    ctx.fillRect(0, 0, W, H);

    // Ruler background
    ctx.fillStyle = "#0f172a";
    ctx.fillRect(0, 0, W, rulerH);
    ctx.strokeStyle = "#1e293b";
    ctx.beginPath();
    ctx.moveTo(0, rulerH); ctx.lineTo(W, rulerH);
    ctx.moveTo(0, midY); ctx.lineTo(W, midY);
    ctx.stroke();

    if (!this.audioBuffer || !this.mono) {
      ctx.fillStyle = "#64748b";
      ctx.font = "13px sans-serif";
      ctx.fillText(`Import ${this.role} audio evidence to display waveform`, 16, midY + 4);
      return;
    }

    const sr = this.audioBuffer.sampleRate;
    const { viewStart, viewEnd } = this.getVisibleWindow();
    const span = Math.max(1e-6, viewEnd - viewStart);

    // Time ruler ticks
    ctx.fillStyle = "#94a3b8";
    ctx.font = "10px monospace";
    const tickCount = 10;
    for (let i = 0; i <= tickCount; i++) {
      const t = viewStart + (i / tickCount) * span;
      const x = (i / tickCount) * W;
      ctx.strokeStyle = "#334155";
      ctx.beginPath(); ctx.moveTo(x, rulerH - 5); ctx.lineTo(x, rulerH); ctx.stroke();
      ctx.fillText(`${t.toFixed(2)}s`, Math.min(W - 38, x + 2), 13);
    }

    // Selection highlight
    if (this.selEnd > this.selStart) {
      const sx = ((this.selStart - viewStart) / span) * W;
      const ex = ((this.selEnd - viewStart) / span) * W;
      ctx.fillStyle = "rgba(245, 158, 11, 0.22)";
      ctx.fillRect(sx, rulerH, Math.max(2, ex - sx), waveH);
      ctx.strokeStyle = "#f59e0b";
      ctx.beginPath();
      ctx.moveTo(sx, rulerH); ctx.lineTo(sx, H);
      ctx.moveTo(ex, rulerH); ctx.lineTo(ex, H);
      ctx.stroke();
    }

    // Min/max envelope per pixel column
    const sStart = Math.floor(viewStart * sr);
    const sEnd = Math.min(this.mono.length, Math.ceil(viewEnd * sr));
    const samplesPerPx = Math.max(1, (sEnd - sStart) / W);

    ctx.strokeStyle = this.color;
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let px = 0; px < W; px++) {
      const a = sStart + Math.floor(px * samplesPerPx);
      const b = Math.min(this.mono.length, a + Math.ceil(samplesPerPx));
      let minV = 0, maxV = 0;
      for (let i = a; i < b; i++) {
        const v = this.mono[i];
        if (v < minV) minV = v;
        if (v > maxV) maxV = v;
      }
      const y1 = midY - maxV * (waveH * 0.45);
      const y2 = midY - minV * (waveH * 0.45);
      ctx.moveTo(px, y1);
      ctx.lineTo(px, y2);
    }
    ctx.stroke();

    // Playhead cursor
    if (this.cursorSec >= viewStart && this.cursorSec <= viewEnd) {
      const cx = ((this.cursorSec - viewStart) / span) * W;
      ctx.strokeStyle = "#ef4444";
      ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.moveTo(cx, rulerH); ctx.lineTo(cx, H); ctx.stroke();
    }
  }
}
