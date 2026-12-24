/* Search and filter the parts table. Without JavaScript the whole table shows. */
"use strict";
for (const filter of document.querySelectorAll(".lot-filter")) {
  const section = filter.parentElement;
  const rows = [...section.querySelectorAll("table.lots tbody tr")];
  const search = filter.querySelector(".lot-search");
  const count = filter.querySelector(".lot-count");
  const apply = () => {
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
    const show = filter.querySelector("input[name=lot-show]:checked").value;
    let visible = 0;
    for (const row of rows) {
      const match = words.every(word => row.dataset.search.includes(word))
        && (show === "all" || Number(row.dataset[show]) > 0);
      row.hidden = !match;
      visible += match;
    }
    count.textContent = `${visible} av ${rows.length} rader`;
  };
  filter.addEventListener("input", apply);
  filter.hidden = false;
  apply();
}
