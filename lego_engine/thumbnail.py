"""Small, bounded PNG previews from the same mesh as the WebGL viewer."""
from collections import OrderedDict
from itertools import product
from threading import Lock
from math import atan2, cos, pi, radians, sin
from typing import Literal
import struct
import zlib

import numpy as np
from app.mesh.scene import TO_SCENE
from .model_frame import ModelFrame

from .preview import (HEADER, VERTEX, PreviewUnavailable, preview_snapshot, mesh_bounds, combine_meshes)

WIDTH, HEIGHT = 320, 200
DETAIL_WIDTH, DETAIL_HEIGHT = 640, 400
# A large preview takes the model's own proportions within these sides.
LARGE_SIDE, FIT_SIDE = 1200, 240
# Tried in turn, largest first, until the model can be drawn within the work limit.
LARGE_SIDES = (LARGE_SIDE, 1000, 840, 720)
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
# Raise when thumbnails are drawn differently, so that kept ones are drawn again.
RENDERER = 1


def png(rgb):
    height, width, _ = rgb.shape

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    scanlines = b''.join(b'\0' + row.tobytes() for row in rgb)
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>2I5B', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(scanlines))
            + chunk(b'IEND', b''))


def rasterize(triangles, colors, width=WIDTH, height=HEIGHT, *, depth_edge_threshold=None, alpha=None, xray_translucent=False):
    """Orthographic screen-space triangles, nearest (largest Z) wins per pixel."""
    image = np.full((height * width, 3), BACKGROUND, dtype=np.uint8)
    depth = np.full(height * width, -np.inf, dtype=np.float32)
    translucent = alpha is not None and np.any(alpha < 255)
    if translucent:
        transparent_depth = np.full(height * width, -np.inf, dtype=np.float32)
        transparent_rgb = np.zeros_like(image)
        transparent_alpha = np.zeros(height * width, dtype=np.uint8)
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
            triangles_at_pixel = local[inside]
            opaque = alpha[triangles_at_pixel] == 255 if translucent else np.ones(len(inds), dtype=bool)
            np.maximum.at(depth, inds[opaque], z[opaque])
            nearest = opaque & (z == depth[inds])
            image[inds[nearest]] = colors[triangles_at_pixel[nearest]]
            if translucent:
                transparent = ~opaque & (alpha[triangles_at_pixel] > 0)
                np.maximum.at(transparent_depth, inds[transparent], z[transparent])
                nearest = transparent & (z == transparent_depth[inds])
                transparent_rgb[inds[nearest]] = colors[triangles_at_pixel[nearest]]
                transparent_alpha[inds[nearest]] = alpha[triangles_at_pixel[nearest]]
        start = stop
    if translucent:
        # Composite only the nearest transparent surface in front of opaque
        # geometry by default. Diagnostic x-ray mode deliberately ignores occlusion.
        # No refraction, multiple transparent layers or physical glass.
        visible = np.isfinite(transparent_depth) if xray_translucent else transparent_depth > depth
        amount = transparent_alpha[visible, None].astype(np.float32)/255
        image[visible] = np.rint(transparent_rgb[visible]*amount + image[visible]*(1-amount)).astype(np.uint8)
        depth[visible] = np.maximum(depth[visible], transparent_depth[visible])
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


def thumbnail_from_mesh(data, view: PreviewView = "isometric", width=WIDTH, height=HEIGHT, *, frame=None):
    return png(model_pixels(data, view, width, height, frame=frame))


def camera_angles(frame, azimuth_deg, elevation_deg):
    """A free view: azimuth from the model's front towards its right, elevation above."""
    right, up, forward = frame.vectors
    azimuth, elevation = radians(azimuth_deg), radians(elevation_deg)
    level = [cos(azimuth)*f + sin(azimuth)*r for f, r in zip(forward, right)]
    # Scene Y and Z are flipped relative to LDraw.
    return atan2(level[0], -level[2]), elevation if up[1] < 0 else -elevation


def camera_axes(view):
    """view is a named view or its (yaw, pitch)."""
    yaw, pitch = VIEWS[view] if isinstance(view, str) else view
    back = np.array([cos(pitch)*sin(yaw), sin(pitch), cos(pitch)*cos(yaw)])
    right = np.array([cos(yaw), 0, -sin(yaw)])
    up = np.cross(back, right)
    return np.stack([right, -up, back])


