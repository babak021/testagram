import { probe, render, supported, outSize, drawSubs, plan, thumb, TRANS, MAX_TOTAL } from './engine.js';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const FA = '۰۱۲۳۴۵۶۷۸۹';
const fa = (v) => String(v).replace(/\d/g, (d) => FA[d]);
const fmt = (t) => { t = Math.max(0, t); const m = Math.floor(t / 60), s = (t % 60).toFixed(1).padStart(4, '0'); return fa(`${m}:${s}`); };
const MAX_IN = 700 * 1048576;

const LOOKS = {
  none: { b: 1, c: 1, s: 1, g: 0, sep: 0 }, warm: { b: 1.04, c: 1.05, s: 1.15, g: 0, sep: 0.18 },
  cool: { b: 1, c: 1.06, s: 0.95, g: 0, sep: 0 }, cine: { b: 0.96, c: 1.18, s: 0.88, g: 0, sep: 0.08 },
  bw: { b: 1, c: 1.12, s: 1, g: 1, sep: 0 },
};
const st = { clips: [], sel: 0, aspect: 'orig', look: { ...LOOKS.none }, subs: [], sub: { size: 5.2, pos: 'bottom', color: '#ffffff', bg: true },
  music: null, musicVol: 0.35, origVol: 1, abort: null, result: null };

const vid = $('#vid'), cv = $('#ov'), ctx = cv.getContext('2d'), stage = $('#stage'), mus = new Audio();

if (!supported()) { $('#unsupported').hidden = false; $('#drop').hidden = true; }

/* ---------- clips ---------- */
const cur = () => st.clips[st.sel];
const clipLen = (c) => c.trim[1] - c.trim[0];
const offset = () => plan(st.clips).S[st.sel] || 0;  // where the selected clip starts on the output timeline
async function addClip(file, firstLoad) {
  if (!file) return;
  if (file.size > MAX_IN) return msg(`حجم ویدیو بیشتر از ${fa(700)} مگابایت است؛ ابتدا آن را کوتاه کنید`, true);
  msg('در حال خواندن ویدیو…');
  try {
    const info = await probe(file);
    const c = { file, info, url: URL.createObjectURL(file), trim: [0, Math.round(info.duration * 10) / 10], tr: { type: 'fade', dur: 0.6 }, thumb: '' };
    if (plan([...st.clips, c]).total > MAX_TOTAL) { URL.revokeObjectURL(c.url); return msg(`مجموع طول ویدیو حداکثر ${fa(MAX_TOTAL / 60)} دقیقه است`, true); }
    st.clips.push(c);
    thumb(info, 0.5).then((u) => { c.thumb = u; strip(); }).catch(() => {});
    $('#drop').hidden = true; $('#work').hidden = false;
    select(st.clips.length - 1);
    msg('');
  } catch (e) { msg(e.message === 'no-video' ? 'ویدیو در این فایل پیدا نشد' : 'این فرمت پشتیبانی نمی‌شود (mp4، mov، webm)', true); }
}
function select(i) {
  st.sel = Math.min(Math.max(0, i), st.clips.length - 1);
  const c = cur(); vid.src = c.url; vid.load();
  $('#meta').textContent = `${fa(c.info.width)}×${fa(c.info.height)} · ${fmt(c.info.duration)}${c.info.hasAudio ? '' : ' · بدون صدا'}`;
  $('#ts').max = $('#te').max = c.info.duration;
  $('#oaudio').disabled = !st.clips.some((x) => x.info.hasAudio);
  layout(); trimUI(); strip();
}
function strip() {
  const box = $('#strip'); box.textContent = '';
  const { d, total } = plan(st.clips), last = st.clips.length - 1;
  st.clips.forEach((c, i) => {
    const el = document.createElement('div'); el.className = 'clip' + (i === st.sel ? ' on' : '');
    el.innerHTML = '<button type="button" class="pick" aria-label="انتخاب"><img alt="" hidden><b class="num"></b><small></small></button><div class="ops"><button type="button" class="btn sm ghost" data-a="l" aria-label="یک جا به قبل" title="یک جا به قبل">→</button><button type="button" class="btn sm ghost" data-a="r" aria-label="یک جا به بعد" title="یک جا به بعد">←</button><button type="button" class="btn sm ghost danger" data-a="x" aria-label="حذف کلیپ" title="حذف کلیپ">✕</button></div>';
    const im = $('img', el); if (c.thumb) { im.src = c.thumb; im.hidden = false; }
    $('b', el).textContent = fa(i + 1); $('small', el).textContent = fmt(clipLen(c));
    $('.pick', el).onclick = () => select(i);
    $('[data-a=l]', el).disabled = i === 0; $('[data-a=r]', el).disabled = i === last;
    $$('.ops button', el).forEach((b) => b.onclick = () => {
      const a = b.dataset.a;
      if (a === 'x') { URL.revokeObjectURL(c.url); st.clips.splice(i, 1); if (!st.clips.length) return location.reload(); st.sel = Math.min(st.sel, st.clips.length - 1); select(st.sel); }
      else { const j = a === 'l' ? i - 1 : i + 1; if (j < 0 || j > last) return; [st.clips[i], st.clips[j]] = [st.clips[j], st.clips[i]]; select(st.sel === i ? j : st.sel === j ? i : st.sel); }
    });
    box.append(el);
    if (i < last) {
      const t = document.createElement('label'); t.className = 'tr';
      t.innerHTML = '<span>انتقال</span><select aria-label="نوع انتقال">' + Object.entries(TRANS).map(([k, l]) => `<option value="${k}"${c.tr.type === k ? ' selected' : ''}>${l}</option>`).join('') + '</select>';
      $('select', t).onchange = (ev) => { c.tr.type = ev.target.value; strip(); };
      if (c.tr.type !== 'none') {
        const r = document.createElement('input'); r.type = 'range'; r.min = 0.2; r.max = 2; r.step = 0.1; r.value = c.tr.dur; r.setAttribute('aria-label', 'مدت انتقال');
        r.oninput = (ev) => { c.tr.dur = +ev.target.value; $('small', t).textContent = fa(c.tr.dur.toFixed(1)) + ' ثانیه'; }; r.onchange = strip;
        const sm = document.createElement('small'); sm.textContent = fa(d[i].toFixed(1)) + ' ثانیه'; t.append(r, sm);
      }
      box.append(t);
    }
  });
  $('#ccount').textContent = fa(st.clips.length); $('#tdur').textContent = fmt(total);
  $('#total').textContent = fmt(total);
}
function msg(t, err) { const m = $('#msg'); m.textContent = t; m.className = 'help' + (err ? ' err' : ''); m.hidden = !t; }

