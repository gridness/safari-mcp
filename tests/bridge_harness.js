// This Source Code Form is subject to the terms of the King Public
// License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
// Exclusion and Reservation of Rights), and is "Incompatible With
// Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
// distributed with this file, You can obtain one at
// https://github.com/gridness/kplnc/blob/main/LICENSE.

"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const bridgePath = process.argv[2];
if (!bridgePath) {
  throw new Error("Usage: node bridge_harness.js <path/to/bridge.js>");
}
const bridgeSource = fs.readFileSync(bridgePath, "utf8");

function makeTab(index, title, url) {
  return {
    _index: index,
    _title: title,
    _url: url,
    _nameCalls: 0,
    _urlCalls: 0,
    index() {
      return this._index;
    },
    name() {
      this._nameCalls += 1;
      return this._title;
    },
    url() {
      this._urlCalls += 1;
      return this._url;
    },
    close() {
      this._closed = true;
    },
  };
}

function makeWindow(id, index, tabs, activeIdx = 0) {
  let winIndex = index;
  let curTab = tabs[activeIdx] || tabs[0];
  const indexWrites = [];
  const tabWrites = [];

  const tabList = tabs.slice();
  const win = {
    _id: id,
    _indexWrites: indexWrites,
    _tabWrites: tabWrites,
    id() {
      return id;
    },
    index() {
      return winIndex;
    },
    tabs() {
      return tabList.slice();
    },
    currentTab() {
      return curTab;
    },
  };

  Object.defineProperty(win, "index", {
    get() {
      return () => winIndex;
    },
    set(val) {
      indexWrites.push(val);
      winIndex = val;
    },
  });

  Object.defineProperty(win, "currentTab", {
    get() {
      return () => curTab;
    },
    set(val) {
      tabWrites.push(val);
      curTab = val;
    },
  });

  // Support JXA `win.tabs.push(tab)`, `win.tabs()`, `win.tabs.name()`, and `win.tabs.url()`.
  function tabsProp() {
    return tabList.slice();
  }
  tabsProp.push = function push(newTab) {
    newTab._index = tabList.length + 1;
    tabList.push(newTab);
  };
  Object.defineProperty(tabsProp, "name", {
    configurable: true,
    value: function batchNames() {
      return tabList.map((t) => t._title);
    },
  });
  tabsProp.url = function batchUrls() {
    return tabList.map((t) => t._url);
  };
  win.tabs = tabsProp;

  return win;
}

function runBridge(payload, env) {
  const inputJson = JSON.stringify(payload);
  const safariActivations = [];
  const prevAppActivations = [];
  const jsCalls = [];
  let windowsListCalls = 0;
  let windowsByIdCalls = 0;

  const prevAppObj = env.frontmostBundleId
    ? {
        bundleIdentifier: env.frontmostBundleId,
        activateWithOptions(flag) {
          prevAppActivations.push(flag);
        },
      }
    : null;

  function windowsProp() {
    windowsListCalls += 1;
    return env.getWindows();
  }
  if (env.supportById !== false) {
    windowsProp.byId = function byId(id) {
      windowsByIdCalls += 1;
      const found = env.getWindows().find((w) => w._id === Number(id));
      if (found) {
        return found;
      }
      // Mimic JXA lazy specifier that throws -1728 on access.
      return {
        tabs() {
          const err = new Error("Can't get object.");
          err.errorNumber = -1728;
          throw err;
        },
      };
    };
  }

  const safari = {
    _running: env.running !== false,
    running() {
      return this._running;
    },
    launch() {
      this._running = true;
      if (env.onLaunch) env.onLaunch();
    },
    activate() {
      safariActivations.push(true);
    },
    windows: windowsProp,
    doJavaScript(code, opts) {
      jsCalls.push({ code, tab: opts && opts.in });
      if (env.onDoJavaScript) return env.onDoJavaScript(code, opts && opts.in);
      return "ok";
    },
    Document(opts) {
      return {
        make() {
          if (env.onMakeDocument) env.onMakeDocument(opts.url);
        },
      };
    },
    Tab(opts) {
      return makeTab(0, "", opts.url);
    },
  };

  let delayCalls = 0;
  const sandbox = {
    ObjC: {
      import() {},
      unwrap(v) {
        return v;
      },
    },
    $: {
      NSUTF8StringEncoding: 4,
      NSApplicationActivateIgnoringOtherApps: 2,
      NSFileHandle: {
        fileHandleWithStandardInput: {
          readDataToEndOfFile: { length: Buffer.byteLength(inputJson, "utf8"), raw: inputJson },
        },
      },
      NSString: {
        alloc: {
          initWithDataEncoding(data) {
            return data.raw;
          },
        },
      },
      NSWorkspace: {
        sharedWorkspace: {
          frontmostApplication: prevAppObj,
        },
      },
    },
    Application(name) {
      assert.equal(name, "Safari");
      return safari;
    },
    delay() {
      delayCalls += 1;
      if (env.onDelay) env.onDelay(delayCalls);
    },
  };

  // bridge.js evaluates its top-level IIFE directly via vm.runInNewContext.
  const raw = vm.runInNewContext(bridgeSource, sandbox, { filename: "bridge.js" });
  return {
    response: JSON.parse(raw),
    safariActivations,
    prevAppActivations,
    delayCalls,
    jsCalls,
    windowsListCalls,
    windowsByIdCalls,
  };
}

