// The tools for the marked part's movement: turning a joint, standing still,
// sliding, pushing a shock absorber together, bending and aiming a universal
// joint. One of them at most is open, and show() alone decides what that looks like.
import {flip} from "./math.js";

export function createMoving(root, canvas, {state, button, say, call, commit, settle, cancel, load,
                                            editing, render, tellCarried}) {
  const element = selector => root.querySelector(selector);
  const jointAxis = element("#joint-axis");
  const markedPiece = () => state.pieces.find(each => each.id === state.marked);
  const sliderOf = id => (state.mechanism.sliders || []).find(each => each.instance_id === id);
  const stands = id => (state.mechanism.fixed || []).includes(id);

  // The scene's axes by name, seen from the front; a positive slide is right, up or forward.
  function slideAxes() {
    const forward = state.front.map(v => Math.round(v));
    const across = Math.abs(forward[2]) >= Math.abs(forward[0]) ? [Math.sign(forward[2]) || 1, 0, 0]
      : [0, 0, -Math.sign(forward[0])];
    return {side: across, up: [0, 1, 0], depth: forward};
  }
  // The scene axis a slider runs along, and whether its own positive way is against it.
  function slideName(slider) {
    const axis = flip(slider.axis_ldraw), axes = slideAxes();
    const along = name => axes[name].reduce((sum, v, i) => sum + v * axis[i], 0);
    const name = Object.keys(axes).sort((a, b) => Math.abs(along(b)) - Math.abs(along(a)))[0];
    return {name, way: along(name) < 0 ? -1 : 1};
  }

  // The buttons, panels and test hooks as the state has them.
  function show() {
    const piece = editing() ? markedPiece() : null;
    const shock = piece?.shock, bend = piece?.bend, slider = sliderOf(state.marked);
    if (state.tool === "bend" && !bend) state.tool = null;
    const pressed = (name, on) => button(name).setAttribute("aria-pressed", String(on));

    pressed("joint", state.tool === "joint");
    element("#joint-bar").hidden = state.tool !== "joint";

    pressed("fixed", stands(state.marked));
    button("fixed").disabled = !state.marked;

    button("slide").hidden = !editing() || Boolean(shock);
    button("slide").disabled = !state.marked;
    pressed("slide", state.tool === "slide");
    element("#slide-bar").hidden = state.tool !== "slide";
    ["slideback", "slideforward", "slideremove"].forEach(name => { button(name).disabled = !slider; });

    button("push").hidden = button("extend").hidden = !shock;
    if (shock) {
      button("push").disabled = shock.compression >= shock.travel;
      button("extend").disabled = shock.compression <= 0;
    }

    button("bend").hidden = button("aim").hidden = !bend;
    pressed("bend", state.tool === "bend");
    pressed("aim", state.tool === "aim");
    element("#bend-bar").hidden = state.tool !== "bend";
    element("#bend-now").textContent = bend ? `${bend[0]}° / ${bend[1]}°` : "";
    // An axle offered for a joint holds only while nothing else has changed.
    const axle = bend && state.axle?.revision === state.revision ? state.axle : null;
    button("axle").hidden = !axle;
    if (axle) button("axle").textContent = `Sätt dit axel ${axle.studs} (${axle.part_id})`;

    // Aiming takes its target in the view, so the arrows stay.
    element("#move-bar").hidden = Boolean(state.tool) && state.tool !== "aim";
    canvas.dataset.joint = state.jointOn ? "ready" : "";
    canvas.dataset.slider = slider ? slider.offset_ldu : "";
    canvas.dataset.compression = shock ? shock.compression : "";
    canvas.dataset.bend = bend ? bend.join(",") : "";
    if (!slider) return;
    const {name, way} = slideName(slider);
    const [low, high] = way < 0 ? [-slider.max_ldu, -slider.min_ldu] : [slider.min_ldu, slider.max_ldu];
    element("#slide-axis").value = name;
    element("#slide-back").value = -low / 20;
    element("#slide-forward").value = high / 20;
  }
  // Open a tool, or none; on is the part a turned joint is shared with.
  function open(tool, on = null) {
    state.tool = tool;
    state.jointOn = tool === "joint" ? on : null;
    show();
    render();
  }
  // Another part is marked, or none. Sliding and bending carry over to the next part.
  function marked(id) {
    if (id !== state.marked) {
      state.joints = []; state.carried = [];
      button("joint").disabled = true;
      if (state.tool === "joint" || state.tool === "aim") state.tool = state.jointOn = null;
    }
    if (!id) state.tool = state.jointOn = null;
    state.marked = id;
    show();
  }
  // What the marked part can turn about, and what hangs on it.
  async function findJoints(piece) {
    const found = await (await call(`/joints?${new URLSearchParams({piece})}`)).json();
    if (piece !== state.marked) return;
    state.joints = found.joints;
    state.carried = found.carried;
    tellCarried();
    button("joint").disabled = !state.joints.length;
    if (state.jointOn && !state.joints.some(each => each.id === state.jointOn)) open(null);
    render();
  }

  async function aimAt(target) {
    const joint = state.marked;
    state.tool = null;
    let answer;
    try { answer = await (await call("/aim", {piece: joint, target})).json(); }
    finally { show(); }
    state.axle = answer.axles.length ? {...answer.axles[0], revision: answer.revision} : null;
    cancel();
    await load();
    render();
    say(state.axle ? `Knuten är riktad. En axel på ${state.axle.studs} studs passar.`
        : `Knuten är riktad, men ingen axel passar: avståndet är ${(answer.distance / 20).toFixed(1)} studs.`);
  }
  // Whether a click on another part was meant for the open tool.
  async function takes(id) {
    if (id === state.marked) return false;
    if (state.tool === "aim") { await aimAt(id); return true; }
    if (state.tool === "joint" && state.joints.some(each => each.id === id)) {
      open("joint", id);
      say("Leden mot den klickade delen vrids.");
      return true;
    }
    return false;
  }

  async function turnJoint(degrees) {
    await commit("/turn", {moving: state.marked, on: state.jointOn, degrees, axis: jointAxis.value}, "Leden är vriden.");
  }
  async function push(amount) {
    await commit("/slide", {piece: state.marked, amount},
      amount < 0 ? "Stötdämparen är hoptryckt." : "Stötdämparen är utfälld.");
  }
  async function bendBy(x, y) {
    const [a, b] = markedPiece().bend;
    await commit("/bend", {piece: state.marked, x: x === null ? 0 : a + x, y: y === null ? 0 : b + y},
      "Knuten är vinklad.");
  }
  // Positive is right, up or forward, whichever way the axis was stored.
  async function slideBy(sign) {
    const slider = sliderOf(state.marked);
    if (!slider) return;
    const {way} = slideName(slider);
    const limit = sign * way > 0 ? slider.max_ldu - slider.offset_ldu : slider.min_ldu - slider.offset_ldu;
    // A quarter stud, or what is left of the travel.
    const amount = sign * way > 0 ? Math.min(5, limit) : Math.max(-5, limit);
    if (Math.abs(amount) < 1e-3) { say("Delen har nått slutet av sin bana."); return; }
    await commit("/slide", {piece: state.marked, amount}, "Delen är skjuten.");
  }
  // Pressing the button of an open tool closes it; opening saves a pending change first.
  async function toggle(tool, opened, closed) {
    if (state.tool === tool) { open(null); say(closed); return; }
    await settle();
    open(tool);
    say(opened());
  }

  const actions = {
    joint: async () => {
      if (state.tool === "joint") { open(null); say("Ledvridningen är avstängd."); return; }
      await settle();
      await state.joining;
      if (!state.joints.length) return;
      open("joint", state.joints[0].id);
      jointAxis.disabled = !state.joints.some(each => each.ball);
      say("Vrid med knapparna." + (state.joints.length > 1 ? " Klicka på en annan del den sitter mot för att byta led." : ""));
    },
    turnback: () => turnJoint(-22.5), turnforward: () => turnJoint(22.5),
    fixed: async () => {
      await settle();
      const on = !stands(state.marked);
      await commit("/fixed", {piece: state.marked, on: on ? 1 : 0},
        on ? "Delen står nu still." : "Delen får röra sig igen.");
    },
    slide: () => toggle("slide",
      () => sliderOf(state.marked) ? "Skjut med knapparna." : "Välj riktning och slag och tryck Spara.",
      "Glidverktygen är stängda."),
    slidesave: async () => {
      const axis = flip(slideAxes()[element("#slide-axis").value]);
      const studs = selector => Math.max(0, Number(element(selector).value) || 0) * 20;
      await commit("/slider", {piece: state.marked, axis: axis.join(","),
        min: -studs("#slide-back"), max: studs("#slide-forward")}, "Glidningen är sparad.");
    },
    slideremove: () => commit("/slider", {piece: state.marked}, "Delen glider inte längre."),
    slideback: () => slideBy(-1), slideforward: () => slideBy(1),
    push: async () => {
      await settle();
      const {compression, travel} = markedPiece().shock;
      await push(-Math.min(5, travel - compression));
    },
    extend: async () => {
      await settle();
      await push(Math.min(5, markedPiece().shock.compression));
    },
    bend: () => toggle("bend", () => "Vinkla med knapparna.", "Vinkelverktygen är stängda."),
    bendxdown: () => bendBy(-15, 0), bendxup: () => bendBy(15, 0),
    bendydown: () => bendBy(0, -15), bendyup: () => bendBy(0, 15), bendzero: () => bendBy(null, null),
    aim: () => toggle("aim", () => "Klicka på knuten eller hålet som axeln ska gå till.", "Riktningen avbröts."),
    axle: async () => {
      const {placement, part_id} = state.axle;
      state.axle = null;
      await commit("/add", {placement}, `Axel ${part_id} är monterad.`);
    },
  };
  return {actions, show, marked, findJoints, takes};
}
