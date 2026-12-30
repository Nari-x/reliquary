/* «Скачать»: a part for every site, whole authors, links, files from the
   computer; and how a run is going */

const FULL_NEXT = " · пропущенное по лимиту докачается при следующем скачивании";
// the number offered when the switch goes on: a site's usual "big" post
const postDefault = s => s.post_limits.find(n => n >= 3) || 5;
const postCap = n => `лимит ${n} ${plural(n, "файл", "файла", "файлов")} на пост`;
const allSites = () => [...state.sites.map(s => s.id), "authors"];
// the parts of the page: a site each (those with accounts or whole authors),
// then the authors, links and files from the computer. Two looks of the same
// parts: "side" — their heads in a column and the open one beside them,
// "list" — cards that open where they stand
const dl = { view: "side", at: "", shut: false, own: new Set(), lists: new Set(), log: false };
function placeParts() {
  const parts = $$("#dSecs .dsec"), at = parts.find(p => p.dataset.sec === dl.at) || parts[0];
  $("#dl").classList.toggle("side", dl.view === "side");
  $("#dl").classList.toggle("list", dl.view === "list");
  $("#dSecs").style.setProperty("--n", parts.length);
  for (const p of parts) {
    const on = p === at && !(dl.shut && dl.view === "list");
    p.classList.toggle("open", on);
    p.querySelector(".dopen").setAttribute("aria-expanded", on);
  }
  chosen("#dView", dl.view);
}
function openPart(id) {
  dl.shut = dl.view === "list" && !dl.shut && !!$(`.dsec.open[data-sec="${id}"]`);  // the open card's head closes it
  dl.at = id;
  placeParts(); saveView();
}
// a link to it: opened if it was not
function showPart(id) {
  dl.shut = false; dl.at = id;
  placeParts(); saveView();
  const part = $(`.dsec[data-sec="${id}"]`);  // side by side it is no box of its own
  (dl.view === "list" ? part : part.querySelector(".dtitle")).scrollIntoView({ block: "nearest" });
}
onChoice("#dView", look => {
  if (look === dl.view) return;
  dl.view = look; dl.shut = false;
  renderSiteCards(); placeParts();
  keep({ sync_view: look }).catch(oops);
});
function openLog(on) {
  dl.log = on;
  $("#log").classList.toggle("hidden", !on);
  $("#logBtn").setAttribute("aria-expanded", on);
  if (!on) return;
  $("#log").scrollTop = $("#log").scrollHeight;
  $("#log").scrollIntoView({ block: "nearest" });
}
$("#logBtn").onclick = () => openLog(!dl.log);

/* ---------- a site's part ---------- */
const nAccounts = n => glue(`${n} ${plural(n, "аккаунт", "аккаунта", "аккаунтов")}`);
const KIND_RU = { image: "Картинки", video: "Видео", short: "Шортсы", gif: "GIF / анимации" };
const KIND_TILE = { ...KIND_RU, gif: "GIF" };
const KIND_ICON = {
  image: svg(`<rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="9.5" r="1.6"/><path d="M3.5 17.5l5.5-5.5 4 4 2.5-2.5 5 5"/>`),
  video: svg(`<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M10 9.2v5.6l4.8-2.8z"/>`),
  short: svg(`<rect x="6.5" y="3" width="11" height="18" rx="3"/><path d="M10.4 9.2v5.6l4.4-2.8z"/>`),
  gif: svg(`<rect x="3" y="5" width="18" height="14" rx="3"/><text x="12" y="14.6" text-anchor="middle" font-size="6.5" font-weight="800" fill="currentColor" stroke="none">GIF</text>`),
};
const kindTiles = (s, on, attr) => s.kinds.map(k => {
  const ugoira = s.id === "pixiv" && k === "gif";
  return `<label title="${ugoira ? "Анимации Pixiv (ugoira)" : KIND_RU[k]}"><input type="checkbox" ${attr} data-k="${k}" ${on[k] ? "checked" : ""}><span>${KIND_ICON[k]}<em>${ugoira ? "Анимации" : KIND_TILE[k]}</em></span></label>`;
}).join("");
const sourceTiles = (s, on, attr) => s.sources.map(x =>
  `<label><input type="checkbox" ${attr} data-src="${x.id}" ${on[x.id] ? "checked" : ""}><span>${esc(x.label)}</span></label>`).join("");
