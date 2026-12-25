/* ESKOR frontend — vanilla JS SPA, trilingual (EN · አማርኛ · Afaan Oromoo), flag palette */
"use strict";

/* ============================== utils ============================== */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function fmtETB(n) {
  if (n == null) return "—";
  return Number(n).toLocaleString("en-US") + " " + t("common.etb");
}
function fmtNum(n) { return Number(n ?? 0).toLocaleString("en-US"); }
function timeAgo(ts) {
  const s = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  if (s < 3) return "•";
  if (s < 60) return s + "s";
  const m = Math.floor(s / 60);
  if (m < 60) return m + "m";
  const h = Math.floor(m / 60);
  if (h < 24) return h + "h";
  return Math.floor(h / 24) + "d";
}
function fmtDate(ts) {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}
function fmtDT(ts) {
  const d = new Date(ts * 1000);
  return d.toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" });
}
function acctAge(days) {
  if (days < 0) days = 0;
  if (days < 45) return days + "d";
  const months = Math.floor(days / 30.44);
  if (months < 12) return months + "mo";
  const y = Math.floor(months / 12), m = months % 12;
  return y + "y" + (m ? " " + m + "m" : "");
}
function fmtPayload(p) {
  if (p == null) return "";
  if (typeof p === "string") return p;
  if (typeof p === "object") {
    return Object.entries(p).map(([k, v]) =>
      k + ": " + (typeof v === "object" ? JSON.stringify(v) : String(v))).join("  ·  ");
  }
  return String(p);
}
function bandLabel(band) {
  const k = "band." + band.key;
  const v = t(k);
  return v === k ? band.label : v;
}
function factorLabel(f, ns = "f") {
  const k = ns + "." + f.key;
  const v = t(k);
  return v === k ? f.label : v;
}
function factorDetail(f) {
  if (f.dcode) {
    const k = "d." + f.dcode;
    const v = t(k);
    if (v !== k) return tx(k, f.dargs || {});
  }
  return f.detail;
}
function offerLabel(o) { return o.lkey ? t(o.lkey) : o.label; }
function offerNote(o) {
  if (o.lkey) { const k = o.lkey + ".note"; const v = t(k); if (v !== k) return v; }
  return o.note || "";
}
const PROD_KEYS = {
  "Collateral-free personal loan": "prod.coll_personal",
  "Unsecured salary loan": "prod.salary",
  "Group-guarantee microloan": "prod.group_micro",
  "Individual microloan": "prod.indiv_micro",
  "Starter microloan": "prod.starter_micro",
  "BNPL / airtime credit": "prod.bnpl",
  "Wallet credit line": "prod.wallet_line",
  "Starter wallet credit": "prod.starter_wallet",
  "Private lender referral": "prod.private_ref",
  "SME working-capital loan": "prod.sme_working",
  "SME term loan": "prod.sme_term",
  "Group-guarantee business microloan": "prod.group_biz",
  "Merchant cash advance": "prod.merchant_advance",
  "Private business credit referral": "prod.private_biz",
  "Starter merchant credit": "prod.starter_merchant",
};
function productLabel(p) {
  const k = PROD_KEYS[p];
  if (!k) return p;
  const v = t(k);
  return v === k ? p : v;
}
function toast(msg, kind = "") {
  const root = $("#toast-root");
  const el = document.createElement("div");
  el.className = "toast " + kind;
  el.textContent = msg;
  root.appendChild(el);
  setTimeout(() => { el.style.opacity = "0"; el.style.transition = "opacity .3s"; setTimeout(() => el.remove(), 320); }, 3600);
}

/* ============================== session ============================== */
const Store = (() => {
  // localStorage can throw in sandboxed iframes / private modes — fall back to memory.
  const mem = {};
  function get(k) {
    try { return localStorage.getItem(k) || mem[k] || ""; } catch (e) { return mem[k] || ""; }
  }
  function set(k, v) {
    if (v) mem[k] = v; else delete mem[k];
    try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch (e) { /* memory only */ }
  }
  return {
    get token() { return get("eskor_token"); },
    set token(v) { set("eskor_token", v); },
    get name() { return get("eskor_name"); },
    set name(v) { set("eskor_name", v); },
  };
})();

let RENDER_AC = null;   // abort controller for the current render — authenticated GETs die on navigation

async function api(path, opts = {}) {
  const method = opts.method || "GET";
  const bodyStr = opts.body ? JSON.stringify(opts.body) : undefined;
  const signal = opts.signal || ((method === "GET" && opts.auth !== false && RENDER_AC) ? RENDER_AC.signal : undefined);

  async function attempt(useQueryToken, tok) {
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    let url = path;
    if (opts.auth !== false && tok) {
      headers["Authorization"] = "Bearer " + tok;
      headers["X-Auth-Token"] = tok;                   // fallback: proxies that strip Authorization
      if (useQueryToken) url += (url.includes("?") ? "&" : "?") + "t=" + encodeURIComponent(tok);
    }
    try {
      return await fetch(url, { method, headers, body: bodyStr, signal });
    } catch (e) {
      if (e && e.name === "AbortError") throw { code: "aborted", aborted: true, message: "aborted" };
      throw { code: "network", message: t("toast.network") };
    }
  }

  const tok = opts.auth === false ? "" : Store.token;   // bind retry to the token captured at call time
  let res = await attempt(false, tok);
  if (res.status === 401 && tok && Store.token === tok) { // only retry with the SAME session
    res = await attempt(true, tok);
  }
  let data = null;
  try { data = await res.json(); } catch (e) { /* ignore */ }
  if (!res.ok) {
    if (res.status === 401 && Store.token && opts.auth !== false) { Store.token = ""; Store.name = ""; }
    throw (data && data.error) ? data : { code: "http_" + res.status, message: (data && data.message) || ("Request failed (" + res.status + ")") };
  }
  return data;
}

/* Institution-side fetch: X-API-Key header first, then ?key= fallback (proxy-resilient). */
async function instFetch(path, opts = {}, key = "", useQuery = false) {
  const sep = path.includes("?") ? "&" : "?";
  const url = useQuery ? path + sep + "key=" + encodeURIComponent(key) : path;
  const headers = Object.assign({}, opts.headers || {});
  if (!useQuery) headers["X-API-Key"] = key;
  return fetch(url, { method: opts.method || "GET", headers, body: opts.body });
}
function errText(e) { return (e && (e.message || e.code)) || "Error"; }

/* Authenticated binary fetch (photos, PDF reports): returns a Blob, with the same
   4-transport token retry as api() so it survives proxies that strip Authorization. */
async function apiBlob(path) {
  async function attempt(useQueryToken, tok) {
    const headers = {};
    let url = path;
    if (tok) {
      headers["Authorization"] = "Bearer " + tok;
      headers["X-Auth-Token"] = tok;
      if (useQueryToken) url += (url.includes("?") ? "&" : "?") + "t=" + encodeURIComponent(tok);
    }
    try { return await fetch(url, { headers }); }
    catch (e) { throw { code: "network", message: t("toast.network") }; }
  }
  const tok = Store.token;
  let res = await attempt(false, tok);
  if (res.status === 401 && tok && Store.token === tok) res = await attempt(true, tok);
  if (!res.ok) {
    let d = null; try { d = await res.json(); } catch (e) {}
    throw { code: (d && d.error) || ("http_" + res.status), message: (d && d.message) || ("Request failed (" + res.status + ")") };
  }
  return res.blob();
}

/* ============================== icons ============================== */
const IC = {
  logo: (s = 26) => `<svg width="${s}" height="${s}" viewBox="0 0 32 32" fill="none"><rect width="32" height="32" rx="8" fill="url(#lg1)"/><path d="M8 23V9h10v3.2h-6.4v2.2h5.8v3.1h-5.8v2.3H18V23H8z" fill="#03140a"/><circle cx="24.5" cy="10.5" r="3.2" fill="#fcdd09"/><rect x="8" y="25.4" width="13" height="1.6" rx="0.8" fill="#da121a"/><defs><linearGradient id="lg1" x1="0" y1="0" x2="32" y2="32"><stop stop-color="#22c065"/><stop offset="1" stop-color="#078930"/></linearGradient></defs></svg>`,
  shield: (s = 15) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2l8 3v7c0 5-3.5 8.5-8 10-4.5-1.5-8-5-8-10V5l8-3z"/><path d="M9 12l2 2 4-4"/></svg>`,
  check: (s = 13) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12l5 5L20 6"/></svg>`,
  bolt: (s = 13) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="currentColor"><path d="M13 2L4 14h6l-1 8 9-12h-6l1-8z"/></svg>`,
  lock: (s = 13) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 018 0v4"/></svg>`,
  biz: (s = 15) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 012-2h4a2 2 0 012 2v2"/><path d="M3 13h18"/></svg>`,
  printer: (s = 14) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9V3h12v6"/><rect x="3" y="9" width="18" height="8" rx="2"/><path d="M6 17h12v4H6z"/></svg>`,
  fayda: (s = 14) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="15" rx="2"/><circle cx="8.5" cy="11.5" r="2"/><path d="M5.5 17c.6-1.8 1.7-2.6 3-2.6s2.4.8 3 2.6"/><path d="M14 10h5M14 13.5h5M14 17h3"/></svg>`,
  bank: (s = 14) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 10l9-6 9 6"/><path d="M5 10v8M9.5 10v8M14.5 10v8M19 10v8"/><path d="M3 20h18"/></svg>`,
  globe: (s = 14) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.5 3.8 5.5 3.8 9s-1.3 6.5-3.8 9c-2.5-2.5-3.8-5.5-3.8-9S9.5 5.5 12 3z"/></svg>`,
  sms: (s = 14) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a8 8 0 01-8 8H5l-2 2V12a8 8 0 018-8h2a8 8 0 018 8z"/><path d="M8.5 11.5h.01M12 11.5h.01M15.5 11.5h.01"/></svg>`,
};

/* ============================== gauge ============================== */
function gaugeSVG(score, color) {
  // 270° arc, starts at 135° (bottom-left) sweeping clockwise
  const R = 105, cx = 150, cy = 132, sweep = 270, start = 135;
  const polar = (ang) => {
    const a = (ang * Math.PI) / 180;
    return [cx + R * Math.cos(a), cy + R * Math.sin(a)];
  };
  const arc = (a0, a1) => {
    const [x0, y0] = polar(a0), [x1, y1] = polar(a1);
    const large = a1 - a0 > 180 ? 1 : 0;
    return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${R} ${R} 0 ${large} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  };
  const bandStops = [
    [1, 34, "#e0272e"], [35, 49, "#fb923c"], [50, 64, "#f7c60f"], [65, 79, "#3ddc84"], [80, 100, "#1fae57"],
  ];
  const seg = (lo, hi) => {
    const a0 = start + ((lo - 1) / 99) * sweep;
    const a1 = start + ((hi - 1) / 99) * sweep;
    return `<path d="${arc(a0, a1 - 1.6)}" stroke="${bandStops.find(b => lo >= b[0] && lo <= b[1])?.[2] || "#334155"}" stroke-width="13" stroke-linecap="round" fill="none" opacity="0.28"/>`;
  };
  const clamped = Math.max(1, Math.min(100, score));
  const ang = start + ((clamped - 1) / 99) * sweep;
  const [px, py] = polar(ang);
  return `
  <svg class="gauge" viewBox="0 0 300 236" role="img" aria-label="Score ${score} / 100">
    ${bandStops.map(([lo, hi]) => seg(lo, hi)).join("")}
    <path d="${arc(start, ang)}" stroke="${color}" stroke-width="13" stroke-linecap="round" fill="none" style="filter: drop-shadow(0 0 8px ${color}55)"/>
    <circle cx="${px.toFixed(2)}" cy="${py.toFixed(2)}" r="7.5" fill="#0b1f14" stroke="${color}" stroke-width="4"/>
    <text x="30" y="231" fill="#6c8474" font-size="12" font-weight="700">1</text>
    <text x="270" y="231" fill="#6c8474" font-size="12" font-weight="700" text-anchor="end">100</text>
  </svg>`;
}

/* ============================== shared score renderers ============================== */
function factorBarsHTML(factors, ns = "f") {
  return factors.map(f => `
    <div class="factor">
      <div class="factor-top"><b>${esc(factorLabel(f, ns))}</b><span class="tiny dim">${tx("common.weight", { n: Math.round(f.weight * 100) })}</span><span class="pts num">${tx("common.pts", { p: f.points, m: f.max_points })}</span></div>
      <div class="bar"><i class="${esc(f.status)}" style="width:${Math.round(f.score01 * 100)}%"></i></div>
      <div class="detail">${esc(factorDetail(f))}</div>
    </div>`).join("");
}

function historySVG(hist) {
  if (!hist || !hist.length) return `<div class="small muted">${esc(t("dash.history.none"))}</div>`;
  const pts = hist.slice(-40);
  const W = 460, H = 110, P = 8;
  const min = Math.max(1, Math.min(...pts.map(p => p.score)) - 4);
  const max = Math.min(100, Math.max(...pts.map(p => p.score)) + 4);
  const x = i => P + (i * (W - 2 * P)) / Math.max(1, pts.length - 1);
  const y = v => H - P - ((v - min) / Math.max(1, max - min)) * (H - 2 * P);
  const line = pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.score).toFixed(1)}`).join(" ");
  const area = line + ` L${x(pts.length - 1).toFixed(1)},${H - P} L${x(0).toFixed(1)},${H - P} Z`;
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%; display:block"><path d="${area}" fill="rgba(31,174,87,.12)"/><path d="${line}" fill="none" stroke="#3ddc84" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/><circle cx="${x(pts.length - 1).toFixed(1)}" cy="${y(pts[pts.length - 1].score).toFixed(1)}" r="3.5" fill="#3ddc84"/></svg>
    <div class="row between tiny dim" style="margin-top:4px"><span>${fmtDT(pts[0].ts)}</span><span>${tx("dash.history.snapshots", { n: pts.length })}</span><span>${fmtDT(pts[pts.length - 1].ts)}</span></div>`;
}

/* ---------- photo helpers (Fayda portrait / uploaded photo / business logo) ---------- */
const _PHOTO_URLS = {};   // key -> object URL (revoked when replaced, never leaked)
const _PHOTO_NONE = {};   // key -> true when the server said "no photo" (negative cache)
function revokePhoto(key) {
  if (_PHOTO_URLS[key]) { try { URL.revokeObjectURL(_PHOTO_URLS[key]); } catch (e) {} delete _PHOTO_URLS[key]; }
  delete _PHOTO_NONE[key];
}
/* Fills `el` with the photo <img> for (kind,id) or keeps its initials fallback.
   Pass hasPhoto=false when the summary already told us there is none (no request made). */
async function loadPhotoInto(el, kind, id, fallbackHTML, hasPhoto) {
  const key = kind + ":" + id;
  if (hasPhoto === false || _PHOTO_NONE[key]) { el.innerHTML = fallbackHTML; return false; }
  let url = _PHOTO_URLS[key];
  if (!url) {
    try {
      const path = kind === "business" ? `/api/business/${id}/photo` : "/api/borrower/photo";
      const blob = await apiBlob(path);
      url = URL.createObjectURL(blob);
      _PHOTO_URLS[key] = url;
    } catch (e) {
      if (e && e.code === "no_photo") _PHOTO_NONE[key] = true;
      el.innerHTML = fallbackHTML; return false;
    }
  }
  el.innerHTML = `<img alt="" src="${url}"/>`;
  return true;
}
function initialsOf(name) {
  const p = String(name || "").trim().split(/\s+/).filter(Boolean);
  return ((p[0] ? p[0][0] : "?") + (p[1] ? p[1][0] : "")).toUpperCase();
}
function avatarHTML(name, cls = "") {
  return `<div class="avatar ${cls}" id="d-avatar">${esc(initialsOf(name))}</div>`;
}
function dueChipHTML(a) {
  if (a.next_due_ts == null) return "";
  const d = a.days_until_due;
  if (d == null) return "";
  let cls = "due-chip", txt;
  if (d < 0) { cls += " over"; txt = t("rem.due.over"); }
  else if (d === 0) { cls += " soon"; txt = t("rem.due.today"); }
  else if (d <= 3) { cls += " soon"; txt = tx("rem.due.in", { n: d }); }
  else txt = tx("rem.nextdue", { date: fmtDate(a.next_due_ts) });
  return `<span class="${cls}">${esc(txt)}</span>`;
}

function accountsHTML(accounts, emptyText) {
  if (!accounts.length) return `<div class="small muted">${esc(emptyText)}</div>`;
  return accounts.map(a => `
    <div class="acct">
      <div class="acct-top">
        <b>${esc(a.lender_name)}</b>
        <span class="badge ${a.status === "closed" ? "slate" : "green"}">${a.status === "closed" ? esc(t("dash.acct.closed")) : esc(t("dash.acct.active"))}</span>
        <span class="badge blue">${esc(a.product.replace(/_/g, " "))}</span>
        ${a.worst_dpd > 0 ? `<span class="badge red">${tx("dash.acct.dpd", { n: a.worst_dpd })}</span>` : `<span class="badge green">${esc(t("dash.acct.ontime"))}</span>`}
        <span class="spacer"></span><span class="tiny dim">${acctAge(a.days_open)}</span>
      </div>
      <div class="meta">
        <span><i>${esc(t("dash.acct.balance"))}</i><b class="num">${fmtETB(a.balance)}</b></span>
        <span><i>${esc(t("dash.acct.principal"))}</i><b class="num">${fmtETB(a.principal)}</b></span>
        <span><i>${esc(t("dash.acct.monthly"))}</i><b class="num">${fmtETB(a.installment)}</b></span>
        <span><i>${esc(t("dash.acct.ontimepct"))}</i><b class="num">${Math.round(a.on_time_rate * 100)}%</b></span>
        ${a.next_due_ts != null ? `<span><i>${esc(t("rpt.next_due"))}</i><b class="num">${esc(fmtDate(a.next_due_ts))}</b></span>` : ""}
        ${dueChipHTML(a)}
      </div>
    </div>`).join("");
}

