/* The user's own records («Новая запись»): what one is made of, how it looks and
   what writing does to its lines. (The editor itself: editor.js)

   A record is plain text and is kept as such (api/records.py), with light marks
   in it. At the start of a line: "# " a heading, "- " a point, "[ ] " and "[x] "
   things to do; **bold**; a file of the vault, on a line of its own: ![its key].
   What is no mark is text: so any text is a record, and one that is only looked
   at stays as it was, letter for letter */

/* ---------- the text ---------- */
const KINDS = { "# ": "head", "- ": "point", "[ ] ": "todo", "[x] ": "todo done" };
// a line as it is kept -> its mark and its words, or the key of its picture
function lineOf(src) {
  const key = (/^!\[([a-z]{2}:.+:\d+)\]$/.exec(src) || [])[1];
  const mark = key ? "" : (/^(?:# |- |\[[ x]\] )/.exec(src) || [""])[0];
  return { key, mark, words: key ? "" : src.slice(mark.length) };
}
// words -> runs of the letters that are seen, bold or not; at: where in the words
function runsOf(words) {
  const runs = [], add = (at, end, bold) => { if (end > at) runs.push({ text: words.slice(at, end), bold, at }); };
  let at = 0;
  for (const m of words.matchAll(/\*\*(.+?)\*\*/g)) {
    const end = m.index + m[0].length;
    add(at, m.index, false); add(m.index + 2, end - 2, true); at = end;
  }
  add(at, words.length, false);
  return runs;
}
function wordsOf(runs) {
  let out = "", bold = false;
  for (const r of runs) { if (r.bold !== bold) { out += "**"; bold = r.bold; } out += r.text; }
  return bold ? out + "**" : out;
}
function cutRuns(runs, from, to = Infinity) {
  let n = 0;
  return runs.map(r => {
    const text = r.text.slice(Math.max(0, from - n), Math.max(0, to - n));
    n += r.text.length;
    return { text, bold: r.bold };
  }).filter(r => r.text);
}
// is the letter before that place bold (at the very start: the first one)
function boldIn(runs, at) {
  let n = 0;
  const run = runs.find(r => (n += r.text.length) >= at);
  return !!run && run.bold;
}
// the links in a run -> its parts. What an address can't have in it as it is ends
// one, and so does the full stop after it (About._known_page lets the same through)
function linksIn(text) {
  const parts = [];
  let at = 0;
  for (const m of text.matchAll(/https?:\/\/(?:[^\s"<>\\^`{|}()]|\([^\s"<>\\^`{|}()]*\)){4,}/g)) {
    const url = m[0].replace(/[.,;:!?'*»”…\]]+$/, "");
    parts.push({ text: text.slice(at, m.index) }, { text: url, url }); at = m.index + url.length;
  }
  return [...parts, { text: text.slice(at) }].filter(p => p.text);
}
// the letters of a line that are seen; a picture is one of them
const seenIn = src => { const { key, words } = lineOf(src); return key ? "\ufffc" : runsOf(words).map(r => r.text).join(""); };
// for a card: the first line with words, and the rest of them in one
function saidIn(text) {
  const [name = "", ...rest] = text.slice(0, 2000).split("\n").filter(src => !lineOf(src).key).map(src => seenIn(src).trim()).filter(Boolean);
  const on = (said, words) => said + (/[.,:;!?…]$/.test(said) ? " " : " · ") + words;
  return [name, rest.length ? rest.reduce(on) : ""];
}

/* ---------- how it looks ---------- */
// how many of the first and of the last are the same in two rows of anything
function alike(was, now) {
  const most = Math.min(was.length, now.length);
  let a = 0, z = 0;
  while (a < most && was[a] === now[a]) a++;
  while (z < most - a && was[was.length - 1 - z] === now[now.length - 1 - z]) z++;
  return [a, z];
}
const lettersIn = el => { const all = [], walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT); while (walk.nextNode()) all.push(walk.currentNode); return all; };
// only what is new in a text: the engine's own lines under misspelt words stay
function retype(node, text) {
  const [a, z] = alike(node.data, text);
  if (node.data !== text) node.replaceData(a, node.length - a - z, text.slice(a, text.length - z));
}
/* a line of a record in the page. files: those that stand in it, by key; small:
   their previews are enough, on a tile */
function drawLine(el, src, files, small) {
  const { key, mark, words } = lineOf(src);
  el._src = src; el.className = ["ln", key ? "pic" : KINDS[mark]].join(" ").trim();
  if (key) {
    const file = files && files[key], long = file && longOf(file);
    if (long) { el.classList.add("film"); el.dataset.long = t(long); }
    el._shape = ""; el.replaceChildren(pictureIn(file, key, small));
    return el;
  }
  const parts = runsOf(words).flatMap(r => linksIn(r.text).map(p => ({ ...p, bold: r.bold })));
  const shape = parts.map(p => (p.bold ? "b" : "") + (p.url ? "a" : "-")).join("");
  if (shape && shape === el._shape) { lettersIn(el).forEach((n, i) => retype(n, parts[i].text)); return el; }
  const inside = (tag, what) => { const box = document.createElement(tag); box.append(what); return box; };
  el._shape = shape;
  el.replaceChildren(...parts.length ? parts.map(p => {
    const said = p.url ? inside("a", p.text) : p.text;
    return p.bold ? inside("b", said) : said;
  }) : [document.createElement("br")]);
  return el;
}
function pictureIn(file, key, small) {
  const im = document.createElement(file ? "img" : "i");
  im._key = key; im.draggable = false;
  if (!file) { im.className = "lost"; im.contentEditable = "false"; im.dataset.said = t("Файл удалён"); return im; }
  im.alt = "";
  const { w, h } = file, k = Math.min(1, 680 / w, 380 / h);
  if (w && h) { im.width = Math.round(w * k); im.height = Math.round(h * k); }  // its room, before it is there
  if (!small) im.onerror = () => { im.onerror = null; im.src = smallOf(file); };  // it has no more than its preview
  im.src = small ? smallOf(file) : `/view/${file.blob}?p=1`;
  return im;
}
// the first lines of a record, for its tile
const recordHead = it => it.text.split("\n", 20).map(src => drawLine(document.createElement("div"), src.slice(0, 300), it.pics, true));

/* ---------- what writing does to the lines ----------
   A place is { line, at }: at counts the letters that are seen in it. Each of
   these changes the lines between two places and tells where the caret goes */
const endOf = (lines, line) => ({ line, at: seenIn(lines[line]).length });
const samePlace = (a, b) => a.line === b.line && a.at === b.at;
const boldAt = (lines, { line, at }) => boldIn(runsOf(lineOf(lines[line]).words), at);
// two pieces of a line put together. A picture keeps its own line, an empty one goes
function joined(x, y) {
  if (!x || !y) return [x || y];
  if (lineOf(x).key || lineOf(y).key) return [x, y];
  const { mark, words } = lineOf(x);
  return [mark + wordsOf([...runsOf(words), ...runsOf(y)])];
}
// text, with marks of its own, instead of what is there
function typeOver(lines, a, b, text) {
  if (!a.at && !b.at && b.line > a.line) {  // whole lines, up to the start of the next
    if (!text) { lines.splice(a.line, b.line - a.line); return a; }
    b = endOf(lines, b.line - 1);
  }
  const A = lineOf(lines[a.line]), B = lineOf(lines[b.line]), rows = text.split("\n"), R = lineOf(rows[0]);
  const left = A.key ? (a.at ? lines[a.line] : "") : A.mark + wordsOf(cutRuns(runsOf(A.words), 0, a.at));
  const right = B.key ? (b.at ? "" : lines[b.line])
    : !b.at && rows.length > 1 && !rows.at(-1) ? lines[b.line]  // moved down as it is
    : wordsOf(cutRuns(runsOf(B.words), b.at));
  // at the start of a line, one with a look of its own brings it along
  const first = left === A.mark && (R.mark || R.key) ? [rows[0]] : joined(left, rows[0]);
  const done = [...first, ...rows.slice(1)], last = done.pop();
  lines.splice(a.line, b.line - a.line + 1, ...done, ...joined(last, right));
  const line = a.line + done.length, now = lineOf(lines[line]), L = lineOf(last);
  if (now.key) return { line, at: L.key ? 1 : 0 };
  // where the text ends in the line as it is kept, and which of the seen letters that is
  const run = runsOf(L.words).at(-1), end = L.mark.length + (run ? run.at + run.text.length : 0) - now.mark.length;
  return { line, at: runsOf(now.words).reduce((n, r) => n + Math.min(r.text.length, Math.max(0, end - r.at)), 0) };
}
function erase(lines, a, b) {
  if (a.line || a.at || !samePlace(b, endOf(lines, lines.length - 1))) return typeOver(lines, a, b, "");
  lines.splice(0, lines.length, "");  // all of it: the look of the first line goes as well
  return a;
}
// Enter: a list goes on, until a point is left empty
function newLine(lines, a, b) {
  const { mark, words } = lineOf(lines[a.line]), on = mark === "- " ? mark : mark[0] === "[" ? "[ ] " : "";
  if (!samePlace(a, b) || a.at) return typeOver(lines, a, b, "\n" + on);
  if (mark && !words) { lines[a.line] = ""; return a; }
  lines.splice(a.line, 0, on);  // at the start of a line: it moves down as it is
  return { line: a.line + 1, at: 0 };
}
// the look of whole lines; pressed again, it goes
function markLines(lines, a, b, mark) {
  const last = b.line > a.line && !b.at ? b.line - 1 : b.line, rows = [];
  for (let i = a.line; i <= last; i++) if (!lineOf(lines[i]).key) rows.push(i);
  const has = i => lineOf(lines[i]).mark[0] === mark[0], off = rows.every(has);
  for (const i of rows) if (off || !has(i)) lines[i] = (off ? "" : mark) + lineOf(lines[i]).words;
  return [a, b];
}
function boldBetween(lines, a, b) {
  const parts = [];
  for (let line = a.line; line <= b.line; line++) {
    const { key, mark, words } = lineOf(lines[line]), runs = runsOf(words);
    const from = line === a.line ? a.at : 0, to = line === b.line ? b.at : Infinity;
    if (!key) parts.push({ line, mark, before: cutRuns(runs, 0, from), between: cutRuns(runs, from, to), after: cutRuns(runs, to) });
  }
  const bold = !parts.every(p => p.between.every(r => r.bold));
  for (const { line, mark, before, between, after } of parts) {
    const now = mark + wordsOf([...before, ...between.map(r => ({ ...r, bold })), ...after]);
    if (seenIn(now) === seenIn(lines[line])) lines[line] = now;  // else it has stars of its own: they'd be taken for marks
  }
  return [a, b];
}
function tick(lines, line) { lines[line] = lines[line].replace(/^\[([ x])\] /, (_, x) => x === "x" ? "[ ] " : "[x] "); }
function textBetween(lines, a, b) {
  return lines.slice(a.line, b.line + 1).map((src, i) => {
    const { key, mark, words } = lineOf(src), from = i ? 0 : a.at, to = a.line + i === b.line ? b.at : Infinity;
    return key ? (from < 1 && to > 0 ? src : "") : (from ? "" : mark) + wordsOf(cutRuns(runsOf(words), from, to));
  }).join("\n");
}
// what is kept: without the empty end, nothing when there is nothing to see
function textOf(lines) {
  return lines.some(src => seenIn(src).trim()) ? lines.join("\n").replace(/(?:\n(?:# |- |\[[ x]\] )?)+$/, "").trimEnd() : "";
}
