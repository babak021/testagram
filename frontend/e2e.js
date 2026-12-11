import { probe, render, plan } from './engine.js';
const file = async (u) => new File([await (await fetch(u)).blob()], 'a.mp4', { type: 'video/mp4' });
window.run = async (videos, music, types) => {
  const clips = [];
  for (let i = 0; i < videos.length; i++) clips.push({ info: await probe(await file(videos[i])), trim: [0.5, 3.5], tr: { type: types[i] || 'none', dur: 0.8 } });
  const m = music ? new File([await (await fetch(music)).blob()], 'm.mp3', { type: 'audio/mpeg' }) : null;
  let last = 0;
  const blob = await render({ clips, aspect: '9:16', filter: { b: 1, c: 1.1, s: 1, g: 0, sep: 0 },
    subs: [{ s: 1.5, e: 4, t: 'سلام دنیا این یک زیرنویس تست است' }], subStyle: { size: 5.2, pos: 'bottom', color: '#fff', bg: true },
    music: m, musicVol: 0.4, origVol: 1, onProgress: (p) => (last = p) });
  return { size: blob.size, last, u: URL.createObjectURL(blob), plan: plan(clips) };
};
