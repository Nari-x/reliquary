/* «Аккаунты»: the sites, their accounts, logins by hand and in a window */

// the sites are tiles; the chosen one shows its accounts and the way in
let accSite = "";    // the chosen site
let accEdit = null;  // id of the account in the form; null = adding a new one

// the site turned the login down (a run or «Проверить вход» saw it): it is over,
// or the site first wants something of its owner, and says what
const loginDead = a => !!(a.login && !a.login.ok);
const loginOver = a => loginDead(a) && a.login.why.startsWith("сайт не принял вход");
const loginWord = a => a.problem ? "Нет входа" : loginOver(a) ? "Вход устарел" : "Вход не работает";
const byWindow = site => !!window.pywebview && siteMeta(site).login !== "fields";
// under the account's name: what's missing, a dead login, or that it works
function loginNote(a) {
  const l = a.login, off = a.on ? "" : " · выключен в «Скачать»";
  if (a.problem) return `<small class="no">${esc(a.problem)}</small>`;
  if (loginDead(a)) return `<small class="no">${loginOver(a) ? "Вход устарел" : esc(l.why)} · ${esc(fmtTime(l.at))}</small>`;
  if (l) return `<small>✓ Вход работает · ${esc(fmtTime(l.at))}${off}</small>`;
  return `<small>✓ Вход задан${off}</small>`;
}
function renderAccounts() {
  if (!state || !settings) return;
  const accs = settings.accounts || [], bad = accs.filter(a => a.problem || loginDead(a));
  const busy = !!(state.sync && state.sync.running);
  const sites = state.sites.filter(s => !s.local);
  if (!sites.some(s => s.id === accSite)) {  // first look: where a login is needed
    accSite = ((bad[0] || accs[0] || {}).site) || sites[0].id; accEdit = null; renderAccForm(); return;
  }
  setHtml($("#accSites"), sites.map(s => {
    const mine = accs.filter(a => a.site === s.id), no = mine.some(a => bad.includes(a));
    return `<button type="button" data-site="${s.id}" aria-pressed="${s.id === accSite}"${no ? ' title="Вход не работает"' : ""}>${siteIcon(s)}<span>${esc(s.title)}</span>${mine.length ? `<small${no ? ' class="no"' : ""}>${mine.length}</small>` : ""}</button>`;
  }).join(""));
  const mine = accs.filter(a => a.site === accSite).sort((a, b) => bad.includes(b) - bad.includes(a));
  setHtml($("#accList"), mine.map(a => `<div class="acc-row${a.on ? "" : " off"}">
      <span class="nm"><span data-raw>${accName(a)}</span>${loginNote(a)}</span><span class="acts">
      ${a.problem || loginOver(a) ? fixButton(a) : `<button data-acc-check="${a.id}" ${busy ? "disabled" : ""} title="Дойти до первого файла, ничего не скачивая">Проверить вход</button>`}
      <button data-acc-edit="${a.id}" aria-pressed="${a.id === accEdit}">Изменить</button>
      <button class="danger" data-acc-del="${a.id}" title="Удалить аккаунт">✕</button></span></div>`).join(""));
}
// a login that has to be done again: at once where the site's page can open
// in a window; elsewhere the account's form
const fixButton = a => byWindow(a.site) ? `<button class="primary" data-acc-login="${a.id}">Войти</button>`
  : `<button class="primary" data-acc-edit="${a.id}">Исправить</button>`;
