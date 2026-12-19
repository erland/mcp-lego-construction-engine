"""Catalog part previews with actual LDraw rotations and connector metadata."""
from math import isfinite

import numpy as np
from app.mesh.scene import TO_SCENE
from app.connect import Pose
from app.connect.vec import dot, determinant

from .mechanics import ROTATIONS
from .preview import preview_snapshot, mesh_bounds, PreviewUnavailable
from .thumbnail import (COMPARISON_WIDTH, COMPARISON_HEIGHT, camera_axes,
                        thumbnail_pixels, comparison_sheet, axis_panel, PANEL_WIDTH)

MAX_CONNECTORS = 128

def part_comparison(engine, part_id, color, turns, views, *, show_connectors=False, rotations=None):
    if rotations is None:
        if not 1 <= len(turns) <= 4 or len(set(turns)) != len(turns) or any(t not in range(4) for t in turns):
            raise ValueError('Provide one to four distinct quarter_turns from 0 to 3')
        matrices = [ROTATIONS[turn] for turn in turns]
        labels = turns
    else:
        matrices = [tuple(r) for r in rotations]
        if not 1 <= len(matrices) <= 4 or len(set(matrices)) != len(matrices):
            raise ValueError('Provide one to four distinct rotations')
        for matrix in matrices:
            axes = [matrix[i:i+3] for i in range(0,9,3)]
            if (len(matrix)!=9 or not all(map(isfinite,matrix))
                    or any(abs(dot(a,b)-(i==j))>1e-6 for i,a in enumerate(axes) for j,b in enumerate(axes))
                    or abs(determinant(matrix)-1)>1e-6):
                raise ValueError('Rotation must be a proper orthonormal matrix')
        labels = list(range(1,len(matrices)+1))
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
                'position_ldu':(0,0,0), 'rotation_ldraw':matrix}]}) for matrix in matrices]
    frame = mesh_bounds(meshes)
    cols = min(2, len(matrices))
    metadata['orientations'] = [
        {'quarter_turns':ROTATIONS.index(matrix) if matrix in ROTATIONS else None,
         'row':i//cols+1, 'column':i%cols+1, 'rotation_ldraw':matrix,
         **({'number':i+1} if rotations is not None else {})}
        for i,matrix in enumerate(matrices)]
    images = {}
    for view in views:
        tiles = []
        for matrix, mesh in zip(matrices, meshes):
            pose = Pose.from_ldraw((0,0,0), matrix)
            markers = [TO_SCENE @ np.array(pose.point(c.position)) for c in connectors]
            pixels = thumbnail_pixels(mesh, view, COMPARISON_WIDTH-PANEL_WIDTH, COMPARISON_HEIGHT,
                                       frame_bounds=frame, markers_scene=markers)
            tiles.append(np.concatenate([pixels, axis_panel(view, matrix)], axis=1))
        images[view] = comparison_sheet(tiles, labels=labels)
    return metadata, images


def catalog_comparison(engine, rows, *, view, color=16):
    """Compare a bounded catalog page, using each part's own viewing scale."""
    if not 1 <= len(rows) <= 6:
        raise ValueError('Provide one to six catalog rows')
    tiles, metadata = [], []
    for i, row in enumerate(rows):
        display_color = row.get('color', color)
        entry = {**row, 'number':i+1, 'row':i//2+1, 'column':i%2+1,
                 'preview_color':display_color, 'preview_available':True}
        try:
            mesh = preview_snapshot(engine, {'pieces':[{'ldraw_id':row['ldraw_id'],
                'color':display_color, 'position_ldu':(0,0,0), 'rotation_ldraw':ROTATIONS[0]}]})
            tile = thumbnail_pixels(mesh, view, COMPARISON_WIDTH, COMPARISON_HEIGHT)
        except PreviewUnavailable:
            tile = np.full((COMPARISON_HEIGHT, COMPARISON_WIDTH, 3), 248, dtype=np.uint8)
            entry['preview_available'] = False
        tiles.append(tile)
        metadata.append(entry)
    return metadata, comparison_sheet(tiles)
