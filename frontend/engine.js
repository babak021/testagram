// Browser-only video engine (Mediabunny / WebCodecs). No network, no API: everything runs on the user's device.
import {
  Input, BlobSource, ALL_FORMATS, Output, Mp4OutputFormat, BufferTarget, CanvasSink, CanvasSource,
  AudioBufferSink, AudioBufferSource, getFirstEncodableVideoCodec, canEncodeAudio, QUALITY_HIGH,
} from 'mediabunny';

export const ASPECTS = { orig: null, '9:16': [1080, 1920], '1:1': [1080, 1080], '4:5': [1080, 1350] };
export const supported = () => typeof VideoEncoder === 'function' && typeof AudioEncoder === 'function' && typeof OffscreenCanvas === 'function';

export async function probe(file) {
  const input = new Input({ source: new BlobSource(file), formats: ALL_FORMATS });
  const v = await input.getPrimaryVideoTrack();
  if (!v) throw new Error('no-video');
  const a = await input.getPrimaryAudioTrack();
  return { input, v, a, width: await v.getDisplayWidth(), height: await v.getDisplayHeight(), duration: await input.computeDuration(), hasAudio: !!a };
}

export function outSize(w, h, aspect) {
  const even = (n) => Math.max(2, Math.round(n / 2) * 2);
  const fixed = ASPECTS[aspect];
  if (fixed) return fixed;
  const k = Math.min(1, 1920 / Math.max(w, h));
  return [even(w * k), even(h * k)];
}

export const filterCss = (f) => `brightness(${f.b}) contrast(${f.c}) saturate(${f.s}) grayscale(${f.g || 0}) sepia(${f.sep || 0})`;

const RTL = /[\u0590-\u08FF]/;

// Draws the subtitle active at time t (source timeline, seconds). Same code for preview overlay and export.
export function drawSubs(ctx, W, H, subs, t, st) {
  const cur = subs.filter((s) => t >= s.s && t < s.e && s.t.trim());
  if (!cur.length) return;
  const fs = Math.round(Math.min(W, H) * st.size / 100), lh = fs * 1.45, maxW = W * 0.86, padX = fs * 0.5;
  ctx.save();
  ctx.font = `700 ${fs}px Vazirmatn, sans-serif`;
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.lineJoin = 'round';
  const lines = [];
  for (const s of cur) {
    ctx.direction = RTL.test(s.t) ? 'rtl' : 'ltr';
    for (const para of s.t.split('\n')) {
      let line = '';
      for (const w of para.split(/\s+/).filter(Boolean)) {
        const next = line ? line + ' ' + w : w;
        if (line && ctx.measureText(next).width > maxW) { lines.push([line, ctx.direction]); line = w; } else line = next;
      }
      if (line) lines.push([line, ctx.direction]);
    }
  }
  const block = lines.length * lh;
  const top = st.pos === 'top' ? H * 0.12 : st.pos === 'middle' ? (H - block) / 2 : H * 0.80 - block;
  lines.forEach(([txt, dir], i) => {
    const y = top + lh * i + lh / 2;
    ctx.direction = dir;
    if (st.bg) {
      const w = ctx.measureText(txt).width + padX * 2, h = lh * 0.92;
      ctx.fillStyle = 'rgba(0,0,0,.6)';
      ctx.beginPath(); ctx.roundRect(W / 2 - w / 2, y - h / 2, w, h, fs * 0.28); ctx.fill();
    } else {
      ctx.strokeStyle = 'rgba(0,0,0,.85)'; ctx.lineWidth = Math.max(3, fs * 0.14); ctx.strokeText(txt, W / 2, y);
    }
    ctx.fillStyle = st.color; ctx.fillText(txt, W / 2, y);
  });
  ctx.restore();
}

async function ensureAac() {
  if (await canEncodeAudio('aac')) return;
  (await import('@mediabunny/aac-encoder')).registerAacEncoder(); // wasm fallback for browsers without a native AAC encoder
}

export const TRANS = { none: 'برش ساده', fade: 'محو تدریجی', dip: 'محو به سیاه', slide: 'لغزش', wipe: 'پرده' };
export const MAX_TOTAL = 600; // seconds: the whole mix is built in memory (~230 MB at 10 min)
const FPS = 30, SR = 48000;
const len = (c) => c.trim[1] - c.trim[0];

