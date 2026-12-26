/* Manual building: parts are drawn as instances of one mesh per part and colour. */
(() => {
  "use strict";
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
  const swatches = [...colourSelect.options].map(option => ({code: option.value, label: option.textContent}));
  const partList = root.querySelector("#part-list");
  const query = root.querySelector("#part-query");
  const button = name => root.querySelector(`[data-action="${name}"]`);
  const moveActions = ["left", "right", "away", "near", "up", "down",
    "rotateleft", "rotateright", "tipup", "tipdown"];
  const say = message => { status.textContent = message; };

  const gl = canvas.getContext("webgl", { antialias: true, alpha: false });
  if (!gl) { say("3D-visning stöds inte i den här webbläsaren."); canvas.hidden = true; return; }

  const vs = `
    attribute vec3 position; attribute vec3 normal; attribute vec4 colour;
    uniform mat3 turn; uniform vec3 offset, center, right, up, back, scale;
    uniform float lift;  // Draws edge lines just in front of their faces.
    varying vec3 vNormal; varying vec3 vColor;
    void main() {
      vec3 p = turn * position + offset - center;
      gl_Position = vec4(dot(p, right)*scale.x, dot(p, up)*scale.y, -(dot(p, back) + lift)*scale.z, 1.0);
      vNormal = turn * normal; vColor = colour.rgb;
    }`;
  const fs = `
    precision mediump float;
    uniform float ghost, line;
    varying vec3 vNormal; varying vec3 vColor;
    void main() {
      vec3 n = normalize(vNormal);
      if (!gl_FrontFacing) n = -n;
      float light = 0.48 + 0.43 * max(0.0, dot(n, normalize(vec3(0.5, 1.0, 0.65))))
                         + 0.09 * max(0.0, dot(n, normalize(vec3(-0.9, 0.25, -0.5))));
      // 1 is a proposed or moving part (cyan), 2 the marked part (orange, opaque).
      bool marked = ghost > 1.5;
      vec3 c = marked ? mix(vColor, vec3(1.0, 0.62, 0.0), 0.8) : mix(vColor, vec3(0.1, 0.85, 1.0), 0.7 * ghost);
      vec3 shade = c * light;
      // Edge lines are darker than a light surface and lighter than a dark one.
      if (line > 0.5) shade = dot(shade, vec3(0.3, 0.6, 0.1)) > 0.35 ? shade * 0.45 : mix(shade, vec3(0.85), 0.55);
      gl_FragColor = vec4(shade, marked ? 1.0 : 1.0 - 0.25 * ghost);
    }`;
  function shader(type, source) {
    const s = gl.createShader(type);
    gl.shaderSource(s, source);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error("shader");
    return s;
  }
  const program = gl.createProgram();
  gl.attachShader(program, shader(gl.VERTEX_SHADER, vs));
  gl.attachShader(program, shader(gl.FRAGMENT_SHADER, fs));
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) { say("3D-visningen kunde inte starta."); return; }
  gl.useProgram(program);
  const uniforms = Object.fromEntries(["turn", "offset", "center", "right", "up", "back", "scale", "ghost", "line", "lift"]
    .map(name => [name, gl.getUniformLocation(program, name)]));
  const attributes = ["position", "normal", "colour"].map(name => gl.getAttribLocation(program, name));
  attributes.forEach(location => gl.enableVertexAttribArray(location));

  const add = (a, b) => a.map((v, i) => v + b[i]);
  const sub = (a, b) => a.map((v, i) => v - b[i]);
  const mul = (a, k) => a.map(v => v * k);
  const dot = (a, b) => a[0]*b[0] + a[1]*b[1] + a[2]*b[2];
  const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
  const length = a => Math.hypot(...a);
  const clamp = (v, min, max) => Math.max(min, Math.min(max, v));
  // The scene flips LDraw's Y and Z axes; the same flip converts back.
  const flip = v => [v[0], -v[1], -v[2]];
  const sceneTurn = r => { const s = [1, -1, -1]; return r.map((v, i) => v * s[Math.floor(i/3)] * s[i % 3]); };
  const apply = (m, v) => [0, 1, 2].map(i => m[3*i]*v[0] + m[3*i+1]*v[1] + m[3*i+2]*v[2]);
  const inverse = (m, v) => [0, 1, 2].map(i => m[i]*v[0] + m[3+i]*v[1] + m[6+i]*v[2]);

  const HOME = {yaw: 0.55, pitch: 0.55, zoom: 1};
  let {yaw, pitch, zoom} = HOME;
  let center = [0, 0, 0], radius = 100, depth = 1000;
  let front = [0, 0, 1];  // Towards the model's front, in the scene.
  let pieces = [], revision = null, selected = null, ghost = null, busy = false;
  let pool = new Map(), focus = null, complete = true;
  let joints = [], jointOn = null;  // What the marked part can turn about.
  let carried = [];  // The parts that would follow the marked one.
  let joining = null;
  let grab = null, drag = null;  // A part held by the pointer, and where it is being dragged.
  const alone = root.querySelector("#alone input");
  let marked = null;  // The mounted part that "Ändra del" acts on.
  let pending = null;  // Its new place and colour, shown but not yet saved.
  const jointAxis = root.querySelector("#joint-axis");
  const meshes = new Map();

  function camera() {
    const back = [Math.cos(pitch)*Math.sin(yaw), Math.sin(pitch), Math.cos(pitch)*Math.cos(yaw)];
    const right = [Math.cos(yaw), 0, -Math.sin(yaw)];
    const rect = canvas.getBoundingClientRect();
    const aspect = (rect.width || 1) / (rect.height || 1);
    const span = 1.12 * radius / zoom;
    return {back, right, up: cross(back, right), rect,
      sx: 1/(span*Math.max(1, aspect)), sy: 1/(span*Math.max(1, 1/aspect))};
  }
  function draw(instance, style) {
    const mesh = instance.mesh, m = instance.turn;
    gl.bindBuffer(gl.ARRAY_BUFFER, mesh.buffer);
    [[3, gl.FLOAT, false, 0], [3, gl.FLOAT, false, 12], [4, gl.UNSIGNED_BYTE, true, 24]].forEach(
      ([n, type, normalized, offset], i) => gl.vertexAttribPointer(attributes[i], n, type, normalized, 28, offset));
    gl.uniformMatrix3fv(uniforms.turn, false, [m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8]]);
    gl.uniform3fv(uniforms.offset, instance.offset);
    gl.uniform1f(uniforms.ghost, Number(style || 0));
    gl.uniform1f(uniforms.line, 0);
    gl.uniform1f(uniforms.lift, 0);
    gl.drawArrays(gl.TRIANGLES, 0, mesh.count);
    if (!mesh.lines) return;
    // The lines have positions only; one colour and normal serve them all.
    gl.bindBuffer(gl.ARRAY_BUFFER, mesh.lineBuffer);
    gl.vertexAttribPointer(attributes[0], 3, gl.FLOAT, false, 0, 0);
    gl.disableVertexAttribArray(attributes[1]);
    gl.disableVertexAttribArray(attributes[2]);
    gl.vertexAttrib3f(attributes[1], 0, 1, 0);
    gl.vertexAttrib4f(attributes[2], ...mesh.tint);
    gl.uniform1f(uniforms.line, 1);
    gl.uniform1f(uniforms.lift, 0.6);
    gl.drawArrays(gl.LINES, 0, mesh.lines);
    gl.enableVertexAttribArray(attributes[1]);
    gl.enableVertexAttribArray(attributes[2]);
  }
  const followers = () => alone.checked ? [] : carried;
  // A piece as the pending change shows it: followers move rigidly with the part.
  function displayed(piece) {
    if (!pending) return piece;
    const own = piece.id === marked;
    if (own && pending.mesh) piece = {...piece, mesh: pending.mesh};
    if (!pending.candidate || !own && !followers().includes(piece.id)) return piece;
    const from = pieces.find(each => each.id === marked);
    const turn = sceneTurn(pending.candidate.rotation), offset = flip(pending.candidate.position);
    if (own) return {...piece, turn, offset};
    const carry = v => apply(turn, inverse(from.turn, v));
    const columns = [0, 1, 2].map(column => carry([piece.turn[column], piece.turn[3 + column], piece.turn[6 + column]]));
    return {...piece, turn: [0, 1, 2].flatMap(row => columns.map(column => column[row])),
            offset: add(offset, carry(sub(piece.offset, from.offset)))};
  }
  function render() {
    if (gl.isContextLost()) return;
    const view = camera(), dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(1, Math.round(view.rect.width * dpr)), h = Math.max(1, Math.round(view.rect.height * dpr));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    gl.viewport(0, 0, w, h);
    gl.clearColor(0.91, 0.94, 0.95, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    gl.uniform3fv(uniforms.center, center);
    gl.uniform3fv(uniforms.right, view.right);
    gl.uniform3fv(uniforms.up, view.up);
    gl.uniform3fv(uniforms.back, view.back);
    gl.uniform3f(uniforms.scale, view.sx, view.sy, 1/depth);
    gl.disable(gl.BLEND);
    const lifted = piece => drag?.ids.has(piece.id);
    pieces.map(displayed).forEach(piece => {
      if (!lifted(piece)) draw(piece, piece.id === marked ? 2
        : piece.id === jointOn || !jointOn && !alone.checked && carried.includes(piece.id));
    });
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    const shifted = part => ({...part, offset: add(part.offset, drag.delta)});
    pieces.map(displayed).filter(lifted).forEach(piece => draw(shifted(piece), true));
    if (ghost) draw(drag?.ghost ? shifted(ghost) : ghost, true);
  }
  // Draw one part into a corner of the view and copy it out before the next paint.
  function thumbnail(mesh, target) {
    const size = Math.min(target.width, canvas.width, canvas.height);
    const view = {yaw: HOME.yaw, pitch: HOME.pitch};
    const back = [Math.cos(view.pitch)*Math.sin(view.yaw), Math.sin(view.pitch), Math.cos(view.pitch)*Math.cos(view.yaw)];
    const right = [Math.cos(view.yaw), 0, -Math.sin(view.yaw)];
    const fit = Math.max(1, length(sub(mesh.hi, mesh.lo)) / 2);
    gl.viewport(0, 0, size, size);
    gl.clearColor(0.91, 0.94, 0.95, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    gl.disable(gl.BLEND);
    gl.uniform3fv(uniforms.center, mul(add(mesh.lo, mesh.hi), 0.5));
    gl.uniform3fv(uniforms.right, right);
    gl.uniform3fv(uniforms.up, cross(back, right));
    gl.uniform3fv(uniforms.back, back);
    gl.uniform3f(uniforms.scale, 1/fit, 1/fit, 1/(2*fit));
    draw({mesh, turn: [1, 0, 0, 0, 1, 0, 0, 0, 1], offset: [0, 0, 0]}, false);
    target.getContext("2d").drawImage(canvas, 0, canvas.height - size, size, size, 0, 0, target.width, target.height);
    render();
  }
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
      item.dataset.part === selected && (!item.dataset.colour || item.dataset.colour === colourSelect.value))));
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
    if (selected) colourSelect.hidden = false;
    describe(root.querySelector("#chosen"), selected, colourSelect.value,
             `Vald del: ${selected}, ${colourSelect.selectedOptions[0]?.textContent}`);
  }
  // Bring the colour choice up to date with the chosen part's stock.
  async function refreshColours() {
    await offerColours(colourSelect, selected);
    mark();
  }
  function select(part, colour) {
    cancel();
    setMode("build");
    selected = part;
    if (colour !== undefined) {
      const value = String(colour);
      if (![...colourSelect.options].some(option => option.value === value))
        colourSelect.add(new Option(swatch(value), value));
      if (colourSelect.value !== value) { colourSelect.value = value; paintList(); }
    }
    mark();
    refreshColours().catch(error => say(error.message));
    say(pieces.length ? "Klicka på den del du vill bygga på." : "Tryck på Montera första delen.");
    canvas.focus({preventScroll: true});
  }
  function eyedropper(on) {
    button("pick").setAttribute("aria-pressed", String(on));
    canvas.classList.toggle("picking", on);
  }
  const picking = () => button("pick").getAttribute("aria-pressed") === "true";
  const jointing = () => button("joint").getAttribute("aria-pressed") === "true";
  const editing = () => button("edit").getAttribute("aria-pressed") === "true";
  // The same buttons move a proposed part, or in edit mode the marked one.
  function enableMoves() {
    const on = editing() ? Boolean(marked) : Boolean(ghost);
    moveActions.forEach(name => { button(name).disabled = !on; });
    ["place", "cancel"].forEach(name => { button(name).disabled = !ghost && !pending; });
  }
  // The two modes each show their own tools; only building needs the part list.
  function setMode(mode) {
    button("edit").setAttribute("aria-pressed", String(mode === "edit"));
    button("build").setAttribute("aria-pressed", String(mode === "build"));
    root.querySelectorAll("[data-mode]").forEach(bar => { bar.hidden = bar.dataset.mode !== mode; });
    partPanel.hidden = mode !== "build";
    canvas.classList.toggle("picking", mode !== "build");
    eyedropper(false);
    mark_piece(null);
  }
  // Show or hide the turning tools; on is the part the joint is shared with.
  function turning(on) {
    jointOn = on;
    button("joint").setAttribute("aria-pressed", String(Boolean(on)));
    root.querySelector("#joint-bar").hidden = !on;
    root.querySelector("#move-bar").hidden = Boolean(on);
    canvas.dataset.joint = on ? "ready" : "";
    render();
  }
  async function findJoints(piece) {
    const found = await (await call(`/joints?${new URLSearchParams({piece})}`)).json();
    if (piece !== marked) return;
    joints = found.joints;
    carried = found.carried;
    tellCarried();
    button("joint").disabled = !joints.length;
    if (jointOn) turning(joints.some(each => each.id === jointOn) ? jointOn : null);
    render();
  }
  function mark_piece(id) {
    if (id !== marked) { joints = []; carried = []; turning(null); button("joint").disabled = true; }
    marked = id;
    button("remove").disabled = !marked;
    canvas.dataset.marked = marked || "";
    const piece = pieces.find(each => each.id === marked);
    pieceColour.disabled = true;
    if (!piece) {
      pieceColour.request = (pieceColour.request || 0) + 1;
      pieceColour.replaceChildren();
    }
    describe(root.querySelector("#edited"), piece?.part, piece?.colour, piece ? `Vald del: ${piece.part}` : "");
    if (piece) {
      offerColours(pieceColour, piece.part, piece.colour).catch(error => say(error.message));
      joining = findJoints(id).catch(error => say(error.message));
    }
    enableMoves();
    render();
  }
  function tellCarried() {
    if (carried.length && !alone.checked && !jointOn)
      say(`${carried.length === 1 ? "En del" : `${carried.length} delar`} hänger på den markerade och följer med.`);
  }
  alone.addEventListener("change", () => {
    const dropped = pending?.candidate;
    if (dropped) discard();  // The new place was checked for the other choice.
    pool = new Map(); focus = null;  // The places differ with and without followers.
    render(); tellCarried();
    if (dropped) say("Flytten avbröts eftersom valet ändrades.");
  });
  function discard() {
    pending = null;
    delete canvas.dataset.pending;
    enableMoves();
    const piece = pieces.find(each => each.id === marked);
    if (piece) pieceColour.value = String(piece.colour);
    render();
  }
  // Keep a change as long as it differs from the saved part.
  function change(fields) {
    pending = {candidate: null, colour: null, mesh: null, ...pending, ...fields};
    if (!pending.candidate && pending.colour === null) { discard(); return; }
    canvas.dataset.pending = pending.candidate ? pending.candidate.position.map(v => Math.round(v*100)/100).join(",") : "colour";
    enableMoves();
    render();
    say("Montera sparar ändringen, Avbryt återställer delen.");
  }
  // Save the pending change of the marked part, as moving on does.
  async function confirm() {
    const {candidate, colour} = pending, piece = marked;
    if (candidate) await commit("/move", moveFields(candidate), "Delen är flyttad.");
    if (colour !== null) await commit("/colour", {piece, color: colour}, candidate ? "Delen är ändrad." : "Färgen är bytt.");
  }
  const moveFields = candidate => ({piece: marked, alone: alone.checked ? 1 : 0,
    position: candidate.position.join(","), rotation: candidate.rotation.join(",")});
  function choosePiece(id) {
    if (jointOn && id !== marked && joints.some(each => each.id === id)) {
      turning(id);
      say("Leden mot den klickade delen vrids.");
      return;
    }
    cancel();
    mark_piece(id);
    say("Flytta eller vrid den markerade delen, byt färg eller ta bort den.");
  }
  async function turnJoint(degrees) {
    await commit("/turn", {moving: marked, on: jointOn, degrees, axis: jointAxis.value}, "Leden är vriden.");
  }
  // A proposed part is mounted as soon as the user moves on to something else.
  async function settle() {
    if (ghost) await commit("/add", {placement: ghost.candidate.id}, "Delen är monterad.");
    else if (pending) await confirm();
  }

  function bounds() {
    let lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
    for (const {mesh, turn, offset} of pieces) {
      for (let corner = 0; corner < 8; corner++) {
        const p = add(apply(turn, [0, 1, 2].map(i => corner >> i & 1 ? mesh.hi[i] : mesh.lo[i])), offset);
        lo = lo.map((v, i) => Math.min(v, p[i])); hi = hi.map((v, i) => Math.max(v, p[i]));
      }
    }
    return pieces.length ? {middle: mul(add(lo, hi), 0.5), size: Math.max(40, length(sub(hi, lo))/2)}
                         : {middle: [0, 0, 0], size: 100};
  }
  function frame() {
    const box = bounds();
    center = box.middle; radius = box.size;
    ({yaw, pitch, zoom} = HOME);
  }
  function updateDepth() {
    const box = bounds();
    depth = 2 * (box.size + length(sub(box.middle, center))) + 500;
  }

  async function call(path, fields) {
    const options = {credentials: "same-origin", cache: "no-store"};
    if (fields) {
      options.method = "POST";
      options.body = new URLSearchParams({csrf: root.dataset.csrf, revision, ...fields});
    }
    const response = await fetch(root.dataset.base + path, options);
    if (!response.ok) {
      let message = response.status === 401 ? "Logga in igen." : "Åtgärden kunde inte genomföras.";
      try { message = (await response.json()).error || message; } catch (_) { /* plain text */ }
      throw Object.assign(new Error(message), {status: response.status});
    }
    return response;
  }
  function mesh(part, colour) {
    const key = `${part}:${colour}`;
    if (!meshes.has(key)) meshes.set(key, (async () => {
      const response = await call(`/geometry?${new URLSearchParams({part, color: colour})}`);
      const bytes = await response.arrayBuffer(), data = new DataView(bytes);
      const count = data.getUint32(4, true);
      const end = 32 + 28*count;  // The edge lines follow the triangles.
      const lines = bytes.byteLength >= end + 4 ? data.getUint32(end, true) : 0;
      if (data.getUint32(0, false) !== 0x4c45474f || bytes.byteLength !== end + 4 + 12*lines) throw new Error("Ogiltig geometri.");
      const buffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferData(gl.ARRAY_BUFFER, new Uint8Array(bytes, 32, 28*count), gl.STATIC_DRAW);
      const lineBuffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, lineBuffer);
      gl.bufferData(gl.ARRAY_BUFFER, new Uint8Array(bytes, end + 4), gl.STATIC_DRAW);
      const tint = count ? Array.from(new Uint8Array(bytes, 56, 4), v => v / 255) : [0, 0, 0, 1];
      const positions = new Float32Array(count * 3);
      for (let i = 0; i < count; i++)
        for (let k = 0; k < 3; k++) positions[3*i+k] = data.getFloat32(32 + 28*i + 4*k, true);
      return {buffer, count, positions, lineBuffer, lines, tint,
        lo: [8, 12, 16].map(i => data.getFloat32(i, true)), hi: [20, 24, 28].map(i => data.getFloat32(i, true))};
    })().catch(error => { meshes.delete(key); throw error; }));
    return meshes.get(key);
  }
  async function load() {
    const state = await (await call("/state")).json();
    pieces = await Promise.all(state.pieces.map(async piece => ({
      id: piece.id, part: piece.part_id, colour: piece.color, shape: piece.mesh,
      mesh: await mesh(piece.mesh, piece.color),
      turn: sceneTurn(piece.rotation), offset: flip(piece.position)})));
    revision = state.revision;
    drag = null;  // The new positions replace the dragged preview.
    front = flip(state.front);
    updateDepth();
    button("seed").hidden = pieces.length > 0;
    button("undo").disabled = !pieces.length;
    const ids = new Set(pieces.map(piece => piece.id));
    canvas.dataset.pieces = ids.size;
    if (marked) mark_piece(ids.has(marked) ? marked : null);
  }

  function cancel() {
    ghost = null; pending = null; pool = new Map(); focus = null; complete = true;
    delete canvas.dataset.pending;
    enableMoves();
    delete canvas.dataset.ghost;
    render();
  }
  function show(candidate) {
    ghost = {...ghost, candidate, turn: sceneTurn(candidate.rotation), offset: flip(candidate.position)};
    drag = null;
    enableMoves();
    canvas.dataset.ghost = candidate.id;
    canvas.dataset.position = candidate.position.map(v => Math.round(v*100)/100).join(",");
    canvas.dataset.turn = turnKey(candidate);
    render();
    say("Förslag visas. Flytta, vrid eller tippa det. Det monteras när du går vidare." +
        (complete ? "" : " Alla positioner här har inte prövats."));
  }
  const middle = candidate => flip(candidate.center);
  const turnKey = candidate => candidate.rotation.map(v => Math.round(v*1000)).join(",");
  // Places found for a mounted part stay usable while it and its followers are the same.
  const movers = () => editing() ? [marked, alone.checked, ...carried].join() : "";
  let pooled = "";
  async function search(point) {
    if (pooled !== movers()) { pool = new Map(); pooled = movers(); }
    const [x, y, z] = flip(point);
    const result = await (await (editing()
      ? call("/move-search", {piece: marked, alone: alone.checked ? 1 : 0, x, y, z})
      : call("/search", {part: selected, color: colourSelect.value, x, y, z}))).json();
    focus = point;
    complete = result.complete;
    for (const candidate of result.candidates) pool.set(candidate.id, candidate);
    return result;
  }
  async function propose(hit) {
    if (!selected) { say("Välj en del först."); return; }
    cancel();
    say("Söker placeringar…");
    const geometry = await mesh(selected, colourSelect.value);
    const result = await search(hit.point);
    if (!pool.size) {
      say(result.reason === "inventory" ? "Delen är slut i dellistan." : "Ingen verifierad placering just där.");
      return;
    }
    // Prefer the side of the surface that was clicked.
    const score = c => length(sub(middle(c), hit.point)) + (dot(sub(middle(c), hit.point), hit.normal) < 0 ? 1000 : 0);
    ghost = {mesh: geometry};
    show([...pool.values()].sort((a, b) => score(a) - score(b))[0]);
  }
  function direction(name) {
    if (name === "up" || name === "down") return [0, name === "up" ? 1 : -1, 0];
    const {right} = camera();
    const side = Math.abs(right[0]) >= Math.abs(right[2]) ? [Math.sign(right[0]), 0, 0] : [0, 0, Math.sign(right[2])];
    const away = cross([0, 1, 0], side);
    return {right: side, left: mul(side, -1), away, near: mul(away, -1)}[name];
  }
  // Where the part being moved is now: the proposal, or the marked part itself.
  function current() {
    if (!editing()) return ghost.candidate;
    if (pending?.candidate) return pending.candidate;
    const piece = pieces.find(each => each.id === marked);
    const centre = mul(add(piece.mesh.lo, piece.mesh.hi), 0.5);
    return {position: flip(piece.offset), rotation: sceneTurn(piece.turn),
            center: flip(add(apply(piece.turn, centre), piece.offset))};
  }
  // Show a new place; in edit mode it is saved first when the user is done.
  async function take(candidate) {
    if (!editing()) { show(candidate); return; }
    // With other parts hanging on this one, ask whether they all fit first.
    if (carried.length) await call("/move", {...moveFields(candidate), dry_run: 1});
    const piece = pieces.find(each => each.id === marked);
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
  // A quarter turn of an orientation about a unit axis of the scene.
  function quarterTurn(m, axis, sign) {
    const columns = [0, 1, 2].map(column => {
      const v = [m[column], m[3 + column], m[6 + column]];
      return add(mul(cross(axis, v), sign), mul(axis, dot(axis, v)));
    });
    return [0, 1, 2].flatMap(row => columns.map(column => column[row]));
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
    await search(add(flip(here.position), delta));
    focus = target;
    const reach = c => length(sub(middle(c), target));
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
  async function commit(path, fields, message) {
    await call(path, fields);
    const kept = path === "/move" ? {pool, focus} : null;
    cancel();
    if (kept) ({pool, focus} = kept);
    await load();
    await joining;  // Which parts follow decides whether the places still hold.
    render();
    if (path !== "/move" && !onlyRemaining.hidden) {  // Stock counts have changed.
      await listParts(pages);
      await refreshColours();
    }
    say(message);
  }
  const actions = {
    left: () => step("left"), right: () => step("right"), away: () => step("away"), near: () => step("near"),
    up: () => step("up"), down: () => step("down"),
    rotateleft: () => rotate(false, -1), rotateright: () => rotate(false, 1),
    tipup: () => rotate(true, -1), tipdown: () => rotate(true, 1),
    place: () => ghost ? commit("/add", {placement: ghost.candidate.id}, "Delen är monterad. Klicka för nästa.")
      : confirm(),
    cancel: async () => {
      if (pending) { discard(); say("Ändringen är avbruten."); return; }
      cancel(); say("Avbrutet.");
    },
    // With a part still only proposed, undo just takes the proposal away.
    undo: async () => {
      if (ghost) { cancel(); say("Förslaget togs bort."); return; }
      if (pending) { discard(); say("Ändringen är avbruten."); return; }
      await commit("/undo", {}, "Senaste ändringen är ångrad.");
    },
    seed: async () => {
      if (!selected) { say("Välj en del först."); return; }
      await commit("/seed", {part: selected, color: colourSelect.value}, "Första delen är monterad.");
      frame(); updateDepth(); render();
    },
    reset: async () => { frame(); updateDepth(); render(); },
    build: async () => {
      await settle();
      cancel(); setMode("build");
      say(selected ? "Klicka på den del du vill bygga på." : "Välj en del att bygga med.");
    },
    edit: async () => {
      await settle();
      cancel(); setMode("edit");
      say("Klicka på den del du vill ändra.");
    },
    remove: async () => {
      discard();
      await commit("/remove", {piece: marked}, "Delen är borttagen. Klicka på nästa att ändra.");
    },
    joint: async () => {
      if (jointOn) { turning(null); say("Ledvridningen är avstängd."); return; }
      await settle();
      await joining;
      if (!joints.length) return;
      turning(joints[0].id);
      jointAxis.disabled = !joints.some(each => each.ball);
      say("Vrid med knapparna." + (joints.length > 1 ? " Klicka på en annan del den sitter mot för att byta led." : ""));
    },
    turnback: () => turnJoint(-22.5), turnforward: () => turnJoint(22.5),
    pick: async () => {
      await settle();
      eyedropper(!picking());
      say(picking() ? "Klicka på en monterad del för att välja samma del och färg." : "Pipetten är avstängd.");
    },
  };
  async function run(work) {
    if (busy) return;
    busy = true;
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
      busy = false;
      delete root.dataset.busy;
    }
  }
  root.querySelectorAll("[data-action]").forEach(element =>
    element.addEventListener("click", e => {
      // A pointer click must not leave the button swallowing the arrow keys.
      if (e.detail > 0) canvas.focus({preventScroll: true});
      run(actions[element.dataset.action]);
    }));

  // Straight views of the whole model, from the front, a side or above.
  const VIEWS = {front: [0, 0], back: [Math.PI, 0], left: [-Math.PI/2, 0], right: [Math.PI/2, 0],
                 top: [0, Math.PI/2], bottom: [0, -Math.PI/2]};
  function look(name) {
    const [turn, tilt] = VIEWS[name];
    center = bounds().middle; radius = bounds().size; zoom = 1;
    yaw = Math.atan2(front[0], front[2]) + turn; pitch = tilt;
    updateDepth(); render();
  }
  // A menu closes when something is chosen in it or somewhere else is pressed.
  const menus = root.querySelectorAll("details.menu");
  document.addEventListener("pointerdown", e => menus.forEach(menu => { if (!menu.contains(e.target)) menu.open = false; }));
  root.querySelectorAll(".choices button").forEach(element => element.addEventListener("click",
    () => { element.closest("details").open = false; }));
  root.querySelectorAll("[data-view]").forEach(element => element.addEventListener("click", e => {
    if (e.detail > 0) canvas.focus({preventScroll: true});
    look(element.dataset.view);
  }));

  // The line of sight through a point on the screen.
  function sight(point) {
    const view = camera();
    const nx = (point[0] - view.rect.left) / view.rect.width * 2 - 1;
    const ny = 1 - (point[1] - view.rect.top) / view.rect.height * 2;
    const origin = add(add(center, add(mul(view.right, nx/view.sx), mul(view.up, ny/view.sy))), mul(view.back, depth));
    return {origin, ray: mul(view.back, -1)};
  }
  function intersect(point, skip = null) {
    const {origin, ray} = sight(point);
    let best = null;
    const placed = pieces.map(displayed);
    const shown = skip ? placed.filter(piece => !skip.has(piece.id))
      : ghost ? [...placed, {...ghost, proposal: true}] : placed;
    for (const instance of shown) {
      const {mesh, turn, offset} = instance;
      const o = inverse(turn, sub(origin, offset)), d = inverse(turn, ray);
      let near = -Infinity, far = Infinity;
      for (let k = 0; k < 3; k++) {
        const a = (mesh.lo[k]-o[k]) / (d[k] || 1e-12), b = (mesh.hi[k]-o[k]) / (d[k] || 1e-12);
        near = Math.max(near, Math.min(a, b)); far = Math.min(far, Math.max(a, b));
      }
      if (near > far || (best && near > best.t)) continue;
      const p = mesh.positions;
      for (let i = 0; i < p.length; i += 9) {
        const a = [p[i], p[i+1], p[i+2]];
        const e = [p[i+3]-a[0], p[i+4]-a[1], p[i+5]-a[2]], f = [p[i+6]-a[0], p[i+7]-a[1], p[i+8]-a[2]];
        const h = cross(d, f), det = dot(e, h);
        if (Math.abs(det) < 1e-9) continue;
        const s = sub(o, a), u = dot(s, h) / det;
        if (u < 0 || u > 1) continue;
        const q = cross(s, e), v = dot(d, q) / det;
        if (v < 0 || u + v > 1) continue;
        const t = dot(f, q) / det;
        if (t <= 0 || (best && t >= best.t)) continue;
        let normal = apply(turn, cross(e, f));
        normal = mul(normal, (dot(normal, ray) > 0 ? -1 : 1) / length(normal));
        best = {t, point: add(origin, mul(ray, t)), normal,
                id: instance.id, part: instance.part, colour: instance.colour, proposal: instance.proposal};
      }
    }
    return best;
  }

  // The proposed part, or in edit mode the marked one, can be dragged.
  function hold(point) {
    if (busy || picking() || jointOn) return null;
    const hit = intersect(point);
    if (!hit || !(hit.proposal || editing() && hit.id === marked)) return null;
    return {at: hit.point, part: hit.proposal ? ghost : displayed(pieces.find(piece => piece.id === marked)),
            ghost: Boolean(hit.proposal), ids: new Set(hit.proposal ? [] : [marked, ...followers()])};
  }
  // Where the held part would be with the pointer here. On top of a surface it
  // rests on it; in the open it stays at the height where it was taken.
  function dragTo(point) {
    const {at, part, ids} = grab;
    const hit = intersect(point, ids);
    let to = hit?.point;
    if (!to) {
      const {origin, ray} = sight(point);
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
    grab = null; drag = null;
    canvas.classList.remove("dragging");
    render();
  }

  const points = new Map();
  let pressed = null;
  const distance = () => { const [a, b] = [...points.values()]; return Math.hypot(a[0]-b[0], a[1]-b[1]); };
  const magnify = ratio => { zoom = clamp(zoom * ratio, 0.35, 16); render(); };
  function orbit(dx, dy) { yaw -= dx*0.008; pitch = clamp(pitch + dy*0.008, -1.5, 1.5); render(); }
  function pan(dx, dy) {
    const view = camera();
    center = add(center, add(mul(view.right, -2*dx/view.rect.width/view.sx), mul(view.up, 2*dy/view.rect.height/view.sy)));
    updateDepth(); render();
  }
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
    if (points.size === 2) { if (before > 0) magnify(distance()/before); }
    else if (grab) { drag = dragTo([e.clientX, e.clientY]); canvas.classList.add("dragging"); render(); }
    else (e.shiftKey ? pan : orbit)(e.clientX-old[0], e.clientY-old[1]);
  });
  canvas.addEventListener("pointerup", e => {
    const down = points.delete(e.pointerId), dropped = drag;
    grab = null;
    canvas.classList.remove("dragging");
    if (down && dropped) run(() => drop(dropped)).finally(release);
    else if (down && pressed) {
      const hit = intersect([e.clientX, e.clientY]);
      if (!hit) say("Klicka på en monterad del.");
      else if (editing()) {
        // Pressing the part being changed leaves the change as it is.
        if (hit.id !== marked) run(async () => { await settle(); choosePiece(hit.id); });
      }
      else if (picking()) { eyedropper(false); select(hit.part, hit.colour); }
      else run(async () => {
        const confirmed = hit.proposal;
        await settle();
        if (!confirmed) await propose(hit);
      });
    }
    pressed = null;
  });
  for (const event of ["pointercancel", "lostpointercapture"])
    canvas.addEventListener(event, e => { if (points.delete(e.pointerId) && grab) release(); });
  canvas.addEventListener("wheel", e => { e.preventDefault(); magnify(Math.exp(-e.deltaY*0.001)); }, {passive: false});
  document.addEventListener("keydown", e => {
    const open = root.querySelector("details.menu[open]");
    if (e.key === "Escape" && open) { e.preventDefault(); open.open = false; return; }
    if (e.target.closest("input, select, textarea, a, button, summary") || e.altKey || e.metaKey) return;
    let name = null;
    const arrows = {ArrowLeft: ["left", -24, 0], ArrowRight: ["right", 24, 0], ArrowUp: ["away", 0, -24], ArrowDown: ["near", 0, 24]};
    if (e.ctrlKey) { if (e.key.toLowerCase() === "z") name = "undo"; }
    else if (arrows[e.key] && (!ghost || e.shiftKey)) { e.preventDefault(); orbit(arrows[e.key][1], arrows[e.key][2]); return; }
    else if (arrows[e.key]) name = arrows[e.key][0];
    else if (e.key === "+" || e.key === "=") magnify(1.2);
    else if (e.key === "-") magnify(1/1.2);
    else if (/^[1-6]$/.test(e.key)) look(Object.keys(VIEWS)[e.key - 1]);
    else if (e.key === "Escape" && picking()) name = "pick";
    else if (e.key === "Escape" && jointing()) name = "joint";
    else if (e.key === "Escape" && editing()) name = pending ? "cancel" : "build";
    else name = {l: "joint", L: "joint", ",": "turnback", ".": "turnforward", i: "pick", I: "pick", PageUp: "up", PageDown: "down", b: "build", B: "build", e: "edit", E: "edit", Delete: "remove", Backspace: "remove", r: "rotateright", R: "rotateleft", t: "tipup", T: "tipdown", Enter: "place", Escape: "cancel", Home: "reset"}[e.key];
    // A tool of another mode is hidden and its key does nothing.
    if (name && !button(name).disabled && !button(name).hidden && !button(name).closest("[hidden]")) { e.preventDefault(); run(actions[name]); }
  });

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
        if (!ghost) select(part.part_id, part.color);
        else run(async () => { await settle(); select(part.part_id, part.color); });
      });
      return item;
    }));
    if (!parts.length) partList.textContent = "Inga delar hittades.";
    partList.scrollTop = scrolled;
    colourSelect.hidden = !selected && parts.some(part => part.color !== undefined);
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
    typing = setTimeout(() => busy ? searchSoon(200) : run(searchParts), delay);
  };
  query.addEventListener("input", () => searchSoon(1000));
  root.querySelector("#part-search").addEventListener("click", () => run(searchParts));
  query.addEventListener("keydown", e => { if (e.key === "Enter") run(searchParts); });
  category.addEventListener("change", () => { browsed = category.value; partList.scrollTop = 0; run(() => listParts()); });
  onlyRemaining.addEventListener("change", () => run(() => listParts()));
  more.addEventListener("click", () => run(() => listParts(pages + 1)));
  pieceColour.addEventListener("change", () => {
    const piece = pieces.find(each => each.id === marked);
    if (busy) { pieceColour.value = String(pending?.colour ?? piece.colour); return; }
    run(async () => {
      const value = pieceColour.value, same = value === String(piece.colour);
      change({colour: same ? null : value, mesh: same ? null : await mesh(piece.shape, value)});
    });
  });
  // A new colour keeps the proposed part where it is.
  colourSelect.addEventListener("change", () => {
    const proposed = ghost?.candidate;
    cancel(); mark(); paintList(); say("Klicka på den del du vill bygga på.");
    if (proposed) run(async () => {
      const geometry = await mesh(selected, colourSelect.value);
      await search(middle(proposed));
      const same = [...pool.values()].find(c => turnKey(c) === turnKey(proposed)
        && length(sub(middle(c), middle(proposed))) < 0.1);
      if (same) { ghost = {mesh: geometry}; show(same); }
    });
  });
  // Leaving the page must not lose the proposed part either.
  root.parentElement.querySelectorAll("a[href]").forEach(link => link.addEventListener("click", e => {
    if (!ghost && !pending || e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    run(async () => { await settle(); location.assign(link.href); });
  }));
  new ResizeObserver(render).observe(canvas);
  canvas.addEventListener("webglcontextlost", e => { e.preventDefault(); say("3D-visningen avbröts. Ladda om sidan."); });
  run(async () => {
    await load();
    frame(); updateDepth(); render();
    const choices = await (await call("/categories")).json();
    category.append(...choices.categories.map(name => new Option(name, name)));
    onlyRemaining.hidden = !choices.finite;
    // The whole catalog is too much to browse, so start among the bricks.
    if (!choices.finite && choices.categories.includes("Brick")) category.value = browsed = "Brick";
    await listParts();
    say(pieces.length ? "Välj en del och klicka på den del du vill bygga på." : "Välj en del och montera den första.");
    canvas.dataset.ready = "true";
  });
})();