function feedHTML(events, emptyText, fresh) {
  if (!events.length) return `<div class="small muted" style="padding:8px 0">${esc(emptyText)}</div>`;
  return events.slice(0, 30).map((e, i) => {
    const ok = e.kind === "on_time";
    return `<div class="feed-item ${fresh && i === 0 ? "fresh" : ""}">
      <div class="feed-ic ${ok ? "ok" : "late"}">${ok ? IC.check(12) : "!"}</div>
      <div class="feed-body"><b>${ok ? esc(t("dash.feed.ontime")) : tx("dash.feed.late", { n: e.dpd })}${e.amount ? " · " + fmtETB(e.amount) : ""}</b><span>${esc(e.account)}</span></div>
      <div class="feed-time">${timeAgo(e.ts)}</div>
    </div>`;
  }).join("");
}

function offersHTML(offers, applyAttr) {
  if (!offers.length) return `<div class="small muted">—</div>`;
  return offers.map(o => {
    const q = o.qualifies;
    const why = o.score_gap > 0
      ? tx("dash.offers.needs", { n: o.min_score, g: o.score_gap })
      : (q ? o.note : t("dash.offers.thin"));
    return `<div class="offer ${q ? "qual" : ""}">
      <div class="offer-top"><b>${esc(o.institution)}</b><span class="badge ${q ? "green" : "slate"}">${q ? esc(t("dash.offers.matched")) : esc(t("dash.offers.notyet"))}</span><span class="spacer"></span><span class="rate num">${o.indicative_rate != null ? o.indicative_rate + "%" : "—"}<small> ${esc(t("dash.offers.pa"))}</small></span></div>
      <div class="small muted">${esc(productLabel(o.product))}</div>
      <div class="row between">
        <span class="small">${q ? esc(tx("dash.offers.upto", { amt: fmtETB(o.max_amount) })) : esc(why)}</span>
        ${q && applyAttr ? `<button class="btn small gold" ${applyAttr}="${esc(o.institution)}">${esc(t("dash.offers.apply"))}</button>` : ""}
      </div>
      ${q && o.insurance_from ? `<div class="tiny muted" style="margin-top:6px">${IC.shield(11)} ${esc(tx("offers.ins", { amt: fmtETB(o.insurance_from.premium), name: o.insurance_from.insurer }))}</div>` : ""}
    </div>`;
  }).join("");
}

/* ============================== shell / router ============================== */
const routes = {};
function route(name, fn) { routes[name] = fn; }

function langSelectHTML() {
  return `<select class="lang-sel" id="lang-sel" aria-label="Language">
    <option value="en" ${getLang() === "en" ? "selected" : ""}>English</option>
    <option value="am" ${getLang() === "am" ? "selected" : ""}>አማርኛ</option>
    <option value="om" ${getLang() === "om" ? "selected" : ""}>Afaan Oromoo</option>
  </select>`;
}

function navHTML(active) {
  return `
  <div class="flagbar"></div>
  <nav class="nav"><div class="wrap nav-in">
    <a class="brand" href="#/"><span>${IC.logo(28)}</span><span>ESKOR<small>${esc(t("brand.sub"))}</small></span></a>
    <div class="nav-links">
      <a href="#/" class="${active === "home" ? "active" : ""}">${esc(t("nav.home"))}</a>
      <a href="#/register" class="${active === "register" ? "active" : ""}">${esc(t("nav.register"))}</a>
      <a href="#/institutions" class="${active === "institutions" ? "active" : ""}">${esc(t("nav.institutions"))}</a>
      <a href="#/rail" class="${active === "rail" ? "active" : ""}">${esc(t("nav.rail"))}</a>
      <a href="#/rail" class="${active === "rail" ? "active" : ""}">${esc(t("nav.rail"))}</a>
    <a href="#/audit" class="${active === "audit" ? "active" : ""}">${esc(t("nav.audit"))}</a>
      <a href="#/legal" class="${active === "legal" ? "active" : ""}">${esc(t("nav.legal"))}</a>
    </div>
    <div class="nav-user">
      ${langSelectHTML()}
      <span class="nav-auth">
      ${Store.token
        ? `<a href="#/dashboard" class="btn small ghost">${esc(t("nav.dashboard"))}</a><button class="btn small ghost" id="nav-logout">${esc(t("nav.logout"))}</button>`
        : `<a href="#/login" class="btn small ghost">${esc(t("nav.login"))}</a><a href="#/register" class="btn small">${esc(t("nav.getscored"))}</a>`}
      </span>
      <button class="nav-burger" id="nav-burger" aria-label="Menu" aria-expanded="false">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M4 7h16M4 12h16M4 17h16"/></svg>
      </button>
    </div>
  </div>
  <div class="nav-drawer" id="nav-drawer">
    <a href="#/" class="${active === "home" ? "active" : ""}">${esc(t("nav.home"))}</a>
    <a href="#/register" class="${active === "register" ? "active" : ""}">${esc(t("nav.register"))}</a>
    <a href="#/institutions" class="${active === "institutions" ? "active" : ""}">${esc(t("nav.institutions"))}</a>
    <a href="#/rail" class="${active === "rail" ? "active" : ""}">${esc(t("nav.rail"))}</a>
    <a href="#/audit" class="${active === "audit" ? "active" : ""}">${esc(t("nav.audit"))}</a>
    <a href="#/legal" class="${active === "legal" ? "active" : ""}">${esc(t("nav.legal"))}</a>
    <div class="drawer-sep"></div>
    <div data-drawer-auth>
      ${Store.token
        ? `<a href="#/dashboard">${esc(t("nav.dashboard"))}</a><button type="button" id="nav-logout-m">${esc(t("nav.logout"))}</button>`
        : `<a href="#/login">${esc(t("nav.login"))}</a><a href="#/register">${esc(t("nav.getscored"))}</a>`}
    </div>
  </div>
  </nav>`;
}

const TIMERS = [];
const ABORTS = new Set();
function clearTimers() { while (TIMERS.length) { try { clearTimeout(TIMERS.pop()); clearInterval(TIMERS.pop()); } catch (e) {} } }
function abortInFlight() { for (const c of Array.from(ABORTS)) { try { c.abort(); } catch (e) {} } ABORTS.clear(); }
window.__alive = 0;

function shell(active, html, epoch) {
  if (epoch !== undefined && epoch !== window.__alive) return false; // stale render — a newer one already started
  const app = $("#app");
  app.innerHTML = navHTML(active) + html;
  const doLogout = async () => { try { await api("/api/borrowers/logout", { method: "POST", body: {} }); } catch (e) {} Store.token = ""; Store.name = ""; location.hash = "#/"; };
  const lo = $("#nav-logout");
  if (lo) lo.onclick = doLogout;
  const lom = $("#nav-logout-m");
  if (lom) lom.onclick = doLogout;
  const burger = $("#nav-burger"), drawer = $("#nav-drawer");
  if (burger && drawer) {
    burger.onclick = () => { const open = drawer.classList.toggle("open"); burger.setAttribute("aria-expanded", open ? "true" : "false"); };
    drawer.querySelectorAll("a").forEach(a => a.addEventListener("click", () => { drawer.classList.remove("open"); burger.setAttribute("aria-expanded", "false"); }));
  }
  const ls = $("#lang-sel");
  if (ls) ls.onchange = () => { setLang(ls.value); render(); };
}