// how tall the site's videos may be, and what ten minutes of one take then
function qualityRow(s) {
  const now = settings.sites[s.id].quality, name = lines => lines ? lines + "p" : "Лучшее";
  return `<div><div class="dlbl">Качество видео</div><div class="quality"><div class="seg">${s.qualities.map(([lines]) =>
    `<button data-quality="${lines}" data-site="${s.id}"${lines === now ? ' class="on"' : ""}>${name(lines)}</button>`).join("")}</div>
    <span class="hint">Примерно ${s.qualities.find(([lines]) => lines === now)[1] * 10} МБ на 10 минут</span></div></div>`;
}
async function pickQuality(site, quality) {
  try {
    const r = await keep({ sites: { [site]: { quality } } }), title = siteMeta(site).title;
    toast((quality ? `${title}: новые видео — не выше ${quality}p` : `${title}: новые видео — в лучшем качестве`) + (r.full_next ? FULL_NEXT : ""));
  } catch (e) { oops(e); }
  renderSiteCards(); linkHint("#linksText", "#linksHint", false);
}
// an account: on or off (one alone has the site's switch), how its login is, and its own choice under «Настроить отдельно»
function accountRow(s, a, apart, alone) {
  const bad = a.problem || loginDead(a), own = apart && a.on;
  const how = !a.on ? `<span class="st">Выключен</span>`
    : bad ? `<span class="st no" title="${esc(a.problem || a.login.why)}">${loginWord(a)}</span>${a.problem || loginOver(a) ? fixButton(a) : ""}`
    : own ? (a.own.length ? `<span class="st on">Своё</span><button class="link" data-same="${a.id}">Сбросить</button>` : `<span class="st">Как у всех</span>`)
    : a.own.length ? `<span class="st">Своя настройка</span>` : "";
  const part = (name, html) => `<span class="mini${a.own.includes(name) ? " own" : ""}">${html}</span>`;
  return `<div class="darow${a.on ? "" : " off"}">${alone ? "" : `<input type="checkbox" id="on-${a.id}" data-acc-on="${a.id}" ${a.on ? "checked" : ""} title="Качать с этого аккаунта" aria-labelledby="nm-${a.id}">`}
    <span class="nm" id="nm-${a.id}" data-raw>${accName(a)}</span>${own ? `<div class="minis">${part("sources", sourceTiles(s, a.sources, `data-own="${a.id}"`))}${part("kinds", kindTiles(s, a.kinds, `data-own="${a.id}"`))}</div>` : ""}
    <span class="how">${how}</span></div>`;
}
/* its playlists (YouTube): beside the sources, how many are taken; that opens
   the list to choose them from */
