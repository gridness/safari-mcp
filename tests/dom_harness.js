// This Source Code Form is subject to the terms of the King Public
// License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
// Exclusion and Reservation of Rights), and is "Incompatible With
// Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
// distributed with this file, You can obtain one at
// https://github.com/gridness/kplnc/blob/main/LICENSE.

const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const domJs = fs.readFileSync(process.argv[2], "utf8");

function makeEvent(type, init = {}) {
  return { type, ...init };
}

class FakeElement {
  constructor(tag, attrs = {}, opts = {}) {
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this._attrs = Object.assign({}, attrs);
    this.children = [];
    this.childNodes = [];
    this.parentElement = null;
    this.parentNode = null;
    this.isConnected = true;
    this.hidden = Boolean(opts.hidden);
    this.value = opts.value ?? attrs.value ?? "";
    this.checked = Boolean(opts.checked);
    this.disabled = Boolean(opts.disabled);
    this.readOnly = Boolean(opts.readOnly);
    this.required = Boolean(opts.required);
    this.multiple = Boolean(opts.multiple);
    this.isContentEditable = Boolean(opts.contentEditable);
    this.innerText = opts.text ?? "";
    this.textContent = opts.text ?? "";
    this.outerHTML = opts.outerHTML ?? `<${tag}></${tag}>`;
    this.options = opts.options ?? [];
    this.selectedIndex = opts.selectedIndex ?? 0;
    this.selectedOptions = [];
    this.files = null;
    this.style = { cssText: "" };
    this._rect = opts.rect ?? { left: 10, top: 20, width: 100, height: 30, right: 110, bottom: 50 };
    this._events = [];
    this.type = (attrs.type || opts.type || "").toLowerCase();
    this.id = attrs.id || "";
    this.ownerDocument = null;
  }
  get attributes() {
    return Object.entries(this._attrs).map(([name, value]) => ({ name, value: String(value) }));
  }
  getAttribute(k) {
    return Object.prototype.hasOwnProperty.call(this._attrs, k) ? String(this._attrs[k]) : null;
  }
  setAttribute(k, v) {
    this._attrs[k] = String(v);
    if (k === "id") this.id = String(v);
  }
  hasAttribute(k) {
    return Object.prototype.hasOwnProperty.call(this._attrs, k);
  }
  appendChild(child) {
    child.parentElement = this;
    child.parentNode = this;
    child.ownerDocument = this.ownerDocument;
    this.children.push(child);
    this.childNodes.push(child);
    return child;
  }
  removeChild(child) {
    this.children = this.children.filter((c) => c !== child);
    this.childNodes = this.childNodes.filter((c) => c !== child);
    child.parentElement = null;
    child.parentNode = null;
  }
  getBoundingClientRect() {
    return this._rect;
  }
  scrollIntoView() {}
  focus() {
    if (this.ownerDocument) this.ownerDocument.activeElement = this;
  }
  click() {
    this._events.push({ type: "native-click" });
    if (this.type === "checkbox") this.checked = !this.checked;
  }
  dispatchEvent(ev) {
    this._events.push(ev);
    return true;
  }
  querySelector(sel) {
    if (sel === 'input[type="file"]') {
      return this.children.find((c) => c.tagName === "INPUT" && c.type === "file") || null;
    }
    return null;
  }
}

class FakeStorage {
  constructor() {
    this._map = new Map();
  }
  get length() {
    return this._map.size;
  }
  key(i) {
    return Array.from(this._map.keys())[i] ?? null;
  }
  getItem(k) {
    return this._map.has(k) ? this._map.get(k) : null;
  }
  setItem(k, v) {
    this._map.set(String(k), String(v));
  }
  removeItem(k) {
    this._map.delete(String(k));
  }
  clear() {
    this._map.clear();
  }
}

class FakeDataTransfer {
  constructor() {
    this._items = [];
    this._data = {};
    this.items = { add: (f) => this._items.push(f) };
  }
  get files() {
    return this._items;
  }
  setData(t, v) {
    this._data[t] = v;
  }
  getData(t) {
    return this._data[t] || "";
  }
}