function renderAccForm() {
  const acc = accEdit && (settings.accounts || []).find(a => a.id === accEdit);
  if (!acc) accEdit = null; else accSite = acc.site;
  const s = siteMeta(accSite), win = byWindow(s.id), more = (settings.accounts || []).some(a => a.site === s.id);
  $("#accTitle").innerHTML = `${siteIcon(s)}<span>${esc(s.title)}</span>`;
  $("#accAdd").innerHTML = acc ? `<span>Изменить</span> · <span data-raw>${accName(acc)}</span>` : more ? "Ещё один аккаунт" : "Вход";
  $("#accLabelRow").classList.toggle("hidden", !acc);
  $("#accLabel").value = acc ? acc.label || "" : "";
  $("#winEasy").classList.toggle("hidden", !win);
  $("#winNoApp").classList.toggle("hidden", win || s.login === "fields");
  $("#winLogin").textContent = acc ? "Войти заново" : `Войти в ${s.title}`;
  $("#winHint").textContent = `Откроется страница ${s.title}. Войди как обычно, окно закроется само. Пароль видит только сайт: программа забирает из окна готовый вход и хранит его в сейфе.`;
  $("#winHint2").innerHTML = s.id === "youtube" ? "Google может не пустить из такого окна. Тогда вставь cookies.txt вручную."
    : "Если вход через Google или Apple не сработает, войди по почте и паролю." + (more && !acc ? " <span>Окно каждый раз чистое: можно войти в другой аккаунт.</span>" : "");
  // by hand: a fold where a window does it, the only way elsewhere
  const hand = $("#accManual"), form = s.login !== "window";
  hand.classList.toggle("hidden", !form);
  hand.classList.toggle("only", !win);
  hand.open = !win || !!(acc && acc.problem);
  $("#pxManual").classList.toggle("hidden", s.id !== "pixiv");
  $("#pxManual").open = !win;
  $("#accSave").textContent = acc ? "Сохранить" : "Добавить";
  $("#accSave").classList.toggle("primary", !win);
  $("#accCancel").classList.toggle("hidden", !acc);
  $("#accFields").innerHTML = !form ? "" : s.fields.map(f => {
    const val = acc && !f.secret ? acc.fields[f.key] || "" : "";
    const ph = f.secret ? (acc && acc.has[f.key] ? "Сохранено — пусто = не менять" : "Вставь значение") : "";
    const input = f.text ? `<textarea data-f="${f.key}" placeholder="${ph}" spellcheck="false"></textarea>`
      : `<input type="${f.secret ? "password" : "text"}" data-f="${f.key}" value="${esc(val)}" placeholder="${ph}" autocomplete="off">`;
    return `<div class="field"><span>${esc(f.label)}</span>${input}${f.hint ? `<div class="hint">${esc(f.hint)}</div>` : ""}</div>`;
  }).join("");
  $("#accNote").textContent = (acc && acc.has.cookies_count ? `Сохранено кук: ${acc.has.cookies_count}. ` : "") + (s.note || "");
  winState();
  renderAccounts();
}
$("#accSites").addEventListener("click", e => {
  const b = e.target.closest("[data-site]");
  if (!b) return;
  accSite = b.dataset.site; accEdit = null; renderAccForm();
  const now = $(`#accSites [data-site="${accSite}"]`);  // drawn anew: keep the focus
  if (now) now.focus();
});
$("#accLabelSave").onclick = async () => {
  if (accEdit && await accountsCall({ action: "rename", id: accEdit, label: $("#accLabel").value })) { toast("Сохранено"); renderAccForm(); }
};
$("#accLabel").onkeydown = e => { if (e.key === "Enter") $("#accLabelSave").click(); };
$("#accCancel").onclick = () => { accEdit = null; renderAccForm(); };
async function accountClick(e) {
  const chk = e.target.closest("[data-acc-check]");
  if (chk) {
    try { await api("/api/login_check", { id: chk.dataset.accCheck }); toast("Проверяю вход — ход проверки во вкладке «Скачать»"); openLog(true); refresh(); }
    catch (err) { oops(err); }
    return;
  }
  const again = e.target.closest("[data-acc-login]");
  if (again) { const a = settings.accounts.find(x => x.id === again.dataset.accLogin); if (a) winLogin(a.site, a.id); return; }
  const ed = e.target.closest("[data-acc-edit]"), del = e.target.closest("[data-acc-del]");
  if (ed) { editAccount(ed.dataset.accEdit === accEdit ? null : ed.dataset.accEdit); return; }
  if (!del) return;
  const a = settings.accounts.find(x => x.id === del.dataset.accDel);
  if (!a || !await ask(t(`Удалить аккаунт ${siteMeta(a.site).title} · ${a.name}? Вход забудется, скачанные файлы останутся.`), { ok: "Удалить", kill: true })) return;
  if (await accountsCall({ action: "remove", id: a.id })) { if (accEdit === a.id) accEdit = null; renderAccForm(); }
}
$("#accList").addEventListener("click", accountClick);
function editAccount(id) {
  accEdit = id; renderAccForm();
  if (id) $("#accForm").scrollIntoView({ block: "nearest" });
}
$("#accSave").onclick = async () => {
  const fields = {};
  $$("#accFields [data-f]").forEach(el => fields[el.dataset.f] = el.value);
  const body = accEdit ? { action: "update", id: accEdit, fields } : { action: "add", site: accSite, fields };
  if (await accountsCall(body)) { toast(accEdit ? "Сохранено" : "Аккаунт добавлен"); accEdit = null; renderAccForm(); }
};
async function accountsCall(body) {
  try { const r = await api("/api/accounts", body); settings = r.settings; return true; }
  catch (e) { oops(e); $("#siteCards").dataset.html = ""; return false; }
  finally { renderAccounts(); renderSiteCards(); renderSiteFilter(); }
}
$("#pxStart").onclick = () => api("/api/pixiv/start", {}).then(() => toast("Открыл вход в браузере. Не забудь заранее F12 → Network")).catch(oops);
$("#pxSend").onclick = async () => {
  try { const r = await api("/api/pixiv/code", { code: $("#pxCode").value }); settings = r.settings; $("#pxCode").value = ""; accEdit = null; renderAccounts(); renderAccForm(); toast("Pixiv: вход выполнен"); }
  catch (e) { oops(e); }
};

