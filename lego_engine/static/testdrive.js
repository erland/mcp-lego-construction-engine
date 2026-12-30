/* Test drive: choose what stands still, click a part and drag it through its movement. */
import {flip, sceneTurn} from "./builder/math.js";
import {createView} from "./builder/view.js";
import {createApi} from "./builder/api.js";

(async () => {
  const root = document.querySelector("#test-drive");
  if (!root) return;
  const canvas = root.querySelector("#drive-canvas");
  const status = root.querySelector("#drive-status");
  const choose = root.querySelector("#drive-fixed");
  const run = root.querySelector("#drive-run");
  const slider = root.querySelector("#drive-slider");
  const output = root.querySelector("#drive-value");
  const say = message => { status.textContent = message; };
  let pieces = [], revision = null, front = [0, 0, 1];
  const fixed = new Set();
  let choosing = false, busy = false;
  let motion = null;  // The frames of the driven part, each with the pieces that moved.
  let driven = null;  // The part being driven.
  let waiting = null;  // {piece, among}: a part with several joints, until one is picked.
  let blocking = new Set();  // What stops the movement where the slider now stands.

  const moved = () => motion?.frames[Number(slider.value)].pieces || {};
  const shown = () => pieces.flatMap(piece => moved()[piece.id] || [piece]);
  // Orange is the driven part, cyan what stands still while that is being chosen
  // and what is in the way at an end of the movement.
  const style = piece => piece.id === driven ? 2
    : Number(choosing ? fixed.has(piece.id) : blocking.has(piece.id) || waiting?.among.has(piece.id) || false);
  const view = createView(canvas, {say, scene: () => ({solid: shown().map(piece => [piece, style(piece)]), faded: []}),
                                   pieces: shown, front: () => front});
  if (!view) return;
  const {call, mesh} = createApi(root, {revision: () => revision, loadMesh: view.loadMesh});
  const instance = async (id, part, colour, row) => ({id, part, colour, mesh: await mesh(row.mesh, colour),
                                                      turn: sceneTurn(row.rotation), offset: flip(row.position)});

  function prompt() {
    say(choosing ? `Klicka på delarna som står still (${fixed.size} valda). Tryck på knappen igen när du är klar.`
      : fixed.size ? "Klicka på den del du vill dra i, till exempel ratten eller ett hjul."
      : "Välj först vad som står still, till exempel chassit.");
  }
  function stop() {
    motion = null; driven = null; waiting = null; blocking = new Set();
    run.hidden = true;
    delete canvas.dataset.frames;
  }
  function place() {
    const frame = motion.frames[Number(slider.value)];
    output.textContent = motion.drive === "turn" ? `${frame.value}°` : `${Math.round(frame.value / 20 * 100) / 100} studs`;
    canvas.dataset.value = frame.value;
    const end = Number(slider.value) === 0 ? motion.stopped.backward
      : Number(slider.value) === motion.frames.length - 1 ? motion.stopped.forward : null;
    blocking = new Set(end?.instance_ids || []);
    say(end ? `Stopp: ${end.message}.` : "Dra i reglaget. Klicka på en annan del för att dra i den i stället.");
    view.render();
  }
  async function start(piece, on) {
    busy = true;
    canvas.dataset.busy = "true";
    stop();
    driven = piece;
    view.render();
    say("Räknar ut rörelsen…");
    try {
      const found = await (await call("/motion", {piece, on: on || "", fixed: [...fixed].join(",")})).json();
      if (found.refused) {
        if (found.refused === "several_joints") waiting = {piece, among: new Set(found.instance_ids)};
        else driven = null;
        say(found.message);
        return;
      }
      const colours = new Map(pieces.map(each => [each.id, each]));
      found.frames = await Promise.all(found.frames.map(async frame => ({value: frame.value,
        pieces: Object.fromEntries(await Promise.all(Object.entries(frame.pieces).map(async ([id, rows]) =>
          [id, await Promise.all(rows.map(row => instance(id, colours.get(id).part, colours.get(id).colour, row)))])))})));
      motion = found;
      if (motion.frames.length < 2) {
        const end = motion.stopped.forward || motion.stopped.backward;
        blocking = new Set(end?.instance_ids || []);
        say(`Delen går inte att röra: ${end?.message || "inget rör sig"}.`);
        motion = null;
        return;
      }
      slider.max = motion.frames.length - 1;
      slider.value = motion.start;
      run.hidden = false;
      canvas.dataset.frames = motion.frames.length;
      place();
    } catch (error) {
      driven = null;
      say(error.message);
    } finally {
      busy = false;
      delete canvas.dataset.busy;
      view.render();
    }
  }
  function click(point) {
    if (busy) return;
    const hit = view.intersect(point, shown());
    if (!hit) return;
    if (choosing) {
      if (!fixed.delete(hit.id)) fixed.add(hit.id);
      canvas.dataset.fixed = fixed.size;
      prompt(); view.render();
    } else if (!fixed.size) prompt();
    else if (waiting?.among.has(hit.id)) start(waiting.piece, hit.id);
    else start(hit.id);
  }

  choose.addEventListener("click", () => {
    if (busy) return;
    choosing = !choosing;
    choose.setAttribute("aria-pressed", String(choosing));
    choose.textContent = choosing ? "Klar" : "Välj vad som står still";
    stop(); prompt(); view.render();
  });
  slider.addEventListener("input", () => { if (motion) place(); });
  root.querySelector("#drive-reset").addEventListener("click", () => { view.frame(); view.updateDepth(); view.render(); });

  // A tap picks a part, a drag turns the view and two fingers zoom.
  const points = new Map();
  let travelled = 0;
  const spread = () => { const [a, b] = [...points.values()]; return Math.hypot(a[0]-b[0], a[1]-b[1]); };
  canvas.addEventListener("pointerdown", e => {
    if (points.size >= 2 || (e.pointerType === "mouse" && e.button !== 0)) return;
    canvas.setPointerCapture(e.pointerId);
    if (!points.size) travelled = 0;
    points.set(e.pointerId, [e.clientX, e.clientY]);
  });
  canvas.addEventListener("pointermove", e => {
    const old = points.get(e.pointerId);
    if (!old) return;
    const before = points.size === 2 ? spread() : 0;
    points.set(e.pointerId, [e.clientX, e.clientY]);
    travelled += Math.hypot(e.clientX - old[0], e.clientY - old[1]);
    if (points.size === 2) { if (before > 0) view.magnify(spread() / before); travelled += 100; }
    else view.orbit(e.clientX - old[0], e.clientY - old[1]);
  });
  canvas.addEventListener("pointerup", e => {
    if (points.delete(e.pointerId) && !points.size && travelled < 6) click([e.clientX, e.clientY]);
  });
  for (const event of ["pointercancel", "lostpointercapture"])
    canvas.addEventListener(event, e => points.delete(e.pointerId));
  canvas.addEventListener("wheel", e => { e.preventDefault(); view.magnify(Math.exp(-e.deltaY*0.001)); }, {passive: false});
  new ResizeObserver(() => view.render()).observe(canvas);

  try {
    const saved = await (await call("/state")).json();
    revision = saved.revision;
    front = flip(saved.front);
    pieces = await Promise.all(saved.pieces.map(piece => instance(piece.id, piece.part_id, piece.color, piece)));
    for (const id of saved.mechanism?.fixed || []) fixed.add(id);
    canvas.dataset.fixed = fixed.size;
    view.frame(); view.updateDepth(); view.render();
    prompt();
    canvas.dataset.ready = "true";
  } catch (error) { say(error.message); }
})();
