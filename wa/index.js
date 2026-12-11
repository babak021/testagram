// WhatsApp Web sidecar (unofficial, via Baileys). Internal network only; every request needs X-WA-Secret.
import http from 'node:http'
import fs from 'node:fs'
import { makeWASocket, useMultiFileAuthState, DisconnectReason, Browsers, fetchLatestBaileysVersion, normalizeMessageContent, proto } from 'baileys'
import QRCode from 'qrcode'
import pino from 'pino'

const SECRET = process.env.WA_SECRET || ''
const HOOK = process.env.HOOK_URL || 'http://web:8000/hooks/wa/'
const AUTH = '/data/auth'
const log = pino({ level: 'warn' })
const state = { status: 'connecting', qr: null, me: null }
let sock = null
let fails = 0
let timer = null

// reconnect pacing: instant-ish after the normal post-pairing restart, otherwise 3 s, 6 s, 12 s … capped at 5 min, with jitter.
// A tight retry loop is what gets an IP throttled by WhatsApp.
export function retryDelay (code, n, rnd = Math.random) {
  if (code === DisconnectReason.restartRequired) return 500
  const base = Math.min(300000, 3000 * 2 ** Math.min(n, 7))
  return Math.round(base * (0.8 + rnd() * 0.4))
}
function later (code) {
  clearTimeout(timer)
  const wait = retryDelay(code, fails)
  if (code !== DisconnectReason.restartRequired) fails++
  timer = setTimeout(start, wait)
}

