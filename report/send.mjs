// ADC حسابات المواقع — التقرير الأسبوعي + النسخة الاحتياطية اليومية + تذكير الشيكات (يعمل على GitHub Actions)
// يقرأ البيانات من Supabase، ويرسل لكل مستخدم تعديلات مواقعه، وللمدير تعديلات كل المواقع،
// مع ملف Excel وملف PDF. لا يرسل شيئًا إذا لم توجد تعديلات.
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { execFileSync } from 'node:child_process';
import zlib from 'node:zlib';
import { buildXlsx, buildHtml } from './statement.mjs';
import { storeReport, storeHtml } from './store.mjs';
import { siteDues, shortStatement, invoices as soInvs } from './dues.mjs';
import { XLSX_W } from './xlsx.mjs';
import { RS, setStyle } from './style.mjs';

const SB_URL = (process.env.SUPABASE_URL || '').replace(/\/$/, '');
const KEY = process.env.SUPABASE_SERVICE_KEY || '';
const FORCE = String(process.env.FORCE) === 'true';
const DRY = !!process.env.DRY_RUN;            // يكتب الملفات في مجلد out بدل الإرسال
const MOCK = process.env.MOCK_DATA || '';      // للاختبار المحلي فقط
const TZ = 'Africa/Cairo', HOUR = 22, REMIND_HOUR = 9, WEEKDAY = 4, BACKUP_HOUR = 23; // الخميس · النسخة اليومية 11 بالليل
const MODE = process.env.MODE || 'weekly';     // weekly = تقرير أسبوعي · remind = تذكير الشيكات · backup = نسخة احتياطية يومية (أو عند الطلب من التطبيق)
const BACKUP_REPO = process.env.BACKUP_REPO || '';       // مستودع GitHub خاص للنسخ (اختياري)، مثال: archmbakr/ADC-Backups
const BACKUP_TOKEN = process.env.BACKUP_TOKEN || '';
const KEEP_REPORTS = 12;                                 // نسخ التقارير المحفوظة على Supabase لكل حساب
const CUR = 'ج.م';
const HERE = path.dirname(new URL(import.meta.url).pathname);

const log = (...a) => console.log(...a);       // السجلات علنية: لا نطبع أي بيانات أو عناوين بريد
const die = m => { console.error(m); process.exit(1); };

/* ---------- الوقت بتوقيت القاهرة ---------- */
function cairo(d) {
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' })
    .formatToParts(d).filter(x => x.type !== 'literal').map(x => [x.type, x.value]));
  return { y: +p.year, m: +p.month, d: +p.day, h: +p.hour, mi: +p.minute, s: +p.second, day: `${p.year}-${p.month}-${p.day}`, hm: `${p.hour}:${p.minute}` };
}
function cairoInstant(y, m, d, h) {               // اللحظة التي تكون فيها الساعة h بتوقيت القاهرة
  let t = Date.UTC(y, m - 1, d, h);
  for (let i = 0; i < 2; i++) { const c = cairo(new Date(t)); const asUtc = Date.UTC(c.y, c.m - 1, c.d, c.h, c.mi, c.s); t += Date.UTC(y, m - 1, d, h) - asUtc; }
  return t;
}

/* ---------- Supabase ---------- */
const headers = () => KEY.startsWith('sb_') ? { apikey: KEY } : { apikey: KEY, Authorization: 'Bearer ' + KEY };
async function sbGet(q) {
  const out = [];
  for (let off = 0; ; off += 1000) {
    if (MOCK) break;
    const r = await fetch(`${SB_URL}/rest/v1/${q}${q.includes('?') ? '&' : '?'}offset=${off}&limit=1000`, { headers: headers() });
    if (!r.ok) die('قراءة البيانات فشلت: ' + r.status + ' ' + (await r.text()).slice(0, 200));
    const j = await r.json(); out.push(...j); if (j.length < 1000) break;
  }
  return out;
}
async function sbGetSoft(q) {                     // كل الصفوف (صفحات 1000)، ولو الجدول مش موجود يرجّع []
  const out = [];
  for (let off = 0; ; off += 1000) {
    const r = await fetch(`${SB_URL}/rest/v1/${q}${q.includes('?') ? '&' : '?'}offset=${off}&limit=1000`, { headers: headers() });
    if (!r.ok) return out;
    const j = await r.json(); if (!Array.isArray(j)) return out; out.push(...j); if (j.length < 1000) break;
  }
  return out;
}
async function sbPut(pathKey, data) {
  const r = await fetch(`${SB_URL}/rest/v1/docs?on_conflict=path`, { method: 'POST', headers: { ...headers(), 'Content-Type': 'application/json', Prefer: 'resolution=merge-duplicates' }, body: JSON.stringify({ path: pathKey, data }) });
  if (!r.ok) die('حفظ حالة الإرسال فشل: ' + r.status);
}
async function loadAll() {
  if (MOCK) return JSON.parse(fs.readFileSync(MOCK, 'utf8'));
  const [docs, members, owners] = await Promise.all([sbGet('docs?select=path,data&order=path'), sbGet('members?select=*'), sbGet('app_owner?select=email')]);
  const soft = async q => { try { const r = await sbGetSoft(q); return Array.isArray(r) ? r : []; } catch { return []; } };
  const T = ['custody', 'certs', 'cert_boq', 'site_access', 'cert_ret', 'store_moves', 'store_items', 'store_sites', 'store_access', 'app_settings', 'acct_sites', 'private_items', 'audit_log', 'owner_docs', 'owner_locks', 'cost_items', 'recon_marks', 'inv_edits', 'pricing_docs'];
  const ORD = { site_access: 'engineer,site_id', cert_ret: 'owner_key,contractor', store_sites: 'site_id', store_access: 'person,site_id', app_settings: 'key', acct_sites: 'acct,site_id', private_items: 'key' };
  const got = await Promise.all(T.map(t => soft(t + '?select=*&order=' + (ORD[t] || 'id'))));
  return { docs, members, owners, ...Object.fromEntries(T.map((t, i) => [t, got[i]])) };
}

