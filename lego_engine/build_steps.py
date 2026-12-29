"""Ordered exact-pose building steps; no model mutation during evaluation."""
from dataclasses import replace
from typing import Annotated, Literal
from uuid import uuid4

from app.connect import Pose, SpatialHash
from app.connect.vec import determinant, dot
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .mechanics import ROTATIONS
from . import connector_seat, construction_space, gear_mesh, mechanism, step_placement, telescopic, universal_joint
from .inventory_alternatives import alternatives, substitute
from .model_state import Piece
from .part_transform import LDU

MAX_STEP_PARTS = 16
MAX_STEPS = 8
MAX_STEP_PIECES = 64  # After repeating.
MAX_FAILURES = 8
# How far from a refused pose a free one is looked for.
SUGGESTION_REACH = 40
MAX_RAISE_PLATES = 6
LocalRef = Annotated[str, Field(min_length=1, max_length=32, pattern=r'^[A-Za-z0-9_-]+$')]
MatrixValue = Annotated[float, Field(ge=-1.000001, le=1.000001, allow_inf_nan=False)]


StudCell = tuple[Annotated[float, Field(ge=-64, le=64, allow_inf_nan=False)],
                 Annotated[float, Field(ge=-64, le=64, allow_inf_nan=False)]]


ConnectorAddress = Annotated[str, Field(pattern=r'^c[1-9][0-9]{0,8}$')]


class OnStud(BaseModel):
    """Where to build on a mounted or earlier part.

    A stud as [column, row], or one of its connectors: a side stud, clip, bar,
    pin or hole, addressed as inspect_model and preview_part number them.
    angle_deg turns the new part about that connector from upright.
    """
    model_config = ConfigDict(extra='forbid')
    stud: StudCell = (0, 0)
    ref: LocalRef | None = None
    instance_id: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    own_stud: StudCell = (0, 0)
    under: bool = False  # Hang below the part instead of building on it.
    connector: ConnectorAddress | None = None
    own_connector: ConnectorAddress | None = None
    angle_deg: Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)] | None = None
    offset_ldu: LDU | None = None  # Along the connector, such as along a bar.

    @model_validator(mode='after')
    def validate_request(self):
        if (self.ref is None) == (self.instance_id is None):
            raise ValueError('on needs exactly one of ref or instance_id')
        if self.connector is None:
            if (self.own_connector, self.angle_deg, self.offset_ldu) != (None, None, None):
                raise ValueError('own_connector, angle_deg and offset_ldu need connector')
        elif self.under or {'stud', 'own_stud'} & self.model_fields_set:
            raise ValueError('Give a stud or a connector, not both')
        return self


class Repeat(BaseModel):
    """Copies of parts turned about a vertical axis."""
    model_config = ConfigDict(extra='forbid')
    count: Literal[2, 4]
    refs: Annotated[list[LocalRef], Field(min_length=1, max_length=MAX_STEP_PARTS)] | None = None
    center_frame_ldu: tuple[LDU, LDU] = (0, 0)


class Slides(BaseModel):
    """Travel of a part that slides, counted from where it is mounted."""
    model_config = ConfigDict(extra='forbid')
    axis_ldraw: tuple[MatrixValue, MatrixValue, MatrixValue] = Field(description='Direction of positive slide_ldu')
    min_ldu: float = Field(ge=-1000, le=0)
    max_ldu: float = Field(ge=0, le=1000)

    @model_validator(mode='after')
    def validate_travel(self):
        if not any(self.axis_ldraw) or self.min_ldu == self.max_ldu:
            raise ValueError('slides needs a non-zero axis_ldraw and travel')
        return self


