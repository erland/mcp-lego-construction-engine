"""Atomic changes to mounted pieces and submodels, and undoing them."""
from dataclasses import replace

from app.connect import Pose

from .inventory_alternatives import substitute
from . import joint_edit, mechanism, submodels, submodel_transform, swing
from .part_transform import MAX_CHANGES, SnapTransform
from . import construction_space
from .joint_graph import snapped
from .edit_validation import evaluate_edits, evaluate_transform, snap_transform


def transform_parts(engine, model_id, expected_revision, changes, *, dry_run=False, owner=None):
    """Validate requested final poses in a private index before a single revision commit."""
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        if model.reference_frame is None:
            raise ValueError('Set the model reference frame before transforming parts')
        ids = [change.instance_id for change in changes]
        if not 1 <= len(ids) <= MAX_CHANGES or len(set(ids)) != len(ids):
            raise ValueError(f'Provide one to {MAX_CHANGES} distinct instance IDs')
        by_id = {p.id:p for p in model.pieces}
        if any(instance not in by_id for instance in ids):
            raise ValueError('Unknown transform instance')
        changes = [c.with_geometry_center(model.index.get(c.instance_id).shape.bounds)
                   if any(c.angles) and c.pivot_local_ldu is None else c for c in changes]
        poses = {c.instance_id:c.pose(model.reference_frame, by_id[c.instance_id].pose) for c in changes}
        result, rebuilt, trial = evaluate_transform(engine, model, poses)
        snaps = {c.instance_id:c.snap for c in changes if c.snap is not None}
        def resolved(rows):
            by_instance = {row['instance_id']:row for row in rows}
            return [c.resolved(model.reference_frame, by_id[c.instance_id].pose,
                               by_instance[c.instance_id]['position_ldu'])
                    for c in changes if c.instance_id in by_instance]
        if not result['valid']:
            if snaps:
                result, rebuilt, trial = snap_transform(engine, model, poses, snaps, result)
            else:
                # An exact rotation never silently snaps. Offer a fully
                # validated nearby correction on any frame axis.
                suggestions = {c.instance_id:SnapTransform(axes=['right','up','forward']) for c in changes
                               if any(c.angles) and c.translate_frame_ldu is None
                               and c.translate_studs is None}
                if suggestions:
                    suggestion, _, _ = snap_transform(engine, model, poses, suggestions, result)
                    result['suggestion_search'] = {
                        'axes':['right','up','forward'], 'max_distance_ldu':20,
                        **suggestion['snap']}
                    if suggestion['valid']:
                        result['suggested_transform'] = resolved(suggestion['changes'])
                    elif suggestion['diagnostic']['reason'] == 'ambiguous_snap':
                        result['suggested_alternatives'] = [resolved(a['changes']) for a in suggestion['alternatives']]
        elif snaps:
            result['snap'] = {'complete':True, 'adjustments':[]}
        if snaps and result['valid']:
            result['resolved_changes'] = resolved(result['changes'])
        elif snaps and 'alternatives' in result:
            for alternative in result['alternatives']:
                alternative['resolved_changes'] = resolved(alternative['changes'])
        if result['valid']:
            pivots = {c.instance_id:c.pivot_local_ldu for c in changes if any(c.angles)}
            for row in result['changes']:
                instance = row['instance_id']
                if instance in pivots:
                    pivot = pivots[instance]
                    final_pose = Pose.from_ldraw(row['position_ldu'], row['rotation_ldraw'])
                    row.update(pivot_local_ldu=pivot,
                               previous_pivot_position_ldu=by_id[instance].pose.point(pivot),
                               pivot_position_ldu=final_pose.point(pivot))
        if not result['valid'] or dry_run or not result['changes']:
            return result
        model.transform_undo = engine._registry.piece_rows(model.pieces)
        model.pieces, model.index = rebuilt, trial
        return {**result, **engine._registry.changed(model_id, model, keep_transform_undo=True), 'applied':True}


