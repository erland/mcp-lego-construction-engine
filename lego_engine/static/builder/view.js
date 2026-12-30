// Draws the parts as instances of one mesh each, and keeps the camera.
import {add, sub, mul, dot, cross, length, clamp, apply, inverse} from "./math.js";

// scene() lists what to draw, pieces() what the camera frames and front() the model's front.
export function createView(canvas, {say, scene, pieces, front, drawn}) {
  const gl = canvas.getContext("webgl", { antialias: true, alpha: false });
  if (!gl) { say("3D-visning stöds inte i den här webbläsaren."); canvas.hidden = true; return null; }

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
      // 1 is a part that moves or turns with another (cyan), 2 the proposed or marked part (orange, opaque),
      // -1 a part outside what is being shown, washed out towards the background.
      bool marked = ghost > 1.5;
      vec3 c = marked ? mix(vColor, vec3(1.0, 0.62, 0.0), 0.8) : mix(vColor, vec3(0.1, 0.85, 1.0), 0.7 * max(ghost, 0.0));
      vec3 shade = c * light;
      // Edge lines are darker than a light surface and lighter than a dark one.
      if (line > 0.5) shade = dot(shade, vec3(0.3, 0.6, 0.1)) > 0.35 ? shade * 0.45 : mix(shade, vec3(0.85), 0.55);
      bool dimmed = ghost < -0.5;
      if (dimmed) shade = mix(shade, vec3(0.91, 0.94, 0.95), 0.55);
      gl_FragColor = vec4(shade, marked ? 1.0 : dimmed ? 0.3 : 1.0 - 0.25 * ghost);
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
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) { say("3D-visningen kunde inte starta."); return null; }
  gl.useProgram(program);
  const uniforms = Object.fromEntries(["turn", "offset", "center", "right", "up", "back", "scale", "ghost", "line", "lift"]
    .map(name => [name, gl.getUniformLocation(program, name)]));
  const attributes = ["position", "normal", "colour"].map(name => gl.getAttribLocation(program, name));
  attributes.forEach(location => gl.enableVertexAttribArray(location));

  const HOME = {yaw: 0.55, pitch: 0.55, zoom: 1};
  let {yaw, pitch, zoom} = HOME;
  let center = [0, 0, 0], radius = 100, depth = 1000;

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
    const {solid, faded} = scene();
    solid.forEach(([instance, style]) => draw(instance, style));
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    faded.forEach(([instance, style]) => draw(instance, style));
    drawn?.();
  }
  // Where a point of the scene lands on the canvas, in CSS pixels from its corner.
  function project(point) {
    const view = camera(), p = sub(point, center);
    return [(dot(p, view.right)*view.sx + 1)/2 * view.rect.width, (1 - dot(p, view.up)*view.sy)/2 * view.rect.height];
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
  // The GPU buffers and the outline of one part, from the geometry the server sends.
  function loadMesh(bytes) {
    const data = new DataView(bytes);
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
  }
  function bounds() {
    let lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
    for (const {mesh, turn, offset} of pieces()) {
      for (let corner = 0; corner < 8; corner++) {
        const p = add(apply(turn, [0, 1, 2].map(i => corner >> i & 1 ? mesh.hi[i] : mesh.lo[i])), offset);
        lo = lo.map((v, i) => Math.min(v, p[i])); hi = hi.map((v, i) => Math.max(v, p[i]));
      }
    }
    return pieces().length ? {middle: mul(add(lo, hi), 0.5), size: Math.max(40, length(sub(hi, lo))/2)}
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
  // The line of sight through a point on the screen.
  function sight(point) {
    const view = camera();
    const nx = (point[0] - view.rect.left) / view.rect.width * 2 - 1;
    const ny = 1 - (point[1] - view.rect.top) / view.rect.height * 2;
    const origin = add(add(center, add(mul(view.right, nx/view.sx), mul(view.up, ny/view.sy))), mul(view.back, depth));
    return {origin, ray: mul(view.back, -1)};
  }
  // The nearest surface among the shown parts that the line of sight meets.
  function intersect(point, shown) {
    const {origin, ray} = sight(point);
    let best = null;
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
  const magnify = ratio => { zoom = clamp(zoom * ratio, 0.35, 16); render(); };
  function orbit(dx, dy) { yaw -= dx*0.008; pitch = clamp(pitch + dy*0.008, -1.5, 1.5); render(); }
  function pan(dx, dy) {
    const view = camera();
    center = add(center, add(mul(view.right, -2*dx/view.rect.width/view.sx), mul(view.up, 2*dy/view.rect.height/view.sy)));
    updateDepth(); render();
  }
  // Straight views of the whole model, from the front, a side or above.
  const VIEWS = {front: [0, 0], back: [Math.PI, 0], left: [-Math.PI/2, 0], right: [Math.PI/2, 0],
                 top: [0, Math.PI/2], bottom: [0, -Math.PI/2]};
  function look(name) {
    const [turn, tilt] = VIEWS[name];
    center = bounds().middle; radius = bounds().size; zoom = 1;
    yaw = Math.atan2(front()[0], front()[2]) + turn; pitch = tilt;
    updateDepth(); render();
  }
  return {camera, render, project, thumbnail, loadMesh, frame, updateDepth, sight, intersect,
          orbit, pan, magnify, look, VIEWS};
}