/* ---------- تجهيز البيانات ---------- */
const ACT = { add: 'إضافة', edit: 'تعديل', delete: 'حذف', import: 'استرجاع' };
const KIND = { expenses: 'مصروف', deposits: 'إيداع', counts: 'جرد', sites: 'موقع', files: 'من ملف', contractors: 'مقاول', items: 'بند' };
const num = v => (+v || 0);
const fmt = v => (v == null || v === '') ? '' : num(v).toLocaleString('en-US', { maximumFractionDigits: 2 });
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function group(docs) {
  const G = new Map();
  for (const { path: p, data } of docs) {
    const seg = p.split('/');
    let owner = '', rest = seg;
    if (seg[0] === 'u') { if (seg.length < 4) continue; owner = seg[1]; rest = seg.slice(2); }
    if (rest.length !== 2) continue;
    const [col, id] = rest;
    if (!G.has(owner)) G.set(owner, { sites: [], expenses: [], deposits: [], counts: [], log: [], push: [], contractors: [], items: [] });
    const g = G.get(owner);
    if (data && data.deleted) continue;            // في سلة المهملات: لا يدخل في الكشوف
    if (g[col]) g[col].push({ id, ...data });
  }
  return G;
}
function siteSummary(g) {
  return g.sites.map(s => {
    const dep = g.deposits.filter(x => x.siteId === s.id).reduce((a, x) => a + num(x.amount), 0);
    const exp = g.expenses.filter(x => x.siteId === s.id).reduce((a, x) => a + num(x.amount), 0);
    return { name: s.name || '', dep, exp, bal: dep - exp };
  }).sort((a, b) => a.name.localeCompare(b.name, 'ar'));
}
const rowOf = e => [cairo(new Date(e.at)).hm, ACT[e.action] || e.action || '', KIND[e.kind] || e.kind || '', e.siteName || '', e.amount == null ? '' : num(e.amount), e.date || '', e.details || '', e.by || ''];
const HEAD = ['الوقت', 'العملية', 'النوع', 'الموقع', 'المبلغ (' + CUR + ')', 'تاريخ الحركة', 'التفاصيل', 'بواسطة'];
function totals(list) {
  const t = { n: list.length, exp: 0, dep: 0 };
  for (const e of list) if (e.action === 'add') { if (e.kind === 'expenses') t.exp += num(e.amount); if (e.kind === 'deposits') t.dep += num(e.amount); }
  return t;
}

/* ---------- PDF (HTML يُطبع عبر Chrome) ---------- */
function logoUri() { if (RS.logo) return RS.logo; try { return 'data:image/png;base64,' + fs.readFileSync(path.join(HERE, 'logo.png')).toString('base64'); } catch { return ''; } }
function chromeBin() {
  for (const c of [process.env.CHROME_BIN, 'google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser'].filter(Boolean)) {
    try { execFileSync(c, ['--version'], { stdio: 'ignore' }); return c; } catch { }
  }
  die('لم أجد متصفح Chrome لإنشاء ملف PDF.');
}
function htmlToPdf(html) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'adc-'));
  const h = path.join(dir, 'r.html'), p = path.join(dir, 'r.pdf');
  fs.writeFileSync(h, html);
  execFileSync(chromeBin(), ['--headless=new', '--no-sandbox', '--disable-gpu', '--no-pdf-header-footer', '--print-to-pdf=' + p, 'file://' + h], { stdio: 'ignore', timeout: 90000 });
  return fs.readFileSync(p);
}

