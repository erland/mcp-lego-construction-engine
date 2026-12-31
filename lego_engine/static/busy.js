/* Cover the page while the server is at work on the next one, so that a slow answer is not missed. */
"use strict";
(() => {
  const overlay = document.querySelector("#page-busy");
  let waiting;
  const stop = () => { clearTimeout(waiting); overlay.hidden = true; };
  // Quick pages show nothing, so the screen does not flash.
  const start = () => { stop(); waiting = setTimeout(() => { overlay.hidden = false; }, 250); };

  // On window, after the page's own handlers have had their say.
  window.addEventListener("click", e => {
    const link = e.target.closest?.("a[href]");
    if (!link || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    // A download leaves the page where it is, and so does a jump within it.
    if (link.target || link.hasAttribute("download") || link.hasAttribute("data-download")) return;
    const to = new URL(link.href, location.href);
    if (to.origin !== location.origin) return;
    if (to.hash && to.pathname === location.pathname && to.search === location.search) return;
    start();
  });
  window.addEventListener("submit", e => {
    if (!e.defaultPrevented && !e.submitter?.hasAttribute("data-download")) start();
  });
  window.addEventListener("pageshow", stop);  // Back to a page left while loading.
  window.addEventListener("keydown", e => { if (e.key === "Escape") stop(); });
  overlay.querySelector("button").addEventListener("click", stop);

  // The pictures of the model list are drawn when first asked for.
  for (const image of document.querySelectorAll("img.thumbnail")) {
    if (image.complete) continue;
    image.classList.add("is-loading");
    for (const done of ["load", "error"]) image.addEventListener(done, () => image.classList.remove("is-loading"));
  }
})();
