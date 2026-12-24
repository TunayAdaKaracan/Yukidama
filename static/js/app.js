/* ✧ Yukidama — shared helpers: toast, clipboard, little dialogs, theme, easter eggs. ✧ */
(function () {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const html = document.documentElement;
  const body = document.body;
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } },
    del(k) { try { localStorage.removeItem(k); } catch (e) { /* private mode */ } },
  };
  const parse = (s, fallback) => { try { return JSON.parse(s); } catch (e) { return fallback; } };
  const EGGS = parse(body.dataset.eggs, {});
  const S = parse(body.dataset.strings, {});
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ---------------------------------------------------------------- toast + clipboard
  let toastTimer;
  function toast(msg, ms = 2800) {
    const el = $("#toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), ms);
  }

  // a message from the server (after a form was saved) is already in the page; with an undo button it stays a bit longer
  function serverToast() {
    const el = $("#toast.show");
    if (!el || !el.textContent.trim()) return;
    if (html.dataset.hide === "1") $$("span", el).forEach((x) => { x.textContent = x.textContent.replace(/[\d.,]*\d/g, "•••"); });
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), $("form", el) ? 9000 : 4200);
  }
  serverToast();
  document.addEventListener("htmx:afterSettle", serverToast);

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (e) {
      const ta = document.createElement("textarea");
      ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
      ta.remove();
      return ok;
    }
  }

  // ---------------------------------------------------------------- little dialogs (prompt / confirm / custom)
  const modal = $("#ask");  // its own <dialog>, so a question can sit on top of an open form
  function dialog(htmlContent, onOpen) {
    return new Promise((resolve) => {
      if (!modal) { resolve(null); return; }
      modal.innerHTML = htmlContent;
      const form = $("form", modal);
      let result = null;
      // Enter in a field "clicks" the form's first submit button, and cancel comes first, so Enter used to cancel.
      // Cancel is a plain button instead: Enter now does the dialog's action (Escape still cancels).
      $$('button[value="cancel"]', form).forEach((b) => {
        b.type = "button";
        b.addEventListener("click", () => { result = null; modal.close(); });
      });
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        const submitter = e.submitter;
        if (submitter && submitter.value === "cancel") { result = null; } else { result = form; }
        modal.close();
      });
      modal.addEventListener("close", () => resolve(result), { once: true });
      modal.showModal();
      if (onOpen) onOpen(modal, (value) => { result = value; modal.close(); });
    });
  }
  function ask(title, { value = "", label = "", ok = "save", icon = "pencil", selectStem = false, type = "text", list = "", required = true } = {}) {
    return dialog(`<form method="dialog">
        <h2><svg class="icon"><use href="#i-${icon}"/></svg>${esc(title)}</h2>
        ${label ? `<p class="muted small">${esc(label)}</p>` : ""}
        <input type="${type}" class="modal-input" name="v" value="${esc(value)}" autocomplete="${type === "password" ? "new-password" : "off"}" ${required ? "required" : ""} maxlength="200" ${list ? "data-tag-suggest" : ""}>
        <div class="modal-actions"><button class="btn btn-plain btn-sm" value="cancel" formnovalidate>cancel</button>
        <button class="btn btn-fox btn-sm" value="ok">${esc(ok)}</button></div></form>`, (m) => {
      const input = $("input", m);
      input.focus();
      const dot = value.lastIndexOf(".");
      if (selectStem && dot > 0) input.setSelectionRange(0, dot); else input.select();
    }).then((form) => (form ? form.elements.v.value.trim() : null));
  }
  function confirmBox(title, text, { ok = "yes", danger = false } = {}) {
    return dialog(`<form method="dialog">
        <h2><svg class="icon"><use href="#i-${danger ? "trash" : "paw"}"/></svg>${esc(title)}</h2>
        ${text ? `<p>${esc(text)}</p>` : ""}
        <div class="modal-actions"><button class="btn btn-plain btn-sm" value="cancel">cancel</button>
        <button class="btn ${danger ? "btn-pink" : "btn-fox"} btn-sm" value="ok" autofocus>${esc(ok)}</button></div></form>`)
      .then((form) => !!form);
  }

  window.Kutup = { toast, copyText, store, dialog, ask, confirmBox, esc, $, $$, S, reducedMotion };

  // ---------------------------------------------------------------- theme
  document.addEventListener("click", (e) => {
    if (!e.target.closest("[data-theme-toggle]")) return;
    const next = html.dataset.theme === "dark" ? "light" : "dark";
    html.dataset.theme = next;
    store.set("theme", next);
    const bars = $('meta[name="theme-color"]');
    if (bars) bars.content = bars.dataset[next];
  });

  // ---------------------------------------------------------------- paw cursor on/off: type "paw"
  let pawBuf = "";
  const typing = (e) => {
    const t = e.target;
    return t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));
  };
  document.addEventListener("keydown", (e) => {
    if (typing(e) || e.ctrlKey || e.metaKey || e.altKey || e.key.length !== 1) return;
    pawBuf = (pawBuf + e.key.toLowerCase()).slice(-3);
    if (pawBuf !== "paw") return;
    pawBuf = "";
    const next = html.dataset.cursor === "default" ? "paw" : "default";
    html.dataset.cursor = next;
    store.set("cursor", next);
    toast(next === "paw" ? "paw cursor on 🐾" : "paw cursor off");
  });

  // ---------------------------------------------------------------- menus: close <details> menus on outside click / Escape
  document.addEventListener("click", (e) => {
    $$("details.user-menu[open], details.pick-menu[open]").forEach((m) => { if (!m.contains(e.target)) m.open = false; });
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") $$("details.user-menu[open], details.pick-menu[open]").forEach((m) => { m.open = false; });
  });

  // ---------------------------------------------------------------- htmx: send the CSRF token
  document.addEventListener("htmx:configRequest", (e) => {
    if (body.dataset.csrf) e.detail.headers["X-CSRF"] = body.dataset.csrf;
  });

  // ---------------------------------------------------------------- htmx: when the server answers with an error
  // htmx quietly drops error answers, so a folder click that failed would just… do nothing. Page changes (folder
  // clicks, filters, search) open the real page instead, error page and all; small updates say so in a toast.
  let lastErrorToast = 0;
  document.addEventListener("htmx:beforeSwap", (e) => {
    const x = e.detail.xhr;
    if (!x || x.status < 400) return;
    const path = (e.detail.pathInfo && (e.detail.pathInfo.finalRequestPath || e.detail.pathInfo.requestPath)) || "";
    const verb = ((e.detail.requestConfig && e.detail.requestConfig.verb) || "get").toLowerCase();
    if (verb === "get" && path && (e.detail.boosted || e.detail.requestConfig?.elt?.closest?.("[hx-push-url='true'], [hx-boost='true']"))) {
      e.detail.shouldSwap = false;
      window.location.assign(path);
      return;
    }
    if (Date.now() - lastErrorToast < 8000) return;  // e.g. a progress bar asking every second: one toast is enough
    lastErrorToast = Date.now();
    const id = (x.responseText || "").match(/error id: <code>([0-9a-f]+)<\/code>/);
    toast(x.status >= 500 ? `something went wrong on the server${id ? ` (error id ${id[1]})` : ""} — try again in a bit.`
                          : `that didn't work (${x.status}).`, 5000);
  });
  document.addEventListener("htmx:sendError", () => {
    if (Date.now() - lastErrorToast < 8000) return;
    lastErrorToast = Date.now();
    toast("couldn't reach the server — check your connection.", 5000);
  });

  // ---------------------------------------------------------------- forms that ask first (data-confirm="…")
  document.addEventListener("submit", async (e) => {
    const f = e.target.closest("form[data-confirm]");
    if (!f || f._confirmed) return;
    e.preventDefault();
    if (await confirmBox(f.dataset.confirm, "", { ok: "yes, do it", danger: true })) { f._confirmed = true; delete f.dataset.confirm; f.requestSubmit(); }
  });

  // ---------------------------------------------------------------- copy buttons + select-all inputs
  document.addEventListener("click", async (e) => {
    const c = e.target.closest("[data-copy]");
    if (c) { const ok = await copyText(c.dataset.copy); toast(ok ? S.copied : "couldn't copy, sorry"); return; }
  });
  document.addEventListener("focusin", (e) => { if (e.target.matches("[data-select-all]")) e.target.select(); });

  // ---------------------------------------------------------------- the app on a phone: keeps the look, never the numbers
  if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("/sw.js").catch(() => {});

  // ---------------------------------------------------------------- notifications in this browser (Web Push, settings → reminders)
  const push = $("[data-push]");
  if (push) {
    const on = $("[data-push-on]", push), off = $("[data-push-off]", push), state = $("[data-push-state]", push);
    const say = (t) => { state.textContent = t; };
    const csrf = document.body.dataset.csrf;
    const bytes = (t) => Uint8Array.from(atob(t.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((t.length + 3) % 4)), (c) => c.charCodeAt(0));
    const hash = async (t) => [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(t)))].map((b) => b.toString(16).padStart(2, "0")).join("");
    const ready = () => navigator.serviceWorker.register("/sw.js").then(() => navigator.serviceWorker.ready);
    const send = (data) => fetch("/settings/reminders/browser", { method: "POST", credentials: "same-origin",
      headers: { "X-CSRF": csrf, "X-Dialog": "1" }, body: new URLSearchParams({ csrf, ...data }) });
    const again = () => { location.replace("/settings/reminders#browser"); location.reload(); };  // (the note says what happened)
    const look = async () => {
      if (!window.isSecureContext) return say("this needs the site on https (or on this computer, as localhost).");
      if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) return say("this browser can't show notifications from websites.");
      if (Notification.permission === "denied") return say("notifications are blocked for this site. Allow them in the browser's site settings, then reload.");
      const sub = await (await ready()).pushManager.getSubscription();
      const known = sub && push.dataset.known.split(" ").includes(await hash(sub.endpoint));  // (removed from the list here, the browser still has it)
      on.hidden = !!known;
      off.hidden = !known;
      say(known ? "this browser gets them ✓" : "");
    };
    on.addEventListener("click", async () => {
      on.disabled = true;
      try {
        if (await Notification.requestPermission() !== "granted") { say("the browser said no. Allow notifications for this site, then try again."); return; }
        const reg = await ready(), opts = { userVisibleOnly: true, applicationServerKey: bytes(push.dataset.key) };
        let sub;
        try { sub = await reg.pushManager.subscribe(opts); } catch (err) {  // signed up before with an older key of the server's
          const old = await reg.pushManager.getSubscription();
          if (!old) throw err;
          await old.unsubscribe();
          sub = await reg.pushManager.subscribe(opts);
        }
        const res = await send({ subscription: JSON.stringify(sub) });
        if (!res.ok) {
          let why = "it couldn't be saved, sorry.";
          try { why = (await res.json()).error || why; } catch (e) { /* not JSON */ }
          await sub.unsubscribe();
          say(why);
          return;
        }
        again();
      } catch (err) {
        say("this browser couldn't sign up for notifications. Try again in a moment.");
      } finally { on.disabled = false; }
    });
    off.addEventListener("click", async () => {
      const sub = await (await ready()).pushManager.getSubscription();
      if (sub) { await send({ off: "1", endpoint: sub.endpoint }); await sub.unsubscribe(); }
      again();
    });
    look().catch(() => say("this browser can't show notifications from websites."));
  }

  // ================================================================ easter eggs (each can be switched off in config.yml)
  const lines = Array.isArray(S.lines) ? S.lines : [];
  let lastLine = -1;
  document.addEventListener("click", (e) => {
    const m = e.target.closest("[data-mascot]");
    if (!m) return;
    if (!EGGS.mascot) { location.href = "/"; return; }
    const bubble = $(".bubble", m);
    let i = Math.floor(Math.random() * lines.length);
    if (lines.length > 1 && i === lastLine) i = (i + 1) % lines.length;
    lastLine = i;
    bubble.textContent = lines[i] || "♡";
    bubble.classList.add("show");
    m.classList.remove("hop"); void m.offsetWidth; m.classList.add("hop");
    clearTimeout(m._t);
    m._t = setTimeout(() => bubble.classList.remove("show"), 2600);
  });

  const konami = ["ArrowUp", "ArrowUp", "ArrowDown", "ArrowDown", "ArrowLeft", "ArrowRight", "ArrowLeft", "ArrowRight", "b", "a"];
  let kpos = 0;
  document.addEventListener("keydown", (e) => {
    if (typing(e) || e.ctrlKey || e.metaKey || e.altKey || !EGGS.konami) return;
    const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
    kpos = key === konami[kpos] ? kpos + 1 : (key === konami[0] ? 1 : 0);
    if (kpos === konami.length) { kpos = 0; letItSnow(); }
  });
  function letItSnow(chars) {
    html.classList.add("konami");
    if (!chars) toast(S.konami);
    if (reducedMotion) return;
    const flakes = chars || ["❄", "❅", "❆", "✧"];
    for (let i = 0; i < 90; i++) {
      const f = document.createElement("span");
      f.className = "snowflake";
      f.textContent = !chars && Math.random() < 0.12 ? "🐾" : flakes[Math.floor(Math.random() * flakes.length)];
      f.style.left = Math.random() * 100 + "vw";
      f.style.fontSize = 10 + Math.random() * 18 + "px";
      f.style.animationDuration = 5 + Math.random() * 6 + "s";
      f.style.animationDelay = Math.random() * 4 + "s";
      f.style.setProperty("--drift", Math.random() * 140 - 70 + "px");
      document.body.appendChild(f);
      setTimeout(() => f.remove(), 16000);
    }
  }
  if (EGGS.console && window.console) {
    const art = [
      "   /\\_/\\      ",
      "  ( ^.^ )  🌰 " + (S.console || "hi!"),
      "  />  <\\      ",
      " (_/ \\_)~~    ",
    ].join("\n");
    console.log("%c" + art, "color:#f08a4b;font:600 13px/1.4 monospace");
  }

  // ---------------------------------------------------------------- stay where you were
  // Choices that load the page again (a range, a filter, a tab, a switch, a month arrow, a saved form) would
  // start at the top each time. When the next page is the same page, go back to the same place on it.
  const KEEP = "yukidama-scroll";
  window.addEventListener("pagehide", () => {
    try { sessionStorage.setItem(KEEP, JSON.stringify({ path: location.pathname, y: window.scrollY, t: Date.now() })); } catch (e) { /* private mode */ }
  });
  (function stay() {
    let was = null;
    try { was = parse(sessionStorage.getItem(KEEP), null); sessionStorage.removeItem(KEEP); } catch (e) { return; }
    if (!was || was.path !== location.pathname || location.hash || Date.now() - was.t > 15000 || !(was.y > 0)) return;
    const nav = (performance.getEntriesByType && performance.getEntriesByType("navigation")[0]) || {};
    if (nav.type === "back_forward") return;  // the browser does this one itself
    const go = () => window.scrollTo(0, was.y);
    go();
    let moved = false;
    window.addEventListener("wheel", () => { moved = true; }, { once: true, passive: true });
    window.addEventListener("touchstart", () => { moved = true; }, { once: true, passive: true });
    window.addEventListener("load", () => { if (!moved && window.scrollY < was.y) go(); }, { once: true });
  })();

  if (EGGS.night_owl && new Date().getHours() < 5) {
    html.classList.add("night-owl");
  }
})();