let passed = 0;

// 1. open --new-window with existing window waits for NEW window_id (does not return old window)
{
  const existing = makeWindow(484, 1, [makeTab(1, "YouTube", "https://youtube.com")]);
  const windows = [existing];
  let madeUrl = null;

  const { response, safariActivations, prevAppActivations, delayCalls } = runBridge(
    { action: "open_tab", url: "https://lenta.com/basket/", new_window: true, activate: true },
    {
      frontmostBundleId: "dev.herdr.app",
      getWindows: () => windows,
      onMakeDocument(url) {
        madeUrl = url;
      },
      onDelay(n) {
        if (n === 2) {
          existing._index = 2;
          windows.unshift(makeWindow(577, 1, [makeTab(1, "Lenta", madeUrl)]));
        }
      },
    }
  );
  assert.equal(response.ok, true);
  assert.equal(response.data.window_id, 577);
  assert.equal(response.data.url, "https://lenta.com/basket/");
  assert.equal(delayCalls, 2);
  assert.equal(prevAppActivations.length, 0);
  assert.equal(safariActivations.length, 1);
  passed++;
}

// 2. open --new-window --no-activate pushes new window behind & restores previous app
{
  const existing = makeWindow(484, 1, [makeTab(1, "YouTube", "https://youtube.com")]);
  let created = null;
  const windows = [existing];

  const { response, safariActivations, prevAppActivations } = runBridge(
    { action: "open_tab", url: "https://lenta.com/", new_window: true, activate: false },
    {
      frontmostBundleId: "dev.herdr.app",
      getWindows: () => windows,
      onMakeDocument(url) {
        created = makeWindow(590, 1, [makeTab(1, "Lenta", url)]);
        windows.unshift(created);
      },
    }
  );
  assert.equal(response.ok, true);
  assert.equal(response.data.window_id, 590);
  assert.deepEqual(created._indexWrites, [2]);
  assert.deepEqual(existing._indexWrites, [1]);
  assert.deepEqual(prevAppActivations, [2]);
  assert.equal(safariActivations.length, 0);
  passed++;
}

// 3. open --new-window --no-activate when Safari itself is frontmost restores user window without app reactivate
{
  const existing = makeWindow(484, 1, [makeTab(1, "YouTube", "https://youtube.com")]);
  let created = null;
  const windows = [existing];

  const { response, prevAppActivations } = runBridge(
    { action: "open_tab", url: "https://lenta.com/", new_window: true, activate: false },
    {
      frontmostBundleId: "com.apple.Safari",
      getWindows: () => windows,
      onMakeDocument(url) {
        created = makeWindow(591, 1, [makeTab(1, "Lenta", url)]);
        windows.unshift(created);
      },
    }
  );
  assert.equal(response.ok, true);
  assert.equal(response.data.window_id, 591);
  assert.deepEqual(created._indexWrites, [2]);
  assert.deepEqual(existing._indexWrites, [1]);
  assert.equal(prevAppActivations.length, 0);
  passed++;
}