const GET = ico(`<path d="M12 4v11M7 10.5l5 5 5-5M5 20h14"/>`);
const listsOn = accs => accs.flatMap(a => a.on ? a.lists || [] : []).filter(l => l.on).length;
const listsWord = n => n ? `Плейлисты: ${n}` : "Плейлисты";
const listsTile = (s, n) => `<button data-lists="${s.id}" aria-expanded="${dl.lists.has(s.id)}"${n ? ' class="on"' : ""}><span>${listsWord(n)}<i class="chev" aria-hidden="true"></i></span></button>`;
function listsBox(s, mine) {
  const known = mine.filter(a => a.lists);
  const row = (a, l) => { const of = `data-list="${esc(l.id)}" data-of="${a.id}"`, id = `list-${a.id}-${esc(l.id)}`; return `<div class="darow"><input type="checkbox" id="${id}" ${of} ${l.on ? "checked" : ""}>
    <label class="nm" for="${id}" title="${esc(l.title)}" data-raw>${esc(l.title)}</label><button class="x" data-sync="list" ${of} title="Скачать только этот плейлист">${GET}</button></div>`; };
  return `<div class="daccs"><div class="dahead"><span class="dname"><b>Плейлисты</b><small>${known.length ? "Каждый складывается в подборку с его названием" : "Какие есть на аккаунте, программа спросит у YouTube"}</small></span>
    <button data-sync="list" data-learn="${s.id}">${known.length ? "Обновить список" : "Взять список"}</button></div>
    ${known.map(a => `${mine.length > 1 ? `<div class="dlbl" data-raw>${accName(a)}</div>` : ""}<div class="dalist many">${a.lists.map(l => row(a, l)).join("")}</div>`).join("")}</div>`;
}
// they are read with each login, and here: the same as «Проверить вход»
async function learnLists(site) {
  let bad;
  for (const a of settings.accounts.filter(a => a.site === site)) {
    try { await api("/api/login_check", { id: a.id }); } catch (e) { oops(e); continue; }
    do { await sleep(500); await refresh(); } while (state.unlocked && state.sync.running);
    if (!state.unlocked) return;
    bad = state.sync.log.filter(l => l.level === "error" || l.level === "warning").pop() || bad;
  }
  if (bad) toast(bad.text, true);
}
function sitePart(s, mine, authors) {
  const prefs = settings.sites[s.id] || { kinds: {}, sources: {}, max_post_files: 0 };
  const icon = siteIcon(s), title = esc(s.title), side = dl.view === "side";
  const on = mine.filter(a => a.on), bad = on.filter(a => a.problem || loginDead(a));
  // one account has nobody to differ from, unless a choice of its own is left: the tiles don't act on it
  const alone = mine.length === 1, many = mine.length > 1 || mine.some(a => a.own.length), own = many && dl.own.has(s.id);
  const who = !mine.length ? "Только авторы" : alone && !mine[0].nameless ? `<span data-raw>${accName(mine[0])}</span>` : nAccounts(mine.length);
  const lists = listsOn(mine), picked = s.sources.filter(x => (prefs.sources || {})[x.id]).map(x => x.label);
  if (lists) picked.push(listsWord(lists));
  const take = !mine.length ? "" : !picked.length || !s.kinds.some(k => prefs.kinds[k]) ? "Ничего не выбрано" : picked[0] + picked.slice(1).map(x => ", " + low(x)).join("");
  const off = !mine.length || on.length ? "" : authors.some(a => a.on !== false) ? "Только авторы" : alone ? "Выключен" : "Все выключены";
  const how = !mine.length ? "" : off ? `<span class="st">${off}</span>`
    : bad.length ? `<span class="st no">${bad.length > 1 ? `Не работают входы: ${bad.length}` : loginWord(bad[0])}</span>`
    : on.every(a => a.login) ? `<span class="st ok">${on.length > 1 ? "Входы работают" : "Вход работает"}</span>` : "";
  // (what is taken stands apart: translated together, «ничего не выбрано» would be read as «{} выбрано»)
  const sub = side ? off || take || who : take ? `${who}: <span>${low(take)}</span>` : who;
  const num = side && (bad.length || !alone && mine.length) ? `<span class="num${bad.length ? " no" : ""}"${bad.length ? ' title="Вход не работает"' : ""}>${alone ? "" : mine.length}</span>` : "";
  const turn = mine.length ? `<label class="dturn"><input type="checkbox" data-site-on="${s.id}" ${off ? "" : "checked"} aria-labelledby="name-${s.id}"></label>` : "";
  // nobody follows the common choice: say so where it is made
  const apart = part => mine.length && mine.every(a => a.own.includes(part)) && !(part === "kinds" && authors.length) ? (mine.length > 1 ? " · у каждого аккаунта своё" : " · у аккаунта своё") : "";
  const limit = prefs.max_post_files || 0;
  // one account is named on top and has the site's switch: a row only for what it lacks there
  const rows = many || bad.length ? mine.map(a => accountRow(s, a, own, alone)).join("") : "";
  return `<article class="dsec${off ? " off" : ""}" data-sec="${s.id}">
    <div class="dhead"><button class="dopen" data-open="${s.id}" aria-controls="sec-${s.id}">${icon}<span class="dname"><b id="name-${s.id}">${title}</b><small>${sub}</small></span></button>${num}
      ${side ? "" : how}${on.length ? `<button data-sync="${s.id}">Скачать</button>` : ""}${turn}<i class="chev" aria-hidden="true"></i></div>
    <div class="dbody" id="sec-${s.id}">
      <div class="dtitle">${icon}<span class="dname"><b>${title}</b><small>${who}</small></span>${many || !bad.length ? how : ""}${on.length ? `<button data-sync="${s.id}">Скачать только ${title}</button>` : ""}</div>
      <div class="dcols">${mine.length ? `<div><div class="dlbl">Откуда${apart("sources")}</div><div class="picks">${sourceTiles(s, prefs.sources || {}, `data-all="${s.id}"`)}${s.lists ? listsTile(s, lists) : ""}</div></div>` : ""}
        <div><div class="dlbl">Что качать${apart("kinds")}</div><div class="ktiles">${kindTiles(s, prefs.kinds, `data-all="${s.id}"`)}</div></div></div>
      ${s.lists && mine.length && dl.lists.has(s.id) ? listsBox(s, mine) : ""}
      ${s.qualities.length ? qualityRow(s) : ""}
      ${s.post_limits.length ? `<div class="maxpost" title="Такой пост не скачивается вовсе. Число 1 — только посты из одного файла"><input type="checkbox" data-maxpost-on="${s.id}" ${limit ? "checked" : ""} aria-label="Пропускать большие посты">
        <span>Пропускать посты, где файлов больше</span><input type="number" data-maxpost="${s.id}" min="1" max="100000" step="1" value="${limit || postDefault(s)}" ${limit ? "" : "disabled"}></div>` : ""}
      ${rows ? `<div class="daccs"><div class="dahead"><span class="dname">${mine.length > 1 ? "<b>Аккаунты</b><small>Выбранное выше — для всех сразу</small>" : "<b>Аккаунт</b>"}</span>
        ${many ? `<button data-apart="${s.id}" aria-expanded="${own}">${own ? "Готово" : TUNE + "Настроить отдельно"}</button>` : ""}</div><div class="dalist">${rows}</div></div>` : ""}
      ${mine.length ? "" : `<div class="hint">${s.id === "other" ? "Здесь аккаунтов не бывает: только авторы и ссылки с сайтов, которые знает gallery-dl."
        : s.author_login ? `Чтобы качать авторов с ${title}, нужен вход — добавь его во вкладке «Аккаунты».`
        : "Авторы отсюда качаются и без входа. Для своих лайков добавь аккаунт во вкладке «Аккаунты»."}</div>`}
    </div></article>`;
}

