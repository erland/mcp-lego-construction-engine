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
  const turning = root.querySelector("#drive-turn");
  const playButton = root.querySelector("#drive-play");
  const output = root.querySelector("#drive-value");
  const overlay = root.querySelector("#drive-axes");
  const COLOURS = ["#1565c0", "#c2185b", "#2e7d32", "#6a1b9a", "#5d4037", "#00695c"];
  const say = message => { status.textContent = message; };
  // What is being worked out is said over the model, where the movement stands waiting.
  const note = root.querySelector("#drive-working");
  const working = message => {
    note.textContent = message || "";
    root.classList.toggle("is-working", Boolean(message));
  };
  let pieces = [], revision = null, front = [0, 0, 1];
  const fixed = new Set();
  let choosing = false, busy = false;
  let motion = null;  // The frames of the driven part, each with the pieces that moved.
  // A turning joint goes on for ever: its frames come in chunks, each telling where to carry on.
  let chunks = [], index = 0, direction = "forward", playing = null, fetching = null;
  let waited = false;  // Playing has caught up with what is worked out.
  let pace = 60;  // Milliseconds a step takes to play: no faster than further ones are worked out.
  let driven = null;  // The part being driven.
  let waiting = null;  // {piece, choices, preview}: a part with several axes, until one is picked.
  let blocking = new Set();  // What stops the movement where the slider now stands.

  const frames = () => motion.drive === "turn" ? chunks.flatMap(chunk => chunk.frames) : motion.frames;
  const moved = () => motion ? motion.all[index].pieces : {};
  const shown = () => pieces.flatMap(piece => moved()[piece.id] || [piece]);
  // Orange is the driven part, cyan what stands still while that is being chosen
  // and what is in the way at an end of the movement.
  const style = piece => piece.id === driven ? 2
    : Number(choosing ? fixed.has(piece.id)
        : blocking.has(piece.id) || waiting?.choices[waiting.preview]?.instance_ids.includes(piece.id) || false);
  const view = createView(canvas, {say, scene: () => ({solid: shown().map(piece => [piece, style(piece)]), faded: []}),
                                   pieces: shown, front: () => front, drawn: () => axes()});
  if (!view) return;
  const {call, mesh} = createApi(root, {revision: () => revision, loadMesh: view.loadMesh});
  const instance = async (id, part, colour, row) => ({id, part, colour, mesh: await mesh(row.mesh, colour),
                                                      turn: sceneTurn(row.rotation), offset: flip(row.position)});

  // The axes a part can be turned about, drawn over the model with a knob at one end.
  // A slide lies beside its axle, so that it can be told from the axis to turn about.
  const ends = choice => {
    const [from, to] = choice.ends.map(end => view.project(flip(end)));
    if (!choice.slide) return [from, to];
    const span = [to[0] - from[0], to[1] - from[1]], length = Math.hypot(...span);
    const aside = length > 1 ? [-span[1]/length*26, span[0]/length*26] : [26, 0];
    return [from, to].map(point => [point[0] + aside[0], point[1] + aside[1]]);
  };
  function axes() {
    const drawn = (waiting?.choices || []).flatMap((choice, number) => {
      const [from, to] = ends(choice), colour = COLOURS[number % COLOURS.length];
      const chosen = number === waiting.preview;
      const shape = (tag, attributes) => {
        const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
        for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
        return element;
      };
      const line = {x1: from[0], y1: from[1], x2: to[0], y2: to[1], "stroke-linecap": "round"};
      const knob = () => shape("circle", {cx: to[0], cy: to[1], r: chosen ? 13 : 10, fill: colour, stroke: "#fff",
                                          "stroke-width": 3});
      // An arrow head at an end, pointing away from the other.
      const head = (tip, tail) => {
        const angle = Math.atan2(tip[1] - tail[1], tip[0] - tail[0]), size = chosen ? 18 : 14;
        const corner = turn => `${tip[0] - size*Math.cos(angle + turn)},${tip[1] - size*Math.sin(angle + turn)}`;
        return shape("polygon", {points: `${tip[0]},${tip[1]} ${corner(.5)} ${corner(-.5)}`, fill: colour,
                                 stroke: "#fff", "stroke-width": 2});
      };
      return [shape("line", {...line, stroke: "#fff", "stroke-width": chosen ? 12 : 8}),
              shape("line", {...line, stroke: colour, "stroke-width": chosen ? 7 : 4,
                             ...(choice.slide ? {} : {"stroke-dasharray": "14 8"})}),
              ...(choice.slide ? [head(to, from), head(from, to)] : [knob()])];
    });
    overlay.replaceChildren(...drawn);
  }
  // The axis under a point on the screen, the nearest of those within reach.
  function axisAt(point) {
    const box = canvas.getBoundingClientRect(), at = [point[0] - box.left, point[1] - box.top];
    let best = null, reach = 16;
    (waiting?.choices || []).forEach((choice, number) => {
      const [from, to] = ends(choice), span = [to[0] - from[0], to[1] - from[1]];
      const t = Math.min(1, Math.max(0, ((at[0] - from[0])*span[0] + (at[1] - from[1])*span[1])
                                        / (span[0]*span[0] + span[1]*span[1] || 1)));
      const gap = Math.hypot(at[0] - from[0] - t*span[0], at[1] - from[1] - t*span[1]);
      if (gap < reach) { reach = gap; best = number; }
    });
    return best;
  }
  function preview(number) {
    if (!waiting || waiting.preview === number) return;
    waiting.preview = number;
    canvas.dataset.preview = number ?? "";
    view.render();
  }
  function prompt() {
    say(choosing ? `Klicka på delarna som står still (${fixed.size} valda). Tryck på knappen igen när du är klar.`
      : fixed.size ? "Klicka på den del du vill dra i, till exempel ratten eller ett hjul."
      : "Välj först vad som står still, till exempel chassit.");
  }
  function pause() {
    clearTimeout(playing);
    playing = null;
    if (waited) { waited = false; working(null); }
    playButton.textContent = "Spela";
    playButton.setAttribute("aria-pressed", "false");
  }
  function stop() {
    pause();
    motion = null; chunks = []; fetching = null; waited = false; pace = 60; driven = null; waiting = null; blocking = new Set();
    run.hidden = true;
    delete canvas.dataset.frames;
    delete canvas.dataset.choices;
    delete canvas.dataset.preview;
    working(null);
  }
  // The stop at one end of what is loaded, if the movement cannot be carried on there.
  const ending = side => (side === "backward" ? chunks[0] : chunks[chunks.length - 1]).stopped[side];
  function place() {
    const frame = motion.all[index];
    let end = null;
    if (motion.drive === "turn") {
      const turns = Math.abs(frame.value) >= 360 ? ` (${(frame.value / 360).toFixed(1).replace(".", ",")} varv)` : "";
      output.textContent = `${frame.value}°${turns}`;
      end = index === 0 ? ending("backward") : index === motion.all.length - 1 ? ending("forward") : null;
    } else {
      output.textContent = `${Math.round(frame.value / 20 * 100) / 100} studs`;
      end = index === 0 ? motion.stopped.backward : index === motion.all.length - 1 ? motion.stopped.forward : null;
    }
    canvas.dataset.value = frame.value;
    blocking = new Set(end?.instance_ids || []);
    say(end ? `Stopp: ${end.message}.`
      : motion.drive === "turn" ? "Tryck på Spela eller stega med pilarna. Klicka på en annan del för att dra i den i stället."
      : "Dra i reglaget. Klicka på en annan del för att dra i den i stället.");
    view.render();
  }
  async function drawn(found) {
    const colours = new Map(pieces.map(each => [each.id, each]));
    return Promise.all(found.map(async frame => ({value: frame.value,
      pieces: Object.fromEntries(await Promise.all(Object.entries(frame.pieces).map(async ([id, rows]) =>
        [id, await Promise.all(rows.map(row => instance(id, colours.get(id).part, colours.get(id).colour, row)))])))})));
  }
  const request = (piece, line, extra) =>
    call("/motion", {piece, fixed: [...fixed].join(","), ...(line ? {line: line.join(",")} : {}), ...extra})
      .then(answer => answer.json());
  // Keep well ahead of playing: the movement takes longer to work out than to show.
  function carryOn(side) {
    const last = side === "backward" ? chunks[0] : chunks[chunks.length - 1];
    const from = last.resume[side];
    const left = side === "backward" ? index : motion.all.length - 1 - index;
    if (motion.drive !== "turn" || fetching || !from || left > 72) return;
    const mine = motion;
    fetching = (async () => {
      try {
        const asked = performance.now();
        const found = await request(mine.piece, mine.line, {resume: JSON.stringify(from), direction: side});
        if (found.refused) throw new Error(found.message);
        const chunk = {frames: await drawn(found.frames), stopped: found.stopped, resume: {}};
        if (motion !== mine) return;
        if (chunk.frames.length)
          pace = Math.min(200, Math.max(60, (performance.now() - asked)/chunk.frames.length));
        // What was carried on from stays the way back; the far end is dropped when long.
        chunk.resume[side] = found.resume[side];
        chunk.resume[side === "backward" ? "forward" : "backward"] = from;
        last.resume[side] = null;
        if (!chunk.frames.length) Object.assign(last.stopped, chunk.stopped);
        else if (side === "backward") { chunks.unshift(chunk); index += chunk.frames.length; }
        else chunks.push(chunk);
        if (chunks.length > 48) {
          if (side === "backward") chunks.pop();
          else index -= chunks.shift().frames.length;
        }
        motion.all = frames();
        canvas.dataset.frames = motion.all.length;
        if (waited) { waited = false; working(null); place(); }
        fetching = null;
        carryOn(direction);
      } catch (error) {
        if (motion === mine) { pause(); say(error.message); fetching = null; }
      }
    })();
  }
  function step(side) {
    const next = index + (side === "backward" ? -1 : 1);
    if (next >= 0 && next < motion.all.length) {
      index = next;
      if (waited) { waited = false; working(null); }
      place();
    } else if (ending(side)) {
      pause();
    } else if (!waited) {
      waited = true;
      working("Räknar vidare…");
    }
    carryOn(side);
  }
  async function start(piece, line, slide) {
    busy = true;
    canvas.dataset.busy = "true";
    stop();
    driven = piece;
    view.render();
    say("");
    working("Räknar ut rörelsen…");
    try {
      const asked = performance.now();
      const found = await request(piece, line, slide ? {slide: "1"} : {});
      if (found.refused) {
        if (found.refused === "several_joints") {
          waiting = {piece, choices: found.choices, preview: null};
          canvas.dataset.choices = found.choices.length;
        } else driven = null;
        say(found.message);
        return;
      }
      found.frames = await drawn(found.frames);
      if (found.frames.length < 2) {
        const end = found.stopped.forward || found.stopped.backward;
        blocking = new Set(end?.instance_ids || []);
        say(`Delen går inte att röra: ${end?.message || "inget rör sig"}.`);
        return;
      }
      motion = {...found, piece, line, all: found.frames};
      index = found.start;
      direction = "forward";
      const turns = found.drive === "turn";
      // Played no faster from the start than this answer was worked out.
      if (turns) pace = Math.min(200, Math.max(60, (performance.now() - asked)/found.frames.length));
      if (turns) {
        // Turned a whole sweep with nothing in the way, or stopped before it.
        chunks = [{frames: found.frames, stopped: found.stopped, resume: {...found.resume}}];
      } else {
        slider.max = found.frames.length - 1;
        slider.value = found.start;
      }
      slider.hidden = turns;
      turning.hidden = !turns;
      run.hidden = false;
      canvas.dataset.frames = found.frames.length;
      place();
      carryOn(direction);
    } catch (error) {
      driven = null;
      say(error.message);
    } finally {
      busy = false;
      working(null);
      delete canvas.dataset.busy;
      view.render();
    }
  }
  function click(point, touch) {
    if (busy) return;
    const axis = choosing ? null : axisAt(point);
    if (axis !== null) {
      // A finger cannot hover: the first tap shows what moves, the second chooses.
      if (touch && waiting.preview !== axis) preview(axis);
      else start(waiting.piece, waiting.choices[axis].line, waiting.choices[axis].slide);
      return;
    }
    const hit = view.intersect(point, shown());
    if (!hit) return;
    if (choosing) {
      if (!fixed.delete(hit.id)) fixed.add(hit.id);
      canvas.dataset.fixed = fixed.size;
      prompt(); view.render();
    } else if (!fixed.size) prompt();
    else start(hit.id);
  }

  choose.addEventListener("click", () => {
    if (busy) return;
    choosing = !choosing;
    choose.setAttribute("aria-pressed", String(choosing));
    choose.textContent = choosing ? "Klar" : "Välj vad som står still";
    stop(); prompt(); view.render();
  });
  slider.addEventListener("input", () => { if (motion) { index = Number(slider.value); place(); } });
  for (const [id, side] of [["#drive-back", "backward"], ["#drive-forward", "forward"]])
    root.querySelector(id).addEventListener("click", () => {
      if (!motion) return;
      pause(); direction = side; step(side);
    });
  playButton.addEventListener("click", () => {
    if (playing) return pause();
    if (!motion) return;
    // From a stop, playing sets off the other way.
    if (ending(direction) && index === (direction === "backward" ? 0 : motion.all.length - 1))
      direction = direction === "backward" ? "forward" : "backward";
    playButton.textContent = "Stoppa";
    playButton.setAttribute("aria-pressed", "true");
    const tick = () => {
      step(direction);
      if (playing) playing = setTimeout(tick, pace);
    };
    playing = setTimeout(tick, pace);
  });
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
    if (!old) {
      if (e.pointerType === "mouse") preview(axisAt([e.clientX, e.clientY]));
      return;
    }
    const before = points.size === 2 ? spread() : 0;
    points.set(e.pointerId, [e.clientX, e.clientY]);
    travelled += Math.hypot(e.clientX - old[0], e.clientY - old[1]);
    if (points.size === 2) { if (before > 0) view.magnify(spread() / before); travelled += 100; }
    else view.orbit(e.clientX - old[0], e.clientY - old[1]);
  });
  canvas.addEventListener("pointerup", e => {
    if (points.delete(e.pointerId) && !points.size && travelled < 6) click([e.clientX, e.clientY], e.pointerType !== "mouse");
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
