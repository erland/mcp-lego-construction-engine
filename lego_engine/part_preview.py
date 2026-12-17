"""Catalog part previews with actual LDraw rotations and connector metadata."""
from math import isfinite

import numpy as np
from app.mesh.scene import TO_SCENE
from app.connect import Pose

from .mechanics import ROTATIONS
from .preview import preview_snapshot, mesh_bounds
from .thumbnail import (COMPARISON_WIDTH, COMPARISON_HEIGHT, camera_axes,
                        thumbnail_pixels, comparison_sheet)

MAX_CONNECTORS = 128
AXIS_COLORS = ((185, 42, 48), (22, 126, 67), (36, 82, 190))
AXIS_GLYPHS = ('101 101 010 101 101', '101 101 010 010 010', '111 001 010 100 111')
PANEL_WIDTH = 120


def _line(image, start, end, color):
    steps = max(2, int(np.linalg.norm(end-start))+1)
    for x, y in np.rint(np.linspace(start, end, steps)).astype(int):
        image[max(0,y-1):y+2, max(0,x-1):x+2] = color


def axis_panel(view, rotation):
    """Project the rotated part-local positive LDraw axes into the chosen view."""
    panel = np.full((COMPARISON_HEIGHT, PANEL_WIDTH, 3), 248, dtype=np.uint8)
    matrix = np.array(rotation).reshape(3, 3)
    directions = (camera_axes(view) @ TO_SCENE @ matrix)[:2].T
    origin = np.array([60., 100.])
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
    for i, (color, glyph) in enumerate(zip(AXIS_COLORS, AXIS_GLYPHS)):
        y = 172 + i*25
        panel[y:y+13, 30:43] = color
        mask = np.array([[c == '1' for c in row] for row in glyph.split()])
        mask = np.repeat(np.repeat(mask, 3, axis=0), 3, axis=1)
        panel[y:y+15, 54:63][mask] = (28, 39, 49)
        panel[y+6:y+9, 47:52] = (28,39,49)
        panel[y+3:y+12, 49:51] = (28,39,49)
    return panel


def part_comparison(engine, part_id, color, turns, views, *, show_connectors=False):
    if not 1 <= len(turns) <= 4 or len(set(turns)) != len(turns) or any(t not in range(4) for t in turns):
        raise ValueError('Provide one to four distinct quarter_turns from 0 to 3')
    if not 1 <= len(views) <= 2 or len(set(views)) != len(views):
        raise ValueError('Provide one or two distinct views')
    mechanics = engine.mechanics
    part = mechanics.catalog_part(part_id)
    if part is None:
        raise ValueError('Unknown or unsupported catalog part')
    if color == 24 or (color != 16 and mechanics.library.colours().get(color) is None):
        raise ValueError('Unknown or invalid LDraw part color')
    info = mechanics.info(part_id)
    known = list(info.connectors) if info.found else []
    # Invalid or absent source metadata is never replaced with guessed points.
    valid = [c for c in known if all(isfinite(x) for x in (*c.position, *c.axis))]
    connectors = valid[:MAX_CONNECTORS] if show_connectors else []
    metadata = {'part_id': part_id, 'ldraw_id': part.ldraw_id,
                'description': part.description, 'category': part.category, 'color': color,
                'placement_supported': bool(mechanics.capabilities(part_id)),
                'connector_metadata': 'unavailable' if not info.found else 'identified' if valid else 'not_identified',
                'connector_count': len(valid), 'connector_markers_shown': len(connectors),
                'connector_markers_truncated': show_connectors and len(valid) > len(connectors),
                'connectors_local_ldu': [{'kind':c.kind, 'position_ldu':c.position, 'axis':c.axis,
                                         'length_ldu':c.length} for c in connectors],
                'axis_legend': {'+X':'red', '+Y':'green', '+Z':'blue'},
                'marker_legend': 'cyan x-ray connector centres, including occluded connectors',
                'visual_preview_only': True}
    meshes = [preview_snapshot(engine, {'pieces':[{'ldraw_id':part.ldraw_id, 'color':color,
                'position_ldu':(0,0,0), 'rotation_ldraw':ROTATIONS[turn]}]}) for turn in turns]
    frame = mesh_bounds(meshes)
    cols = min(2, len(turns))
    metadata['orientations'] = [
        {'quarter_turns':turn, 'row':i//cols+1, 'column':i%cols+1,
         'rotation_ldraw':ROTATIONS[turn]}
        for i,turn in enumerate(turns)]
    images = {}
    for view in views:
        tiles = []
        for turn, mesh in zip(turns, meshes):
            pose = Pose.from_ldraw((0,0,0), ROTATIONS[turn])
            markers = [TO_SCENE @ np.array(pose.point(c.position)) for c in connectors]
            pixels = thumbnail_pixels(mesh, view, COMPARISON_WIDTH-PANEL_WIDTH, COMPARISON_HEIGHT,
                                       frame_bounds=frame, markers_scene=markers)
            tiles.append(np.concatenate([pixels, axis_panel(view, ROTATIONS[turn])], axis=1))
        images[view] = comparison_sheet(tiles, labels=turns)
    return metadata, images
