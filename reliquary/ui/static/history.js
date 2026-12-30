/* «История»: what takes the room, and what every run has brought */

let space = null;
const KIND_NAMES = { image: "Картинки", video: "Видео", gif: "Анимации", text: "Записи" };
async function loadSpace() {
  try { space = await api("/api/space"); } catch (e) { return; }
  const total = Object.values(space.sites).reduce((s, r) => s + r.bytes, 0) || 1;
  const bar = (bytes, color) => `<div class="sbar"><i style="width:${Math.max(1, Math.round(bytes / total * 100))}%;background:${color}"></i></div>`;
  const sites = Object.entries(space.sites).sort((a, b) => b[1].bytes - a[1].bytes).map(([id, r]) => {
    const s = siteMeta(id);
    return `<div class="srow"><span class="dot" style="background:${s.color}"></span><span class="nm">${esc(t(s.title))}</span>
      <span class="muted">${r.n} ${plural(r.n, "файл", "файла", "файлов")}</span><b>${fmtBytes(r.bytes)}</b>${bar(r.bytes, s.color)}</div>`;
  }).join("") || `<div class="hint">Сейф пока пуст</div>`;
  const kinds = Object.entries(space.kinds).sort((a, b) => b[1].bytes - a[1].bytes)
    .map(([k, r]) => `<span>${esc(t(KIND_NAMES[k] || k))}: <b>${fmtBytes(r.bytes)}</b> <span class="muted">(${r.n})</span></span>`).join("");
  const extra = [space.trash.n ? `${t("В корзине")}: <b>${fmtBytes(space.trash.bytes)}</b> <span class="muted">(${space.trash.n})</span>` : "",
    space.free != null ? `${t("Свободно на диске")}: <b>${fmtBytes(space.free)}</b>` : ""].filter(Boolean).map(x => `<span>${x}</span>`).join("");
  const top = space.authors.map((a, i) => `<button class="arow" data-a="${i}"><span class="nm" data-raw>${esc(a.name)}</span>
      <span class="muted">${esc(t(siteMeta(a.site).title))} · ${a.n}</span><b>${fmtBytes(a.bytes)}</b></button>`).join("")
    || `<div class="hint">Авторов пока нет</div>`;
  $("#spaceCards").innerHTML = `<div class="card"><h3>Место по сайтам</h3>${sites}
      <div class="kinds">${kinds}</div><div class="kinds">${extra}</div></div>
    <div class="card"><h3>Самые большие авторы</h3>${top}
      ${space.author_count > space.authors.length ? `<div class="hint">Показаны ${space.authors.length} из ${space.author_count}. Клик — файлы автора в галерее.</div>` : `<div class="hint">Клик — файлы автора в галерее.</div>`}</div>`;
  $$("#spaceCards .arow").forEach(b => b.onclick = () => {
    const a = space.authors[+b.dataset.a];
    showAuthor({ site: a.site, author: a.id, author_name: a.name });
  });
}

let hist = [];
async function loadHistory() {
  loadSpace();
  try { hist = (await api("/api/history")).runs; } catch (e) { oops(e); return; }
  let lastDay = null;
  $("#histList").innerHTML = hist.length ? hist.map((r, i) => {
    const ts = r.started || r.finished;
    const hdr = ts && dayKey(ts) !== lastDay ? `<div class="hday">${dayLabel(ts)}</div>` : "";
    if (ts) lastDay = dayKey(ts);
    const srcs = Object.entries(r.sources || {}).map(([k, n]) => `<span>${esc(k)} +${n}</span>`).join("");
    const notes = [r.auto ? "авто" : "", r.stopped ? "остановлено" : "", r.old ? "восстановлено по файлам" : ""].filter(Boolean).join(" · ");
    const probs = [r.failed ? `ошибок: ${r.failed}` : "", r.limited ? `пропущено по лимиту: ${r.limited}` : "",
      r.present < r.new ? `осталось ${r.present} (остальное удалено)` : ""].filter(Boolean).join(" · ");
    return hdr + `<div class="hrow${r.present ? "" : " gone"}" data-h="${i}">
      <div class="when"><b>${ts ? hhmm(ts) : "—"}</b><span>${notes}</span></div>
      <div class="srcs">${srcs || '<span class="muted">ничего нового</span>'}${probs ? `<div class="hint warn" style="width:100%">${probs}</div>` : ""}</div>
      <div class="tot"><b>+${r.new}</b><span>${plural(r.new, "файл", "файла", "файлов")} · ${fmtBytes(r.bytes)}</span></div></div>`;
  }).join("") : `<div class="empty">Скачиваний ещё не было</div>`;
  $$(".hrow").forEach(el => el.onclick = () => { const r = hist[+el.dataset.h]; if (r.present) showRun(r); });
}