// 4. open background tab in existing window (--no-activate without --new-window)
{
  const tab1 = makeTab(1, "YouTube", "https://youtube.com");
  const existing = makeWindow(484, 1, [tab1]);

  const { response, safariActivations, prevAppActivations } = runBridge(
    { action: "open_tab", url: "https://lenta.com/", new_window: false, activate: false },
    {
      frontmostBundleId: "dev.herdr.app",
      getWindows: () => [existing],
    }
  );
  assert.equal(response.ok, true);
  assert.equal(response.data.window_id, 484);
  assert.equal(response.data.tab_index, 2);
  assert.equal(existing._tabWrites.length, 0);
  assert.equal(existing._indexWrites.length, 0);
  assert.equal(safariActivations.length, 0);
  assert.equal(prevAppActivations.length, 0);
  passed++;
}

// 5. cold launch (0 windows) matches URL when session restore adds multiple windows
{
  const windows = [];
  const { response } = runBridge(
    { action: "open_tab", url: "https://target.example/", new_window: false, activate: false },
    {
      running: false,
      frontmostBundleId: "dev.herdr.app",
      getWindows: () => windows,
      onMakeDocument(url) {
        windows.push(makeWindow(10, 1, [makeTab(1, "Old", "https://old.example/")]));
        windows.push(makeWindow(11, 2, [makeTab(1, "New", url)]));
      },
    }
  );
  assert.equal(response.ok, true);
  assert.equal(response.data.window_id, 11);
  passed++;
}

// 6. focus --no-front switches tab silently without raising window or activating Safari
{
  const t1 = makeTab(1, "One", "https://one.example/");
  const t2 = makeTab(2, "Two", "https://two.example/");
  const bgWin = makeWindow(500, 2, [t1, t2], 0);
  const frontWin = makeWindow(484, 1, [makeTab(1, "YouTube", "https://youtube.com")]);

  const { response, safariActivations } = runBridge(
    { action: "focus_tab", window_id: 500, tab_index: 2, bring_to_front: false },
    {
      getWindows: () => [frontWin, bgWin],
    }
  );
  assert.equal(response.ok, true);
  assert.equal(response.data.window_id, 500);
  assert.equal(response.data.tab_index, 2);
  assert.equal(bgWin._tabWrites.length, 1);
  assert.equal(bgWin._indexWrites.length, 0);
  assert.equal(safariActivations.length, 0);
  passed++;
}

// 7. focus (default bring_to_front=true) raises window and activates Safari
{
  const t1 = makeTab(1, "One", "https://one.example/");
  const t2 = makeTab(2, "Two", "https://two.example/");
  const bgWin = makeWindow(500, 2, [t1, t2], 0);
  const frontWin = makeWindow(484, 1, [makeTab(1, "YouTube", "https://youtube.com")]);

  const { response, safariActivations } = runBridge(
    { action: "focus_tab", window_id: 500, tab_index: 2, bring_to_front: true },
    {
      getWindows: () => [frontWin, bgWin],
    }
  );
  assert.equal(response.ok, true);
  assert.equal(bgWin._tabWrites.length, 1);
  assert.deepEqual(bgWin._indexWrites, [1]);
  assert.equal(safariActivations.length, 1);
  passed++;
}

// 8. open foreground tab in existing window (default activate=true) raises window & activates Safari
{
  const tab1 = makeTab(1, "YouTube", "https://youtube.com");
  const existing = makeWindow(484, 2, [tab1]);

  const { response, safariActivations, prevAppActivations } = runBridge(
    { action: "open_tab", url: "https://example.com/", new_window: false, activate: true },
    {
      frontmostBundleId: "dev.herdr.app",
      getWindows: () => [existing],
    }
  );
  assert.equal(response.ok, true);
  assert.equal(response.data.window_id, 484);
  assert.equal(response.data.tab_index, 2);
  assert.equal(existing._tabWrites.length, 1);
  assert.deepEqual(existing._indexWrites, [1]);
  assert.equal(safariActivations.length, 1);
  assert.equal(prevAppActivations.length, 0);
  passed++;
}

