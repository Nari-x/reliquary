/* The editor of a record, in the viewer. What a record is made of: records.js.

   sheet.lines are what is written, its box only shows them. The engine moves the
   caret and marks words; what is typed, erased or pasted changes the lines, and
   those that are others now are drawn anew */
let sheet = null;  // of the record that is open
const TOOLS = [
  ["# ", "Заголовок", `<path d="M6.5 5v14M17.5 5v14M6.5 12h11"/>`],
  ["**", "Жирный (Ctrl+B)", `<path d="M7.5 5h5.6a3.5 3.5 0 0 1 0 7H7.5zM7.5 12h6.6a3.5 3.5 0 0 1 0 7H7.5z"/>`],
  ["- ", "Список", `<path d="M9.5 6.5h10M9.5 12h10M9.5 17.5h10M4.8 6.5h.01M4.8 12h.01M4.8 17.5h.01"/>`],
  ["[ ] ", "Список дел", `<use href="#icon-picked"/>`],
  ["![]", "Картинка из сейфа", `<use href="#icon-picture"/>`],
];
function sheetOf(it) {
  const page = document.createElement("div"), lines = (it.draft ?? it.text).split("\n"), end = endOf(lines, lines.length - 1);
  page.className = "rec-page";
  page.innerHTML = `<div class="rec-bar" role="toolbar" aria-label="Оформление">${TOOLS.map(([mark, title, icon]) =>
    `<button data-mark="${mark}" title="${title}" aria-label="${title}">${svg(icon)}</button>`).join("")}<span class="said"></span></div>
    <div class="rec-pick hidden"><input type="text" autocomplete="off" spellcheck="false" placeholder="Поиск: автор, текст, теги, заметки"><div class="found" data-raw></div></div>
    <div id="lbRec" class="rec-text" role="textbox" aria-multiline="true" data-raw></div>
    <button class="rec-cut hidden" title="Убрать из записи" aria-label="Убрать из записи">${svg(`<use href="#icon-x"/>`)}</button>`;
  const q = s => page.querySelector(s), box = q("#lbRec"), bar = q(".rec-bar");
  // at: what is marked, or twice where the caret is; bold: is what is typed next
  sheet = { it, lines, box, bar, picker: q(".rec-pick"), said: q(".said"), at: [end, end], bold: null, undo: [], redo: [], last: null, timer: 0 };
  box.dataset.hint = t("Текст записи…");
  drawSheet();
  box.addEventListener("click", sheetClick);
  if (it.trashed) { bar.remove(); return page; }  // only to be read
  box.contentEditable = "true";
  wireText(box); wirePicker(); wireCut(page);
  bar.addEventListener("mousedown", e => e.preventDefault());  // the words stay marked
  bar.addEventListener("click", e => { const b = e.target.closest("button"); if (b) useTool(b.dataset.mark); });
  if (isNew(it)) setTimeout(() => box.focus(), 0);
  return page;
}
function wireText(box) {
  box.addEventListener("beforeinput", typed);
  box.addEventListener("input", e => { if (!e.isComposing) readBack(); });
  box.addEventListener("compositionend", readBack);
  box.addEventListener("keydown", sheetKeys);
  box.addEventListener("blur", () => { if (sheet) saveSheet(); });
  box.addEventListener("dragstart", e => e.preventDefault());
  box.addEventListener("mousedown", e => { sheet.bold = null; if (boxAt(e)) e.preventDefault(); });
  box.addEventListener("copy", carry);
  box.addEventListener("cut", e => { if (carry(e)) change(erase); });
  box.addEventListener("paste", e => { e.preventDefault(); pasteIn(e.clipboardData.getData("text/plain")); });
}
// another file is looked at, or the viewer is closed
function leaveSheet() { if (sheet) { saveSheet(); sheet = null; } }

function drawSheet() {
  const { box, lines, it } = sheet;
  if (lineOf(lines.at(-1)).key) lines.push("");  // there is where to write after a picture
  const had = [...box.children], [a, z] = alike(had.map(el => el._src), lines);
  const old = had.slice(a, had.length - z), next = had[had.length - z] || null;
  lines.slice(a, lines.length - z).forEach((src, i) => drawLine(old[i] || box.insertBefore(document.createElement("div"), next), src, it.pics));
  old.slice(lines.length - z - a).forEach(el => el.remove());
  box.classList.toggle("blank", lines.length === 1 && !lines[0]);
}