def replace_parts(engine, model_id, expected_revision, changes, *, dry_run=False, owner=None):
    """Atomically replace part IDs/colors, preserving instance IDs and poses."""
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        ids = [change.instance_id for change in changes]
        if not 1 <= len(ids) <= MAX_CHANGES or len(set(ids)) != len(ids):
            raise ValueError(f'Provide one to {MAX_CHANGES} distinct instance IDs')
        by_id = {p.id:p for p in model.pieces}
        if any(instance not in by_id for instance in ids):
            raise ValueError('Unknown replacement instance')
        edits, substituted = {}, []
        for change in changes:
            old = by_id[change.instance_id]
            part_id = old.part_id if change.part_id is None else change.part_id
            color = old.color if change.color is None else change.color
            if change.part_id is not None and engine._inventory_rules.stock(model) is not None:
                part_id, replaced = substitute(engine, model, part_id, color, used=engine._inventory_rules.usage(
                    model, (edits.get(p.id, p) for p in model.pieces if p.id != old.id)))
                if replaced:
                    substituted.append({'instance_id': old.id, **replaced})
            engine._inventory_rules.part(model, part_id, color)
            if (part_id, color) != (old.part_id, old.color):
                edits[old.id] = replace(old, part_id=part_id, color=color)
        # Check net stock of the entire final assembly, not intermediate edits.
        stock = engine._inventory_rules.stock(model)
        if stock is not None:
            used = engine._inventory_rules.usage(model, (edits.get(p.id, p) for p in model.pieces))
            for key, count in sorted(used.items()):
                available = stock.get(key, 0)
                if count > available:
                    return {'revision':model.revision, 'valid':False, 'applied':False,
                            'changes':[], 'diagnostic':{'reason':'insufficient_inventory',
                            **engine._inventory_rules.stock_fields(key), 'required_total':count, 'available_total':available}}
        result, rebuilt, trial = evaluate_edits(engine, model, edits, replacement=True)
        if substituted:
            result['substituted_parts'] = substituted
        if not result['valid'] or dry_run or not result['changes']:
            return result
        model.transform_undo = engine._registry.piece_rows(model.pieces)
        model.pieces, model.index = rebuilt, trial
        return {**result, **engine._registry.changed(model_id, model, keep_transform_undo=True), 'applied':True}


def remove_parts(engine, model_id, expected_revision, instance_ids, *, dry_run=False, owner=None):
    """Remove pieces only when everything that remains still holds together."""
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        ids = list(instance_ids)
        if not 1 <= len(ids) <= MAX_CHANGES or len(set(ids)) != len(ids):
            raise ValueError(f'Provide one to {MAX_CHANGES} distinct instance IDs')
        by_id = {p.id:p for p in model.pieces}
        if any(instance not in by_id for instance in ids):
            raise ValueError('Unknown removal instance')
        mounted = next((i for i in ids if by_id[i].submodel_id), None)
        if mounted:
            return {'revision':model.revision, 'valid':False, 'applied':False,
                    'diagnostic':{'instance_id':mounted, 'reason':'detach_from_submodel_first'}}
        result, rebuilt, trial = evaluate_edits(engine, model, {}, removed=frozenset(ids))
        result.update(instance_ids=ids)
        if not result['valid'] or dry_run:
            return result
        model.transform_undo = {'kind':'removal', 'submodel_id':None, 'instance_ids':ids,
                                'pieces':engine._registry.piece_rows(model.pieces),
                                'submodels':{key: dict(value) for key,value in model.submodels.items()}}
        model.pieces, model.index = rebuilt, trial
        return {**result, **engine._registry.changed(model_id, model, keep_transform_undo=True), 'applied':True}