/* ---------- البريد ---------- */
let transport = null;
async function send(to, subject, html, files) {
  if (DRY) {
    const out = path.join(HERE, 'out'); fs.mkdirSync(out, { recursive: true });
    const tag = to.replace(/[^a-z0-9]/gi, '_');
    fs.writeFileSync(path.join(out, tag + '.html'), `<p>To: ${esc(to)}<br>Subject: ${esc(subject)}</p>` + html);
    for (const f of files) fs.writeFileSync(path.join(out, tag + '-' + f.filename), f.content);
    return;
  }
  if (!transport) {
    const nodemailer = (await import('nodemailer')).default;
    transport = nodemailer.createTransport({ host: process.env.SMTP_HOST || 'smtp.gmail.com', port: +(process.env.SMTP_PORT || 465), secure: true, auth: { user: process.env.SMTP_USER, pass: process.env.SMTP_PASS } });
  }
  await transport.sendMail({ from: { name: 'ADC حسابات المواقع', address: process.env.SMTP_USER }, to, subject, html, attachments: files });
}
function mailBody(title, sub, week, lastMod, st) {
  const t = totals(week);
  return `<div dir="rtl" style="font-family:Tahoma,Arial,sans-serif;font-size:14px;color:#111;line-height:1.7">
  <h2 style="margin:0 0 6px">${esc(title)}</h2><p style="margin:0 0 10px;color:#444">${esc(sub)}</p>
  <p>تعديلات هذا الأسبوع: <b>${t.n}</b> · مصروفات أُضيفت: <b>${fmt(t.exp)} ${CUR}</b> · إيداعات أُضيفت: <b>${fmt(t.dep)} ${CUR}</b></p>
  ${st ? `<p>المخزن: <b>${st.nIn}</b> توريد و<b>${st.nCount}</b> جرد هذا الأسبوع — مرفق «تقرير المخزن» لكل موقع (PDF) ومعه جدول المستحق للموردين والمقاولين، وملف Excel بورقة لكل موقع${st.stmts && st.stmts.length ? '، و' + st.stmts.length + ' تقرير مختصر للموردين والمقاولين الذين لهم حركة هذا الأسبوع' : ''}.</p>` : ''}
  <p>مرفق الكشف الكامل (Excel و PDF) حتى آخر تعديل بتاريخ <b dir="ltr">${esc(lastMod)}</b>، ومعه ملف نسخة احتياطية (JSON) يمكن استرجاع البيانات منه من «الإعدادات» ← «استرجاع من ملف».</p>
  <p style="color:#777;font-size:12px">رسالة آلية من تطبيق ADC حسابات المواقع.</p></div>`;
}
async function upload(key, buf, type) {
  if (MOCK || DRY) return;
  const r = await fetch(`${SB_URL}/storage/v1/object/reports/${key}`, { method: 'POST', headers: { ...headers(), 'Content-Type': type, 'x-upsert': 'true' }, body: buf });
  if (!r.ok) log('تعذّر حفظ نسخة الكشف للتطبيق: ' + r.status);
}
/* نحتفظ بآخر KEEP_REPORTS نسخة بس من كشوف كل حساب على Supabase (النسخ كلها بتوصل على الإيميل) */
async function pruneReports(folder) {
  if (MOCK || DRY) return;
  try {
    const r = await fetch(`${SB_URL}/storage/v1/object/list/reports`, { method: 'POST', headers: { ...headers(), 'Content-Type': 'application/json' }, body: JSON.stringify({ prefix: folder + '/', limit: 1000, offset: 0, sortBy: { column: 'name', order: 'desc' } }) });
    if (!r.ok) return;
    const files = (await r.json()).map(f => f.name).filter(n => /^\d{4}-\d\d-\d\d_\d\d-\d\d/.test(n));
    const stamps = [...new Set(files.map(n => n.slice(0, 16)))].sort().reverse();
    const old = new Set(stamps.slice(KEEP_REPORTS));
    const del = files.filter(n => old.has(n.slice(0, 16))).map(n => folder + '/' + n);
    if (!del.length) return;
    const d = await fetch(`${SB_URL}/storage/v1/object/reports`, { method: 'DELETE', headers: { ...headers(), 'Content-Type': 'application/json' }, body: JSON.stringify({ prefixes: del }) });
    log(d.ok ? 'اتمسح ' + del.length + ' ملف تقرير قديم.' : 'تعذّر مسح التقارير القديمة: ' + d.status);
  } catch (e) { log('تعذّر مسح التقارير القديمة.'); }
}
/* ---------- تذكير الشيكات الآجلة (إشعار على الهاتف قبل الاستحقاق بيوم) ---------- */
async function sbDel(pathKey) {
  if (MOCK || DRY) return;
  await fetch(`${SB_URL}/rest/v1/docs?path=eq.${encodeURIComponent(pathKey)}`, { method: 'DELETE', headers: headers() });
}
function addDaysStr(d, n) { const t = new Date(d + 'T12:00:00Z'); t.setUTCDate(t.getUTCDate() + n); return t.toISOString().slice(0, 10); }
async function remind(now, c) {
  if (!FORCE && c.h < REMIND_HOUR) { log('ليس وقت التذكير بعد.'); return; }
  const { docs, members, owners } = await loadAll();
  const state = docs.find(d => d.path === 'sys/remind');
  if (!FORCE && state && state.data && state.data.day === c.day) { log('تذكير اليوم أُرسل بالفعل.'); return; }
  const tomorrow = addDaysStr(c.day, 1), last = FORCE ? addDaysStr(c.day, 7) : tomorrow;
  const G = group(docs.filter(d => !d.path.startsWith('sys/')));
  const mem = new Map(members.map(m => [m.id, m]));
  const pushPaths = new Map();
  for (const d of docs) { const seg = d.path.split('/'); const i = seg.indexOf('push'); if (i >= 0 && i === seg.length - 2) pushPaths.set(d.data && d.data.sub && d.data.sub.endpoint, d.path); }
  const dueOf = g => {
    const sites = new Map(g.sites.map(s => [s.id, s.name]));
    return [...g.expenses.map(x => ({ ...x, k: 'exp' })), ...g.deposits.map(x => ({ ...x, k: 'dep' }))]
      .filter(x => x.method === 'deferred' && x.due && x.due >= tomorrow && x.due <= last)
      .map(x => ({ ...x, site: sites.get(x.siteId) || '' })).sort((a, b) => a.due.localeCompare(b.due));
  };
  const msgOf = (list, who) => {
    const tot = list.filter(x => x.k === 'exp').reduce((a, x) => a + num(x.amount), 0);
    const lines = list.slice(0, 4).map(x => `${x.site}: ${fmt(x.amount)} ${CUR}${x.k === 'dep' ? ' (وارد)' : ''}${x.contractor ? ' — ' + x.contractor : ''}${x.chq ? ' · شيك ' + x.chq : ''}`);
    if (list.length > 4) lines.push(`و${list.length - 4} شيكات أخرى`);
    return {
      title: (FORCE ? '[تجربة] ' : '') + (list.length === 1 ? 'تذكير: شيك يستحق ' : `تذكير: ${list.length} شيكات تستحق `) + (FORCE ? 'قريبًا' : 'غدًا ' + tomorrow),
      body: (who ? who + ' — ' : '') + lines.join('\n') + (tot ? `\nإجمالي المدفوع: ${fmt(tot)} ${CUR}` : ''),
      tag: 'adc-due-' + tomorrow, url: './'
    };
  };
  let wp = null;
  const push = async (subs, payload) => {
    for (const sub of subs) {
      if (!sub || !sub.endpoint) continue;
      if (DRY || MOCK) { const out = path.join(HERE, 'out'); fs.mkdirSync(out, { recursive: true }); fs.appendFileSync(path.join(out, 'push.log'), JSON.stringify({ to: sub.endpoint.slice(0, 40), ...payload }) + '\n'); sent++; continue; }
      if (!wp) {
        wp = (await import('web-push')).default;
        const ownerMail = (owners[0] && owners[0].email) || 'admin@example.com';
        wp.setVapidDetails('mailto:' + ownerMail, process.env.VAPID_PUBLIC_KEY, process.env.VAPID_PRIVATE_KEY);
      }
      try { await wp.sendNotification(sub, JSON.stringify(payload), { TTL: 86400 }); sent++; }
      catch (e) { if (e && (e.statusCode === 404 || e.statusCode === 410)) await sbDel(pushPaths.get(sub.endpoint)); else log('تعذّر إرسال إشعار: ' + (e && e.statusCode)); }
    }
  };
  let sent = 0, ownerAll = [];
  for (const [uid, g] of G) {
    const list = dueOf(g); if (!list.length) continue;
    const name = uid ? ((mem.get(uid) || {}).name || 'مستخدم') : '';
    ownerAll.push(...list.map(x => ({ ...x, site: x.site + (name ? ' (' + name + ')' : '') })));
    if (uid) { const m = mem.get(uid); if (m && m.approved) await push(g.push.map(p => p.sub), msgOf(list)); }
  }
  if (ownerAll.length) { ownerAll.sort((a, b) => a.due.localeCompare(b.due)); await push((G.get('') || { push: [] }).push.map(p => p.sub), msgOf(ownerAll)); }
  else log('لا توجد شيكات تستحق غدًا.');
  if (!FORCE && !MOCK) await sbPut('sys/remind', { day: c.day, at: Date.now(), sent });
  log('تم. عدد الإشعارات المرسلة: ' + sent);
}

