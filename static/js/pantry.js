/* ✧ Yukidama — what the money pages do: forms in a little window, the add form, bulk changes, hiding amounts. ✧ */
(function () {
  "use strict";
  const { $, $$, store, toast, confirmBox } = window.Kutup;
  const html = document.documentElement;
  const modal = $("#modal");
  const bodyOf = $(".modal-body", modal);
  const typing = (t) => t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));

  // ---------------------------------------------------------------- links with data-dialog open in a little window
  function show(markup) {
    bodyOf.innerHTML = markup;
    if (!modal.open) modal.showModal();
    setUp(bodyOf);
    const first = $("[autofocus]", bodyOf);
    if (first) first.focus();
  }
  // what came back from the server: somewhere to go, a form with a mistake in it, or just the reason.
  // True when the page is leaving (it stays on screen until the next one has loaded)
  async function answer(res) {
    const go = res.headers.get("X-Location");
    if (go) {
      const here = location.pathname + location.search;
      if (go.split("#")[0] === here) location.reload(); else location.assign(go);
      return true;
    }
    if ((res.headers.get("content-type") || "").includes("json")) {
      const line = $(".form-error", bodyOf);
      const text = (await res.json()).error || "that didn't work.";
      if (line) { line.textContent = text; line.hidden = false; line.scrollIntoView({ block: "nearest" }); } else toast(text);
      return;
    }
    show(await res.text());
  }
  const trouble = () => toast("couldn't reach the server. Check your connection.");
  async function open(url) {
    const u = new URL(url, location.href);
    if (!u.searchParams.has("back") && !modal.open) u.searchParams.set("back", location.pathname + location.search);
    try { await answer(await fetch(u, { headers: { "X-Dialog": "1" }, credentials: "same-origin" })); } catch (e) { trouble(); }
  }
  document.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-dialog]");
    if (a && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.button) { e.preventDefault(); open(a.href); }
    if (e.target.closest("[data-close]") || (outside(e) && pressedOutside)) modal.close();
  });
  // Only a click that starts and ends beside the window closes it. Selecting text in a field and letting go
  // outside the window is a click too, and its target is the window itself, so the target alone can't tell.
  let pressedOutside = false;
  const outside = (e) => {
    if (!modal.open || e.target !== modal) return false;
    const r = modal.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  modal.addEventListener("pointerdown", (e) => { pressedOutside = outside(e); });
  document.addEventListener("submit", async (e) => {
    const f = e.target;
    if (!bodyOf.contains(f) || e.defaultPrevented || f.dataset.confirm) return;
    e.preventDefault();
    const b = e.submitter;
    const data = new FormData(f, b);
    if (f._busy) return;
    f._busy = true;
    let leaving = false;
    try {
      if (f.method === "get") await open(`${f.getAttribute("action")}?${new URLSearchParams(data)}`);
      else leaving = await answer(await fetch(f.action, { method: "POST", body: f.enctype === "multipart/form-data" ? data : new URLSearchParams(data), headers: { "X-Dialog": "1" }, credentials: "same-origin" }));
    } catch (err) { trouble(); }
    if (!leaving) f._busy = false;  // saved and on the way: a second tap while the next page loads would save it twice
  });
  window.addEventListener("pageshow", (e) => { if (e.persisted) $$("form", bodyOf).forEach((f) => { f._busy = false; }); });  // back to this page

  // ---------------------------------------------------------------- a bank file: ticking a row is kept right away
  document.addEventListener("change", async (e) => {
    const box = e.target.closest("input[data-pick]");
    if (!box) return;
    const form = box.form;
    box.closest("tr").classList.toggle("off", !box.checked);
    const n = $$("input[data-pick]", form).filter((x) => x.checked).length;
    const go = $(".sticky-actions .btn-fox", form);
    if (go) go.textContent = `add the ${n} ticked`;
    const data = new URLSearchParams({ csrf: form.elements.csrf.value, on: box.checked ? "1" : "0" });
    try {
      const res = await fetch(box.dataset.pick, { method: "POST", body: data, credentials: "same-origin" });
      if (!res.ok) throw new Error(res.status);
    } catch (err) { toast("couldn't keep that tick. It still counts when you press the button."); }
  });

  // ---------------------------------------------------------------- keys: N = add, H = hide amounts
  function hide() {
    const on = html.dataset.hide !== "1";
    if (on) html.dataset.hide = "1"; else delete html.dataset.hide;
    store.set("hide", on ? "1" : "0");
  }
  document.addEventListener("click", (e) => { if (e.target.closest("[data-hide-toggle]")) hide(); });
  document.addEventListener("keydown", (e) => {
    if (typing(e.target) || e.ctrlKey || e.metaKey || e.altKey || e.repeat || $("dialog[open]")) return;
    if (e.key.toLowerCase() === "n") { e.preventDefault(); open("/add"); }
    if (e.key.toLowerCase() === "h") hide();
  });

  // ---------------------------------------------------------------- forms where the kind decides which fields count
  const data = (id) => { try { return JSON.parse($("#" + id).textContent); } catch (e) { return []; } };
  const fold = (s) => s.trim().replace(/\s+/g, " ").toLocaleLowerCase("en");
  function kindForm(form) {
    const kind = () => ($('input[name="kind"]:checked', form) || {}).value || form.dataset.kind;
    const splits = $("[data-splits]", form);
    const euro = !/\./.test(($('input[name="amount"]', form) || {}).placeholder || "");

    function apply() {
      const k = kind();
      $$("[data-for]", form).forEach((el) => {
        const on = el.dataset.for.split(" ").includes(k) && !("whole" in el.dataset && splits && splits.children.length);
        el.hidden = !on;
        $$("input, select, textarea", el).forEach((x) => { x.disabled = !on; if (x._foxSync) x._foxSync(); });
      });
      const word = (name, text) => { const w = $(`[data-word="${name}"]`, form); if (w) w.textContent = text; };
      word("payee", k === "income" ? "from" : "where");
      word("account", k === "transfer" ? "from" : "account");
    }
    let last = kind();
    form.addEventListener("change", (e) => {
      if (e.target.name !== "kind") return;
      if (splits && kind() !== last) splits.replaceChildren();
      last = kind();
      apply();
    });
    apply();
    if (!splits) return;

    // the category last used for a payee, filled in as long as nothing was picked by hand
    const payees = data("payee-data");
    const select = () => $(`[data-for="${kind()}"][data-whole] select`, form);
    const choose = (id) => { const s = select(); if (s && id) { s.value = String(id); if (s._foxSync) s._foxSync(); } };
    let byHand = !!(select() && select().value);
    form.addEventListener("change", (e) => {
      if (e.target.name === "category_id") byHand = !!e.target.value;
      if (e.target.name === "payee" && !byHand) {
        const hit = payees.find((p) => p.kind === kind() && fold(p.name) === fold(e.target.value));
        if (hit) choose(hit.category_id);
      }
    });
    $$("[data-fav]", form.closest(".form-panel")).forEach((b) => b.addEventListener("click", () => {
      const v = JSON.parse(b.dataset.fav);
      form.elements.amount.value = v.amount;
      form.elements.payee.value = v.payee;
      choose(v.category);
      $(".btn-fox", form).focus();
    }));

    // parts: how much is left to share out (the server has the last word)
    const num = (text) => {
      let t = text.replace(/[\s']/g, "");
      if (!/^[\d.,]+$/.test(t)) return NaN;
      t = euro ? t.replace(/\.(?=\d{3}(\D|$))/g, "").replace(",", ".") : t.replace(/,/g, "");
      return Math.round(parseFloat(t) * 100);
    };
    const left = $("[data-split-left]", form);
    const count = () => {
      const rows = $$('input[name="split_amount"]', splits);
      const n = num(form.elements.amount.value) - rows.reduce((s, x) => s + (num(x.value) || 0), 0);
      left.textContent = !rows.length || Number.isNaN(n) ? "" : n === 0 ? "it adds up ✧" : `${(Math.abs(n) / 100).toFixed(2).replace(".", euro ? "," : ".")} ${n > 0 ? "left to share out" : "too much"}`;
      return n;
    };
    $("[data-split-add]", form).addEventListener("click", () => {
      const add = () => splits.append($(`template[data-split-row="${kind()}"]`, form).content.cloneNode(true));
      if (!splits.children.length) add();
      add();
      apply();
      count();
      $('input[name="split_amount"]', splits).focus();
    });
    splits.addEventListener("click", (e) => { if (e.target.closest("[data-split-x]")) { e.target.closest(".split").remove(); apply(); count(); } });
    form.addEventListener("input", count);
    count();
  }

  // accounts in another currency: whose amount is it, and which extra boxes make sense
  function currencies(form) {
    const pick = $("[data-currency-pick]", form);
    if (pick) {
      const say = () => { const other = pick.value !== pick.dataset.currencyPick, r = $("[data-rate]", form); r.hidden = !other; $("input", r).disabled = !other; $("[data-rate-of]", r).textContent = pick.value; };
      pick.addEventListener("change", say);
      say();
    }
    const box = $("[data-foreign]", form);
    if (!box) return;
    const of = data("account-currency"), main = form.dataset.currency;
    const symbol = (c) => (0).toLocaleString("en", { style: "currency", currency: c, currencyDisplay: "narrowSymbol", maximumFractionDigits: 0 }).replace("0", "").trim();
    const show = (el, on) => { el.hidden = !on; $("input", el).disabled = !on; };
    const say = () => {
      const k = ($('input[name="kind"]:checked', form) || {}).value, a = of[form.elements.account_id.value] || main, b = k === "transfer" ? of[form.elements.to_account_id.value] || a : a;
      $("[data-symbol]", form).textContent = symbol(a);
      show($("[data-in-base]", box), a !== main && (k !== "transfer" || b !== main));
      show($("[data-arrives]", box), b !== a);
      $("[data-arrives-in]", box).textContent = `in ${b}`;
      box.hidden = a === main && b === a;
    };
    form.addEventListener("change", say);
    say();
  }

  // "this will be on the bill due 5 April": the same rule as app/cards.py
  function billHint(form) {
    const el = $("[data-bill-hint]", form);
    if (!el) return;
    let cards = {};
    try { cards = JSON.parse(el.dataset.billHint); } catch (e) { return; }
    const day = (y, m, d) => new Date(Date.UTC(y, m, Math.min(d, new Date(Date.UTC(y, m + 1, 0)).getUTCDate())));
    const say = () => {
      const c = cards[form.elements.account_id.value], on = new Date(form.elements.date.value + "T00:00:00Z");
      el.textContent = "";
      if (!c || Number.isNaN(on.getTime())) return;
      let close = day(on.getUTCFullYear(), on.getUTCMonth(), c[0]);
      if (close < on) close = day(on.getUTCFullYear(), on.getUTCMonth() + 1, c[0]);
      let due = day(close.getUTCFullYear(), close.getUTCMonth(), c[1]);
      if (due <= close) due = day(close.getUTCFullYear(), close.getUTCMonth() + 1, c[1]);
      el.textContent = `this will be on the bill due ${due.toLocaleDateString("en-GB", { day: "numeric", month: "long", timeZone: "UTC" })}.`;
    };
    form.addEventListener("change", say);
    say();
  }

  // a goal's "what if": a bit more a month, or without these subscriptions
  const what = $("[data-what-if]");
  if (what) {
    const left = +what.dataset.left, pace = +what.dataset.pace, range = $("input[type=range]", what);
    const cash = new Intl.NumberFormat(what.dataset.fmt, { style: "currency", currency: what.dataset.currency, maximumFractionDigits: 0 });
    const unit = 10 ** new Intl.NumberFormat("en", { style: "currency", currency: what.dataset.currency }).resolvedOptions().maximumFractionDigits;
    const answer = $("[data-answer]", what);
    const months = (n) => n < 1.5 ? `${Math.max(1, Math.round(n * 4.35))} weeks` : n < 24 ? `${Math.round(n)} months` : `${(n / 12).toFixed(1).replace(".0", "")} years`;
    const count = () => {
      const more = +range.value + $$("[data-without]:checked", what).reduce((s, x) => s + +x.value, 0);
      $("[data-more-text]", what).textContent = cash.format(range.value / unit);
      if (!pace && !more) { answer.textContent = "move the slider and see when you'd be there."; return; }
      const now = pace ? left / pace : 0, then = left / (pace + more);
      answer.textContent = !more ? `at this pace: about ${months(now)} to go.`
        : pace ? `about ${months(then)} instead of ${months(now)}: ${months(now - then)} earlier ✧` : `about ${months(then)} to go.`;
    };
    what.addEventListener("input", count);
    count();
  }

  function setUp(root) {
    if (window.htmx && root !== document) window.htmx.process(root);
    $$("form[data-tx]", root).forEach((f) => { if (!f._ready) { f._ready = true; kindForm(f); billHint(f); currencies(f); } });
  }
  setUp(document);

  // ---------------------------------------------------------------- spending: filters apply themselves; bulk changes
  $$("form[data-auto]").forEach((auto) => {
    auto.addEventListener("change", (e) => { if (e.target.type !== "search") auto.requestSubmit(); });
    auto.addEventListener("submit", () => { $$("input, select", auto).forEach((x) => { if (!x.value) x.disabled = true; }); });
    window.addEventListener("pageshow", () => { $$("input, select", auto).forEach((x) => { x.disabled = false; }); });
  });

  const bulk = $("#bulk");
  if (bulk) {
    const boxes = () => $$('input[form="bulk"]');
    const head = $("[data-pick-all]"), total = head ? +head.dataset.n : 0, every = $("[data-matching]", bulk);  // every: the whole list, not only this page
    if (head) {
      head.hidden = false;
      $("input", head).addEventListener("change", (e) => { boxes().forEach((b) => { b.checked = e.target.checked; }); every.disabled = true; refresh(); });
    }
    $("[data-bulk-matching]", bulk).addEventListener("click", () => { every.disabled = false; refresh(); });
    const refresh = () => {
      const page = boxes().length, n = boxes().filter((b) => b.checked).length;
      if (n < page) every.disabled = true;
      const count = every.disabled ? n : total;
      bulk.hidden = !n;
      $("[data-bulk-count]", bulk).textContent = `${count} selected`;
      $("[data-bulk-matching]", bulk).hidden = !(n === page && total > page && every.disabled);
      if (head) { const h = $("input", head); h.checked = n > 0 && n === page; h.indeterminate = n > 0 && n < page; }
      const act = $("[data-bulk-action]", bulk).value;
      if (every.disabled) delete bulk.dataset.confirm;
      else bulk.dataset.confirm = act === "delete" ? `move all ${total} to the trash?` : `change all ${total}, also the ones that aren't on this page?`;
      $$("[data-act]", bulk).forEach((x) => { x.hidden = x.dataset.act !== act; });
    };
    let lastBox = null;
    document.addEventListener("click", (e) => {  // shift-click picks everything in between
      const b = e.target.closest('input[form="bulk"]');
      if (!b) return;
      const all = boxes();
      if (e.shiftKey && lastBox) {
        const [i, j] = [all.indexOf(lastBox), all.indexOf(b)].sort((x, y) => x - y);
        all.slice(i, j + 1).forEach((x) => { x.checked = b.checked; });
      }
      lastBox = b;
      refresh();
    });
    bulk.addEventListener("change", refresh);
    $("[data-bulk-clear]", bulk).addEventListener("click", () => { boxes().forEach((b) => { b.checked = false; }); every.disabled = true; refresh(); });
    window.addEventListener("pageshow", refresh);
    refresh();
  }

  // ---------------------------------------------------------------- setup + registration switch
  const all = $("[data-tick-all]");
  if (all) { all.hidden = false; all.addEventListener("click", () => $$('input[name="starter"]').forEach((x) => { x.checked = true; })); }
  const reg = $("[data-reg]");
  if (reg) {
    const f = () => { $("[data-not-closed]", reg).hidden = $('input[name="mode"]:checked', reg).value === "closed"; };
    reg.addEventListener("change", f);
    f();
  }

  // ---------------------------------------------------------------- a form on the page is sent once
  // (a second tap while the first save is on its way would save it twice; dialogs and "ask first" forms see to it themselves)
  document.addEventListener("submit", (e) => {
    const f = e.target;
    if (e.defaultPrevented || f.method !== "post" || "download" in f.dataset) return;
    if (f._sent) { e.preventDefault(); return; }
    f._sent = true;
  });
  window.addEventListener("pageshow", (e) => { if (e.persisted) $$("form").forEach((f) => { f._sent = false; }); });
})();
