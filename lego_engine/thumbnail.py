"""Small, bounded, opaque PNG previews from the same mesh as the WebGL viewer."""
from collections import OrderedDict
from threading import Lock
from math import sin, cos, pi
from typing import Literal
import struct
import zlib

import numpy as np

from .preview import HEADER, VERTEX, PreviewUnavailable, preview_snapshot

WIDTH, HEIGHT = 320, 200
DETAIL_WIDTH, DETAIL_HEIGHT = 640, 400
PreviewView = Literal['isometric', 'opposite', 'top', 'bottom', 'positive_x',
                      'negative_x', 'positive_z', 'negative_z']
# Camera angles in scene coordinates, named by the direction in LDraw coordinates
# (scene Y and Z are flipped relative to LDraw).
VIEWS = {
    'isometric': (pi/4, .48), 'opposite': (pi/4+pi, .48),
    'top': (0, pi/2), 'bottom': (0, -pi/2),
    'positive_x': (pi/2, 0), 'negative_x': (-pi/2, 0),
    'positive_z': (pi, 0), 'negative_z': (0, 0),
}
BACKGROUND = (232, 240, 243)
MAX_PIXEL_TESTS = 12_000_000
CACHE_SIZE = 128


def png(rgb):
    height, width, _ = rgb.shape

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    scanlines = b''.join(b'\0' + row.tobytes() for row in rgb)
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>2I5B', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(scanlines))
            + chunk(b'IEND', b''))


def rasterize(triangles, colors, width=WIDTH, height=HEIGHT, *, depth_edge_threshold=None):
    """Orthographic screen-space triangles, nearest (largest Z) wins per pixel."""
    image = np.full((height * width, 3), BACKGROUND, dtype=np.uint8)
    depth = np.full(height * width, -np.inf, dtype=np.float32)
    lo = np.maximum(np.floor(triangles[:, :, :2].min(axis=1)).astype(int), 0)
    hi = np.minimum(np.ceil(triangles[:, :, :2].max(axis=1)).astype(int), [width-1, height-1])
    sizes = np.maximum(hi - lo + 1, 0)
    areas = sizes.prod(axis=1)
    # Bound total rasterization work, including any overlapping surfaces.
    ends = np.cumsum(areas, dtype=np.int64)
    if len(ends) and ends[-1] > MAX_PIXEL_TESTS:
        raise PreviewUnavailable('Modellen är för komplex för en miniatyrbild.')
    start = 0
    while start < len(triangles):
        total = ends[start-1] if start else 0
        stop = max(start + 1, int(np.searchsorted(ends, total + 200_000, side='right')))
        local = np.repeat(np.arange(start, stop), areas[start:stop])
        if len(local):
            # Pixel offset inside each triangle's bounding box.
            offsets = np.arange(len(local)) - ((ends[local] - areas[local]) - total)
            x = lo[local, 0] + offsets % sizes[local, 0]
            y = lo[local, 1] + offsets // sizes[local, 0]
            a, b, c = np.moveaxis(triangles[local], 1, 0)
            ab, ac = b-a, c-a
            denom = ab[:, 0]*ac[:, 1] - ab[:, 1]*ac[:, 0]
            valid = np.abs(denom) > 1e-8
            denom = np.where(valid, denom, 1)
            px, py = x+0.5-a[:, 0], y+0.5-a[:, 1]
            u = (px*ac[:, 1] - py*ac[:, 0]) / denom
            v = (ab[:, 0]*py - ab[:, 1]*px) / denom
            inside = valid & (u >= 0) & (v >= 0) & (u+v <= 1)
            inds = y[inside]*width + x[inside]
            z = (a[inside, 2] + u[inside]*ab[inside, 2] + v[inside]*ac[inside, 2]).astype(np.float32)
            np.maximum.at(depth, inds, z)
            nearest = z == depth[inds]
            image[inds[nearest]] = colors[local[inside][nearest]]
        start = stop
    image = image.reshape(height, width, 3)
    if depth_edge_threshold is not None:
        # Distinguish same-colour surfaces at different depths (e.g. studs seen
        # directly from above). Mark the near side of discontinuities only.
        z = depth.reshape(height, width)
        edge = np.zeros_like(z, dtype=bool)
        for a, b, near_a, near_b in (
            (z[:, :-1], z[:, 1:], edge[:, :-1], edge[:, 1:]),
            (z[:-1, :], z[1:, :], edge[:-1, :], edge[1:, :]),
        ):
            both = np.isfinite(a) & np.isfinite(b)
            near_a |= both & (a > b + depth_edge_threshold)
            near_b |= both & (b > a + depth_edge_threshold)
        image[edge] = (image[edge] * .65).astype(np.uint8)
    return image