/* ---------- the caret ---------- */
// places, and how the page tells them: a node and an offset in it
function placeOf(node, offset) {
  const { box, lines } = sheet;
  if (node === box) return offset < lines.length ? { line: offset, at: 0 } : endOf(lines, lines.length - 1);
  let el = node;
  while (el.parentNode !== box) el = el.parentNode;
  const line = [...box.childNodes].indexOf(el), before = document.createRange();
  if (lineOf(lines[line] ?? "").key) return { line, at: node === el && offset ? 1 : 0 };
  before.setStart(el, 0); before.setEnd(node, offset);
  return { line, at: before.toString().length };
}
function nodeAt({ line, at }) {
  const el = sheet.box.children[line], letters = lettersIn(el);
  if (lineOf(sheet.lines[line]).key) return [el, at];
  for (const n of letters) { if (at <= n.length) return [n, at]; at -= n.length; }
  return letters.length ? [letters.at(-1), letters.at(-1).length] : [el, 0];
}
const placesOf = r => [placeOf(r.startContainer, r.startOffset), placeOf(r.endContainer, r.endOffset)];
// what is marked, or where the caret is; the focus elsewhere: where it was
function marked() {
  const s = getSelection(), r = s.rangeCount && s.getRangeAt(0), { box } = sheet;
  if (r && box.contains(r.startContainer) && box.contains(r.endContainer)) sheet.at = placesOf(r);
  return sheet.at;
}
function setCaret(a, b = a) {
  const { box } = sheet, s = getSelection();
  if (document.activeElement !== box) box.focus({ preventScroll: true });
  s.setBaseAndExtent(...nodeAt(a), ...nodeAt(b)); sheet.at = [a, b];
  const seen = box.getBoundingClientRect(), r = s.getRangeAt(0).getClientRects()[0] || box.children[a.line].getBoundingClientRect();
  box.scrollTop += r.top < seen.top + 12 ? r.top - seen.top - 12 : Math.max(0, r.bottom - seen.bottom + 12);
}
document.addEventListener("selectionchange", () => { if (sheet && document.activeElement === sheet.box) { marked(); drawBar(); } });

/* ---------- what is written ----------
   One change: how(lines, a, b) does it. what: several of a kind in a row
   (typing) are taken back in one step */