def thumbnail_pixels(data, view: PreviewView = "isometric", width=WIDTH, height=HEIGHT, *,
                     frame_bounds=None, markers_scene=None, numbered_scene=None, xray_translucent=False, fit=False):
    """With fit, width and height are the largest sides and the image is cut to the model."""
    _, count, *bounds = HEADER.unpack_from(data)
    vertices = np.frombuffer(data, dtype=VERTEX, offset=HEADER.size, count=count)
    frame = bounds if frame_bounds is None else frame_bounds
    center = (np.array(frame[:3]) + frame[3:]) / 2
    # The default matches the interactive viewer; axis views use LDraw coordinates.
    camera = camera_axes(view)
    back = camera[2]
    projected = ((vertices['position'] - center) @ camera.T).astype(np.float32)
    # Use the same projected world bounds for all alternatives, not each
    # alternative's own extent. Ordinary previews retain tight framing.
    framing = projected[:, :2] if frame_bounds is None else (
        (np.array(list(product(*zip(frame[:3], frame[3:])))) - center) @ camera.T)[:, :2]
    extent = np.ptp(framing, axis=0)
    scale = min((width-24)/max(1, extent[0]), (height-24)/max(1, extent[1]))
    screen_center = (framing.max(axis=0)+framing.min(axis=0))/2
    if fit:
        width, height = (max(FIT_SIDE, min(side, int(np.ceil(size*scale))+24))
                         for side, size in zip((width, height), extent))
    screen_offset = np.array([width/2, height/2])
    projected[:, :2] = (projected[:, :2] - screen_center) * scale + screen_offset
    normals = vertices['normal'][::3].copy()
    normals[normals @ back < 0] *= -1
    light = np.array([.5, 1, .65]); light /= np.linalg.norm(light)
    fill = np.array([-.9, .25, -.5]); fill /= np.linalg.norm(fill)
    shade = .48 + .43*np.maximum(0, normals @ light) + .09*np.maximum(0, normals @ fill)
    colors = np.clip(vertices['color'][::3, :3]*shade[:, None], 0, 255).astype(np.uint8)
    # Orthographic views may otherwise hide same-colour studs in a flat colour.
    edge_threshold = max(.65, 3/scale) if view not in ('isometric', 'opposite') else None
    image = rasterize(projected.reshape(-1, 3, 3), colors, width, height, depth_edge_threshold=edge_threshold,
                      alpha=vertices['color'][::3, 3], xray_translucent=xray_translucent)
    if markers_scene is not None and len(markers_scene):
        xy = (((np.asarray(markers_scene) - center) @ camera.T)[:, :2] - screen_center) * scale + screen_offset
        # X-ray view of connector centres: intentionally not depth tested.
        for x, y in np.rint(xy).astype(int):
            x0, x1 = max(0, x-4), min(width, x+5)
            y0, y1 = max(0, y-4), min(height, y+5)
            if x0 >= x1 or y0 >= y1:
                continue
            yy, xx = np.ogrid[y0:y1, x0:x1]
            distance = (xx-x)**2 + (yy-y)**2
            tile = image[y0:y1, x0:x1]
            tile[distance <= 16] = (20, 45, 54)
            tile[distance <= 7] = (20, 245, 230)
    if numbered_scene:
        # A label may offer several points, such as the two openings of a
        # hole: point at the one facing the camera.
        anchors = [max(np.atleast_2d(entry), key=lambda point: point @ back) for entry in numbered_scene]
        xy = (((np.asarray(anchors) - center) @ camera.T)[:, :2] - screen_center) * scale + screen_offset
        draw_instance_numbers(image, xy)
    return image


# Fixed comparison tile size: at most two 960x648 contact sheets per request.
COMPARISON_WIDTH, COMPARISON_HEIGHT, LABEL_HEIGHT = 480, 300, 24
HIGHLIGHT_RGB = (255, 80, 175)
DIM_RGB = (173, 180, 185)
DIGITS = ('111 101 101 101 111', '010 110 010 010 111', '111 001 111 100 111',
          '111 001 111 001 111', '101 101 111 001 001', '111 100 111 001 111',
          '111 100 111 101 111', '111 001 010 010 010', '111 101 111 101 111', '111 101 111 001 111')