const TUNE = ico(`<path d="M4 7h9M18.5 7H20M4 17h2.5M12 17h8"/><circle cx="15.8" cy="7" r="2.6"/><circle cx="9.2" cy="17" r="2.6"/>`);
function renderSiteCards() {
  const accs = settings.accounts || [], authors = settings.authors || [];
  const used = state.sites.filter(s => accs.some(a => a.site === s.id) || authors.some(a => a.site === s.id));
  const dead = a => !!a.problem || loginDead(a);  // to be logged in again: first
  const html = used.map(s => sitePart(s, accs.filter(a => a.site === s.id).sort((a, b) => dead(b) - dead(a)), authors.filter(a => a.site === s.id))).join("")
    || `<article class="dsec" data-sec="start"><div class="dhead"><button class="dopen" data-open="start" aria-controls="sec-start"><i class="sicon plain">+</i><span class="dname"><b>Свой аккаунт</b><small>Пока нет ни одного</small></span></button><i class="chev" aria-hidden="true"></i></div>
      <div class="dbody" id="sec-start"><div class="dtitle"><i class="sicon plain">+</i><span class="dname"><b>Свой аккаунт</b></span></div>
        <div class="hint">Войди на сайт, откуда хочешь сохранять лайки и закладки: он появится здесь, и можно будет выбрать, что качать. Авторы и отдельные ссылки со многих сайтов качаются и без входа.</div>
        <div><button class="primary" data-goto="accounts">Открыть «Аккаунты»</button></div></div></article>`;
  const box = $("#siteCards");
  if (box.dataset.html === html) return;
  // drawn anew after a click: the keyboard stays on the same switch, and the
  // long lists where they were scrolled to
  const lists = () => [...box.querySelectorAll(".open .dalist")], tops = lists().map(l => l.scrollTop);
  const a = document.activeElement, same = box.contains(a) && a.tagName.toLowerCase()
    + [...a.attributes].filter(x => x.name.startsWith("data-")).map(x => `[${x.name}="${CSS.escape(x.value)}"]`).join("");
  box.innerHTML = html; box.dataset.html = html;
  placeParts();  // before the focus: a closed part takes none
  const back = same && box.querySelector(same);
  if (back) back.focus({ preventScroll: true });
  lists().forEach((l, i) => { l.scrollTop = tops[i] || 0; });
  $$("#siteCards [data-sync]").forEach(b => b.disabled = state.sync.running);
}
$("#siteCards").addEventListener("change", async e => {
  const el = e.target, d = el.dataset, on = el.checked;
  if (d.siteOn) return accountsCall({ action: "site", site: d.siteOn, on });
  if (d.accOn) return accountsCall({ action: "toggle", id: d.accOn, on });
  if (d.list) return accountsCall({ action: "list", id: d.of, list: d.list, on });
  if (d.own) return accountsCall(d.src ? { action: "source", id: d.own, source: d.src, on } : { action: "kind", id: d.own, kind: d.k, on });
  if (d.all) {
    try { await keep({ sites: { [d.all]: d.src ? { sources: { [d.src]: on } } : { kinds: { [d.k]: on } } } }); }
    catch (err) { oops(err); $("#siteCards").dataset.html = ""; }
    return renderSiteCards();
  }
  if (d.maxpostOn || d.maxpost) {
    const site = d.maxpostOn || d.maxpost;
    const box = el.closest(".maxpost"), num = box.querySelector("[data-maxpost]");
    const on = box.querySelector("[data-maxpost-on]").checked;
    num.disabled = !on;
    const n = Math.round(+num.value);
    if (on && !(n >= 1 && n <= 100000)) { toast("Впиши число от 1 до 100000", true); return; }
    try {
      const r = await keep({ sites: { [site]: { max_post_files: on ? n : 0 } } });
      const title = siteMeta(site).title;
      toast((on ? `${title}: ${postCap(n)}` : `${title}: посты качаются целиком`) + (r.full_next ? FULL_NEXT : ""));
      renderSync(state.sync);
    } catch (err) { oops(err); }
    return renderSiteCards();
  }
});
$("#v-sync").addEventListener("click", async e => {
  const b = e.target.closest("[data-open],[data-show],[data-apart],[data-same],[data-sync],[data-goto],[data-log],[data-acc-login],[data-acc-edit],[data-quality],[data-lists],[data-learn]");
  if (!b) return;
  const d = b.dataset;
  if (d.quality) return pickQuality(d.site, +d.quality);
  if (d.open) return openPart(d.open);
  if (d.show) return showPart(d.show);
  for (const [site, open] of [[d.apart, dl.own], [d.lists, dl.lists]])
    if (site) { open.has(site) ? open.delete(site) : open.add(site); return renderSiteCards(); }
  if (d.learn) return learnLists(d.learn);
  if (d.list) { if (await accountsCall({ action: "sync", id: d.of, list: d.list })) { toast("Качаю этот плейлист"); refresh(); } return; }
  if (d.same) return accountsCall({ action: "same", id: d.same });
  if (d.log) return openLog(true);
  if (d.accLogin) return accountClick(e);
  if (d.accEdit) { openView("accounts"); return editAccount(d.accEdit); }
  if (d.goto) return openView(d.goto);
  const which = d.sync === "all" ? allSites() : [d.sync];
  try { await api("/api/sync", { sites: which, full: $("#fullPass").checked }); $("#fullPass").checked = false; refresh(); }
  catch (err) { oops(err); }
});