// 9. run_js enforces block/Screen Time/allowlist policy BEFORE calling safari.doJavaScript
{
  const blockedTab = makeTab(1, "Vault", "https://app.secret.bank/account");
  const stBlockedTab = makeTab(2, "Forum Blocked", "https://forum.example:8443/blocked-section/thread/1?x=1");
  const stAllowedTab = makeTab(3, "Forum Ok", "https://forum.example/general");
  const aboutTab = makeTab(4, "Blank", "about:blank");
  const win = makeWindow(484, 1, [blockedTab, stBlockedTab, stAllowedTab, aboutTab]);

  const envPolicy = {
    block_rules: [
      { host: "secret.bank", path_prefix: "", source: "env", display: "secret.bank" },
      {
        host: "forum.example",
        path_prefix: "/blocked-section",
        source: "screen_time",
        display: "forum.example/blocked-section",
      },
    ],
    allow_rules: [],
  };

  const r1 = runBridge(
    { action: "run_js", window_id: 484, tab_index: 1, code: "1+1", policy: envPolicy },
    { getWindows: () => [win] }
  );
  assert.equal(r1.response.ok, false);
  assert.equal(r1.response.code, "BLOCKED_DOMAIN");
  assert.match(r1.response.error, /SAFARI_BLOCKED_DOMAINS/);
  assert.equal(r1.jsCalls.length, 0);

  const r2 = runBridge(
    { action: "run_js", window_id: 484, tab_index: 2, code: "1+1", policy: envPolicy },
    { getWindows: () => [win] }
  );
  assert.equal(r2.response.ok, false);
  assert.equal(r2.response.code, "BLOCKED_DOMAIN");
  assert.match(r2.response.error, /macOS Screen Time/);
  assert.equal(r2.jsCalls.length, 0);

  const r3 = runBridge(
    { action: "run_js", window_id: 484, tab_index: 3, code: "1+1", policy: envPolicy },
    { getWindows: () => [win] }
  );
  assert.equal(r3.response.ok, true);
  assert.equal(r3.jsCalls.length, 1);

  const allowPolicy = {
    block_rules: [],
    allow_rules: [{ host: "docs.python.org", path_prefix: "", source: "allowlist", display: "docs.python.org" }],
  };
  const r4 = runBridge(
    { action: "run_js", window_id: 484, tab_index: 3, code: "1+1", policy: allowPolicy },
    { getWindows: () => [win] }
  );
  assert.equal(r4.response.ok, false);
  assert.equal(r4.response.code, "BLOCKED_DOMAIN");
  assert.match(r4.response.error, /SAFARI_ALLOWED_DOMAINS/);
  assert.equal(r4.jsCalls.length, 0);

  const r5 = runBridge(
    { action: "run_js", window_id: 484, tab_index: 4, code: "1+1", policy: allowPolicy },
    { getWindows: () => [win] }
  );
  assert.equal(r5.response.ok, true);
  assert.equal(r5.jsCalls.length, 1);
  passed++;
}

// 10. windows.byId fast path skips full window enumeration & include_meta=false skips tab.name()
{
  const t1 = makeTab(1, "One", "https://one.example/");
  const t2 = makeTab(2, "Two", "https://two.example/");
  const w1 = makeWindow(484, 1, [t1]);
  const w2 = makeWindow(500, 2, [t2]);
  const emptyWin = makeWindow(600, 3, []);

  const rFast = runBridge(
    { action: "run_js", window_id: 500, tab_index: 1, code: "1+1", include_meta: false },
    { getWindows: () => [w1, w2, emptyWin] }
  );
  assert.equal(rFast.response.ok, true);
  assert.equal(rFast.windowsByIdCalls, 1);
  assert.equal(rFast.windowsListCalls, 0);
  assert.equal(t2._nameCalls, 0);
  assert.equal(t2._urlCalls, 1);

  const rMissing = runBridge(
    { action: "run_js", window_id: 999, tab_index: 1, code: "1+1" },
    { getWindows: () => [w1, w2] }
  );
  assert.equal(rMissing.response.ok, false);
  assert.equal(rMissing.response.code, "WINDOW_NOT_FOUND");

  const rEmpty = runBridge(
    { action: "run_js", window_id: 600, tab_index: 1, code: "1+1" },
    { getWindows: () => [w1, emptyWin] }
  );
  assert.equal(rEmpty.response.ok, false);
  assert.equal(rEmpty.response.code, "WINDOW_NOT_FOUND");
  passed++;
}