const RECORD_MAX = 100000;  // api/records.py
const sizeOf = lines => lines.reduce((n, src) => n + src.length + 1, -1);
function change(how, what = "", places = marked()) {
  const { lines } = sheet, was = [...lines], to = [how(lines, ...places)].flat();
  if (sizeOf(lines) > RECORD_MAX && sizeOf(lines) > sizeOf(was)) {
    sheet.lines = was; toast(`Запись длиннее ${RECORD_MAX} знаков`, true);
    return setCaret(...places);
  }
  keepStep(was, places, what); drawSheet(); setCaret(...to); drawBar(); saveSoon();
}
function keepStep(lines, at, what = "") {
  const now = Date.now(), { undo, last } = sheet;
  if (!what || !last || last.what !== what || now - last.at > 1000) undo.push({ lines, at });
  if (undo.length > 300) undo.shift();
  sheet.last = { what, at: now }; sheet.redo = [];
}
function stepBack(from, to) {
  const step = from.pop();
  if (!step) return;
  to.push({ lines: sheet.lines, at: marked() });
  sheet.lines = step.lines; sheet.last = null;
  drawSheet(); setCaret(...step.at); drawBar(); saveSoon();
}
// other ways to begin a line: written by hand they come out like the button does
const ALIKE = { "*": "- ", "[]": "[ ] ", "[X]": "[x] ", "[\u0445]": "[x] " };  // the last is the Russian «х»
const typeIn = text => (lines, a, b) => {
  const src = lines[a.line], other = text === " " && samePlace(a, b) && !lineOf(src).mark && ALIKE[seenIn(src).slice(0, a.at)];
  if (other) return typeOver(lines, { line: a.line, at: 0 }, b, other);
  const bold = sheet.bold ?? boldAt(lines, samePlace(a, b) ? a : { line: a.line, at: a.at + 1 });
  const to = typeOver(lines, a, b, bold ? `**${text}**` : text);
  // the marks are closed by hand: the next letter is a plain one
  sheet.bold = !bold && boldAt(lines, to) ? false : null;
  return to;
};
function pasteIn(text, places) {
  sheet.bold = null;
  text = text.replace(/\r\n?/g, "\n").replace(/[\0-\x08\x0b-\x1f\x7f]/g, "");
  if (text) change((lines, a, b) => typeOver(lines, a, b, text), "", places);
}
function typed(e) {
  if (e.isComposing || /Composition/.test(e.inputType)) return;  // it can't be stopped: read when it is done
  e.preventDefault();
  if (picking()) pickerOpen(false);
  const kind = e.inputType, [at, to] = marked(), range = e.getTargetRanges()[0];
  if (kind === "insertText") change(typeIn(e.data), "typing");
  else if (/^insert(Paragraph|LineBreak)$/.test(kind)) change(newLine);
  // a word put right, a text dropped here: its place is not where the caret is
  else if (/^insert/.test(kind)) pasteIn(e.data || e.dataTransfer && e.dataTransfer.getData("text/plain") || "", range && placesOf(range));
  else if (/^delete/.test(kind)) {
    // at the start of a point or a heading its look goes first
    const look = /Backward$/.test(kind) && samePlace(at, to) && !at.at && lineOf(sheet.lines[at.line]).mark;
    if (look) change((lines, a) => { lines[a.line] = lineOf(lines[a.line]).words; return a; });
    else if (range && !samePlace(...placesOf(range))) change(erase, "erasing", placesOf(range));
  }
}
// what the engine wrote by itself: a letter made of several keys, for one
function readBack() {
  if (!sheet) return;
  const { box, lines } = sheet, now = [];
  let at = marked();
  for (const el of [...box.childNodes]) {
    const own = el._src != null, src = own ? el._src : "", { key, mark, words } = lineOf(src);
    const text = el.textContent, seen = key ? "" : seenIn(src), runs = runsOf(words), [a, z] = alike(seen, text);
    if (!own) el.remove(); else if (text !== seen) el._src = el._shape = null;  // drawn anew
    if (text === seen) { if (own) now.push(src); continue; }
    if (key) {  // beside a picture: a line of its own
      const after = !!el.firstChild._key;
      now.push(...after ? [src, text] : [text, src]); at = [endOf(now, now.length - (after ? 1 : 2))]; continue;
    }
    const more = { text: text.slice(a, text.length - z), bold: boldIn(runs, a) };
    now.push(mark + wordsOf([...cutRuns(runs, 0, a), ...(more.text ? [more] : []), ...cutRuns(runs, seen.length - z)]));
  }
  sheet.lines = now.length ? now : [""];
  if (now.join("\n") !== lines.join("\n")) { keepStep(lines, at, "typing"); saveSoon(); }
  const inside = p => p.line < sheet.lines.length ? p : endOf(sheet.lines, sheet.lines.length - 1);
  drawSheet(); setCaret(...at.map(inside)); drawBar();
}
function sheetKeys(e) {
  if (e.isComposing) return;
  const ctrl = e.ctrlKey && !e.altKey;
  if (/^(Arrow|Home|End|Page)/.test(e.key)) sheet.bold = null;
  if (e.key === "Escape") sheet.box.blur();
  if (!ctrl) return;
  if (e.code === "KeyS") saveSheet();
  else if (e.code === "KeyY" || e.code === "KeyZ" && e.shiftKey) stepBack(sheet.redo, sheet.undo);
  else if (e.code === "KeyZ") stepBack(sheet.undo, sheet.redo);
  else if (e.code === "KeyB") useTool("**");
  else if (e.key === "Enter") tickLine(marked()[0].line);
  else return;
  e.preventDefault();
}
// to the clipboard, with the marks -> whether there was anything
function carry(e) {
  const [a, b] = marked();
  if (samePlace(a, b)) return false;
  e.preventDefault(); e.clipboardData.setData("text/plain", textBetween(sheet.lines, a, b));
  return true;
}