class FakeFile {
  constructor(parts, name, opts = {}) {
    this.parts = parts;
    this.name = name;
    this.type = opts.type || "";
  }
}

const body = new FakeElement(
  "body",
  {},
  { text: "Welcome Dashboard", outerHTML: "<body><p>Welcome</p></body>" }
);
const ccInput = new FakeElement(
  "input",
  { type: "text", autocomplete: "cc-number", name: "card" },
  { value: "4111222233334444" }
);
const otpInput = new FakeElement(
  "input",
  { type: "text", autocomplete: "one-time-code", id: "otp" },
  { value: "123456" }
);
const searchInput = new FakeElement(
  "input",
  { type: "text", id: "search", placeholder: "Search items" },
  { value: "" }
);
const offscreenBtn = new FakeElement(
  "button",
  { id: "off" },
  {
    text: "Footer Save",
    rect: { left: 10, top: 2000, width: 80, height: 30, right: 90, bottom: 2030 },
  }
);
const editorDiv = new FakeElement("div", { id: "editor" }, { contentEditable: true, text: "old" });
const fileInput = new FakeElement("input", { type: "file", id: "uploader" });
const multiSelect = new FakeElement(
  "select",
  { id: "tags" },
  {
    multiple: true,
    options: [
      { value: "js", textContent: "JavaScript", selected: false },
      { value: "py", textContent: "Python", selected: false },
      { value: "rs", textContent: "Rust", selected: false },
    ],
  }
);
const rangeInput = new FakeElement(
  "input",
  { type: "range", id: "vol" },
  {
    value: "50",
    rect: { left: 0, top: 100, width: 200, height: 20, right: 200, bottom: 120 },
  }
);
rangeInput.min = "0";
rangeInput.max = "100";
rangeInput.step = "1";

const elementsById = {
  search: searchInput,
  off: offscreenBtn,
  editor: editorDiv,
  uploader: fileInput,
  tags: multiSelect,
  vol: rangeInput,
  otp: otpInput,
};

let cookieJar = "";
const doc = {
  title: "Test Page",
  readyState: "complete",
  body,
  documentElement: body,
  activeElement: body,
  get cookie() {
    return cookieJar;
  },
  set cookie(val) {
    const first = String(val).split(";")[0];
    const [k, v] = first.split("=");
    const map = {};
    if (cookieJar) {
      for (const p of cookieJar.split(";")) {
        const t = p.trim();
        if (!t) continue;
        const eq = t.indexOf("=");
        map[t.slice(0, eq)] = t.slice(eq + 1);
      }
    }
    if (/Max-Age=0/i.test(val)) delete map[k];
    else map[k] = v;
    cookieJar = Object.entries(map)
      .map(([ck, cv]) => `${ck}=${cv}`)
      .join("; ");
  },
  getElementById(id) {
    if (id === "__safari_cli_som_overlay") {
      return body.children.find((c) => c.id === id) || null;
    }
    return elementsById[id] || null;
  },
  querySelector(sel) {
    if (sel.startsWith("#")) return this.getElementById(sel.slice(1));
    if (sel === 'input[name="card"]') return ccInput;
    return null;
  },
  querySelectorAll() {
    return [];
  },
  createElement(tag) {
    const el = new FakeElement(tag);
    el.ownerDocument = doc;
    return el;
  },
  createRange() {
    return { selectNodeContents() {}, collapse() {} };
  },
  execCommand(cmd, _, arg) {
    if (cmd === "delete") {
      editorDiv.innerText = "";
      editorDiv.textContent = "";
      return true;
    }
    if (cmd === "insertText") {
      editorDiv.innerText += arg;
      editorDiv.textContent += arg;
      return true;
    }
    return false;
  },
};

body.ownerDocument = doc;
for (const el of [
  ccInput,
  otpInput,
  searchInput,
  offscreenBtn,
  editorDiv,
  fileInput,
  multiSelect,
  rangeInput,
]) {
  body.appendChild(el);
}

