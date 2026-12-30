/* «Настройки»: numbers and switches, the look, the backup, the check, the
   password, privacy, the program itself */

/* A number or a switch (three numbers stand in «Скачать»: they are about it)
   is saved as soon as it is set: a number once the typing stops for a moment,
   or when its field is left. A button stands only beside what is typed as
   text: the proxy, the folders. */
const NUMBERS = { maxVideo: "max_video_mb", minFree: "min_free_gb", autoSync: "auto_sync_hours", autolock: "autolock_min" };
const SWITCHES = { exportGif: "export_gif", backupAuto: "backup_auto", panicMin: "panic_minimize", lockAway: "lock_away", hoverPlay: "hover_play" };
const TEXTS = { proxy: ["proxy", "proxySave"], exportDir: ["export_dir", "exportSave"], backupDir: ["backup_dir", "backupSave"] };
// -> whether it is saved
function put(patch) {
  const at = locks;
  return keep(patch).then(r => {
    if (at === locks) { renderTop(state.sync); toast("Сохранено" + (r.full_next ? FULL_NEXT : "")); }
    return true;
  }, e => { if (at === locks) oops(e); return false; });
}
const saved = {}, unsaved = {};  // by the number's field: the number as saved; the timer of a new one
async function saveNumber(id, left) {
  clearTimeout(unsaved[id]); delete unsaved[id];
  if (!state || !state.unlocked) return;
  // whole megabytes and minutes: a half must not become 0, which is «off»
  const at = locks, f = $("#" + id), was = saved[id], n = f.value === "" ? -1 : id === "maxVideo" || id === "autolock" ? Math.ceil(f.value) : +f.value;
  if (!(n >= 0) || n === was) { if (left) f.value = was; return; }
  saved[id] = n;
  const ok = await put({ [NUMBERS[id]]: n });
  if (!ok) saved[id] = was;
  if (left && at === locks) f.value = ok ? n : was;
}
// typed a moment ago, and the vault is about to close
function putTyped() { const ids = Object.keys(unsaved); ids.forEach(id => saveNumber(id, true)); return ids.length && saving; }
Object.keys(NUMBERS).forEach(id => {
  const f = $("#" + id);
  f.oninput = () => { clearTimeout(unsaved[id]); unsaved[id] = setTimeout(() => saveNumber(id), 900); };
  f.onchange = () => saveNumber(id, true);
});
Object.entries(SWITCHES).forEach(([id, key]) => {
  $("#" + id).onchange = async e => { const on = e.target.checked; if (!await put({ [key]: on })) e.target.checked = !on; };
});
async function saveText(id) {
  const at = locks, f = $("#" + id), key = TEXTS[id][0];
  if (await put({ [key]: f.value.trim() }) && at === locks) f.value = settings[key];  // as it is kept: socks5 is socks5h there
}
Object.entries(TEXTS).forEach(([id, [, button]]) => {
  $("#" + button).onclick = () => saveText(id);
  $("#" + id).onkeydown = e => { if (e.key === "Enter") saveText(id); };
});
// the wheel over the number one has just typed would change it: the page scrolls instead
addEventListener("wheel", e => { if (e.target.type === "number") e.target.blur(); }, { capture: true, passive: true });

function fillNumbers() {
  if (settings) Object.entries(NUMBERS).forEach(([id, key]) => { $("#" + id).value = saved[id] = settings[key]; });
}
function fillSettings() {
  if (!settings) return;
  fillNumbers();
  Object.entries(SWITCHES).forEach(([id, key]) => { $("#" + id).checked = settings[key]; });
  Object.entries(TEXTS).forEach(([id, [key]]) => { $("#" + id).value = settings[key]; });
  $("#theme").value = settings.theme || "coal";
  chosen("#langSeg", settings.lang || "ru");
  $("#ffmpegHint").textContent = settings.ffmpeg ? "" : "ffmpeg не найден: превью видео, ugoira и экспорт в .gif работать не будут.";
  renderAccounts();
}