/* ---------- the tools ---------- */
function useTool(mark) {
  if (mark === "![]") return pickerOpen(!picking());
  const [a, b] = marked();
  if (mark !== "**") return change((lines, a, b) => markLines(lines, a, b, mark));
  if (!samePlace(a, b)) return change(boldBetween);
  sheet.bold = !(sheet.bold ?? boldAt(sheet.lines, a)); setCaret(a); drawBar();  // for what is typed next
}
function drawBar() {
  const { lines, bar, bold } = sheet, [a, b] = marked(), { mark } = lineOf(lines[a.line] ?? "");
  const on = { "**": bold ?? boldAt(lines, samePlace(a, b) ? a : { line: a.line, at: a.at + 1 }), "![]": picking() };
  for (const el of bar.querySelectorAll("button")) el.classList.toggle("on", on[el.dataset.mark] ?? el.dataset.mark[0] === mark[0]);
}
// a thing to do under the mouse, if it is on its box
function boxAt(e) {
  const el = e.target.closest(".ln.todo");
  return el && e.clientX - el.getBoundingClientRect().left < 26 ? el : null;
}
// the caret stays where it is: it may be in another line, or nowhere
function tickLine(line) {
  const was = [...sheet.lines];
  tick(sheet.lines, line);
  if (sheet.lines[line] !== was[line]) { keepStep(was, marked()); drawSheet(); saveSoon(); }
}
function sheetClick(e) {
  const box = boxAt(e), link = e.target.closest("a"), im = e.target.closest(".ln.pic > *"), { it } = sheet;
  if (picking()) pickerOpen(false);
  if (box) { if (!it.trashed) tickLine([...sheet.box.children].indexOf(box)); }
  // the app opens what stands in a record: it is saved first
  else if (link && getSelection().isCollapsed) saveSheet().then(() => api("/api/open", { url: link.textContent })).catch(oops);
  else if (im && it.pics && it.pics[im._key]) openPicture(im._key);
}
// a picture of the record as large as it goes, the others of it around; leaveLb() comes back
function openPicture(key) {
  const { it, lines, box } = sheet, keys = [...new Set(lines.map(src => lineOf(src).key))].filter(k => k && it.pics[k]);
  lbBack = { list: lbList, it, top: box.scrollTop };
  // the gallery's own ones: a star put on one is seen there, too
  openLb(keys.indexOf(key), keys.map(k => gal.files.find(f => f.key === k) || it.pics[k]));
}
// a cross in the corner of the picture under the mouse takes it out of the text
function wireCut(page) {
  const { box } = sheet, cross = page.querySelector(".rec-cut"), off = () => cross.classList.add("hidden");
  box.addEventListener("pointerover", e => {
    const im = e.target.closest(".ln.pic > *");
    if (!im) return off();
    const r = im.getBoundingClientRect(), p = page.getBoundingClientRect();
    cross._line = im.parentNode; cross.classList.remove("hidden");
    cross.style.left = r.right - p.left + "px"; cross.style.top = r.top - p.top + "px";
  });
  box.addEventListener("scroll", off, { passive: true });
  page.addEventListener("pointerleave", off);
  cross.addEventListener("mousedown", e => e.preventDefault());
  cross.addEventListener("click", () => {
    const line = [...box.children].indexOf(cross._line);
    off(); change(lines => { lines.splice(line, 1); return { line, at: 0 }; });  // there is always one after it
  });
}

/* «Картинка из сейфа»: the search and what it finds, between the tools and the
   text while it is needed */