class FakeXHR {
  constructor() {
    this.status = 200;
    this.responseType = "";
    this.responseText = "";
    this.response = null;
    this._listeners = [];
  }
  addEventListener(type, fn) {
    if (type === "loadend") this._listeners.push(fn);
  }
  open(method, url) {
    this._method = method;
    this._url = url;
  }
  send() {
    for (const fn of this._listeners) fn();
  }
}

const listeners = {};
const win = {
  innerWidth: 1000,
  innerHeight: 800,
  outerWidth: 1000,
  outerHeight: 880,
  devicePixelRatio: 2,
  scrollX: 0,
  scrollY: 0,
  localStorage: new FakeStorage(),
  sessionStorage: new FakeStorage(),
  getComputedStyle: () => ({ display: "block", visibility: "visible", opacity: "1" }),
  getSelection: () => ({ removeAllRanges() {}, addRange() {} }),
  scrollTo({ left = 0, top = 0 }) {
    win.scrollX = left;
    win.scrollY = top;
  },
  scrollBy(dx, dy) {
    win.scrollX += dx;
    win.scrollY += dy;
  },
  addEventListener(type, fn) {
    (listeners[type] = listeners[type] || []).push(fn);
  },
  removeEventListener(type, fn) {
    listeners[type] = (listeners[type] || []).filter((f) => f !== fn);
  },
  Event: function (t, init) {
    return makeEvent(t, init);
  },
  MouseEvent: function (t, init) {
    return makeEvent(t, init);
  },
  PointerEvent: function (t, init) {
    return makeEvent(t, init);
  },
  KeyboardEvent: function (t, init) {
    return makeEvent(t, init);
  },
  InputEvent: function (t, init) {
    return makeEvent(t, init);
  },
  DragEvent: function (t, init) {
    return makeEvent(t, init);
  },
  ClipboardEvent: function (t, init) {
    return makeEvent(t, init);
  },
  DataTransfer: FakeDataTransfer,
  File: FakeFile,
  XMLHttpRequest: FakeXHR,
  HTMLInputElement: { prototype: {} },
  HTMLTextAreaElement: { prototype: {} },
  alert: () => {
    throw new Error("native alert should be stubbed");
  },
  confirm: () => {
    throw new Error("native confirm should be stubbed");
  },
  prompt: () => {
    throw new Error("native prompt should be stubbed");
  },
  fetch: async (url) => ({
    status: 200,
    ok: true,
    headers: { get: () => "application/json" },
    clone() {
      const payload =
        typeof url === "string" && url.includes("big")
          ? JSON.stringify({ data: "x".repeat(2500) })
          : '{"ok":true}';
      return { text: async () => payload };
    },
  }),
};
win.window = win;
doc.defaultView = win;

const ctx = vm.createContext({
  window: win,
  document: doc,
  location: { href: "https://app.example.com/dashboard" },
  history: { back() {}, forward() {} },
  console: { log() {}, info() {}, warn() {}, error() {}, debug() {} },
  performance: {
    getEntriesByType: () => [
      {
        name: "https://app.example.com/api/v1/items",
        initiatorType: "fetch",
        duration: 42,
        transferSize: 512,
        responseStatus: 200,
      },
    ],
  },
  atob: (b64) => Buffer.from(b64, "base64").toString("binary"),
  setTimeout,
});

vm.runInContext(domJs, ctx);
const dispatch = (cmd, args) => JSON.parse(win.__safariCli.dispatch(cmd, args));

// 1. Snapshot: broader PII masking + viewportOnly + query
const fullSnap = dispatch("snapshot", {});
assert.strictEqual(fullSnap.ok, true);
const cardEl = fullSnap.data.elements.find((e) => e.label === "card");
assert.strictEqual(cardEl.value, "••••");
const otpEl = fullSnap.data.elements.find((e) => e.label === "");
assert.strictEqual(otpEl.value, "••••");