/* ---------- how it is going ---------- */
let wasRunning = false;  // at the last look at it
function renderSync(s) {
  const chip = $("#syncchip");
  // the header chip: a download, or another long job (re-encryption, check)
  const rk = state.rekey || {}, ck = state.check || {};
  chip.dataset.base = s.running ? (!s.source || s.dry || s.job === "check" || s.job === "preview" ? doing(s) : `+${s.new} · ${s.source}`)  // what matters first: the end may not fit
    : rk.running ? `Перешифровка: ${rk.done} из ${rk.total}`
    : ck.running ? `${ck.what === "repair" ? "Починка" : "Проверка"}: ${ck.done} из ${ck.total}` : "";
  chip.classList.toggle("hidden", !chip.dataset.base);
  syncWait = s.running ? s.wait : null; tickWait();
  $$("[data-sync], #impFolder, #impFiles, #impGo, #linksGo, #linksPreview, #authorPreview").forEach(b => b.disabled = s.running);
  renderTop(s);
  renderEst(s);
  const log = $("#log"), stick = log.scrollTop + log.clientHeight >= log.scrollHeight - 20;
  setHtml(log, s.log.map(l => `<div class="${l.level}">${l.t} ${esc(t(l.text))}</div>`).join("") || `<span class="muted">${t("Журнал появится после запуска")}</span>`);
  if (stick) log.scrollTop = log.scrollHeight;
  if (wasRunning && !s.running) {
    if (s.result && s.result.job === "import") importToast(s.result);
    if (view === "gallery") reloadInPlace();
    if (view === "history") loadHistory();
  }
  wasRunning = s.running;
}
const doing = s => {
  const what = s.dry ? "Считаю" : { files: "Добавляю файлы", check: "Проверяю вход", preview: "Проверяю ссылку" }[s.job] || "Качаю";
  return s.source && s.job !== "files" ? `${what}: ${s.source}` : `${what}…`;
};
// «Скачать», the strip on top: what is going on, or how the last run went
function renderTop(s) {
  for (const id of ["#estBtn", "#syncAll"]) $(id).classList.toggle("hidden", s.running);
  $("#stopSync").classList.toggle("hidden", !s.running);
  // checks and estimates bring nothing: the last download is still the last
  const done = !s.running && s.finished && !s.dry && s.job !== "check" && s.job !== "preview";
  const at = done ? s.finished : state.last_sync, added = done ? s.new : state.last_new;
  $("#dWhat").textContent = s.running ? doing(s) : at ? `Последний раз: ${low(dayLabel(at))}, ${hhmm(at)}` : "Ещё ничего не скачано";
  const n = s.running ? s.new : added, part = [];
  if (s.running && s.dry) part.push("Пока только считаю, ничего не скачивается");
  else if (s.running && (s.job === "check" || s.job === "preview")) part.push("До первого файла, ничего не скачивается");
  else {
    if (s.running || (at && added !== null)) part.push(n || s.running ? `<b>+${n} ${plural(n, "файл", "файла", "файлов")}</b>` : "Нового не было");
    if (s.running || done) {
      if (s.bytes) part.push(fmtBytes(s.bytes));
      if (s.skipped) part.push(`Уже было: ${s.skipped}`);
      if (s.limited) part.push(`Не вошло по лимитам: ${s.limited}`);
      if (s.failed) part.push(`<button class="link no" data-log="1">Ошибок: ${s.failed}</button>`);
    }
  }
  if (!s.running) part.push(`Свободно на диске: ${fmtBytes(state.disk_free)}`);
  setHtml($("#dSub"), part.map(x => `<span>${x}</span>`).join(""));
  // the clock starts runs too
  setHtml($("#dMore"), s.running || !settings.auto_sync_hours ? ""
    : `<span>Автоскачивание: каждые ${settings.auto_sync_hours} ч · следующее ≈ ${state.next_sync && state.next_sync * 1000 > Date.now() ? fmtTime(state.next_sync) : "сейчас"}</span>`);
  setHtml($("#limitsSub"), limitsLine(settings));
  $("#estTip").classList.toggle("hidden", s.running || !!s.dry || !!state.last_sync || !(settings.accounts || []).length);
}
// what is set in «Лимиты и расписание», under its name: there is room for few words
const limitsLine = ({ max_video_mb: mb, auto_sync_hours: h }) => mb && h ? `До ${mb} МБ · каждые ${h} ч`
  : mb ? `Видео до ${mb} МБ` : h ? `Новое каждые ${h} ч` : "Размер видео и таймер";