class BuildStepPart(BaseModel):
    model_config = ConfigDict(extra='forbid')
    ref: LocalRef
    part_id: Annotated[str, Field(min_length=1, max_length=128)]
    color: Annotated[int, Field(strict=True, ge=0)] = 16
    position_ldu: tuple[LDU, LDU, LDU] | None = None
    position_frame_ldu: tuple[LDU, LDU, LDU] | None = None
    rotation_ldraw: tuple[MatrixValue, MatrixValue, MatrixValue, MatrixValue, MatrixValue,
                          MatrixValue, MatrixValue, MatrixValue, MatrixValue] | None = None
    quarter_turns: Literal[0, 1, 2, 3] | None = None
    quarter_turns_frame: Literal[0, 1, 2, 3] | None = None
    anchor_id: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    anchor_ref: LocalRef | None = None
    construction_region: construction_space.VolumeName | None = None
    on: OnStud | None = None
    facing: Literal['forward', 'back', 'left', 'right'] | None = None
    loose: bool = False
    slides: Slides | None = None
    compression_ldu: float | None = Field(default=None, ge=0,
                                          description='Mount a shock absorber this much pushed together')
    bend_deg: tuple[float, float] | None = Field(
        default=None, description='Mount a universal joint bent about its two cross arms (X, then Y)')

    @model_validator(mode='after')
    def validate_request(self):
        if self.loose and (self.on is not None or self.anchor_id is not None or self.anchor_ref is not None
                           or (self.position_ldu is None and self.position_frame_ldu is None)):
            raise ValueError('A loose part takes an explicit position and no on or anchor')
        positions = sum(v is not None for v in (self.position_ldu, self.position_frame_ldu))
        if positions > 1 or (positions and self.on is not None):
            raise ValueError('Provide at most one of position_ldu, position_frame_ldu or on')
        if self.on is not None and (self.anchor_id is not None or self.anchor_ref is not None):
            raise ValueError('on already names the part to build on; leave out the anchor')
        if sum(v is not None for v in (self.rotation_ldraw, self.quarter_turns, self.quarter_turns_frame,
                                       self.facing)) > 1:
            raise ValueError('Choose at most one rotation representation')
        if self.on is not None and self.on.connector is not None and sum(v is not None for v in (
                self.rotation_ldraw, self.quarter_turns, self.quarter_turns_frame, self.facing)):
            raise ValueError('A connector sets the orientation; turn the part with angle_deg')
        if self.anchor_id is not None and self.anchor_ref is not None:
            raise ValueError('Choose anchor_id or anchor_ref')
        if self.rotation_ldraw is not None:
            axes = [self.rotation_ldraw[i:i+3] for i in range(0, 9, 3)]
            if (any(abs(dot(a, b) - (i == j)) > 1e-6 for i, a in enumerate(axes) for j, b in enumerate(axes))
                    or abs(determinant(self.rotation_ldraw) - 1) > 1e-6):
                raise ValueError('Rotation must be a proper orthonormal matrix')
        return self

    def rotation(self, frame):
        if self.facing is not None:
            return step_placement.facing_rotation(frame or step_placement.DEFAULT_FRAME, self.facing)
        if self.quarter_turns_frame is not None:
            if frame is None:
                raise ValueError('Set the model reference frame before using frame coordinates')
            return frame.ldraw_pose().compose(Pose(ROTATIONS[self.quarter_turns_frame])).rotation
        return self.rotation_ldraw or ROTATIONS[self.quarter_turns or 0]

    def pose(self, frame):
        """The pose of a part placed by position; without one it is at the origin."""
        if self.position_frame_ldu is not None and frame is None:
            raise ValueError('Set the model reference frame before using frame coordinates')
        position = self.position_ldu or (0, 0, 0)
        if self.position_frame_ldu is not None:
            position = tuple(frame.origin_ldu[i] + sum(v * axis[i] for v, axis in
                             zip(self.position_frame_ldu, frame.vectors)) for i in range(3))
        return Pose.from_ldraw(position, self.rotation(frame))


def _expand(rows, repeat):
    """Each row with its copy number; originals first, then one turn at a time."""
    expanded = [(row, 0) for row in rows]
    if repeat is None:
        return expanded
    known = {row.ref for row in rows}
    chosen = known if repeat.refs is None else set(repeat.refs)
    if not chosen <= known:
        raise ValueError('repeat.refs must name parts in this step')
    expanded += [(row, k) for k in range(1, repeat.count) for row in rows if row.ref in chosen]
    if len(expanded) > MAX_STEP_PIECES:
        raise ValueError(f'A step holds at most {MAX_STEP_PIECES} parts after repeating')
    return expanded


def _copy_name(ref, k):
    return ref if not k else f'{ref}~{k + 1}'


def _nearby(engine, model_id, model, pieces, trial, row, pose):
    """A free pose with the same orientation near a refused one, if the search finds any."""
    from .placement_search import SearchOptions, search
    from .placement_validation import PlacementFilter, PositionPreference
    low = tuple(v - SUGGESTION_REACH for v in pose.translation)
    high = tuple(v + SUGGESTION_REACH for v in pose.translation)
    branch = replace(model, pieces=[*model.pieces, *pieces], index=trial, candidates={})
    options = SearchOptions(
        placement_filter=PlacementFilter(bounds_ldu=(low, high), rotation_ldraw=pose.rotation),
        position_preference=PositionPreference(raw=pose.translation),
        construction_region=row.construction_region)
    try:
        found = search(engine, model_id, branch, row.part_id, row.color, None, 1, options,
                       pose_budget=64, prune=True)
    except ValueError:
        return None
    for candidate in found.get('candidates', ()):
        return {'position_ldu': candidate['position_ldu'], 'rotation_ldraw': candidate['rotation_ldraw']}
    return None


