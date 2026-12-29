// Marks the phone wall, and the app's window on Windows, whose one bar is
// also its title bar (caption.js). A classic script in the head, so `.served` and its
// phone layout are on before the first paint. The test is feed.js's
// feedKind() === "served" (fleet-phone.test.js checks they agree): not the
// app, not ?demo, and the page served at "/".
(() => {
  const app = Boolean(window.__TAURI_INTERNALS__ ?? window.__TAURI__);
  const served = !app && !new URLSearchParams(location.search).has("demo") && location.pathname === "/";
  document.documentElement.classList.toggle("served", served);
  document.documentElement.classList.toggle("own-bar", app && /\bWindows\b/.test(window.navigator?.userAgent ?? ""));
})();
