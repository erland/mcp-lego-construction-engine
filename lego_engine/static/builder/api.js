// Calls to the builder's JSON routes, and the geometry they return.
export function createApi(root, {revision, loadMesh}) {
  const meshes = new Map();
  async function call(path, fields) {
    const options = {credentials: "same-origin", cache: "no-store"};
    if (fields) {
      options.method = "POST";
      options.body = new URLSearchParams({csrf: root.dataset.csrf, revision: revision(), ...fields});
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
      return loadMesh(await response.arrayBuffer());
    })().catch(error => { meshes.delete(key); throw error; }));
    return meshes.get(key);
  }
  return {call, mesh};
}
