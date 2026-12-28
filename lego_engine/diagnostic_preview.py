"""Visualize existing pose evidence, without deriving new collision conclusions."""
import numpy as np
from app.mesh.scene import TO_SCENE

from .preview import PreviewUnavailable, mesh_bounds, preview_snapshot
from .thumbnail import comparison_sheet
from .visual_feedback import piece_bounds, reference_preview_notice, render_scene

CANDIDATE = (35, 155, 245, 145)
ALTERNATIVE = (45, 196, 118, 255)
SOLID_BLOCKER = (225, 49, 51, 255)
UNCERTAIN = (238, 164, 40, 255)
MAX_CONNECTOR_LABELS = 12
MAX_BLOCKER_LABELS = 16
LEGEND = {
    'blue_translucent': 'requested exact pose, x-ray overlay even behind opaque geometry',
    'green': 'nearby verified suggestion, not a mountable placement ID',
    'red': 'rejected solid-overlap evidence (engine geometry, not physical fit proof)',
    'amber': 'approximate or unknown geometry; not proof of solid collision',
    'gray': 'existing model',
    'blended_color': 'blue x-ray overlay mixes with red/amber blockers; use numbered labels',
    'cyan': 'observed connector centres; numbered x-ray labels refer to metadata',
}


def _scene(engine, base, candidate, diagnosis=None):
    pieces = base['pieces']
    by_id = {p['instance_id']: p for p in pieces}
    evidence = (diagnosis or {}).get('evidence', {})
    blockers = evidence.get('collision_blockers') or (
        [evidence['blocking_collision']] if evidence.get('blocking_collision') else [])
    styles = {candidate['instance_id']: CANDIDATE if diagnosis is not None else ALTERNATIVE}
    markers, numbered, labels = [], [], []

    def label(position, **data):
        numbered.append((TO_SCENE @ np.asarray(position)).tolist())
        labels.append({'number': len(numbered), 'position_ldu': position, **data})

    label(candidate['position_ldu'], kind='requested_pose' if diagnosis is not None else 'suggestion')
    seen = set()
    for row in [*blockers, *evidence.get('unknown_geometry', [])]:
        ident = row['instance_id']
        if ident in seen or ident not in by_id:
            continue
        seen.add(ident)
        piece = by_id[ident]
        solid = (row.get('geometry_basis') == 'solid_overlap' and
                 not candidate.get('geometry_approximate') and not piece.get('geometry_approximate'))
        styles[ident] = SOLID_BLOCKER if solid else UNCERTAIN
        if len(labels) <= MAX_BLOCKER_LABELS:
            box = piece_bounds(engine, piece)
            position = piece['position_ldu'] if box is None else [(a+b)/2 for a,b in zip(*box)]
            label(position, kind='solid_overlap_blocker' if solid else 'approximate_or_unknown_geometry',
                  instance_id=ident, evidence=row)
    connector_rows = []
    for row in evidence.get('matched_connections', []):
        # Both endpoints may coincide, but the pair is a single labelled contact.
        connector_rows.append((row['existing_position_ldu'], 'matched_connection', row))
    for row in (diagnosis or {}).get('explanation', {}).get('connector_observations', {}).get('observations', []):
        connector_rows.append((row['position_ldu'], 'connector_observation', row))
    for position, kind, row in connector_rows[:MAX_CONNECTOR_LABELS]:
        markers.append((TO_SCENE @ np.asarray(position)).tolist())
        label(position, kind=kind, evidence=row)
    visible = [*pieces, candidate]
    mesh = preview_snapshot(engine, {'pieces': visible}, solid_rgb=(173, 180, 185),
                            instance_rgba=styles)
    meta = {'labels': labels, 'highlighted_instance_ids': sorted(seen),
            'blocker_labels_truncated': len(seen) > MAX_BLOCKER_LABELS,
            'connector_labels_truncated': len(connector_rows) > MAX_CONNECTOR_LABELS,
            **reference_preview_notice(visible)}
    return mesh, meta, markers, numbered


def render_diagnosis(engine, base, diagnosis, ldraw_id, views, *, max_alternatives=2):
    if ldraw_id is None:
        raise PreviewUnavailable('No known LDraw geometry for requested part')
    candidate = {**{k: diagnosis[k] for k in ('part_id', 'color', 'position_ldu', 'rotation_ldraw')},
                 'ldraw_id': ldraw_id, 'instance_id': 'diagnostic-candidate',
                 'geometry_approximate': diagnosis.get('geometry_approximate', False)}
    scenes = [_scene(engine, base, candidate, diagnosis)]
    tiles = [{'kind': 'requested_pose', 'valid': diagnosis['valid'], 'pose': candidate}]
    for suggestion in diagnosis['suggestions'][:max_alternatives]:
        pose = {**candidate, 'position_ldu': suggestion['position_ldu'],
                'rotation_ldraw': suggestion['rotation_ldraw']}
        scenes.append(_scene(engine, base, pose))
        tiles.append({'kind': 'verified_suggestion', 'valid': True, 'pose': pose})
    frame = mesh_bounds([s[0] for s in scenes])
    rendered = [render_scene(s, views, base.get('reference_frame'), shared=frame, comparison=True, xray_translucent=True)
                for s in scenes]
    images = {v: comparison_sheet([r[v] for r in rendered]) for v in views}
    columns = min(2, len(tiles))
    return {'shared_frame_scene_bounds': list(frame), 'legend': LEGEND,
            'tiles': [{**tile, **scene[1], 'number': i+1, 'row': i//columns+1, 'column': i%columns+1}
                      for i, (tile, scene) in enumerate(zip(tiles, scenes))],
            'suggestions_not_shown': len(diagnosis['suggestions']) - len(tiles) + 1,
            'visualization_basis': 'part meshes and reported evidence; no collision-volume or assembly-path proof'}, images


def render_step(engine, base, rows, views, *, dim=True):
    """New parts of a build step in green, refused ones in red; numbered in step order."""
    pieces = [*base['pieces'], *rows]
    if not pieces:
        raise PreviewUnavailable('Nothing to draw')
    styles = {row['instance_id']: SOLID_BLOCKER if 'refused' in row else ALTERNATIVE for row in rows}
    labels, numbered = [], []
    # Refused parts first: they are the ones to look at.
    for row in sorted(rows, key=lambda row: 'refused' not in row)[:MAX_BLOCKER_LABELS]:
        box = piece_bounds(engine, row)
        position = row['position_ldu'] if box is None else [(a+b)/2 for a, b in zip(*box)]
        numbered.append((TO_SCENE @ np.asarray(position)).tolist())
        labels.append({'number': len(numbered), 'ref': row['ref'], 'part_id': row['part_id'],
                       **({'refused': row['refused']} if 'refused' in row else {})})
    mesh = preview_snapshot(engine, {'pieces': pieces}, solid_rgb=(173, 180, 185) if dim else None,
                            instance_rgba=styles)
    meta = {'labels': labels, 'labels_truncated': len(rows) > len(labels),
            'legend': {'green': 'would be added', 'red': 'refused, drawn where it was asked for'},
            **reference_preview_notice(pieces)}
    scene = mesh, meta, [], numbered
    return render_scene(scene, views, base.get('reference_frame'), large=True), meta