// 11. list_tabs batches win.tabs.name()/url() without per-tab Apple Events
{
  const t1 = makeTab(1, "Alpha", "https://alpha.example/");
  const t2 = makeTab(2, "Beta", "https://beta.example/");
  const w1 = makeWindow(484, 1, [t1, t2], 1);

  const r = runBridge({ action: "list_tabs" }, { getWindows: () => [w1] });
  assert.equal(r.response.ok, true);
  assert.equal(r.response.data.windows[0].tabs.length, 2);
  assert.equal(r.response.data.windows[0].tabs[1].active, true);
  assert.equal(r.response.data.windows[0].tabs[1].title, "Beta");
  assert.equal(t1._nameCalls, 0);
  assert.equal(t1._urlCalls, 0);
  assert.equal(t2._nameCalls, 0);
  assert.equal(t2._urlCalls, 0);
  passed++;
}

// 12. run_js with focus=true switches tab silently (no raise/activate) AFTER policy check
{
  const t1 = makeTab(1, "Active", "https://ok.example/1");
  const t2 = makeTab(2, "Bg", "https://ok.example/2");
  const t3 = makeTab(3, "Blocked", "https://secret.bank/vault");
  const bgWin = makeWindow(500, 2, [t1, t2, t3], 0);
  const envPolicy = {
    block_rules: [{ host: "secret.bank", path_prefix: "", source: "env", display: "secret.bank" }],
    allow_rules: [],
  };

  // Blocked tab is rejected before switching currentTab
  const rBlk = runBridge(
    { action: "run_js", window_id: 500, tab_index: 3, code: "1+1", focus: true, policy: envPolicy },
    { getWindows: () => [bgWin] }
  );
  assert.equal(rBlk.response.ok, false);
  assert.equal(rBlk.response.code, "BLOCKED_DOMAIN");
  assert.equal(bgWin._tabWrites.length, 0);
  assert.equal(rBlk.jsCalls.length, 0);

  // Allowed background tab switches silently without raising window or activating Safari
  const rOk = runBridge(
    { action: "run_js", window_id: 500, tab_index: 2, code: "1+1", focus: true, policy: envPolicy },
    { getWindows: () => [bgWin] }
  );
  assert.equal(rOk.response.ok, true);
  assert.equal(bgWin._tabWrites.length, 1);
  assert.equal(bgWin._indexWrites.length, 0);
  assert.equal(rOk.safariActivations.length, 0);
  assert.equal(rOk.jsCalls.length, 1);
  passed++;
}

// 13. close_tabs by window_id closes all tabs highest-to-lowest in 1 call
{
  const closeOrder = [];
  const t1 = makeTab(1, "One", "https://one.example/");
  const t2 = makeTab(2, "Two", "https://two.example/");
  const t3 = makeTab(3, "Three", "https://three.example/");
  t1.close = () => closeOrder.push(1);
  t2.close = () => closeOrder.push(2);
  t3.close = () => closeOrder.push(3);
  const w = makeWindow(700, 2, [t1, t2, t3]);

  const r = runBridge({ action: "close_tabs", window_id: 700 }, { getWindows: () => [w] });
  assert.equal(r.response.ok, true);
  assert.equal(r.response.data.closed_count, 3);
  assert.deepEqual(closeOrder, [3, 2, 1]);
  assert.equal(r.windowsByIdCalls, 1);
  assert.equal(r.windowsListCalls, 0);

  const rMissing = runBridge({ action: "close_tabs", window_id: 999 }, { getWindows: () => [w] });
  assert.equal(rMissing.response.ok, true);
  assert.equal(rMissing.response.data.closed_count, 0);
  passed++;
}

// 14. navigate_url returns previous_url for stale-page guard
{
  const t1 = makeTab(1, "Old", "https://old.example/search");
  let writtenUrl = null;
  Object.defineProperty(t1, "url", {
    get() {
      return () => t1._url;
    },
    set(val) {
      writtenUrl = val;
      t1._url = val;
    },
  });
  const w = makeWindow(484, 1, [t1]);
  const r = runBridge(
    { action: "navigate_url", window_id: 484, tab_index: 1, url: "https://new.example/item" },
    { getWindows: () => [w] }
  );
  assert.equal(r.response.ok, true);
  assert.equal(writtenUrl, "https://new.example/item");
  assert.equal(r.response.data.previous_url, "https://old.example/search");
  assert.equal(r.response.data.url, "https://new.example/item");
  passed++;
}

console.log(JSON.stringify({ ok: true, tests: passed }));
