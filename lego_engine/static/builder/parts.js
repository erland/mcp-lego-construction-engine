// The part list with its search, the colour choices and the little part pictures.
export function createParts(root, {state, call, mesh, thumbnail, run, choose}) {
  const colourSelect = root.querySelector("#colour");
  const swatches = [...colourSelect.options].map(option => ({code: option.value, label: option.textContent}));
  const partList = root.querySelector("#part-list");
  const query = root.querySelector("#part-query");

  function picture(part) {
    const element = document.createElement("canvas");
    element.width = element.height = 96;
    element.className = "part-picture";
    element.setAttribute("aria-hidden", "true");
    element.dataset.part = part;
    return element;
  }
  async function paint(element, colour) {
    element.dataset.colour = colour;
    try {
      const geometry = await mesh(element.dataset.part, colour);
      if (!element.isConnected || element.dataset.colour !== String(colour)) return;
      thumbnail(geometry, element);
      element.dataset.ready = "true";
    } catch (_) { delete element.dataset.ready; }  // A part without geometry stays blank.
  }
  // One geometry request at a time; a newer list or colour replaces the queue.
  let painting = 0;
  async function paintList() {
    const turn = ++painting;
    for (const item of partList.querySelectorAll("button")) {
      if (turn !== painting) return;
      await paint(item.querySelector("canvas"), item.dataset.colour || colourSelect.value);
    }
  }
  const swatch = code => swatches.find(each => each.code === String(code))?.label ?? `Färg ${code}`;
  const colourName = code => swatch(code).replace(/ \(\d+\)$/, "").replace(/_/g, " ");
  // Offer the colours of a part that the inventory still holds, or all of them
  // when any colour will do. The current colour of a mounted part stays listed.
  async function offerColours(menu, part, current) {
    const request = menu.request = (menu.request || 0) + 1;
    const stock = part ? (await (await call(`/colours?${new URLSearchParams({part})}`)).json()).colours : null;
    if (request !== menu.request) return;  // A newer part was chosen meanwhile.
    const wanted = String(current ?? menu.value);
    const rows = stock === null
      ? swatches.map(each => [each.code, each.label])
      : stock.filter(row => row.remaining > 0 || String(row.code) === String(current))
          .map(row => [String(row.code), String(row.code) === String(current)
            ? `${colourName(row.code)} · nuvarande` : `${colourName(row.code)} · ${row.remaining} kvar`]);
    if (current !== undefined && !rows.some(([code]) => code === wanted)) rows.push([wanted, swatch(wanted)]);
    menu.replaceChildren(...rows.map(([code, label]) => new Option(label, code)));
    if (!rows.length) menu.add(new Option("Slut i dellistan", ""));
    menu.value = rows.some(([code]) => code === wanted) ? wanted : menu.options[0].value;
    menu.disabled = !menu.value;
  }
  function pressParts() {
    partList.querySelectorAll("button").forEach(item => item.setAttribute("aria-pressed", String(
      item.dataset.part === state.selected && (!item.dataset.colour || item.dataset.colour === colourSelect.value))));
  }
  function describe(holder, part, colour, text) {
    holder.hidden = !part;
    if (!part) return;
    const image = picture(part);
    holder.querySelector("canvas").replaceWith(image);
    holder.querySelector("span").textContent = text;
    if (colour) paint(image, colour);
  }
  function mark() {
    pressParts();
    // Rows with their own colour need no colour choice for the list.
    colourSelect.hidden = Boolean(partList.querySelector("button[data-colour]"));
    if (!state.selected) return;
    // The part being built with is shown, with its colour, like a marked one.
    describe(root.querySelector("#edited"), state.selected, colourSelect.value, `Vald del: ${state.selected}`);
    const menu = root.querySelector("#piece-colour");
    menu.replaceChildren(...[...colourSelect.options].map(option => new Option(option.textContent, option.value)));
    menu.value = colourSelect.value;
    menu.disabled = colourSelect.disabled;
  }
  // Bring the colour choice up to date with the chosen part's stock.
  async function refreshColours() {
    await offerColours(colourSelect, state.selected);
    mark();
  }
  const category = root.querySelector("#part-category");
  const onlyRemaining = root.querySelector("#only-remaining");
  const more = root.querySelector("#part-more");
  const searching = root.querySelector("#part-busy");
  let pages = 1;  // How many pages of parts are shown.
  async function listParts(wanted = 1) {
    const parts = [];
    let next = true;
    const slow = setTimeout(() => { searching.hidden = false; }, 150);
    for (let page = 0; page < wanted && next; page++) {
      const found = await (await call(`/parts?${new URLSearchParams({q: query.value, category: category.value,
        remaining: !onlyRemaining.hidden && onlyRemaining.querySelector("input").checked ? 1 : 0,
        offset: parts.length})}`)).json();
      parts.push(...found.parts);
      next = found.more;
    }
    clearTimeout(slow);
    searching.hidden = true;
    pages = wanted;
    more.hidden = !next;
    const scrolled = partList.scrollTop;
    partList.replaceChildren(...parts.map(part => {
      const item = document.createElement("button");
      item.type = "button";
      const label = document.createElement("span");
      const colour = part.color === undefined ? "" : ` · ${colourName(part.color)}`;
      const left = part.quantity_remaining === undefined ? "" : ` · ${part.quantity_remaining} kvar`;
      // Two halves, so a narrow screen can shorten the name but never the count.
      const name = document.createElement("span"), meta = document.createElement("span");
      name.className = "part-name";
      name.textContent = `${part.part_id.replace(/^rebrickable:/, "")} ${part.description}`;
      meta.className = "part-meta";
      if (colour || left) {
        const dot = document.createElement("i");
        dot.textContent = " · ";
        meta.append(dot, `${colour}${left}`.replace(/^ · /, ""));
      }
      label.append(name, meta);
      item.title = `${name.textContent}${colour}${left}`;
      item.append(picture(part.part_id), label);
      item.dataset.part = part.part_id;
      if (part.color !== undefined) item.dataset.colour = part.color;
      item.setAttribute("aria-pressed", "false");
      item.addEventListener("click", () => {
        choose(part.part_id, part.color);
      });
      return item;
    }));
    if (!parts.length) partList.textContent = "Inga delar hittades.";
    partList.scrollTop = scrolled;
    colourSelect.hidden = parts.some(part => part.color !== undefined);
    pressParts();
    paintList();
  }
  // A text search looks in every category; a chosen category then narrows it,
  // and emptying the text returns to the category that was browsed.
  let browsed = "", typing = null;
  const searchParts = () => {
    clearTimeout(typing);
    category.value = query.value ? "" : browsed;
    partList.scrollTop = 0;
    return listParts();
  };
  // Search by itself once the typing pauses, after any work that is running.
  const searchSoon = delay => {
    clearTimeout(typing);
    typing = setTimeout(() => state.busy ? searchSoon(200) : run(searchParts), delay);
  };
  query.addEventListener("input", () => searchSoon(1000));
  root.querySelector("#part-search").addEventListener("click", () => run(searchParts));
  query.addEventListener("keydown", e => { if (e.key === "Enter") run(searchParts); });
  category.addEventListener("change", () => { browsed = category.value; partList.scrollTop = 0; run(() => listParts()); });
  onlyRemaining.addEventListener("change", () => run(() => listParts()));
  more.addEventListener("click", () => run(() => listParts(pages + 1)));
  // The categories, then the first page of parts.
  async function start() {
    const choices = await (await call("/categories")).json();
    category.append(...choices.categories.map(name => new Option(name, name)));
    onlyRemaining.hidden = !choices.finite;
    // The whole catalog is too much to browse, so start among the bricks.
    if (!choices.finite && choices.categories.includes("Brick")) category.value = browsed = "Brick";
    await listParts();
  }
  return {start, listParts, describe, mark, paintList, offerColours, refreshColours, colourName, swatch,
          filtersStock: () => !onlyRemaining.hidden, pages: () => pages};
}
