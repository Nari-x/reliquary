// Part of tidy.py: the page's scripts, which are plain ones and share one
// scope, so nothing but the running page would tell of a name misspelt.
//   node --expose-internals tidy.js <script>…    in the order they are loaded
"use strict";
const fs = require("fs"), path = require("path");
const acorn = require("internal/deps/acorn/acorn/dist/acorn");  // Node brings it along

const LONG = 65;  // lines: a function past it is two (tidy.py has the same)
const BROWSER = `window document location navigator addEventListener matchMedia getSelection getComputedStyle
  requestAnimationFrame innerWidth innerHeight devicePixelRatio Image Option Node NodeFilter MutationObserver ResizeObserver CSS OffscreenCanvas arguments`;
const known = new Set([...Object.getOwnPropertyNames(globalThis), ...BROWSER.split(/\s+/)]);

const shared = new Map();  // name -> where it is made, and how often it is read
let now;                   // the script being read
const say = (script, node, text) => console.log(`${script.name}:${node.loc.start.line}: ${text}`);

// the names a pattern makes: a, { b: [c = 1] }, ...d
const made = p => !p ? [] : p.type === "Identifier" ? [p]
  : p.type === "ObjectPattern" ? p.properties.flatMap(x => made(x.argument || x.value))
  : p.type === "ArrayPattern" ? p.elements.flatMap(made) : made(p.left || p.argument);
// …and the code in it: what a name is when nothing is given
const inside = p => !p || p.type === "Identifier" ? []
  : p.type === "ObjectPattern" ? p.properties.flatMap(x => [x.computed && x.key, ...inside(x.argument || x.value)])
  : p.type === "ArrayPattern" ? p.elements.flatMap(inside) : [p.right, ...inside(p.left || p.argument)];
const declared = list => list.flatMap(n => !n ? [] : n.type === "VariableDeclaration" ? n.declarations.flatMap(d => made(d.id))
  : /^(Function|Class)Declaration$/.test(n.type) ? [n.id] : []);

function read(id, scope, later) {
  for (let s = scope; s; s = s.up) if (s.names.has(id.name)) { s.names.get(id.name).read++; return; }
  const one = shared.get(id.name);
  if (!one) { if (!known.has(id.name)) say(now, id, `${id.name} is made nowhere`); return; }
  one.read++;
  if (!later && one.script.index > now.index) say(now, id, `needs ${id.name} while loading, but ${one.script.name} comes later`);
}

// later: inside a function, so not run while the page loads
function walk(n, scope, later) {
  if (Array.isArray(n)) return n.forEach(x => walk(x, scope, later));
  if (!n || !n.type) return;
  if (n.type === "Identifier") return read(n, scope, later);
  const isFunction = /Function/.test(n.type), given = isFunction || n.type === "CatchClause";
  const own = isFunction ? [...n.params.flatMap(made), ...(n.type === "FunctionExpression" && n.id ? [n.id] : [])]
    : n.type === "CatchClause" ? made(n.param) : n.type === "BlockStatement" ? declared(n.body)
    : n.type === "SwitchStatement" ? declared(n.cases.flatMap(c => c.consequent)) : declared([n.init, n.left]);
  if (own.length) scope = { up: scope, names: new Map(own.map(id => [id.name, { id, read: 0 }])) };
  if (isFunction) {
    const lines = n.loc.end.line - n.loc.start.line + 1;
    if (lines > LONG) say(now, n, `a function of ${lines} lines`);
    later = true;
  }
  const name = { MemberExpression: "property", Property: "key", MethodDefinition: "key", PropertyDefinition: "key" }[n.type];
  for (const part in n) {
    if (part === "loc" || part === "label" || part === name && !n.computed) continue;
    walk(part === "id" || part === "params" || part === "param" ? [n[part]].flat().flatMap(inside) : n[part], scope, later);
  }
  if (own.length && !given) for (const { id, read } of scope.names.values()) if (!read) say(now, id, `${id.name} is read by nobody`);
}

const scripts = process.argv.slice(2).map((file, index) => ({ name: path.basename(file), index,
  body: acorn.parse(fs.readFileSync(file, "utf8"), { ecmaVersion: "latest", locations: true }).body }));
for (const script of scripts) for (const id of declared(script.body)) {
  if (shared.has(id.name)) say(script, id, `${id.name} is in ${shared.get(id.name).script.name} already`);
  shared.set(id.name, { script, id, read: 0 });
}
for (now of scripts) walk(now.body, null, false);
for (const { script, id, read } of shared.values()) if (!read) say(script, id, `${id.name} is read by nobody`);
