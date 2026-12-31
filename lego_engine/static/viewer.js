/* Lightweight, same-origin WebGL model preview. No rendering jobs or CDN. */
(() => {
  "use strict";
  const canvas = document.querySelector("#model-canvas");
  if (!canvas) return;
  const status = document.querySelector("#viewer-status");
  const controls = document.querySelector("#viewer-controls");
  const working = on => canvas.closest(".viewer").classList.toggle("is-working", on);
  const fail = message => {
    working(false);
    status.textContent = message;
    canvas.hidden = true;
    controls.hidden = true;
  };
  const gl = canvas.getContext("webgl", { antialias: true, alpha: false });
  if (!gl) { fail("3D-visning stöds inte i den här webbläsaren."); return; }

  const vs = `
    attribute vec3 position;
    attribute vec3 normal;
    attribute vec4 colour;
    uniform vec3 center, right, up, back;
    uniform vec3 scale;
    varying vec3 vNormal;
    varying vec3 vColor;
    void main() {
      vec3 p = position - center;
      gl_Position = vec4(dot(p, right)*scale.x, dot(p, up)*scale.y,
                        -dot(p, back)*scale.z, 1.0);
      vNormal = normal;
      vColor = colour.rgb;
    }`;
  const fs = `
    precision mediump float;
    varying vec3 vNormal;
    varying vec3 vColor;
    void main() {
      vec3 n = normalize(vNormal);
      if (!gl_FrontFacing) n = -n;
      float light = 0.48 + 0.43 * max(0.0, dot(n, normalize(vec3(0.5, 1.0, 0.65))))
                         + 0.09 * max(0.0, dot(n, normalize(vec3(-0.9, 0.25, -0.5))));
      gl_FragColor = vec4(vColor * light, 1.0);
    }`;
  function shader(type, source) {
    const s = gl.createShader(type);
    gl.shaderSource(s, source);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error("shader");
    return s;
  }
  let program;
  try {
    program = gl.createProgram();
    gl.attachShader(program, shader(gl.VERTEX_SHADER, vs));
    gl.attachShader(program, shader(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error("program");
    gl.useProgram(program);
  } catch (_) { fail("3D-visningen kunde inte starta."); return; }

  const uniforms = Object.fromEntries(["center", "right", "up", "back", "scale"].map(
    name => [name, gl.getUniformLocation(program, name)]));
  let count = 0, center, radius, yaw = Math.PI / 4, pitch = 0.48, zoom = 1;
  let buffer;
  const clamp = (v, min, max) => Math.max(min, Math.min(max, v));
  const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
  function render() {
    if (!count || gl.isContextLost()) return;
    const rect = canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(1, Math.round(rect.width * dpr)), h = Math.max(1, Math.round(rect.height * dpr));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    gl.viewport(0, 0, w, h);
    const back = [Math.cos(pitch)*Math.sin(yaw), Math.sin(pitch), Math.cos(pitch)*Math.cos(yaw)];
    const right = [Math.cos(yaw), 0, -Math.sin(yaw)];
    const up = cross(back, right);
    const span = 1.12 * radius / zoom, aspect = w/h;
    gl.uniform3fv(uniforms.center, center);
    gl.uniform3fv(uniforms.right, right);
    gl.uniform3fv(uniforms.up, up);
    gl.uniform3fv(uniforms.back, back);
    gl.uniform3f(uniforms.scale, 1/(span*Math.max(1,aspect)), 1/(span*Math.max(1,1/aspect)), 1/(radius*1.1));
    gl.clearColor(0.91, 0.94, 0.95, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.drawArrays(gl.TRIANGLES, 0, count);
  }
  function rotate(dx, dy) {
    yaw -= dx * 0.008;
    pitch = clamp(pitch + dy * 0.008, -1.5, 1.5);
    render();
  }
  function magnify(ratio) { zoom = clamp(zoom * ratio, 0.35, 8); render(); }
  function reset() { yaw = Math.PI/4; pitch = 0.48; zoom = 1; render(); }
  const points = new Map();
  function distance() {
    const [a,b] = [...points.values()];
    return Math.hypot(a[0]-b[0], a[1]-b[1]);
  }
  canvas.addEventListener("pointerdown", e => {
    if (points.size >= 2 || (e.pointerType === "mouse" && e.button !== 0)) return;
    canvas.setPointerCapture(e.pointerId);
    points.set(e.pointerId, [e.clientX, e.clientY]);
  });
  canvas.addEventListener("pointermove", e => {
    const old = points.get(e.pointerId);
    if (!old) return;
    const d = points.size === 2 ? distance() : 0;
    points.set(e.pointerId, [e.clientX, e.clientY]);
    if (points.size === 2) { if (d > 0) magnify(distance()/d); }
    else rotate(e.clientX-old[0], e.clientY-old[1]);
  });
  for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) {
    canvas.addEventListener(event, e => points.delete(e.pointerId));
  }
  canvas.addEventListener("wheel", e => { e.preventDefault(); magnify(Math.exp(-e.deltaY*0.001)); }, {passive:false});
  canvas.addEventListener("keydown", e => {
    const commands = {ArrowLeft:()=>rotate(-24,0), ArrowRight:()=>rotate(24,0),
      ArrowUp:()=>rotate(0,-24), ArrowDown:()=>rotate(0,24), "+":()=>magnify(1.2),
      "=":()=>magnify(1.2), "-":()=>magnify(1/1.2), Home:reset};
    if (Object.hasOwn(commands,e.key)) { e.preventDefault(); commands[e.key](); }
  });
  document.querySelector("#viewer-in").addEventListener("click", () => magnify(1.2));
  document.querySelector("#viewer-out").addEventListener("click", () => magnify(1/1.2));
  document.querySelector("#viewer-reset").addEventListener("click", reset);
  new ResizeObserver(render).observe(canvas);
  canvas.addEventListener("webglcontextlost", e => {
    e.preventDefault(); fail("3D-visningen avbröts. Ladda om sidan för att försöka igen.");
  });
  async function load() {
    working(true);
    try {
      const response = await fetch(canvas.dataset.mesh, {credentials:"same-origin", cache:"no-store"});
      if (!response.ok) {
        const messages = {401:"Logga in igen för att visa modellen.", 404:"Modellen finns inte.",
          409:"Modellen har ändrats. Ladda om sidan.", 422:"Modellen kan inte förhandsvisas. MPD-nedladdning finns kvar."};
        fail(messages[response.status] || "3D-geometrin kunde inte hämtas.");
        return;
      }
      const bytes = await response.arrayBuffer();
      const view = new DataView(bytes);
      if (bytes.byteLength < 32 || view.getUint32(0, false) !== 0x4c45474f) throw new Error("format");
      count = view.getUint32(4,true);
      if (!count || count > 1500000 || count % 3 || bytes.byteLength !== 32+28*count) throw new Error("size");
      const lo = [8,12,16].map(i=>view.getFloat32(i,true));
      const hi = [20,24,28].map(i=>view.getFloat32(i,true));
      center = lo.map((v,i)=>(v+hi[i])/2);
      radius = Math.max(1, Math.hypot(...hi.map((v,i)=>v-lo[i]))/2);
      buffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferData(gl.ARRAY_BUFFER,new Uint8Array(bytes,32),gl.STATIC_DRAW);
      for (const [name,n,type,normalized,offset] of [
        ["position",3,gl.FLOAT,false,0], ["normal",3,gl.FLOAT,false,12], ["colour",4,gl.UNSIGNED_BYTE,true,24]]) {
        const location = gl.getAttribLocation(program,name);
        gl.enableVertexAttribArray(location);
        gl.vertexAttribPointer(location,n,type,normalized,28,offset);
      }
      gl.enable(gl.DEPTH_TEST);
      if(gl.getError() !== gl.NO_ERROR) throw new Error("buffer");
      controls.hidden = false;
      status.textContent = "Dra för att rotera. Scrolla eller nyp för att zooma.";
      reset();
      working(false);
      canvas.dataset.ready = "true";
    } catch (_) { count = 0; fail("3D-geometrin kunde inte visas. Prova att ladda om sidan."); }
  }
  load();
})();