const picking = () => !sheet.picker.classList.contains("hidden");
function pickerOpen(on) {
  const [{ line }] = marked(), { box, picker } = sheet;
  picker.classList.toggle("hidden", !on); drawBar();
  if (!on) return setCaret(...sheet.at);
  picker.querySelector("input").focus();
  box.children[line].scrollIntoView({ block: "nearest" });  // where it comes to
  if (!picker.querySelector(".found").children.length) findFiles();
}
function wirePicker() {
  const { picker } = sheet, box = picker.querySelector(".found");
  let timer = 0;
  picker.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(findFiles, 250); });
  picker.addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); pickerOpen(false); } });
  box.addEventListener("scroll", () => { if (box.scrollTop + box.clientHeight > box.scrollHeight - 200) findFiles(true); }, { passive: true });
  box.addEventListener("click", e => { const b = e.target.closest("button"); if (b) putFile(b._file); });
}
async function findFiles(more) {
  if (!sheet) return;
  const { picker } = sheet, box = picker.querySelector(".found"), had = more === true ? box.children.length : 0;
  if (had && (box._busy || had >= box._total)) return;
  const gen = box._gen = (box._gen || 0) + 1;
  box._busy = true;
  try {
    const p = new URLSearchParams({ coll: "all", group: "0", sort: "liked", q: picker.querySelector("input").value, offset: had, limit: 60 });
    const { items, total } = await api("/api/items?" + p);
    if (gen !== box._gen) return;
    const made = items.map(file => {
      const b = document.createElement("button"), long = longOf(file);
      b._file = file; b.classList.toggle("hidden", !file.thumb);  // a record, a file without a preview
      if (file.thumb) b.innerHTML = `<img alt="" loading="lazy" src="/thumb/${file.thumb}">${long ? `<i>${esc(t(long))}</i>` : ""}`;
      return b;
    });
    box._total = total; box._busy = false;
    if (had) box.append(...made); else { box.replaceChildren(...made); box.scrollTop = 0; }
    // records alone so far: there is nothing to scroll down to the pictures by
    if (made.length && picker.offsetWidth && box.scrollHeight <= box.clientHeight) findFiles(true);
  } catch (e) { oops(e); }
  if (gen === box._gen) box._busy = false;
}
// under the line with the caret, or in place of an empty one
function putFile(file) {
  let line = 0;
  sheet.it.pics = { ...sheet.it.pics, [file.key]: file };
  change((lines, a, b) => {
    const empty = !lines[b.line];
    line = empty ? b.line : b.line + 1;
    lines.splice(line, empty ? 1 : 0, `![${file.key}]`);
    return line < lines.length - 1 ? { line, at: 1 } : { line: lines.push("") - 1, at: 0 };
  });
  const el = sheet.box.children[line], im = el && el.querySelector("img");
  if (im) im.addEventListener("load", () => el.scrollIntoView({ block: "nearest" }), { once: true });  // the whole of it is seen
}

/* ---------- saving ----------
   A moment after the typing stops, on leaving the text and on closing. A new
   record comes into being with its first save */
let writing = Promise.resolve();  // records, notes, marks: one after another
function write(job) { return writing = writing.then(job).catch(oops); }
function saveSoon() { clearTimeout(sheet.timer); sheet.said.textContent = ""; sheet.timer = setTimeout(saveSheet, 1200); }
function saveSheet() { clearTimeout(sheet.timer); return saveRec(sheet.it, textOf(sheet.lines)); }
function saveRec(it, text) {
  if (it.trashed || !text) return writing;
  it.draft = text;  // the record is opened with it, if the save is late or fails
  return write(async () => {
    if (text !== it.text) await putRec(it, text);
    if (it.draft === text) delete it.draft;
  });
}
async function putRec(it, text) {
  const fresh = !it.key, coll = fresh && collOf(gal.coll) ? { coll: gal.coll } : {};
  const { item } = await api("/api/record", fresh ? { text, ...coll } : { key: it.key, text });
  Object.assign(it, item, { pics: { ...it.pics, ...item.pics } });
  if (fresh) gal.stale = "top"; else wordsChanged(it);
  if (cur() !== it) return;
  renderLb(); sheet.said.textContent = "Сохранено";
  // a picture pasted from another record: it is known now
  for (const el of sheet.box.children) if (el.querySelector(".lost") && it.pics[lineOf(el._src).key]) el._src = null;
  drawSheet();
}
$("#newRec").onclick = () => openLb(0, [{ key: null, kind: "text", site: "note", text: "", author: "", colls: [], tags: [], num: 1, count: 1 }]);