// delivery to the panel: ordered queue, retried until the panel answers (deploys/restarts of `web` must not lose messages)
export function makeOutbox (sendFn, max = 5000) {
  const q = []
  let busy = false
  const run = async () => {
    if (busy) return
    busy = true
    try { while (q.length) { if (!(await sendFn(q[0]))) break; q.shift() } } finally { busy = false }
  }
  return { push (b) { q.push(b); if (q.length > max) q.splice(0, q.length - max); return run() }, run, size: () => q.length }
}
const deliver = async body => {
  try {
    const r = await fetch(HOOK, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-WA-Secret': SECRET }, body: JSON.stringify(body), signal: AbortSignal.timeout(20000) })
    return r.ok || (r.status >= 400 && r.status < 500 && r.status !== 408 && r.status !== 429)   // a rejected batch is dropped, never blocks the line
  } catch { return false }
}
const outbox = makeOutbox(deliver)
if (process.env.NODE_ENV !== 'test') setInterval(() => outbox.run(), 15000).unref()

const num = v => (typeof v === 'number' ? v : (v && typeof v.toNumber === 'function' ? v.toNumber() : Number(v) || 0))
const STATUS = { SERVER_ACK: 1, DELIVERY_ACK: 2, READ: 3, PLAYED: 3 }
export const statusOf = s => (typeof s === 'string' ? STATUS[s] || 0 : s === 2 ? 1 : s === 3 ? 2 : s >= 4 ? 3 : 0)

export function textOf (m) {
  const x = normalizeMessageContent(m.message) || {}
  return x.conversation || x.extendedTextMessage?.text || x.imageMessage?.caption || x.videoMessage?.caption || x.documentMessage?.caption ||
    x.buttonsResponseMessage?.selectedDisplayText || x.listResponseMessage?.title || ''
}

export function wantedJid (jid = '') {
  return !!jid && !jid.endsWith('@g.us') && jid !== 'status@broadcast' && !jid.endsWith('@broadcast') && !jid.endsWith('@newsletter')
}

// every 1:1 chat is mirrored, including messages typed on the phone; groups, status and channels are not
export function wanted (m) { return wantedJid(m.key?.remoteJid || '') }

// a phone-number chat keeps its number even when WhatsApp addresses it by LID
export function chatJid (m) {
  const k = m.key || {}
  const j = k.remoteJid || ''
  return j.endsWith('@lid') && k.remoteJidAlt ? k.remoteJidAlt : j
}

const MEDIA = [['imageMessage', 'image'], ['videoMessage', 'video'], ['stickerMessage', 'sticker'], ['documentMessage', 'doc'],
  ['contactMessage', 'contact'], ['contactsArrayMessage', 'contact'], ['locationMessage', 'location'], ['liveLocationMessage', 'location']]

export function describe (m) {
  const x = normalizeMessageContent(m.message) || {}
  const text = textOf(m)
  if (x.audioMessage) return { kind: x.audioMessage.ptt ? 'voice' : 'audio', text }
  for (const [k, kind] of MEDIA) if (x[k]) return { kind, text }
  return { kind: text ? 'text' : 'other', text }
}

// one WhatsApp message -> one mirror record (or null when there is nothing to show)
export function itemOf (m, live = false) {
  const key = m.key || {}
  const x = normalizeMessageContent(m.message) || {}
  const p = x.protocolMessage
  if (p) {
    const T = proto.Message.ProtocolMessage.Type
    if (p.type === T.REVOKE) return { t: 'del', id: p.key?.id }
    if (p.type === T.MESSAGE_EDIT) return { t: 'edit', id: p.key?.id, text: textOf({ message: p.editedMessage }) }
    return null
  }
  const d = describe(m)
  if (d.kind === 'other' && !d.text) return null
  return { t: 'msg', id: key.id, jid: chatJid(m), mine: !!key.fromMe, name: key.fromMe ? '' : (m.pushName || ''), kind: d.kind,
    text: d.text, ts: num(m.messageTimestamp), status: key.fromMe ? statusOf(m.status) : 0, bot: live && !key.fromMe && !!d.text }
}

async function flush (items) {
  for (let i = 0; i < items.length; i += 100) await outbox.push({ t: 'batch', items: items.slice(i, i + 100) })
}

let starting = false
async function start () {
  if (starting) return
  starting = true
  try { await open() } catch (e) { log.error({ err: String(e?.message || e) }, 'start failed'); state.status = 'connecting'; later(0) } finally { starting = false }
}

async function open () {
  if (sock) { try { sock.ev.removeAllListeners() ; sock.end(undefined) } catch {} }
  state.status = 'connecting'; state.qr = null
  const { state: auth, saveCreds } = await useMultiFileAuthState(AUTH)
  let version
  try { ({ version } = await Promise.race([fetchLatestBaileysVersion(), new Promise((_, r) => setTimeout(() => r(new Error('version timeout')), 8000))])) } catch {}
  sock = makeWASocket({ auth, logger: log, browser: Browsers.macOS('Chrome'), markOnlineOnConnect: false, syncFullHistory: true, ...(version ? { version } : {}) })
  sock.ev.on('creds.update', saveCreds)
  sock.ev.on('connection.update', async u => {
    if (u.qr) { fails = 0; state.status = 'qr'; state.qr = await QRCode.toDataURL(u.qr, { margin: 1, width: 320 }) }
    if (u.connection === 'open') { fails = 0; state.status = 'open'; state.qr = null; state.me = sock.user?.id || null }
    if (u.connection === 'close') {
      const code = u.lastDisconnect?.error?.output?.statusCode
      if (code === DisconnectReason.loggedOut) {
        fs.rmSync(AUTH, { recursive: true, force: true })
        state.me = null
      }
      state.status = 'connecting'
      later(code)
    }
  })
  sock.ev.on('messages.upsert', async ({ messages, type }) => {
    const items = []
    for (const m of messages) {
      if (!wanted(m)) continue
      const it = itemOf(m, type === 'notify')
      if (it) items.push(it)
    }
    if (items.length) await flush(items)
  })
  sock.ev.on('messaging-history.set', async ({ messages = [], contacts = [] }) => {
    const items = []
    for (const m of messages) {
      if (!wanted(m)) continue
      const it = itemOf(m, false)
      if (it) items.push({ ...it, h: true })
    }
    const list = contacts.filter(c => wantedJid(c.id)).map(c => ({ jid: c.id, name: c.name || c.notify || '' })).filter(c => c.name)
    if (list.length) items.push({ t: 'contacts', list })
    await flush(items)
  })
  sock.ev.on('messages.update', async ups => {
    const items = []
    for (const u of ups) {
      if (!wantedJid(u.key?.remoteJid)) continue
      if (u.key.fromMe && u.update?.status != null) items.push({ t: 'st', id: u.key.id, status: statusOf(u.update.status) })
      if (u.update?.messageStubType === proto.WebMessageInfo.StubType.REVOKE) items.push({ t: 'del', id: u.key.id })
      const e = u.update?.message?.editedMessage?.message
      if (e) items.push({ t: 'edit', id: u.key.id, text: textOf({ message: e }) })
    }
    if (items.length) await flush(items)
  })
  sock.ev.on('chats.update', async cs => {
    const items = cs.filter(c => wantedJid(c.id) && c.unreadCount === 0).map(c => ({ t: 'read', jid: c.id }))
    if (items.length) await flush(items)
  })
}

function body (req) {
  return new Promise(resolve => { let d = ''; req.on('data', c => { d += c; if (d.length > 3e6) req.destroy() }); req.on('end', () => { try { resolve(JSON.parse(d || '{}')) } catch { resolve({}) } }) })
}

export const server = http.createServer(async (req, res) => {
  const send = (code, obj) => { res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(obj)) }
  if (!SECRET || req.headers['x-wa-secret'] !== SECRET) return send(403, { error: 'forbidden' })
  try {
    if (req.method === 'GET' && req.url === '/status') return send(200, { status: state.status, me: state.me })
    if (req.method === 'GET' && req.url === '/qr') return send(200, { dataUrl: state.qr })
    if (req.method !== 'POST') return send(404, {})
    const b = await body(req)
    if (state.status !== 'open' && req.url !== '/logout' && req.url !== '/reconnect') return send(503, { error: 'not connected' })
    if (req.url === '/read') { await sock.readMessages([{ remoteJid: b.jid, id: b.id, fromMe: false }]); return send(200, {}) }
    if (req.url === '/typing') {
      await sock.presenceSubscribe(b.jid).catch(() => {})
      await sock.sendPresenceUpdate('composing', b.jid)
      setTimeout(() => sock.sendPresenceUpdate('paused', b.jid).catch(() => {}), Math.min(b.ms || 3000, 25000))
      return send(200, {})
    }
    if (req.url === '/send') { const r = await sock.sendMessage(b.jid, { text: String(b.text || '') }); return send(200, { id: r?.key?.id }) }
    if (req.url === '/send-voice') { const r = await sock.sendMessage(b.jid, { audio: Buffer.from(String(b.b64 || ''), 'base64'), mimetype: 'audio/ogg; codecs=opus', ptt: true }); return send(200, { id: r?.key?.id }) }
    if (req.url === '/reconnect') { const old = sock; sock = null; try { old?.ev.removeAllListeners(); await old?.logout() } catch {} try { old?.end(undefined) } catch {} fs.rmSync(AUTH, { recursive: true, force: true }); state.status = 'connecting'; state.qr = null; state.me = null; fails = 0; clearTimeout(timer); timer = setTimeout(start, 500); return send(200, {}) }
    if (req.url === '/logout') { await sock?.logout().catch(() => {}); fs.rmSync(AUTH, { recursive: true, force: true }); state.status = 'connecting'; state.me = null; fails = 0; clearTimeout(timer); timer = setTimeout(start, 1000); return send(200, {}) }
    return send(404, {})
  } catch (e) { return send(500, { error: String(e?.message || e) }) }
})

if (process.env.NODE_ENV !== 'test') {
  process.on('unhandledRejection', e => log.error({ err: String(e?.message || e) }, 'unhandledRejection'))   // one bad packet must not kill the session
  process.on('uncaughtException', e => log.error({ err: String(e?.message || e) }, 'uncaughtException'))
  server.listen(3000); start()
}
