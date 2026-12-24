/* ✧ Yukidama's service worker: keeps the look of the site (styles, scripts, fonts, pictures) and one "no connection" page.
   Pages with numbers on them are never stored: they always come from the server. ✧ */
const VERSION = __VERSION__;
const CACHE = "shell-" + VERSION;
const SHELL = ["/offline", `/static/css/style.css?v=${VERSION}`, `/static/css/pantry.css?v=${VERSION}`, "/static/fonts/Nunito.woff2", "/static/img/favicon.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => Promise.all(SHELL.map((u) => c.add(new Request(u, { credentials: "omit", cache: "reload" }))))).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
// a reminder from the server (Web Push): shown even when no page of the site is open
self.addEventListener("push", (e) => {
  let m = {};
  try { m = e.data ? e.data.json() : {}; } catch (err) { m = { body: e.data ? e.data.text() : "" }; }
  e.waitUntil(self.registration.showNotification(m.title || "Yukidama", {
    body: m.body || "", icon: "/static/img/icon-192.png", badge: "/static/img/favicon.png", tag: "yukidama-reminders", renotify: true,
    data: { url: typeof m.url === "string" && m.url.startsWith("/") && !m.url.startsWith("//") ? m.url : "/bell" },
  }));
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL(e.notification.data.url, location.origin).href;
  e.waitUntil(clients.matchAll({ type: "window", includeUncontrolled: true }).then((open) => {
    const tab = open.find((c) => new URL(c.url).origin === location.origin && "focus" in c);
    return tab ? tab.focus().then((c) => (c.navigate ? c.navigate(url) : c)) : clients.openWindow(url);
  }));
});
self.addEventListener("fetch", (e) => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== "GET" || u.origin !== location.origin) return;
  if (u.pathname.startsWith("/static/")) {
    if (u.searchParams.has("v") && u.searchParams.get("v") !== VERSION) return;
    e.respondWith(caches.match(r).then((hit) => hit || fetch(r).then((res) => {
      if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(r, copy)); }
      return res;
    })));
  } else if (r.mode === "navigate") {
    e.respondWith(fetch(r).catch(() => caches.match("/offline")));
  }
});