const vpSnap = dispatch("snapshot", { viewportOnly: true });
assert.strictEqual(vpSnap.data.elements.some((e) => e.label === "Footer Save"), false);

const qSnap = dispatch("snapshot", { query: "search" });
assert.strictEqual(qSnap.data.elements.length, 1);
assert.strictEqual(qSnap.data.elements[0].label, "Search items");

// 2. Click: right-click & modifier click
const rightRes = dispatch("click", { selector: "#search", button: "right", modifiers: ["meta"] });
assert.strictEqual(rightRes.ok, true);
assert.strictEqual(rightRes.data.button, "right");
assert.ok(searchInput._events.some((e) => e.type === "contextmenu" && e.metaKey === true));

// 3. Fill: type mode & rich-text contenteditable
const typeRes = dispatch("fill", { selector: "#search", value: "abc", mode: "type" });
assert.strictEqual(typeRes.ok, true);
assert.strictEqual(searchInput.value, "abc");
assert.strictEqual(searchInput._events.filter((e) => e.type === "keydown").length, 3);

const richRes = dispatch("fill", { selector: "#editor", value: "hello rich", clear: true });
assert.strictEqual(richRes.ok, true);
assert.strictEqual(editorDiv.innerText, "hello rich");

// 4. Multi-select
const selRes = dispatch("select", { selector: "#tags", values: ["Python", "rs"] });
assert.strictEqual(selRes.ok, true);
assert.deepStrictEqual(selRes.data.values, ["py", "rs"]);

// 5. Drag slider by deltaX
const dragRes = dispatch("drag", { selector: "#vol", deltaX: 50 });
assert.strictEqual(dragRes.ok, true);
assert.strictEqual(dragRes.data.value, "75");

// 6. Upload file
const upRes = dispatch("upload_file", {
  selector: "#uploader",
  files: [
    { name: "doc.txt", mimeType: "text/plain", base64: Buffer.from("hi").toString("base64") },
  ],
});
assert.strictEqual(upRes.ok, true);
assert.strictEqual(upRes.data.mode, "input");
assert.strictEqual(fileInput.files.length, 1);
assert.strictEqual(fileInput.files[0].name, "doc.txt");

// 7. Get element masks sensitive attributes/values
const elRes = dispatch("get_element", { selector: 'input[name="card"]' });
assert.strictEqual(elRes.ok, true);
assert.strictEqual(elRes.data.value, "••••");

// 8. Batch fill_form
const formRes = dispatch("fill_form", {
  fields: [
    { selector: "#search", action: "fill", value: "batched" },
    { selector: "#tags", action: "select", values: ["js"] },
  ],
});
assert.strictEqual(formRes.ok, true);
assert.strictEqual(formRes.data.succeeded, 2);
assert.strictEqual(searchInput.value, "batched");

// 9. Wait check: urlContains, urlNotEqual, selectorGone, minText
const w1 = dispatch("wait_check", { urlContains: "dashboard", urlNotEqual: "https://other/" });
assert.strictEqual(w1.data.ready, true);
const w2 = dispatch("wait_check", { selectorGone: "#search" });
assert.strictEqual(w2.data.ready, false);
const w3 = dispatch("wait_check", { minText: 5 });
assert.strictEqual(w3.data.ready, true);
const w4 = dispatch("wait_check", { minText: 50 });
assert.strictEqual(w4.data.ready, false);

// 10. Annotate show & clear
const annShow = dispatch("annotate_show", { refresh: true });
assert.strictEqual(annShow.ok, true);
assert.ok(annShow.data.annotated > 0);
assert.ok(doc.getElementById("__safari_cli_som_overlay"));
dispatch("annotate_clear", {});
assert.strictEqual(doc.getElementById("__safari_cli_som_overlay"), null);