// one language for every vault, like the theme; the page reloads in it
onChoice("#langSeg", async lang => {
  if (lang === (settings.lang || "ru")) return;
  try { await keep({ lang }); location.hash = "settings"; location.reload(); }
  catch (e) { oops(e); }
});

/* ---------- the look ---------- */
function applyTheme(name) {
  if (!name || document.documentElement.dataset.theme === name) return;
  document.documentElement.dataset.theme = name; drawBackdrop();
}
$("#theme").onchange = async () => {
  applyTheme($("#theme").value);
  try { await keep({ theme: $("#theme").value }); } catch (e) { oops(e); }
};

/* ---------- backup ---------- */
function renderBackup() {
  const b = state.backup, el = $("#backupStatus");
  if (b.running) { el.className = "status"; el.textContent = `Копирую… ${b.done} из ${b.total} (${fmtBytes(b.bytes)})`; }
  else if (b.error) { el.className = "status no"; el.textContent = "Бэкап не удался: " + b.error; }
  else if (state.last_backup) { el.className = "status ok"; el.textContent = `✓ Последний бэкап: ${fmtTime(state.last_backup)}` + (b.finished ? ` · скопировано ${b.copied}, удалено лишних ${b.removed}` : ""); }
  else { el.className = "status no"; el.textContent = "Бэкапа ещё не было"; }
  $("#backupNow").disabled = b.running;
}
$("#backupNow").onclick = async () => {
  try { await api("/api/backup", { dir: $("#backupDir").value.trim() }); toast("Бэкап запущен"); refresh(); }
  catch (e) { oops(e); }
};

/* ---------- vault check ---------- */
const WHY_FILE = { missing: "файл пропал", corrupt: "файл повреждён", unreadable: "файл не читается" };
const WHY_THUMB = { missing: "превью пропало", corrupt: "превью повреждено", unreadable: "превью не читается" };
function renderCheck() {
  const c = state.check, busy = c.running, copy = c.what === "backup";
  $("#chkVault").disabled = $("#chkBackup").disabled = busy;
  $("#chkStop").classList.toggle("hidden", !busy);
  const bad = c.broken_files + c.broken_thumbs, badText = `файлов — ${c.broken_files}, превью — ${c.broken_thumbs}`;
  let text = "", cls = "";
  if (!c.what) text = "";
  else if (busy) text = c.what === "repair" ? `Чиню… ${c.done} из ${c.total}` : `Проверяю ${copy ? "бэкап" : "сейф"}… ${c.done} из ${c.total} (${fmtBytes(c.bytes)})`;
  else if (c.error) { cls = "no"; text = "Проверка не удалась: " + c.error; }
  else if (c.stop) { cls = "no"; text = `Проверка остановлена на ${c.done} из ${c.total}` + (bad ? ` · повреждено: ${badText}` : ""); }
  else if (c.what === "repair") { cls = bad ? "no" : "ok"; text = bad ? `Починено: ${c.fixed} · не удалось починить: ${badText}` : `✓ Починено: ${c.fixed} · сейф цел`; }
  else if (bad) { cls = "no"; text = `${copy ? "В бэкапе повреждено" : "Повреждено"}: ${badText}`; }
  else { cls = c.behind ? "no" : "ok"; text = `✓ ${copy ? "Бэкап цел" : "Сейф цел"}: прочитано файлов и превью — ${c.total} (${fmtBytes(c.bytes)}) · ${fmtTime(c.finished)}`; }
  if (!busy && copy && c.behind && !c.error) text += ` · в бэкапе нет новых файлов: ${c.behind} — сделай бэкап`;
  $("#chkStatus").className = "status " + cls; $("#chkStatus").textContent = text;
  setHtml($("#chkList"), busy && c.what !== "repair" ? "" : c.broken.map(b => `<div><span data-raw>${esc(b.name || b.key)}</span> · ${esc(siteMeta(b.site).title)}<small>${(b.part === "thumb" ? WHY_THUMB : WHY_FILE)[b.why] || esc(b.why)}${b.trashed ? " · в корзине" : ""}</small></div>`).join("")
    + (bad > c.broken.length && !busy ? `<div class="muted">…и ещё ${bad - c.broken.length}</div>` : ""));
  const act = !busy && bad > 0 && !c.error;
  $("#chkActs").classList.toggle("hidden", !act);
  $("#chkForget").classList.toggle("hidden", copy || !c.broken_files);
  $("#chkRepair").textContent = copy ? "Починить бэкап" : "Починить";
  $("#chkHint").classList.toggle("hidden", !act);
  $("#chkHint").textContent = copy ? "«Починить бэкап» заново скопирует повреждённые файлы из сейфа."
    : "«Починить» берёт целые копии из бэкапа, а превью делает заново. «Убрать повреждённые» убирает из сейфа то, что починить не удалось: при следующем скачивании эти файлы скачаются снова.";
  const orph = !busy && c.what === "vault" && c.orphans > 0;
  $("#chkOrph").classList.toggle("hidden", !orph);
  if (orph) $("#chkOrphText").textContent = `На диске есть лишние файлы, которых нет в списке сейфа: ${c.orphans} (${fmtBytes(c.orphan_bytes)}). Обычно это остатки прерванного скачивания.`;
}
async function check(action, done) {
  try { const r = await api("/api/check", { action }); if (done) toast(done(r)); await refresh(); }
  catch (e) { oops(e); }
}
$("#chkVault").onclick = () => check("vault");
$("#chkBackup").onclick = () => check("backup");
$("#chkStop").onclick = () => check("stop");
$("#chkRepair").onclick = () => check("repair", r => r.backup ? "Копирую повреждённые файлы в бэкап заново" : "Чиню…");
$("#chkForget").onclick = async () => {
  if (await ask(t("Убрать из сейфа повреждённые файлы? При следующем скачивании они скачаются заново; файлы, добавленные с компьютера, придётся импортировать снова."), { ok: "Убрать", kill: true }))
    check("forget", r => `Убрано повреждённых: ${r.done}`);
};
$("#chkOrphDel").onclick = async () => { if (await ask(t("Удалить с диска лишние файлы? В списке сейфа их нет, открыть их нельзя."), { ok: "Удалить", kill: true })) check("orphans", r => `Удалено лишних файлов: ${r.done}`); };