/* ---------- stage / preview ---------- */
function layout() {
  const [W, H] = outSize(st.clips[0].info.width, st.clips[0].info.height, st.aspect);
  stage.style.aspectRatio = `${W} / ${H}`;
  cv.width = Math.round(W / 2); cv.height = Math.round(H / 2);
  vid.style.filter = lookCss(); frame();
}
const lookCss = () => { const l = st.look; return `brightness(${l.b}) contrast(${l.c}) saturate(${l.s}) grayscale(${l.g}) sepia(${l.sep})`; };
let queued = false;
function frame() {
  if (queued) return; queued = true;
  requestAnimationFrame(draw);
}
function draw() {
  queued = false;
  ctx.clearRect(0, 0, cv.width, cv.height);
  const c = cur();
  if (c) drawSubs(ctx, cv.width, cv.height, st.subs, offset() + vid.currentTime - c.trim[0], st.sub);
  const [a, b] = c ? c.trim : [0, 0];
  if (!vid.paused && vid.currentTime >= b) { vid.pause(); vid.currentTime = a; }
  $('#now').textContent = fmt(c ? offset() + vid.currentTime - c.trim[0] : 0);
  if (!vid.paused && !document.hidden) frame();   // only animate while playing
}
['play', 'seeked', 'timeupdate', 'loadeddata'].forEach((ev) => vid.addEventListener(ev, frame));
vid.addEventListener('play', () => { const t = cur().trim; if (vid.currentTime < t[0] || vid.currentTime >= t[1]) vid.currentTime = t[0]; syncMusic(true); });
vid.addEventListener('pause', () => mus.pause());
vid.addEventListener('seeked', () => syncMusic(!vid.paused));
function syncMusic(play) {
  if (!st.music) return;
  mus.volume = st.musicVol; vid.volume = st.origVol;
  mus.currentTime = Math.max(0, offset() + vid.currentTime - cur().trim[0]) % (mus.duration || 1e9);
  if (play) mus.play().catch(() => {});
}