/* ---------- a login in a window ---------- */
// the site's own login page in an app window (login_window.py)
let winWait = null;  // {site, acc}: the login whose window is open
function winState(text) {
  const mine = winWait && winWait.site === accSite;
  $("#winState").textContent = text || (mine ? "Жду вход в открытом окне…" : "");
}
async function winLogin(site, acc = null) {
  if (winWait) {  // one window at a time: it comes to the front
    if (winWait.site !== site || winWait.acc !== acc) toast(`Сначала закончи вход в ${siteMeta(winWait.site).title} или закрой его окно`, true);
    window.pywebview.api.login(winWait.site, winWait.acc).catch(() => {});
    return;
  }
  winWait = { site, acc };
  winState();
  try { await window.pywebview.api.login(site, acc); }
  catch (e) { winWait = null; winState(); toast(String(e.message || e), true); return; }
  // until the window is done with, or half an hour; null: no answer this time
  const from = Date.now();
  let now;
  do {
    await sleep(1000);
    now = await api("/api/state").then(s => s.login || {}, () => null);
  } while ((!now || (now.site === site && now.state === "waiting")) && Date.now() - from < 30 * 60000);
  winWait = null;
  winState(now && now.state === "cancelled" && accSite === site ? "Окно закрыто, вход не закончен" : "");
  if (now && now.site === site) winDone(now);
}
async function winDone({ site, state: how, msg, acc, nick, name, other }) {
  if (how === "error") toast(msg, true);
  if (how !== "ok") return;
  await refresh();
  // nick: the site didn't say who this is, the user has to
  accSite = site; accEdit = nick ? acc : null; renderAccForm();
  const title = siteMeta(site).title, who = name ? ` (${name})` : "";
  if (nick) {
    openView("accounts");
    $("#accManual").open = true;
    const f = $("#accFields input[type=text]"); if (f) f.focus();
    toast(`${title}: вход выполнен, но ник узнать не вышло. Впиши его сюда`);
  } else toast(other ? `${title}: вошёл другой аккаунт${who}, он добавлен отдельно` : `${title}: вход выполнен${who}`);
}
$("#winLogin").onclick = () => winLogin(accSite, accEdit);
