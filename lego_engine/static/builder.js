/* Manual building: parts are drawn as instances of one mesh per part and colour. */
import {add, sub, flip, sceneTurn, apply, inverse, turnKey, quarterTurn} from "./builder/math.js";
import {createView} from "./builder/view.js";
import {createApi} from "./builder/api.js";
import {createParts} from "./builder/parts.js";
import {createPlaces} from "./builder/places.js";
import {createInput} from "./builder/input.js";
import {createMoving} from "./builder/moving.js";

(() => {
  const root = document.querySelector("#builder");
  if (!root) return;
  const fold = root.querySelector("#part-fold");  // Makes room for the view on a narrow screen.
  fold.addEventListener("click", () => {
    const folded = fold.parentElement.classList.toggle("folded");
    fold.setAttribute("aria-expanded", String(!folded));
    fold.textContent = folded ? "Delar ▴" : "Delar ▾";
  });
  const canvas = root.querySelector("#build-canvas");
  const status = root.querySelector("#build-status");
  const colourSelect = root.querySelector("#colour");
  const pieceColour = root.querySelector("#piece-colour");
  const partPanel = root.querySelector("#part-panel");
  const button = name => root.querySelector(`[data-action="${name}"]`);
  const moveActions = ["left", "right", "away", "near", "up", "down",
    "rotateleft", "rotateright", "tipup", "tipdown"];
  const say = message => { status.textContent = message; };
  const alone = root.querySelector("#alone input");
  // What is mounted, proposed and marked.
  const state = {
    pieces: [], revision: null, busy: false,
    selected: null,  // The part chosen in the list.
    ghost: null,  // The proposed part.
    marked: null,  // The mounted part being changed.
    pending: null,  // Its new place and colour, shown but not yet saved.
    joints: [], jointOn: null, joining: null,  // What the marked part can turn about.
    mechanism: {},  // What stands still or slides.
    tool: null,  // The open movement tool: "joint", "slide", "bend" or "aim".
    axle: null,  // An axle that reaches a joint just aimed.
    chain: null,  // The parts that turn with the marked one, while they are shown.
    loose: false,  // Whether the chosen part is placed without having to touch anything.
    carried: [],  // The parts that would follow the marked one.
    drag: null,  // Where a part held by the pointer is being dragged.
    front: [0, 0, 1],  // Towards the model's front, in the scene.
  };

  // What to draw: the mounted parts, then whatever is proposed or moving.
  function scene() {
    const lifted = piece => state.drag?.ids.has(piece.id);
    const shown = state.pieces.map(displayed);
    const style = piece => piece.id === state.marked ? 2
      : state.chain ? state.chain.ids.has(piece.id)
      : piece.id === state.jointOn || !state.jointOn && !alone.checked && state.carried.includes(piece.id);
    const shifted = part => ({...part, offset: add(part.offset, state.drag.delta)});
    // The part being placed is shown as a marked one is.
    const faded = shown.filter(lifted).map(piece => [shifted(piece), style(piece)]);
    if (state.ghost) faded.push([state.drag?.ghost ? shifted(state.ghost) : state.ghost, 2]);
    // With a drive train shown, everything outside it fades into the background.
    const outside = piece => Boolean(state.chain) && !state.chain.ids.has(piece.id);
    faded.push(...shown.filter(piece => !lifted(piece) && outside(piece)).map(piece => [piece, -1]));
    return {solid: shown.filter(piece => !lifted(piece) && !outside(piece)).map(piece => [piece, style(piece)]), faded};
  }
  const view = createView(canvas, {say, scene, pieces: () => state.pieces, front: () => state.front});
  if (!view) return;
  const render = () => view.render();
  // The part under a point on the screen, among those not skipped.
  function intersect(point, skip = null) {
    const placed = state.pieces.map(displayed);
    const shown = skip ? placed.filter(piece => !skip.has(piece.id))
      : state.ghost ? [...placed, {...state.ghost, proposal: true}] : placed;
    return view.intersect(point, shown);
  }
  const {call, mesh} = createApi(root, {revision: () => state.revision, loadMesh: view.loadMesh});
  const followers = () => alone.checked ? [] : state.carried;
  // A piece as the state.pending change shows it: followers move rigidly with the part.
  function displayed(piece) {
    if (!state.pending) return piece;
    const own = piece.id === state.marked;
    if (own && state.pending.mesh) piece = {...piece, mesh: state.pending.mesh};
    if (!state.pending.candidate || !own && !followers().includes(piece.id)) return piece;
    const from = state.pieces.find(each => each.id === state.marked);
    const turn = sceneTurn(state.pending.candidate.rotation), offset = flip(state.pending.candidate.position);
    if (own) return {...piece, turn, offset};
    const carry = v => apply(turn, inverse(from.turn, v));
    const columns = [0, 1, 2].map(column => carry([piece.turn[column], piece.turn[3 + column], piece.turn[6 + column]]));
    return {...piece, turn: [0, 1, 2].flatMap(row => columns.map(column => column[row])),
            offset: add(offset, carry(sub(piece.offset, from.offset)))};
  }
  function select(part, colour) {
    cancel();
    mark_piece(null);
    state.selected = part;
    eyedropper(false);
    showMode();
    if (colour !== undefined) {
      const value = String(colour);
      if (![...colourSelect.options].some(option => option.value === value))
        colourSelect.add(new Option(parts.swatch(value), value));
      if (colourSelect.value !== value) { colourSelect.value = value; parts.paintList(); }
    }
    parts.mark();
    parts.refreshColours().catch(error => say(error.message));
    say(state.pieces.length ? "Klicka på den del du vill bygga på." : "Tryck på Montera första delen.");
    canvas.focus({preventScroll: true});
  }
  function eyedropper(on) {
    button("pick").setAttribute("aria-pressed", String(on));
    canvas.classList.toggle("picking", on || editing());
  }
  const picking = () => button("pick").getAttribute("aria-pressed") === "true";
  const jointing = () => button("joint").getAttribute("aria-pressed") === "true";
  // A part chosen in the list is being built with; otherwise mounted parts are changed.
  const editing = () => !state.selected;
  const moving = createMoving(root, canvas, {state, button, say, call, commit, settle, cancel, load,
                                             editing, render, tellCarried});
  // The same buttons move a proposed part, or the marked one.
  function enableMoves() {
    const on = editing() ? Boolean(state.marked) : Boolean(state.ghost);
    moveActions.forEach(name => { button(name).disabled = !on; });
    button("place").disabled = !state.ghost && !state.pending;
    button("cancel").disabled = !state.ghost && !state.pending && !state.selected && !state.marked;
  }
  // The row under the view shows the chosen part; the tools for a mounted part
  // give way while a new one is being placed.
  function showMode() {
    for (const tool of [button("joint"), button("fixed"), button("slide"), button("remove"), alone.parentElement])
      tool.hidden = !editing();
    showChain();
    button("loose").hidden = editing() || !state.selected || !state.pieces.length;
    button("loose").setAttribute("aria-pressed", String(state.loose));
    moving.show();
    canvas.classList.toggle("picking", editing() || picking());
    enableMoves();
  }
  // Put the chosen part back and return to changing the model.
  function stopBuilding() {
    cancel();
    state.selected = null;
    state.loose = false;
    mark_piece(null);
    parts.mark();
    eyedropper(false);
    showMode();
  }
  const idle = () => state.pieces.length ? "Klicka på en del för att ändra den, eller välj en ny del i listan."
    : "Välj en del och montera den första.";
  // Which parts a gear, worm or rack turns or is turned by; nothing for other parts.
  function meshNote(piece) {
    if (!piece.meshes) return "";
    const counts = new Map();
    for (const id of piece.meshes) {
      const part = state.pieces.find(each => each.id === id)?.part;
      if (part) counts.set(part, (counts.get(part) || 0) + 1);
    }
    const names = [...counts].map(([part, count]) => count > 1 ? `${part} ×${count}` : part);
    return names.length ? ` · i ingrepp med ${names.join(", ")}` : " · inget ingrepp";
  }
  // The button and the count for the drive train of the marked part.
  function showChain() {
    const piece = editing() ? state.pieces.find(each => each.id === state.marked) : null;
    button("drive").hidden = !piece?.drivable;
    button("drive").setAttribute("aria-pressed", String(Boolean(state.chain)));
    canvas.dataset.chain = state.chain ? state.chain.ids.size : "";
    const note = root.querySelector("#drive-note");
    note.hidden = !state.chain;
    note.textContent = state.chain?.note || "";
  }
  function hideChain() {
    state.chain = null;
    showChain();
  }
  async function findChain() {
    const piece = state.marked;
    const found = await (await call(`/drive?${new URLSearchParams({piece})}`)).json();
    if (piece !== state.marked) return;
    const count = (number, one, many) => number ? `${number} ${number === 1 ? one : many}` : "";
    state.chain = {ids: new Set(found.instance_ids), note: "Drivkedja: " + (found.instance_ids.length === 1
      ? "bara delen själv" : [count(found.gears, "kugghjul", "kugghjul"), count(found.axles, "axel", "axlar"),
                              count(found.others, "annan del", "andra delar")].filter(Boolean).join(", "))};
    showChain();
    render();
  }
  function mark_piece(id) {
    if (id !== state.marked) state.chain = null;
    moving.marked(id);
    button("remove").disabled = !state.marked;
    canvas.dataset.marked = state.marked || "";
    showChain();
    const piece = state.pieces.find(each => each.id === state.marked);
    pieceColour.disabled = true;
    if (!piece) {
      pieceColour.request = (pieceColour.request || 0) + 1;
      pieceColour.replaceChildren();
    }
    parts.describe(root.querySelector("#edited"), piece?.part, piece?.colour, piece ? `Vald del: ${piece.part}${piece.loose ? " (lös)" : ""}${meshNote(piece)}` : "");
    if (piece) {
      parts.offerColours(pieceColour, piece.part, piece.colour).catch(error => say(error.message));
      state.joining = moving.findJoints(id).catch(error => say(error.message));
    }
    enableMoves();
    render();
  }
  function tellCarried() {
    if (state.carried.length && !alone.checked && !state.jointOn)
      say(`${state.carried.length === 1 ? "En del" : `${state.carried.length} delar`} hänger på den markerade och följer med.`);
  }
  alone.addEventListener("change", () => {
    const dropped = state.pending?.candidate;
    if (dropped) discard();  // The new place was checked for the other choice.
    places.reset();  // The places differ with and without followers.
    render(); tellCarried();
    if (dropped) say("Flytten avbröts eftersom valet ändrades.");
  });
  function discard() {
    state.pending = null;
    delete canvas.dataset.pending;
    enableMoves();
    const piece = state.pieces.find(each => each.id === state.marked);
    if (piece) pieceColour.value = String(piece.colour);
    render();
  }
  // Keep a change as long as it differs from the saved part.
  function change(fields) {
    state.pending = {candidate: null, colour: null, mesh: null, ...state.pending, ...fields};
    if (!state.pending.candidate && state.pending.colour === null) { discard(); return; }
    canvas.dataset.pending = state.pending.candidate ? state.pending.candidate.position.map(v => Math.round(v*100)/100).join(",") : "colour";
    enableMoves();
    render();
    say("Montera sparar ändringen, Avbryt återställer delen.");
  }
  // Save the state.pending change of the state.marked part, as moving on does.
  async function confirm() {
    const {candidate, colour} = state.pending, piece = state.marked;
    if (candidate) await commit("/move", moveFields(candidate), "Delen är flyttad.");
    if (colour !== null) await commit("/colour", {piece, color: colour}, candidate ? "Delen är ändrad." : "Färgen är bytt.");
  }
  const moveFields = candidate => ({piece: state.marked, alone: alone.checked ? 1 : 0,
    position: candidate.position.join(","), rotation: candidate.rotation.join(",")});
  async function choosePiece(id) {
    if (await moving.takes(id)) return;
    cancel();
    mark_piece(id);
    say("Flytta eller vrid den markerade delen, byt färg eller ta bort den.");
  }
  async function mountProposal() {
    const candidate = state.ghost.candidate;
    if (candidate.loose)
      await commit("/loose", {part: state.selected, color: colourSelect.value, position: candidate.position.join(","),
                              rotation: candidate.rotation.join(",")}, "Delen är löst placerad.");
    else await commit("/add", {placement: candidate.id}, "Delen är monterad.");
  }
  // A proposed part is mounted as soon as the user moves on to something else.
  async function settle() {
    if (state.ghost) await mountProposal();
    else if (state.pending) await confirm();
  }

  async function load() {
    const saved = await (await call("/state")).json();
    state.pieces = await Promise.all(saved.pieces.map(async piece => ({
      id: piece.id, shock: piece.shock, bend: piece.bend, meshes: piece.meshes_with, drivable: piece.drivable, part: piece.part_id, colour: piece.color, shape: piece.mesh, loose: Boolean(piece.loose),
      mesh: await mesh(piece.mesh, piece.color),
      turn: sceneTurn(piece.rotation), offset: flip(piece.position)})));
    state.revision = saved.revision;
    state.drag = null;  // The new positions replace the dragged preview.
    state.front = flip(saved.front);
    state.mechanism = saved.mechanism || {};
    view.updateDepth();
    button("seed").hidden = state.pieces.length > 0;
    button("undo").disabled = !state.pieces.length;
    ["worldleft", "worldright", "worldup", "worlddown"].forEach(name => { button(name).disabled = !state.pieces.length; });
    const ids = new Set(state.pieces.map(piece => piece.id));
    canvas.dataset.pieces = ids.size;
    state.chain = null;  // The model changed, so the drive train may have too.
    if (state.marked) mark_piece(ids.has(state.marked) ? state.marked : null);
  }
  function cancel() {
    state.ghost = null; state.pending = null; places.reset();
    delete canvas.dataset.pending;
    enableMoves();
    delete canvas.dataset.ghost;
    render();
  }
  function show(candidate) {
    state.ghost = {...state.ghost, candidate, turn: sceneTurn(candidate.rotation), offset: flip(candidate.position)};
    state.drag = null;
    enableMoves();
    canvas.dataset.ghost = candidate.id;
    canvas.dataset.position = candidate.position.map(v => Math.round(v*100)/100).join(",");
    canvas.dataset.turn = turnKey(candidate);
    render();
    say(candidate.loose ? "Löst förslag. Flytta, vrid eller tippa det. Det monteras när du går vidare."
        : "Förslag visas. Flytta, vrid eller tippa det. Det monteras när du går vidare." +
          (places.complete() ? "" : " Alla positioner här har inte prövats."));
  }
  const parts = createParts(root, {state, call, mesh, thumbnail: view.thumbnail, run,
    choose: (part, colour) => {
      if (!state.ghost && !state.pending) select(part, colour);
      else run(async () => { await settle(); select(part, colour); });
    }});
  const places = createPlaces({state, call, mesh, view, say, editing, alone, cancel, show, change,
                               moveFields, colour: () => colourSelect.value});
  async function commit(path, fields, message) {
    await call(path, fields);
    const restore = path === "/move" ? places.keep() : null;
    cancel();
    if (restore) restore();
    await load();
    await state.joining;  // Which parts follow decides whether the places still hold.
    render();
    if (path !== "/move" && parts.filtersStock()) {  // Stock counts have changed.
      await parts.listParts(parts.pages());
      await parts.refreshColours();
    }
    say(message);
  }
  // A quarter turn of everything, about the vertical or the axis across the screen.
  async function turnModel(tip, sign) {
    await settle();
    const {right} = view.camera();
    const across = Math.abs(right[0]) >= Math.abs(right[2]) ? [Math.sign(right[0]), 0, 0] : [0, 0, Math.sign(right[2])];
    const turn = quarterTurn([1, 0, 0, 0, 1, 0, 0, 0, 1], tip ? across : [0, 1, 0], sign);
    mark_piece(null);
    await commit("/turn-model", {rotation: sceneTurn(turn).join(",")}, "Hela modellen är vriden.");
    view.frame(); view.updateDepth(); render();
  }
  const actions = {
    ...moving.actions,
    left: () => places.step("left"), right: () => places.step("right"),
    away: () => places.step("away"), near: () => places.step("near"),
    up: () => places.step("up"), down: () => places.step("down"),
    rotateleft: () => places.rotate(false, -1), rotateright: () => places.rotate(false, 1),
    tipup: () => places.rotate(true, -1), tipdown: () => places.rotate(true, 1),
    // Mounting finishes the job: nothing stays chosen or marked.
    place: async () => {
      if (state.ghost) {
        await mountProposal();
        stopBuilding();
      } else {
        await confirm();
        mark_piece(null);
      }
    },
    // Drops the proposal or the change, and lets go of the part.
    cancel: async () => {
      stopBuilding();
      say(idle());
    },
    // With a part still only proposed, undo just takes the proposal away.
    undo: async () => {
      if (state.ghost) { cancel(); say("Förslaget togs bort."); return; }
      if (state.pending) { discard(); say("Ändringen är avbruten."); return; }
      await commit("/undo", {}, "Senaste ändringen är ångrad.");
    },
    seed: async () => {
      if (!state.selected) { say("Välj en del först."); return; }
      await commit("/seed", {part: state.selected, color: colourSelect.value}, "Första delen är monterad.");
      stopBuilding();
      view.frame(); view.updateDepth(); render();
    },
    reset: async () => { view.frame(); view.updateDepth(); render(); },
    remove: async () => {
      discard();
      await commit("/remove", {piece: state.marked}, "Delen är borttagen. Klicka på nästa att ändra.");
    },
    loose: async () => {
      cancel();
      state.loose = !state.loose;
      enableMoves();
      say(state.loose ? "Klicka där delen ska ligga. Den behöver inte sitta fast."
                      : "Klicka på den del du vill bygga på.");
    },
    drive: async () => {
      if (state.chain) { hideChain(); render(); say("Drivkedjan visas inte längre."); return; }
      await settle();
      await findChain();
      say("Allt som vrids tillsammans med delen lyser. Resten är nedtonat.");
    },
    worldleft: () => turnModel(false, -1), worldright: () => turnModel(false, 1),
    worldup: () => turnModel(true, -1), worlddown: () => turnModel(true, 1),
    pick: async () => {
      await settle();
      eyedropper(!picking());
      say(picking() ? "Klicka på en monterad del för att välja samma del och färg." : "Pipetten är avstängd.");
    },
  };
  async function run(work) {
    if (state.busy) return;
    state.busy = true;
    root.dataset.busy = "true";  // The browser tests wait for this to clear.
    // Quick work shows nothing, so the view does not flicker.
    const slow = setTimeout(() => root.classList.add("is-working"), 150);
    try { await work(); }
    catch (error) {
      if (error.status === 409) {
        cancel();
        try { await load(); render(); say("Modellen har ändrats på annat håll och har laddats om."); }
        catch (again) { say(again.message); }
      } else say(error.message);
    } finally {
      clearTimeout(slow);
      root.classList.remove("is-working");
      state.busy = false;
      delete root.dataset.busy;
    }
  }
  root.querySelectorAll("[data-action]").forEach(element =>
    element.addEventListener("click", e => {
      // A pointer click must not leave the button swallowing the arrow keys.
      if (e.detail > 0) canvas.focus({preventScroll: true});
      run(actions[element.dataset.action]);
    }));
  // A menu closes when something is chosen in it or somewhere else is pressed.
  const menus = root.querySelectorAll("details.menu");
  document.addEventListener("pointerdown", e => menus.forEach(menu => { if (!menu.contains(e.target)) menu.open = false; }));
  root.querySelectorAll(".choices button").forEach(element => element.addEventListener("click",
    () => { element.closest("details").open = false; }));
  root.querySelectorAll("[data-view]").forEach(element => element.addEventListener("click", e => {
    if (e.detail > 0) canvas.focus({preventScroll: true});
    view.look(element.dataset.view);
  }));
  createInput(root, canvas, {state, view, say, run, actions, button, intersect, displayed, followers,
    editing, picking, jointing, choosePiece, settle, select, eyedropper,
    propose: places.propose, drop: places.drop, render});

  pieceColour.addEventListener("change", () => {
    if (state.selected) {  // The colour of the part being built with.
      colourSelect.value = pieceColour.value;
      colourSelect.dispatchEvent(new Event("change"));
      return;
    }
    const piece = state.pieces.find(each => each.id === state.marked);
    if (state.busy) { pieceColour.value = String(state.pending?.colour ?? piece.colour); return; }
    run(async () => {
      const value = pieceColour.value, same = value === String(piece.colour);
      change({colour: same ? null : value, mesh: same ? null : await mesh(piece.shape, value)});
    });
  });
  // A new colour keeps the proposed part where it is.
  colourSelect.addEventListener("change", () => {
    const proposed = state.ghost?.candidate;
    if (!state.selected) { parts.paintList(); return; }
    cancel(); parts.mark(); parts.paintList(); say("Klicka på den del du vill bygga på.");
    if (proposed) run(async () => {
      const geometry = await mesh(state.selected, colourSelect.value);
      const same = proposed.loose ? proposed : await places.again(proposed);
      if (same) { state.ghost = {mesh: geometry}; show(same); }
    });
  });
  // Leaving the page must not lose the proposed part either.
  root.parentElement.querySelectorAll("a[href]").forEach(link => link.addEventListener("click", e => {
    if (!state.ghost && !state.pending || e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    run(async () => { await settle(); location.assign(link.href); });
  }));
  new ResizeObserver(render).observe(canvas);
  canvas.addEventListener("webglcontextlost", e => { e.preventDefault(); say("3D-visningen avbröts. Ladda om sidan."); });
  showMode();
  run(async () => {
    await load();
    view.frame(); view.updateDepth(); render();
    await parts.start();
    say(idle());
    canvas.dataset.ready = "true";
  });
})();