/* ---------- النسخ الاحتياطي ---------- */
function makeBak(G, uid, at, source) {           // نسخة بنفس صيغة «استرجاع من ملف» في التطبيق
  const g = G.get(uid) || {}, root = G.get('') || {}, L = k => g[k] || [];
  const shared = k => uid ? [...(root[k] || []), ...L(k)] : L(k);
  return Buffer.from(JSON.stringify({ app: 'ADC-site-accounts', version: 2, exportedAt: at, source, account: uid || 'owner', sites: L('sites'), expenses: L('expenses'), deposits: L('deposits'), counts: L('counts'), log: L('log'), contractors: shared('contractors'), items: shared('items') }));
}
function makeDump(A, at) {                        // قاعدة البيانات كاملة (كل الجداول) — للاسترجاع الكامل بأداة الاسترجاع
  return Buffer.from(JSON.stringify({ app: 'ADC-db-dump', version: 2, exportedAt: at,
    docs: A.docs.filter(d => !/(^|\/)push\//.test(d.path)), members: A.members, owners: A.owners || [],
    custody: A.custody || [], certs: A.certs || [], cert_boq: A.cert_boq || [], site_access: A.site_access || [], cert_ret: A.cert_ret || [],
    store_moves: A.store_moves || [], store_items: A.store_items || [], store_sites: A.store_sites || [], store_access: A.store_access || [], app_settings: A.app_settings || [],
    acct_sites: A.acct_sites || [], private_items: A.private_items || [], audit_log: A.audit_log || [], owner_docs: A.owner_docs || [], owner_locks: A.owner_locks || [], cost_items: A.cost_items || [],
    ...((A.recon_marks || []).length ? { recon_marks: A.recon_marks } : {}), ...((A.inv_edits || []).length ? { inv_edits: A.inv_edits } : {}), ...((A.pricing_docs || []).length ? { pricing_docs: A.pricing_docs } : {}) }));   // فاضي = لم يُقرأ أو لا يوجد: الاسترجاع لا يلمس الجدول
}
async function gh(method, url, body, token) {
  const r = await fetch('https://api.github.com' + url, { method, headers: { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'adc-backup', ...(body ? { 'Content-Type': 'application/json' } : {}) }, body: body ? JSON.stringify(body) : undefined });
  let j = null; try { j = await r.json(); } catch { }
  return { ok: r.ok, status: r.status, j };
}
async function toRepo(name, gz) {                 // نسخة تانية في مستودع GitHub خاص
  if (!BACKUP_REPO || !BACKUP_TOKEN || MOCK || DRY) return false;
  const p = 'backups/' + name.slice(0, 4) + '/' + name.slice(5, 7) + '/' + name;
  const r = await gh('PUT', `/repos/${BACKUP_REPO}/contents/${encodeURI(p)}`, { message: 'نسخة احتياطية ' + name, content: gz.toString('base64') }, BACKUP_TOKEN);
  if (!r.ok) log('تعذّر حفظ النسخة في مستودع GitHub الخاص: ' + r.status);
  return r.ok;
}
async function keepAlive() {                      // GitHub بيوقف المواعيد لو المستودع ماحصلش فيه تغيير 60 يوم
  const tok = process.env.GITHUB_TOKEN, repo = process.env.GITHUB_REPOSITORY;
  if (!tok || !repo || MOCK || DRY) return;
  try {
    const c = await gh('GET', `/repos/${repo}/commits?per_page=1`, null, tok);
    const last = c.ok && c.j && c.j[0] ? Date.parse(c.j[0].commit.committer.date) : Date.now();
    if (Date.now() - last < 40 * 864e5) return;
    const f = await gh('GET', `/repos/${repo}/contents/keepalive.txt`, null, tok);
    const r = await gh('PUT', `/repos/${repo}/contents/keepalive.txt`, { message: 'keepalive', content: Buffer.from('آخر تشغيل: ' + new Date().toISOString() + '\n').toString('base64'), ...(f.ok && f.j && f.j.sha ? { sha: f.j.sha } : {}) }, tok);
    log(r.ok ? 'تم تنشيط المستودع.' : 'تعذّر تنشيط المستودع: ' + r.status);
  } catch { }
}
/* ---------- الدفعة 4: مساحة Supabase في إيميل النسخة الليلية (وبتسجّل قراءة النهارده) ---------- */
const LIM = { db: 500 * 1048576, files: 1024 * 1048576 };   // الباقة المجانية
async function usageInfo() {
  if (MOCK || DRY || !SB_URL) return null;
  try {
    const r = await fetch(SB_URL + '/rest/v1/rpc/usage_detail', { method: 'POST', headers: { ...headers(), 'Content-Type': 'application/json' }, body: '{}' });
    if (!r.ok) { log('مساحة Supabase: الدالة usage_detail مش متاحة (' + r.status + ')'); return null; }
    return await r.json();
  } catch { return null; }
}
function usageHtml(U) {
  if (!U) return { html: '', warn: false };
  const mb = b => (b / 1048576).toFixed(b < 10485760 ? 1 : 0) + ' MB', pct = (u, l) => Math.round(u / l * 100);
  const L = (U.log || []).slice().sort((a, b) => String(a.day).localeCompare(String(b.day)));
  const out = [];let warn = false;
  for (const [k, nm] of [['db', 'قاعدة البيانات'], ['files', 'الملفات (الصور)']]) {
    const cur = +U[k] || 0, p = pct(cur, LIM[k]);let eta = '';
    if (L.length >= 2) {
      const a = L.length > 31 ? L[L.length - 31] : L[0], b = L[L.length - 1], n = Math.round((Date.parse(b.day) - Date.parse(a.day)) / 864e5);
      const per = n >= 7 ? ((+b[k] || 0) - (+a[k] || 0)) / n : 0, lim = LIM[k] * 0.8;
      if (per > 0 && cur < lim) { const d = Math.ceil((lim - cur) / per); eta = ` · تصل 80٪ بعد حوالي ${d < 45 ? (d === 1 ? 'يوم واحد' : d === 2 ? 'يومين' : d <= 10 ? d + ' أيام' : d + ' يومًا') : Math.round(d / 30) + ' شهور'}`; if (d <= 60) warn = true; }
    }
    if (p >= 70) warn = true;
    out.push(`${nm}: <b dir="ltr">${mb(cur)}</b> من <span dir="ltr">${mb(LIM[k])}</span> (${p}٪)${eta}`);
  }
  return { warn, html: `<p style="margin:10px 0;padding:8px 10px;border-radius:6px;${warn ? 'background:#fff4e5;border:1px solid #e5c07b;color:#7a4b00' : 'color:#555'}">${warn ? '<b>⚠️ تنبيه مساحة Supabase:</b><br>' : 'مساحة Supabase: '}${out.join('<br>')}${warn ? '<br>افتح التطبيق ← الإعدادات ← المساحة للتفاصيل.' : ''}</p>` };
}
async function backup(now, c) {
  const sys = MOCK ? (JSON.parse(fs.readFileSync(MOCK, 'utf8')).docs || []).filter(d => /^sys\/backup/.test(d.path))
    : await sbGet('docs?select=path,data&path=in.(sys/backup,sys/backup_req)');
  const state = ((sys.find(d => d.path === 'sys/backup') || {}).data) || {}, req = ((sys.find(d => d.path === 'sys/backup_req') || {}).data) || {};
  const nightly = c.h >= BACKUP_HOUR && state.day !== c.day, asked = !!req.at && req.at > (state.reqDone || 0);
  if (!FORCE && !nightly && !asked) { log('مافيش نسخة مطلوبة دلوقتي (' + c.hm + ' بتوقيت القاهرة).'); return keepAlive(); }
  const A = await loadAll(), at = now.getTime(), stamp = c.day + '_' + c.hm.replace(':', '-');
  const G = group(A.docs.filter(d => !d.path.startsWith('sys/')));
  const dump = makeDump(A, at), gz = zlib.gzipSync(dump, { level: 9 });
  const live = A.docs.filter(d => !d.path.startsWith('sys/') && !(d.data && d.data.deleted));
  const n = re => live.filter(d => re.test(d.path)).length;
  const sum = re => live.filter(d => re.test(d.path)).reduce((a, d) => a + num(d.data && d.data.amount), 0);
  const rows = [['المواقع', n(/(^|\/)sites\/[^/]+$/)], ['المصروفات', n(/(^|\/)expenses\/[^/]+$/), sum(/(^|\/)expenses\/[^/]+$/)], ['الإيداعات', n(/(^|\/)deposits\/[^/]+$/), sum(/(^|\/)deposits\/[^/]+$/)],
    ['المقاولين والموردين', n(/^contractors\//)], ['حركات العهد', (A.custody || []).length], ['المستخلصات', (A.certs || []).length], ['حركات المخزن', (A.store_moves || []).filter(m => !m.deleted).length], ['المستخدمين', (A.members || []).length]];
  const big = dump.length > 12 * 1024 * 1024;
  const files = [big ? { filename: 'ADC-قاعدة-البيانات-كاملة-' + stamp + '.json.gz', content: gz } : { filename: 'ADC-قاعدة-البيانات-كاملة-' + stamp + '.json', content: dump },
    { filename: 'ADC-نسخة-احتياطية-' + stamp + '.json', content: makeBak(G, '', at, 'daily-backup') }];
  const repo = await toRepo(stamp + '.json.gz', gz);
  const why = asked && !nightly ? 'نسخة احتياطية (طلبتها من التطبيق)' : 'النسخة الاحتياطية اليومية';
  const US = usageHtml(await usageInfo());
  const html = `<div dir="rtl" style="font-family:Tahoma,Arial,sans-serif;font-size:14px;color:#111;line-height:1.7">
  <h2 style="margin:0 0 6px">${esc(why)}</h2><p style="margin:0 0 10px;color:#444">بتاريخ <b dir="ltr">${esc(c.day + ' ' + c.hm)}</b> بتوقيت القاهرة</p>
  <table style="border-collapse:collapse;margin:6px 0 12px">${rows.map(r => `<tr><td style="border:1px solid #ccc;padding:4px 10px">${esc(r[0])}</td><td style="border:1px solid #ccc;padding:4px 10px;text-align:left" dir="ltr"><b>${fmt(r[1])}</b></td><td style="border:1px solid #ccc;padding:4px 10px;text-align:left" dir="ltr">${r[2] == null ? '' : fmt(r[2]) + ' ' + CUR}</td></tr>`).join('')}</table>
  <p>المرفقات:<br>• <b>قاعدة البيانات كاملة</b>: كل الجداول (الحسابات والعهد والمستخلصات والمخزن والمستخدمين)، وده اللي بيترجّع منه كل حاجة لو حصلت مشكلة كبيرة.<br>• <b>نسخة احتياطية</b>: حسابات مواقعك، ينفع ترجّعها من التطبيق: «الإعدادات» ← «استرجاع من ملف».</p>
  ${repo ? '<p>واتحفظت كمان نسخة في مستودع GitHub الخاص.</p>' : ''}
  ${US.html}
  <p style="color:#777;font-size:12px">الصور (الإيصالات والخامات) مش جوه النسخة؛ دي محفوظة على Supabase. رسالة آلية من تطبيق ADC حسابات المواقع.</p></div>`;
  let sent = 0;
  for (const o of A.owners || []) if (o.email) { await send(o.email, (US.warn ? '⚠️ ' : '') + why + ' — ' + c.day, html, files); sent++; }
  if (!MOCK && !DRY) await sbPut('sys/backup', { day: nightly ? c.day : (state.day || ''), at, reqDone: asked ? req.at : (state.reqDone || 0), size: dump.length, repo, sent });
  await keepAlive();
  log('تم. نسخ اتبعتت: ' + sent + (repo ? ' + مستودع GitHub' : ''));
}

/* ---------- التشغيل ---------- */
(async () => {
  if (!MOCK && (!SB_URL || !KEY)) die('بيانات Supabase غير موجودة في الإعدادات (Secrets).');
  if (MODE !== 'remind' && !DRY && (!process.env.SMTP_USER || !process.env.SMTP_PASS)) die('بيانات البريد غير موجودة في الإعدادات (Secrets).');
  const now = new Date(), c = cairo(now);
  let start, end, day = c.day;
  if (MODE === 'remind') return remind(now, c);
  if (MODE === 'backup') return backup(now, c);
  const WEEK = 7 * 864e5;
  if (FORCE) { end = now.getTime(); start = end - WEEK; }
  else {
    const wd = new Date(Date.UTC(c.y, c.m - 1, c.d)).getUTCDay();
    if (wd !== WEEKDAY || c.h < HOUR) { log('ليس وقت التقرير الأسبوعي (' + c.hm + ' بتوقيت القاهرة).'); return; }
    end = cairoInstant(c.y, c.m, c.d, HOUR); start = end - WEEK;
  }
  const { docs, members, owners, custody = [], certs = [], cert_boq = [], site_access = [], cert_ret = [], store_moves = [], store_items = [], store_sites = [], store_access = [], app_settings = [] } = await loadAll();
  try { const r = app_settings.find(x => x.key === 'report_style'); if (r && r.value) setStyle(typeof r.value === 'string' ? JSON.parse(r.value) : r.value); } catch (e) { log('شكل التقارير: ' + e.message); }
  const state = docs.find(d => d.path === 'sys/report');
  if (!FORCE && state && state.data && state.data.day === day) { log('تقرير اليوم أُرسل بالفعل.'); return; }

  const G = group(docs.filter(d => !d.path.startsWith('sys/')));
  const mem = new Map(members.map(m => [m.id, m]));
  const uname = uid => uid ? ((mem.get(uid) || {}).name || 'مستخدم') : '';
  const today = c.day, stampNow = c.day + ' ' + c.hm;
  const inWeek = l => l.at > start && l.at <= end;
  const lastModOf = data => { let t = 0; for (const k of ['sites', 'expenses', 'deposits', 'counts']) for (const x of data[k]) t = Math.max(t, x.updated || 0, x.created || 0); for (const l of data.log) t = Math.max(t, l.at || 0); return t; };
  const stampOf = t => { const z = cairo(new Date(t)); return z.day + '_' + z.hm.replace(':', '-'); };
  const merge = (uids, tag) => {
    const kinds = new Map(); for (const g of G.values()) for (const c of g.contractors || []) if (c.name) kinds.set(String(c.name).trim(), c.kind || '');
    const out = { sites: [], expenses: [], deposits: [], counts: [], log: [], custody, kinds };
    for (const uid of uids) { const g = G.get(uid); if (!g) continue; const nm = tag ? uname(uid) : '';
      out.sites.push(...g.sites.map(s => ({ ...s, owner: nm }))); for (const k of ['expenses', 'deposits', 'counts', 'log']) out[k].push(...g[k]); }
    return out;
  };
  const sub = 'من ' + cairo(new Date(start)).day + ' إلى ' + cairo(new Date(end)).day + ' (بتوقيت القاهرة)';
  let sent = 0;
  const ALL = { docs, members, owners, custody, certs, cert_boq, site_access, cert_ret, store_moves, store_items, store_sites, store_access, app_settings };
  const bakOf = (uid, at) => makeBak(G, uid, at, 'weekly-report');
  const dumpOf = at => makeDump(ALL, at);
  /* مخزن الموقع: لصاحب الموقع مواقعه، وللمدير كل المواقع */
  const addDay = (d, n) => { const t = new Date(d + 'T12:00:00Z'); t.setUTCDate(t.getUTCDate() + n); return t.toISOString().slice(0, 10); };
  const wkFrom = addDay(cairo(new Date(start)).day, 1);
  const siteNm = new Map(); for (const [uid, g] of G) for (const s of g.sites) siteNm.set(s.id, (s.name || '') + (uid ? '' : ''));
  const allExp = [...G.values()].flatMap(g => g.expenses);
  const kinds = new Map(); for (const g of G.values()) for (const k of g.contractors || []) if (k.name) kinds.set(String(k.name).trim(), k.kind || '');
  const kindOf = n => kinds.get(String(n || '').trim()) || '';
  const storeFor = (uid, all) => {
    const sites = store_sites.filter(x => all || x.site_owner === uid);
    if (!sites.length) return null;
    const siteName = s => (siteNm.get(s.site_id) || s.site_name || '') + (all && s.site_owner ? ' (' + uname(s.site_owner) + ')' : '');
    const duesFor = id => siteDues({ siteId: id, moves: store_moves, exps: allExp, certs, boq: cert_boq, kindOf });
    const r = storeReport({ sites, moves: store_moves, items: store_items, from: wkFrom, to: today, since: start, until: end, siteName, duesFor });
    if (!r) return null;
    /* تقرير مختصر لكل مورد/مقاول له حركة هذا الأسبوع في هذه المواقع */
    const ids = sites.map(s => s.site_id), inR = d => d && d >= wkFrom && d <= today, nrm = v => String(v || '').replace(/[أإآ]/g, 'ا').replace(/ة/g, 'ه').replace(/ى/g, 'ي').replace(/\s+/g, ' ').trim();
    const names = new Map(); for (const x of r.sites) for (const d of duesFor(x.siteId)) names.set(nrm(d.name), d.name);
    const act = new Set();
    for (const x of soInvs(store_moves.filter(m => ids.includes(m.site_id)))) if (inR(x.date) || (x.at > start && x.at <= end)) act.add(nrm(x.sup));
    for (const m of store_moves) if (ids.includes(m.site_id) && !m.deleted && (m.kind === 'ret' || m.kind === 'cn') && inR(m.date)) act.add(nrm((m.data || {}).supplier));
    for (const e of allExp) if (ids.includes(e.siteId) && e.contractor && inR(e.date)) act.add(nrm(e.contractor));
    for (const c of certs) if (ids.includes(c.site_id) && c.status === 'approved') { const t = Date.parse(c.updated_at || c.created_at || 0); if (t > start && t <= end) act.add(nrm(c.contractor)); }
    const snm = id => { const s = sites.find(x => x.site_id === id); return s ? siteName(s) : ''; };
    r.stmts = [...names].filter(([k]) => act.has(k)).map(([, name]) => ({ name, ...(shortStatement({ name, sites: ids, moves: store_moves, exps: allExp, certs, boq: cert_boq, siteName: snm }) || {}) })).filter(x => x.body)
      .sort((a, b) => a.name.localeCompare(b.name, 'ar'));
    return r;
  };
  const safeName = s => String(s || '').replace(/[\\/:*?"<>|\u0000-\u001f]+/g, '-').replace(/\s+/g, ' ').trim().slice(0, 60);
  const storeFiles = (st, who) => {
    const out = [], period = 'من ' + wkFrom + ' إلى ' + today, used = new Set();
    for (const x of st.sites) out.push({ filename: 'ADC-تقرير-المخزن-' + safeName(x.name) + '-' + today + '.pdf', content: htmlToPdf(storeHtml({ title: 'تقرير المخزن الأسبوعي — ' + x.name, sub: period, sections: x.html, logo: logoUri() })) });
    for (const x of st.stmts || []) out.push({ filename: 'ADC-تقرير-مختصر-' + safeName(x.name) + '-' + today + '.pdf', content: htmlToPdf(storeHtml({ title: 'تقرير مختصر — ' + x.name, sub: 'حتى ' + today + ' (له حركة في الأسبوع ' + period + ')', sections: '<div class="stm">' + x.body + '</div>', logo: logoUri(), note: false })) });
    const sheets = st.sites.map(x => { let n = safeName(x.name).replace(/[\[\]]/g, '').slice(0, 28) || 'موقع', k = n, i = 2; while (used.has(k)) k = n.slice(0, 26) + ' ' + i++; used.add(k); return { ...x.sheet, name: k }; });
    return { out, sheets };
  };
  const deliver = async (to, folder, who, data, extra = [], st = null, always = false) => {
    const week = data.log.filter(inWeek).sort((a, b) => a.at - b.at);
    const lm = lastModOf(data), lastMod = lm ? stampOf(lm) : stampNow.replace(' ', '_').replace(':', '-');
    const title = 'كشف حساب كامل' + (who ? ' — ' + who : '');
    const html = buildHtml({ title, sub: sub + ' · آخر تعديل: ' + lastMod.replace('_', ' ').replace(/-(\d\d)$/, ':$1'), data, week, today, logo: logoUri() });
    const xlsx = Buffer.from(await buildXlsx({ title, data, week, today, stampNow, lastMod }).arrayBuffer());
    const pdf = htmlToPdf(html);
    const base = 'ADC-كشف-كامل-' + lastMod;
    await upload(`${folder}/${lastMod}.xlsx`, xlsx, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
    await upload(`${folder}/${lastMod}.pdf`, pdf, 'application/pdf');
    const more = extra.map(x => ({ filename: x.name(lastMod), content: x.buf }));
    for (const x of extra) await upload(`${folder}/${lastMod}${x.suffix}`, x.buf, 'application/json');
    await pruneReports(folder);
    const quiet = !week.length && !(st && st.changed);
    if (quiet && !always) return;                    // صاحب الموقع: لا تعديلات = لا بريد. المدير: البريد يوصل كل أسبوع
    if (quiet) st = null;
    if (st) { const f = storeFiles(st, who); more.push(...f.out); if (f.sheets.length) more.push({ filename: 'ADC-تقرير-المخزن-' + today + '.xlsx', content: Buffer.from(await XLSX_W.build(f.sheets).arrayBuffer()) }); }
    await send(to, quiet ? `${title} — لا توجد تعديلات هذا الأسبوع` : `${title} — ${week.length} تعديل هذا الأسبوع`, mailBody(title, sub, week, lastMod, st), [{ filename: base + '.xlsx', content: xlsx }, { filename: base + '.pdf', content: pdf }, ...more]);
    sent++;
  };
  const storeWeek = store_moves.some(m => { const t = Date.parse(m.updated_at || m.created_at || 0); return t > start && t <= end; });
  const anyWeek = [...G.values()].some(g => g.log.some(inWeek)) || storeWeek;
  if (!anyWeek) log('لا توجد تعديلات هذا الأسبوع: هيتبعت للمدير بس (كشف + نسخة احتياطية).');
  {
    if (anyWeek) for (const [uid] of G) {
      if (!uid) continue;
      const m = mem.get(uid);
      if (m && m.approved && m.email && (!m.role || m.role === 'user')) await deliver(m.email, uid, '', merge([uid], false), [{ suffix: '.json', buf: bakOf(uid, end), name: lm => 'ADC-نسخة-احتياطية-' + lm + '.json' }], storeFor(uid, false));
    }
    for (const o of owners) if (o.email) await deliver(o.email, 'owner', 'كل المواقع', merge([...G.keys()], true), [
      { suffix: '.json', buf: bakOf('', end), name: lm => 'ADC-نسخة-احتياطية-' + lm + '.json' },
      { suffix: '-db.json', buf: dumpOf(end), name: lm => 'ADC-قاعدة-البيانات-كاملة-' + lm + '.json' }], anyWeek ? storeFor('', true) : null, true);
  }
  if (!FORCE && !MOCK) await sbPut('sys/report', { day, at: Date.now(), sent });
  log('تم. عدد الرسائل المرسلة: ' + sent);
})().catch(e => die('حدث خطأ: ' + (e && e.message || e)));