// a pause the site asked for (429, rate limit): counted down every second,
// so a long wait doesn't look like a hang
let syncWait = null;
function tickWait() {
  const left = syncWait ? Math.ceil(syncWait.until - Date.now() / 1000) : 0;
  const line = $("#waitLine"), chip = $("#syncchip");
  line.classList.toggle("hidden", left < 1);
  const say = (el, text) => { if (el.dataset.src !== text) { el.dataset.src = text; el.textContent = text; } };
  if (left >= 1) say(line, `${syncWait.site}: пауза, продолжу через ${left} с — сайт ограничивает частоту запросов, это не зависание`);
  const base = chip.dataset.base || "";
  say(chip, left >= 1 && base ? `Пауза ${left} с · ${base}` : base);
}
setInterval(tickWait, 1000);

$("#stopSync").onclick = () => api("/api/sync/stop", {}).then(() => toast("Останавливаю…"));

/* ---------- the estimate ---------- */
$("#estBtn").onclick = async () => {
  try { await api("/api/sync", { sites: allSites(), full: $("#fullPass").checked, dry: true }); refresh(); }
  catch (e) { oops(e); }
};
function renderEst(s) {
  const box = $("#est");
  box.classList.toggle("hidden", !s.dry);
  if (!s.dry) return;
  let n = 0, size = 0;
  const rows = Object.keys(KIND_RU).filter(k => s.est[k]).map(k => {
    const e = s.est[k]; n += e.n; size += e.bytes;
    return `<tr><td>${KIND_RU[k]}</td><td>${e.n}</td><td>~${fmtBytes(e.bytes)}</td></tr>`;
  }).join("");
  const free = state.disk_free, reserve = (settings.min_free_gb || 0) * 1073741824;
  const smaller = settings.accounts.some(a => a.site === "youtube") ? "<span>Для YouTube можно выбрать качество пониже.</span> " : "";
  const warn = size > free - reserve
    ? `<div class="bad">Не влезет: свободно ${fmtBytes(free)}${reserve ? `, запас ${settings.min_free_gb} ГБ` : ""}. Выключи «Видео» или поставь лимит на размер видео. ${smaller}<button class="link" data-show="limits">Открыть лимиты</button></div>`
    : `<div class="good">✓ Влезет: свободно ${fmtBytes(free)}</div>`;
  setHtml(box, `<div class="lbl">${s.running ? "Считаю… (ничего не скачивается)" : "Оценка того, что скачается"}</div>`
    + `<table>${rows || '<tr><td colspan="3" class="muted">Пока ничего нового</td></tr>'}`
    + `<tr class="sum"><td>Всего</td><td>${n}</td><td>~${fmtBytes(size)}</td></tr></table>`
    + (s.running ? "" : warn)
    + (s.limited ? `<div class="hint">Не войдёт по лимитам (большие посты, длинные видео): ${s.limited}</div>` : "")
    + (s.est_time >= 3600 ? `<div class="hint">Видео YouTube берутся с паузами, иначе он закроет доступ. На посчитанное уйдёт не меньше ${Math.round(s.est_time / 3600)} ч.</div>` : "")
    + `<div class="hint">Видео с X считаются по длине и битрейту, с YouTube — по длине и качеству, картинки — по среднему размеру.${s.skipped ? ` Уже сохранено: ${s.skipped}.` : ""}</div>`
    + (!s.running && s.counted ? countedBlock(s.counted) : ""));
}
// the estimate's own list: those files, no second walk over the likes
function countedBlock(c) {
  const min = Math.max(1, Math.ceil(c.left / 60));
  return `<div class="counted"><button class="primary" id="countedGo">${ico(`<path d="M12 4v11M7.5 10.5 12 15l4.5-4.5M5 19.5h14"/>`)}Скачать посчитанное</button>`
    + `<div class="hint">Скачает только эти файлы, без нового прохода по лайкам. Список хранится ещё ${min} мин.</div>`
    + (c.walk.length ? `<div class="hint">${esc(c.walk.join(", "))} пройдутся заново: ссылки на файлы там живут недолго.</div>` : "")
    + `</div>`;
}
$("#est").addEventListener("click", async e => {
  if (!e.target.closest("#countedGo")) return;
  try { await api("/api/sync", { counted: true }); refresh(); }
  catch (err) { oops(err); refresh(); }
});