/* ---------- the password ---------- */
$("#pwChange").onclick = async () => {
  if ($("#pwNew").value !== $("#pwNew2").value) { toast("Новые пароли не совпадают", true); return; }
  const rekey = $("#pwRekey").checked;
  if (rekey && !await ask(t("Перешифровать все файлы новым ключом? Это долго: весь сейф читается и записывается заново, и следующий бэкап скопирует всё снова. Прерывать можно — продолжится после следующего входа."), { ok: "Перешифровать" })) return;
  try {
    await api("/api/password", { old: $("#pwOld").value, new: $("#pwNew").value, rekey });
    $("#pwOld").value = $("#pwNew").value = $("#pwNew2").value = ""; $("#pwRekey").checked = false;
    toast(rekey ? "Пароль изменён, началась перешифровка" : "Пароль изменён"); refresh();
  } catch (e) { oops(e); }
};

/* ---------- re-encryption (starts with a password change) ---------- */
function renderRekey() {
  const r = state.rekey, el = $("#rekeyStatus"), open = r.running || r.pending;
  const show = open || r.ok || !!r.error;
  el.classList.toggle("hidden", !show);
  $("#rekeyActs").classList.toggle("hidden", !open);
  $("#rekeyGo").classList.toggle("hidden", r.running || !r.pending);
  $("#rekeyStop").classList.toggle("hidden", !r.running);
  $("#pwChange").disabled = open;
  if (!show) return;
  let text, cls = "";
  if (r.running) text = `Перешифровка: ${r.done} из ${r.total}. Смотреть файлы можно, а скачивание и бэкап подождут.`;
  else if (r.pending) { cls = " no"; text = "Перешифровка не закончена" + (r.error ? ": " + r.error : r.total ? ` (${r.done} из ${r.total})` : "") + " — нажми «Продолжить»."; }
  else if (r.error) { cls = " no"; text = "Перешифровка: " + r.error; }
  else { cls = " ok"; text = "✓ Все файлы перешифрованы новым ключом" + (r.skipped ? ` (повреждённых пропущено: ${r.skipped})` : "") + ". Сделай бэкап: старая копия открывается только старым паролем."; }
  el.className = "status" + cls; el.textContent = text;
}
$("#rekeyGo").onclick = async () => { try { await api("/api/rekey", { action: "resume" }); refresh(); } catch (e) { oops(e); } };
$("#rekeyStop").onclick = async () => { try { await api("/api/rekey", { action: "stop" }); toast("Останавливаю после текущего файла…"); refresh(); } catch (e) { oops(e); } };

