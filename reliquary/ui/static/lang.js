// The page is written in Russian. In English every Russian string that lands
// in it (static HTML, rendered templates, server errors, log lines) goes
// through the dictionary in static/i18n-en.js: an exact string first, then a
// template with {} holes (the holes get translated too), then the string is
// cut on " · ", ": " and the like and its parts translated. Subtrees marked
// data-raw hold the user's own text (authors, post text, tags) and are left
// alone. Switching the language reloads the page.
const I18N = { lang: "ru", exact: new Map(), pats: [], cache: new Map() };
const CYR = /[А-Яа-яЁё]/, RAW = "[data-raw]", SEPS = ["\n", " · ", " — ", ": ", ", "];
const LOC = () => I18N.lang === "en" ? "en-GB" : "ru-RU";
function i18nLoad(dict) {
  for (const [ru, en] of Object.entries(dict)) {
    if (!/\{\w*\}/.test(ru)) { I18N.exact.set(ru, en); continue; }
    const parts = ru.split(/(\{\w*\})/), lits = parts.filter((p, i) => i % 2 === 0), names = [];
    const re = parts.map((p, i) => i % 2 ? (names.push(p.slice(1, -1)), "(.+?)") : p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("");
    I18N.pats.push({ re: new RegExp("^" + re + "$", "s"), names, en, len: lits.join("").length, signs: !/\p{L}/u.test(lits.join("")),
      lit: lits.reduce((a, b) => b.length > a.length ? b : a, "") });
  }
  I18N.pats.sort((a, b) => b.len - a.len);  // the most specific template wins
}
function tr(s, depth = 0) {
  if (!s || depth > 6 || !CYR.test(s)) return s;
  const core = s.trim();
  if (core !== s) { const i = s.indexOf(core); return s.slice(0, i) + tr(core, depth) + s.slice(i + core.length); }
  if (!depth && I18N.cache.has(s)) return I18N.cache.get(s);
  const template = signs => {
    for (const p of I18N.pats) {
      if (p.signs !== signs || (p.lit && !s.includes(p.lit))) continue;
      const m = p.re.exec(s);
      if (!m) continue;
      const caps = m.slice(1).map(c => tr(c, depth + 1));
      let k = 0;
      return typeof p.en === "function" ? p.en(...caps)
        : p.en.replace(/\{(\w*)\}/g, (_, n) => caps[n ? p.names.indexOf(n) : k++] ?? "");
    }
  };
  const cut = () => {
    for (const sep of SEPS) {
      if (!s.includes(sep)) continue;
      const joined = s.split(sep).map(x => tr(x, depth + 1)).join(sep);
      if (joined !== s) return joined;
    }
  };
  // a template of signs alone comes last: «{} +{}» would take «X: лайки · +1» whole
  const out = I18N.exact.get(s) ?? template(false) ?? cut() ?? template(true) ?? s;
  if (!depth) { if (I18N.cache.size > 5000) I18N.cache.clear(); I18N.cache.set(s, out); }
  return out;
}
const t = s => I18N.lang === "en" ? tr(s) : s;
function trText(n) { const v = n.nodeValue, x = tr(v); if (x !== v) n.nodeValue = x; }
function trAttrs(el) {
  for (const a of ["title", "placeholder", "label", "aria-label"]) {
    const v = el.getAttribute(a);
    if (v && CYR.test(v)) { const x = tr(v); if (x !== v) el.setAttribute(a, x); }
  }
}
function trTree(root) {
  if (root.nodeType === 3) { if (!(root.parentElement && root.parentElement.closest(RAW))) trText(root); return; }
  if (root.nodeType !== 1 || root.closest(RAW)) return;
  trAttrs(root);
  const w = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT,
    { acceptNode: n => n.nodeType === 1 && n.matches(RAW) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
  for (let n = w.nextNode(); n; n = w.nextNode()) n.nodeType === 3 ? trText(n) : trAttrs(n);
}
function applyLang(lang) {
  if (lang !== "en" || I18N.lang === "en" || !window.LV_EN) return;
  I18N.lang = "en"; document.documentElement.lang = "en";
  i18nLoad(window.LV_EN);
  trTree(document.body);
  const obs = new MutationObserver(recs => {
    for (const r of recs) {
      if (r.type === "childList") r.addedNodes.forEach(trTree);
      else if (r.type === "attributes") { if (!r.target.closest(RAW)) trAttrs(r.target); }
      else if (!(r.target.parentElement && r.target.parentElement.closest(RAW))) trText(r.target);
    }
    obs.takeRecords();  // our own replacements: nothing more to do
  });
  obs.observe(document.body, { childList: true, subtree: true, characterData: true,
    attributes: true, attributeFilter: ["title", "placeholder", "label", "aria-label"] });
}