def carried_by(model, instance_id):
    """The parts that follow when a part is lifted: those that only hang on it.

    What stays is what still holds on to the first part mounted. When the first
    part itself is lifted, the largest remaining piece of the model stays.
    """
    others = [p.id for p in model.pieces if p.id != instance_id]
    links = {key: set() for key in others}
    for piece in model.pieces:
        for other in piece.contacts:
            if piece.id in links and other in links:
                links[piece.id].add(other)
                links[other].add(piece.id)
    groups, seen = [], set()
    for start in others:
        if start in seen:
            continue
        group, queue = {start}, [start]
        while queue:
            for key in links[queue.pop()] - group:
                group.add(key)
                queue.append(key)
        seen |= group
        groups.append(group)
    if not groups:
        return []
    stays = max(groups, key=len) if model.pieces[0].id == instance_id else groups[0]
    # A loose group that never touched the lifted part does not hang on it.
    touching = {key for piece in model.pieces for other in piece.contacts
                for key, end in ((piece.id, other), (other, piece.id)) if end == instance_id}
    hanging = {key for group in groups if group & touching for key in group}
    return [key for key in others if key not in stays and key in hanging]


def move_part(engine, model_id, expected_revision, instance_id, pose, *, alone=False, dry_run=False,
              owner=None):
    """Put a mounted part somewhere else, as if lifted off and mounted again.

    Parts that only hang on it follow unless it is moved alone. Everything must
    hold together without collisions afterwards. Moved parts keep their
    instance IDs and count as mounted when their new support is.
    """
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        piece = next(p for p in model.pieces if p.id == instance_id)
        carried = [] if alone else carried_by(model, instance_id)
        delta = pose.compose(piece.pose.inverse())
        moved = {instance_id: pose}
        moved.update((p.id, snapped(delta.compose(p.pose))) for p in model.pieces if p.id in carried)
        refused = {'revision': model.revision, 'valid': False, 'applied': False}
        rows = [replace(p, pose=moved[p.id], connector_guard=None, build_step_id=None) if p.id in moved else p
                for p in model.pieces]
        if any(construction_space.check(engine, model, p.part_id, p.pose) for p in rows if p.id in moved):
            return refused
        # Replay with the moved parts last. Parts mounted before all of them keep
        # their support; a marker for the lifted part makes the rest prove it.
        first = next(i for i, p in enumerate(rows) if p.id in moved)
        marker = replace(piece, id='lifted')
        lifted = replace(model, candidates={}, pieces=[
            *rows[:first], marker, *(p for p in rows[first:] if p.id not in moved),
            *(p for p in rows if p.id in moved)])
        result, rebuilt, trial = evaluate_edits(engine, lifted, {}, removed=frozenset((marker.id,)))
        if not result['valid']:
            return refused
        if dry_run:
            return {**refused, 'valid': True}
        model.transform_undo = {'kind': 'move', 'submodel_id': None, 'instance_ids': list(moved),
                                'pieces': engine._registry.piece_rows(model.pieces),
                                'submodels': {key: dict(value) for key, value in model.submodels.items()}}
        model.pieces, model.index = rebuilt, trial
        return {**engine._registry.changed(model_id, model, keep_transform_undo=True),
                'valid': True, 'applied': True, 'carried_instance_ids': carried}


def group_members(model, group_id):
    if group_id not in model.submodels:
        raise ValueError('Unknown mounted submodel')
    members = submodels.group_memberships(model.submodels, model.pieces).get(group_id, [])
    if not members:
        raise ValueError('Mounted submodel has no pieces')
    return members


def group_undo_state(engine, model, group_id, kind, members):
    return {'kind': kind, 'submodel_id': group_id, 'instance_ids': [p.id for p in members],
            'pieces': engine._registry.piece_rows(model.pieces),
            'submodels': {key: dict(value) for key,value in model.submodels.items()}}


def transform_submodel(engine, model_id, expected_revision, submodel_id, transform, *, dry_run=False, owner=None):
    """Apply one rigid delta to the mounted group, replaying all affected pieces."""
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        members = group_members(model, submodel_id)
        if model.reference_frame is None:
            raise ValueError('Set the model reference frame before transforming submodels')
        result, rebuilt, trial = submodel_transform.correct(engine,model,members,transform)
        result.update(submodel_id=submodel_id, instance_ids=[p.id for p in members])
        if not result['valid'] or not result['changes']:
            return result
        if dry_run:
            return result
        model.transform_undo = group_undo_state(engine, model, submodel_id, 'submodel_transform', members)
        model.pieces, model.index = rebuilt, trial
        return {**result, **engine._registry.changed(model_id, model, keep_transform_undo=True), 'applied':True}