/* ---------- privacy ---------- */
// «Журнал соединений»: every address the app contacted this launch, and whose it is
async function loadNetlog() {
  let r;
  try { r = await api("/api/netlog"); } catch (e) { return; }
  const rows = r.hosts.map(h => `<tr><td class="host">${esc(h.host)}</td>
    <td>${h.owner ? `<span>${esc(h.owner)}</span>` : '<span class="warn">не узнан</span>'}${h.how !== "сеть" ? ` · <span>${esc(h.how)}</span>` : ""}</td>
    <td class="n">${h.count}</td><td class="n">${hhmm(h.last)}</td></tr>`).join("");
  const refused = r.hosts.some(h => h.how === "заблокировано")
    ? `<div class="hint" style="margin-top:8px">«Заблокировано» — туда ничего не ушло: движок окна (WebView2, часть Windows) попробовал выйти в сеть, а Reliquary его не пустил.</div>` : "";
  $("#netLog").innerHTML = rows
    ? `<table class="ntab"><tr><th>Адрес</th><th>Чей</th><th class="n">Раз</th><th class="n">Последний</th></tr>${rows}</table>${refused}`
    : `<div class="hint">Пока ни одного соединения: с этим сейфом приложение ещё никуда не обращалось.</div>`;
  $("#netSince").textContent = `С ${hhmm(r.since)}. Журнал только в памяти: пропадает при закрытии программы и когда открывают другой сейф.`;
}
$("#netRefresh").onclick = loadNetlog;

/* ---------- the program ---------- */
// «О программе»: the app's version and what it is built from
async function loadAbout() {
  let a;
  try { a = await api("/api/about"); } catch (e) { return; }
  $("#aboutVer").textContent = a.version;
  $("#aboutData").textContent = a.data || "";
  const rows = [...a.parts.map(p => [p.name, p.what, loaderVersion(a.loaders, p)]), ["ffmpeg", "обработка видео", a.ffmpeg || "не найден"], ["Python", "на нём написано приложение", a.python]];
  showLoaders(a.loaders);
  // «Поддержать»: only once there is somewhere to go
  const sup = a.support || [];
  $("#supportCard").classList.toggle("hidden", !sup.length);
  $("#supportLinks").replaceChildren(...sup.map(s => {
    const b = document.createElement("button");
    b.textContent = s.name;
    b.onclick = () => api("/api/open", { url: s.url }).catch(oops);
    return b;
  }));
  $("#aboutParts").innerHTML = `<table class="ntab">${rows.map(([n, w, v]) => `<tr><td>${esc(n)}</td><td class="muted">${esc(w)}</td><td class="n">${esc(v || "—")}</td></tr>`).join("")}</table>`;
}

// gallery-dl / yt-dlp: the version in use, and what comes after a restart
function loaderVersion(l, p) {
  const s = l && l[p.name];
  if (!s) return p.version;
  if (l.reset && s.updated) return t(`${s.version} · встроенный вернётся после перезапуска`);
  if (s.next) return t(`${s.version} · после перезапуска: ${s.next}`);
  return s.updated ? t(`${s.version} · обновлён`) : p.version;
}
function showLoaders(l) {
  const any = l && Object.values(l).some(s => s && (s.updated || s.next));
  $("#loadersReset").classList.toggle("hidden", !any || !!(l && l.reset));
}