/* ---------- authors ---------- */
function renderAuthors() {
  const list = settings.authors || [];
  // X, Pixiv, Instagram show nothing without a login: say so next to the author
  const noLogin = site => siteMeta(site).author_login
    && !(settings.accounts || []).some(x => x.site === site && !x.problem);
  const busy = !!(state && state.sync && state.sync.running);
  setHtml($("#authorList"), list.length ? list.map((a, i) => {
    const run = a.run, idText = a.site === "pixiv" ? "id " + a.id : a.site === "twitter" ? "@" + a.id : a.id;
    // the user's own name for it, else the name its posts gave, else the link
    const name = a.label || (run && run.name) || idText;
    const status = !run ? `<small class="muted">Ещё не качался</small>`
      : !run.ok ? `<small>${esc(cap(t(run.why || "ошибка")))} · ${esc(fmtTime(run.at))}</small>`
      : `<small class="muted">${esc(fmtTime(run.at))} · +${run.new} · в сейфе: ${run.files}</small>`;
    return `<div class="author-row">
      <span class="dot" style="background:${siteMeta(a.site).color}"></span>
      <span class="nm"><span data-raw>${esc(name)}</span> <span class="muted">· ${esc(a.origin || siteMeta(a.site).title)}${name !== idText ? ` · <span data-raw>${esc(idText)}</span>` : ""}</span>${noLogin(a.site) ? `<small>Нужен вход в ${esc(siteMeta(a.site).title)} — вкладка «Аккаунты»</small>` : status}</span>
      <button class="x" data-arn="${i}" title="Своё имя для автора">${ico(`<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>`)}</button>
      <button class="x" data-as="${i}" ${busy ? "disabled" : ""} title="Скачать новое только у этого автора">${GET}</button>
      <input type="checkbox" data-ai="${i}" ${a.on !== false ? "checked" : ""} title="Качать этого автора">
      <button class="x" data-ar="${i}" title="Убрать из списка">✕</button></div>`; }).join("")
    : `<div class="hint">Пока никого. Вставь ссылку на профиль и нажми «Добавить».</div>`);
  const last = Math.max(0, ...list.map(a => a.run ? a.run.at : 0));
  $("#authorsSub").textContent = !list.length ? "Всё, что автор выложил"
    : `${list.length} ${plural(list.length, "автор", "автора", "авторов")}` + (last ? ` · ${fmtTime(last)}` : "");
  $$('[data-sync="authors"]').forEach(b => b.classList.toggle("hidden", !list.length));
}
$("#authorList").addEventListener("change", e => {
  const on = e.target;
  if (on.dataset.ai) authorsCall({ action: "toggle", index: +on.dataset.ai, on: on.checked });
});
$("#authorList").addEventListener("click", async e => {
  const b = e.target.closest("button");
  if (!b) return;
  const { arn, as, ar } = b.dataset;
  if (arn) {
    const a = settings.authors[arn];
    const label = await ask(t("Своё имя для автора"), { hint: t("Пусто — как было."), ok: "Сохранить", input: a.label || (a.run && a.run.name) || "", max: 60, empty: true });
    if (label !== null) authorsCall({ action: "rename", index: +arn, label });
  } else if (as) {
    if (await authorsCall({ action: "sync", index: +as })) { toast("Качаю этого автора"); refresh(); }
  } else if (ar && await ask(t("Убрать автора из списка? Уже скачанное останется."), { ok: "Убрать" }))
    authorsCall({ action: "remove", index: +ar });
});
async function authorsCall(body) {
  try { const r = await api("/api/authors", body); settings = r.settings; renderAuthors(); renderSiteCards(); return true; }
  catch (e) { oops(e); return false; }
}
$("#authorAddBtn").onclick = async () => {
  try {
    const r = await api("/api/authors", { action: "add", text: $("#authorAdd").value });
    settings = r.settings; renderAuthors(); renderSiteCards();
    $("#authorAdd").value = ""; linkHint("#authorAdd", "#authorHint", true);
    if (r.skipped.length) toast(`Добавлено: ${r.added}, не понял: ${r.skipped.length}`, true);
    else if (r.added > 1) toast(`Добавлено: ${r.added}`);
  } catch (e) { oops(e); }
};
/* what a pasted link is, as it is typed (no network): under the box */
const LINK_KIND = { author: "профиль автора", post: "один пост", list: "плейлист целиком", any: "подходит", file: "прямая ссылка на файл", unknown: "не поддерживается" };
const hintTimers = {};
function linkHint(input, box, forAuthors) {
  clearTimeout(hintTimers[box]);
  hintTimers[box] = setTimeout(async () => {
    const text = $(input).value.trim();
    if (!text) { $(box).innerHTML = ""; return; }
    let r; try { r = await api("/api/link_info", { text }); } catch (e) { return; }
    $(box).innerHTML = r.links.slice(0, 6).map(l => {
      const site = l.site ? `${esc(l.site)}: ` : "";
      if (forAuthors && l.id)  // our sites: the author it will follow
        return `<div class="ok">${site}${t("автор")} <span data-raw>${esc(l.id)}</span></div>`;
      const bad = l.kind === "unknown" || (forAuthors && (l.kind === "file" || l.kind === "list"));
      const note = forAuthors ? { post: "скачается только этот пост — лучше ссылка на профиль", list: "вставь его в «По ссылкам»" }[l.kind] || ""
        : (l.kind === "author" ? "скачается всё; лучше добавить в «Авторы целиком»" : "");
      return `<div class="${bad ? "no" : note ? "warn" : "ok"}">${site}${t(LINK_KIND[l.kind] || l.kind)}${note ? ` — ${t(note)}` : ""}</div>`;
    }).join("") + (r.links.length > 6 ? `<div class="muted">…</div>` : "")
      + (!forAuthors && r.links.some(l => l.site === "YouTube") ? qualityRow(siteMeta("youtube")) : "");
  }, 250);
}
$("#authorAdd").addEventListener("input", () => linkHint("#authorAdd", "#authorHint", true));
$("#linksText").addEventListener("input", () => linkHint("#linksText", "#linksHint", false));
async function preview(url) {
  if (!url.trim()) { toast("Вставь ссылку", true); return; }
  try { await api("/api/preview", { url }); toast("Проверяю — что нашлось, будет в журнале ниже"); openLog(true); refresh(); }
  catch (e) { oops(e); }
}
$("#authorPreview").onclick = () => preview($("#authorAdd").value.trim().split(/\s+/)[0] || "");
$("#linksPreview").onclick = () => preview(($("#linksText").value.match(/https?:\/\/\S+/) || [""])[0]);
$("#authorAdd").onkeydown = e => { if (e.key === "Enter") $("#authorAddBtn").click(); };