/** Timeline layout. d[i] = overlap between clip i and i+1 (never more than half of either clip), S[i] = start of clip i on the output. */
export function plan(clips) {
  const n = clips.length;
  const d = clips.map((c, i) => (i < n - 1 && c.tr && c.tr.type !== 'none') ? Math.max(0, Math.min(c.tr.dur, len(c) * 0.5, len(clips[i + 1]) * 0.5)) : 0);
  const S = [0];
  for (let i = 0; i < n - 1; i++) S.push(S[i] + len(clips[i]) - d[i]);
  return { d, S, total: n ? S[n - 1] + len(clips[n - 1]) : 0 };
}

export async function thumb(info, t) {
  const sink = new CanvasSink(info.v, { width: 192, height: 128, fit: 'cover' });
  const r = await sink.getCanvas(Math.min(Math.max(0, t), Math.max(0, info.duration - 0.05)));
  if (!r) return '';
  const c = document.createElement('canvas'); c.width = 192; c.height = 128;
  c.getContext('2d').drawImage(r.canvas, 0, 0);
  return c.toDataURL('image/jpeg', 0.72);
}

/** Sequential frame reader: frames are consumed in order, only the current and the next one are kept. */
function reader(sink, a, b) {
  const it = sink.canvases(a, b);
  let cur = null, next = null, started = false;
  const adv = async () => { const r = await it.next(); return r.done ? null : r.value; };
  return {
    async at(ts) {
      if (!started) { started = true; cur = await adv(); next = cur ? await adv() : null; }
      while (next && next.timestamp <= ts) { cur = next; next = await adv(); }
      return cur ? cur.canvas : null;
    },
    close() { it.return?.(); },
  };
}

function compose(ctx, W, H, A, B, p, type, f) {
  const draw = (c, x = 0, alpha = 1) => { if (!c) return; ctx.globalAlpha = alpha; ctx.filter = f; ctx.drawImage(c, x, 0); ctx.filter = 'none'; ctx.globalAlpha = 1; };
  ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, H);
  if (!B) return draw(A);
  if (type === 'fade') { draw(A); draw(B, 0, p); }
  else if (type === 'dip') { if (p < 0.5) draw(A, 0, 1 - 2 * p); else draw(B, 0, 2 * p - 1); }
  else if (type === 'slide') { draw(A, -W * p * 0.3); draw(B, W * (1 - p)); }
  else if (type === 'wipe') { draw(A); ctx.save(); ctx.beginPath(); ctx.rect(W * (1 - p), 0, W * p, H); ctx.clip(); draw(B); ctx.restore(); } // reveals from the right: natural for RTL
  else draw(p < 0.5 ? A : B);
}

