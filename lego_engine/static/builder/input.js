// Dragging, clicking and scrolling in the view, and the keyboard.
import {add, sub, mul, dot, apply} from "./math.js";

export function createInput(root, canvas, {state, view, say, run, actions, button, intersect, displayed,
                                           followers, editing, picking, jointing, choosePiece, settle,
                                           select, eyedropper, propose, drop, render}) {
  let grab = null;  // A part held by the pointer.
  // The proposed part, or the marked one, can be dragged.
  function hold(point) {
    if (state.busy || picking() || state.jointOn) return null;
    const hit = intersect(point);
    if (!hit || !(hit.proposal || editing() && hit.id === state.marked)) return null;
    return {at: hit.point, part: hit.proposal ? state.ghost : displayed(state.pieces.find(piece => piece.id === state.marked)),
            ghost: Boolean(hit.proposal), ids: new Set(hit.proposal ? [] : [state.marked, ...followers()])};
  }
  // Where the held part would be with the pointer here. On top of a surface it
  // rests on it; in the open it stays at the height where it was taken.
  function dragTo(point) {
    const {at, part, ids} = grab;
    const hit = intersect(point, ids);
    let to = hit?.point;
    if (!to) {
      const {origin, ray} = view.sight(point);
      const along = Math.abs(ray[1]) > 0.2 ? (at[1] - origin[1]) / ray[1] : dot(sub(at, origin), ray);
      to = add(origin, mul(ray, along));
    }
    const delta = sub(to, at);
    if (hit && hit.normal[1] > 0.7) {
      const heights = [0, 1, 2, 3, 4, 5, 6, 7].map(corner =>
        add(apply(part.turn, [0, 1, 2].map(i => corner >> i & 1 ? part.mesh.hi[i] : part.mesh.lo[i])), part.offset)[1]);
      delta[1] = to[1] - Math.min(...heights);
    }
    return {ids, ghost: grab.ghost, delta};
  }
  function release() {
    grab = null; state.drag = null;
    canvas.classList.remove("dragging");
    render();
  }

  const points = new Map();
  let pressed = null;
  const distance = () => { const [a, b] = [...points.values()]; return Math.hypot(a[0]-b[0], a[1]-b[1]); };
  canvas.addEventListener("pointerdown", e => {
    if (points.size >= 2 || (e.pointerType === "mouse" && e.button !== 0)) return;
    canvas.setPointerCapture(e.pointerId);
    points.set(e.pointerId, [e.clientX, e.clientY]);
    pressed = points.size === 1 ? [e.clientX, e.clientY] : null;
    if (points.size === 1) grab = e.shiftKey ? null : hold(pressed);
    else if (grab) release();  // A second finger zooms instead.
  });
  canvas.addEventListener("pointermove", e => {
    const old = points.get(e.pointerId);
    if (!old) return;
    if (pressed && Math.hypot(e.clientX-pressed[0], e.clientY-pressed[1]) < 6) return;
    pressed = null;
    const before = points.size === 2 ? distance() : 0;
    points.set(e.pointerId, [e.clientX, e.clientY]);
    if (points.size === 2) { if (before > 0) view.magnify(distance()/before); }
    else if (grab) { state.drag = dragTo([e.clientX, e.clientY]); canvas.classList.add("dragging"); render(); }
    else (e.shiftKey ? view.pan : view.orbit)(e.clientX-old[0], e.clientY-old[1]);
  });
  canvas.addEventListener("pointerup", e => {
    const down = points.delete(e.pointerId), dropped = state.drag;
    grab = null;
    canvas.classList.remove("dragging");
    if (down && dropped) run(() => drop(dropped)).finally(release);
    else if (down && pressed) {
      const hit = intersect([e.clientX, e.clientY]);
      if (!hit) say("Klicka på en monterad del.");
      else if (picking()) { eyedropper(false); select(hit.part, hit.colour); }
      else if (editing()) {
        // Pressing the part being changed leaves the change as it is.
        if (hit.id !== state.marked) run(async () => { await settle(); await choosePiece(hit.id); });
      }
      // A click on the proposal mounts it; anywhere else moves the proposal there.
      else run(() => hit.proposal ? actions.place() : propose(hit));
    }
    pressed = null;
  });
  for (const event of ["pointercancel", "lostpointercapture"])
    canvas.addEventListener(event, e => { if (points.delete(e.pointerId) && grab) release(); });
  canvas.addEventListener("wheel", e => { e.preventDefault(); view.magnify(Math.exp(-e.deltaY*0.001)); }, {passive: false});
  const usable = name => !button(name).disabled && !button(name).hidden && !button(name).closest("[hidden]");
  document.addEventListener("keydown", e => {
    const open = root.querySelector("details.menu[open]");
    if (e.key === "Escape" && open) { e.preventDefault(); open.open = false; return; }
    if (e.target.closest("input, select, textarea, a, button, summary") || e.altKey || e.metaKey) return;
    let name = null;
    const arrows = {ArrowLeft: ["left", -24, 0], ArrowRight: ["right", 24, 0], ArrowUp: ["away", 0, -24], ArrowDown: ["near", 0, 24]};
    if (e.ctrlKey) { if (e.key.toLowerCase() === "z") name = "undo"; }
    else if (arrows[e.key]) {
      // The arrows move the proposed or marked part; with Shift, or nothing to move, they turn the view.
      const [move, dx, dy] = arrows[e.key];
      if (e.shiftKey || !usable(move)) { e.preventDefault(); view.orbit(dx, dy); return; }
      name = move;
    }
    else if (e.key === "+" || e.key === "=") view.magnify(1.2);
    else if (e.key === "-") view.magnify(1/1.2);
    else if (/^[1-6]$/.test(e.key)) view.look(Object.keys(view.VIEWS)[e.key - 1]);
    else if (e.key === "Escape" && picking()) name = "pick";
    else if (e.key === "Escape" && jointing()) name = "joint";
    else if (state.tool === "slide" && (e.key === "Escape" || e.key === "," || e.key === "."))
      name = {Escape: "slide", ",": "slideback", ".": "slideforward"}[e.key];
    else name = {l: "joint", L: "joint", g: "slide", G: "slide", ",": "turnback", ".": "turnforward", i: "pick", I: "pick", PageUp: "up", PageDown: "down", Delete: "remove", Backspace: "remove", r: "rotateright", R: "rotateleft", t: "tipup", T: "tipdown", Enter: "place", Escape: "cancel", Home: "reset"}[e.key];
    // A hidden or disabled tool's key does nothing.
    if (name && usable(name)) { e.preventDefault(); run(actions[name]); }
  });
}
