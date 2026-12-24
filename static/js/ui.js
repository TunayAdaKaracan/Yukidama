/* ✧ Yukidama — friendlier form controls.
   1) Every <select> gets a site-styled dropdown (the browser draws native option lists itself, so they never match).
      The real <select> stays in the page, hidden: forms submit it, and code that reads/sets it keeps working —
      we just mirror it and fire "change" on it when you pick something. Long lists get a little search box.
   2) Tag inputs (data-tag-suggest) get a pastel suggestion list with each tag's colour, instead of the browser's
      own autocomplete. Comma-separated inputs complete the word you're typing.
   Both also pick up controls added later (the details drawer, dialogs) via a MutationObserver. ✧ */
(function () {
  "use strict";
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const SEARCH_FROM = 12;

  // ---------------------------------------------------------------- one floating popup, shared
  let pop = null;      // the open popup element
  let owner = null;    // the control it belongs to
  function host(el) {
    // dialogs live in the browser's top layer: a popup must be inside the dialog to show above it
    return el.closest("dialog") || document.body;
  }
  // the part of the page you can see: on a phone the keyboard covers the bottom of it
  function visible() {
    const v = window.visualViewport;
    return v ? { top: v.offsetTop, bottom: v.offsetTop + v.height } : { top: 0, bottom: innerHeight };
  }
  function place(anchor, p) {
    const r = anchor.getBoundingClientRect();
    const view = visible();
    const h = Math.min(p.scrollHeight, 300);
    const below = view.bottom - r.bottom - 8;
    const above = r.top - view.top;
    const up = below < Math.min(h, 200) && above > below;
    p.style.minWidth = Math.max(r.width, 160) + "px";
    p.style.left = Math.max(8, Math.min(r.left, innerWidth - p.offsetWidth - 8)) + "px";
    p.style.top = (up ? Math.max(view.top + 8, r.top - h - 6) : r.bottom + 6) + "px";
    p.style.maxHeight = Math.max(120, up ? Math.min(300, above - 14) : Math.min(300, below - 6)) + "px";
  }
  function closePop() {
    if (pop) pop.remove();
    if (owner && owner.btn) owner.btn.setAttribute("aria-expanded", "false");
    pop = null;
    owner = null;
  }
  document.addEventListener("mousedown", (e) => {
    if (!pop) return;
    if (pop.contains(e.target) || (owner && (owner.btn || owner.input).contains(e.target))) return;
    closePop();
  }, true);
  // the page moved (scrolling, a phone's keyboard coming up, turning the phone): follow the control, and only close
  // once it's out of sight. Closing on every resize shut the list the moment a phone opened its keyboard.
  function follow() {
    if (!pop || !owner) return;
    const r = (owner.btn || owner.input).getBoundingClientRect();
    const view = visible();
    if (r.bottom < view.top || r.top > view.bottom || (!r.width && !r.height)) closePop();
    else place(owner.btn || owner.input, pop);
  }
  window.addEventListener("resize", follow);
  if (window.visualViewport) {
    visualViewport.addEventListener("resize", follow);
    visualViewport.addEventListener("scroll", follow);
  }
  document.addEventListener("scroll", (e) => { if (pop && !pop.contains(e.target)) follow(); }, true);
  // a phone: don't bring the keyboard up by itself, the list is easier to tap through without it
  const touch = window.matchMedia && matchMedia("(hover: none) and (pointer: coarse)").matches;

  function moveActive(list, dir) {
    const opts = $$(".ui-opt:not([hidden]):not(.disabled)", list);
    if (!opts.length) return null;
    let i = opts.findIndex((o) => o.classList.contains("active"));
    i = i < 0 ? (dir > 0 ? 0 : opts.length - 1) : (i + dir + opts.length) % opts.length;
    opts.forEach((o, k) => o.classList.toggle("active", k === i));
    opts[i].scrollIntoView({ block: "nearest" });
    return opts[i];
  }

  // ================================================================ 1) selects
  function enhanceSelect(sel) {
    if (sel._fox || sel.multiple || sel.hasAttribute("data-native")) return;
    sel._fox = true;
    const wrap = document.createElement("span");
    wrap.className = "fsel";
    if (sel.closest(".field, .modal")) wrap.classList.add("block");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "fsel-btn " + (sel.className || "");
    btn.setAttribute("aria-haspopup", "listbox");
    btn.setAttribute("aria-expanded", "false");
    btn.innerHTML = `<span class="fsel-label"></span><svg class="icon fsel-caret" aria-hidden="true"><use href="#i-arrow-right"/></svg>`;
    sel.classList.add("fsel-native");
    sel.tabIndex = -1;
    sel.setAttribute("aria-hidden", "true");
    sel.after(wrap);
    wrap.append(btn);
    wrap.prepend(sel);
    const label = btn.querySelector(".fsel-label");
    const sync = () => {
      const o = sel.options[sel.selectedIndex];
      label.textContent = o ? o.textContent : "";
      btn.disabled = sel.disabled;
    };
    sync();
    sel.addEventListener("change", sync);
    sel._foxSync = sync;
    // a <label> around the select focuses the hidden select: hand focus to our button
    sel.addEventListener("focus", () => btn.focus());

    const open = () => {
      closePop();
      const p = document.createElement("div");
      p.className = "ui-pop fsel-pop";
      p.setAttribute("role", "listbox");
      const many = sel.options.length >= SEARCH_FROM;
      let html = many ? `<input type="search" class="ui-search" placeholder="type to find…" aria-label="find">` : "";
      html += `<div class="ui-list">`;
      Array.from(sel.options).forEach((o, i) => {
        html += `<div class="ui-opt${o.selected ? " on active" : ""}${o.disabled ? " disabled" : ""}" role="option" data-i="${i}"
          aria-selected="${o.selected}"><span>${esc(o.textContent)}</span></div>`;
      });
      p.innerHTML = html + "</div>";
      host(wrap).appendChild(p);
      pop = p;
      owner = { btn, sel };
      btn.setAttribute("aria-expanded", "true");
      place(btn, p);
      const cur = p.querySelector(".ui-opt.on");
      if (cur) cur.scrollIntoView({ block: "nearest" });
      const search = p.querySelector(".ui-search");
      if (search) {
        if (!touch) search.focus();
        search.addEventListener("input", () => {
          const q = search.value.trim().toLowerCase();
          let shown = 0;
          $$(".ui-opt", p).forEach((o) => {
            o.hidden = !!q && !o.textContent.toLowerCase().includes(q);
            o.classList.remove("active");
            if (!o.hidden) shown++;
          });
          let none = p.querySelector(".ui-empty");
          if (!shown && !none) { none = document.createElement("div"); none.className = "ui-empty"; none.textContent = "nothing matches"; p.querySelector(".ui-list").append(none); }
          if (none) none.hidden = shown > 0;
          moveActive(p, 1);
        });
        search.addEventListener("keydown", keys);
      }
      p.addEventListener("click", (e) => {
        const o = e.target.closest(".ui-opt");
        if (o && !o.classList.contains("disabled")) pick(Number(o.dataset.i));
      });
    };
    const pick = (i) => {
      const changed = sel.selectedIndex !== i;
      sel.selectedIndex = i;
      sync();
      closePop();
      btn.focus();
      if (changed) {
        sel.dispatchEvent(new Event("input", { bubbles: true }));
        sel.dispatchEvent(new Event("change", { bubbles: true }));
      }
    };
    function keys(e) {
      if (!pop || owner.sel !== sel) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); moveActive(pop, e.key === "ArrowDown" ? 1 : -1); }
      else if (e.key === "Enter") { e.preventDefault(); const a = pop.querySelector(".ui-opt.active"); if (a) pick(Number(a.dataset.i)); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closePop(); btn.focus(); }
      else if (e.key === "Tab") closePop();
    }
    btn.addEventListener("click", () => { if (pop && owner.sel === sel) closePop(); else open(); });
    btn.addEventListener("keydown", (e) => {
      if (!pop && ["ArrowDown", "ArrowUp", "Enter", " "].includes(e.key)) { e.preventDefault(); open(); return; }
      if (!pop) return;
      if (e.key === " ") { e.preventDefault(); const a = pop.querySelector(".ui-opt.active"); if (a) pick(Number(a.dataset.i)); return; }
      // typing a letter jumps to the first option starting with it
      if (e.key.length === 1 && !e.ctrlKey && !e.metaKey) {
        const k = e.key.toLowerCase();
        const o = $$(".ui-opt:not(.disabled)", pop).find((x) => x.textContent.trim().toLowerCase().startsWith(k));
        if (o) { $$(".ui-opt", pop).forEach((x) => x.classList.toggle("active", x === o)); o.scrollIntoView({ block: "nearest" }); }
        return;
      }
      keys(e);
    });
  }

  // ================================================================ 2) tag suggestions
  // the page brings its own list along: <script type="application/json" id="tag-data">
  async function tags() {
    try { return JSON.parse(document.getElementById("tag-data").textContent); } catch (e) { return []; }
  }

  function enhanceTagInput(input) {
    if (input._fox) return;
    input._fox = true;
    input.setAttribute("autocomplete", "off");
    input.removeAttribute("list");
    const multi = input.dataset.tagSuggest !== "single";
    // the word being typed is the last comma-separated part (or the whole value for single inputs)
    const parts = () => input.value.split(",");
    const current = () => ({ word: multi ? parts()[parts().length - 1].trim() : input.value.trim() });
    const chosen = () => parts().slice(0, -1).map((x) => x.trim().toLowerCase()).filter(Boolean);
    async function show() {
      const all = await tags();
      if (document.activeElement !== input) return;
      const { word } = current();
      const q = word.toLowerCase();
      const taken = new Set(multi ? chosen() : []);
      let list = all.filter((t) => !taken.has(t.name.toLowerCase()) || t.name.toLowerCase() === q)
        .filter((t) => !q || t.name.toLowerCase().includes(q));
      list.sort((a, b) => (b.name.toLowerCase().startsWith(q) - a.name.toLowerCase().startsWith(q)) || (b.n - a.n));
      list = list.slice(0, 8);
      const exact = all.some((t) => t.name.toLowerCase() === q);
      if (!list.length && !(q && !exact)) { if (owner && owner.input === input) closePop(); return; }
      if (!pop || owner.input !== input) {
        closePop();
        pop = document.createElement("div");
        pop.className = "ui-pop tsug-pop";
        pop.setAttribute("role", "listbox");
        host(input).appendChild(pop);
        owner = { input };
        pop.addEventListener("mousedown", (e) => e.preventDefault()); // keep focus in the input
        pop.addEventListener("click", (e) => { const o = e.target.closest(".ui-opt"); if (o) choose(o.dataset.name); });
      }
      // Enter picks: the exact tag if it exists, else the first tag that starts with what you typed,
      // else "new tag" (which then comes first, so you get exactly what you typed)
      const prefixHit = q && !exact && list.some((t) => t.name.toLowerCase().startsWith(q));
      const activeName = exact ? q : (prefixHit ? list[0].name.toLowerCase() : null);
      const newOpt = q && !exact ? `<div class="ui-opt tsug-new${prefixHit ? "" : " active"}" role="option" data-name="${esc(word)}"><span class="tsug-plus">+</span><span>new tag <b>#${esc(word)}</b></span></div>` : "";
      const rows = list.map((t) => `<div class="ui-opt${t.name.toLowerCase() === activeName ? " active" : ""}" role="option" data-name="${esc(t.name)}">
          <span class="tsug-dot c-${esc(t.color)}"></span><span class="tsug-name">#${esc(t.name)}</span><span class="tsug-n">${t.n}</span></div>`).join("");
      pop.innerHTML = `<div class="ui-list">${prefixHit ? rows + newOpt : newOpt + rows}</div>`;
      place(input, pop);
    }
    function choose(name) {
      if (multi) {
        const kept = parts().slice(0, -1).map((x) => x.trim()).filter(Boolean);
        input.value = [...kept, name].join(", ") + ", ";
      } else {
        input.value = name;
      }
      closePop();
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }
    input.addEventListener("focus", () => {
      // comma lists: you're adding to the end, so start there
      if (multi) setTimeout(() => input.setSelectionRange(input.value.length, input.value.length), 0);
      show();
    });
    input.addEventListener("input", (e) => { if (e.isTrusted) show(); });
    input.addEventListener("blur", () => setTimeout(() => { if (owner && owner.input === input) closePop(); }, 120));
    input.addEventListener("keydown", (e) => {
      if (!pop || !owner || owner.input !== input) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); moveActive(pop, e.key === "ArrowDown" ? 1 : -1); }
      else if ((e.key === "Enter" || e.key === "Tab") && pop.querySelector(".ui-opt.active")) {
        e.preventDefault();
        choose(pop.querySelector(".ui-opt.active").dataset.name);
      } else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closePop(); }
    });
  }

  // ---------------------------------------------------------------- apply now and to anything added later
  function enhance(root) {
    if (!root.querySelectorAll) return;
    if (root.matches && root.matches("select")) enhanceSelect(root);
    $$("select", root).forEach(enhanceSelect);
    if (root.matches && root.matches("input[data-tag-suggest]")) enhanceTagInput(root);
    $$("input[data-tag-suggest]", root).forEach(enhanceTagInput);
  }
  enhance(document);
  new MutationObserver((muts) => {
    for (const m of muts) m.addedNodes.forEach((n) => { if (n.nodeType === 1 && !n.classList.contains("ui-pop")) enhance(n); });
  }).observe(document.body, { childList: true, subtree: true });
  // a select whose value code changed directly: refresh its label too
  document.addEventListener("change", (e) => { if (e.target._foxSync) e.target._foxSync(); }, true);
})();
