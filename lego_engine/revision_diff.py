"""What differs between two saved revisions of a model. Read only."""
MAX_CHANGES = 128

FIELDS = (('part_id', lambda p: p.part_id), ('color', lambda p: p.color),
          ('position_ldu', lambda p: [round(v, 3) for v in p.pose.translation]),
          ('rotation_ldraw', lambda p: [round(v, 5) for v in p.pose.rotation]),
          ('joint_angle_deg', lambda p: p.joint_angle),
          ('compression_ldu', lambda p: p.compression),
          ('bend_deg', lambda p: p.bend), ('submodel_id', lambda p: p.submodel_id))


def _identity(piece):
    return {'instance_id': piece.id, 'part_id': piece.part_id, 'color': piece.color,
            'position_ldu': list(piece.pose.translation), 'rotation_ldraw': list(piece.pose.rotation)}


def _change(old, new):
    changes = {name: {'from': read(old), 'to': read(new)} for name, read in FIELDS if read(old) != read(new)}
    added, removed = set(new.contacts) - set(old.contacts), set(old.contacts) - set(new.contacts)
    if added:
        changes['contacts_added'] = sorted(added)
    if removed:
        changes['contacts_removed'] = sorted(removed)
    return changes


def compare(before, after):
    """Match pieces by instance ID, which edits and restores keep."""
    old = {p.id: p for p in before.pieces}
    new = {p.id: p for p in after.pieces}
    changed, unchanged = [], 0
    for piece in after.pieces:
        if piece.id not in old:
            continue
        changes = _change(old[piece.id], piece)
        if changes:
            changed.append({'instance_id': piece.id, 'part_id': piece.part_id, 'color': piece.color,
                            'changes': changes})
        else:
            unchanged += 1
    found = {'added': [_identity(p) for p in after.pieces if p.id not in old],
             'removed': [_identity(p) for p in before.pieces if p.id not in new],
             'changed': changed}
    return {**{key: rows[:MAX_CHANGES] for key, rows in found.items()},
            'counts': {**{key: len(rows) for key, rows in found.items()}, 'unchanged': unchanged},
            'truncated': any(len(rows) > MAX_CHANGES for rows in found.values())}
