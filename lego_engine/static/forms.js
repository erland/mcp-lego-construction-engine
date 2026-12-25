/* Tell that a slow form is being handled, and send it only once. */
"use strict";
for (const form of document.querySelectorAll("form[data-busy]")) {
  const note = form.querySelector(".busy-note"), button = form.querySelector("button[type=submit]");
  const busy = on => {
    form.dataset.sent = on ? "1" : "";
    note.hidden = !on;
    button.setAttribute("aria-disabled", String(on));
  };
  form.addEventListener("submit", e => {
    if (form.dataset.sent) e.preventDefault();
    else busy(true);
  });
  window.addEventListener("pageshow", () => busy(false));  // Back to a page left while sending.
}