/* ---------- files from the computer, links ----------
   They run like a download: the same log, «Остановить», history */
// the same file never goes in twice; say so, or a dropped file that was
// there already looks lost
function importToast(r) {
  const parts = [];
  if (r.new) parts.push(`Добавлено файлов: ${r.new}`);
  if (r.had) parts.push(r.new || r.back ? `уже были в сейфе: ${r.had} — их пропустил` : `Все эти файлы уже есть в сейфе (${r.had}) — второй раз не добавлены`);
  if (r.back) parts.push(`вернул из корзины: ${r.back}`);
  const text = parts.map(t).join(" · ");
  if (text) toast(text[0].toUpperCase() + text.slice(1));
}
async function startImport(paths) {
  if (!paths || !paths.length) return;
  const del = $("#impDelete").checked;
  if (del && !await ask(t("Удалить оригиналы после импорта? Они удалятся с диска, мимо корзины, когда уже будут лежать в сейфе."), { ok: "Импортировать и удалить", kill: true })) return;
  try { await api("/api/import", { paths, delete: del }); $("#impPath").value = ""; refresh(); }
  catch (e) { oops(e); }
}
$("#impFolder").onclick = async () => { const d = await window.pywebview.api.pick_folder(); if (d) startImport([d]); };
$("#impFiles").onclick = async () => startImport(await window.pywebview.api.pick_files());
$("#impGo").onclick = () => startImport([$("#impPath").value.trim()].filter(Boolean));
$("#impPath").onkeydown = e => { if (e.key === "Enter") $("#impGo").click(); };
$("#linksGo").onclick = async () => {
  try { await api("/api/links", { text: $("#linksText").value }); $("#linksText").value = ""; refresh(); }
  catch (e) { oops(e); }
};
