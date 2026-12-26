// This Source Code Form is subject to the terms of the King Public
// License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
// Exclusion and Reservation of Rights), and is "Incompatible With
// Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
// distributed with this file, You can obtain one at
// https://github.com/gridness/kplnc/blob/main/LICENSE.

(() => {
  const ENGINE_VERSION = 4;
  if (window.__safariCli && window.__safariCli.version === ENGINE_VERSION) {
    return;
  }

  const state = window.__safariCliState || { refs: Object.create(null) };
  window.__safariCliState = state;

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

  const SENSITIVE_AUTOCOMPLETE = new Set([
    "current-password",
    "new-password",
    "cc-number",
    "cc-csc",
    "cc-exp",
    "cc-exp-month",
    "cc-exp-year",
    "one-time-code",
  ]);

  const SENSITIVE_FIELD_RE =
    /(?:^|[\s._-])(?:password|passwd|pwd|passcode|cvv|cvc|csc|card[-_\s]?num(?:ber)?|cc[-_\s]?num(?:ber)?|ssn|social[-_\s]?security|otp|one[-_\s]?time[-_\s]?code|totp|2fa|mfa|secret|api[-_\s]?key|private[-_\s]?key|access[-_\s]?token|auth[-_\s]?token)(?:$|[\s._-])/i;

  const DIRECT_VALUE_INPUT_TYPES = new Set([
    "range",
    "date",
    "time",
    "datetime-local",
    "month",
    "week",
    "color",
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

  const SOM_OVERLAY_ID = "__safari_cli_som_overlay";

  function cleanText(str, maxLen) {
    const collapsed = String(str || "").replace(/\s+/g, " ").trim();
    if (!maxLen || collapsed.length <= maxLen) {
      return collapsed;
    }
    return collapsed.slice(0, maxLen - 1) + "…";
  }

  function getWin(el) {
    return el && el.ownerDocument && el.ownerDocument.defaultView
      ? el.ownerDocument.defaultView
      : window;
  }

  function parseModifiers(modifiers) {
    const mods = new Set((modifiers || []).map((m) => String(m).toLowerCase()));
    return {
      ctrlKey: mods.has("ctrl") || mods.has("control"),
      metaKey: mods.has("meta") || mods.has("cmd") || mods.has("command"),
      altKey: mods.has("alt") || mods.has("option"),
      shiftKey: mods.has("shift"),
      hasAny: mods.size > 0,
    };
  }

  function isSensitiveField(el) {
    if (!el || el.nodeType !== 1) return false;
    const tag = el.tagName;
    if (tag !== "INPUT" && tag !== "TEXTAREA" && !el.isContentEditable) {
      return false;
    }
    if (tag === "INPUT") {
      const type = (el.getAttribute("type") || "text").toLowerCase();
      if (type === "password") return true;
    }
    const ac = (el.getAttribute("autocomplete") || "").toLowerCase().trim();
    if (ac) {
      const tokens = ac.split(/\s+/);
      for (let i = 0; i < tokens.length; i++) {
        if (SENSITIVE_AUTOCOMPLETE.has(tokens[i])) return true;
      }
    }
    const hints = [
      el.getAttribute("name") || "",
      el.getAttribute("id") || "",
      el.getAttribute("aria-label") || "",
      el.getAttribute("placeholder") || "",
    ];
    for (let i = 0; i < hints.length; i++) {
      if (hints[i] && SENSITIVE_FIELD_RE.test(hints[i])) {
        return true;
      }
    }
    return false;
  }

  function isVisible(el) {
    if (!el || el.nodeType !== 1) return false;
    if (el.id === SOM_OVERLAY_ID) return false;
    if (el.hidden) return false;
    if (el.getAttribute("aria-hidden") === "true") return false;
    const win = getWin(el);
    const style = win.getComputedStyle(el);
    if (!style) return false;
    if (style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse") {
      return false;
    }
    if (parseFloat(style.opacity) === 0) return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  function isInViewport(el) {
    if (!el || el.nodeType !== 1) return false;
    const win = getWin(el);
    const rect = el.getBoundingClientRect();
    const vw = win.innerWidth || 0;
    const vh = win.innerHeight || 0;
    return rect.width > 0 && rect.height > 0 && rect.bottom > 0 && rect.right > 0 && rect.top < vh && rect.left < vw;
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
    if (tag === "select") return el.multiple ? "select[multiple]" : "select";
    if (tag === "input") return `input[${(el.getAttribute("type") || "text").toLowerCase()}]`;
    if (el.isContentEditable) return "textbox[editable]";
    if (role) return role;
    return tag;
  }

  function serializeElement(ref, el) {
    const tag = el.tagName.toLowerCase();
    const type = tag === "input" ? (el.getAttribute("type") || "text").toLowerCase() : null;
    const sensitive = isSensitiveField(el);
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
      } else if (sensitive) {
        item.value = el.value ? "••••" : "";
      } else if (!["submit", "button", "reset", "image"].includes(type || "")) {
        item.value = cleanText(el.value, 120);
      }
      const placeholder = cleanText(el.getAttribute("placeholder"), 80);
      if (placeholder && placeholder !== item.label) {
        item.placeholder = placeholder;
      }
    } else if (el.isContentEditable) {
      const raw = el.innerText || el.textContent || "";
      item.value = sensitive ? (raw ? "••••" : "") : cleanText(raw, 120);
    } else if (tag === "select") {
      if (el.multiple) {
        const chosen = Array.from(el.selectedOptions || []).map((o) =>
          cleanText(o.textContent || o.value, 60)
        );
        item.value = chosen.join(", ");
      } else {
        const selected = el.options[el.selectedIndex];
        item.value = selected ? cleanText(selected.textContent || selected.value, 80) : "";
      }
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

  function matchesElementQuery(item, el, queryLower) {
    if (!queryLower) return true;
    const fields = [item.label, item.kind, item.placeholder, item.href];
    if (!isSensitiveField(el) && item.value) {
      fields.push(item.value);
    }
    if (Array.isArray(item.options)) {
      fields.push(item.options.join(" "));
    }
    for (let i = 0; i < fields.length; i++) {
      if (fields[i] && String(fields[i]).toLowerCase().includes(queryLower)) {
        return true;
      }
    }
    return false;
  }

  function walkTrees(root, visitElement, crossOriginIframes) {
    if (!root) return;
    const children = root.children || root.childNodes;
    if (!children) return;
    for (let i = 0; i < children.length; i++) {
      const node = children[i];
      if (!node || node.nodeType !== 1) continue;
      if (node.id === SOM_OVERLAY_ID) continue;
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

  function extractVisibleText(rootEl, maxChars) {
    if (maxChars <= 0 || !rootEl) return { text: "", truncated: false };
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
          if (node.id === SOM_OVERLAY_ID) continue;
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

    visitNode(rootEl);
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

  function dispatchPointer(el, type, coords, options) {
    const opts = options || {};
    const win = getWin(el);
    const button = opts.button !== undefined ? opts.button : 0;
    const buttons = opts.buttons !== undefined ? opts.buttons : type.includes("down") ? 1 : 0;
    const init = {
      bubbles: true,
      cancelable: true,
      composed: true,
      view: win,
      clientX: coords.x,
      clientY: coords.y,
      button,
      buttons,
      ctrlKey: Boolean(opts.ctrlKey),
      metaKey: Boolean(opts.metaKey),
      altKey: Boolean(opts.altKey),
      shiftKey: Boolean(opts.shiftKey),
    };
    if (type.startsWith("pointer") && typeof win.PointerEvent === "function") {
      el.dispatchEvent(
        new win.PointerEvent(type, {
          ...init,
          pointerId: 1,
          pointerType: "mouse",
          isPrimary: true,
        })
      );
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
    const viewportOnly = Boolean(args.viewportOnly);
    const includeHtml = Boolean(args.includeHtml);
    const queryLower = args.query ? String(args.query).trim().toLowerCase() : "";

    let root = document.body || document.documentElement;
    if (args.selector) {
      root = querySelectorDeep(args.selector);
      if (!root) {
        throw new Error(`No container matched snapshot selector: ${args.selector}`);
      }
    }

    const newRefs = Object.create(null);
    const elements = [];
    const crossOriginIframes = [];
    let totalInteractive = 0;

    function considerElement(el) {
      if (!isInteractive(el) || !isVisible(el)) return;
      if (viewportOnly && !isInViewport(el)) return;
      const previewRef = `e${elements.length + 1}`;
      const serialized = serializeElement(previewRef, el);
      if (queryLower && !matchesElementQuery(serialized, el, queryLower)) return;
      totalInteractive += 1;
      if (elements.length >= maxElements) return;
      newRefs[previewRef] = el;
      elements.push(serialized);
    }

    if (args.selector && root && root.nodeType === 1) {
      considerElement(root);
    }
    walkTrees(root, considerElement, crossOriginIframes);

    state.refs = newRefs;

    let textResult = { text: "", truncated: false };
    let html = "";
    if (!interactiveOnly) {
      if (includeHtml && root) {
        const rawHtml = root.outerHTML || "";
        html = rawHtml.length > 500000 ? rawHtml.slice(0, 500000) : rawHtml;
      } else {
        textResult = extractVisibleText(root, maxTextChars);
      }
    }

    const docEl = document.documentElement;
    return {
      title: document.title || "",
      url: location.href || "",
      readyState: document.readyState || "",
      scope: args.selector || null,
      viewportOnly,
      query: args.query || null,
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
      html,
      crossOriginIframes,
    };
  }

  function doClick(args) {
    const el = resolveTarget(args);
    const buttonName = String(args.button || "left").toLowerCase();
    const buttonCode = buttonName === "right" ? 2 : buttonName === "middle" ? 1 : 0;
    const downMask = buttonName === "right" ? 2 : buttonName === "middle" ? 4 : 1;
    const mods = parseModifiers(args.modifiers);

    el.scrollIntoView({ behavior: "instant", block: "center", inline: "center" });
    const coords = elementCenter(el);
    const baseOpts = {
      button: buttonCode,
      buttons: 0,
      ctrlKey: mods.ctrlKey,
      metaKey: mods.metaKey,
      altKey: mods.altKey,
      shiftKey: mods.shiftKey,
    };
    const downOpts = { ...baseOpts, buttons: downMask };

    dispatchPointer(el, "pointerover", coords, baseOpts);
    dispatchPointer(el, "mouseover", coords, baseOpts);
    dispatchPointer(el, "pointerenter", coords, baseOpts);
    dispatchPointer(el, "mouseenter", coords, baseOpts);
    dispatchPointer(el, "pointerdown", coords, downOpts);
    dispatchPointer(el, "mousedown", coords, downOpts);
    if (typeof el.focus === "function") {
      try {
        el.focus({ preventScroll: true });
      } catch (_) {
        el.focus();
      }
    }
    dispatchPointer(el, "pointerup", coords, baseOpts);
    dispatchPointer(el, "mouseup", coords, baseOpts);

    if (buttonName === "right") {
      dispatchPointer(el, "contextmenu", coords, baseOpts);
    } else if (buttonName === "middle") {
      dispatchPointer(el, "auxclick", coords, baseOpts);
    } else {
      if (!mods.hasAny && typeof el.click === "function") {
        el.click();
      } else {
        dispatchPointer(el, "click", coords, baseOpts);
      }
      if (args.doubleClick) {
        dispatchPointer(el, "dblclick", coords, baseOpts);
      }
    }

    return {
      clicked: true,
      button: buttonName,
      kind: describeKind(el),
      label: getLabel(el),
      url: location.href,
      title: document.title,
    };
  }

  function setNativeValue(el, value) {
    const win = getWin(el);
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

  function dispatchInputEvent(el, type, data, inputType) {
    const win = getWin(el);
    try {
      el.dispatchEvent(
        new win.InputEvent(type, {
          bubbles: true,
          cancelable: type === "beforeinput",
          composed: true,
          data,
          inputType,
        })
      );
    } catch (_) {
      el.dispatchEvent(new win.Event(type, { bubbles: true, composed: true }));
    }
  }

  function dispatchCharKey(el, ch) {
    const win = getWin(el);
    const keyCode = ch.length === 1 ? ch.toUpperCase().charCodeAt(0) : 0;
    const init = {
      key: ch,
      code: ch.length === 1 && /[a-z]/i.test(ch) ? `Key${ch.toUpperCase()}` : ch,
      keyCode,
      which: keyCode,
      bubbles: true,
      cancelable: true,
      composed: true,
    };
    el.dispatchEvent(new win.KeyboardEvent("keydown", init));
    el.dispatchEvent(new win.KeyboardEvent("keypress", init));
    return init;
  }

  function dispatchEnter(el) {
    const win = getWin(el);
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

  function selectAllEditable(el) {
    const doc = el.ownerDocument || document;
    const win = getWin(el);
    const sel = win.getSelection && win.getSelection();
    if (!sel || typeof doc.createRange !== "function") return;
    const range = doc.createRange();
    range.selectNodeContents(el);
    sel.removeAllRanges();
    sel.addRange(range);
  }

  function collapseEditableToEnd(el) {
    const doc = el.ownerDocument || document;
    const win = getWin(el);
    const sel = win.getSelection && win.getSelection();
    if (!sel || typeof doc.createRange !== "function") return;
    const range = doc.createRange();
    range.selectNodeContents(el);
    range.collapse(false);
    sel.removeAllRanges();
    sel.addRange(range);
  }

  function fillContentEditable(el, value, clear, mode) {
    const doc = el.ownerDocument || document;
    const win = getWin(el);

    if (clear) {
      selectAllEditable(el);
      try {
        if (typeof doc.execCommand === "function") {
          doc.execCommand("delete", false);
        }
      } catch (_) {
        // ignore and check below
      }
      if ((el.innerText || el.textContent || "").trim() !== "") {
        el.textContent = "";
        dispatchInputEvent(el, "input", null, "deleteContentBackward");
      }
    } else {
      collapseEditableToEnd(el);
    }

    if (mode === "type") {
      const chars = Array.from(value);
      for (let i = 0; i < chars.length; i++) {
        const ch = chars[i];
        const init = dispatchCharKey(el, ch);
        let ok = false;
        try {
          if (typeof doc.execCommand === "function") {
            ok = Boolean(doc.execCommand("insertText", false, ch));
          }
        } catch (_) {
          ok = false;
        }
        if (!ok) {
          dispatchInputEvent(el, "beforeinput", ch, "insertText");
          el.textContent = (el.textContent || "") + ch;
          dispatchInputEvent(el, "input", ch, "insertText");
        }
        el.dispatchEvent(new win.KeyboardEvent("keyup", init));
      }
      el.dispatchEvent(new win.Event("change", { bubbles: true }));
      return;
    }

    if (value === "") {
      el.dispatchEvent(new win.Event("change", { bubbles: true }));
      return;
    }

    const beforeText = el.innerText || el.textContent || "";

    // Strategy 1: execCommand("insertText") works natively with ProseMirror/TipTap/Lexical/Quill/Gmail.
    let changed = false;
    try {
      if (typeof doc.execCommand === "function") {
        doc.execCommand("insertText", false, value);
        const after = el.innerText || el.textContent || "";
        changed = after !== beforeText && after.includes(value.slice(0, 20));
      }
    } catch (_) {
      changed = false;
    }

    // Strategy 2: synthetic paste event for Slate/Draft.js editors that hook clipboard paste.
    if (!changed && typeof win.ClipboardEvent === "function" && typeof win.DataTransfer === "function") {
      try {
        const dt = new win.DataTransfer();
        dt.setData("text/plain", value);
        el.dispatchEvent(
          new win.ClipboardEvent("paste", {
            bubbles: true,
            cancelable: true,
            clipboardData: dt,
          })
        );
        const afterPaste = el.innerText || el.textContent || "";
        changed = afterPaste !== beforeText;
      } catch (_) {
        changed = false;
      }
    }

    // Strategy 3: direct text mutation + InputEvent fallback.
    if (!changed) {
      dispatchInputEvent(el, "beforeinput", value, "insertText");
      el.innerText = clear ? value : `${beforeText}${value}`;
      dispatchInputEvent(el, "input", value, "insertText");
    }
    el.dispatchEvent(new win.Event("change", { bubbles: true }));
  }

  function doFill(args) {
    const el = resolveTarget(args);
    const value = String(args.value ?? "");
    const clear = args.clear !== false;
    const submit = Boolean(args.submit);
    const mode = String(args.mode || "fill").toLowerCase() === "type" ? "type" : "fill";
    const win = getWin(el);

    el.scrollIntoView({ behavior: "instant", block: "center", inline: "center" });
    if (typeof el.focus === "function") {
      el.focus();
    }

    const tag = el.tagName;
    const sensitive = isSensitiveField(el);

    if (tag === "INPUT" || tag === "TEXTAREA") {
      const inputType = tag === "INPUT" ? (el.getAttribute("type") || "text").toLowerCase() : "text";
      const useTypeMode = mode === "type" && !DIRECT_VALUE_INPUT_TYPES.has(inputType);

      if (useTypeMode) {
        if (clear) {
          setNativeValue(el, "");
          dispatchInputEvent(el, "input", null, "deleteContentBackward");
        }
        const chars = Array.from(value);
        for (let i = 0; i < chars.length; i++) {
          const ch = chars[i];
          const init = dispatchCharKey(el, ch);
          dispatchInputEvent(el, "beforeinput", ch, "insertText");
          setNativeValue(el, `${el.value || ""}${ch}`);
          dispatchInputEvent(el, "input", ch, "insertText");
          el.dispatchEvent(new win.KeyboardEvent("keyup", init));
        }
        el.dispatchEvent(new win.Event("change", { bubbles: true }));
      } else {
        const nextValue = clear || DIRECT_VALUE_INPUT_TYPES.has(inputType)
          ? value
          : `${el.value || ""}${value}`;
        dispatchInputEvent(el, "beforeinput", value, "insertText");
        setNativeValue(el, nextValue);
        dispatchInputEvent(el, "input", value, "insertText");
        el.dispatchEvent(new win.Event("change", { bubbles: true }));
      }
    } else if (el.isContentEditable) {
      fillContentEditable(el, value, clear, mode);
    } else {
      throw new Error(
        `Element <${tag.toLowerCase()}> is not a fillable input, textarea, or contenteditable.`
      );
    }

    if (submit) {
      dispatchEnter(el);
    }

    return {
      filled: true,
      mode,
      kind: describeKind(el),
      label: getLabel(el),
      valuePreview: sensitive ? (value ? "••••" : "") : cleanText(value, 80),
      submitted: submit,
    };
  }

  function findOption(options, rawTarget) {
    const target = String(rawTarget ?? "").trim();
    const targetLower = target.toLowerCase();
    return (
      options.find((o) => o.value === target) ||
      options.find((o) => cleanText(o.textContent) === target) ||
      options.find((o) => cleanText(o.textContent).toLowerCase() === targetLower) ||
      options.find((o) => o.value.toLowerCase() === targetLower)
    );
  }

  function doSelect(args) {
    const el = resolveTarget(args);
    if (el.tagName !== "SELECT") {
      throw new Error(`Element <${el.tagName.toLowerCase()}> is not a <select> dropdown.`);
    }
    const options = Array.from(el.options);
    const win = getWin(el);

    if (Array.isArray(args.values)) {
      if (!el.multiple && args.values.length > 1) {
        throw new Error("This <select> does not support multiple selections.");
      }
      const matched = [];
      for (let i = 0; i < args.values.length; i++) {
        const hit = findOption(options, args.values[i]);
        if (!hit) {
          const available = options.slice(0, 15).map((o) => cleanText(o.textContent || o.value, 40));
          throw new Error(
            `Option "${args.values[i]}" not found. Available: ${available.join(", ")}`
          );
        }
        matched.push(hit);
      }
      el.scrollIntoView({ behavior: "instant", block: "center", inline: "center" });
      for (let i = 0; i < options.length; i++) {
        options[i].selected = false;
      }
      for (let i = 0; i < matched.length; i++) {
        matched[i].selected = true;
      }
      el.dispatchEvent(new win.Event("input", { bubbles: true }));
      el.dispatchEvent(new win.Event("change", { bubbles: true }));
      return {
        selected: true,
        values: matched.map((m) => m.value),
        labels: matched.map((m) => cleanText(m.textContent || m.value, 80)),
      };
    }

    const target = String(args.value ?? "").trim();
    const match = findOption(options, target);
    if (!match) {
      const available = options.slice(0, 15).map((o) => cleanText(o.textContent || o.value, 40));
      throw new Error(`Option "${target}" not found. Available: ${available.join(", ")}`);
    }

    el.scrollIntoView({ behavior: "instant", block: "center", inline: "center" });
    el.value = match.value;
    match.selected = true;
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

  function doDrag(args) {
    const source = resolveTarget(args);
    const win = getWin(source);
    source.scrollIntoView({ behavior: "instant", block: "center", inline: "center" });
    const start = elementCenter(source);

    let target = null;
    let end = null;
    if (args.targetRef || args.targetSelector) {
      target = resolveTarget({ ref: args.targetRef, selector: args.targetSelector });
      target.scrollIntoView({ behavior: "instant", block: "center", inline: "center" });
      end = elementCenter(target);
    } else if (args.deltaX !== undefined || args.deltaY !== undefined) {
      end = {
        x: Math.round(start.x + Number(args.deltaX || 0)),
        y: Math.round(start.y + Number(args.deltaY || 0)),
      };
      target = (document.elementFromPoint && document.elementFromPoint(end.x, end.y)) || source;
    } else {
      throw new Error("Provide target_ref/target_selector or delta_x/delta_y for drag.");
    }

    // If dragging a native range slider by deltaX, also update its numeric value proportionally.
    let sliderValue = null;
    if (source.tagName === "INPUT" && (source.type || "").toLowerCase() === "range") {
      const rect = source.getBoundingClientRect();
      const min = source.min !== "" ? Number(source.min) : 0;
      const max = source.max !== "" ? Number(source.max) : 100;
      const step = source.step && source.step !== "any" ? Number(source.step) : 1;
      if (rect.width > 0 && Number.isFinite(min) && Number.isFinite(max) && max > min) {
        const ratio = Math.max(0, Math.min(1, (end.x - rect.left) / rect.width));
        let nextVal = min + ratio * (max - min);
        if (Number.isFinite(step) && step > 0) {
          nextVal = min + Math.round((nextVal - min) / step) * step;
        }
        nextVal = Math.max(min, Math.min(max, nextVal));
        setNativeValue(source, String(nextVal));
        dispatchInputEvent(source, "input", String(nextVal), "insertReplacementText");
        source.dispatchEvent(new win.Event("change", { bubbles: true }));
        sliderValue = source.value;
      }
    }

    let dt = null;
    try {
      if (typeof win.DataTransfer === "function") {
        dt = new win.DataTransfer();
      }
    } catch (_) {
      dt = null;
    }

    function dispatchDragEvent(el, type, coords) {
      try {
        if (typeof win.DragEvent === "function") {
          el.dispatchEvent(
            new win.DragEvent(type, {
              bubbles: true,
              cancelable: true,
              composed: true,
              clientX: coords.x,
              clientY: coords.y,
              dataTransfer: dt,
            })
          );
          return;
        }
      } catch (_) {
        // fallback below
      }
      const ev = new win.Event(type, { bubbles: true, cancelable: true, composed: true });
      try {
        Object.defineProperty(ev, "dataTransfer", { value: dt });
      } catch (_) {
        // ignore
      }
      el.dispatchEvent(ev);
    }

    dispatchPointer(source, "pointerover", start);
    dispatchPointer(source, "mouseover", start);
    dispatchPointer(source, "pointerdown", start, { buttons: 1 });
    dispatchPointer(source, "mousedown", start, { buttons: 1 });
    dispatchDragEvent(source, "dragstart", start);

    const steps = 5;
    for (let i = 1; i <= steps; i++) {
      const pt = {
        x: Math.round(start.x + ((end.x - start.x) * i) / steps),
        y: Math.round(start.y + ((end.y - start.y) * i) / steps),
      };
      const stepEl = i === steps ? target : source;
      dispatchPointer(stepEl, "pointermove", pt, { buttons: 1 });
      dispatchPointer(stepEl, "mousemove", pt, { buttons: 1 });
    }

    dispatchDragEvent(target, "dragenter", end);
    dispatchDragEvent(target, "dragover", end);
    dispatchDragEvent(target, "drop", end);
    dispatchPointer(target, "pointerup", end, { buttons: 0 });
    dispatchPointer(target, "mouseup", end, { buttons: 0 });
    dispatchDragEvent(source, "dragend", end);

    const result = {
      dragged: true,
      from: start,
      to: end,
      sourceLabel: getLabel(source) || describeKind(source),
      targetLabel: getLabel(target) || describeKind(target),
    };
    if (sliderValue !== null) {
      result.value = sliderValue;
    }
    return result;
  }

  function doFillForm(args) {
    const fields = Array.isArray(args.fields) ? args.fields : [];
    if (fields.length === 0) {
      throw new Error("Parameter 'fields' must be a non-empty list.");
    }
    const stopOnError = args.stopOnError !== false;
    const results = [];
    let succeeded = 0;
    let failed = 0;

    for (let i = 0; i < fields.length; i++) {
      const field = fields[i] || {};
      const action = String(field.action || "fill").toLowerCase();
      try {
        let out;
        if (action === "fill" || action === "type") {
          out = doFill({
            ref: field.ref,
            selector: field.selector,
            value: field.value ?? "",
            clear: field.clear !== false,
            submit: false,
            mode: action,
          });
        } else if (action === "select") {
          out = doSelect({
            ref: field.ref,
            selector: field.selector,
            value: field.value,
            values: field.values,
          });
        } else if (action === "check" || action === "uncheck") {
          out = doCheck({
            ref: field.ref,
            selector: field.selector,
            checked: action === "check",
          });
        } else {
          throw new Error(`Unsupported fill_form field action: ${action}`);
        }
        succeeded += 1;
        results.push({ index: i, ok: true, action, ...out });
      } catch (err) {
        failed += 1;
        const msg = err && err.message ? String(err.message) : String(err);
        if (stopOnError) {
          throw new Error(`Field #${i} (${field.ref || field.selector || action}) failed: ${msg}`);
        }
        results.push({ index: i, ok: false, action, error: msg });
      }
    }

    let submitResult = null;
    if (args.submitRef || args.submitSelector) {
      submitResult = doClick({ ref: args.submitRef, selector: args.submitSelector });
    }

    return {
      count: fields.length,
      succeeded,
      failed,
      results,
      submitResult,
      url: location.href,
      title: document.title,
    };
  }

  function base64ToUint8Array(b64) {
    const binary = atob(b64);
    const len = binary.length;
    const bytes = new Uint8Array(len);
    for (let i = 0; i < len; i++) {
      bytes[i] = binary.charCodeAt(i);
    }
    return bytes;
  }

  function doUploadFile(args) {
    const el = resolveTarget(args);
    const filesSpec = Array.isArray(args.files) ? args.files : [];
    if (filesSpec.length === 0) {
      throw new Error("Provide at least one file to upload.");
    }
    const win = getWin(el);
    if (typeof win.DataTransfer !== "function" || typeof win.File !== "function") {
      throw new Error("This page does not support DataTransfer/File APIs.");
    }

    const dt = new win.DataTransfer();
    const names = [];
    for (let i = 0; i < filesSpec.length; i++) {
      const spec = filesSpec[i];
      const bytes = base64ToUint8Array(spec.base64 || "");
      const file = new win.File([bytes], spec.name || "upload.bin", {
        type: spec.mimeType || "application/octet-stream",
      });
      dt.items.add(file);
      names.push(file.name);
    }

    const isFileInput =
      el.tagName === "INPUT" && (el.getAttribute("type") || "").toLowerCase() === "file";

    let mode = "dropzone";
    if (isFileInput && !args.dropzone) {
      el.files = dt.files;
      el.dispatchEvent(new win.Event("input", { bubbles: true, composed: true }));
      el.dispatchEvent(new win.Event("change", { bubbles: true, composed: true }));
      mode = "input";
    } else if (!args.dropzone && el.querySelector) {
      const nested = el.querySelector('input[type="file"]');
      if (nested) {
        nested.files = dt.files;
        nested.dispatchEvent(new win.Event("input", { bubbles: true, composed: true }));
        nested.dispatchEvent(new win.Event("change", { bubbles: true, composed: true }));
        mode = "nested_input";
      }
    }

    if (mode === "dropzone") {
      el.scrollIntoView({ behavior: "instant", block: "center", inline: "center" });
      const coords = elementCenter(el);
      const types = ["dragenter", "dragover", "drop"];
      for (let i = 0; i < types.length; i++) {
        if (typeof win.DragEvent === "function") {
          el.dispatchEvent(
            new win.DragEvent(types[i], {
              bubbles: true,
              cancelable: true,
              composed: true,
              clientX: coords.x,
              clientY: coords.y,
              dataTransfer: dt,
            })
          );
        } else {
          const ev = new win.Event(types[i], { bubbles: true, cancelable: true, composed: true });
          try {
            Object.defineProperty(ev, "dataTransfer", { value: dt });
          } catch (_) {
            // ignore
          }
          el.dispatchEvent(ev);
        }
      }
    }

    return {
      uploaded: true,
      mode,
      fileCount: names.length,
      files: names,
      targetKind: describeKind(el),
      targetLabel: getLabel(el),
    };
  }

  function doGetElement(args) {
    const el = resolveTarget(args);
    const maxChars = Math.max(0, Math.min(Number(args.maxChars ?? 20000), 200000));
    const sensitive = isSensitiveField(el);
    const rect = el.getBoundingClientRect();

    const attributes = {};
    if (el.attributes) {
      for (let i = 0; i < el.attributes.length; i++) {
        const attr = el.attributes[i];
        if (sensitive && attr.name.toLowerCase() === "value") {
          attributes[attr.name] = attr.value ? "••••" : "";
        } else {
          attributes[attr.name] = cleanText(attr.value, 500);
        }
      }
    }

    let rawText = el.innerText || el.textContent || "";
    rawText = String(rawText).trim();
    const textTruncated = maxChars > 0 && rawText.length > maxChars;
    const text =
      maxChars === 0
        ? ""
        : textTruncated
        ? rawText.slice(0, maxChars - 1) + "…"
        : rawText;

    let value = null;
    if (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT") {
      value = sensitive ? (el.value ? "••••" : "") : String(el.value ?? "");
    } else if (el.isContentEditable) {
      const content = el.innerText || el.textContent || "";
      value = sensitive ? (content ? "••••" : "") : String(content);
    }

    let outerHTML = null;
    if (args.includeHtml || args.extractTable) {
      const rawHtml = el.outerHTML || "";
      outerHTML = rawHtml.length > 500000 ? rawHtml.slice(0, 500000) : rawHtml;
    }

    return {
      tag: el.tagName.toLowerCase(),
      kind: describeKind(el),
      label: getLabel(el),
      visible: isVisible(el),
      inViewport: isInViewport(el),
      enabled: !(el.disabled || el.getAttribute("aria-disabled") === "true"),
      rect: {
        x: Math.round(rect.left),
        y: Math.round(rect.top),
        width: Math.round(rect.width),
        height: Math.round(rect.height),
      },
      value,
      text,
      textTruncated,
      attributes,
      outerHTML,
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
    const mods = parseModifiers(args.modifiers);
    const win = getWin(target);
    const init = {
      key: def.key,
      code: def.code,
      keyCode: def.keyCode,
      which: def.keyCode,
      ctrlKey: mods.ctrlKey,
      metaKey: mods.metaKey,
      altKey: mods.altKey,
      shiftKey: mods.shiftKey,
      bubbles: true,
      cancelable: true,
      composed: true,
    };
    const notCancelled = target.dispatchEvent(new win.KeyboardEvent("keydown", init));
    if (def.key.length === 1 || def.key === "Enter") {
      target.dispatchEvent(new win.KeyboardEvent("keypress", init));
    }
    target.dispatchEvent(new win.KeyboardEvent("keyup", init));
    if (def.key === "Enter" && notCancelled && target.form && !mods.hasAny) {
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

  function doScrollTo(args) {
    const x = Number(args.x ?? window.scrollX ?? 0);
    const y = Number(args.y ?? window.scrollY ?? 0);
    window.scrollTo({ left: x, top: y, behavior: "instant" });
    const docEl = document.documentElement;
    return {
      x: Math.round(window.scrollX || 0),
      y: Math.round(window.scrollY || 0),
      scrollWidth: Math.round((docEl && docEl.scrollWidth) || 0),
      scrollHeight: Math.round((docEl && docEl.scrollHeight) || 0),
      innerWidth: Math.round(window.innerWidth || 0),
      innerHeight: Math.round(window.innerHeight || 0),
    };
  }

  function doViewportMetrics(args) {
    let elementRect = null;
    if (args.ref || args.selector) {
      const el = resolveTarget(args);
      if (args.scrollIntoView !== false) {
        el.scrollIntoView({ behavior: "instant", block: "center", inline: "center" });
      }
      const r = el.getBoundingClientRect();
      elementRect = {
        x: r.left,
        y: r.top,
        width: r.width,
        height: r.height,
      };
    }
    const docEl = document.documentElement;
    return {
      innerWidth: Math.round(window.innerWidth || 0),
      innerHeight: Math.round(window.innerHeight || 0),
      outerWidth: Math.round(window.outerWidth || 0),
      outerHeight: Math.round(window.outerHeight || 0),
      devicePixelRatio: Number(window.devicePixelRatio || 1),
      scrollX: Math.round(window.scrollX || 0),
      scrollY: Math.round(window.scrollY || 0),
      scrollWidth: Math.round((docEl && docEl.scrollWidth) || 0),
      scrollHeight: Math.round((docEl && docEl.scrollHeight) || 0),
      elementRect,
    };
  }

  function doAnnotateShow(args) {
    doAnnotateClear();
    const existingKeys = Object.keys(state.refs || {});
    const hasConnected = existingKeys.some((k) => state.refs[k] && state.refs[k].isConnected);
    if (!hasConnected || args.refresh) {
      doSnapshot({ interactiveOnly: true, viewportOnly: true, maxElements: 200 });
    }

    const overlay = document.createElement("div");
    overlay.id = SOM_OVERLAY_ID;
    overlay.setAttribute("aria-hidden", "true");
    overlay.style.cssText =
      "position:fixed;inset:0;pointer-events:none;z-index:2147483647;overflow:hidden;";

    let count = 0;
    const refs = Object.keys(state.refs || {});
    for (let i = 0; i < refs.length; i++) {
      const ref = refs[i];
      const el = state.refs[ref];
      if (!el || !el.isConnected || !isVisible(el) || !isInViewport(el)) continue;
      const rect = el.getBoundingClientRect();

      const box = document.createElement("div");
      box.style.cssText =
        `position:fixed;left:${Math.round(rect.left)}px;top:${Math.round(rect.top)}px;` +
        `width:${Math.max(1, Math.round(rect.width))}px;height:${Math.max(1, Math.round(rect.height))}px;` +
        "border:1.5px solid #ff2d55;box-sizing:border-box;pointer-events:none;";

      const tag = document.createElement("span");
      tag.textContent = ref;
      const topOffset = rect.top >= 18 ? -16 : 0;
      tag.style.cssText =
        `position:absolute;left:-1px;top:${topOffset}px;` +
        "background:#ff2d55;color:#ffffff;font:700 11px/14px -apple-system,monospace;" +
        "padding:1px 4px;border-radius:3px;white-space:nowrap;box-shadow:0 1px 2px rgba(0,0,0,0.45);";

      box.appendChild(tag);
      overlay.appendChild(box);
      count += 1;
    }

    (document.body || document.documentElement).appendChild(overlay);
    return { annotated: count };
  }

  function doAnnotateClear() {
    const existing = document.getElementById(SOM_OVERLAY_ID);
    if (existing && existing.parentNode) {
      existing.parentNode.removeChild(existing);
    }
    return { cleared: true };
  }

  function doWaitCheck(args) {
    const readyState = document.readyState || "";
    const href = location.href || "";
    const pageText = ((document.body && document.body.innerText) || "").toLowerCase();

    if (args.load && readyState !== "complete") {
      return { ready: false, readyState, url: href, title: document.title };
    }
    if (args.minText !== undefined && args.minText !== null && Number(args.minText) > 0) {
      const trimmedLen = ((document.body && document.body.innerText) || "").trim().length;
      if (trimmedLen < Number(args.minText)) {
        return { ready: false, readyState, url: href, title: document.title };
      }
    }
    if (args.urlContains) {
      if (!href.toLowerCase().includes(String(args.urlContains).toLowerCase())) {
        return { ready: false, readyState, url: href, title: document.title };
      }
    }
    if (args.urlNotEqual) {
      if (href === String(args.urlNotEqual)) {
        return { ready: false, readyState, url: href, title: document.title };
      }
    }
    if (args.text) {
      if (!pageText.includes(String(args.text).toLowerCase())) {
        return { ready: false, readyState, url: href, title: document.title };
      }
    }
    if (args.textGone) {
      if (pageText.includes(String(args.textGone).toLowerCase())) {
        return { ready: false, readyState, url: href, title: document.title };
      }
    }
    if (args.selector) {
      const hit = querySelectorDeep(args.selector);
      if (!hit || !isVisible(hit)) {
        return { ready: false, readyState, url: href, title: document.title };
      }
    }
    if (args.selectorGone) {
      const hit = querySelectorDeep(args.selectorGone);
      if (hit && isVisible(hit)) {
        return { ready: false, readyState, url: href, title: document.title };
      }
    }
    return { ready: true, readyState, url: href, title: document.title };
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

  // ---- DevTools-lite: console + network capture ----
  function getDebugStore() {
    if (!window.__safariCliDebug) {
      window.__safariCliDebug = {
        active: false,
        consoleLogs: [],
        networkLogs: [],
        origConsole: null,
        origFetch: null,
        origXhrOpen: null,
        origXhrSend: null,
        onError: null,
        onRejection: null,
      };
    }
    return window.__safariCliDebug;
  }

  function formatConsoleArgs(argList) {
    const parts = [];
    for (let i = 0; i < argList.length; i++) {
      const val = argList[i];
      if (typeof val === "string") {
        parts.push(val);
      } else if (val instanceof Error) {
        parts.push(val.stack || val.message || String(val));
      } else {
        try {
          parts.push(JSON.stringify(val));
        } catch (_) {
          parts.push(String(val));
        }
      }
    }
    return cleanText(parts.join(" "), 2000);
  }

  function pushCapped(arr, item, maxLen) {
    arr.push(item);
    if (arr.length > maxLen) {
      arr.splice(0, arr.length - maxLen);
    }
  }

  function startDebugCapture(args) {
    const dbg = getDebugStore();
    const opts = args || {};
    if (opts.maxBodyChars !== undefined && opts.maxBodyChars !== null) {
      dbg.maxBodyChars = Math.max(0, Math.min(Number(opts.maxBodyChars), 50000));
    } else if (dbg.maxBodyChars === undefined) {
      dbg.maxBodyChars = 4000;
    }
    if (opts.urlFilter !== undefined) {
      dbg.urlFilter = opts.urlFilter ? String(opts.urlFilter).toLowerCase() : "";
    } else if (dbg.urlFilter === undefined) {
      dbg.urlFilter = "";
    }

    if (dbg.active) {
      return {
        capturing: true,
        alreadyActive: true,
        maxBodyChars: dbg.maxBodyChars,
        urlFilter: dbg.urlFilter || null,
      };
    }

    const levels = ["log", "info", "warn", "error", "debug"];
    dbg.origConsole = {};
    for (let i = 0; i < levels.length; i++) {
      const lvl = levels[i];
      const orig = console[lvl];
      dbg.origConsole[lvl] = orig;
      console[lvl] = function (...callArgs) {
        pushCapped(
          dbg.consoleLogs,
          { level: lvl, text: formatConsoleArgs(callArgs), timestamp: Date.now() },
          200
        );
        return typeof orig === "function" ? orig.apply(console, callArgs) : undefined;
      };
    }

    dbg.onError = (ev) => {
      pushCapped(
        dbg.consoleLogs,
        {
          level: "error",
          text: cleanText(
            `${ev.message || "Uncaught error"} (${ev.filename || ""}:${ev.lineno || 0})`,
            2000
          ),
          timestamp: Date.now(),
        },
        200
      );
    };
    dbg.onRejection = (ev) => {
      const reason = ev && ev.reason;
      const msg =
        reason instanceof Error ? reason.stack || reason.message : String(reason ?? "Unhandled rejection");
      pushCapped(
        dbg.consoleLogs,
        { level: "error", text: cleanText(`UnhandledRejection: ${msg}`, 2000), timestamp: Date.now() },
        200
      );
    };
    window.addEventListener("error", dbg.onError);
    window.addEventListener("unhandledrejection", dbg.onRejection);

    if (typeof window.fetch === "function") {
      dbg.origFetch = window.fetch;
      window.fetch = function (input, init) {
        const started = Date.now();
        const url = typeof input === "string" ? input : (input && input.url) || String(input);
        const activeFilter = dbg.urlFilter || "";
        if (activeFilter && !String(url || "").toLowerCase().includes(activeFilter)) {
          return dbg.origFetch.apply(this, arguments);
        }
        const method =
          (init && init.method) || (input && typeof input === "object" && input.method) || "GET";
        const entry = {
          kind: "fetch",
          method: String(method).toUpperCase(),
          url: cleanText(url, 500),
          status: null,
          ok: null,
          durationMs: null,
          responseSnippet: null,
          error: null,
          timestamp: started,
        };
        pushCapped(dbg.networkLogs, entry, 200);
        return dbg.origFetch.apply(this, arguments).then(
          (resp) => {
            entry.status = resp.status;
            entry.ok = resp.ok;
            entry.durationMs = Date.now() - started;
            try {
              const cap = dbg.maxBodyChars ?? 4000;
              const ct = (resp.headers && resp.headers.get("content-type")) || "";
              if (
                cap > 0 &&
                /json|text|xml|javascript|html/i.test(ct) &&
                typeof resp.clone === "function"
              ) {
                resp
                  .clone()
                  .text()
                  .then((txt) => {
                    entry.responseSnippet = cleanText(txt, cap);
                  })
                  .catch(() => {});
              }
            } catch (_) {
              // ignore opaque/cross-origin responses
            }
            return resp;
          },
          (err) => {
            entry.durationMs = Date.now() - started;
            entry.error = cleanText(err && err.message ? err.message : String(err), 500);
            throw err;
          }
        );
      };
    }

    if (typeof window.XMLHttpRequest === "function") {
      const proto = window.XMLHttpRequest.prototype;
      dbg.origXhrOpen = proto.open;
      dbg.origXhrSend = proto.send;
      proto.open = function (method, url) {
        this.__safariCliReq = {
          method: String(method || "GET").toUpperCase(),
          url: cleanText(String(url || ""), 500),
        };
        return dbg.origXhrOpen.apply(this, arguments);
      };
      proto.send = function () {
        const meta = this.__safariCliReq || { method: "GET", url: "" };
        const activeFilter = dbg.urlFilter || "";
        if (activeFilter && !String(meta.url || "").toLowerCase().includes(activeFilter)) {
          return dbg.origXhrSend.apply(this, arguments);
        }
        const started = Date.now();
        const entry = {
          kind: "xhr",
          method: meta.method,
          url: meta.url,
          status: null,
          ok: null,
          durationMs: null,
          responseSnippet: null,
          error: null,
          timestamp: started,
        };
        pushCapped(dbg.networkLogs, entry, 200);
        this.addEventListener("loadend", () => {
          entry.status = this.status;
          entry.ok = this.status >= 200 && this.status < 400;
          entry.durationMs = Date.now() - started;
          try {
            const cap = dbg.maxBodyChars ?? 4000;
            if (cap > 0) {
              if (!this.responseType || this.responseType === "text") {
                entry.responseSnippet = cleanText(this.responseText || "", cap);
              } else if (
                this.responseType === "json" &&
                this.response !== null &&
                this.response !== undefined
              ) {
                entry.responseSnippet = cleanText(JSON.stringify(this.response), cap);
              }
            }
          } catch (_) {
            // ignore
          }
        });
        return dbg.origXhrSend.apply(this, arguments);
      };
    }

    dbg.active = true;
    return {
      capturing: true,
      alreadyActive: false,
      maxBodyChars: dbg.maxBodyChars,
      urlFilter: dbg.urlFilter || null,
    };
  }

  function stopDebugCapture() {
    const dbg = getDebugStore();
    if (!dbg.active) {
      return { capturing: false };
    }
    if (dbg.origConsole) {
      for (const [lvl, fn] of Object.entries(dbg.origConsole)) {
        console[lvl] = fn;
      }
      dbg.origConsole = null;
    }
    if (dbg.onError) {
      window.removeEventListener("error", dbg.onError);
      dbg.onError = null;
    }
    if (dbg.onRejection) {
      window.removeEventListener("unhandledrejection", dbg.onRejection);
      dbg.onRejection = null;
    }
    if (dbg.origFetch) {
      window.fetch = dbg.origFetch;
      dbg.origFetch = null;
    }
    if (dbg.origXhrOpen && typeof window.XMLHttpRequest === "function") {
      window.XMLHttpRequest.prototype.open = dbg.origXhrOpen;
      dbg.origXhrOpen = null;
    }
    if (dbg.origXhrSend && typeof window.XMLHttpRequest === "function") {
      window.XMLHttpRequest.prototype.send = dbg.origXhrSend;
      dbg.origXhrSend = null;
    }
    dbg.active = false;
    return { capturing: false };
  }

  function doDevtools(args) {
    const action = String(args.action || "").toLowerCase();
    const dbg = getDebugStore();
    const limit = Math.max(1, Math.min(Number(args.limit || 100), 500));

    if (action === "start") return startDebugCapture(args || {});
    if (action === "stop") return stopDebugCapture();
    if (action === "clear") {
      dbg.consoleLogs = [];
      dbg.networkLogs = [];
      return { cleared: true, capturing: dbg.active };
    }
    if (action === "console") {
      let entries = dbg.consoleLogs.slice();
      if (args.level) {
        const lvl = String(args.level).toLowerCase();
        entries = entries.filter((e) => e.level === lvl);
      }
      const total = entries.length;
      if (entries.length > limit) {
        entries = entries.slice(entries.length - limit);
      }
      return { capturing: dbg.active, total, entries };
    }
    if (action === "network") {
      const filter = args.urlFilter ? String(args.urlFilter).toLowerCase() : "";
      let hooked = dbg.networkLogs.slice();
      if (filter) {
        hooked = hooked.filter((e) => String(e.url || "").toLowerCase().includes(filter));
      }
      if (hooked.length > limit) {
        hooked = hooked.slice(hooked.length - limit);
      }

      let resources = [];
      if (typeof performance !== "undefined" && typeof performance.getEntriesByType === "function") {
        const perfEntries = performance.getEntriesByType("resource") || [];
        for (let i = 0; i < perfEntries.length; i++) {
          const p = perfEntries[i];
          const url = String(p.name || "");
          if (filter && !url.toLowerCase().includes(filter)) continue;
          resources.push({
            url: cleanText(url, 500),
            initiatorType: p.initiatorType || "",
            durationMs: Math.round(Number(p.duration || 0)),
            transferSize: Number(p.transferSize || 0),
            responseStatus: p.responseStatus !== undefined ? Number(p.responseStatus) : null,
          });
        }
        if (resources.length > limit) {
          resources = resources.slice(resources.length - limit);
        }
      }

      return {
        capturing: dbg.active,
        hookedCount: hooked.length,
        hookedEntries: hooked,
        resourceCount: resources.length,
        resourceEntries: resources,
      };
    }
    throw new Error(`Unsupported devtools action: ${action}`);
  }

  // ---- Storage (localStorage / sessionStorage / document.cookie) ----
  function parseCookies() {
    const raw = document.cookie || "";
    const out = {};
    if (!raw.trim()) return out;
    const parts = raw.split(";");
    for (let i = 0; i < parts.length; i++) {
      const part = parts[i].trim();
      if (!part) continue;
      const eq = part.indexOf("=");
      const k = eq >= 0 ? part.slice(0, eq).trim() : part;
      const v = eq >= 0 ? part.slice(eq + 1).trim() : "";
      try {
        out[decodeURIComponent(k)] = decodeURIComponent(v);
      } catch (_) {
        out[k] = v;
      }
    }
    return out;
  }

  function doStorage(args) {
    const kind = String(args.kind || "").toLowerCase();
    const action = String(args.action || "").toLowerCase();
    const maxChars = Math.max(50, Math.min(Number(args.maxChars || 4000), 50000));

    if (kind === "cookie") {
      const map = parseCookies();
      if (action === "list") {
        const items = {};
        for (const [k, v] of Object.entries(map)) {
          items[k] = v.length > maxChars ? v.slice(0, maxChars - 1) + "…" : v;
        }
        return { kind, count: Object.keys(items).length, items };
      }
      if (action === "get") {
        if (!args.key) throw new Error("Parameter 'key' is required for storage get.");
        const found = Object.prototype.hasOwnProperty.call(map, args.key);
        const val = found ? map[args.key] : null;
        return {
          kind,
          key: args.key,
          found,
          value: val !== null && val.length > maxChars ? val.slice(0, maxChars - 1) + "…" : val,
        };
      }
      if (action === "set") {
        if (!args.key) throw new Error("Parameter 'key' is required for storage set.");
        document.cookie = `${encodeURIComponent(args.key)}=${encodeURIComponent(String(args.value ?? ""))}; path=/`;
        return { kind, key: args.key, set: true };
      }
      if (action === "remove") {
        if (!args.key) throw new Error("Parameter 'key' is required for storage remove.");
        document.cookie = `${encodeURIComponent(args.key)}=; Max-Age=0; path=/`;
        return { kind, key: args.key, removed: true };
      }
      if (action === "clear") {
        const keys = Object.keys(map);
        for (let i = 0; i < keys.length; i++) {
          document.cookie = `${encodeURIComponent(keys[i])}=; Max-Age=0; path=/`;
        }
        return { kind, cleared: keys.length };
      }
      throw new Error(`Unsupported storage action: ${action}`);
    }

    const store = kind === "local" ? window.localStorage : kind === "session" ? window.sessionStorage : null;
    if (!store) {
      throw new Error(`Unsupported storage kind: ${kind}`);
    }

    if (action === "list") {
      const items = {};
      for (let i = 0; i < store.length; i++) {
        const k = store.key(i);
        if (k === null) continue;
        const v = store.getItem(k) || "";
        items[k] = v.length > maxChars ? v.slice(0, maxChars - 1) + "…" : v;
      }
      return { kind, count: store.length, items };
    }
    if (action === "get") {
      if (!args.key) throw new Error("Parameter 'key' is required for storage get.");
      const val = store.getItem(args.key);
      return {
        kind,
        key: args.key,
        found: val !== null,
        value: val !== null && val.length > maxChars ? val.slice(0, maxChars - 1) + "…" : val,
      };
    }
    if (action === "set") {
      if (!args.key) throw new Error("Parameter 'key' is required for storage set.");
      store.setItem(args.key, String(args.value ?? ""));
      return { kind, key: args.key, set: true };
    }
    if (action === "remove") {
      if (!args.key) throw new Error("Parameter 'key' is required for storage remove.");
      store.removeItem(args.key);
      return { kind, key: args.key, removed: true };
    }
    if (action === "clear") {
      const prev = store.length;
      store.clear();
      return { kind, cleared: prev };
    }
    throw new Error(`Unsupported storage action: ${action}`);
  }

  // ---- JS Dialog stubbing (alert / confirm / prompt) ----
  function getDialogStore() {
    if (!window.__safariCliDialog) {
      window.__safariCliDialog = {
        installed: false,
        mode: "accept",
        promptText: "",
        once: false,
        history: [],
        origAlert: null,
        origConfirm: null,
        origPrompt: null,
      };
    }
    return window.__safariCliDialog;
  }

  function restoreDialogs() {
    const dlg = getDialogStore();
    if (!dlg.installed) {
      return { installed: false, history: dlg.history.slice() };
    }
    if (dlg.origAlert) window.alert = dlg.origAlert;
    if (dlg.origConfirm) window.confirm = dlg.origConfirm;
    if (dlg.origPrompt) window.prompt = dlg.origPrompt;
    dlg.origAlert = null;
    dlg.origConfirm = null;
    dlg.origPrompt = null;
    dlg.installed = false;
    return { installed: false, history: dlg.history.slice() };
  }

  function doDialog(args) {
    const action = String(args.action || "").toLowerCase();
    const dlg = getDialogStore();

    if (action === "install") {
      const mode = String(args.mode || "accept").toLowerCase() === "dismiss" ? "dismiss" : "accept";
      const promptText = String(args.promptText ?? "");
      const once = Boolean(args.once);

      if (!dlg.installed) {
        dlg.origAlert = window.alert;
        dlg.origConfirm = window.confirm;
        dlg.origPrompt = window.prompt;
      }
      dlg.mode = mode;
      dlg.promptText = promptText;
      dlg.once = once;
      dlg.installed = true;

      window.alert = function (msg) {
        pushCapped(
          dlg.history,
          { type: "alert", message: String(msg ?? ""), response: null, timestamp: Date.now() },
          100
        );
        if (dlg.once) restoreDialogs();
      };
      window.confirm = function (msg) {
        const res = dlg.mode === "accept";
        pushCapped(
          dlg.history,
          { type: "confirm", message: String(msg ?? ""), response: res, timestamp: Date.now() },
          100
        );
        if (dlg.once) restoreDialogs();
        return res;
      };
      window.prompt = function (msg, defaultVal) {
        const res = dlg.mode === "accept" ? (dlg.promptText !== "" ? dlg.promptText : String(defaultVal ?? "")) : null;
        pushCapped(
          dlg.history,
          { type: "prompt", message: String(msg ?? ""), response: res, timestamp: Date.now() },
          100
        );
        if (dlg.once) restoreDialogs();
        return res;
      };

      return { installed: true, mode: dlg.mode, promptText: dlg.promptText, once: dlg.once };
    }
    if (action === "history") {
      return {
        installed: dlg.installed,
        mode: dlg.mode,
        promptText: dlg.promptText,
        once: dlg.once,
        history: dlg.history.slice(),
      };
    }
    if (action === "clear") {
      dlg.history = [];
      return { cleared: true, installed: dlg.installed };
    }
    if (action === "restore") {
      return restoreDialogs();
    }
    throw new Error(`Unsupported dialog action: ${action}`);
  }

  window.__safariCli = {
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
          case "fill_form":
            data = doFillForm(args || {});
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
          case "drag":
            data = doDrag(args || {});
            break;
          case "press_key":
            data = doPressKey(args || {});
            break;
          case "scroll":
            data = doScroll(args || {});
            break;
          case "scroll_to":
            data = doScrollTo(args || {});
            break;
          case "viewport_metrics":
            data = doViewportMetrics(args || {});
            break;
          case "annotate_show":
            data = doAnnotateShow(args || {});
            break;
          case "annotate_clear":
            data = doAnnotateClear();
            break;
          case "upload_file":
            data = doUploadFile(args || {});
            break;
          case "get_element":
            data = doGetElement(args || {});
            break;
          case "wait_check":
            data = doWaitCheck(args || {});
            break;
          case "history":
            data = doHistory(args || {});
            break;
          case "devtools":
            data = doDevtools(args || {});
            break;
          case "storage":
            data = doStorage(args || {});
            break;
          case "dialog":
            data = doDialog(args || {});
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