/* ---------- trim (selected clip) ---------- */
function trimUI() {
  const c = cur(); if (!c) return; const [a, b] = c.trim; $('#ts').value = a; $('#te').value = b;
  $('#tsv').textContent = fmt(a); $('#tev').textContent = fmt(b);
}
function setTrim(a, b) {
  const c = cur(), dur = c.info.duration;
  a = Math.min(Math.max(0, a), dur); b = Math.min(Math.max(0, b), dur);
  if (b - a < 0.5) { if (document.activeElement?.id === 'ts') a = Math.max(0, b - 0.5); else b = Math.min(dur, a + 0.5); }
  const old = c.trim; c.trim = [a, b];
  if (plan(st.clips).total > MAX_TOTAL) { c.trim = old; msg(`مجموع طول ویدیو حداکثر ${fa(MAX_TOTAL / 60)} دقیقه است`, true); }
  trimUI(); strip();
}
$('#ts').oninput = (e) => { setTrim(+e.target.value, cur().trim[1]); vid.currentTime = cur().trim[0]; };
$('#te').oninput = (e) => { setTrim(cur().trim[0], +e.target.value); vid.currentTime = Math.max(0, cur().trim[1] - 0.1); };
$('#tsHere').onclick = () => setTrim(vid.currentTime, cur().trim[1]);
$('#teHere').onclick = () => setTrim(cur().trim[0], vid.currentTime);
$('#addclip').onchange = async (e) => { const fs = [...e.target.files]; e.target.value = ''; for (const f of fs) await addClip(f); };

/* ---------- look / aspect ---------- */
$$('[name=aspect]').forEach((r) => r.onchange = () => { st.aspect = r.value; layout(); });
$$('[name=look]').forEach((r) => r.onchange = () => { st.look = { ...LOOKS[r.value] }; ['b', 'c', 's'].forEach((k) => $('#f' + k).value = st.look[k]); layout(); });
['b', 'c', 's'].forEach((k) => $('#f' + k).oninput = (e) => { st.look[k] = +e.target.value; layout(); });

/* ---------- subtitles ---------- */
function renderSubs() {
  st.subs.sort((x, y) => x.s - y.s);
  const box = $('#subs'); box.textContent = '';
  st.subs.forEach((s, i) => {
    const r = document.createElement('div'); r.className = 'subrow';
    r.innerHTML = `<input type="number" step="0.1" min="0" aria-label="شروع" class="n" value="${s.s.toFixed(1)}"><input type="number" step="0.1" min="0" aria-label="پایان" class="n" value="${s.e.toFixed(1)}"><textarea rows="1" aria-label="متن" dir="auto"></textarea><button type="button" class="btn sm ghost danger" aria-label="حذف">×</button>`;
    const [a, b] = $$('input', r), t = $('textarea', r); t.value = s.t;
    a.onchange = () => { s.s = Math.max(0, +a.value); renderSubs(); };
    b.onchange = () => { s.e = Math.max(s.s + 0.2, +b.value); renderSubs(); };
    t.oninput = () => { s.t = t.value; frame(); };
    t.onfocus = () => { const P = plan(st.clips); let i = P.S.findLastIndex((x) => x <= s.s + 1e-6); i = Math.max(0, i); if (i !== st.sel) select(i); vid.currentTime = cur().trim[0] + Math.max(0, s.s - P.S[i]); };
    $('button', r).onclick = () => { st.subs.splice(i, 1); renderSubs(); };
    box.append(r);
  });
  $('#subcount').textContent = fa(st.subs.length); frame();
}
$('#subAdd').onclick = () => {
  const s = Math.max(0, offset() + vid.currentTime - cur().trim[0]); st.subs.push({ s, e: Math.min(plan(st.clips).total, s + 2.5), t: '' }); renderSubs();
  const rows = $$('#subs textarea'); rows[rows.length ? st.subs.findIndex((x) => x.s === s) : 0]?.focus();
};
function parseSrt(txt) {
  const out = [], tm = (x) => { const m = x.trim().match(/(?:(\d+):)?(\d+):(\d+)[.,](\d+)/); return m ? (+(m[1] || 0)) * 3600 + +m[2] * 60 + +m[3] + +m[4].padEnd(3, '0').slice(0, 3) / 1000 : NaN; };
  for (const blk of txt.replace(/\r/g, '').replace(/^\uFEFF/, '').split(/\n\s*\n/)) {
    const l = blk.split('\n').filter((x) => x.trim() !== ''); const i = l.findIndex((x) => x.includes('-->'));
    if (i < 0) continue; const [a, b] = l[i].replace('WEBVTT', '').split('-->').map(tm); const t = l.slice(i + 1).join('\n').replace(/<[^>]+>/g, '');
    if (!isNaN(a) && !isNaN(b) && t) out.push({ s: a, e: b, t });
  }
  return out;
}
$('#srt').onchange = async (e) => {
  const f = e.target.files[0]; if (!f) return; const r = parseSrt(await f.text()); e.target.value = '';
  if (!r.length) return msg('فایل زیرنویس خوانده نشد (srt یا vtt)', true);
  st.subs = r; renderSubs(); msg(`${fa(r.length)} خط زیرنویس اضافه شد`);
};
$('#subClear').onclick = () => { st.subs = []; renderSubs(); };
$('#ssize').oninput = (e) => { st.sub.size = +e.target.value; frame(); };
$$('[name=spos]').forEach((r) => r.onchange = () => { st.sub.pos = r.value; frame(); });
$('#scol').oninput = (e) => { st.sub.color = e.target.value; frame(); };
$('#sbg').onchange = (e) => { st.sub.bg = e.target.checked; frame(); };
$('#srtOut').onclick = () => {
  const p = (n, w = 2) => String(n).padStart(w, '0'), tc = (t) => { const ms = Math.round(t * 1000); return `${p(Math.floor(ms / 3600000))}:${p(Math.floor(ms / 60000) % 60)}:${p(Math.floor(ms / 1000) % 60)},${p(ms % 1000, 3)}`; };
  const txt = st.subs.filter((s) => s.t.trim()).map((s, i) => `${i + 1}\n${tc(s.s)} --> ${tc(s.e)}\n${s.t}\n`).join('\n');
  dl(new Blob(['\uFEFF' + txt], { type: 'text/plain' }), 'subtitles.srt');
};

