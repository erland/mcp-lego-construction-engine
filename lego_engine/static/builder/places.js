// Verified places for the part being proposed or moved, and the steps between them.
import {add, sub, mul, dot, cross, length, flip, sceneTurn, apply, middle, turnKey, quarterTurn} from "./math.js";

export function createPlaces({state, call, mesh, view, say, editing, colour,
                              alone, cancel, show, change, moveFields}) {
  let pool = new Map(), focus = null, complete = true;
  // Places found for a mounted part stay usable while it and its followers are the same.
  const movers = () => editing() ? [state.marked, alone.checked, ...state.carried].join() : "";
  let pooled = "";
  // With a rotation only the places nearest the point are sought, as for a drag.
  async function search(point, rotation = null) {
    if (pooled !== movers()) { pool = new Map(); pooled = movers(); }
    const [x, y, z] = flip(point);
    const dragged = rotation ? {rotation: rotation.join(",")} : {};
    const result = await (await (editing()
      ? call("/move-search", {piece: state.marked, alone: alone.checked ? 1 : 0, x, y, z, ...dragged})
      : call("/search", {part: state.selected, color: colour(), x, y, z, ...dragged}))).json();
    // After a partial search the next step must look again.
    focus = result.partial ? null : point;
    complete = result.partial || result.complete;
    for (const candidate of result.candidates) pool.set(candidate.id, candidate);
    return result;
  }
  async function propose(hit) {
    if (!state.selected) { say("Välj en del först."); return; }
    cancel();
    say("Söker placeringar…");
    const geometry = await mesh(state.selected, colour());
    const result = await search(hit.point);
    if (!pool.size) {
      say(result.reason === "inventory" ? "Delen är slut i dellistan." : "Ingen verifierad placering just där.");
      return;
    }
    // Prefer the side of the surface that was clicked.
    const score = c => length(sub(middle(c), hit.point)) + (dot(sub(middle(c), hit.point), hit.normal) < 0 ? 1000 : 0);
    state.ghost = {mesh: geometry};
    show([...pool.values()].sort((a, b) => score(a) - score(b))[0]);
  }
  function direction(name) {
    if (name === "up" || name === "down") return [0, name === "up" ? 1 : -1, 0];
    const {right} = view.camera();
    const side = Math.abs(right[0]) >= Math.abs(right[2]) ? [Math.sign(right[0]), 0, 0] : [0, 0, Math.sign(right[2])];
    const away = cross([0, 1, 0], side);
    return {right: side, left: mul(side, -1), away, near: mul(away, -1)}[name];
  }
  // Where the part being moved is now: the proposal, or the state.marked part itself.
  function current() {
    if (!editing()) return state.ghost.candidate;
    if (state.pending?.candidate) return state.pending.candidate;
    const piece = state.pieces.find(each => each.id === state.marked);
    const centre = mul(add(piece.mesh.lo, piece.mesh.hi), 0.5);
    return {position: flip(piece.offset), rotation: sceneTurn(piece.turn),
            center: flip(add(apply(piece.turn, centre), piece.offset))};
  }
  // Show a new place; in edit mode it is saved first when the user is done.
  async function take(candidate) {
    if (!editing()) { show(candidate); return; }
    // With other parts hanging on this one, ask whether they all fit first.
    if (state.carried.length) await call("/move", {...moveFields(candidate), dry_run: 1});
    const piece = state.pieces.find(each => each.id === state.marked);
    const home = length(sub(flip(piece.offset), candidate.position)) < 0.5
      && sceneTurn(piece.turn).every((v, i) => Math.abs(v - candidate.rotation[i]) < 1e-3);
    change({candidate: home ? null : candidate});
    if (home) say("Delen är tillbaka på sin plats.");
  }
  // Take the best place; one that the followers do not fit is passed over.
  async function takeFirst(choose, none) {
    let refusal = null;
    for (let attempt = 0; attempt < 4; attempt++) {
      const candidate = choose();
      if (!candidate) break;
      try { await take(candidate); return; }
      catch (error) {
        if (!editing() || error.status !== 400) throw error;
        refusal = error;
        pool.delete(candidate.id);
      }
    }
    say(refusal ? refusal.message : none);
  }
  function neighbour(here, way) {
    const from = middle(here), key = turnKey(here);
    let best = null, bestScore = Infinity;
    for (const candidate of pool.values()) {
      if (turnKey(candidate) !== key) continue;
      const delta = sub(middle(candidate), from), along = dot(delta, way);
      if (along < 1) continue;
      const aside = sub(delta, mul(way, along));
      // Sideways steps may climb or drop; vertical steps may shift a little.
      const score = way[1] ? along + 4*Math.hypot(aside[0], aside[2])
                           : along + 4*Math.hypot(aside[0], aside[2]) + 0.25*Math.abs(aside[1]);
      if (Math.hypot(aside[0], aside[2]) <= Math.max(10, along) && score < bestScore) { best = candidate; bestScore = score; }
    }
    return best;
  }
  async function step(name) {
    const here = current(), way = direction(name), from = middle(here);
    if (pooled !== movers()) focus = null;
    // A neighbour already found one stud or plate away needs no new search.
    const next = focus && length(sub(from, focus)) <= 40 ? neighbour(here, way) : null;
    const delta = next && sub(middle(next), from);
    const close = next && dot(delta, way) <= (way[1] ? 8.5 : 20.5)
      && length(sub(delta, mul(way, dot(delta, way)))) < 1;
    if (!close && (!focus || length(sub(from, focus)) > 10)) await search(from);
    let found = neighbour(here, way);
    for (let reach = 1; !found && reach <= 3; reach++) {
      await search(add(from, mul(way, reach * (way[1] ? 24 : 40))));
      found = neighbour(here, way);
    }
    await takeFirst(() => neighbour(here, way), "Ingen giltig position åt det hållet.");
  }
  // Turn about the vertical, or tip about the axis that runs across the screen.
  // A quarter turn that does not fit is passed over to the half turn; three
  // quarters would be a turn the other way, so it is not tried.
  async function rotate(tip, sign) {
    const here = current(), from = middle(here);
    if (!focus || length(sub(from, focus)) > 10) await search(from);
    const axis = tip ? direction("right") : [0, 1, 0];
    const facing = sceneTurn(here.rotation);
    const nearest = list => list.sort((a, b) => length(sub(middle(a), from)) - length(sub(middle(b), from)))[0];
    const fitting = () => {
      let target = facing;
      for (let quarter = 1; quarter <= 2; quarter++) {
        target = quarterTurn(target, axis, sign);
        const fits = [...pool.values()].filter(c => sceneTurn(c.rotation).every((v, i) => Math.abs(v - target[i]) < 1e-3));
        if (fits.length) return nearest(fits);
      }
      // A part on a tilted surface has no upright quarter turns; step through what fits.
      if (tip || !facing.some(v => Math.abs(v - Math.round(v)) > 1e-3)) return null;
      const keys = [...new Set([...pool.values()].map(turnKey))].sort();
      const next = keys[(keys.indexOf(turnKey(here)) + sign + keys.length) % keys.length];
      return keys.length > 1 ? nearest([...pool.values()].filter(c => turnKey(c) === next)) : null;
    };
    await takeFirst(fitting, tip
      ? "Delen går inte att tippa åt det hållet. Det krävs knoppar på sidan att fästa mot."
      : "Delen går inte att vrida åt det hållet här.");
  }
  // Put a dragged part on the valid place nearest to where it was let go.
  async function drop({delta}) {
    if (length(delta) < 4) return;
    const here = current(), target = add(middle(here), delta);
    say("Söker en plats…");
    const origin = add(flip(here.position), delta);
    const {partial} = await search(origin, here.rotation);
    focus = partial ? null : target;
    // Turned as before, a part is measured as the server ranks it: by its origin.
    const reach = c => turnKey(c) === turnKey(here)
      ? length(sub(flip(c.position), origin)) : length(sub(middle(c), target));
    const choose = () => {
      const close = [...pool.values()].filter(c => reach(c) <= 60);
      const unturned = close.filter(c => turnKey(c) === turnKey(here));
      return (unturned.length ? unturned : close).sort((a, b) => reach(a) - reach(b))[0] || null;
    };
    const best = choose();
    if (best && turnKey(best) === turnKey(here) && length(sub(best.position, here.position)) < 0.5) {
      say("Delen ligger kvar: närmaste giltiga plats är där den redan är.");
      return;
    }
    await takeFirst(choose, "Ingen giltig plats där du släppte delen.");
  }
  // A new proposal forgets the places found for the last one.
  function reset() { pool = new Map(); focus = null; complete = true; }
  // Places found for a moved part still hold after it is saved there.
  function keep() {
    const kept = {pool, focus};
    return () => { ({pool, focus} = kept); };
  }
  return {propose, step, rotate, drop, reset, keep, middle: () => focus,
          complete: () => complete,
          // The same place as a proposal made before, such as in another colour.
          async again(proposed) {
            await search(middle(proposed));
            return [...pool.values()].find(c => turnKey(c) === turnKey(proposed)
              && length(sub(middle(c), middle(proposed))) < 0.1);
          }};
}