def draw_instance_numbers(image, positions):
    """Bounded numbered x-ray callouts, packed into non-overlapping label boxes."""
    height, width = image.shape[:2]
    occupied = []
    labels = []
    for number, (x, y) in enumerate(np.rint(positions).astype(int), 1):
        x, y = int(np.clip(x, 0, width-1)), int(np.clip(y, 0, height-1))
        # Search a fixed grid of label boxes; nearest free location wins.
        options = [(a,b) for a in range(2,width-24,27) for b in range(2,height-18,21)
                   if (a,b) not in occupied and all((a+12-px)**2+(b+9-py)**2>=32**2 for px,py in positions)]
        if not options:
            options = [(a,b) for a in range(2,width-24,27) for b in range(2,height-18,21) if (a,b) not in occupied]
        a,b = min(options, key=lambda p:(p[0]+12-x)**2+(p[1]+9-y)**2)
        occupied.append((a,b))
        labels.append((number,x,y,a,b))
    for _,x,y,a,b in labels:
        _line(image,np.array([x,y]),np.array([a+12,b+9]),(35,47,56))
    for number,_,_,a,b in labels:
        image[b:b+18,a:a+24] = (35,47,56)
        for i,digit in enumerate(str(number)):
            glyph = np.array([[c == '1' for c in row] for row in DIGITS[int(digit)].split()])
            glyph = np.repeat(np.repeat(glyph,2,axis=0),2,axis=1)
            image[b+4:b+14,a+5+i*8:a+11+i*8][glyph] = (255,255,255)


AXIS_COLORS = ((185, 42, 48), (22, 126, 67), (36, 82, 190))
AXIS_GLYPHS = ('101 101 010 101 101', '101 101 010 010 010', '111 001 010 100 111')
PANEL_WIDTH = 120


def _line(image, start, end, color):
    steps = max(2, int(np.linalg.norm(end-start))+1)
    for x, y in np.rint(np.linspace(start, end, steps)).astype(int):
        image[max(0,y-1):y+2, max(0,x-1):x+2] = color


def axis_panel(view, rotation, *, glyphs=AXIS_GLYPHS, height=COMPARISON_HEIGHT):
    """Project the rotated part-local positive LDraw axes into the chosen view."""
    panel = np.full((height, PANEL_WIDTH, 3), 248, dtype=np.uint8)
    matrix = np.array(rotation).reshape(3, 3)
    directions = (camera_axes(view) @ TO_SCENE @ matrix)[:2].T
    origin = np.array([60., height/3])
    # Each vector has equal world length, not equal projected length.
    for direction, color in zip(directions, AXIS_COLORS):
        end = origin + direction*38
        _line(panel, origin, end, color)
        length = np.linalg.norm(direction)
        if length > .05:
            unit = direction/length
            perpendicular = np.array([-unit[1], unit[0]])
            for sign in (-1, 1):
                _line(panel, end, end-unit*7+perpendicular*4*sign, color)
        else:
            x,y = np.rint(end).astype(int)
            panel[y-3:y+4, x-3:x+4] = color
    # Fixed positive-axis legend, also readable when an axis points at the camera.
    for i, (color, glyph) in enumerate(zip(AXIS_COLORS, glyphs)):
        y = int(height*.57) + i*25 if height >= 260 else 116+i*25
        panel[y:y+13, 30:43] = color
        mask = np.array([[c == '1' for c in row] for row in glyph.split()])
        mask = np.repeat(np.repeat(mask, 3, axis=0), 3, axis=1)
        panel[y:y+15, 54:63][mask] = (28, 39, 49)
        panel[y+6:y+9, 47:52] = (28,39,49)
        panel[y+3:y+12, 49:51] = (28,39,49)
    return panel


FRAME_GLYPHS = ('110 101 110 101 101', '101 101 101 101 111', '111 100 110 100 100')  # R/U/F


def model_pixels(data, view, width, height, *, frame=None, frame_bounds=None, markers_scene=None, numbered_scene=None, xray_translucent=False, fit=False):
    opts = dict(frame_bounds=frame_bounds, markers_scene=markers_scene, numbered_scene=numbered_scene,
                xray_translucent=xray_translucent, fit=fit)
    if frame is None:
        return thumbnail_pixels(data, view, width, height, **opts)
    matrix = np.array(frame.vectors).T.flatten()
    pixels = thumbnail_pixels(data, view, width-PANEL_WIDTH, height, **opts)
    return np.concatenate([pixels, axis_panel(view, matrix, glyphs=FRAME_GLYPHS, height=pixels.shape[0])], axis=1)


