/* ✧ Yukibin — a floating page scrollbar.
   The browser's own scrollbar takes ~15px of width, but only on pages long enough to scroll: so the centered
   page (and the header) jumped sideways when you went from a short page to a long one. Here the real scrollbar
   is hidden and a thin thumb floats over the right edge instead, taking no room at all. Scrolling itself is
   still the browser's (wheel, keys, touchpad); the thumb only follows it, and can be dragged or its track clicked.
   Touch screens already float their scrollbars, so they're left alone. Inner scroll boxes keep theirs. ✧ */
(function () {
  "use strict";
  if (!window.matchMedia || !matchMedia("(pointer: fine)").matches || !window.ResizeObserver) return;
  const root = document.documentElement;
  root.classList.add("float-scroll");  // the CSS hides the native page scrollbar only once this is set

  const bar = document.createElement("div");
  bar.className = "fscroll";
  bar.setAttribute("aria-hidden", "true");  // only a picture of where you are: scrolling works without it
  const thumb = document.createElement("div");
  thumb.className = "fscroll-thumb";
  bar.appendChild(thumb);
  document.body.appendChild(bar);

  const MIN_THUMB = 36;
  let raf = 0, idle = 0, drag = null;

  const room = () => Math.max(1, root.scrollHeight - innerHeight);  // how far the page can scroll
  function paint() {
    raf = 0;
    if (root.scrollHeight <= innerHeight + 1) { bar.hidden = true; return; }
    bar.hidden = false;
    const track = bar.clientHeight;
    const h = Math.max(MIN_THUMB, track * innerHeight / root.scrollHeight);
    thumb.style.height = h + "px";
    thumb.style.transform = `translateY(${(track - h) * Math.min(1, scrollY / room())}px)`;
  }
  const schedule = () => { if (!raf) raf = requestAnimationFrame(paint); };
  function wake() {  // fully visible while scrolling, then back to faint
    bar.classList.add("on");
    clearTimeout(idle);
    idle = setTimeout(() => { if (!drag) bar.classList.remove("on"); }, 900);
  }

  addEventListener("scroll", () => { schedule(); wake(); }, { passive: true });
  addEventListener("resize", schedule);
  new ResizeObserver(schedule).observe(document.body);  // content loading in, folders opening, drawers…

  thumb.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();  // no text selection while dragging
    thumb.setPointerCapture(e.pointerId);
    drag = { y: e.clientY, from: scrollY };
    bar.classList.add("drag", "on");
  });
  thumb.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const free = Math.max(1, bar.clientHeight - thumb.offsetHeight);
    scrollTo({ top: drag.from + (e.clientY - drag.y) * room() / free, behavior: "instant" });
  });
  const stop = () => { drag = null; bar.classList.remove("drag"); wake(); };
  thumb.addEventListener("pointerup", stop);
  thumb.addEventListener("pointercancel", stop);

  // clicking the empty track pages up or down, like a normal scrollbar
  bar.addEventListener("pointerdown", (e) => {
    if (e.target !== bar || e.button !== 0) return;
    const r = thumb.getBoundingClientRect();
    scrollBy({ top: (e.clientY < r.top ? -1 : 1) * innerHeight * 0.9 });
  });

  schedule();
})();