/* ---------- music ---------- */
$('#music').onchange = (e) => {
  const f = e.target.files[0]; if (!f) return;
  if (f.size > 40 * 1048576) { e.target.value = ''; return msg('فایل موسیقی حداکثر ۴۰ مگابایت', true); }
  st.music = f; mus.src = URL.createObjectURL(f); mus.loop = true; $('#mname').textContent = f.name; $('#mrow').hidden = false;
};
$('#mdel').onclick = () => { st.music = null; mus.pause(); mus.removeAttribute('src'); $('#music').value = ''; $('#mrow').hidden = true; };
$('#mvol').oninput = (e) => { st.musicVol = +e.target.value; mus.volume = st.musicVol; };
$('#oaudio').oninput = (e) => { st.origVol = +e.target.value; vid.volume = st.origVol; };

/* ---------- export ---------- */
async function build(scale) {
  if (st.abort) return;
  if (st.result) { URL.revokeObjectURL(st.result.url); st.result = null; $('#out').hidden = true; }
  vid.pause(); st.abort = new AbortController();
  $('#go').hidden = $('#quick').hidden = true; $('#cancel').hidden = false; $('#prog').hidden = false; $('#pbar').value = 0; msg(scale ? 'در حال ساخت پیش‌نمایش…' : 'در حال ساخت ویدیو… این صفحه را نبندید');
  try {
    const blob = await render({ clips: st.clips.map((c) => ({ info: c.info, trim: c.trim, tr: c.tr })), aspect: st.aspect, filter: st.look, subs: st.subs, subStyle: st.sub, music: st.music,
      musicVol: st.musicVol, origVol: st.origVol, scale, signal: st.abort.signal, onProgress: (p) => { $('#pbar').value = p; $('#pct').textContent = fa(Math.round(p * 100)) + '٪'; } });
    st.result = { blob, url: URL.createObjectURL(blob) };
    $('#outv').src = st.result.url; $('#outsz').textContent = (scale ? 'پیش‌نمایش · ' : '') + fa((blob.size / 1048576).toFixed(1)) + ' مگابایت'; $('#out').hidden = false; msg(scale ? 'پیش‌نمایش آماده است؛ نسخهٔ نهایی با «ساخت ویدیو» ساخته می‌شود' : 'آماده است');
    $('#dl').hidden = $('#use').hidden = !!scale;
    $('#out').scrollIntoView({ behavior: 'smooth', block: 'center' });
  } catch (e) {
    msg(e.name === 'AbortError' ? 'لغو شد' : e.message === 'no-encoder' ? 'این مرورگر نمی‌تواند ویدیو بسازد؛ Chrome یا Edge به‌روز استفاده کنید' : e.message === 'too-long' ? `مجموع طول ویدیو حداکثر ${fa(MAX_TOTAL / 60)} دقیقه است` : 'ساخت ویدیو ناموفق بود: ' + (e.message || ''), true);
  } finally { st.abort = null; $('#go').hidden = $('#quick').hidden = false; $('#cancel').hidden = true; $('#prog').hidden = true; }
}
$('#go').onclick = () => build(0);
$('#quick').onclick = () => build(0.4);
$('#cancel').onclick = () => st.abort?.abort();
function dl(blob, name) { const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000); }
$('#dl').onclick = () => st.result && dl(st.result.blob, 'studio-' + Date.now() + '.mp4');
$('#use').onclick = async () => {
  if (!st.result) return;
  try { await window.StudioHandoff.put(st.result.blob); location.href = $('#use').dataset.next; } catch { msg('انتقال ناموفق بود؛ فایل را دانلود و در زمان‌بندی انتخاب کنید', true); }
};