async function render() {
  clearTimers();
  abortInFlight();
  window.__alive++;
  RENDER_AC = new AbortController();
  ABORTS.add(RENDER_AC);
  const hash = (location.hash || "#/").replace(/^#\/?/, "");
  const [name, ...rest] = hash.split("/");
  const fn = routes[name || "home"] || routes["home"];
  window.scrollTo(0, 0);
  try { await fn(rest.join("/")); } catch (e) { console.error(e); }
}
window.addEventListener("hashchange", render);

const OCCUPATIONS = [
  ["Government employee", "occ.government"], ["Private sector employee", "occ.private"], ["Teacher", "occ.teacher"],
  ["Health worker", "occ.health"], ["Farmer", "occ.farmer"], ["Merchant / trader", "occ.merchant"],
  ["Driver", "occ.driver"], ["Daily laborer", "occ.laborer"], ["Student", "occ.student"], ["Other", "occ.other"],
];
const SECTORS = ["retail", "wholesale", "manufacturing", "services", "agriculture", "transport", "construction", "food", "tech", "other"];
const REGIONS = ["Addis Ababa", "Afar", "Amhara", "Benishangul-Gumuz", "Central Ethiopia", "Dire Dawa", "Gambela", "Harari", "Oromia", "Sidama", "Somali", "South Ethiopia", "South West Ethiopia", "Tigray"];

/* ============================== HOME ============================== */
route("home", async () => {
  shell("home", `
  <div class="wrap">
    <section class="hero">
      <div class="hero-grid">
        <div>
          <div class="kicker">${IC.logo(16)} ${esc(t("home.kicker"))}</div>
          <h1 class="display">${esc(t("home.h1a"))}<br/><em>${esc(t("home.h1em"))}</em></h1>
          <p class="lead">${esc(t("home.lead"))}</p>
          <div class="cta-row">
            <a href="#/register" class="btn">${IC.bolt(14)} ${esc(t("home.cta1"))}</a>
            <a href="#/login" class="btn ghost">${esc(t("home.cta2"))}</a>
          </div>
          <div class="trust-row">
            <span>${IC.shield(14)} ${esc(t("home.trust1"))}</span>
            <span>${IC.shield(14)} ${esc(t("home.trust2"))}</span>
            <span>${IC.shield(14)} ${esc(t("home.trust3"))}</span>
          </div>
        </div>
        <div class="card hero-card" id="hero-card">
          <div class="row between" style="margin-bottom:10px">
            <div><h3 style="margin:0">${esc(t("home.livefeed"))}</h3><span class="small muted">${esc(t("home.livefeed.sub"))}</span></div>
            <span class="row" style="gap:6px"><span class="live-dot"></span><span class="small green" style="font-weight:800">LIVE</span></span>
          </div>
          <div id="hero-stats" class="stack" style="gap:10px"><div class="skel" style="height:64px"></div><div class="skel" style="height:64px"></div><div class="skel" style="height:64px"></div></div>
        </div>
      </div>
      <div class="stat-strip" id="home-stats"></div>
    </section>

    <section class="section">
      <h2>${esc(t("home.how.title"))}</h2>
      <p class="sub2">${esc(t("home.how.sub"))}</p>
      <div class="grid g4">
        <div class="card flat"><div class="step-num">1</div><h3 style="margin-top:12px">${esc(t("home.how.s1t"))}</h3><p class="sub" style="margin:0">${esc(t("home.how.s1d"))}</p></div>
        <div class="card flat"><div class="step-num">2</div><h3 style="margin-top:12px">${esc(t("home.how.s2t"))}</h3><p class="sub" style="margin:0">${esc(t("home.how.s2d"))}</p></div>
        <div class="card flat"><div class="step-num">3</div><h3 style="margin-top:12px">${esc(t("home.how.s3t"))}</h3><p class="sub" style="margin:0">${esc(t("home.how.s3d"))}</p></div>
        <div class="card flat"><div class="step-num">4</div><h3 style="margin-top:12px">${esc(t("home.how.s4t"))}</h3><p class="sub" style="margin:0">${esc(t("home.how.s4d"))}</p></div>
      </div>
    </section>

    <section class="section">
      <h2>${esc(t("home.built.title"))}</h2>
      <p class="sub2">${esc(t("home.built.sub"))}</p>
      <div class="grid g2">
        <div class="card">
          <h3>${esc(t("home.weights.title"))}</h3>
          <div id="home-weights" class="stack" style="gap:12px; margin-top:12px"></div>
        </div>
        <div class="card">
          <h3>${esc(t("home.rights.title"))}</h3>
          <p class="sub">${esc(t("home.rights.sub"))}</p>
          <div class="stack" style="gap:9px">
            <div class="row"><span class="badge green">Art. 7</span><span class="small">${esc(t("home.rights.r1"))}</span></div>
            <div class="row"><span class="badge green">Art. 8</span><span class="small">${esc(t("home.rights.r2"))}</span></div>
            <div class="row"><span class="badge green">Art. 24–28</span><span class="small">${esc(t("home.rights.r3"))}</span></div>
            <div class="row"><span class="badge green">Art. 29</span><span class="small">${esc(t("home.rights.r4"))}</span></div>
            <div class="row"><span class="badge green">Art. 32</span><span class="small">${esc(t("home.rights.r5"))}</span></div>
          </div>
        </div>
      </div>
    </section>
  </div>
  <footer><div class="wrap"><span>${IC.logo(16)} ${esc(t("footer.proto"))}</span><span class="spacer"></span><span>${esc(t("footer.tm"))}</span></div></footer>`);

  const alive = window.__alive;
  try {
    const meta = await api("/api/meta", { auth: false });
    if (window.__alive !== alive) return;
    const s = meta.stats;
    $("#home-stats").innerHTML = `
      <div class="stat"><b class="num">${fmtNum(s.borrowers)}</b><span>${esc(t("home.stat.borrowers"))}</span></div>
      <div class="stat"><b class="num">${fmtNum(s.businesses || 0)}</b><span>${esc(t("home.stat.businesses"))}</span></div>
      <div class="stat"><b class="num">${fmtNum(s.accounts)}</b><span>${esc(t("home.stat.accounts"))}</span></div>
      <div class="stat"><b class="num">${fmtNum(s.events)}</b><span>${esc(t("home.stat.events"))}</span></div>
      <div class="stat"><b class="num">${s.avg_score ?? "—"}</b><span>${esc(t("home.stat.avg"))}</span></div>`;
    const model = await api("/api/scoring/model", { auth: false });
    $("#home-weights").innerHTML = Object.entries(model.weights).map(([k, w]) =>
      `<div><div class="row between" style="margin-bottom:5px"><b class="small" style="letter-spacing:.02em">${esc(t("w." + k))}</b><span class="small muted num">${Math.round(w * 100)}%</span></div><div class="bar"><i class="good" style="width:${w * 100}%"></i></div></div>`).join("");
    const b = await api("/api/demo/borrowers", { auth: false });
    if (window.__alive !== alive) return;
    const top = b.borrowers.slice(0, 3);
    $("#hero-stats").innerHTML = top.map(x => `
      <div class="row" style="gap:12px; padding:10px 12px; border:1px solid var(--line); border-radius:12px; background:rgba(4,16,10,.4)">
        <div style="width:44px;height:44px;border-radius:11px;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:16px;background:${x.band.color}22;color:${x.band.color};border:1px solid ${x.band.color}44">${x.score}</div>
        <div style="min-width:0"><b class="small">${esc(x.full_name)}</b><div class="tiny muted">${esc(x.city)} · ${esc(bandLabel(x.band))}</div></div>
      </div>`).join("");
  } catch (e) { /* non-critical */ }
});

/* ============================== REGISTER ============================== */
route("register", async () => {
  let step = 1;
  let persona = "person";
  const data = { region: "Addis Ababa", occupation: "Government employee" };

  async function draw() {
    shell("register", `
    <div class="wrap" style="max-width:640px; padding-top:34px">
      <h1 style="font-size:28px; letter-spacing:-.02em; margin:0 0 6px">${esc(t("reg.title"))}</h1>
      <p class="muted" style="margin:0 0 18px; font-size:14px">${tx("reg.step", { n: step, s: t("reg.step" + step) })}</p>
      <div class="seg" id="reg-persona">
        <button data-p="person" class="${persona === "person" ? "on" : ""}">${esc(t("reg.persona.person"))}</button>
        <button data-p="biz" class="${persona === "biz" ? "on gold" : ""}">${esc(t("reg.persona.biz"))}</button>
      </div>
      <div class="steps"><div class="${step >= 1 ? "on" : ""}"></div><div class="${step >= 2 ? "on" : ""}"></div><div class="${step >= 3 ? "on" : ""}"></div></div>
      <div class="card" id="reg-card"></div>
    </div>`);

    $$("#reg-persona button").forEach(b => b.onclick = () => { persona = b.dataset.p; draw(); });
    const card = $("#reg-card");

    if (step === 1) {
      card.innerHTML = `
        <h3>${esc(t("reg.persona.title"))}</h3>
        <p class="sub">${esc(t("reg.persona.sub"))}</p>
        <div class="banner" style="margin-bottom:14px">${persona === "biz" ? esc(t("reg.persona.biz.d")) : esc(t("reg.persona.person.d"))}</div>
        <h3 style="margin-top:6px">${esc(t("reg.s1title"))}</h3>
        <p class="sub">${esc(t("reg.s1sub"))}</p>
        <div class="field"><label for="r-fin">${esc(t("reg.fin"))}</label><input class="input mono" id="r-fin" inputmode="numeric" maxlength="12" placeholder="e.g. 3521 0012 3456" value="${esc(data.fayda_fin || "")}" /><div class="hint">${esc(t("reg.fin.hint"))}</div></div>
        <div class="grid g2">
          <div class="field"><label for="r-name">${esc(t("reg.name"))}</label><input class="input" id="r-name" placeholder="Fayda" value="${esc(data.full_name || "")}" /></div>
          <div class="field"><label for="r-dob">${esc(t("reg.dob"))}</label><input class="input" id="r-dob" type="date" value="${esc(data.date_of_birth || "")}" /></div>
        </div>
        <div class="grid g2">
          <div class="field"><label for="r-phone">${esc(t("reg.phone"))}</label><input class="input" id="r-phone" placeholder="+251911234567" value="${esc(data.phone || "")}" /></div>
          <div class="field"><label for="r-region">${esc(t("reg.region"))}</label><select class="select" id="r-region">${REGIONS.map(r => `<option ${data.region === r ? "selected" : ""}>${r}</option>`).join("")}</select></div>
        </div>
        <div class="grid g2">
          <div class="field"><label for="r-city">${esc(t("reg.city"))}</label><input class="input" id="r-city" placeholder="Bole" value="${esc(data.city || "")}" /></div>
          <div class="field"><label for="r-occ">${esc(t("reg.occ"))}</label><select class="select" id="r-occ">${OCCUPATIONS.map(([v, k]) => `<option value="${v}" ${data.occupation === v ? "selected" : ""}>${esc(t(k))}</option>`).join("")}</select><div class="hint">${esc(t("reg.occ.hint"))}</div></div>
        </div>
        <div class="err" id="r-err"></div>
        <div class="row between" style="margin-top:14px">
          <span class="tiny dim">${esc(t("reg.fin.stored"))}</span>
          <button class="btn" id="r-next">${esc(t("reg.next"))} ${IC.check(12)}</button>
        </div>`;
      $("#r-next").onclick = () => {
        const fin = ($("#r-fin").value || "").replace(/\D/g, "");
        data.fayda_fin = fin; data.full_name = $("#r-name").value.trim(); data.date_of_birth = $("#r-dob").value;
        data.phone = $("#r-phone").value.trim(); data.region = $("#r-region").value; data.city = $("#r-city").value.trim(); data.occupation = $("#r-occ").value;
        const errs = [];
        if (!/^\d{12}$/.test(fin)) errs.push(t("reg.err.fin"));
        if (data.full_name.length < 2) errs.push(t("reg.err.name"));
        if (!data.date_of_birth) errs.push(t("reg.err.dob"));
        if (!/^(\+251|0)9\d{8}$/.test(data.phone.replace(/\s/g, ""))) errs.push(t("reg.err.phone"));
        if (!data.city) errs.push(t("reg.err.city"));
        if (errs.length) { $("#r-err").textContent = errs.join(" "); return; }
        step = 2; draw();
      };
    } else if (step === 2) {
      card.innerHTML = `
        <h3>${esc(t("reg.s2title"))}</h3>
        <p class="sub">${esc(t("reg.s2sub"))}</p>
        <label class="check req"><input type="checkbox" id="c-fayda"/><div><b>${esc(t("reg.c1t"))}</b><span>${esc(t("reg.c1d"))}</span></div></label>
        <label class="check req"><input type="checkbox" id="c-score"/><div><b>${esc(t("reg.c2t"))}</b><span>${esc(t("reg.c2d"))}</span></div></label>
        <label class="check req"><input type="checkbox" id="c-offers"/><div><b>${esc(t("reg.c3t"))}</b><span>${esc(t("reg.c3d"))}</span></div></label>
        <label class="check"><input type="checkbox" id="c-share"/><div><b>${esc(t("reg.c4t"))}</b><span>${esc(t("reg.c4d"))}</span></div></label>
        <div class="err" id="r-err"></div>
        <div class="row between" style="margin-top:14px">
          <button class="btn ghost" id="r-back">${esc(t("reg.back"))}</button>
          <button class="btn" id="r-next">${esc(t("reg.next"))} ${IC.check(12)}</button>
        </div>`;
      $("#r-back").onclick = () => { step = 1; draw(); };
      $("#r-next").onclick = () => {
        if (!$("#c-fayda").checked || !$("#c-score").checked || !$("#c-offers").checked) { $("#r-err").textContent = t("reg.err.consent"); return; }
        data.consent_fayda = true; data.consent_score = true; data.consent_offers = true; data.consent_share = $("#c-share").checked;
        step = 3; draw();
      };
    } else {
      card.innerHTML = `
        <h3>${esc(t("reg.s3title"))}</h3>
        <p class="sub">${esc(t("reg.s3sub"))}</p>
        <div class="field"><label for="r-pin">${esc(t("reg.pin"))}</label><input class="input mono" id="r-pin" type="password" inputmode="numeric" maxlength="4" placeholder="••••" autocomplete="new-password"/></div>
        <div class="field"><label for="r-pin2">${esc(t("reg.pin2"))}</label><input class="input mono" id="r-pin2" type="password" inputmode="numeric" maxlength="4" placeholder="••••" autocomplete="new-password"/></div>
        <div class="err" id="r-err"></div>
        <div class="banner" style="margin-top:6px">${esc(t("reg.banner"))}</div>
        <div class="row between" style="margin-top:14px">
          <button class="btn ghost" id="r-back">${esc(t("reg.back"))}</button>
          <button class="btn" id="r-next">${esc(t("reg.create"))} ${IC.bolt(13)}</button>
        </div>`;
      $("#r-back").onclick = () => { step = 2; draw(); };
      $("#r-next").onclick = async () => {
        const pin = $("#r-pin").value, pin2 = $("#r-pin2").value;
        if (!/^\d{4}$/.test(pin)) { $("#r-err").textContent = t("reg.err.pin"); return; }
        if (pin !== pin2) { $("#r-err").textContent = t("reg.err.pin2"); return; }
        const btn = $("#r-next"); btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${esc(t("reg.verifying"))}`;
        try {
          const res = await api("/api/borrowers/register", { method: "POST", auth: false, body: Object.assign({}, data, { pin }) });
          Store.token = res.token; Store.name = res.borrower.full_name;
          toast(t("reg.ok"), "ok");
          location.hash = persona === "biz" ? "#/business/new" : "#/dashboard";
        } catch (e) {
          btn.disabled = false; btn.innerHTML = `${esc(t("reg.create"))} ${IC.bolt(13)}`;
          $("#r-err").textContent = errText(e);
        }
      };
    }
  }
  await draw();
});

/* ============================== LOGIN ============================== */
route("login", async () => {
  shell("login", `
  <div class="wrap" style="max-width:480px; padding-top:44px">
    <h1 style="font-size:28px; letter-spacing:-.02em; margin:0 0 6px">${esc(t("login.title"))}</h1>
    <p class="muted" style="margin:0 0 22px; font-size:14px">${esc(t("login.sub"))}</p>
    <div class="card" id="login-card">
      <div class="field"><label for="l-fin">${esc(t("login.fin"))}</label><input class="input mono" id="l-fin" inputmode="numeric" maxlength="12" placeholder="12"/></div>
      <div class="field hidden" id="l-pin-wrap"><label for="l-pin">${esc(t("login.pin"))}</label><input class="input mono" id="l-pin" type="password" inputmode="numeric" maxlength="4" placeholder="••••"/></div>
      <div class="err" id="l-err"></div>
      <button class="btn block" id="l-go" style="margin-top:6px">${esc(t("login.go"))}</button>
      <hr class="divider"/>
      <div class="small muted" style="margin-bottom:8px"><b>${esc(t("login.demo"))}</b> — ${esc(t("login.demo.hint"))}</div>
      <div class="pill-row" id="l-chips"><div class="skel" style="height:32px;width:180px"></div></div>
    </div>
    <p class="center small muted" style="margin-top:16px">${esc(t("login.nofile"))} <a href="#/register" class="green" style="font-weight:700">${esc(t("login.register.link"))}</a></p>
  </div>`);

  try {
    const d = await api("/api/demo/fins", { auth: false });
    $("#l-chips").innerHTML = d.borrowers.slice(0, 6).map(b =>
      `<button class="chip" data-fin="${esc(b.fin)}" data-pin="${b.pin || ""}"><b>${esc(b.full_name.split(" ")[0])}</b> · ${esc(b.fin.slice(0, 4))}…</button>`).join("");
    $$("#l-chips .chip").forEach(c => c.onclick = () => {
      $("#l-fin").value = c.dataset.fin;
      if (c.dataset.pin) { $("#l-pin-wrap").classList.remove("hidden"); $("#l-pin").value = c.dataset.pin; }
      toast(c.dataset.pin ? t("login.filled.pin") : t("login.filled"));
    });
  } catch (e) {}

  $("#l-go").onclick = async () => {
    const fin = $("#l-fin").value.replace(/\D/g, "");
    if (fin.length !== 12) { $("#l-err").textContent = t("login.err.fin"); return; }
    const btn = $("#l-go"); btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${esc(t("login.checking"))}`;
    try {
      const res = await api("/api/borrowers/login", { method: "POST", auth: false, body: { fayda_fin: fin, pin: $("#l-pin").value || undefined } });
      if (res.pin_required) {
        btn.disabled = false; btn.innerHTML = t("login.go");
        $("#l-pin-wrap").classList.remove("hidden");
        if ($("#l-pin").value) $("#l-err").textContent = t("login.err.pin");
        $("#l-pin").focus();
        return;
      }
      Store.token = res.token; Store.name = res.borrower.full_name;
      toast(tx("login.welcome", { name: res.borrower.full_name.split(" ")[0] }), "ok");
      location.hash = "#/dashboard";
    } catch (e) {
      btn.disabled = false; btn.innerHTML = t("login.go");
      $("#l-err").textContent = errText(e);
    }
  };
});

/* ============================== DASHBOARD (personal) ============================== */
route("dashboard", async () => {
  if (!Store.token) { location.hash = "#/login"; return; }
  let summary;
  try { summary = await api("/api/borrower/summary"); }
  catch (e) {
    if (e && e.aborted) return;
    Store.token = ""; toast(errText(e), "err"); location.hash = "#/login"; return;
  }

  const alive = window.__alive;
  let lastScore = null;
  let lastEventKey = "";

  shell("dashboard", `
  <div class="wrap" style="padding-top:26px">
    <div class="row between wrap" style="margin-bottom:18px; gap:10px">
      <div class="row" style="gap:13px">
        ${avatarHTML(summary.borrower.full_name)}
        <div>
          <div class="small muted">${esc(t("dash.creditfile"))}</div>
          <h1 style="font-size:26px; letter-spacing:-.02em; margin:0" id="d-name">${esc(summary.borrower.full_name)}</h1>
          <div class="small muted" id="d-sub">Fayda ${esc(summary.borrower.fayda_fin_masked)} · ${esc(summary.borrower.city)}, ${esc(summary.borrower.region)}</div>
        </div>
      </div>
      <div class="row wrap" style="gap:8px">
        <button class="btn small gold" id="d-print" title="${esc(t("print.hint"))}">${IC.printer(13)} ${esc(t("print.pdf"))}</button>
        <span class="badge slate" id="d-updated">${esc(t("dash.updated"))}</span>
        <span class="row badge green" style="gap:6px"><span class="live-dot"></span> ${esc(t("dash.live"))}</span>
      </div>
    </div>

    <div class="grid dash-grid">
      <div class="stack">
        <div class="card center">
          <div class="gauge-wrap" id="d-gauge"></div>
          <div class="row" style="justify-content:center; gap:8px; margin-top:8px" id="d-band"></div>
          <div id="d-offer" style="margin-top:14px"></div>
          <div class="small muted" style="margin-top:10px" id="d-thin-note"></div>
        </div>
        <div class="card">
          <h3>${esc(t("photo.title"))}</h3>
          <p class="sub">${esc(t("photo.hint"))}</p>
          <div class="photo-box">
            <div class="avatar lg" id="ph-avatar">${esc(initialsOf(summary.borrower.full_name))}</div>
            <div style="flex:1; min-width:0">
              <div class="photo-src" id="ph-src"></div>
              <div class="photo-actions">
                <button class="btn small ghost" id="ph-fayda">${IC.fayda(13)} ${esc(t("photo.from_fayda"))}</button>
                <button class="btn small ghost" id="ph-up">${esc(t("photo.upload"))}</button>
                <button class="btn small danger" id="ph-rm" style="display:none">${esc(t("photo.remove"))}</button>
                <input type="file" id="ph-file" accept="image/jpeg,image/png,image/webp" style="display:none"/>
              </div>
            </div>
          </div>
        </div>
        <div class="card">
          <h3>${esc(t("dash.history"))}</h3>
          <p class="sub">${esc(t("dash.history.sub"))}</p>
          <div id="d-history"></div>
        </div>
        <div class="card">
          <h3>${esc(t("dash.whatif"))}</h3>
          <p class="sub">${esc(t("dash.whatif.sub"))}</p>
          <div class="grid g2">
            <div class="field" style="margin:0"><label for="w-ontime">${esc(t("dash.whatif.extra"))}</label><input class="input" id="w-ontime" type="number" min="0" max="24" value="3"/></div>
            <div class="field" style="margin:0"><label for="w-inst">${esc(t("dash.whatif.inst"))}</label><input class="input" id="w-inst" type="number" min="0" max="50000" step="500" value="0"/></div>
          </div>
          <button class="btn ghost block" id="w-go" style="margin-top:12px">${esc(t("dash.simulate"))}</button>
          <div id="w-out" style="margin-top:10px"></div>
        </div>
      </div>

      <div class="stack">
        <div class="card">
          <h3>${esc(t("dash.factors"))}</h3>
          <p class="sub">${esc(t("dash.factors.sub"))}</p>
          <div id="d-factors"></div>
        </div>
        <div class="card">
          <div class="row between" style="margin-bottom:4px"><div><h3>${esc(t("dash.accounts"))}</h3><p class="sub" style="margin:0">${esc(t("dash.accounts.sub"))}</p></div><span class="badge blue" id="d-acct-count"></span></div>
          <div class="stack" style="gap:10px; margin-top:12px" id="d-accounts"></div>
        </div>
        <div class="card">
          <div class="row between" style="margin-bottom:4px"><div><h3>${esc(t("dash.feed"))}</h3><p class="sub" style="margin:0">${esc(t("dash.feed.sub"))}</p></div><span class="live-dot" id="d-feed-dot"></span></div>
          <div class="feed" id="d-feed"></div>
        </div>
      </div>
    </div>

    <div class="card" style="margin-top:18px">
      <div class="row between" style="margin-bottom:4px">
        <div><h3>${esc(t("dash.biz.title"))}</h3><p class="sub" style="margin:0">${esc(t("dash.biz.sub"))}</p></div>
        <a href="#/business/new" class="btn small gold">${IC.biz(13)} ${esc(t("dash.biz.new"))}</a>
      </div>
      <div style="margin-top:12px" id="d-biz"></div>
    </div>

    <div class="grid g2" style="margin-top:18px; align-items:start">
      <div class="card">
        <div class="row between"><div><h3>${esc(t("dash.offers"))}</h3><p class="sub" style="margin:0">${esc(t("dash.offers.sub"))}</p></div><button class="btn small ghost" id="d-offers-refresh">${esc(t("dash.offers.refresh"))}</button></div>
        <div class="stack" style="gap:10px; margin-top:12px" id="d-offers"><div class="skel" style="height:70px"></div></div>
      </div>
      <div class="card">
        <h3>${esc(t("dash.consent"))}</h3>
        <p class="sub">${esc(t("dash.consent.sub"))}</p>
        <div class="stack" style="gap:8px" id="d-consent"></div>
        <hr class="divider"/>
        <div class="row wrap" style="gap:8px">
          <button class="btn small ghost" id="d-export">${esc(t("dash.export"))}</button>
          <button class="btn small ghost" data-req="access">${esc(t("dash.req.access"))}</button>
          <button class="btn small ghost" data-req="rectification">${esc(t("dash.req.rect"))}</button>
          <button class="btn small danger" data-req="erasure">${esc(t("dash.req.erase"))}</button>
        </div>
        <div id="d-req-out" style="margin-top:10px"></div>
      </div>
    </div>

    <div class="grid g2" style="margin-top:18px; align-items:start">
      <div class="card" id="assess-card">
        <h3>${esc(t("assess.title"))}</h3>
        <p class="sub">${esc(t("assess.sub"))}</p>
        <div class="scope-grid" id="as-scope">
          <div class="scope-opt" data-scope="institution"><b>${IC.bank(14)} ${esc(t("assess.inst"))}</b><span>${esc(t("assess.scope.inst.d"))}</span></div>
          <div class="scope-opt" data-scope="all"><b>${IC.globe(14)} ${esc(t("assess.all"))}</b><span>${esc(t("assess.scope.all.d"))}</span></div>
        </div>
        <div class="field" id="as-inst-wrap" style="display:none; margin-top:10px">
          <label for="as-inst">${esc(t("assess.inst"))}</label>
          <select class="select" id="as-inst"><option value="">${esc(t("assess.boot"))}</option></select>
        </div>
        <div class="grid g2">
          <div class="field"><label for="as-file">${esc(t("assess.file"))}</label>
            <select class="select" id="as-file"><option value="">${esc(t("assess.file.personal"))}</option>${(summary.businesses || []).map(b => `<option value="${b.id}">${esc(t("assess.to.biz"))} · ${esc(b.name)}</option>`).join("")}</select></div>
          <div class="field"><label for="as-purpose">${esc(t("assess.purpose"))}</label>
            <select class="select" id="as-purpose">
              <option value="loan_application">${esc(t("assess.p.loan"))}</option>
              <option value="prequal">${esc(t("assess.p.prequal"))}</option>
              <option value="review">${esc(t("assess.p.review"))}</option>
              <option value="other">${esc(t("assess.p.other"))}</option>
            </select></div>
        </div>
        <div class="field"><label for="as-note">${esc(t("assess.note"))}</label><input class="input" id="as-note" maxlength="300"/></div>
        <button class="btn block" id="as-go">${esc(t("assess.submit"))}</button>
        <div id="as-out" style="margin-top:10px"></div>
        <hr class="divider"/>
        <h4 style="margin:0 0 8px">${esc(t("assess.history"))}</h4>
        <div class="stack" style="gap:8px" id="as-list"></div>
      </div>

      <div class="card" id="rem-card">
        <h3>${esc(t("rem.title"))}</h3>
        <p class="sub">${esc(t("rem.sub"))}</p>
        <div class="grid g2">
          <div>
            <label class="switch" style="margin-bottom:10px"><input type="checkbox" id="rm-enabled"/> ${esc(t("rem.enabled"))}</label>
            <div class="field"><label for="rm-days">${esc(t("rem.days"))}</label><input class="input" id="rm-days" type="number" min="1" max="14" value="5"/></div>
            <div class="field"><label for="rm-lang">${esc(t("rem.lang"))}</label>
              <select class="select" id="rm-lang"><option value="en">English</option><option value="am">አማርኛ</option><option value="om">Afaan Oromoo</option></select></div>
            <div class="row wrap" style="gap:8px">
              <button class="btn small" id="rm-save">${esc(t("rem.save"))}</button>
              <button class="btn small ghost" id="rm-test">${esc(t("rem.test"))}</button>
            </div>
            <div class="tiny muted" style="margin-top:6px">${esc(t("rem.test.note"))}</div>
          </div>
          <div>
            <h4 style="margin:0 0 8px">${esc(t("rem.upcoming"))}</h4>
            <div class="stack" style="gap:8px" id="rm-upcoming"></div>
          </div>
        </div>
        <hr class="divider"/>
        <h4 style="margin:0 0 8px">${esc(t("rem.inbox"))}</h4>
        <div class="stack" style="gap:8px" id="rm-inbox"></div>
        <div class="banner" style="margin-top:10px">${esc(t("rem.note"))}</div>
      </div>
    </div>

    <div class="card" id="ins-card" style="margin-top:18px">
      <h3>${esc(t("ins.title"))}</h3>
      <p class="sub" id="ins-sub"></p>
      <div class="grid g3" style="align-items:end">
        <div class="field"><label for="ins-amount">${esc(t("ins.amount"))}</label><input class="input" id="ins-amount" type="number" min="1000" max="20000000" step="500" value="20000"/></div>
        <div class="field"><label for="ins-term">${esc(t("ins.term"))}</label><select class="select" id="ins-term"><option value="6">6</option><option value="12">12</option><option value="18">18</option><option value="24" selected>24</option><option value="36">36</option><option value="48">48</option><option value="60">60</option></select></div>
        <div class="field ins-calc-field"><label>&nbsp;</label><button class="btn block" id="ins-calc">${esc(t("ins.calc"))}</button></div>
      </div>
      <button class="btn block" id="ins-share-all">${esc(t("ins.share_all"))}</button>
      <div class="stack" style="gap:10px; margin-top:12px" id="ins-quotes"><div class="skel" style="height:70px"></div></div>
      <div id="ins-out" style="margin-top:10px"></div>
      <hr class="divider"/>
      <h4 style="margin:0 0 8px">${esc(t("ins.history"))}</h4>
      <div class="stack" style="gap:8px" id="ins-list"></div>
      <div class="banner" style="margin-top:10px">${esc(t("ins.note"))}</div>
    </div>
  </div>`);

  function renderScore(s) {
    const sc = s.score, band = s.band;
    $("#d-gauge").innerHTML = `<div class="gauge-num score-flash num" style="color:${band.color}">${sc}</div>` + gaugeSVG(sc, band.color);
    $("#d-band").innerHTML = `<span class="badge" style="color:${band.color}; border-color:${band.color}66; background:${band.color}14">${esc(bandLabel(band))}</span><span class="small muted">${esc(t("dash.of100"))}</span>`;
    const o = s.offer;
    $("#d-offer").innerHTML = o.eligible
      ? `<div class="okbox"><b>${esc(offerLabel(o))}</b> — ${esc(t("dash.offers.upto").replace("{amt}", fmtETB(o.max_amount)))}<div class="tiny" style="margin-top:4px; opacity:.85">${esc(offerNote(o))}</div></div>`
      : `<div class="errbox"><b>${esc(offerLabel(o))}</b><div class="tiny" style="margin-top:4px">${esc(offerNote(o))}</div></div>`;
    $("#d-thin-note").textContent = s.thin_file ? t("dash.thin") : "";
    $("#d-factors").innerHTML = factorBarsHTML(s.factors);
    $("#d-updated").textContent = t("dash.upd") + " " + s.updated_second;
    $("#d-history").innerHTML = historySVG(s.history || []);
  }
  function renderAccounts(accounts) {
    $("#d-acct-count").textContent = tx("dash.accounts.n", { n: accounts.length });
    $("#d-accounts").innerHTML = accountsHTML(accounts, t("dash.accounts.none"));
  }
  function renderFeed(events) {
    const key = events.length ? events[0].ts + ":" + events[0].account_id + ":" + events[0].kind : "";
    const fresh = key !== lastEventKey; lastEventKey = key;
    $("#d-feed").innerHTML = feedHTML(events, t("dash.feed.none"), fresh);
  }
  function renderBiz(businesses) {
    const el = $("#d-biz");
    if (!businesses || !businesses.length) { el.innerHTML = `<div class="small muted">${esc(t("dash.biz.none"))}</div>`; return; }
    el.innerHTML = `<div class="grid g2">` + businesses.map(b => `
      <a class="biz-card" href="#/business/${b.id}">
        <div class="biz-chip" style="background:${b.band.color}22;color:${b.band.color};border:1px solid ${b.band.color}55">${b.score}</div>
        <div style="min-width:0; flex:1"><b class="small">${esc(b.name)}</b><div class="tiny muted">${esc(t("sector." + b.sector))} · ${esc(b.city)} · TIN ${esc(b.tin_masked)}</div></div>
        <span class="badge" style="color:${b.band.color};border-color:${b.band.color}55">${esc(bandLabel(b.band))}</span>
      </a>`).join("") + `</div>`;
  }
  function renderConsent(c) {
    const row = (id, label, desc, checked, locked) => `
      <label class="check" style="margin-bottom:0"><input type="checkbox" data-c="${id}" ${checked ? "checked" : ""} ${locked ? "disabled" : ""}/><div><b>${label}</b><span>${desc}</span></div></label>`;
    $("#d-consent").innerHTML =
      row("score", t("dash.consent.score"), t("dash.consent.score.d"), c.score, true) +
      row("offers", t("dash.consent.offers"), t("dash.consent.offers.d"), c.offers) +
      row("data_share", t("dash.consent.share"), t("dash.consent.share.d"), c.data_share) +
      `<div class="row" style="justify-content:flex-end"><button class="btn small" id="d-consent-save">${esc(t("dash.consent.save"))}</button></div>`;
    $("#d-consent-save").onclick = async () => {
      try {
        await api("/api/borrower/consent", { method: "POST", body: { score: true, offers: $('[data-c="offers"]').checked, data_share: $('[data-c="data_share"]').checked } });
        toast(t("dash.consent.saved"), "ok");
        loadOffers();
      } catch (e) { toast(errText(e), "err"); }
    };
  }
  async function loadOffers() {
    try {
      const d = await api("/api/borrower/offers");
      $("#d-offers").innerHTML = (d.offers_total > d.offers.length
        ? `<div class="tiny muted">${esc(tx("offers.top", { n: d.offers.length, m: d.offers_total }))}</div>` : "") + offersHTML(d.offers, "data-apply");
      $$("#d-offers [data-apply]").forEach(b => b.onclick = async () => {
        try {
          const r = await api("/api/borrower/offers/apply", { method: "POST", body: { institution: b.dataset.apply } });
          toast(tx("dash.offers.matched.ok", { inst: b.dataset.apply, ref: r.referral }), "ok");
        } catch (e) { toast(errText(e), "err"); }
      });
    } catch (e) {
      $("#d-offers").innerHTML = `<div class="errbox">${esc(errText(e))}${e.code === "consent_required" ? " " + esc(t("dash.offers.consent")) : ""}</div>`;
    }
  }

  renderScore(summary.score);
  renderAccounts(summary.accounts);
  renderFeed(summary.events);
  renderBiz(summary.businesses);
  renderConsent(summary.borrower.consent);
  lastScore = summary.score.score;
  loadOffers();

  /* ---------- photo (Fayda pull / upload / remove) ---------- */
  const photoState = summary.photo || { present: false, src: "none" };
  function paintPhoto(meta) {
    const srcText = !meta || !meta.present ? t("photo.src.none")
      : (meta.src === "fayda" ? t("photo.src.fayda") : t("photo.src.upload"));
    $("#ph-src").textContent = srcText;
    $("#ph-rm").style.display = (meta && meta.present) ? "" : "none";
  }
  paintPhoto(photoState);
  loadPhotoInto($("#ph-avatar"), "borrower", summary.borrower.id, esc(initialsOf(summary.borrower.full_name)), !!(summary.photo && summary.photo.present));
  loadPhotoInto($("#d-avatar"), "borrower", summary.borrower.id, esc(initialsOf(summary.borrower.full_name)), !!(summary.photo && summary.photo.present));

  $("#ph-fayda").onclick = async () => {
    try {
      const r = await api("/api/borrower/photo/fayda", { method: "POST", body: {} });
      revokePhoto("borrower:" + summary.borrower.id);
      paintPhoto(r.photo);
      await loadPhotoInto($("#ph-avatar"), "borrower", summary.borrower.id, esc(initialsOf(summary.borrower.full_name)));
      await loadPhotoInto($("#d-avatar"), "borrower", summary.borrower.id, esc(initialsOf(summary.borrower.full_name)));
      toast(t("photo.fayda.ok"), "ok");
    } catch (e) { toast(errText(e), "err"); }
  };
  $("#ph-up").onclick = () => $("#ph-file").click();
  $("#ph-file").onchange = async (ev) => {
    const f = ev.target.files && ev.target.files[0];
    ev.target.value = "";
    if (!f) return;
    if (f.size > 1000000) { toast(t("photo.err.big"), "err"); return; }
    try {
      const b64 = await new Promise((res, rej) => {
        const rd = new FileReader();
        rd.onload = () => res(String(rd.result).split(",")[1] || "");
        rd.onerror = () => rej(new Error("read failed"));
        rd.readAsDataURL(f);
      });
      const r = await api("/api/borrower/photo", { method: "POST", body: { image_base64: b64, mime: f.type || "image/jpeg" } });
      revokePhoto("borrower:" + summary.borrower.id);
      paintPhoto(r.photo);
      await loadPhotoInto($("#ph-avatar"), "borrower", summary.borrower.id, esc(initialsOf(summary.borrower.full_name)));
      await loadPhotoInto($("#d-avatar"), "borrower", summary.borrower.id, esc(initialsOf(summary.borrower.full_name)));
      toast(t("photo.up.ok"), "ok");
    } catch (e) { toast(errText(e) === "Request failed (413)" ? t("photo.err.big") : errText(e), "err"); }
  };
  $("#ph-rm").onclick = async () => {
    try {
      await api("/api/borrower/photo", { method: "DELETE" });
      revokePhoto("borrower:" + summary.borrower.id);
      paintPhoto({ present: false });
      $("#ph-avatar").innerHTML = esc(initialsOf(summary.borrower.full_name));
      $("#d-avatar").innerHTML = esc(initialsOf(summary.borrower.full_name));
      toast(t("photo.rm.ok"), "ok");
    } catch (e) { toast(errText(e), "err"); }
  };

  /* ---------- print-out (PDF with CONFIDENTIAL watermark + stamp) ---------- */
  $("#d-print").onclick = async () => {
    const btn = $("#d-print");
    btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${esc(t("print.gen"))}`;
    try {
      const blob = await apiBlob(`/api/borrower/report.pdf?lang=${encodeURIComponent(getLang())}`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = "eskor-credit-report.pdf"; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 8000);
      toast(t("print.done"), "ok");
    } catch (e) { toast(errText(e) || t("print.err"), "err"); }
    btn.disabled = false; btn.innerHTML = `${IC.printer(13)} ${esc(t("print.pdf"))}`;
  };

  /* ---------- assessment wizard (one institution or ALL) ---------- */
  let asScope = "";
  let AS_INSTS = null;
  function paintScope() {
    $$("#as-scope .scope-opt").forEach(o => o.classList.toggle("on", o.dataset.scope === asScope));
    $("#as-inst-wrap").style.display = asScope === "institution" ? "" : "none";
  }
  $$("#as-scope .scope-opt").forEach(o => o.onclick = async () => {
    asScope = o.dataset.scope;
    paintScope();
    if (asScope === "institution" && !AS_INSTS) {
      try {
        const d = await (await fetch("/api/institutions")).json();
        AS_INSTS = d.institutions || [];
        // 121 licensed institutions: group the chooser by lender type
        const groups = {};
        for (const i of AS_INSTS) (groups[i.lender_type] = groups[i.lender_type] || []).push(i);
        const typeLabel = (x) => (t("lt." + x) === "lt." + x ? x.replace(/_/g, " ") : t("lt." + x));
        $("#as-inst").innerHTML = `<option value="">${esc(t("assess.inst"))}…</option>` +
          Object.keys(groups).map(ty => `<optgroup label="${esc(typeLabel(ty))}">` +
            groups[ty].map(i => `<option value="${i.id}">${esc(i.name)}</option>`).join("") + `</optgroup>`).join("");
      } catch (e) { toast(errText(e), "err"); }
    }
  });
  function asStatusBadge(st) {
    const cls = st === "decision_ready" ? "green" : st === "under_review" ? "gold" : "slate";
    const key = "assess.status." + st;
    const lab = t(key) === key ? st : t(key);
    return `<span class="badge ${cls}">${esc(lab)}</span>`;
  }
  function renderAssessments(list) {
    const el = $("#as-list");
    if (!list || !list.length) { el.innerHTML = `<div class="small muted">${esc(t("assess.none"))}</div>`; return; }
    el.innerHTML = list.map(a => `
      <div class="acct">
        <div class="acct-top">
          <b>${esc(a.scope === "all" ? t("assess.all") : (a.institution_name || "—"))}</b>
          ${asStatusBadge(a.status)}
          ${a.business_id ? `<span class="badge gold">${esc(t("assess.to.biz"))}</span>` : ""}
          <span class="spacer"></span><span class="tiny dim">${esc(fmtDT(a.created_at))}</span>
        </div>
        <div class="meta">
          <span><i>${esc(t("assess.purpose"))}</i><b>${esc(t("assess.p." + ({loan_application: "loan", prequal: "prequal", review: "review", other: "other"}[a.purpose] || "other")))}</b></span>
          <span><i>REF</i><b class="mono">${esc(a.decision_ref || "—")}</b></span>
          ${a.note ? `<span><i>${esc(t("assess.note"))}</i><b>${esc(a.note)}</b></span>` : ""}
        </div>
      </div>`).join("");
  }
  async function loadAssessments() {
    try {
      const d = await api("/api/borrower/assessments");
      renderAssessments(d.assessments || []);
    } catch (e) { $("#as-list").innerHTML = `<div class="small muted">${esc(errText(e))}</div>`; }
  }
  loadAssessments();
  $("#as-go").onclick = async () => {
    const out = $("#as-out");
    out.innerHTML = "";
    if (!asScope) { out.innerHTML = `<div class="errbox small">${esc(t("assess.err.pick"))}</div>`; return; }
    const instId = asScope === "institution" ? Number($("#as-inst").value || 0) : null;
    if (asScope === "institution" && !instId) { out.innerHTML = `<div class="errbox small">${esc(t("assess.err.inst"))}</div>`; return; }
    const body = {
      scope: asScope, institution_id: instId, purpose: $("#as-purpose").value,
      note: $("#as-note").value.trim(), business_id: $("#as-file").value ? Number($("#as-file").value) : null,
    };
    try {
      const r = await api("/api/borrower/assessments", { method: "POST", body });
      const to = r.assessment.scope === "all" ? t("assess.all") : r.assessment.institution_name;
      out.innerHTML = `<div class="okbox small">${esc(tx("assess.ok", { to }))} · <span class="mono">${esc(r.assessment.decision_ref)}</span></div>`;
      $("#as-note").value = "";
      loadAssessments();
    } catch (e) {
      out.innerHTML = `<div class="errbox small">${esc(e.code === "consent_required" ? t("assess.err.consent") : errText(e))}</div>`;
    }
  };

  /* ---------- reminders (prefs, upcoming due dates, simulated SMS inbox) ---------- */
  function dueLine(u) {
    const d = u.days_until;
    let cls = "due-chip", txt;
    if (u.overdue || d < 0) { cls += " over"; txt = t("rem.due.over"); }
    else if (d === 0) { cls += " soon"; txt = t("rem.due.today"); }
    else if (d <= 3) { cls += " soon"; txt = tx("rem.due.in", { n: d }); }
    else txt = tx("rem.nextdue", { date: fmtDate(u.next_due_ts) });
    return `<div class="acct">
      <div class="acct-top"><b>${esc(u.lender_name)}</b>${u.business_name ? `<span class="badge gold">${esc(u.business_name)}</span>` : ""}<span class="spacer"></span><span class="${cls}">${esc(txt)}</span></div>
      <div class="meta"><span><i>${esc(t("dash.acct.monthly"))}</i><b class="num">${fmtETB(u.installment)}</b></span><span><i>${esc(t("rpt.next_due"))}</i><b class="num">${esc(fmtDate(u.next_due_ts))}</b></span></div>
    </div>`;
  }
  function smsLine(m) {
    const kk = "rem.kind." + m.kind;
    const lab = t(kk) === kk ? m.kind : t(kk);
    return `<div class="sms-item">
      <div class="sms-meta"><span class="sms-ic">${IC.sms(13)}</span><b class="small">${esc(lab)}</b><span class="spacer"></span><span class="tiny dim">${esc(fmtDT(m.created_at))}</span></div>
      <div class="sms-body">${esc(m.body)}</div>
      <div class="tiny muted" style="margin-top:4px">${esc(m.phone_masked || "")} · ${esc(m.status)}</div>
    </div>`;
  }
  async function loadReminders() {
    try {
      const d = await api("/api/borrower/reminders");
      const p = d.prefs;
      $("#rm-enabled").checked = !!p.enabled;
      $("#rm-days").value = p.days_before;
      $("#rm-lang").value = p.lang || "en";
      const up = d.upcoming || [];
      $("#rm-upcoming").innerHTML = up.length ? up.slice(0, 4).map(dueLine).join("") : `<div class="small muted">${esc(t("rem.none"))}</div>`;
      const ms = d.messages || [];
      $("#rm-inbox").innerHTML = ms.length ? ms.slice(0, 8).map(smsLine).join("") : `<div class="small muted">${esc(t("rem.inbox.none"))}</div>`;
    } catch (e) { /* keep card usable even if the call fails */ }
  }
  loadReminders();
  $("#rm-save").onclick = async () => {
    try {
      await api("/api/borrower/reminders/prefs", { method: "POST", body: {
        enabled: $("#rm-enabled").checked, days_before: Number($("#rm-days").value) || 5, lang: $("#rm-lang").value } });
      toast(t("rem.saved"), "ok");
      loadReminders();
    } catch (e) { toast(errText(e), "err"); }
  };
  $("#rm-test").onclick = async () => {
    try {
      const r = await api("/api/borrower/reminders/test", { method: "POST", body: {} });
      toast(t("rem.test.ok"), "ok");
      loadReminders();
    } catch (e) { toast(errText(e), "err"); }
  };

  /* ---------- collateral-free loan insurance: quotes from ALL NBE-licensed insurers ---------- */
  let INS = null;            // last /api/borrower/insurance payload
  let INS_SCOPE = "all";     // 'all' | 'insurer'
  function insQuoteCard(q, total) {
    const best = q.rank === 1;
    return `<div class="acct" style="${best ? "border-color:rgba(31,174,87,.65); background:rgba(31,174,87,.07)" : ""}">
      <div class="acct-top">
        <b>${esc(q.insurer)}</b>
        ${best ? `<span class="badge green">${esc(t("ins.cheapest"))}</span>` : `<span class="badge slate">${esc(tx("ins.rank", { n: q.rank }))}</span>`}
        <span class="spacer"></span>
        <span class="rate num">${fmtETB(q.premium)}</span>
      </div>
      <div class="small muted">${esc(tx("ins.rate", { r: q.rate_pct }))} · ${esc(tx("ins.permonth", { amt: fmtETB(q.monthly) }))}</div>
      <div class="row between" style="margin-top:8px">
        <span class="tiny muted">${esc(t("ins.premium"))}</span>
        <button class="btn small ghost" data-ins-share="${q.insurer_id}" data-ins-name="${esc(q.insurer)}">${esc(t("ins.share_one"))}</button>
      </div>
    </div>`;
  }
  function insHistoryCard(r) {
    const to = r.scope === "all" ? tx("ins.share_all", { n: INS ? INS.insurers_total : "" }) : (r.insurer_name || "—");
    return `<div class="acct">
      <div class="acct-top">
        <b>${r.scope === "all" ? esc(t("ins.all_insurers")) : esc(r.insurer_name || "—")}</b>
        <span class="badge ${r.status === "shared" ? "green" : "slate"}">${esc(t("ins.status." + r.status) === "ins.status." + r.status ? r.status : t("ins.status." + r.status))}</span>
        ${r.business_id ? `<span class="badge gold">${esc(t("assess.to.biz"))}</span>` : ""}
        <span class="spacer"></span><span class="tiny dim">${esc(fmtDT(r.created_at))}</span>
      </div>
      <div class="meta">
        <span><i>${esc(t("ins.ref"))}</i><b class="mono">${esc(r.ref || "—")}</b></span>
        <span><i>${esc(t("ins.amount"))}</i><b class="num">${fmtETB(r.loan_amount)}</b></span>
        <span><i>${esc(t("ins.term"))}</i><b class="num">${r.term_months}</b></span>
        <span><i>${esc(t("ins.premium"))}</i><b class="num">${fmtETB(r.premium_quoted)}</b></span>
      </div>
      <div class="tiny muted" style="margin-top:4px">${esc(to)}</div>
    </div>`;
  }
  function paintIns() {
    if (!INS) return;
    const subEl = $("#ins-sub"), qEl = $("#ins-quotes"), lEl = $("#ins-list");
    if (!subEl || !qEl || !lEl) return;   // navigated away while the fetch was in flight
    subEl.textContent = tx("ins.sub", { n: INS.insurers_total });
    const sa = $("#ins-share-all"); if (sa) sa.textContent = tx("ins.share_all", { n: INS.insurers_total });
    const qs = INS.quotes || [];
    $("#ins-quotes").innerHTML = qs.length ? qs.map(q => insQuoteCard(q, INS.insurers_total)).join("") : `<div class="small muted">—</div>`;
    $$("#ins-quotes [data-ins-share]").forEach(b => b.onclick = async () => {
      const out = $("#ins-out");
      out.innerHTML = `<div class="skel" style="height:40px"></div>`;
      try {
        const r = await api("/api/borrower/insurance/request", { method: "POST", body: {
          scope: "insurer", insurer_id: Number(b.dataset.insShare),
          loan_amount: Number($("#ins-amount").value) || 0, term_months: Number($("#ins-term").value) || 24 } });
        out.innerHTML = `<div class="okbox small">${esc(tx("ins.done.one", { ref: r.request.ref, name: r.request.insurer_name }))}</div>`;
        loadInsurance();
      } catch (e) {
        out.innerHTML = `<div class="errbox small">${esc(e.code === "consent_required" ? t("ins.err.consent") : errText(e))}</div>`;
      }
    });
    const hist = INS.history || [];
    $("#ins-list").innerHTML = hist.length ? hist.map(insHistoryCard).join("") : `<div class="small muted">${esc(t("ins.none"))}</div>`;
  }
  async function loadInsurance() {
    try {
      const amtEl = $("#ins-amount"), trmEl = $("#ins-term");
      if (!amtEl || !trmEl) return;
      const amt = Number(amtEl.value) || 20000;
      const trm = Number(trmEl.value) || 24;
      INS = await api(`/api/borrower/insurance?amount=${amt}&term=${trm}`);
      paintIns();
    } catch (e) {
      const el = $("#ins-quotes"); if (el) el.innerHTML = `<div class="errbox small">${esc(errText(e))}</div>`;
    }
  }
  $("#ins-calc").onclick = loadInsurance;
  $("#ins-share-all").onclick = async () => {
    const out = $("#ins-out");
    if (!out) return;
    out.innerHTML = `<div class="skel" style="height:40px"></div>`;
    try {
      const r = await api("/api/borrower/insurance/request", { method: "POST", body: {
        scope: "all", loan_amount: Number($("#ins-amount").value) || 0, term_months: Number($("#ins-term").value) || 24 } });
      out.innerHTML = `<div class="okbox small">${esc(tx("ins.done.all", { ref: r.request.ref, n: r.request.scope === "all" ? (INS ? INS.insurers_total : "") : 1 }))}</div>`;
      loadInsurance();
    } catch (e) {
      out.innerHTML = `<div class="errbox small">${esc(e.code === "consent_required" ? t("ins.err.consent") : errText(e))}</div>`;
    }
  };
  loadInsurance();

  $("#d-offers-refresh").onclick = loadOffers;
  $("#d-export").onclick = async () => {
    try {
      const d = await api("/api/borrower/export");
      const blob = new Blob([JSON.stringify(d, null, 2)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "eskor-credit-file-export.json";
      a.click();
      toast(t("dash.export.ok"), "ok");
    } catch (e) { toast(errText(e), "err"); }
  };
  $$("[data-req]").forEach(b => b.onclick = async () => {
    try {
      const r = await api("/api/borrower/data-request", { method: "POST", body: { kind: b.dataset.req, note: "Submitted from dashboard" } });
      $("#d-req-out").innerHTML = `<div class="okbox small">${esc(tx("dash.req.received", { id: r.request_id, kind: b.dataset.req }))}</div>`;
      toast(t("dash.req.filed"), "ok");
    } catch (e) { toast(errText(e), "err"); }
  });
  $("#w-go").onclick = async () => {
    try {
      const r = await api("/api/borrower/whatif", { method: "POST", body: { extra_on_time: Number($("#w-ontime").value) || 0, new_installment: Number($("#w-inst").value) || 0 } });
      const up = r.delta > 0, flat = r.delta === 0;
      $("#w-out").innerHTML = `<div class="${up ? "okbox" : flat ? "banner" : "errbox"} small">${esc(tx("dash.whatif.out", { a: r.current, b: r.simulated, d: (r.delta >= 0 ? "+" : "") + r.delta }))}</div>`;
    } catch (e) { toast(errText(e), "err"); }
  };

  (async function scoreLoop() {
    while (window.__alive === alive && RENDER_AC && !RENDER_AC.signal.aborted) {
      try {
        const s = await api("/api/borrower/score/live");
        if (window.__alive !== alive) break;
        if (s.score !== lastScore) {
          const diff = s.score - lastScore;
          toast(tx(diff > 0 ? "toast.score.up" : "toast.score.down", { d: Math.abs(diff), n: s.score, band: bandLabel(s.band) }), diff > 0 ? "ok" : "err");
          lastScore = s.score;
        }
        renderScore(s);
      } catch (e) { if (e && e.aborted) break; await new Promise(r => setTimeout(r, 2500)); }
    }
  })();
  const iv = setInterval(async () => {
    if (window.__alive !== alive) { clearInterval(iv); return; }
    try {
      const s = await api("/api/borrower/summary");
      if (window.__alive !== alive) return;
      renderAccounts(s.accounts);
      renderFeed(s.events);
      renderBiz(s.businesses);
      $("#d-updated").textContent = t("dash.upd") + " " + new Date().toLocaleTimeString("en-GB");
    } catch (e) {}
  }, 3000);
  TIMERS.push(iv);
});

/* ============================== BUSINESS REGISTRATION ============================== */
route("business", async (rest) => {
  const seg = (rest || "").split("/");
  if (seg[0] && seg[0] !== "new") { await businessDashboard(Number(seg[0])); return; }

  if (!Store.token) {
    shell("register", `
    <div class="wrap" style="max-width:560px; padding-top:44px">
      <div class="card center">
        <div style="font-size:34px; margin-bottom:8px">${IC.biz(34)}</div>
        <h3>${esc(t("biz.reg.title"))}</h3>
        <p class="sub">${esc(t("biz.reg.login"))}</p>
        <a href="#/login" class="btn">${esc(t("nav.login"))}</a>
        <a href="#/register" class="btn ghost" style="margin-left:8px">${esc(t("nav.register"))}</a>
      </div>
    </div>`);
    return;
  }
  let me = null;
  try { me = await api("/api/borrower/score"); }
  catch (e) { if (e && e.aborted) return; location.hash = "#/login"; return; }
  let ownerName = Store.name || "";
  try { const s = await api("/api/borrower/summary"); ownerName = s.borrower.full_name; } catch (e) {}

  shell("dashboard", `
  <div class="wrap" style="max-width:680px; padding-top:30px">
    <a href="#/dashboard" class="small muted">← ${esc(t("biz.dash.back"))}</a>
    <h1 style="font-size:28px; letter-spacing:-.02em; margin:10px 0 6px">${esc(t("biz.reg.title"))}</h1>
    <p class="muted" style="margin:0 0 20px; font-size:14px">${esc(t("biz.reg.sub"))}</p>
    <div class="card">
      <div class="row" style="gap:10px; margin-bottom:14px; padding:10px 12px; border:1px solid rgba(31,174,87,.35); border-radius:12px; background:rgba(31,174,87,.07)">
        <span class="badge green">${IC.shield(12)} Fayda ✓</span>
        <div><b class="small">${esc(ownerName)}</b><div class="tiny muted">${esc(t("biz.reg.owner"))}</div></div>
      </div>
      <div class="grid g2">
        <div class="field"><label for="b-name">${esc(t("biz.name"))}</label><input class="input" id="b-name" placeholder="Abebe Trading PLC" /></div>
        <div class="field"><label for="b-tin">${esc(t("biz.tin"))}</label><input class="input mono" id="b-tin" inputmode="numeric" maxlength="10" placeholder="0012345678" /><div class="hint">${esc(t("biz.tin.hint"))}</div></div>
      </div>
      <div class="grid g2">
        <div class="field"><label for="b-lic">${esc(t("biz.license"))}</label><input class="input mono" id="b-lic" placeholder="AA/TR/2024/0001" /></div>
        <div class="field"><label for="b-sector">${esc(t("biz.sector"))}</label><select class="select" id="b-sector">${SECTORS.map(s => `<option value="${s}">${esc(t("sector." + s))}</option>`).join("")}</select></div>
      </div>
      <div class="grid g3">
        <div class="field"><label for="b-est">${esc(t("biz.est"))}</label><input class="input" id="b-est" type="number" min="1950" max="2026" value="2020" /></div>
        <div class="field"><label for="b-rev">${esc(t("biz.rev"))}</label><input class="input" id="b-rev" type="number" min="1000" step="1000" value="80000" /></div>
        <div class="field"><label for="b-emp">${esc(t("biz.emp"))}</label><input class="input" id="b-emp" type="number" min="1" max="2000" value="3" /></div>
      </div>
      <div class="grid g2">
        <div class="field"><label for="b-city">${esc(t("biz.city"))}</label><input class="input" id="b-city" placeholder="Bole" /></div>
        <div class="field"><label for="b-region">${esc(t("biz.region"))}</label><select class="select" id="b-region">${REGIONS.map(r => `<option>${r}</option>`).join("")}</select></div>
      </div>
      <label class="check req" style="margin-top:4px"><input type="checkbox" id="b-consent"/><div><span>${esc(t("biz.reg.consent"))}</span></div></label>
      <div class="banner" style="margin-top:8px">${esc(t("biz.reg.note"))}</div>
      <div class="err" id="b-err" style="margin-top:10px"></div>
      <button class="btn block" id="b-go" style="margin-top:14px">${IC.biz(14)} ${esc(t("biz.reg.create"))}</button>
    </div>
  </div>`);

  $("#b-go").onclick = async () => {
    const err = $("#b-err"); err.textContent = "";
    const body = {
      business_name: $("#b-name").value.trim(), tin: $("#b-tin").value.replace(/\D/g, ""),
      license_no: $("#b-lic").value.trim(), sector: $("#b-sector").value,
      established_year: Number($("#b-est").value), monthly_revenue: Number($("#b-rev").value),
      employees: Number($("#b-emp").value), city: $("#b-city").value.trim(), region: $("#b-region").value,
      consent_owner: $("#b-consent").checked,
    };
    if (!body.consent_owner) { err.textContent = t("biz.reg.err.consent"); return; }
    const btn = $("#b-go"); btn.disabled = true; btn.innerHTML = `<span class="spin"></span> …`;
    try {
      const r = await api("/api/borrower/businesses", { method: "POST", body });
      toast(t("biz.reg.ok"), "ok");
      location.hash = "#/business/" + r.business.id;
    } catch (e) {
      btn.disabled = false; btn.innerHTML = `${IC.biz(14)} ${esc(t("biz.reg.create"))}`;
      err.textContent = errText(e);
    }
  };
});

/* ============================== BUSINESS DASHBOARD ============================== */
async function businessDashboard(bizId) {
  if (!Store.token) { location.hash = "#/login"; return; }
  let summary;
  try { summary = await api(`/api/business/${bizId}/summary`); }
  catch (e) { if (e && e.aborted) return; toast(errText(e), "err"); location.hash = "#/dashboard"; return; }

  const alive = window.__alive;
  let lastScore = null;
  let lastEventKey = "";
  const biz = summary.business;

  shell("dashboard", `
  <div class="wrap" style="padding-top:22px">
    <a href="#/dashboard" class="small muted">← ${esc(t("biz.dash.back"))}</a>
    <div class="row between wrap" style="margin:12px 0 18px; gap:10px">
      <div class="row" style="gap:14px">
        <div class="logo-ic lg" id="b-logo">${IC.biz(22)}</div>
        <div>
          <div class="small muted">${esc(t("biz.dash.sector"))}: ${esc(t("sector." + biz.sector))} · ${esc(biz.city)}, ${esc(biz.region)}</div>
          <h1 style="font-size:26px; letter-spacing:-.02em; margin:0">${esc(biz.name)}</h1>
          <div class="small muted">${esc(t("biz.dash.owner"))}: ${esc(biz.owner_name)} · ${esc(t("biz.dash.tin"))} ${esc(biz.tin_masked)} · ${esc(t("biz.dash.license"))} ${esc(biz.license_no)}</div>
        </div>
      </div>
      <div class="row wrap" style="gap:8px">
        <button class="btn small gold" id="b-print" title="${esc(t("print.hint"))}">${IC.printer(13)} ${esc(t("print.pdf"))}</button>
        <label class="btn small ghost" for="b-logo-file" style="cursor:pointer">${esc(t("photo.upload.logo"))}</label>
        <input type="file" id="b-logo-file" accept="image/jpeg,image/png,image/webp" style="display:none"/>
        <span class="badge slate" id="b-updated">${esc(t("dash.updated"))}</span>
        <span class="row badge green" style="gap:6px"><span class="live-dot"></span> ${esc(t("dash.live"))}</span>
      </div>
    </div>

    <div class="grid dash-grid">
      <div class="stack">
        <div class="card center">
          <div class="gauge-wrap" id="b-gauge"></div>
          <div class="row" style="justify-content:center; gap:8px; margin-top:8px" id="b-band"></div>
          <div id="b-offer" style="margin-top:14px"></div>
          <div class="small muted" style="margin-top:10px" id="b-thin-note"></div>
        </div>
        <div class="card">
          <h3>${esc(t("biz.dash.whatif"))}</h3>
          <div class="grid g2" style="margin-top:8px">
            <div class="kv" style="display:block"><span>${esc(t("biz.dash.revenue"))}</span><b class="num" style="display:block">${fmtETB(biz.monthly_revenue)}</b></div>
            <div class="kv" style="display:block"><span>${esc(t("biz.dash.employees"))}</span><b class="num" style="display:block">${biz.employees}</b></div>
            <div class="kv" style="display:block"><span>${esc(t("biz.dash.years"))}</span><b class="num" style="display:block">${summary.score.years_in_business}</b></div>
            <div class="kv" style="display:block"><span>${esc(t("biz.dash.sector"))}</span><b style="display:block">${esc(t("sector." + biz.sector))}</b></div>
          </div>
        </div>
        <div class="card">
          <h3>${esc(t("dash.history"))}</h3>
          <p class="sub">${esc(t("dash.history.sub"))}</p>
          <div id="b-history"></div>
        </div>
      </div>

      <div class="stack">
        <div class="card">
          <h3>${esc(t("dash.factors"))}</h3>
          <p class="sub">${esc(t("dash.factors.sub"))}</p>
          <div id="b-factors"></div>
        </div>
        <div class="card">
          <div class="row between" style="margin-bottom:4px"><div><h3>${esc(t("dash.accounts"))}</h3><p class="sub" style="margin:0">${esc(t("dash.accounts.sub"))}</p></div><span class="badge blue" id="b-acct-count"></span></div>
          <div class="stack" style="gap:10px; margin-top:12px" id="b-accounts"></div>
        </div>
        <div class="card">
          <div class="row between" style="margin-bottom:4px"><div><h3>${esc(t("dash.feed"))}</h3><p class="sub" style="margin:0">${esc(t("dash.feed.sub"))}</p></div><span class="live-dot"></span></div>
          <div class="feed" id="b-feed"></div>
        </div>
      </div>
    </div>

    <div class="card" style="margin-top:18px">
      <div class="row between"><div><h3>${esc(t("dash.offers"))}</h3><p class="sub" style="margin:0">${esc(t("biz.offers.sub"))}</p></div><button class="btn small ghost" id="b-offers-refresh">${esc(t("dash.offers.refresh"))}</button></div>
      <div class="stack" style="gap:10px; margin-top:12px" id="b-offers"><div class="skel" style="height:70px"></div></div>
    </div>

    <div class="card" id="bins-card" style="margin-top:18px">
      <h3>${esc(t("ins.title"))}</h3>
      <p class="sub" id="bins-sub"></p>
      <div class="grid g3" style="align-items:end">
        <div class="field"><label for="bins-amount">${esc(t("ins.amount"))}</label><input class="input" id="bins-amount" type="number" min="1000" max="20000000" step="500" value="100000"/></div>
        <div class="field"><label for="bins-term">${esc(t("ins.term"))}</label><select class="select" id="bins-term"><option value="6">6</option><option value="12">12</option><option value="18">18</option><option value="24" selected>24</option><option value="36">36</option><option value="48">48</option><option value="60">60</option></select></div>
        <div class="field ins-calc-field"><label>&nbsp;</label><button class="btn block" id="bins-calc">${esc(t("ins.calc"))}</button></div>
      </div>
      <button class="btn block" id="bins-share-all">${esc(t("ins.share_all"))}</button>
      <div class="stack" style="gap:10px; margin-top:12px" id="bins-quotes"><div class="skel" style="height:70px"></div></div>
      <div id="bins-out" style="margin-top:10px"></div>
      <div class="banner" style="margin-top:10px">${esc(t("ins.note"))}</div>
    </div>
  </div>`);

  function renderScore(s) {
    const sc = s.score, band = s.band;
    $("#b-gauge").innerHTML = `<div class="gauge-num score-flash num" style="color:${band.color}">${sc}</div>` + gaugeSVG(sc, band.color);
    $("#b-band").innerHTML = `<span class="badge" style="color:${band.color}; border-color:${band.color}66; background:${band.color}14">${esc(bandLabel(band))}</span><span class="small muted">${esc(t("dash.of100"))}</span>`;
    const o = s.offer;
    $("#b-offer").innerHTML = o.eligible
      ? `<div class="okbox"><b>${esc(offerLabel(o))}</b> — ${esc(t("dash.offers.upto").replace("{amt}", fmtETB(o.max_amount)))}<div class="tiny" style="margin-top:4px; opacity:.85">${esc(offerNote(o))}</div></div>`
      : `<div class="errbox"><b>${esc(offerLabel(o))}</b><div class="tiny" style="margin-top:4px">${esc(offerNote(o))}</div></div>`;
    $("#b-thin-note").textContent = s.thin_file ? t("biz.dash.thin") : "";
    $("#b-factors").innerHTML = factorBarsHTML(s.factors, "bf");
    $("#b-updated").textContent = t("dash.upd") + " " + s.updated_second;
    $("#b-history").innerHTML = historySVG(s.history || []);
  }
  function renderAccounts(accounts) {
    $("#b-acct-count").textContent = tx("dash.accounts.n", { n: accounts.length });
    $("#b-accounts").innerHTML = accountsHTML(accounts, t("biz.dash.accounts.none"));
  }
  function renderFeed(events) {
    const key = events.length ? events[0].ts + ":" + events[0].account_id + ":" + events[0].kind : "";
    const fresh = key !== lastEventKey; lastEventKey = key;
    $("#b-feed").innerHTML = feedHTML(events, t("biz.dash.feed.none"), fresh);
  }
  async function loadOffers() {
    try {
      const d = await api(`/api/business/${bizId}/offers`);
      $("#b-offers").innerHTML = (d.offers_total > d.offers.length
        ? `<div class="tiny muted">${esc(tx("offers.top", { n: d.offers.length, m: d.offers_total }))}</div>` : "") + offersHTML(d.offers, null);
    } catch (e) { $("#b-offers").innerHTML = `<div class="errbox">${esc(errText(e))}</div>`; }
  }

  renderScore(summary.score);
  renderAccounts(summary.accounts);
  renderFeed(summary.events);
  lastScore = summary.score.score;
  loadOffers();
  $("#b-offers-refresh").onclick = loadOffers;

  /* ---------- business collateral-free insurance: quotes from all 18 NBE-licensed insurers ---------- */
  let BINS = null;
  function binsPaint() {
    if (!BINS) return;
    const subEl = $("#bins-sub"), qEl = $("#bins-quotes");
    if (!subEl || !qEl) return;   // navigated away
    subEl.textContent = tx("ins.sub", { n: BINS.insurers_total });
    const sa = $("#bins-share-all"); if (sa) sa.textContent = tx("ins.share_all", { n: BINS.insurers_total });
    const qs = BINS.quotes || [];
    $("#bins-quotes").innerHTML = qs.length ? qs.map(q => {
      const best = q.rank === 1;
      return `<div class="acct" style="${best ? "border-color:rgba(31,174,87,.65); background:rgba(31,174,87,.07)" : ""}">
        <div class="acct-top">
          <b>${esc(q.insurer)}</b>
          ${best ? `<span class="badge green">${esc(t("ins.cheapest"))}</span>` : `<span class="badge slate">${esc(tx("ins.rank", { n: q.rank }))}</span>`}
          <span class="spacer"></span><span class="rate num">${fmtETB(q.premium)}</span>
        </div>
        <div class="small muted">${esc(tx("ins.rate", { r: q.rate_pct }))} · ${esc(tx("ins.permonth", { amt: fmtETB(q.monthly) }))}</div>
        <div class="row between" style="margin-top:8px">
          <span class="tiny muted">${esc(t("ins.premium"))}</span>
          <button class="btn small ghost" data-bins-share="${q.insurer_id}">${esc(t("ins.share_one"))}</button>
        </div>
      </div>`;
    }).join("") : `<div class="small muted">—</div>`;
    $$("#bins-quotes [data-bins-share]").forEach(b => b.onclick = async () => {
      const out = $("#bins-out");
      out.innerHTML = `<div class="skel" style="height:40px"></div>`;
      try {
        const r = await api("/api/borrower/insurance/request", { method: "POST", body: {
          scope: "insurer", insurer_id: Number(b.dataset.binsShare), business_id: bizId,
          loan_amount: Number($("#bins-amount").value) || 0, term_months: Number($("#bins-term").value) || 24 } });
        out.innerHTML = `<div class="okbox small">${esc(tx("ins.done.one", { ref: r.request.ref, name: r.request.insurer_name }))}</div>`;
      } catch (e) {
        out.innerHTML = `<div class="errbox small">${esc(e.code === "consent_required" ? t("ins.err.consent") : errText(e))}</div>`;
      }
    });
  }
  async function loadBizInsurance() {
    try {
      const amtEl = $("#bins-amount"), trmEl = $("#bins-term");
      if (!amtEl || !trmEl) return;
      const amt = Number(amtEl.value) || 100000;
      const trm = Number(trmEl.value) || 24;
      BINS = await api(`/api/borrower/insurance?amount=${amt}&term=${trm}&business_id=${bizId}`);
      binsPaint();
    } catch (e) { const el = $("#bins-quotes"); if (el) el.innerHTML = `<div class="errbox small">${esc(errText(e))}</div>`; }
  }
  $("#bins-calc").onclick = loadBizInsurance;
  $("#bins-share-all").onclick = async () => {
    const out = $("#bins-out");
    if (!out) return;
    out.innerHTML = `<div class="skel" style="height:40px"></div>`;
    try {
      const r = await api("/api/borrower/insurance/request", { method: "POST", body: {
        scope: "all", business_id: bizId,
        loan_amount: Number($("#bins-amount").value) || 0, term_months: Number($("#bins-term").value) || 24 } });
      out.innerHTML = `<div class="okbox small">${esc(tx("ins.done.all", { ref: r.request.ref, n: BINS ? BINS.insurers_total : "" }))}</div>`;
    } catch (e) {
      out.innerHTML = `<div class="errbox small">${esc(e.code === "consent_required" ? t("ins.err.consent") : errText(e))}</div>`;
    }
  };
  loadBizInsurance();

  /* ---------- business logo (uploaded by the owner; printed on the PDF report) ---------- */
  const bizLogoFallback = IC.biz(22);
  function reloadLogo(hasPhoto) {
    loadPhotoInto($("#b-logo"), "business", bizId, bizLogoFallback, hasPhoto);
  }
  reloadLogo(!!(summary.photo && summary.photo.present));
  $("#b-logo-file").onchange = async (ev) => {
    const f = ev.target.files && ev.target.files[0];
    ev.target.value = "";
    if (!f) return;
    if (f.size > 1000000) { toast(t("photo.err.big"), "err"); return; }
    try {
      const b64 = await new Promise((res, rej) => {
        const rd = new FileReader();
        rd.onload = () => res(String(rd.result).split(",")[1] || "");
        rd.onerror = () => rej(new Error("read failed"));
        rd.readAsDataURL(f);
      });
      await api(`/api/business/${bizId}/photo`, { method: "POST", body: { image_base64: b64, mime: f.type || "image/png" } });
      revokePhoto("business:" + bizId);
      reloadLogo();
      toast(t("photo.up.ok"), "ok");
    } catch (e) { toast(errText(e), "err"); }
  };
  $("#b-print").onclick = async () => {
    const btn = $("#b-print");
    btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${esc(t("print.gen"))}`;
    try {
      const blob = await apiBlob(`/api/business/${bizId}/report.pdf?lang=${encodeURIComponent(getLang())}`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = "eskor-business-report.pdf"; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 8000);
      toast(t("print.done"), "ok");
    } catch (e) { toast(errText(e) || t("print.err"), "err"); }
    btn.disabled = false; btn.innerHTML = `${IC.printer(13)} ${esc(t("print.pdf"))}`;
  };

  (async function scoreLoop() {
    while (window.__alive === alive && RENDER_AC && !RENDER_AC.signal.aborted) {
      try {
        const s = await api(`/api/business/${bizId}/score/live`);
        if (window.__alive !== alive) break;
        if (s.score !== lastScore) {
          const diff = s.score - lastScore;
          toast(tx(diff > 0 ? "toast.score.up" : "toast.score.down", { d: Math.abs(diff), n: s.score, band: bandLabel(s.band) }), diff > 0 ? "ok" : "err");
          lastScore = s.score;
        }
        renderScore(s);
      } catch (e) { if (e && e.aborted) break; await new Promise(r => setTimeout(r, 2500)); }
    }
  })();
  const iv = setInterval(async () => {
    if (window.__alive !== alive) { clearInterval(iv); return; }
    try {
      const s = await api(`/api/business/${bizId}/summary`);
      if (window.__alive !== alive) return;
      renderAccounts(s.accounts);
      renderFeed(s.events);
      $("#b-updated").textContent = t("dash.upd") + " " + new Date().toLocaleTimeString("en-GB");
    } catch (e) {}
  }, 3000);
  TIMERS.push(iv);
}

/* ============================== INSTITUTIONS ============================== */
route("institutions", async () => {
  const alive = window.__alive;
  shell("institutions", `
  <div class="wrap" style="padding-top:30px">
    <h1 style="font-size:28px; letter-spacing:-.02em; margin:0 0 6px">${esc(t("inst.title"))}</h1>
    <p class="muted" style="max-width:70ch; margin:0 0 22px; font-size:14.5px">${esc(t("inst.sub"))}</p>
    <div class="tabs" id="inst-tabs">
      <button data-tab="demo" class="on">${esc(t("inst.tab.demo"))}</button>
      <button data-tab="api">${esc(t("inst.tab.api"))}</button>
      <button data-tab="security">${esc(t("inst.tab.security"))}</button>
    </div>
    <div id="inst-body"></div>
  </div>`);

  $("#inst-tabs").onclick = (ev) => {
    const b = ev.target.closest("button[data-tab]"); if (!b) return;
    $$("#inst-tabs button").forEach(x => x.classList.toggle("on", x === b));
    drawTab(b.dataset.tab);
  };

  async function drawTab(tab) {
    const body = $("#inst-body");
    if (!body || window.__alive !== alive) return;   // navigated away
    if (tab === "api") {
      body.innerHTML = `
      <div class="grid g2">
        <div class="card"><h3>Report an account opened</h3><p class="sub">Institution → bureau. Add <span class="mono">"tin"</span> (10 digits) for business accounts. Score recalculates instantly.</p>
        <pre class="mono small" style="overflow:auto; background:rgba(4,16,10,.55); border:1px solid var(--line); border-radius:10px; padding:12px">POST /api/ingest/account
X-API-Key: esk_live_…
Content-Type: application/json

{
  "fayda_fin": "352100123456",
  "product": "personal_loan",
  "principal": 30000,
  "term_months": 18,
  "installment": 2200,
  "utilization": 0.9
}</pre></div>
        <div class="card"><h3>Report a payment signal</h3><p class="sub">on_time or late (dpd 30/60/90). Consumed by the scoring engine within the same second. Routes to the business score if the account is a business account.</p>
        <pre class="mono small" style="overflow:auto; background:rgba(4,16,10,.55); border:1px solid var(--line); border-radius:10px; padding:12px">POST /api/ingest/payment
X-API-Key: esk_live_…
Content-Type: application/json

{
  "fayda_fin": "352100123456",
  "account_id": 7,
  "kind": "late",
  "amount": 2200,
  "dpd": 30
}</pre></div>
        <div class="card"><h3>Pull a borrower report</h3><p class="sub">Requires borrower consent (data_share). Masked identity + score + factors; never the FIN or phone.</p>
        <pre class="mono small" style="overflow:auto; background:rgba(4,16,10,.55); border:1px solid var(--line); border-radius:10px; padding:12px">GET /api/institution/borrower/{id}
X-API-Key: esk_live_…</pre></div>
        <div class="card"><h3>Pull a business report</h3><p class="sub">Consent-gated by the owner. Returns the business score + factors; TIN masked.</p>
        <pre class="mono small" style="overflow:auto; background:rgba(4,16,10,.55); border:1px solid var(--line); border-radius:10px; padding:12px">GET /api/institution/business/{id}
X-API-Key: esk_live_…</pre></div>
      </div>`;
      return;
    }
    if (tab === "security") {
      body.innerHTML = `
      <div class="grid g2">
        <div class="card"><h3>${IC.lock(14)} ${esc(t("inst.sec.tw"))}</h3><div class="stack" style="gap:9px; margin-top:10px">
          <div class="kv"><span>Whole database at rest</span><b>SQLCipher 4 · AES-256 page encryption</b></div>
          <div class="kv"><span>Personal fields (FIN, phone, name, DOB, TIN, licence, photos, SMS, notes)</span><b>AES-256-GCM sealed envelopes, context-bound AAD</b></div>
          <div class="kv"><span>Key management</span><b>Envelope DEKs · HKDF-SHA256 · rotatable</b></div>
          <div class="kv"><span>Institution API keys</span><b>HMAC-SHA256 hash only (demo keys sealed)</b></div>
          <div class="kv"><span>Borrower PIN</span><b>Argon2id (m=64 MiB, t=3, p=4)</b></div>
          <div class="kv"><span>Session tokens</span><b>HMAC-signed · 8h TTL · revocable</b></div>
          <div class="kv"><span>Audit log</span><b>Keyed hash chain + Ed25519 seals (tamper-evident)</b></div>
          <div class="kv"><span>Rate limits</span><b>Global 600/min · inst 120/min · login 10/5min</b></div>
          <div class="kv"><span>CSRF</span><b>JSON-only state-changing calls</b></div>
          <div class="kv"><span>Headers</span><b>CSP, nosniff, frame-deny, no-referrer</b></div>
          <div class="kv"><span>Input validation</span><b>Server-side, every field, every route</b></div>
        </div></div>
        <div class="card"><h3>${esc(t("inst.sec.tn"))}</h3><p class="sub">No prototype is "unpenetrable" — this is the honest production list (INSA 1426/2026 · NBE 2023 directive).</p><div class="stack" style="gap:9px; margin-top:10px">
          <div class="kv"><span>Transport</span><b>TLS 1.3 + mutual TLS for institutions (National PKI CA)</b></div>
          <div class="kv"><span>Key management</span><b>HSM / KMS (FIPS 140-3), key ceremony, split custody</b></div>
          <div class="kv"><span>Identity</span><b>NIDP Fayda eKYC API + biometric auth</b></div>
          <div class="kv"><span>Licensing</span><b>NBE credit bureau licence (CRB-01-2012) · INSA CNI registration</b></div>
          <div class="kv"><span>Access</span><b>Per-institution RBAC, privileged MFA, admin 4-eyes, WAF</b></div>
          <div class="kv"><span>Assurance</span><b>INSA-licensed cyber-audit, penetration tests, bug bounty</b></div>
          <div class="kv"><span>Resilience</span><b>DR site, tested encrypted backups, SOC monitoring</b></div>
          <div class="kv"><span>Compliance</span><b>DPIA, DPO, 48h national CERT / Authority breach reporting</b></div>
        </div></div>
      </div>
      <div class="banner" style="margin-top:14px">${esc(t("inst.sec.honest"))}</div>`;
      return;
    }

    body.innerHTML = `
    <div class="grid dash-grid">
      <div class="stack">
        <div class="card">
          <h3>${esc(t("inst.s1t"))}</h3>
          <p class="sub">${esc(t("inst.s1s"))}</p>
          <div class="pill-row" id="inst-chips"><div class="skel" style="height:32px;width:220px"></div></div>
          <div class="field" style="margin-top:12px"><label for="i-key">${esc(t("inst.key"))}</label><input class="input mono small" id="i-key" placeholder="esk_live_…" /></div>
          <div class="row" style="gap:8px"><button class="btn small" id="i-use">${esc(t("inst.usekey"))}</button><span class="small muted" id="i-who"></span></div>
        </div>
        <div class="card">
          <h3>${esc(t("inst.s2t"))}</h3>
          <p class="sub">${esc(t("inst.s2s"))}</p>
          <div class="grid g2">
            <div class="field"><label for="i-bid">${esc(t("inst.bid"))}</label><input class="input" id="i-bid" type="number" value="1" min="1"/></div>
            <div class="field"><label for="i-finsel">${esc(t("inst.pick"))}</label><select class="select" id="i-finsel"><option value="">—</option></select></div>
          </div>
          <button class="btn block" id="i-pull">${esc(t("inst.pull"))}</button>
          <div id="i-report" style="margin-top:12px"></div>
        </div>
        <div class="card">
          <h3>${esc(t("inst.s3t"))}</h3>
          <p class="sub">${esc(t("inst.s3s"))}</p>
          <div class="grid g3">
            <div class="field"><label for="p-kind">${esc(t("inst.signal"))}</label><select class="select" id="p-kind"><option value="on_time">${esc(t("inst.ontime"))}</option><option value="late">${esc(t("inst.late"))}</option></select></div>
            <div class="field"><label for="p-amount">${esc(t("inst.amount"))}</label><input class="input" id="p-amount" type="number" value="2200" min="100"/></div>
            <div class="field"><label for="p-dpd">${esc(t("inst.dpd"))}</label><select class="select" id="p-dpd"><option>30</option><option>60</option><option>90</option></select></div>
          </div>
          <div class="field"><label for="p-acct">${esc(t("inst.acctid"))}</label><input class="input" id="p-acct" type="number" value="1" min="1"/></div>
          <button class="btn ghost block" id="p-send">${esc(t("inst.send"))}</button>
          <div id="p-out" style="margin-top:10px"></div>
        </div>
      </div>
      <div class="stack">
        <div class="card">
          <div class="row between"><div><h3>${esc(t("inst.list.title"))}</h3><p class="sub" style="margin:0">${esc(t("inst.list.sub"))}</p></div><span class="badge blue" id="i-count"></span></div>
          <div class="row" style="gap:8px; margin-top:10px; flex-wrap:wrap">
            <input class="input" id="i-search" placeholder="${esc(t("reg.search"))}" style="flex:1; min-width:160px" />
            <select class="select" id="i-type" style="max-width:190px"><option value="">${esc(t("reg.all"))}</option></select>
          </div>
          <div class="tiny muted" id="i-showing" style="margin-top:6px"></div>
          <div id="i-list" style="margin-top:6px; max-height:420px; overflow:auto"></div>
          <div class="tiny muted" style="margin-top:8px">${esc(t("reg.source"))}</div>
        </div>
        <div class="card" id="i-assess-card">
          <div class="row between"><div><h3>${esc(t("assess.title"))}</h3><p class="sub" style="margin:0">${esc(t("inst.assess.sub"))}</p></div><button class="btn small ghost" id="i-assess-go">${esc(t("inst.assess.load"))}</button></div>
          <div id="i-assess" style="margin-top:10px"><div class="small muted">${esc(t("inst.assess.hint"))}</div></div>
        </div>
        <div class="card" id="i-ins-card">
          <div class="row between"><div><h3>${esc(t("ins.portal.title"))}</h3><p class="sub" style="margin:0">${esc(t("ins.portal.sub"))}</p></div><button class="btn small ghost" id="i-ins-go">${esc(t("ins.portal.load"))}</button></div>
          <div id="i-ins" style="margin-top:10px"><div class="small muted">${esc(t("ins.portal.hint"))}</div></div>
        </div>
        <div class="card">
          <h3>${esc(t("inst.reg.title"))}</h3>
          <p class="sub">${esc(t("inst.reg.sub"))}</p>
          <div class="grid g2">
            <div class="field"><label for="n-name">${esc(t("inst.reg.name"))}</label><input class="input" id="n-name" placeholder="Omo Savings &amp; Credit"/></div>
            <div class="field"><label for="n-type">${esc(t("inst.reg.type"))}</label><select class="select" id="n-type"><option value="commercial_bank">Commercial bank</option><option value="development_bank">Development bank</option><option value="private_bank">Private bank</option><option value="microfinance">Microfinance</option><option value="wallet">Wallet / mobile money</option><option value="switch">Payment switch</option><option value="gateway">Payment gateway</option><option value="capital_goods_finance">Capital-goods finance</option><option value="private_loan">Private lender</option><option value="insurer">Insurance company</option><option value="reinsurer">Re-insurance company</option></select></div>
          </div>
          <button class="btn small" id="n-go">${esc(t("inst.reg.issue"))}</button>
          <div id="n-out" style="margin-top:10px"></div>
        </div>
        <div class="card">
          <h3>${esc(t("inst.activity.title"))}</h3>
          <p class="sub">${esc(t("inst.activity.sub"))}</p>
          <div id="i-audit"><div class="skel" style="height:90px"></div></div>
        </div>
      </div>
    </div>`;

    let key = "";
    try {
      const d = await api("/api/demo/fins", { auth: false });
      const insts = d.institutions || {};
      // one featured institution per lender type (the register has 120+ entries)
      const featured = [], seenTypes = new Set();
      for (const [name, v] of Object.entries(insts)) {
        if (seenTypes.has(v.lender_type)) continue;
        seenTypes.add(v.lender_type); featured.push([name, v]);
      }
      $("#inst-chips").innerHTML = featured.map(([name, v]) =>
        `<button class="chip" data-name="${esc(name)}" title="${esc(t("lt." + v.lender_type))}"><b>${esc(name.split(" ").slice(0, 2).join(" "))}</b></button>`).join("");
      const demoMap = Object.fromEntries(Object.entries(insts).map(([n, v]) => [n, v.key]));
      $$("#inst-chips .chip").forEach(c => c.onclick = () => { $("#i-key").value = demoMap[c.dataset.name] || ""; $("#i-use").click(); });
      const b = await api("/api/demo/borrowers", { auth: false });
      $("#i-finsel").innerHTML = `<option value="">—</option>` + b.borrowers.map(x => `<option value="${x.id}">${esc(x.full_name)} · ${x.score}</option>`).join("");
      $("#i-finsel").onchange = () => { if ($("#i-finsel").value) $("#i-bid").value = $("#i-finsel").value; };
    } catch (e) {}

    let REGISTRY = [];
    function drawRegistry() {
      const q = ($("#i-search").value || "").trim().toLowerCase();
      const ty = $("#i-type").value;
      const rows = REGISTRY.filter(i => (!ty || i.lender_type === ty) && (!q || i.name.toLowerCase().includes(q)));
      $("#i-showing").textContent = tx("reg.showing", { n: rows.length, m: REGISTRY.length });
      $("#i-list").innerHTML = rows.slice(0, 200).map(i => `
        <div class="row between" style="padding:9px 0; border-bottom:1px solid var(--line)">
          <div style="min-width:0"><b class="small">${esc(i.name)}</b><div class="tiny muted">${esc(t("lt." + i.lender_type) === "lt." + i.lender_type ? i.lender_type.replace(/_/g, " ") : t("lt." + i.lender_type))}</div></div>
          <span class="badge green">${esc(t("inst.list.active"))}</span>
        </div>`).join("");
    }
    async function loadList() {
      try {
        const meta = await api("/api/meta", { auth: false });
        $("#i-count").textContent = tx("reg.total", { n: meta.demo_institutions.length });
        if (!REGISTRY.length) {
          REGISTRY = meta.demo_institutions;
          const types = [...new Set(REGISTRY.map(i => i.lender_type))];
          $("#i-type").innerHTML = `<option value="">${esc(t("reg.all"))}</option>` +
            types.map(x => `<option value="${x}">${esc(t("lt." + x) === "lt." + x ? x.replace(/_/g, " ") : t("lt." + x))}</option>`).join("");
          $("#i-search").oninput = drawRegistry;
          $("#i-type").onchange = drawRegistry;
          drawRegistry();
        }
        const a = await api("/api/audit?limit=8", { auth: false });
        $("#i-audit").innerHTML = a.entries.map(e => `
          <div class="row" style="gap:8px; padding:6px 0; border-bottom:1px solid var(--line)">
            <span class="mono tiny dim">#${e.seq}</span><span class="small" style="min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap"><b>${esc(e.actor)}</b> · ${esc(e.action)}</span>
            <span class="spacer"></span><span class="tiny dim nowrap">${timeAgo(e.ts)}</span>
          </div>`).join("");
      } catch (e) {}
    }
    loadList();
    const iv = setInterval(() => { if (window.__alive === alive) loadList(); }, 5000);
    TIMERS.push(iv);

    $("#i-ins-go").onclick = async () => {
      const out = $("#i-ins");
      const k = $("#i-key").value.trim() || key;
      if (!k) { out.innerHTML = `<div class="errbox small">${esc(t("inst.key"))}</div>`; return; }
      out.innerHTML = `<div class="skel" style="height:54px"></div>`;
      try {
        let r = await instFetch("/api/institution/insurance-requests", {}, k, false);
        if (r.status === 401) r = await instFetch("/api/institution/insurance-requests", {}, k, true);
        const d = await r.json();
        if (!r.ok) {
          out.innerHTML = `<div class="errbox small"><b>${esc(d.error || "error")}</b> — ${esc(d.error === "forbidden" ? t("ins.portal.notins") : (d.message || ""))}</div>`;
          return;
        }
        if (!d.requests.length) { out.innerHTML = `<div class="small muted">${esc(t("ins.portal.none"))}</div>`; return; }
        out.innerHTML = `<div class="okbox small" style="margin-bottom:10px">${esc(d.institution)} · ${d.count}</div>` + d.requests.map(a => `
          <div class="acct" style="margin-bottom:8px">
            <div class="acct-top">
              <b>${esc(a.scope === "all" ? t("ins.all_insurers") : (a.routed_directly ? t("ins.portal.direct") : t("ins.all_insurers")))}</b>
              <span class="badge ${a.scope === "all" ? "green" : "gold"}">${esc(a.scope === "all" ? "ALL" : "DIRECT")}</span>
              ${a.business_id ? `<span class="badge gold">${esc(t("assess.to.biz"))}</span>` : ""}
              <span class="spacer"></span><span class="tiny dim">${esc(fmtDT(a.created_at))}</span>
            </div>
            <div class="meta">
              <span><i>${esc(t("ins.ref"))}</i><b class="mono">${esc(a.ref || "—")}</b></span>
              <span><i>${esc(t("ins.amount"))}</i><b class="num">${fmtETB(a.loan_amount)}</b></span>
              <span><i>${esc(t("ins.term"))}</i><b class="num">${a.term_months}</b></span>
              <span><i>${esc(t("ins.premium"))}</i><b class="num">${fmtETB(a.premium_quoted)}</b></span>
              <span><i>Borrower</i><b>#${a.borrower_id}</b></span>
            </div>
          </div>`).join("");
      } catch (e) { out.innerHTML = `<div class="errbox small">${esc(t("toast.network"))}</div>`; }
    };

    $("#i-assess-go").onclick = async () => {
      const out = $("#i-assess");
      const k = $("#i-key").value.trim() || key;
      if (!k) { out.innerHTML = `<div class="errbox small">${esc(t("inst.key"))}</div>`; return; }
      out.innerHTML = `<div class="skel" style="height:54px"></div>`;
      try {
        let r = await instFetch("/api/institution/assessments", {}, k, false);
        if (r.status === 401) r = await instFetch("/api/institution/assessments", {}, k, true);
        const d = await r.json();
        if (!r.ok) { out.innerHTML = `<div class="errbox small"><b>${esc(d.error || "error")}</b> — ${esc(d.message || "")}</div>`; return; }
        if (!d.assessments.length) { out.innerHTML = `<div class="small muted">${esc(t("assess.none"))}</div>`; return; }
        out.innerHTML = d.assessments.map(a => `
          <div class="acct" style="margin-bottom:8px">
            <div class="acct-top">
              <b>${esc(a.scope === "all" ? t("assess.all") : (a.routed_directly ? t("assess.inst") : t("assess.all")))}</b>
              <span class="badge ${a.status === "decision_ready" ? "green" : "gold"}">${esc(t("assess.status." + a.status) === "assess.status." + a.status ? a.status : t("assess.status." + a.status))}</span>
              ${a.business_id ? `<span class="badge gold">${esc(t("assess.to.biz"))}</span>` : ""}
              <span class="spacer"></span><span class="tiny dim">${esc(fmtDT(a.created_at))}</span>
            </div>
            <div class="meta">
              <span><i>REF</i><b class="mono">${esc(a.decision_ref || "—")}</b></span>
              <span><i>${esc(t("assess.purpose"))}</i><b>${esc(a.purpose)}</b></span>
              <span><i>Borrower</i><b>#${a.borrower_id}</b></span>
            </div>
          </div>`).join("");
      } catch (e) { out.innerHTML = `<div class="errbox small">${esc(t("toast.network"))}</div>`; }
    };

    $("#i-use").onclick = async () => {
      key = $("#i-key").value.trim();
      $("#i-who").textContent = "";
      if (!key) { toast("—"); return; }
      try {
        let r = await instFetch("/api/institution/borrower/1", {}, key, false);
        if (r.status === 401) r = await instFetch("/api/institution/borrower/1", {}, key, true);
        const d = await r.json();
        if (d.error === "unauthorized") $("#i-who").innerHTML = `<span class="red">✗ ${esc(t("inst.keybad"))}</span>`;
        else { $("#i-who").innerHTML = `<span class="green">✓ ${esc(t("inst.keyok"))}</span>`; toast(t("inst.keyok"), "ok"); }
      } catch (e) { toast(t("toast.network"), "err"); }
    };

    $("#i-pull").onclick = async () => {
      const out = $("#i-report");
      if (!key) { out.innerHTML = `<div class="errbox small">${esc(t("inst.key"))}</div>`; return; }
      out.innerHTML = `<div class="skel" style="height:80px"></div>`;
      try {
        const p = `/api/institution/borrower/${encodeURIComponent($("#i-bid").value)}`;
        let r = await instFetch(p, {}, key, false);
        if (r.status === 401) r = await instFetch(p, {}, key, true);
        const d = await r.json();
        if (!r.ok) { out.innerHTML = `<div class="errbox small"><b>${esc(d.error)}</b> — ${esc(d.message)}</div>`; return; }
        out.innerHTML = `
          <div class="okbox small" style="margin-bottom:10px">${esc(tx("inst.pulled", { t: fmtDT(d.pulled_at) }))}</div>
          <div class="row" style="gap:12px; margin-bottom:10px">
            <div style="width:52px;height:52px;border-radius:13px;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:19px;background:${d.band.color}22;color:${d.band.color};border:1px solid ${d.band.color}55">${d.score}</div>
            <div><b>${esc(d.borrower.full_name)}</b> <span class="badge" style="color:${d.band.color};border-color:${d.band.color}55">${esc(bandLabel(d.band))}</span><div class="tiny muted">Fayda ${esc(d.borrower.fayda_fin_masked)} · ${esc(t("inst.masked"))}</div></div>
          </div>
          ${d.factors.map(f => `<div class="row" style="gap:8px; padding:5px 0"><span class="small" style="width:130px">${esc(factorLabel(f))}</span><div class="bar" style="flex:1"><i class="${esc(f.status)}" style="width:${Math.round(f.score01 * 100)}%"></i></div><span class="tiny muted num" style="width:44px; text-align:right">${f.points}/${f.max_points}</span></div>`).join("")}
          <div class="tiny dim" style="margin-top:8px">${esc(tx("inst.accts.n", { n: d.accounts_summary.length, m: d.accounts_summary.filter(a => a.worst_dpd > 0).length }))}</div>`;
      } catch (e) { out.innerHTML = `<div class="errbox small">${esc(t("toast.network"))}</div>`; }
    };

    $("#p-send").onclick = async () => {
      const out = $("#p-out");
      if (!key) { out.innerHTML = `<div class="errbox small">${esc(t("inst.key"))}</div>`; return; }
      try {
        const d = await api("/api/demo/fins", { auth: false });
        const fin = d.borrowers.find(b => b.id === Number($("#i-bid").value))?.fin;
        if (!fin) { out.innerHTML = `<div class="errbox small">—</div>`; return; }
        const payload = JSON.stringify({ fayda_fin: fin, account_id: Number($("#p-acct").value), kind: $("#p-kind").value, amount: Number($("#p-amount").value), dpd: Number($("#p-dpd").value) });
        const popts = { method: "POST", headers: { "Content-Type": "application/json" }, body: payload };
        let r = await instFetch("/api/ingest/payment", popts, key, false);
        if (r.status === 401) r = await instFetch("/api/ingest/payment", popts, key, true);
        const j = await r.json();
        if (!r.ok) { out.innerHTML = `<div class="errbox small"><b>${esc(j.error)}</b> — ${esc(j.message)}</div>`; return; }
        out.innerHTML = `<div class="okbox small">${esc(tx("inst.ingested", { n: j.score_now, band: bandLabel(j.band) }))}</div>`;
      } catch (e) { out.innerHTML = `<div class="errbox small">${esc(errText(e))}</div>`; }
    };

    $("#n-go").onclick = async () => {
      const out = $("#n-out");
      try {
        const r = await api("/api/institutions/register", { method: "POST", auth: false, body: { name: $("#n-name").value.trim(), lender_type: $("#n-type").value } });
        out.innerHTML = `<div class="okbox small">${esc(tx("inst.reg.issued", { name: r.institution.name }))}<div class="mono" style="word-break:break-all; margin-top:6px; user-select:all">${esc(r.api_key)}</div></div>`;
        loadList();
      } catch (e) { out.innerHTML = `<div class="errbox small">${esc(errText(e))}</div>`; }
    };
  }
  await drawTab("demo");
});

/* ============================== RAIL / DATA RIGHTS ============================== */
route("rail", async () => {
  if (!Store.token) { location.hash = "#/login"; return; }

  shell("rail", `
  <div class="wrap" style="padding-top:30px">
    <h1 style="font-size:28px; letter-spacing:-.02em; margin:0 0 6px">${esc(t("rail.title"))}</h1>
    <p class="muted" style="max-width:74ch; margin:0 0 22px; font-size:14.5px">${esc(t("rail.sub"))}</p>

    <div class="card" style="margin-bottom:18px">
      <div class="row between wrap" style="margin-bottom:6px">
        <div><h3 style="margin:0">${esc(t("rail.consent.h"))}</h3>
        <p class="sub" style="margin:2px 0 0">${esc(t("rail.consent.sub"))}</p></div>
        <a class="btn small ghost" href="/api/rail/export.json" id="r-export">${esc(t("rail.export.btn"))}</a>
      </div>
      <div style="overflow:auto" id="r-consents"><div class="skel" style="height:110px"></div></div>
    </div>

    <div class="card" style="margin-bottom:18px">
      <h3 style="margin:0 0 4px">${esc(t("rail.grant.h"))}</h3>
      <div class="grid" style="gap:12px; margin-top:10px" id="r-grant-form">
        <div class="field"><label for="r-inst">${esc(t("rail.recipient"))}</label><select class="input" id="r-inst"></select></div>
        <div class="field"><label for="r-purpose">${esc(t("rail.purpose"))}</label><select class="input" id="r-purpose"></select></div>
        <div class="field"><label for="r-window">${esc(t("rail.window"))}</label><input class="input" id="r-window" type="number" value="180" min="1" max="730"></div>
        <div class="field"><label for="r-life">${esc(t("rail.life"))}</label><input class="input" id="r-life" type="number" value="60" min="1" max="365"></div>
      </div>
      <div style="margin-top:12px"><span class="sub">${esc(t("rail.classes"))}</span>
        <div class="row wrap" style="gap:10px; margin-top:6px" id="r-classes"></div></div>
      <label class="row" style="gap:8px; margin-top:8px; align-items:flex-start">
        <input type="checkbox" id="r-ack" style="margin-top:3px">
        <span class="small">${esc(t("rail.sensitive.note"))}</span>
      </label>
      <div class="row" style="margin-top:12px"><button class="btn" id="r-grant">${esc(t("rail.grant.btn"))}</button>
        <span id="r-grant-msg" class="small"></span></div>
    </div>

    <div class="card" style="margin-bottom:18px">
      <h3 style="margin:0 0 4px">${esc(t("rail.seen.h"))}</h3>
      <p class="sub" style="margin:0 0 10px">${esc(t("rail.seen.sub"))}</p>
      <div style="overflow:auto" id="r-seen"><div class="skel" style="height:110px"></div></div>
    </div>

    <div class="grid" style="gap:18px; grid-template-columns:1fr">
      <div class="card">
        <h3 style="margin:0 0 4px">${esc(t("rail.disp.h"))}</h3>
        <p class="sub" style="margin:0 0 10px">${esc(t("rail.disp.sla"))}</p>
        <div id="r-disputes" style="margin-bottom:12px"></div>
        <div class="grid" style="gap:10px" id="r-disp-form">
          <div class="field"><label for="r-dfield">${esc(t("rail.disp.field"))}</label><input class="input" id="r-dfield" placeholder="account:1"></div>
          <div class="field"><label for="r-dclaim">${esc(t("rail.disp.claim"))}</label><input class="input" id="r-dclaim"></div>
        </div>
        <button class="btn small" id="r-dopen" style="margin-top:10px">${esc(t("rail.disp.btn"))}</button>
      </div>
      <div class="card">
        <h3 style="margin:0 0 4px">${esc(t("rail.dec.h"))}</h3>
        <p class="sub" style="margin:0 0 10px">${esc(t("rail.review.note"))}</p>
        <div id="r-decisions"></div>
      </div>
    </div>
    <p class="sub" style="margin-top:16px" id="r-stats"></p>
  </div>`);

  let TERMS = null;
  const stateBadge = (s) => `<span class="badge ${s === "active" ? "green" : s === "partial" ? "gold" : "red"}">${esc(s)}</span>`;

  async function loadConsents() {
    const box = $("#r-consents");
    try {
      const d = await api("/api/rail/consents");
      const cs = d.consents || [];
      if (!cs.length) { box.innerHTML = `<div class="okbox">${esc(t("rail.empty.consents"))}</div>`; return; }
      box.innerHTML = `<table class="table"><thead><tr>
        <th>${esc(t("rail.th.state"))}</th><th>${esc(t("rail.th.purpose"))}</th>
        <th>${esc(t("rail.th.to"))}</th><th>${esc(t("rail.th.classes"))}</th>
        <th>${esc(t("rail.th.expires"))}</th><th>${esc(t("rail.th.action"))}</th></tr></thead><tbody>` +
        cs.map(c => `<tr>
          <td>${stateBadge(c.state)}${c.signature_valid ? "" : ' <span class="badge red">!</span>'}</td>
          <td class="small"><b>${esc(c.purpose)}</b></td>
          <td class="small">${esc(String(c.institution || ""))}</td>
          <td class="tiny">${(c.data_classes || []).map(x =>
            `<button class="chip" data-rev="${esc(c.id)}" data-cls="${esc(x)}" title="${esc(t("rail.revoke"))}">${esc(x)}</button>`).join(" ")}</td>
          <td class="tiny nowrap">${c.expires ? fmtDate(c.expires) : "—"}</td>
          <td><button class="btn small ghost" data-revoke="${esc(c.id)}">${esc(t("rail.revoke.all"))}</button></td>
        </tr>`).join("") + "</tbody></table>";
      box.querySelectorAll("[data-revoke]").forEach(b => b.onclick = async () => {
        try { await api(`/api/rail/consents/${b.dataset.revoke}/revoke`, { method: "POST", body: {} });
              toast(t("rail.revoke"), "ok"); loadConsents(); loadSeen(); }
        catch (e) { toast(errText(e), "err"); }
      });
      box.querySelectorAll("[data-rev]").forEach(b => b.onclick = async () => {
        try { await api(`/api/rail/consents/${b.dataset.rev}/revoke`, { method: "POST", body: { data_classes: [b.dataset.cls] } });
              toast(t("rail.revoke.pick"), "ok"); loadConsents(); }
        catch (e) { toast(errText(e), "err"); }
      });
    } catch (e) { box.innerHTML = `<div class="errbox">${esc(errText(e))}</div>`; }
  }

  async function loadSeen() {
    const box = $("#r-seen");
    try {
      const d = await api("/api/rail/seen");
      const rows = d.seen || [];
      if (!rows.length) { box.innerHTML = `<div class="okbox">${esc(t("rail.empty.seen"))}</div>`; return; }
      box.innerHTML = `<table class="table"><thead><tr>
        <th>${esc(t("rail.th.who"))}</th><th>${esc(t("rail.th.purpose"))}</th>
        <th>${esc(t("rail.th.when"))}</th><th>${esc(t("rail.th.released"))}</th>
        <th>${esc(t("rail.th.refused"))}</th></tr></thead><tbody>` +
        rows.slice(0, 30).map(s => `<tr>
          <td class="small"><b>${esc(String(s.institution || s.institution_id || ""))}</b></td>
          <td class="tiny">${esc(s.purpose || "")}</td>
          <td class="tiny nowrap">${esc(timeAgo(s.ts))}</td>
          <td class="tiny">${(s.released || []).map(esc).join(", ") || "—"}</td>
          <td class="tiny">${s.refusal ? `<span class="badge red">${esc(String(s.refusal).split(":")[0])}</span>` : "—"}</td>
        </tr>`).join("") + "</tbody></table>";
    } catch (e) { box.innerHTML = `<div class="errbox">${esc(errText(e))}</div>`; }
  }

  async function loadDisputes() {
    const box = $("#r-disputes");
    try {
      const d = await api("/api/rail/disputes");
      const ds = d.disputes || [];
      if (!ds.length) { box.innerHTML = `<div class="sub">${esc(t("rail.disp.empty"))}</div>`; return; }
      box.innerHTML = ds.slice(0, 10).map(x => `<div class="row between wrap" style="padding:6px 0; border-bottom:1px solid var(--line)">
        <span class="small"><b>${esc(x.field)}</b> — ${esc(x.claim || "")}</span>
        <span>${stateBadge(x.state)} <span class="tiny muted">${x.due_by ? esc(fmtDate(x.due_by)) : ""}</span></span></div>`).join("");
    } catch (e) { box.innerHTML = `<div class="errbox">${esc(errText(e))}</div>`; }
  }

  async function loadDecisions() {
    const box = $("#r-decisions");
    try {
      const d = await api("/api/rail/decisions");
      const dd = d.decisions || [];
      if (!dd.length) { box.innerHTML = `<div class="sub">${esc(t("rail.dec.empty"))}</div>`; return; }
      box.innerHTML = dd.slice(0, 10).map(x => `<div class="row between wrap" style="padding:6px 0; border-bottom:1px solid var(--line)">
        <span class="small"><b>${esc(String(x.institution || ""))}</b> · ${esc(x.score_emitted ?? "")}/100 · ${esc(x.outcome || "")}</span>
        <span>${x.review_outcome ? `<span class="badge blue">${esc(x.review_outcome)}</span>`
              : x.review_requested ? `<span class="badge gold">${esc(t("rail.review.done"))}</span>`
              : x.review_right ? `<button class="btn small ghost" data-review="${esc(x.id)}">${esc(t("rail.review.btn"))}</button>` : ""}</span>
      </div>`).join("");
      box.querySelectorAll("[data-review]").forEach(b => b.onclick = async () => {
        try { await api(`/api/rail/decisions/${b.dataset.review}/review`, { method: "POST", body: {} });
              toast(t("rail.review.done"), "ok"); loadDecisions(); }
        catch (e) { toast(errText(e), "err"); }
      });
    } catch (e) { box.innerHTML = `<div class="errbox">${esc(errText(e))}</div>`; }
  }

  async function fillForm() {
    TERMS = await api("/api/rail/terms", { auth: false });
    const inst = await api("/api/institutions", { auth: false });
    const list = (inst.institutions || inst || []).filter(i => i.status !== "suspended");
    $("#r-inst").innerHTML = list.map(i => `<option value="${i.id}">${esc(i.name)}</option>`).join("");
    const ps = (TERMS.purposes || []).filter(p => p !== "self");
    $("#r-purpose").innerHTML = ps.map(p => `<option value="${p}">${esc(p)}</option>`).join("");
    const cl = TERMS.data_classes || {};
    $("#r-classes").innerHTML = Object.keys(cl).map(k =>
      `<label class="row tiny" style="gap:5px"><input type="checkbox" data-cls="${esc(k)}">
       ${esc(k)}${cl[k] && cl[k].sensitive ? ' <span class="badge red">!</span>' : ""}</label>`).join("");
    $("#r-purpose").onchange = () => {
      $("#r-window").value = $("#r-purpose").value === "kyc" ? 30 : 180;
    };
  }

  $("#r-grant").onclick = async () => {
    const msg = $("#r-grant-msg");
    const cls = Array.from(document.querySelectorAll("#r-classes [data-cls]:checked")).map(i => i.dataset.cls);
    const body = {
      institution_id: Number($("#r-inst").value), purpose: $("#r-purpose").value,
      data_classes: cls, window_days: Number($("#r-window").value) || 180,
      data_life_days: Number($("#r-life").value) || 60, written_ack: $("#r-ack").checked,
    };
    msg.textContent = "";
    try {
      await api("/api/rail/consents", { method: "POST", body });
      toast(t("rail.grant.btn"), "ok"); msg.textContent = "✓"; loadConsents();
    } catch (e) { msg.textContent = errText(e); toast(errText(e), "err"); }
  };

  $("#r-dopen").onclick = async () => {
    try {
      await api("/api/rail/disputes", { method: "POST", body: { field: $("#r-dfield").value, claim: $("#r-dclaim").value } });
      toast(t("rail.disp.btn"), "ok"); $("#r-dfield").value = ""; $("#r-dclaim").value = "";
      loadDisputes();
    } catch (e) { toast(errText(e), "err"); }
  };

  fillForm().catch(() => {});
  loadConsents(); loadSeen(); loadDisputes(); loadDecisions();
  api("/api/rail/stats", { auth: false }).then(s => {
    $("#r-stats").textContent = `${t("rail.stats.h")}: ${s.artefacts_active} active · ${s.inquiries_30d} reads/30d · ${s.disputes_open} disputes`;
  }).catch(() => {});
});

/* ============================== AUDIT / TRANSPARENCY ============================== */
route("audit", async () => {
  shell("audit", `
  <div class="wrap" style="padding-top:30px">
    <h1 style="font-size:28px; letter-spacing:-.02em; margin:0 0 6px">${esc(t("audit.title"))}</h1>
    <p class="muted" style="max-width:70ch; margin:0 0 22px; font-size:14.5px">${esc(t("audit.sub"))}</p>
    <div class="card" style="margin-bottom:18px">
      <div class="row between wrap">
        <div><h3>${esc(t("audit.chain"))}</h3><p class="sub" style="margin:0">${esc(t("audit.chain.sub"))}</p></div>
        <button class="btn" id="a-verify">${esc(t("audit.verify"))}</button>
      </div>
      <div id="a-verdict" style="margin-top:12px"></div>
    </div>
    <div class="card">
      <div class="row between" style="margin-bottom:8px"><h3>${esc(t("audit.latest"))}</h3><button class="btn small ghost" id="a-refresh">${esc(t("audit.refresh"))}</button></div>
      <div style="overflow:auto" id="a-table"><div class="skel" style="height:120px"></div></div>
    </div>
  </div>`);

  async function load() {
    try {
      const d = await api("/api/audit?limit=60", { auth: false });
      $("#a-table").innerHTML = `<table class="table"><thead><tr><th>${esc(t("audit.th.seq"))}</th><th>${esc(t("audit.th.time"))}</th><th>${esc(t("audit.th.actor"))}</th><th>${esc(t("audit.th.action"))}</th><th>${esc(t("audit.th.details"))}</th><th>${esc(t("audit.th.hash"))}</th></tr></thead><tbody>` +
        d.entries.map(e => `<tr><td class="mono">${e.seq}</td><td class="nowrap tiny">${fmtDT(e.ts)}</td><td class="small"><b>${esc(e.actor)}</b></td><td><span class="badge ${e.action.includes("failed") ? "red" : e.action.includes("score") ? "gold" : "blue"}">${esc(e.action)}</span></td><td class="tiny muted" style="max-width:300px">${esc(fmtPayload(e.payload))}</td><td class="hash" title="${esc(e.hash_full)}">${esc(e.hash.slice(0, 12))}…</td></tr>`).join("") +
        `</tbody></table>`;
    } catch (e) { $("#a-table").innerHTML = `<div class="errbox">${esc(errText(e))}</div>`; }
  }
  load();
  $("#a-refresh").onclick = load;
  $("#a-verify").onclick = async () => {
    const v = $("#a-verdict");
    v.innerHTML = `<div class="skel" style="height:40px"></div>`;
    try {
      const r = await api("/api/audit/verify", { auth: false });
      v.innerHTML = r.valid
        ? `<div class="okbox"><b>✓</b> ${esc(tx("audit.intact", { n: r.entries }))}</div>`
        : `<div class="errbox"><b>✗</b> ${esc(tx("audit.tampered", { n: r.tampered_seq.join(", ") }))}</div>`;
    } catch (e) { v.innerHTML = `<div class="errbox">${esc(errText(e))}</div>`; }
  };
});

/* ============================== LEGAL ============================== */
route("legal", async () => {
  shell("legal", `
  <div class="wrap" style="padding-top:30px; max-width:900px">
    <h1 style="font-size:28px; letter-spacing:-.02em; margin:0 0 6px">${esc(t("legal.title"))}</h1>
    <p class="muted" style="margin:0 0 24px; font-size:14.5px">${esc(t("legal.sub"))}</p>
    <div class="stack">
      <div class="card">
        <div class="row"><span class="badge gold">NBE</span><h3 style="margin:0">${esc(t("legal.nbe.t"))}</h3></div>
        <p class="sub" style="margin-top:8px">${esc(t("legal.nbe.body"))}</p>
      </div>
      <div class="card">
        <div class="row"><span class="badge green">NIDP</span><h3 style="margin:0">${esc(t("legal.nidp.t"))}</h3></div>
        <p class="sub" style="margin-top:8px">${esc(t("legal.nidp.body"))}</p>
      </div>
      <div class="card">
        <div class="row"><span class="badge blue">PDP</span><h3 style="margin:0">${esc(t("legal.pdp.t"))}</h3></div>
        <p class="sub" style="margin-top:8px">${esc(t("legal.pdp.body"))}</p>
      </div>
      <div class="card">
        <h3>${esc(t("legal.not.t"))}</h3>
        <div class="stack" style="gap:6px; margin-top:8px">
          <div class="kv"><span>${esc(t("legal.not.1"))}</span></div>
          <div class="kv"><span>${esc(t("legal.not.2"))}</span></div>
          <div class="kv"><span>${esc(t("legal.not.3"))}</span></div>
        </div>
      </div>
    </div>
  </div>
  <footer><div class="wrap"><span>${IC.logo(16)} ${esc(t("legal.foot"))}</span></div></footer>`);
});

/* ============================== boot ============================== */
document.documentElement.lang = getLang() === "am" ? "am" : (getLang() === "om" ? "om" : "en");
render();