def detach_submodel(engine, model_id, expected_revision, submodel_id, *, dry_run=False, owner=None):
    """Remove the entire group only when the remaining assembly still validates."""
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        members = group_members(model, submodel_id)
        removed = frozenset(p.id for p in members)
        result, rebuilt, trial = evaluate_edits(engine, model, {}, removed=removed)
        result.update(submodel_id=submodel_id, instance_ids=[p.id for p in members],
                      piece_count=len(members))
        if not result['valid']:
            return result
        # Finite stock is derived from mounted pieces. No stock quantity
        # is changed directly; deleting a group releases precisely its usage.
        if engine._inventory_rules.stock(model) is not None:
            result['released_inventory'] = [{**engine._inventory_rules.stock_fields(key), 'quantity': count}
                for key,count in sorted(engine._inventory_rules.usage(model, members).items())]
        if dry_run:
            return result
        model.transform_undo = group_undo_state(engine, model, submodel_id, 'submodel_detach', members)
        model.pieces, model.index = rebuilt, trial
        for group in submodels.subtree(model.submodels, submodel_id):
            del model.submodels[group]
        return {**result, **engine._registry.changed(model_id, model, keep_transform_undo=True), 'applied':True}


def submodel_transform_preview_snapshot(engine, model_id, expected_revision, submodel_id, transform, *, owner=None):
    with engine.lock:
        result = engine.transform_submodel(model_id, expected_revision, submodel_id, transform,
                                         dry_run=True, owner=owner)
        if not result['valid']:
            return result, None
        base = engine.inspect_model(model_id, expected_revision=expected_revision, owner=owner)
        rows = {r['instance_id']:r for r in result['changes']}
        base['pieces'] = [{**p, **{k:r[k] for k in ('position_ldu','rotation_ldraw')}}
                          if (r:=rows.get(p['instance_id'])) else p for p in base['pieces']]
        return result, base


def set_joint_angle(engine, model_id, expected_revision, instance_id, angle_deg=None,
                    *, bend_deg=None, aim_instance_id=None, fixed_side='auto', dry_run=False,
                    owner=None):
    """Pose a jointed piece and carry everything mounted on its moving half."""
    if sum(value is not None for value in (angle_deg, bend_deg, aim_instance_id)) != 1:
        raise ValueError('Give angle_deg for a hinge, or bend_deg or aim_instance_id '
                         'for a universal joint')
    if aim_instance_id is not None:
        return _aim_joint(engine, model_id, expected_revision, instance_id, aim_instance_id,
                          dry_run=dry_run, owner=owner)
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        plan = (joint_edit.plan(engine, model, instance_id, angle_deg, fixed_side) if bend_deg is None
                else joint_edit.plan_bend(engine, model, instance_id, bend_deg, fixed_side))
        if 'reason' in plan:
            return {'revision': model.revision, 'valid': False, 'applied': False,
                    'diagnostic': {'instance_id': instance_id, **plan}}
        posed = ({'joint_angle_deg': plan['angle']} if bend_deg is None else {'bend_deg': plan['bend']})
        return apply_plan(engine, model_id, model, plan, dry_run, instance_id=instance_id,
                          fixed_side=plan['fixed_side'], **posed)


# Straight axles by length in studs.
AXLES = {'32062': 2, '4519': 3, '3705': 4, '32073': 5, '3706': 6, '44294': 7, '3707': 8,
         '60485': 9, '3737': 10, '23948': 11, '3708': 12}


def _aim_joint(engine, model_id, expected_revision, instance_id, target_id, *, dry_run, owner):
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        plan = joint_edit.plan_aim(engine, model, instance_id, target_id)
        if 'reason' in plan:
            return {'revision': model.revision, 'valid': False, 'applied': False,
                    'diagnostic': {'instance_id': instance_id, **plan}}
        details = {'instance_id': instance_id, 'aim_instance_id': target_id, 'bend_deg':
                   plan['bends'][instance_id], 'bends_deg': plan['bends'],
                   'distance_ldu': plan['distance_ldu']}
        if plan['edits'] and all(edit == next(p for p in model.pieces if p.id == key)
                                 for key, edit in plan['edits'].items()):
            result = {'revision': model.revision, 'valid': True, 'applied': False, 'changes': [],
                      **details, 'carried_instance_ids': plan['carried']}
        else:
            result = apply_plan(engine, model_id, model, plan, dry_run, **details)
        if result['valid'] and not dry_run:
            result['axles'] = _fitting_axles(engine, model_id, model, instance_id, target_id,
                                             plan['distance_ldu'], owner)
        return result


