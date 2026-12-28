// 多國語系。做法是 gettext 式：**繁中原文就是 key**，字典 i18n/<lang>.json 把原文對到翻譯；
// 找不到就退回原文，所以漏翻只會變回繁中，不會壞。
//
// 三種出口：
//   1. 前端：server 把該語言的整本字典嵌進 index.html／admin.html（{{I18N}}），public/i18n.js 提供 t()。
//      伺服器送到前端的「固定字串」（錯誤訊息、通知）前端直接 t(字串) 就能翻；
//   2. 伺服器送到前端的「有參數的字串」用 tmsg(key, params)：回 zh-Hant 文字（String 物件）並帶著 k／p，
//      addItem／send／setStatus 會把 k／p 一起送出，前端用自己的語言重組；
//   3. 伺服器自己要算好文字的（manifest、分享失敗頁、推播、給 agent 的指示）用 tr(lang, key, params)。
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const SOURCE = 'zh-Hant';
export const SUPPORTED = ['zh-Hant', 'en', 'zh-Hans', 'ja', 'ko'];
export const NAMES = { 'zh-Hant': '繁體中文', en: 'English', 'zh-Hans': '简体中文', ja: '日本語', ko: '한국어' };
const DIR = path.join(path.dirname(fileURLToPath(import.meta.url)), 'i18n');
const dicts = new Map();
for (const lang of SUPPORTED) {
  if (lang === SOURCE) { dicts.set(lang, {}); continue; }
  try { dicts.set(lang, JSON.parse(fs.readFileSync(path.join(DIR, `${lang}.json`), 'utf8'))); }
  catch { dicts.set(lang, {}); }
}
export const dict = lang => dicts.get(lang) || {};

// 把 {0}、{name} 這種佔位換成參數；p 可以是陣列或物件
export function fill(s, p) {
  if (p == null) return s;
  return String(s).replace(/\{(\w+)\}/g, (m, k) => (k in p ? String(p[k]) : m));
}
// 伺服器自己要算好文字時用：照 lang 翻（沒有就原文）再填參數
export function tr(lang, key, p) { const d = dict(lang); return fill(d[key] ?? key, p); }
// 有參數的訊息：回 zh-Hant 文字，但帶著 key／params 讓前端能用自己的語言重組。
// 用 String 物件而不是純字串，所以 `${m(...)}`、+、JSON.stringify 都照常是文字；只有 typeof 會是 'object'。
export function tmsg(key, p) { return Object.assign(new String(fill(key, p)), { k: key, p: p ?? null }); }
// 從 tmsg() 的結果或 terr() 的 Error 取 k／p（沒有就空物件），攤進要送出的 JSON
export function kp(x) { return x && typeof x === 'object' && typeof x.k === 'string' ? { k: x.k, p: x.p ?? null } : {}; }
// 要 throw 的有參數訊息：Error 的 message 是 zh-Hant 文字，k／p 掛在 Error 上
export function terr(key, p, extra) { return Object.assign(new Error(fill(key, p)), { k: key, p: p ?? null }, extra || {}); }

const ALIAS = [[/^zh-(hant|tw|hk|mo)/i, 'zh-Hant'], [/^zh/i, 'zh-Hans'], [/^en/i, 'en'], [/^ja/i, 'ja'], [/^ko/i, 'ko']];
export function normLang(tag) {
  if (!tag) return null;
  const t = String(tag).trim();
  if (SUPPORTED.includes(t)) return t;
  for (const [re, lang] of ALIAS) if (re.test(t)) return lang;
  return null;
}
// 語言判定：cookie aw_lang（使用者在選單選的）> Accept-Language > 繁中
export function reqLang(req) {
  const ck = /(?:^|;\s*)aw_lang=([A-Za-z-]+)/.exec(req.headers.cookie || '');
  if (ck) { const l = normLang(ck[1]); if (l) return l; }
  const al = req.headers['accept-language'] || '';
  for (const part of al.split(',')) { const l = normLang(part.split(';')[0]); if (l) return l; }
  return SOURCE;
}
// 靜態 HTML 裡含 {{APP_NAME}} 之類樣板的字串（例：「管理介面 · {{APP_NAME}}」）：server 填樣板之前先換成該語言
export function trTemplates(html, lang) {
  for (const [k, v] of Object.entries(dict(lang))) if (k.includes('{{')) html = html.replaceAll(k, v);
  return html;
}
// 嵌進 HTML 的那段：window.__I18N__ = {lang, d}
export function inlineScript(lang) {
  const json = JSON.stringify({ lang, names: NAMES, supported: SUPPORTED, d: dict(lang) }).replace(/</g, '\\u003c');
  return `<script>window.__I18N__=${json};</script>`;
}
