"""Read-only summaries of a model: where to build next and how big it is at each height."""
from app.connect.spatial import placed_box

from . import step_placement

PLATE = 8
STUD = 20
MAX_STUDS_CHECKED = 1024
MAX_LEVELS = 128
MAX_GRID_SIDE = 64
# A stud reaches this far into the level above and does not count as size there.
STUD_HEIGHT = 4
PROBE = '3024'  # A 1x1 plate: if it fits on a stud, the stud is free.


def free_studs(engine, model_id, expected_revision, *, instance_ids=None, owner=None):
    """Upward studs that still take a part, per height, addressed as build_step's on."""
    with engine.lock:
        model = engine._model(model_id, expected_revision, owner=owner)
        frame = step_placement.frame_of(model)
        if instance_ids is not None and any(model.index.get(i) is None for i in instance_ids):
            raise ValueError('Unknown instance')
        probe = engine.mechanics.info(PROBE)
        rotation = step_placement.facing_rotation(frame, 'forward')
        checked, truncated, rows = 0, False, []
        for piece in model.pieces:
            if instance_ids is not None and piece.id not in instance_ids:
                continue
            info = engine.mechanics.info(engine._geometry_id(model, piece.part_id))
            studs = step_placement.top_studs(frame, info, piece.pose)
            for cell, stud in zip(step_placement.grid(frame, studs), studs):
                if checked >= MAX_STUDS_CHECKED:
                    truncated = True
                    break
                checked += 1
                pose = step_placement.on_stud(frame, info, piece.pose, probe, rotation, cell, (0, 0))
                contacts, collision, _, _ = engine.mechanics.check(PROBE, pose, model.index)
                if collision == 'verified' and piece.id in contacts:
                    rows.append((frame.coordinates(stud), cell, piece))
        levels = {}
        for point, cell, piece in rows:
            levels.setdefault(round(point[1] / PLATE, 2), []).append((point, cell, piece))
        result = []
        for height in sorted(levels)[:MAX_LEVELS]:
            parts = {}
            for _, cell, piece in levels[height]:
                parts.setdefault((piece.id, piece.part_id), []).append(list(cell))
            result.append({'height_plates': height,
                           **_grid([p for p, _, _ in levels[height]]),
                           'parts': [{'instance_id': i, 'part_id': part, 'studs': sorted(cells, key=lambda c: (c[1], c[0]))}
                                     for (i, part), cells in parts.items()]})
        return {'revision': model.revision, 'levels': result,
                'complete': not truncated and len(levels) <= MAX_LEVELS, 'studs_checked': checked,
                'grid_legend': '# is a free stud; lines run from front (first) to back, left to right. '
                               'left_back is the [right, forward] position of the lower-left character in LDU. '
                               'studs are [column, row] on that part, as used by build_step on.stud.'}


def _grid(points):
    left, back = min(p[0] for p in points), min(p[2] for p in points)
    cells = {(round((p[0] - left) / STUD), round((p[2] - back) / STUD)) for p in points}
    width, depth = max(c for c, _ in cells) + 1, max(r for _, r in cells) + 1
    if width > MAX_GRID_SIDE or depth > MAX_GRID_SIDE:
        return {}
    return {'left_back': [round(left, 3), round(back, 3)],
            'grid': [''.join('#' if (c, r) in cells else '.' for c in range(width))
                     for r in reversed(range(depth))]}


def size_profile(engine, model_id, expected_revision, *, target=None, owner=None):
    """Width and depth in studs at each height, and the difference from a target."""
    with engine.lock:
        model = engine._model(model_id, expected_revision, owner=owner)
        if not model.pieces:
            raise ValueError('Model is empty')
        frame = step_placement.frame_of(model)
        boxes = []
        for piece in model.pieces:
            local = model.index.get(piece.id).shape.bounds
            if local is None:
                continue
            box = placed_box(piece.pose, local)
            corners = [frame.coordinates(tuple(box[(n >> axis) & 1][axis] for axis in range(3)))
                       for n in range(8)]
            boxes.append([(min(c[i] for c in corners), max(c[i] for c in corners)) for i in range(3)])
    if not boxes:
        raise ValueError('No part in the model has known bounds')
    base = min(b[1][0] for b in boxes)
    # The top part's studs do not make a level of their own.
    count = max(1, int((max(b[1][1] for b in boxes) - base - STUD_HEIGHT - .001) // PLATE) + 1)

    def measure(low, high):
        inside = [b for b in boxes
                  if min(b[1][1], base + high * PLATE) - max(b[1][0], base + low * PLATE) > STUD_HEIGHT + .5]
        if not inside:
            return {'width': 0, 'depth': 0}
        extents = {}
        for name, axis in (('width', 0), ('depth', 2)):
            lo, hi = min(b[axis][0] for b in inside), max(b[axis][1] for b in inside)
            extents[name] = round((hi - lo) / STUD, 2)
            extents['left_right' if axis == 0 else 'back_front'] = [round(lo / STUD, 2), round(hi / STUD, 2)]
        return extents

    result = {'revision': model.revision, 'height_plates': count, 'unit': 'studs',
              'note': 'Measured on part bounding boxes: a slope counts with its whole footprint.'}
    if target is None:
        if count > MAX_LEVELS:
            raise ValueError(f'The model is over {MAX_LEVELS} plates tall; give target rows')
        result['levels'] = [{'plate': n, **measure(n, n + 1)} for n in range(count)]
        return result
    rows = []
    for row in target:
        found = measure(row['from_plate'], row['to_plate'])
        rows.append({'from_plate': row['from_plate'], 'to_plate': row['to_plate'], **found,
                     **{f'{name}_difference': round(found[name] - row[name], 2)
                        for name in ('width', 'depth') if row.get(name) is not None}})
    result['target'] = rows
    result['matches'] = all(v == 0 for r in rows for k, v in r.items() if k.endswith('_difference'))
    return result
