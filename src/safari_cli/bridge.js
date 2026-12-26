// This Source Code Form is subject to the terms of the King Public
// License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
// Exclusion and Reservation of Rights), and is "Incompatible With
// Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
// distributed with this file, You can obtain one at
// https://github.com/gridness/kplnc/blob/main/LICENSE.

ObjC.import("Foundation");
ObjC.import("AppKit");

(() => {
  function getFrontmostApp() {
    try {
      const ws = $.NSWorkspace.sharedWorkspace;
      const app = ws ? ws.frontmostApplication : null;
      if (!app) {
        return null;
      }
      const bundleId = app.bundleIdentifier ? String(ObjC.unwrap(app.bundleIdentifier)) : "";
      return { app, bundleId };
    } catch (_) {
      return null;
    }
  }

  function restoreFrontmostApp(prev) {
    if (!prev || !prev.app || prev.bundleId === "com.apple.Safari") {
      return;
    }
    try {
      const flag = Number($.NSApplicationActivateIgnoringOtherApps || 2);
      prev.app.activateWithOptions(flag);
    } catch (_) {
      // Best-effort focus restoration when opening a background Safari window.
    }
  }
  function readStdinJson() {
    const data = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile;
    if (!data || Number(data.length) === 0) {
      return {};
    }
    const raw = $.NSString.alloc.initWithDataEncoding(data, $.NSUTF8StringEncoding);
    const text = raw ? ObjC.unwrap(raw) : "";
    return text.trim() ? JSON.parse(text) : {};
  }

  function safeCall(fn, fallback) {
    try {
      const value = fn();
      return value === undefined || value === null ? fallback : value;
    } catch (_) {
      return fallback;
    }
  }

  function makeError(code, message) {
    const err = new Error(message);
    err.code = code;
    return err;
  }

  function parseUrlHostPath(rawUrl) {
    const s = String(rawUrl || "").trim();
    const schemeIdx = s.indexOf("://");
    if (!s || schemeIdx === -1) {
      return { hostname: "", path: "/" };
    }
    const rest = s.slice(schemeIdx + 3);
    const pathStart = rest.search(/[/?#]/);
    let authority = pathStart === -1 ? rest : rest.slice(0, pathStart);
    let pathPart = pathStart === -1 ? "/" : rest.slice(pathStart);
    const qIdx = pathPart.search(/[?#]/);
    if (qIdx !== -1) {
      pathPart = pathPart.slice(0, qIdx);
    }
    if (!pathPart) {
      pathPart = "/";
    }
    const atIdx = authority.lastIndexOf("@");
    if (atIdx !== -1) {
      authority = authority.slice(atIdx + 1);
    }
    let host = authority;
    if (host.startsWith("[")) {
      const endBracket = host.indexOf("]");
      host = endBracket !== -1 ? host.slice(1, endBracket) : host;
    } else {
      const colonIdx = host.indexOf(":");
      if (colonIdx !== -1) {
        host = host.slice(0, colonIdx);
      }
    }
    return {
      hostname: host.toLowerCase().replace(/\.+$/, ""),
      path: pathPart.toLowerCase(),
    };
  }

  function ruleMatchesUrl(rule, parsed) {
    const host = String((rule && rule.host) || "").toLowerCase();
    if (!parsed.hostname || !host) {
      return false;
    }
    if (parsed.hostname !== host && !parsed.hostname.endsWith(`.${host}`)) {
      return false;
    }
    const prefix = String((rule && rule.path_prefix) || "").toLowerCase();
    if (!prefix) {
      return true;
    }
    return parsed.path === prefix || parsed.path.startsWith(`${prefix}/`);
  }

  function assertUrlPolicy(url, policy) {
    if (!policy) {
      return;
    }
    const raw = String(url || "").trim();
    if (!raw) {
      return;
    }
    const parsed = parseUrlHostPath(raw);
    const blockRules = Array.isArray(policy.block_rules) ? policy.block_rules : [];
    for (let i = 0; i < blockRules.length; i++) {
      const rule = blockRules[i];
      if (ruleMatchesUrl(rule, parsed)) {
        const display =
          rule.display || (rule.path_prefix ? `${rule.host}${rule.path_prefix}` : rule.host);
        if (rule.source === "screen_time") {
          throw makeError(
            "BLOCKED_DOMAIN",
            `Access blocked by macOS Screen Time rule '${display}' for URL: ${raw}`
          );
        }
        throw makeError(
          "BLOCKED_DOMAIN",
          `Access blocked by SAFARI_BLOCKED_DOMAINS rule '${display}' for URL: ${raw}`
        );
      }
    }
    const allowRules = Array.isArray(policy.allow_rules) ? policy.allow_rules : [];
    if (allowRules.length > 0 && !raw.toLowerCase().startsWith("about:")) {
      const allowed = allowRules.some((r) => ruleMatchesUrl(r, parsed));
      if (!allowed) {
        const detail = allowRules.map((r) => r.display || r.host).join(", ");
        throw makeError(
          "BLOCKED_DOMAIN",
          `Access blocked: URL is not in SAFARI_ALLOWED_DOMAINS (${detail}): ${raw}`
        );
      }
    }
  }

  function getBrowserWindows(safari) {
    const windows = [];
    const allWindows = safari.windows();
    for (let i = 0; i < allWindows.length; i++) {
      const win = allWindows[i];
      let tabs;
      try {
        tabs = win.tabs();
      } catch (err) {
        if (err && Number(err.errorNumber) === -1743) {
          throw err;
        }
        continue;
      }
      if (!tabs || tabs.length === 0) {
        continue;
      }
      const winId = safeCall(() => Number(win.id()), null);
      const winIndex = safeCall(() => Number(win.index()), i + 1);
      if (winId === null || Number.isNaN(winId)) {
        continue;
      }
      windows.push({ win, id: winId, index: winIndex, tabs });
    }
    windows.sort((a, b) => a.index - b.index);
    return windows;
  }

  function requireSafariRunning(safari) {
    if (!safari.running()) {
      throw makeError(
        "SAFARI_NOT_RUNNING",
        "Safari is not running. Open Safari or run `safari open` first."
      );
    }
  }

  function resolveWindow(safari, windowId) {
    if (windowId !== undefined && windowId !== null) {
      const targetId = Number(windowId);
      if (safari.windows && typeof safari.windows.byId === "function") {
        let win = null;
        let tabs = null;
        try {
          win = safari.windows.byId(targetId);
          tabs = win.tabs();
        } catch (err) {
          if (err && Number(err.errorNumber) === -1743) {
            throw err;
          }
          tabs = null;
        }
        if (win && tabs && tabs.length > 0) {
          return { win, id: targetId, index: 0, tabs };
        }
        throw makeError(
          "WINDOW_NOT_FOUND",
          `Safari window ${windowId} not found. Run \`safari tabs\` to inspect open windows.`
        );
      }
    }

    const windows = getBrowserWindows(safari);
    if (windows.length === 0) {
      throw makeError(
        "NO_WINDOWS",
        "Safari has no open browser windows. Run `safari open` to open one."
      );
    }
    if (windowId !== undefined && windowId !== null) {
      const found = windows.find((w) => w.id === Number(windowId));
      if (!found) {
        throw makeError(
          "WINDOW_NOT_FOUND",
          `Safari window ${windowId} not found. Run \`safari tabs\` to inspect open windows.`
        );
      }
      return found;
    }
    return windows[0];
  }

  function resolveTab(safari, windowId, tabIndex, options) {
    const opts = options || {};
    const entry = resolveWindow(safari, windowId);
    const tabs = entry.tabs;
    let tab;
    let resolvedIndex;

    if (tabIndex !== undefined && tabIndex !== null) {
      const idx = Number(tabIndex);
      if (!Number.isInteger(idx) || idx < 1 || idx > tabs.length) {
        throw makeError(
          "TAB_NOT_FOUND",
          `Tab index ${tabIndex} out of range (1..${tabs.length}) in window ${entry.id}.`
        );
      }
      tab = tabs[idx - 1];
      resolvedIndex = idx;
    } else {
      tab = safeCall(() => entry.win.currentTab(), null);
      if (!tab) {
        tab = tabs[0];
      }
      resolvedIndex = safeCall(() => Number(tab.index()), 1);
    }

    return {
      win: entry.win,
      window_id: entry.id,
      tab,
      tab_index: resolvedIndex,
      title: opts.skipTitle ? "" : String(safeCall(() => tab.name(), "")),
      url: opts.skipUrl ? "" : String(safeCall(() => tab.url(), "")),
    };
  }

  function readWindowTabMeta(entry) {
    const count = entry.tabs.length;
    if (
      entry.win &&
      entry.win.tabs &&
      typeof entry.win.tabs.name === "function" &&
      typeof entry.win.tabs.url === "function"
    ) {
      const names = safeCall(() => entry.win.tabs.name(), null);
      const urls = safeCall(() => entry.win.tabs.url(), null);
      if (
        Array.isArray(names) &&
        Array.isArray(urls) &&
        names.length === count &&
        urls.length === count
      ) {
        const items = [];
        for (let i = 0; i < count; i++) {
          items.push({
            tab_index: i + 1,
            title: String(names[i] || ""),
            url: String(urls[i] || ""),
          });
        }
        return items;
      }
    }
    return entry.tabs.map((tab, tIdx) => ({
      tab_index: safeCall(() => Number(tab.index()), tIdx + 1),
      title: String(safeCall(() => tab.name(), "")),
      url: String(safeCall(() => tab.url(), "")),
    }));
  }

  function normalizeBounds(raw) {
    return {
      x: Math.round(Number(raw.x || 0)),
      y: Math.round(Number(raw.y || 0)),
      width: Math.round(Number(raw.width || 0)),
      height: Math.round(Number(raw.height || 0)),
    };
  }

  function listTabs(safari) {
    if (!safari.running()) {
      return { running: false, windows: [] };
    }
    const windows = getBrowserWindows(safari);
    const result = windows.map((entry, idx) => {
      const current = safeCall(() => entry.win.currentTab(), null);
      const currentIdx = current ? safeCall(() => Number(current.index()), -1) : -1;
      const tabItems = readWindowTabMeta(entry).map((meta) => ({
        tab_index: meta.tab_index,
        active: meta.tab_index === currentIdx,
        title: meta.title,
        url: meta.url,
      }));
      return {
        window_id: entry.id,
        frontmost: idx === 0,
        tabs: tabItems,
      };
    });
    return { running: true, windows: result };
  }

  function openTab(safari, payload) {
    const url = payload.url || "about:blank";
    const activate = payload.activate !== false;
    const requestedWinId = payload.window_id;
    const prevApp = !activate ? getFrontmostApp() : null;

    if (!safari.running()) {
      safari.launch();
    }

    const windows = getBrowserWindows(safari);
    if (windows.length === 0 || payload.new_window === true) {
      const beforeIds = new Set(windows.map((w) => w.id));
      const prevFrontWindowId = windows.length > 0 ? windows[0].id : null;
      const doc = safari.Document({ url });
      doc.make();
      let createdWin = null;
      let currentWindows = [];
      for (let attempt = 0; attempt < 40; attempt++) {
        currentWindows = getBrowserWindows(safari);
        const newWindows = currentWindows.filter((w) => !beforeIds.has(w.id));
        if (newWindows.length > 0) {
          createdWin =
            newWindows.find((w) =>
              w.tabs.some((t) => String(safeCall(() => t.url(), "")) === url)
            ) || newWindows[0];
          break;
        }
        delay(0.05);
      }
      if (!createdWin) {
        throw makeError(
          "OPEN_FAILED",
          "Created Safari document, but no new browser window appeared."
        );
      }
      if (!activate) {
        if (prevFrontWindowId !== null) {
          try {
            createdWin.win.index = currentWindows.length;
          } catch (_) {
            // Ignore Spaces z-order restrictions.
          }
          const prevWin = currentWindows.find((w) => w.id === prevFrontWindowId);
          if (prevWin) {
            try {
              prevWin.win.index = 1;
            } catch (_) {
              // Ignore Spaces z-order restrictions.
            }
          }
        }
        restoreFrontmostApp(prevApp);
      } else {
        try {
          createdWin.win.index = 1;
        } catch (_) {
          // Ignore Spaces z-order restrictions.
        }
        safari.activate();
      }
      const tab = safeCall(() => createdWin.win.currentTab(), createdWin.tabs[0]);
      return {
        window_id: createdWin.id,
        tab_index: safeCall(() => Number(tab.index()), 1),
        title: String(safeCall(() => tab.name(), "")),
        url: String(safeCall(() => tab.url(), url)),
      };
    }

    const entry = resolveWindow(safari, requestedWinId);
    const newTab = safari.Tab({ url });
    entry.win.tabs.push(newTab);
    const updatedTabs = entry.win.tabs();
    const created = updatedTabs[updatedTabs.length - 1];
    if (activate) {
      entry.win.currentTab = created;
      try {
        entry.win.index = 1;
      } catch (_) {
        // Some macOS Spaces configurations ignore direct window z-index writes.
      }
      safari.activate();
    }
    return {
      window_id: entry.id,
      tab_index: safeCall(() => Number(created.index()), updatedTabs.length),
      title: String(safeCall(() => created.name(), "")),
      url: String(safeCall(() => created.url(), url)),
    };
  }

  function focusTab(safari, payload) {
    requireSafariRunning(safari);
    const target = resolveTab(safari, payload.window_id, payload.tab_index);
    target.win.currentTab = target.tab;
    if (payload.bring_to_front !== false) {
      try {
        target.win.index = 1;
      } catch (_) {
        // Some macOS Spaces configurations ignore direct window z-index writes.
      }
      safari.activate();
    }
    return {
      window_id: target.window_id,
      tab_index: target.tab_index,
      title: String(safeCall(() => target.tab.name(), target.title)),
      url: String(safeCall(() => target.tab.url(), target.url)),
    };
  }

  function switchTabSilent(safari, payload) {
    requireSafariRunning(safari);
    const entry = resolveWindow(safari, payload.window_id);
    const current = safeCall(() => entry.win.currentTab(), null);
    const prevIdx = current ? safeCall(() => Number(current.index()), 1) : 1;
    const target = resolveTab(safari, entry.id, payload.tab_index);
    if (target.tab_index !== prevIdx) {
      target.win.currentTab = target.tab;
    }
    return {
      window_id: target.window_id,
      previous_tab_index: prevIdx,
      tab_index: target.tab_index,
      title: String(safeCall(() => target.tab.name(), target.title)),
      url: String(safeCall(() => target.tab.url(), target.url)),
    };
  }

  function closeTab(safari, payload) {
    requireSafariRunning(safari);
    const target = resolveTab(safari, payload.window_id, payload.tab_index);
    const info = {
      closed: true,
      window_id: target.window_id,
      tab_index: target.tab_index,
      title: target.title,
      url: target.url,
    };
    target.tab.close();
    return info;
  }

  function closeTabs(safari, payload) {
    requireSafariRunning(safari);
    if (
      payload.window_id !== undefined &&
      payload.window_id !== null &&
      !Array.isArray(payload.targets)
    ) {
      let entry;
      try {
        entry = resolveWindow(safari, payload.window_id);
      } catch (err) {
        if (err && (err.code === "WINDOW_NOT_FOUND" || err.code === "NO_WINDOWS")) {
          return { closed_count: 0, closed: [] };
        }
        throw err;
      }
      const meta = readWindowTabMeta(entry);
      const closed = [];
      for (let i = entry.tabs.length - 1; i >= 0; i--) {
        const item = meta[i] || { tab_index: i + 1, title: "", url: "" };
        closed.push({
          window_id: entry.id,
          tab_index: item.tab_index,
          title: item.title,
          url: item.url,
        });
        entry.tabs[i].close();
      }
      return {
        closed_count: closed.length,
        closed,
      };
    }

    const targets = Array.isArray(payload.targets) ? payload.targets : [];
    const byWindow = new Map();
    for (let i = 0; i < targets.length; i++) {
      const item = targets[i];
      const wid = Number(item.window_id);
      const tidx = Number(item.tab_index);
      if (!Number.isInteger(wid) || !Number.isInteger(tidx) || tidx < 1) {
        continue;
      }
      if (!byWindow.has(wid)) {
        byWindow.set(wid, new Set());
      }
      byWindow.get(wid).add(tidx);
    }

    const closed = [];
    for (const [wid, idxSet] of byWindow.entries()) {
      const sorted = Array.from(idxSet).sort((a, b) => b - a);
      for (let i = 0; i < sorted.length; i++) {
        const tidx = sorted[i];
        let target;
        try {
          target = resolveTab(safari, wid, tidx);
        } catch (_) {
          continue;
        }
        closed.push({
          window_id: target.window_id,
          tab_index: target.tab_index,
          title: target.title,
          url: target.url,
        });
        target.tab.close();
      }
    }

    return {
      closed_count: closed.length,
      closed,
    };
  }

  function getWindowBounds(safari, payload) {
    requireSafariRunning(safari);
    const entry = resolveWindow(safari, payload.window_id);
    const bounds = safeCall(() => entry.win.bounds(), null);
    if (!bounds) {
      throw makeError("BOUNDS_FAILED", `Could not read bounds for Safari window ${entry.id}.`);
    }
    return {
      window_id: entry.id,
      bounds: normalizeBounds(bounds),
    };
  }

  function setWindowBounds(safari, payload) {
    requireSafariRunning(safari);
    const entry = resolveWindow(safari, payload.window_id);
    const current = normalizeBounds(safeCall(() => entry.win.bounds(), { x: 0, y: 25, width: 1280, height: 800 }));
    const next = {
      x: payload.x !== undefined && payload.x !== null ? Math.round(Number(payload.x)) : current.x,
      y: payload.y !== undefined && payload.y !== null ? Math.round(Number(payload.y)) : current.y,
      width:
        payload.width !== undefined && payload.width !== null
          ? Math.max(200, Math.round(Number(payload.width)))
          : current.width,
      height:
        payload.height !== undefined && payload.height !== null
          ? Math.max(200, Math.round(Number(payload.height)))
          : current.height,
    };
    entry.win.bounds = next;
    const after = normalizeBounds(safeCall(() => entry.win.bounds(), next));
    return {
      window_id: entry.id,
      bounds: after,
    };
  }

  function navigateUrl(safari, payload) {
    requireSafariRunning(safari);
    const target = resolveTab(safari, payload.window_id, payload.tab_index, { skipTitle: true });
    const prevUrl = target.url;
    target.tab.url = payload.url;
    return {
      window_id: target.window_id,
      tab_index: target.tab_index,
      previous_url: prevUrl,
      url: payload.url,
      title: "",
    };
  }

  function getTabInfo(safari, payload) {
    requireSafariRunning(safari);
    const target = resolveTab(safari, payload.window_id, payload.tab_index);
    return {
      window_id: target.window_id,
      tab_index: target.tab_index,
      title: target.title,
      url: target.url,
    };
  }

  function runJs(safari, payload) {
    requireSafariRunning(safari);
    const includeMeta = payload.include_meta !== false;
    const target = resolveTab(safari, payload.window_id, payload.tab_index, { skipTitle: true });
    assertUrlPolicy(target.url, payload.policy);
    if (payload.focus === true) {
      const current = safeCall(() => target.win.currentTab(), null);
      const currentIdx = current ? safeCall(() => Number(current.index()), -1) : -1;
      if (currentIdx !== target.tab_index) {
        target.win.currentTab = target.tab;
      }
    }
    const raw = safari.doJavaScript(payload.code, { in: target.tab });
    return {
      window_id: target.window_id,
      tab_index: target.tab_index,
      title: includeMeta ? String(safeCall(() => target.tab.name(), "")) : "",
      url: includeMeta ? String(safeCall(() => target.tab.url(), target.url)) : target.url,
      result: raw === undefined ? null : raw,
    };
  }

  try {
    const payload = readStdinJson();
    const safari = Application("Safari");
    const action = payload.action;
    let data;

    switch (action) {
      case "list_tabs":
        data = listTabs(safari);
        break;
      case "open_tab":
        data = openTab(safari, payload);
        break;
      case "focus_tab":
        data = focusTab(safari, payload);
        break;
      case "switch_tab_silent":
        data = switchTabSilent(safari, payload);
        break;
      case "close_tab":
        data = closeTab(safari, payload);
        break;
      case "close_tabs":
        data = closeTabs(safari, payload);
        break;
      case "get_window_bounds":
        data = getWindowBounds(safari, payload);
        break;
      case "set_window_bounds":
        data = setWindowBounds(safari, payload);
        break;
      case "navigate_url":
        data = navigateUrl(safari, payload);
        break;
      case "get_tab_info":
        data = getTabInfo(safari, payload);
        break;
      case "run_js":
        data = runJs(safari, payload);
        break;
      default:
        throw makeError("UNKNOWN_ACTION", `Unknown bridge action: ${action}`);
    }

    return JSON.stringify({ ok: true, data });
  } catch (err) {
    return JSON.stringify({
      ok: false,
      code: err && err.code ? String(err.code) : null,
      errorNumber: err && err.errorNumber !== undefined ? Number(err.errorNumber) : null,
      error: err && err.message ? String(err.message) : String(err),
    });
  }
})();