$("#loadersGo").onclick = async () => {
  const b = $("#loadersGo"), info = $("#loadersInfo");
  b.disabled = true; info.textContent = t("Проверяю PyPI…");
  try {
    const r = await api("/api/loaders", { action: "update" });
    info.innerHTML = r.rows.map(x => esc(t(x.status === "staged" ? `${x.name}: ${x.was || "—"} → ${x.latest}, заработает после перезапуска`
      : x.status === "fresh" ? `${x.name}: уже свежий (${x.latest})` : `${x.name}: не вышло — ${x.error}`))).join("<br>");
    loadAbout();
  } catch (e) { info.textContent = ""; oops(e); }
  finally { b.disabled = false; }
};
$("#loadersReset").onclick = async () => {
  try {
    await api("/api/loaders", { action: "reset" });
    $("#loadersInfo").textContent = "";
    toast("Встроенные загрузчики вернутся после перезапуска");
    loadAbout();
  } catch (e) { oops(e); }
};

// «Проверить обновления»: the program itself (reliquary/update.py)
let upd = null;
$("#updGo").onclick = async () => {
  const b = $("#updGo"), info = $("#updInfo");
  b.disabled = true; info.textContent = t("Спрашиваю GitHub…"); $("#updNew").classList.add("hidden");
  try {
    upd = await api("/api/update", { action: "check" });
    info.textContent = t(!upd.version ? "Выпусков пока нет" : upd.newer ? "" : `У тебя самая новая версия (${upd.current})`);
    if (!upd.newer) return;
    const own = upd.kind !== "page";
    $("#updTitle").textContent = t(`Вышла версия ${upd.version}, у тебя ${upd.current}`);
    $("#updNotes").textContent = upd.notes;
    $("#updStart").classList.toggle("hidden", !own);
    $("#updPage").classList.toggle("primary", !own);
    $("#updState").textContent = own ? "" : t("Скачай её со страницы выпуска и поставь поверх — сейфы останутся на месте.");
    $("#updNew").classList.remove("hidden");
  } catch (e) { info.textContent = ""; oops(e); }
  finally { b.disabled = false; }
};
$("#updPage").onclick = () => upd && api("/api/open", { url: upd.page }).catch(oops);
$("#updStop").onclick = () => api("/api/update", { action: "stop" }).catch(oops);
$("#updStart").onclick = async () => {
  if (!upd) return;
  const v = upd.version;
  if (!await ask(t(`Обновить до версии ${v}? Программа скачает её, проверит подпись автора, закроется и откроется уже новой. Сейфы останутся на месте, пароль нужно будет ввести снова.`), { ok: "Установить" })) return;
  try { await api("/api/update", { action: "start" }); } catch (e) { oops(e); return; }
  updWatch();
};
async function updWatch() {
  const say = text => { $("#updState").textContent = text; };
  const working = on => { $("#updStart").disabled = $("#updGo").disabled = on; $("#updStop").classList.toggle("hidden", !on); };
  working(true);
  for (;;) {
    let s;
    try { s = await api("/api/update", { action: "state" }); } catch (e) { return; }  // the program has closed
    if (s.stage === "restart") {
      $("#updStop").classList.add("hidden");
      say(t("Подпись верна. Закрываюсь и ставлю новую версию…"));
    } else if (s.stage === "download") {
      say(t(s.total ? `Скачиваю: ${fmtBytes(s.done)} из ${fmtBytes(s.total)}` : `Скачиваю: ${fmtBytes(s.done)}`));
    } else {
      working(false);
      say(s.stage === "error" ? t(`Обновить не вышло: ${s.error}`) : "");
      return;
    }
    await sleep(400);
  }
}