// 11. DevTools console + network (retroactive + hooked + maxBodyChars + capture urlFilter)
(async () => {
  const netBefore = dispatch("devtools", { action: "network", urlFilter: "/api/" });
  assert.strictEqual(netBefore.data.resourceCount, 1);
  const started = dispatch("devtools", {
    action: "start",
    maxBodyChars: 3000,
    urlFilter: "/api/",
  });
  assert.strictEqual(started.data.maxBodyChars, 3000);
  assert.strictEqual(started.data.urlFilter, "/api/");
  ctx.console.error("boom", 42);
  await win.fetch("https://app.example.com/static/skip.json");
  await win.fetch("https://app.example.com/api/v2/big", { method: "POST" });
  // Allow cloned response text promise microtask to settle
  await new Promise((r) => setImmediate(r));
  const logs = dispatch("devtools", { action: "console", level: "error" });
  assert.strictEqual(logs.data.entries.length, 1);
  assert.ok(logs.data.entries[0].text.includes("boom 42"));
  const netAfter = dispatch("devtools", { action: "network" });
  assert.strictEqual(netAfter.data.hookedCount, 1);
  assert.strictEqual(netAfter.data.hookedEntries[0].method, "POST");
  assert.ok(netAfter.data.hookedEntries[0].responseSnippet.length > 2000);
  // Updating config while active works in-place
  const updated = dispatch("devtools", { action: "start", maxBodyChars: 0, urlFilter: "" });
  assert.strictEqual(updated.data.alreadyActive, true);
  assert.strictEqual(updated.data.maxBodyChars, 0);
  assert.strictEqual(updated.data.urlFilter, null);
  await win.fetch("https://app.example.com/static/now-captured.json");
  await new Promise((r) => setImmediate(r));
  const netUpdated = dispatch("devtools", { action: "network" });
  assert.strictEqual(netUpdated.data.hookedCount, 2);
  assert.strictEqual(netUpdated.data.hookedEntries[1].responseSnippet, null);

  // XHR responseType="json" captures serialized JSON body
  dispatch("devtools", { action: "start", maxBodyChars: 500, urlFilter: "/xhr/" });
  const xhr = new win.XMLHttpRequest();
  xhr.responseType = "json";
  xhr.response = { items: [1, 2, 3], ok: true };
  xhr.open("GET", "https://app.example.com/xhr/cart");
  xhr.send();
  const netXhr = dispatch("devtools", { action: "network", urlFilter: "/xhr/" });
  assert.strictEqual(netXhr.data.hookedCount, 1);
  assert.strictEqual(netXhr.data.hookedEntries[0].kind, "xhr");
  assert.strictEqual(netXhr.data.hookedEntries[0].responseSnippet, '{"items":[1,2,3],"ok":true}');
  dispatch("devtools", { action: "stop" });

  // 12. Storage (local + cookie)
  dispatch("storage", { kind: "local", action: "set", key: "theme", value: "dark" });
  assert.strictEqual(
    dispatch("storage", { kind: "local", action: "get", key: "theme" }).data.value,
    "dark"
  );
  dispatch("storage", { kind: "cookie", action: "set", key: "sid", value: "abc123" });
  assert.strictEqual(
    dispatch("storage", { kind: "cookie", action: "get", key: "sid" }).data.value,
    "abc123"
  );
  dispatch("storage", { kind: "cookie", action: "remove", key: "sid" });
  assert.strictEqual(
    dispatch("storage", { kind: "cookie", action: "get", key: "sid" }).data.found,
    false
  );

  // 13. Dialog stubbing
  dispatch("dialog", { action: "install", mode: "accept", promptText: "yes-please" });
  win.alert("Heads up");
  assert.strictEqual(win.confirm("Proceed?"), true);
  assert.strictEqual(win.prompt("Reason?"), "yes-please");
  const hist = dispatch("dialog", { action: "history" });
  assert.strictEqual(hist.data.history.length, 3);
  assert.strictEqual(hist.data.history[2].response, "yes-please");
  dispatch("dialog", { action: "restore" });

  console.log(JSON.stringify({ ok: true, tests: 13 }));
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