def _fitting_axles(engine, model_id, model, instance_id, target_id, distance, owner):
    """Straight axles in stock that reach from the aimed joint into its target."""
    stock = engine._inventory_rules.stock(model)
    found = []
    for part_id, studs in AXLES.items():
        if not distance - 80 <= studs * 20 <= distance + 40:
            continue
        colors = [0] if stock is None else sorted(
            key[1] if isinstance(key, tuple) else 0 for key in stock
            if (key[0] if isinstance(key, tuple) else key) == part_id)
        for color in colors:
            try:
                search = engine.find_placements(model_id, model.revision, part_id, color=color,
                                                anchor_id=instance_id, limit=64, owner=owner)
            except ValueError:
                continue
            fitting = next((c for c in search['candidates'] if target_id in c['contacts']), None)
            if fitting:
                found.append({'part_id': part_id, 'length_studs': studs, 'color': color,
                              'placement_id': fitting['placement_id']})
                break
    return found


def swing_parts(engine, model_id, expected_revision, instance_id, on_instance_id=None, rotate_deg=None,
                *, axis_ldraw=None, reach=None, slide_ldu=None, dry_run=False, owner=None):
    """Turn a group about the joint it shares with another part, or slide a declared slider."""
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        if slide_ldu is not None:
            if any(v is not None for v in (on_instance_id, rotate_deg, axis_ldraw, reach)):
                raise ValueError('slide_ldu takes only instance_id')
            plan = mechanism.plan_slide(engine, model, instance_id, slide_ldu)
            if 'reason' in plan:
                return {'revision': model.revision, 'valid': False, 'applied': False,
                        'diagnostic': {'instance_id': instance_id, **plan}}
            stands = ({'offset_ldu': plan['offset']} if 'offset' in plan
                      else {'compression_ldu': plan['compression']})
            return apply_plan(engine, model_id, model, plan, dry_run, instance_id=instance_id,
                              axis_ldraw=plan['axis'], solved=plan['solved'], **stands)
        if on_instance_id is None:
            raise ValueError('Give on_instance_id to turn a joint, or slide_ldu to slide')
        if reach is not None and rotate_deg is not None:
            raise ValueError('Give rotate_deg or reach, not both')
        if rotate_deg is None:
            found = (swing.free_angles(engine, model, instance_id, on_instance_id, axis_ldraw)
                     if reach is None else
                     swing.reach_angles(engine, model, instance_id, on_instance_id, axis_ldraw=axis_ldraw, **reach))
            result = {'revision': model.revision, 'valid': 'reason' not in found, 'applied': False}
            if 'reason' in found:
                return {**result, 'diagnostic': {'instance_id': instance_id, **found}}
            axis, pivot, carried = (found.pop(k) for k in ('axis', 'pivot', 'carried'))
            return {**result, 'instance_id': instance_id, 'axis_ldraw': axis, 'pivot_ldu': pivot,
                    'carried_instance_ids': carried, **found}
        plan = swing.plan(engine, model, instance_id, on_instance_id, rotate_deg, axis_ldraw)
        if 'reason' in plan:
            return {'revision': model.revision, 'valid': False, 'applied': False,
                    'diagnostic': {'instance_id': instance_id, **plan}}
        return apply_plan(engine, model_id, model, plan, dry_run, instance_id=instance_id,
                                axis_ldraw=plan['axis'], pivot_ldu=plan['pivot'])