def thumbnail_from_mesh(data, view: PreviewView = "isometric", width=WIDTH, height=HEIGHT):
    _, count, *bounds = HEADER.unpack_from(data)
    vertices = np.frombuffer(data, dtype=VERTEX, offset=HEADER.size, count=count)
    center = (np.array(bounds[:3]) + bounds[3:]) / 2
    # The default matches the interactive viewer; axis views use LDraw coordinates.
    yaw, pitch = VIEWS[view]
    back = np.array([cos(pitch)*sin(yaw), sin(pitch), cos(pitch)*cos(yaw)])
    right = np.array([cos(yaw), 0, -sin(yaw)])
    up = np.cross(back, right)
    projected = ((vertices['position'] - center) @ np.stack([right, -up, back]).T).astype(np.float32)
    extent = np.ptp(projected[:, :2], axis=0)
    scale = min((width-24)/max(1, extent[0]), (height-24)/max(1, extent[1]))
    projected[:, :2] = ((projected[:, :2] - (projected[:, :2].max(axis=0)+projected[:, :2].min(axis=0))/2)
                         * scale + np.array([width/2, height/2]))
    normals = vertices['normal'][::3].copy()
    normals[normals @ back < 0] *= -1
    light = np.array([.5, 1, .65]); light /= np.linalg.norm(light)
    fill = np.array([-.9, .25, -.5]); fill /= np.linalg.norm(fill)
    shade = .48 + .43*np.maximum(0, normals @ light) + .09*np.maximum(0, normals @ fill)
    colors = np.clip(vertices['color'][::3, :3]*shade[:, None], 0, 255).astype(np.uint8)
    # Orthographic views may otherwise hide same-colour studs in a flat colour.
    edge_threshold = max(.65, 3/scale) if view not in ('isometric', 'opposite') else None
    return png(rasterize(projected.reshape(-1, 3, 3), colors, width, height,
                         depth_edge_threshold=edge_threshold))


class ThumbnailCache:
    """Bounded process-local cache; private models are checked even on cache hits."""
    def __init__(self):
        self.items = OrderedDict()
        self.lock = Lock()

    def get(self, engine, model_id, revision, owner, view: PreviewView = "isometric", *, detailed=False):
        model = engine.inspect_model(model_id, owner=owner)
        if model['revision'] != revision:
            raise ValueError(f'Stale revision: current revision is {model["revision"]}')
        key = (owner, model_id, revision, view, detailed)
        # One generation at a time prevents concurrent large mesh/raster allocations.
        with self.lock:
            if key not in self.items:
                mesh = preview_snapshot(engine, model)
                if detailed:
                    try:
                        data = thumbnail_from_mesh(mesh, view, DETAIL_WIDTH, DETAIL_HEIGHT)
                    except PreviewUnavailable:
                        # Keep the existing work limit; fall back to the thumbnail size.
                        data = thumbnail_from_mesh(mesh, view)
                else:
                    data = thumbnail_from_mesh(mesh, view)
                self.items[key] = data
                if len(self.items) > CACHE_SIZE:
                    self.items.popitem(last=False)
            self.items.move_to_end(key)
            return self.items[key]