def _raise_to_clear(engine, frame, part_id, pose, trial):
    """How many plates up a colliding part first is free, and whether it then touches anything."""
    up = (frame or step_placement.DEFAULT_FRAME).vectors[1]
    for plates in range(1, MAX_RAISE_PLATES + 1):
        raised = Pose(pose.rotation, tuple(p + 8 * plates * a for p, a in zip(pose.translation, up)))
        contacts, collision, _, _ = engine.mechanics.check(part_id, raised, trial)
        if collision == 'verified':
            return {'plates': plates, 'connected': bool(contacts)}
    return None


def evaluate(engine, model, parts, *, repeat=None, model_id=None, known=None, drawn=None):
    """Return all validated pieces and a private index, or the failures.

    known maps the refs of earlier steps in the same call to their pieces.
    drawn collects (ref, piece, reason) for every part that got a pose, for a picture.
    """
    if not 1 <= len(parts) <= MAX_STEP_PARTS:
        raise ValueError(f'Provide one to {MAX_STEP_PARTS} parts')
    parts = [BuildStepPart.model_validate(row) for row in parts]
    if len({row.ref for row in parts}) != len(parts):
        raise ValueError('Build step refs must be unique')
    repeat = None if repeat is None else Repeat.model_validate(repeat)
    known = known or {}
    expanded = _expand(parts, repeat)
    repeated = {row.ref for row, k in expanded if k}
    frame = step_placement.frame_of(model)
    refs, poses, failed = {}, {}, set()
    trial = SpatialHash()
    trial.extend(model.index.all())
    pieces, placed_rows, failures = [], [], []
    substitutions, seated = {}, {}
    step_id = uuid4().hex
    stock = engine._inventory_rules.stock(model)
    used = engine._inventory_rules.usage(model, model.pieces) if stock is not None else None
    geometry = {}  # ref or instance_id -> part geometry, for building on it.

    def fail(name, reason, **details):
        failed.add(name)
        if len(failures) < MAX_FAILURES:
            failures.append({'ref': name, 'reason': reason, **details})

    def names():
        return {value: key for key, value in (*known.items(), *refs.items())}

    def info_of(part_id):
        return engine.mechanics.info(engine._geometry_id(model, part_id))

    for position, (row, k) in enumerate(expanded):
        name = _copy_name(row.ref, k)
        earlier = {other.ref for other, turn in expanded[:position] if not turn}
        target = row.anchor_ref or (row.on.ref if row.on else None)
        if target is not None and target not in earlier and target not in known:
            raise ValueError('anchor_ref and on.ref must name an earlier part')
        anchor = row.anchor_id or (row.on.instance_id if row.on else None)
        if anchor is not None and model.index.get(anchor) is None:
            raise ValueError('anchor_id and on.instance_id must name a mounted instance')
        # A copy keeps its anchor only when that was copied along with it.
        if k:
            anchor = None
        if target is not None and target not in earlier:
            anchor = known.get(_copy_name(target, k), None if k else known[target])
        elif target is not None:
            anchor_name = _copy_name(target, k) if target in repeated else (target if not k else None)
            if anchor_name in failed or (anchor_name is not None and anchor_name not in refs):
                fail(name, 'depends_on_failed_ref', depends_on=anchor_name)
                continue
            anchor = refs.get(anchor_name)
        if k and row.ref not in poses:
            fail(name, 'depends_on_failed_ref', depends_on=row.ref)
            continue
        replaced = None
        if stock is not None:
            part_id, replaced = substitute(engine, model, row.part_id, row.color, used=used)
            if replaced:
                row = row.model_copy(update={'part_id': part_id})
                substitutions[name] = replaced
        try:
            engine._part(model, row.part_id, row.color)
        except ValueError as exc:
            fail(name, 'invalid_part_or_color', message=str(exc))
            continue
        seat = None
        if k and row.slides is not None:
            raise ValueError('slides does not combine with repeat: name the sliding part once')
        if k:
            pose = step_placement.turned_about_up(
                frame, repeat.center_frame_ldu, k * (4 // repeat.count), poses[row.ref])
        elif row.on is not None:
            anchor_piece = next((p for p in [*model.pieces, *pieces] if p.id == anchor), None)
            try:
                if row.on.connector is not None:
                    pose, seat = connector_seat.solve(
                        engine.mechanics, frame, anchor, info_of(anchor_piece.part_id), anchor_piece.pose,
                        engine._geometry_id(model, row.part_id), row.on.connector, trial,
                        own_connector=row.on.own_connector, angle_deg=row.on.angle_deg,
                        offset_ldu=row.on.offset_ldu)
                else:
                    pose = step_placement.on_stud(
                    frame, info_of(anchor_piece.part_id), anchor_piece.pose, info_of(row.part_id),
                    row.rotation(model.reference_frame), row.on.stud, row.on.own_stud,
                    under=row.on.under)
            except ValueError as exc:
                fail(name, 'no_such_seat', message=str(exc))
                continue
        else:
            if row.position_ldu is None and row.position_frame_ldu is None and (model.pieces or pieces):
                raise ValueError('Only the first part of an empty model may leave out position and on')
            pose = row.pose(model.reference_frame)
        if not k:
            poses[row.ref] = pose
        if stock is not None:
            key = engine._inventory_rules.stock_key(model, row.part_id, row.color)
            remaining = stock.get(key, 0) - used[key]
            if remaining < 1:
                instead = alternatives(engine, model, row.part_id, row.color, used)
                fail(name, 'insufficient_inventory', **engine._stock_fields(key),
                     required=1, remaining=remaining, **({'in_stock_instead': instead} if instead else {}))
                continue
        region = construction_space.prepare(model,row.construction_region)
        if violation := construction_space.check(engine,model,row.part_id,pose,region):
            reason = violation.pop('reason')
            fail(name, reason, **violation)
            continue
        part_id = engine._geometry_id(model, row.part_id)
        if row.compression_ldu:
            telescope = engine.mechanics.telescope(part_id)
            if telescope is None:
                fail(name, 'not_a_shock_absorber')
                continue
            if row.compression_ldu > telescope.travel:
                fail(name, 'shock_beyond_travel', max_compression_ldu=telescope.travel)
                continue
            part_id = telescopic.geometry_id(part_id, row.compression_ldu)
        bend = row.bend_deg if row.bend_deg and any(row.bend_deg) else None
        if bend:
            if engine.mechanics.universal_joint(part_id) is None:
                fail(name, 'not_a_universal_joint')
                continue
            if universal_joint.angle_between(bend) > universal_joint.LIMIT + 1e-6:
                fail(name, 'joint_bend_too_large', max_between_shafts_deg=universal_joint.LIMIT)
                continue
            part_id = universal_joint.geometry_id(part_id, bend)
        if not model.pieces and not pieces:
            if anchor is not None or pose.translation != Pose().translation or (
                    pose.rotation != Pose().rotation):
                fail(name, 'seed_requires_origin',
                     message='The first part of an empty model goes at the origin: leave out '
                             'on, anchor, position, quarter turns, rotation and facing')
                break
            contacts, kinds, hinges = (), (), ()
        else:
            evidence = {}
            contacts, collision, kinds, hinges = engine.mechanics.check(part_id, pose, trial)
            reason = None
            if collision != 'verified':
                reason = 'collision' if collision == 'rejected' else 'collision_unknown'
            elif not contacts and not row.loose:
                reason = 'no_free_contact'
            elif anchor is not None and anchor not in contacts:
                reason = 'required_anchor_contact_missing'
            if seat is not None and 'reason' in seat:
                reason = seat['reason']
            if reason:
                details = {'position_ldu': pose.translation, 'rotation_ldraw': pose.rotation,
                           **({k: v for k, v in seat.items() if k != 'reason'} if seat else {})}
                if collision != 'verified':
                    # Asked again only now, to name what is in the way.
                    engine.mechanics.check(part_id, pose, trial, evidence=evidence)
                    if blocker := (evidence.get('blocking_collision') or {}).get('instance_id'):
                        other = names().get(blocker)
                        details['blocked_by'] = {'ref': other} if other else {'instance_id': blocker}
                if reason == 'collision' and seat is None and len(failures) < MAX_FAILURES:
                    if raised := _raise_to_clear(engine, frame, part_id, pose, trial):
                        details['free_if_raised'] = raised
                if model_id is not None and seat is None and len(failures) < MAX_FAILURES:
                    if free := _nearby(engine, model_id, model, pieces, trial, row, pose):
                        details['nearby'] = free
                fail(name, reason, **details)
                if drawn is not None:
                    drawn.append((name, Piece(uuid4().hex, row.part_id, row.color, pose), reason))
                continue
        if stock is not None:
            used[key] += 1
        piece = Piece(uuid4().hex, row.part_id, row.color, pose, contacts, kinds, hinges,
                      build_step_id=step_id, loose=row.loose, compression=row.compression_ldu or None, bend=bend)
        trial.put(engine.mechanics.placed(piece.id, len(model.pieces)+len(pieces), part_id, pose))
        refs[name] = piece.id
        pieces.append(piece)
        if drawn is not None:
            drawn.append((name, piece, None))
        placed_rows.append((name, piece))
        if seat:
            seated[name] = seat
    if failures:
        return {'valid': False, 'applied': False, 'revision': model.revision,
                'diagnostic': failures[0], 'diagnostics': failures}, None, None
    reverse = names()
    meshes = gear_mesh.meshing(engine.mechanics, [trial.get(p.id) for p in (*model.pieces, *pieces)])
    rows = [{'ref': name, 'part_id': p.part_id, 'color': p.color,
             'position_ldu': p.pose.translation, 'rotation_ldraw': p.pose.rotation,
             'contacts': [{'ref': reverse[c]} if c in reverse else {'instance_id': c} for c in sorted(p.contacts, key=lambda c: (c not in reverse, reverse.get(c, c)))],
             **({'meshes_with': [{'ref': reverse[c]} if c in reverse else {'instance_id': c}
                                 for c in meshes[p.id]]} if p.id in meshes else {}),
             **({'substituted_part': substitutions[name]} if name in substitutions else {}),
             **({'seat': seated[name]} if name in seated else {}),
             **({'loose': True} if p.loose else {}),
             **({'compression_ldu': p.compression} if p.compression else {}),
             **({'bend_deg': list(p.bend)} if p.bend else {}),
             **engine._reference_fields(model, p.part_id)}
            for name, p in placed_rows]
    return {'valid': True, 'applied': False, 'revision': model.revision, 'parts': rows,
            **engine._geometry_notice(model), 'physical_build': 'not_tested'}, pieces, trial


def declare_slides(model, group, rows, pieces):
    """Record the sliders a committed step asked for; call once its pieces are in the model."""
    wanted = {row.ref: row.slides for row in map(BuildStepPart.model_validate, group) if row.slides}
    asked = [{'instance_id': piece.id, **wanted[row['ref']].model_dump()}
             for row, piece in zip(rows, pieces) if row['ref'] in wanted]
    if asked:
        model.sliders += mechanism.declare(model, (), asked)[1]


def run(engine, model_id, model, groups, *, dry_run, repeat=None):
    """Several steps in order; each valid one is committed before the next is tried."""
    if not 1 <= len(groups) <= MAX_STEPS:
        raise ValueError(f'Provide one to {MAX_STEPS} steps')
    groups = [[BuildStepPart.model_validate(row) for row in group] for group in groups]
    all_refs = [row.ref for group in groups for row in group]
    if len(set(all_refs)) != len(all_refs):
        raise ValueError('Build step refs must be unique over all steps')
    repeat = None if repeat is None else Repeat.model_validate(repeat)
    if repeat is not None and repeat.refs is not None and not set(repeat.refs) <= set(all_refs):
        raise ValueError('repeat.refs must name parts in these steps')
    known, done, branch = {}, [], model
    for number, group in enumerate(groups):
        own = repeat
        if repeat is not None and repeat.refs is not None:
            chosen = [row.ref for row in group if row.ref in repeat.refs]
            own = repeat.model_copy(update={'refs': chosen}) if chosen else None
        result, pieces, trial = evaluate(engine, branch, group, repeat=own, model_id=model_id, known=known)
        if not result['valid']:
            return {'valid': False, 'applied': bool(done) and not dry_run, 'revision': model.revision,
                    'steps': done, 'failed_step': number + 1,
                    'diagnostic': result['diagnostic'], 'diagnostics': result['diagnostics']}
        known.update({row['ref']: piece.id for row, piece in zip(result['parts'], pieces)})
        step = {'parts': result['parts']}
        if dry_run:
            branch = replace(branch, pieces=[*branch.pieces, *pieces], index=trial, candidates={})
        else:
            model.pieces.extend(pieces)
            model.index = trial
            for row, piece in zip(result['parts'], pieces):
                row['instance_id'] = piece.id
            step['build_step_id'] = pieces[0].build_step_id
            declare_slides(model, group, result['parts'], pieces)
            engine._registry.changed(model_id, model)
        done.append(step)
    return {'valid': True, 'applied': not dry_run, 'revision': model.revision, 'steps': done,
            **engine._geometry_notice(model), 'physical_build': 'not_tested'}


def remaining_parts(engine, model):
    """How many pieces a finite inventory still holds, or None when unlimited."""
    stock = engine._inventory_rules.stock(model)
    if stock is None:
        return None
    used = engine._inventory_rules.usage(model, model.pieces)
    return sum(max(0, quantity - used[key]) for key, quantity in stock.items())
