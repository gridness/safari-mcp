// This Source Code Form is subject to the terms of the King Public
// License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
// Exclusion and Reservation of Rights), and is "Incompatible With
// Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
// distributed with this file, You can obtain one at
// https://github.com/gridness/kplnc/blob/main/LICENSE.

(() => {
  const ENGINE_VERSION = 1;
  if (window.__safariMcp && window.__safariMcp.version === ENGINE_VERSION) {
    return;
  }

  const state = window.__safariMcpState || { refs: Object.create(null) };
  window.__safariMcpState = state;

  const INTERACTIVE_ROLES = new Set([
    "button",
    "link",
    "textbox",
    "searchbox",
    "combobox",
    "listbox",
    "option",
    "checkbox",
    "radio",
    "switch",
    "tab",
    "menuitem",
    "menuitemcheckbox",
    "menuitemradio",
    "slider",
    "spinbutton",
    "treeitem",
  ]);

  const SKIP_TEXT_TAGS = new Set([
    "SCRIPT",
    "STYLE",
    "NOSCRIPT",
    "TEMPLATE",
    "SVG",
    "IFRAME",
    "HEAD",
    "META",
    "LINK",
  ]);

  const KEY_DEFS = {
    Enter: { key: "Enter", code: "Enter", keyCode: 13 },
    Escape: { key: "Escape", code: "Escape", keyCode: 27 },
    Esc: { key: "Escape", code: "Escape", keyCode: 27 },
    Tab: { key: "Tab", code: "Tab", keyCode: 9 },
    Backspace: { key: "Backspace", code: "Backspace", keyCode: 8 },
    Delete: { key: "Delete", code: "Delete", keyCode: 46 },
    Space: { key: " ", code: "Space", keyCode: 32 },
    " ": { key: " ", code: "Space", keyCode: 32 },
    ArrowUp: { key: "ArrowUp", code: "ArrowUp", keyCode: 38 },
    ArrowDown: { key: "ArrowDown", code: "ArrowDown", keyCode: 40 },
    ArrowLeft: { key: "ArrowLeft", code: "ArrowLeft", keyCode: 37 },
    ArrowRight: { key: "ArrowRight", code: "ArrowRight", keyCode: 39 },
    Home: { key: "Home", code: "Home", keyCode: 36 },
    End: { key: "End", code: "End", keyCode: 35 },
    PageUp: { key: "PageUp", code: "PageUp", keyCode: 33 },
    PageDown: { key: "PageDown", code: "PageDown", keyCode: 34 },
  };

  function cleanText(str, maxLen) {
    const collapsed = String(str || "").replace(/\s+/g, " ").trim();
    if (!maxLen || collapsed.length <= maxLen) {
      return collapsed;
    }
    return collapsed.slice(0, maxLen - 1) + "…";
  }

  function isVisible(el) {
    if (!el || el.nodeType !== 1) return false;
    if (el.hidden) return false;
    if (el.getAttribute("aria-hidden") === "true") return false;
    const win = el.ownerDocument && el.ownerDocument.defaultView ? el.ownerDocument.defaultView : window;
    const style = win.getComputedStyle(el);
    if (!style) return false;
    if (style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse") {
      return false;
    }
    if (parseFloat(style.opacity) === 0) return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  function isInteractive(el) {
    const tag = el.tagName;
    if (tag === "A") return el.hasAttribute("href") || el.hasAttribute("onclick");
    if (tag === "BUTTON" || tag === "SELECT" || tag === "TEXTAREA" || tag === "SUMMARY") return true;
    if (tag === "INPUT") {
      const type = (el.getAttribute("type") || "text").toLowerCase();
      return type !== "hidden";
    }
    if (el.isContentEditable) {
      const parent = el.parentElement;
      return !parent || !parent.isContentEditable;
    }
    const role = (el.getAttribute("role") || "").toLowerCase();
    if (role && INTERACTIVE_ROLES.has(role)) return true;
    if (el.hasAttribute("onclick")) return true;
    const tabIndexAttr = el.getAttribute("tabindex");
    if (tabIndexAttr !== null) {
      const parsed = parseInt(tabIndexAttr, 10);
      if (!Number.isNaN(parsed) && parsed >= 0 && tag !== "BODY" && tag !== "HTML") {
        return true;
      }
    }
    return false;
  }

  function getLabel(el) {
    const ariaLabel = cleanText(el.getAttribute("aria-label"), 120);
    if (ariaLabel) return ariaLabel;

    const labelledBy = el.getAttribute("aria-labelledby");
    if (labelledBy) {
      const doc = el.ownerDocument || document;
      const parts = labelledBy
        .split(/\s+/)
        .map((id) => {
          const node = doc.getElementById(id);
          return node ? cleanText(node.innerText || node.textContent, 80) : "";
        })
        .filter(Boolean);
      if (parts.length) return cleanText(parts.join(" "), 120);
    }

    if (el.labels && el.labels.length > 0) {
      const parts = Array.from(el.labels)
        .map((lbl) => cleanText(lbl.innerText || lbl.textContent, 80))
        .filter(Boolean);
      if (parts.length) return cleanText(parts.join(" "), 120);
    }

    if (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT") {
      const placeholder = cleanText(el.getAttribute("placeholder"), 100);
      if (placeholder) return placeholder;
      const title = cleanText(el.getAttribute("title"), 100);
      if (title) return title;
      const name = cleanText(el.getAttribute("name"), 80);
      if (name) return name;
      if (el.tagName === "INPUT" && ["submit", "button", "reset"].includes((el.type || "").toLowerCase())) {
        const val = cleanText(el.value, 80);
        if (val) return val;
      }
      return "";
    }

    const text = cleanText(el.innerText || el.textContent, 120);
    if (text) return text;

    const title = cleanText(el.getAttribute("title"), 100);
    if (title) return title;

    const img = el.querySelector && el.querySelector("img[alt]");
    if (img) {
      const alt = cleanText(img.getAttribute("alt"), 100);
      if (alt) return alt;
    }

    return cleanText(el.getAttribute("name"), 80);
  }

  function describeKind(el) {
    const tag = el.tagName.toLowerCase();
    const role = (el.getAttribute("role") || "").toLowerCase();
    if (tag === "a") return "link";
    if (tag === "button") return "button";
    if (tag === "textarea") return "textarea";
    if (tag === "select") return "select";
    if (tag === "input") return `input[${(el.getAttribute("type") || "text").toLowerCase()}]`;
    if (el.isContentEditable) return "textbox[editable]";
    if (role) return role;
    return tag;
  }

  function serializeElement(ref, el) {
    const tag = el.tagName.toLowerCase();
    const type = tag === "input" ? (el.getAttribute("type") || "text").toLowerCase() : null;
    const item = {
      ref,
      kind: describeKind(el),
      label: getLabel(el),
    };

    if (tag === "a") {
      const href = el.getAttribute("href");
      if (href) item.href = cleanText(href, 140);
    }

    if (tag === "input" || tag === "textarea") {
      if (type === "checkbox" || type === "radio") {
        item.checked = Boolean(el.checked);
      } else if (type === "password") {
        item.value = el.value ? "••••" : "";
      } else if (!["submit", "button", "reset", "image"].includes(type || "")) {
        item.value = cleanText(el.value, 120);
      }
      const placeholder = cleanText(el.getAttribute("placeholder"), 80);
      if (placeholder && placeholder !== item.label) {
        item.placeholder = placeholder;
      }
    } else if (el.isContentEditable) {
      item.value = cleanText(el.innerText || el.textContent, 120);
    } else if (tag === "select") {
      const selected = el.options[el.selectedIndex];
      item.value = selected ? cleanText(selected.textContent || selected.value, 80) : "";
      item.options = Array.from(el.options)
        .slice(0, 15)
        .map((opt) => cleanText(opt.textContent || opt.value, 60));
      if (el.options.length > 15) {
        item.moreOptions = el.options.length - 15;
      }
    }

    const ariaChecked = el.getAttribute("aria-checked");
    if (ariaChecked === "true" || ariaChecked === "false") {
      item.checked = ariaChecked === "true";
    }
    const ariaExpanded = el.getAttribute("aria-expanded");
    if (ariaExpanded === "true" || ariaExpanded === "false") {
      item.expanded = ariaExpanded === "true";
    }
    const ariaSelected = el.getAttribute("aria-selected");
    if (ariaSelected === "true") {
      item.selected = true;
    }
    if (el.disabled || el.getAttribute("aria-disabled") === "true") {
      item.disabled = true;
    }
    if (el.readOnly) {
      item.readonly = true;
    }
    if (el.required || el.getAttribute("aria-required") === "true") {
      item.required = true;
    }

    return item;
  }

  function walkTrees(root, visitElement, crossOriginIframes) {
    if (!root) return;
    const children = root.children || root.childNodes;
    if (!children) return;
    for (let i = 0; i < children.length; i++) {
      const node = children[i];
      if (!node || node.nodeType !== 1) continue;
      if (SKIP_TEXT_TAGS.has(node.tagName) && node.tagName !== "IFRAME") continue;

      if (node.tagName === "IFRAME") {
        let doc = null;
        try {
          doc = node.contentDocument;
        } catch (_) {
          doc = null;
        }
        if (doc && doc.documentElement) {
          walkTrees(doc.body || doc.documentElement, visitElement, crossOriginIframes);
        } else if (crossOriginIframes) {
          const src = node.getAttribute("src") || "(inline/cross-origin)";
          if (crossOriginIframes.length < 20) {
            crossOriginIframes.push(cleanText(src, 160));
          }
        }
        continue;
      }

      visitElement(node);

      if (node.shadowRoot) {
        walkTrees(node.shadowRoot, visitElement, crossOriginIframes);
      }
      walkTrees(node, visitElement, crossOriginIframes);
    }
  }

  function extractVisibleText(maxChars) {
    if (maxChars <= 0) return { text: "", truncated: false };
    const chunks = [];
    let total = 0;
    let truncated = false;

    function visitNode(root) {
      if (!root || truncated) return;
      const children = root.childNodes;
      if (!children) return;
      for (let i = 0; i < children.length; i++) {
        if (truncated) return;
        const node = children[i];
        if (node.nodeType === 3) {
          const parent = node.parentElement;
          if (!parent || SKIP_TEXT_TAGS.has(parent.tagName) || !isVisible(parent)) continue;
          const piece = String(node.nodeValue || "").replace(/\s+/g, " ").trim();
          if (!piece) continue;
          if (total + piece.length + 1 > maxChars) {
            const remain = maxChars - total;
            if (remain > 1) {
              chunks.push(piece.slice(0, remain - 1) + "…");
            }
            truncated = true;
            return;
          }
          chunks.push(piece);
          total += piece.length + 1;
        } else if (node.nodeType === 1) {
          if (SKIP_TEXT_TAGS.has(node.tagName)) {
            if (node.tagName === "IFRAME") {
              try {
                if (node.contentDocument && node.contentDocument.body) {
                  visitNode(node.contentDocument.body);
                }
              } catch (_) {
                // cross-origin iframe
              }
            }
            continue;
          }
          if (!isVisible(node)) continue;
          if (node.shadowRoot) visitNode(node.shadowRoot);
          visitNode(node);
        }
      }
    }

    visitNode(document.body || document.documentElement);
    return { text: chunks.join("\n"), truncated };
  }

  function querySelectorDeep(selector) {
    const direct = document.querySelector(selector);
    if (direct) return direct;
    let found = null;
    walkTrees(document.documentElement, (el) => {
      if (found) return;
      if (el.shadowRoot) {
        const hit = el.shadowRoot.querySelector(selector);
        if (hit) found = hit;
      }
    });
    if (found) return found;

    // Also search same-origin iframes.
    const iframes = document.querySelectorAll("iframe");
    for (let i = 0; i < iframes.length; i++) {
      try {
        const doc = iframes[i].contentDocument;
        if (doc) {
          const hit = doc.querySelector(selector);
          if (hit) return hit;
        }
      } catch (_) {
        // cross-origin
      }
    }
    return null;
  }

  function resolveTarget(args) {
    if (args.ref) {
      const normalized = String(args.ref).trim();
      const el = state.refs[normalized];
      if (!el) {
        throw new Error(
          `Element ref "${normalized}" not found. Call snapshot first to get fresh refs.`
        );
      }
      if (!el.isConnected) {
        throw new Error(
          `Element ref "${normalized}" is detached from the page. Call snapshot again.`
        );
      }
      return el;
    }
    if (args.selector) {
      const el = querySelectorDeep(args.selector);
      if (!el) {
        throw new Error(`No element matched selector: ${args.selector}`);
      }
      return el;
    }
    throw new Error("Provide either 'ref' (from snapshot) or 'selector'.");
  }

  function dispatchPointer(el, type, coords) {
    const win = el.ownerDocument && el.ownerDocument.defaultView ? el.ownerDocument.defaultView : window;
    const init = {
      bubbles: true,
      cancelable: true,
      composed: true,
      view: win,
      clientX: coords.x,
      clientY: coords.y,
      button: 0,
      buttons: type.includes("down") ? 1 : 0,
    };
    if (type.startsWith("pointer") && typeof win.PointerEvent === "function") {
      el.dispatchEvent(new win.PointerEvent(type, { ...init, pointerId: 1, pointerType: "mouse", isPrimary: true }));
    } else {
      el.dispatchEvent(new win.MouseEvent(type, init));
    }
  }

  function elementCenter(el) {
    const rect = el.getBoundingClientRect();
    return {
      x: Math.round(rect.left + rect.width / 2),
      y: Math.round(rect.top + rect.height / 2),
    };
  }

  function doSnapshot(args) {
    const maxElements = Math.max(1, Math.min(Number(args.maxElements || 200), 1000));
    const maxTextChars = Math.max(0, Math.min(Number(args.maxTextChars ?? 8000), 100000));
    const interactiveOnly = Boolean(args.interactiveOnly);

    const newRefs = Object.create(null);
    const elements = [];
    const crossOriginIframes = [];
    let totalInteractive = 0;

    walkTrees(
      document.body || document.documentElement,
      (el) => {
        if (!isInteractive(el) || !isVisible(el)) return;
        totalInteractive += 1;
        if (elements.length >= maxElements) return;
        const ref = `e${elements.length + 1}`;
        newRefs[ref] = el;
        elements.push(serializeElement(ref, el));
      },
      crossOriginIframes
    );

    state.refs = newRefs;

    const textResult = interactiveOnly
      ? { text: "", truncated: false }
      : extractVisibleText(maxTextChars);

    const docEl = document.documentElement;
    return {
      title: document.title || "",
      url: location.href || "",
      readyState: document.readyState || "",
      scroll: {
        x: Math.round(window.scrollX || 0),
        y: Math.round(window.scrollY || 0),
        width: Math.round((docEl && docEl.scrollWidth) || 0),
        height: Math.round((docEl && docEl.scrollHeight) || 0),
        viewportWidth: Math.round(window.innerWidth || 0),
        viewportHeight: Math.round(window.innerHeight || 0),
      },
      totalElements: totalInteractive,
      truncatedElements: totalInteractive > elements.length,
      elements,
      text: textResult.text,
      textTruncated: textResult.truncated,
      crossOriginIframes,
    };
  }

  function doClick(args) {
    const el = resolveTarget(args);
    el.scrollIntoView({ behavior: "instant", block: "center", inline: "center" });
    const coords = elementCenter(el);
    dispatchPointer(el, "pointerover", coords);
    dispatchPointer(el, "mouseover", coords);
    dispatchPointer(el, "pointerenter", coords);
    dispatchPointer(el, "mouseenter", coords);
    dispatchPointer(el, "pointerdown", coords);
    dispatchPointer(el, "mousedown", coords);
    if (typeof el.focus === "function") {
      try {
        el.focus({ preventScroll: true });
      } catch (_) {
        el.focus();
      }
    }
    dispatchPointer(el, "pointerup", coords);
    dispatchPointer(el, "mouseup", coords);
    if (typeof el.click === "function") {
      el.click();
    } else {
      dispatchPointer(el, "click", coords);
    }
    if (args.doubleClick) {
      dispatchPointer(el, "dblclick", coords);
    }
    return {
      clicked: true,
      kind: describeKind(el),
      label: getLabel(el),
      url: location.href,
      title: document.title,
    };
  }

  function setNativeValue(el, value) {
    const win = el.ownerDocument && el.ownerDocument.defaultView ? el.ownerDocument.defaultView : window;
    const proto =
      el.tagName === "TEXTAREA"
        ? win.HTMLTextAreaElement.prototype
        : win.HTMLInputElement.prototype;
    const descriptor = Object.getOwnPropertyDescriptor(proto, "value");
    const prevValue = el.value;
    if (descriptor && typeof descriptor.set === "function") {
      descriptor.set.call(el, value);
    } else {
      el.value = value;
    }
    const tracker = el._valueTracker;
    if (tracker && typeof tracker.setValue === "function") {
      tracker.setValue(prevValue);
    }
  }

  function dispatchEnter(el) {
    const win = el.ownerDocument && el.ownerDocument.defaultView ? el.ownerDocument.defaultView : window;
    const init = {
      key: "Enter",
      code: "Enter",
      keyCode: 13,
      which: 13,
      bubbles: true,
      cancelable: true,
      composed: true,
    };
    const notCancelled = el.dispatchEvent(new win.KeyboardEvent("keydown", init));
    el.dispatchEvent(new win.KeyboardEvent("keypress", init));
    el.dispatchEvent(new win.KeyboardEvent("keyup", init));
    if (notCancelled && el.form) {
      if (typeof el.form.requestSubmit === "function") {
        el.form.requestSubmit();
      } else {
        el.form.submit();
      }
    }
  }

  function doFill(args) {
    const el = resolveTarget(args);
    const value = String(args.value ?? "");
    const clear = args.clear !== false;
    const submit = Boolean(args.submit);
    const win = el.ownerDocument && el.ownerDocument.defaultView ? el.ownerDocument.defaultView : window;

    el.scrollIntoView({ behavior: "instant", block: "center", inline: "center" });
    if (typeof el.focus === "function") {
      el.focus();
    }

    const tag = el.tagName;
    let isPassword = false;

    if (tag === "INPUT" || tag === "TEXTAREA") {
      const inputType = (el.getAttribute("type") || "text").toLowerCase();
      isPassword = inputType === "password";
      const nextValue = clear ? value : `${el.value || ""}${value}`;
      setNativeValue(el, nextValue);
      try {
        el.dispatchEvent(
          new win.InputEvent("input", {
            bubbles: true,
            composed: true,
            data: value,
            inputType: "insertText",
          })
        );
      } catch (_) {
        el.dispatchEvent(new win.Event("input", { bubbles: true, composed: true }));
      }
      el.dispatchEvent(new win.Event("change", { bubbles: true }));
    } else if (el.isContentEditable) {
      const nextValue = clear ? value : `${el.innerText || ""}${value}`;
      el.innerText = nextValue;
      try {
        el.dispatchEvent(
          new win.InputEvent("input", {
            bubbles: true,
            composed: true,
            data: value,
            inputType: "insertText",
          })
        );
      } catch (_) {
        el.dispatchEvent(new win.Event("input", { bubbles: true, composed: true }));
      }
      el.dispatchEvent(new win.Event("change", { bubbles: true }));
    } else {
      throw new Error(`Element <${tag.toLowerCase()}> is not a fillable input, textarea, or contenteditable.`);
    }

    if (submit) {
      dispatchEnter(el);
    }

    return {
      filled: true,
      kind: describeKind(el),
      label: getLabel(el),
      valuePreview: isPassword ? "••••" : cleanText(value, 80),
      submitted: submit,
    };
  }

  function doSelect(args) {
    const el = resolveTarget(args);
    if (el.tagName !== "SELECT") {
      throw new Error(`Element <${el.tagName.toLowerCase()}> is not a <select> dropdown.`);
    }
    const target = String(args.value ?? "").trim();
    const targetLower = target.toLowerCase();
    const options = Array.from(el.options);
    const match =
      options.find((o) => o.value === target) ||
      options.find((o) => cleanText(o.textContent) === target) ||
      options.find((o) => cleanText(o.textContent).toLowerCase() === targetLower) ||
      options.find((o) => o.value.toLowerCase() === targetLower);

    if (!match) {
      const available = options.slice(0, 15).map((o) => cleanText(o.textContent || o.value, 40));
      throw new Error(`Option "${target}" not found. Available: ${available.join(", ")}`);
    }

    el.scrollIntoView({ behavior: "instant", block: "center", inline: "center" });
    el.value = match.value;
    match.selected = true;
    const win = el.ownerDocument && el.ownerDocument.defaultView ? el.ownerDocument.defaultView : window;
    el.dispatchEvent(new win.Event("input", { bubbles: true }));
    el.dispatchEvent(new win.Event("change", { bubbles: true }));

    return {
      selected: true,
      value: match.value,
      label: cleanText(match.textContent || match.value, 80),
    };
  }

  function doCheck(args) {
    const el = resolveTarget(args);
    const desired = Boolean(args.checked);
    let current;
    if (el.tagName === "INPUT" && (el.type === "checkbox" || el.type === "radio")) {
      current = Boolean(el.checked);
    } else if (el.hasAttribute("aria-checked")) {
      current = el.getAttribute("aria-checked") === "true";
    } else {
      throw new Error(`Element ${describeKind(el)} does not support check/uncheck.`);
    }

    if (current !== desired) {
      doClick(args);
      if (el.tagName === "INPUT") {
        current = Boolean(el.checked);
      } else {
        current = el.getAttribute("aria-checked") === "true";
      }
      return { checked: current, changed: true, label: getLabel(el) };
    }
    return { checked: current, changed: false, label: getLabel(el) };
  }

  function doHover(args) {
    const el = resolveTarget(args);
    el.scrollIntoView({ behavior: "instant", block: "center", inline: "center" });
    const coords = elementCenter(el);
    dispatchPointer(el, "pointerover", coords);
    dispatchPointer(el, "mouseover", coords);
    dispatchPointer(el, "pointerenter", coords);
    dispatchPointer(el, "mouseenter", coords);
    dispatchPointer(el, "pointermove", coords);
    dispatchPointer(el, "mousemove", coords);
    return {
      hovered: true,
      kind: describeKind(el),
      label: getLabel(el),
    };
  }

  function doPressKey(args) {
    let target = document.activeElement || document.body || document.documentElement;
    if (args.ref || args.selector) {
      target = resolveTarget(args);
      if (typeof target.focus === "function") {
        target.focus();
      }
    }
    const rawKey = String(args.key || "");
    if (!rawKey) {
      throw new Error("Parameter 'key' is required for press_key.");
    }
    const def = KEY_DEFS[rawKey] || {
      key: rawKey,
      code: rawKey.length === 1 ? `Key${rawKey.toUpperCase()}` : rawKey,
      keyCode: rawKey.length === 1 ? rawKey.toUpperCase().charCodeAt(0) : 0,
    };
    const mods = new Set((args.modifiers || []).map((m) => String(m).toLowerCase()));
    const win = target.ownerDocument && target.ownerDocument.defaultView ? target.ownerDocument.defaultView : window;
    const init = {
      key: def.key,
      code: def.code,
      keyCode: def.keyCode,
      which: def.keyCode,
      ctrlKey: mods.has("ctrl") || mods.has("control"),
      metaKey: mods.has("meta") || mods.has("cmd") || mods.has("command"),
      altKey: mods.has("alt") || mods.has("option"),
      shiftKey: mods.has("shift"),
      bubbles: true,
      cancelable: true,
      composed: true,
    };
    const notCancelled = target.dispatchEvent(new win.KeyboardEvent("keydown", init));
    if (def.key.length === 1 || def.key === "Enter") {
      target.dispatchEvent(new win.KeyboardEvent("keypress", init));
    }
    target.dispatchEvent(new win.KeyboardEvent("keyup", init));
    if (def.key === "Enter" && notCancelled && target.form && mods.size === 0) {
      if (typeof target.form.requestSubmit === "function") {
        target.form.requestSubmit();
      } else {
        target.form.submit();
      }
    }
    return {
      pressed: true,
      key: def.key,
      targetTag: target.tagName ? target.tagName.toLowerCase() : "document",
    };
  }

  function doScroll(args) {
    const direction = args.direction ? String(args.direction).toLowerCase() : null;
    if ((args.ref || args.selector) && !direction) {
      const el = resolveTarget(args);
      el.scrollIntoView({ behavior: "instant", block: "center", inline: "center" });
      return {
        scrolledTo: getLabel(el) || describeKind(el),
        x: Math.round(window.scrollX || 0),
        y: Math.round(window.scrollY || 0),
      };
    }

    const container = args.ref || args.selector ? resolveTarget(args) : null;
    const step = Number(args.amount) || Math.round((window.innerHeight || 800) * 0.8);
    const dir = direction || "down";

    if (container) {
      if (dir === "top") container.scrollTop = 0;
      else if (dir === "bottom") container.scrollTop = container.scrollHeight;
      else if (dir === "up") container.scrollBy(0, -step);
      else if (dir === "down") container.scrollBy(0, step);
      else if (dir === "left") container.scrollBy(-step, 0);
      else if (dir === "right") container.scrollBy(step, 0);
      else throw new Error(`Unsupported scroll direction: ${dir}`);
      return {
        x: Math.round(container.scrollLeft),
        y: Math.round(container.scrollTop),
        height: Math.round(container.scrollHeight),
      };
    }

    const docEl = document.documentElement;
    if (dir === "top") window.scrollTo(window.scrollX, 0);
    else if (dir === "bottom") window.scrollTo(window.scrollX, docEl.scrollHeight);
    else if (dir === "up") window.scrollBy(0, -step);
    else if (dir === "down") window.scrollBy(0, step);
    else if (dir === "left") window.scrollBy(-step, 0);
    else if (dir === "right") window.scrollBy(step, 0);
    else throw new Error(`Unsupported scroll direction: ${dir}`);

    return {
      x: Math.round(window.scrollX || 0),
      y: Math.round(window.scrollY || 0),
      height: Math.round((docEl && docEl.scrollHeight) || 0),
      viewportHeight: Math.round(window.innerHeight || 0),
    };
  }

  function doWaitCheck(args) {
    const readyState = document.readyState || "";
    const pageText = ((document.body && document.body.innerText) || "").toLowerCase();

    if (args.load && readyState !== "complete") {
      return { ready: false, readyState, url: location.href, title: document.title };
    }
    if (args.text) {
      if (!pageText.includes(String(args.text).toLowerCase())) {
        return { ready: false, readyState, url: location.href, title: document.title };
      }
    }
    if (args.textGone) {
      if (pageText.includes(String(args.textGone).toLowerCase())) {
        return { ready: false, readyState, url: location.href, title: document.title };
      }
    }
    if (args.selector) {
      const hit = querySelectorDeep(args.selector);
      if (!hit || !isVisible(hit)) {
        return { ready: false, readyState, url: location.href, title: document.title };
      }
    }
    return { ready: true, readyState, url: location.href, title: document.title };
  }

  function doHistory(args) {
    if (args.action === "back") {
      history.back();
    } else if (args.action === "forward") {
      history.forward();
    } else if (args.action === "reload") {
      location.reload();
    } else {
      throw new Error(`Unsupported history action: ${args.action}`);
    }
    return { ok: true, action: args.action, url: location.href };
  }

  window.__safariMcp = {
    version: ENGINE_VERSION,
    dispatch(command, args) {
      try {
        let data;
        switch (command) {
          case "snapshot":
            data = doSnapshot(args || {});
            break;
          case "click":
            data = doClick(args || {});
            break;
          case "fill":
            data = doFill(args || {});
            break;
          case "select":
            data = doSelect(args || {});
            break;
          case "check":
            data = doCheck(args || {});
            break;
          case "hover":
            data = doHover(args || {});
            break;
          case "press_key":
            data = doPressKey(args || {});
            break;
          case "scroll":
            data = doScroll(args || {});
            break;
          case "wait_check":
            data = doWaitCheck(args || {});
            break;
          case "history":
            data = doHistory(args || {});
            break;
          default:
            throw new Error(`Unknown DOM command: ${command}`);
        }
        return JSON.stringify({ ok: true, data });
      } catch (err) {
        return JSON.stringify({
          ok: false,
          error: err && err.message ? String(err.message) : String(err),
        });
      }
    },
  };
})();
