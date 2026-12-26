// Vectors and orientations, in the coordinates of the scene.
export const add = (a, b) => a.map((v, i) => v + b[i]);
export const sub = (a, b) => a.map((v, i) => v - b[i]);
export const mul = (a, k) => a.map(v => v * k);
export const dot = (a, b) => a[0]*b[0] + a[1]*b[1] + a[2]*b[2];
export const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
export const length = a => Math.hypot(...a);
export const clamp = (v, min, max) => Math.max(min, Math.min(max, v));
// The scene flips LDraw's Y and Z axes; the same flip converts back.
export const flip = v => [v[0], -v[1], -v[2]];
export const sceneTurn = r => { const s = [1, -1, -1]; return r.map((v, i) => v * s[Math.floor(i/3)] * s[i % 3]); };
export const apply = (m, v) => [0, 1, 2].map(i => m[3*i]*v[0] + m[3*i+1]*v[1] + m[3*i+2]*v[2]);
export const inverse = (m, v) => [0, 1, 2].map(i => m[i]*v[0] + m[3+i]*v[1] + m[6+i]*v[2]);
export const middle = candidate => flip(candidate.center);
export const turnKey = candidate => candidate.rotation.map(v => Math.round(v*1000)).join(",");
// A quarter turn of an orientation about a unit axis of the scene.
export function quarterTurn(m, axis, sign) {
  const columns = [0, 1, 2].map(column => {
    const v = [m[column], m[3 + column], m[6 + column]];
    return add(mul(cross(axis, v), sign), mul(axis, dot(axis, v)));
  });
  return [0, 1, 2].flatMap(row => columns.map(column => column[row]));
}