def apply_plan(engine, model_id, model, plan, dry_run, **details):
    result, rebuilt, trial = evaluate_edits(engine, model, plan['edits'])
    result.update(details, carried_instance_ids=plan['carried'])
    if not result['valid'] or dry_run or not result['changes']:
        return result
    model.transform_undo = engine._registry.piece_rows(model.pieces)
    model.pieces, model.index = rebuilt, trial
    return {**result, **engine._registry.changed(model_id, model, keep_transform_undo=True), 'applied': True}


def undo(engine, model_id, expected_revision, *, owner=None):
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        if isinstance(model.transform_undo, dict):
            record = model.transform_undo
            snapshot = {**engine._registry.snapshot(model), 'pieces':record['pieces'],
                        'submodels':record['submodels'], 'transform_undo':None}
            if 'mechanism' in record:  # An edit that also changed what is declared.
                snapshot['mechanism'] = record['mechanism']
            restored = engine._registry.restore(model.owner, model.revision, snapshot)
            model.pieces, model.index, model.submodels = restored.pieces, restored.index, restored.submodels
            model.fixed, model.sliders = restored.fixed, restored.sliders
            return {'undone':record['kind'], 'submodel_id':record['submodel_id'],
                    'instance_ids':record['instance_ids'], **engine._registry.changed(model_id, model)}
        if model.transform_undo is not None:
            snapshot = {**engine._registry.snapshot(model), 'pieces':model.transform_undo, 'transform_undo':None}
            restored = engine._registry.restore(model.owner, model.revision, snapshot)
            pairs = list(zip(restored.pieces, model.pieces))
            replacement = any((old.part_id, old.color) != (current.part_id, current.color)
                              for old, current in pairs)
            ids = [old.id for old, current in pairs
                   if ((old.part_id, old.color, old.pose, old.joint_angle, old.compression, old.bend)
                       != (current.part_id, current.color, current.pose, current.joint_angle,
                           current.compression, current.bend))]
            model.pieces, model.index = restored.pieces, restored.index
            return {'undone':'replacement' if replacement else 'transform', 'instance_ids':ids, **engine._registry.changed(model_id, model)}
        if not model.pieces:
            raise ValueError('Model is empty')
        last = model.pieces[-1]
        if last.submodel_id:
            group = list(submodels.lineage(model.submodels, last.submodel_id))[-1]
            groups = submodels.subtree(model.submodels, group)
            removed = []
            while model.pieces and model.pieces[-1].submodel_id in groups:
                piece = model.pieces.pop()
                model.index.remove(piece.id)
                removed.append(piece.id)
            for child in groups:
                del model.submodels[child]
            return {'undone':'submodel', 'submodel_id':group, 'instance_ids':list(reversed(removed)),
                    **engine._registry.changed(model_id, model)}
        if last.build_step_id:
            removed = []
            while model.pieces and model.pieces[-1].build_step_id == last.build_step_id:
                piece = model.pieces.pop()
                model.index.remove(piece.id)
                removed.append(piece.id)
            return {'undone': 'build_step', 'build_step_id': last.build_step_id,
                    'instance_ids': list(reversed(removed)), **engine._registry.changed(model_id, model)}
        piece = model.pieces.pop()
        model.index.remove(piece.id)
        return {'instance_id': piece.id, **engine._registry.changed(model_id, model)}


def transform_preview_snapshot(engine, model_id, expected_revision, alternatives, *, owner=None):
    """Use actual dry-run rows to produce detached validated snapshots."""
    with engine.lock:
        engine._registry.get(model_id, expected_revision, owner=owner)
        if not 1 <= len(alternatives) <= 4:
            raise ValueError('Provide one to four transform alternatives')
        base = engine.inspect_model(model_id, expected_revision=expected_revision, owner=owner)
        results = []
        for changes in alternatives:
            result = engine.transform_parts(model_id,expected_revision,changes,dry_run=True,owner=owner)
            updated = None
            if result['valid']:
                rows = {r['instance_id']:r for r in result['changes']}
                updated = {**base, 'pieces':[{**p, **{k:r[k] for k in ('position_ldu','rotation_ldraw')}
                    } if (r:=rows.get(p['instance_id'])) else p for p in base['pieces']]}
            results.append((result,updated))
        return base, results