/** o: {clips:[{info,trim:[s,e],tr:{type,dur}}], aspect, filter, subs, subStyle, music:File|null, musicVol, origVol, scale?, onProgress, signal} -> Blob (mp4). Subtitle times are output-timeline seconds. */
export async function render(o) {
  const clips = o.clips, n = clips.length;
  if (!n) throw new Error('no-clips');
  const { d, S, total } = plan(clips);
  if (total > MAX_TOTAL + 0.01) throw new Error('too-long');
  let [W, H] = outSize(clips[0].info.width, clips[0].info.height, o.aspect);
  if (o.scale && o.scale < 1) { const ev = (x) => Math.max(2, Math.round(x * o.scale / 2) * 2); W = ev(W); H = ev(H); }
  const useOrig = o.origVol > 0 && clips.some((c) => c.info.hasAudio), useMusic = !!o.music;
  const codec = await getFirstEncodableVideoCodec(['avc', 'vp9', 'av1'], { width: W, height: H });
  if (!codec) throw new Error('no-encoder');
  if (useOrig || useMusic) await ensureAac();

  const target = new BufferTarget();
  const out = new Output({ format: new Mp4OutputFormat({ fastStart: 'in-memory' }), target });
  const cv = new OffscreenCanvas(W, H), ctx = cv.getContext('2d');
  const vSrc = new CanvasSource(cv, { codec, bitrate: o.scale && o.scale < 1 ? 1_500_000 : QUALITY_HIGH });
  out.addVideoTrack(vSrc);
  const aSrc = (useOrig || useMusic) ? new AudioBufferSource({ codec: 'aac', bitrate: 128000 }) : null;
  if (aSrc) out.addAudioTrack(aSrc);
  await out.start();
  const stop = () => { if (o.signal?.aborted) throw new DOMException('cancelled', 'AbortError'); };
  const prog = (p) => o.onProgress?.(Math.min(1, p));
  const rd = new Array(n).fill(null);

  try {
    await document.fonts?.load('700 40px Vazirmatn', 'سلام');
    const sinks = clips.map((c) => new CanvasSink(c.info.v, { width: W, height: H, fit: 'cover' }));
    const f = filterCss(o.filter), N = Math.max(1, Math.round(total * FPS));
    const frameOf = (i, t) => { if (!rd[i]) rd[i] = reader(sinks[i], clips[i].trim[0], clips[i].trim[1]); return rd[i].at(clips[i].trim[0] + (t - S[i])); };
    for (let k = 0; k < N; k++) {
      stop();
      const t = Math.min(k / FPS, total - 0.001);
      const act = [];
      for (let i = 0; i < n; i++) if (t >= S[i] - 1e-6 && t < S[i] + len(clips[i])) act.push(i);
      if (!act.length) act.push(n - 1);
      for (let i = 0; i < n; i++) if (rd[i] && i < act[0]) { rd[i].close(); rd[i] = null; }
      const A = await frameOf(act[0], t);
      let B = null, p = 0;
      if (act.length > 1) { B = await frameOf(act[1], t); p = Math.min(1, Math.max(0, (t - S[act[1]]) / d[act[0]])); }
      compose(ctx, W, H, A, B, p, clips[act[0]].tr?.type, f);
      drawSubs(ctx, W, H, o.subs, t, o.subStyle);
      await vSrc.add(k / FPS, 1 / FPS);
      prog((k / N) * (aSrc ? 0.8 : 0.98));
    }
    rd.forEach((r) => r?.close());
    vSrc.close();

    if (aSrc) {
      const total_n = Math.ceil(total * SR), L = new Float32Array(total_n), R = new Float32Array(total_n);
      if (useOrig) {
        for (let i = 0; i < n; i++) {
          const c = clips[i];
          if (!c.info.hasAudio) continue;
          const fin = i > 0 && d[i - 1] > 0 ? d[i - 1] : 0, fout = i < n - 1 && d[i] > 0 ? d[i] : 0, end = S[i] + len(c);
          for await (const { buffer, timestamp } of new AudioBufferSink(c.info.a).buffers(c.trim[0], c.trim[1])) {
            stop();
            const bs = buffer.sampleRate, c0 = buffer.getChannelData(0), c1 = buffer.numberOfChannels > 1 ? buffer.getChannelData(1) : c0;
            const g0 = S[i] + timestamp - c.trim[0], g1 = g0 + buffer.length / bs;
            const from = Math.max(Math.ceil(g0 * SR), Math.ceil(S[i] * SR)), to = Math.min(Math.floor(g1 * SR), Math.floor(end * SR), total_n);
            for (let di = from; di < to; di++) {
              const pos = (di / SR - g0) * bs, j = Math.max(0, Math.min(buffer.length - 1, Math.floor(pos))), j2 = Math.min(j + 1, buffer.length - 1), fr = pos - Math.floor(pos);
              const tl = di / SR;
              const g = o.origVol * (fin ? Math.min(1, (tl - S[i]) / fin) : 1) * (fout ? Math.min(1, (end - tl) / fout) : 1);
              L[di] += (c0[j] * (1 - fr) + c0[j2] * fr) * g; R[di] += (c1[j] * (1 - fr) + c1[j2] * fr) * g;
            }
          }
        }
      }
      if (useMusic) {
        const m = await new OfflineAudioContext(2, 1, SR).decodeAudioData(await o.music.arrayBuffer());
        const m0 = m.getChannelData(0), m1 = m.numberOfChannels > 1 ? m.getChannelData(1) : m0;
        for (let di = 0; di < total_n; di++) {
          const g = o.musicVol * Math.min(1, Math.max(0, (total - di / SR) / 1.5));
          L[di] += m0[di % m0.length] * g; R[di] += m1[di % m1.length] * g;
        }
      }
      for (let s = 0; s < total_n; s += SR) {
        stop();
        const cnt = Math.min(SR, total_n - s), ab = new AudioBuffer({ length: cnt, sampleRate: SR, numberOfChannels: 2 });
        const l = L.subarray(s, s + cnt), r = R.subarray(s, s + cnt);
        for (let q = 0; q < cnt; q++) { l[q] = l[q] > 1 ? 1 : l[q] < -1 ? -1 : l[q]; r[q] = r[q] > 1 ? 1 : r[q] < -1 ? -1 : r[q]; }
        ab.copyToChannel(l, 0); ab.copyToChannel(r, 1);
        await aSrc.add(ab);
        prog(0.8 + 0.19 * (s / total_n));
      }
      aSrc.close();
    }
    prog(0.99);
    await out.finalize();
  } catch (e) {
    rd.forEach((r) => r?.close());
    await out.cancel().catch(() => {});
    throw e;
  }
  return new Blob([target.buffer], { type: 'video/mp4' });
}