/* ---------- AI assistant (server model returns a validated list of edit ops) ---------- */
function applyOps(ops) {
  for (const o of ops) {
    if (o.op === 'aspect') { st.aspect = o.v; const r = $(`[name=aspect][value="${o.v}"]`); if (r) r.checked = true; }
    else if (o.op === 'look') { st.look = { ...LOOKS[o.v] }; const r = $(`[name=look][value="${o.v}"]`); if (r) r.checked = true; }
    else if (o.op === 'adjust') ['b', 'c', 's'].forEach((k) => { if (k in o) st.look[k] = o[k]; });
    else if (o.op === 'sub') st.subs.push({ s: o.s, e: o.e, t: o.t });
    else if (o.op === 'clear_subs') st.subs = [];
    else if (o.op === 'sub_style') { Object.assign(st.sub, o); delete st.sub.op; $('#ssize').value = st.sub.size; $('#scol').value = st.sub.color; $('#sbg').checked = st.sub.bg; const r = $(`[name=spos][value="${st.sub.pos}"]`); if (r) r.checked = true; }
    else if (o.op === 'volume') { if ('orig' in o) { st.origVol = o.orig; $('#oaudio').value = o.orig; vid.volume = o.orig; } if ('music' in o) { st.musicVol = o.music; $('#mvol').value = o.music; mus.volume = o.music; } }
    else if (o.op === 'trim' && st.clips[o.clip]) { const c = st.clips[o.clip], d = c.info.duration; c.trim = [Math.min(o.s, d), Math.min(o.e, d)]; }
  }
  ['b', 'c', 's'].forEach((k) => $('#f' + k).value = st.look[k]);
  if (plan(st.clips).total > MAX_TOTAL) msg(`مجموع طول ویدیو حداکثر ${fa(MAX_TOTAL / 60)} دقیقه است`, true);
  layout(); trimUI(); strip(); renderSubs();
}
const ai = $('#ai');
if (ai) ai.onsubmit = async (e) => {
  e.preventDefault();
  const q = $('#aiq').value.trim(), b = $('button', ai), out = $('#aimsg');
  if (!q || !st.clips.length) return;
  b.disabled = true; out.textContent = 'در حال فکر کردن…';
  try {
    const r = await fetch(ai.action, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': ai.dataset.csrf },
      body: JSON.stringify({ prompt: q, clips: st.clips.map(clipLen) }) });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || 'خطا');
    applyOps(j.ops || []); out.textContent = j.note || 'انجام شد';
  } catch (err) { out.textContent = err.message || 'ناموفق بود'; } finally { b.disabled = false; }
};

/* ---------- drop zone ---------- */
const drop = $('#drop'), pick = $('#pick');
pick.onchange = async () => { for (const f of [...pick.files]) await addClip(f); };
['dragenter', 'dragover'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', async (e) => { for (const f of [...e.dataTransfer.files]) await addClip(f); });
$('#again').onclick = () => { vid.pause(); location.reload(); };
renderSubs();