def comparison_sheet(tiles, labels=None):
    """Number tiles in request order, left to right then top to bottom."""
    labels = range(1, len(tiles)+1) if labels is None else labels
    cols = min(2, len(tiles))
    rows = (len(tiles) + cols - 1) // cols
    sheet = np.full((rows*(COMPARISON_HEIGHT+LABEL_HEIGHT), cols*COMPARISON_WIDTH, 3),
                    248, dtype=np.uint8)
    for i, tile in enumerate(tiles):
        y, x = (i//cols)*(COMPARISON_HEIGHT+LABEL_HEIGHT), (i%cols)*COMPARISON_WIDTH
        sheet[y+LABEL_HEIGHT:y+LABEL_HEIGHT+COMPARISON_HEIGHT, x:x+COMPARISON_WIDTH] = tile
        glyph = np.array([[c == '1' for c in row] for row in DIGITS[labels[i]].split()])
        glyph = np.repeat(np.repeat(glyph, 3, axis=0), 3, axis=1)
        sheet[y+4:y+19, x+12:x+21][glyph] = (28, 39, 49)
    return png(sheet)


def placement_comparison(engine, base, alternatives, views, *, highlight_new_parts=True, dim_existing_parts=True):
    """Render each alternative with identical framing per view, independently of other candidates."""
    if not 1 <= len(views) <= 2 or len(set(views)) != len(views):
        raise ValueError('Provide one or two distinct views')
    base_mesh = (preview_snapshot(engine, base, solid_rgb=DIM_RGB if dim_existing_parts else None)
                 if base['pieces'] else None)
    additions = [preview_snapshot(engine, alt, solid_rgb=HIGHLIGHT_RGB if highlight_new_parts else None)
                 for alt in alternatives]
    frame = mesh_bounds(([base_mesh] if base_mesh is not None else []) + additions)
    reference = ModelFrame(**base['reference_frame']) if base.get('reference_frame') else None
    tiles = {view: [] for view in views}
    for addition in additions:
        mesh = combine_meshes(base_mesh, addition) if base_mesh is not None else addition
        for view in views:
            tiles[view].append(model_pixels(mesh, view, COMPARISON_WIDTH, COMPARISON_HEIGHT,
                                                frame=reference, frame_bounds=frame))
    return {view: comparison_sheet(tiles[view]) for view in views}, frame


class ThumbnailCache:
    """Bounded process-local cache; private models are checked even on cache hits."""
    def __init__(self):
        self.items = OrderedDict()
        self.lock = Lock()

    def get(self, engine, model_id, revision, owner, view: PreviewView = "isometric", *, detailed=False, model_directions=False):
        model = engine.inspect_model(model_id, owner=owner)
        if model['revision'] != revision:
            raise ValueError(f'Stale revision: current revision is {model["revision"]}')
        frame = ModelFrame(**model['reference_frame']) if model_directions and model.get('reference_frame') else None
        options = {'frame':frame} if frame else {}
        key = (owner, model_id, revision, view, detailed, model_directions)
        # One generation at a time prevents concurrent large mesh/raster allocations.
        with self.lock:
            if key not in self.items:
                mesh = preview_snapshot(engine, model)
                if detailed:
                    try:
                        data = thumbnail_from_mesh(mesh, view, DETAIL_WIDTH, DETAIL_HEIGHT, **options)
                    except PreviewUnavailable:
                        # Keep the existing work limit; fall back to the thumbnail size.
                        data = thumbnail_from_mesh(mesh, view, **options)
                else:
                    data = thumbnail_from_mesh(mesh, view, **options)
                self.items[key] = data
                if len(self.items) > CACHE_SIZE:
                    self.items.popitem(last=False)
            self.items.move_to_end(key)
            return self.items[key]

    def card(self, engine, model_id, revision, owner):
        """A model's picture in the model list, drawn once for each revision.

        With a database it is kept there, so that showing it again neither draws
        nor loads the model, also after a restart.
        """
        storage = engine.storage
        if storage is None:
            return self.get(engine, model_id, revision, owner)
        kept = storage.load_thumbnail(model_id, owner, revision, RENDERER)
        if kept is None:
            try:
                kept = self.get(engine, model_id, revision, owner), None
            except PreviewUnavailable as error:
                kept = None, str(error)
            storage.save_thumbnail(model_id, owner, revision, RENDERER, *kept)
        data, message = kept
        if data is None:
            raise PreviewUnavailable(message)
        return bytes(data)

    def compare(self, engine, base, alternatives, views, *, highlight_new_parts=True, dim_existing_parts=True):
        # Candidate images are intentionally not cached: candidates are transient
        # and a frame depends on the entire requested comparison set.
        with self.lock:
            return placement_comparison(engine, base, alternatives, views,
                                        highlight_new_parts=highlight_new_parts,
                                        dim_existing_parts=dim_existing_parts)
