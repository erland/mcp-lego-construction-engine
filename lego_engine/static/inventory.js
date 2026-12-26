/* Search and filter the parts table. Without JavaScript the whole table shows. */
"use strict";
const PAGE = 30;
for (const filter of document.querySelectorAll(".lot-filter")) {
  const section = filter.parentElement;
  const rows = [...section.querySelectorAll("table.lots tbody tr")];
  const search = filter.querySelector(".lot-search");
  const count = filter.querySelector(".lot-count");
  // A set has hundreds of rows, so they come a page at a time.
  const more = document.createElement("button");
  more.type = "button";
  more.className = "secondary";
  more.textContent = "Visa fler";
  section.querySelector(".table-wrap").after(more);
  let shown = PAGE;
  const apply = () => {
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
    const show = filter.querySelector("input[name=lot-show]:checked").value;
    let found = 0;
    for (const row of rows) {
      const match = words.every(word => row.dataset.search.includes(word))
        && (show === "all" || Number(row.dataset[show]) > 0);
      found += match;
      row.hidden = !match || found > shown;
    }
    count.textContent = `Visar ${Math.min(shown, found)} av ${found} rader`;
    more.hidden = found <= shown;
  };
  more.addEventListener("click", () => { shown += PAGE; apply(); });
  filter.addEventListener("input", () => { shown = PAGE; apply(); });
  filter.hidden = false;
  apply();
}
