"""Versioned connector requirements for one placement, checked at the final pose."""
from dataclasses import dataclass
from math import dist
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .connector_inspection import profile_identity
from .connector_profiles import STUD_MATES
from .mechanical_contacts import SNAP

ConnectorId = Annotated[str, Field(pattern=r'^c[1-9][0-9]{0,8}$')]
ProfileVersion = Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')]


class ConnectorRequirement(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    target_instance_id: Annotated[str, Field(min_length=1, max_length=128)]
    target_connector_id: ConnectorId
    target_profile_version: ProfileVersion
    source_connector_id: ConnectorId | None = None
    source_profile_version: ProfileVersion | None = None

    @model_validator(mode='after')
    def require_source_version(self):
        if (self.source_connector_id is None) != (self.source_profile_version is None):
            raise ValueError('Specify both source_connector_id and source_profile_version, or neither')
        return self


ConnectorRequirements = Annotated[list[ConnectorRequirement], Field(min_length=1, max_length=16)]


class SubmodelConnectorRequirement(ConnectorRequirement):
    """A requirement that also names which part of the draft has to make the connection."""
    source_instance_id: Annotated[str, Field(min_length=1, max_length=128)]


SubmodelConnectorRequirements = Annotated[list[SubmodelConnectorRequirement], Field(min_length=1, max_length=16)]


@dataclass(frozen=True)
class ConnectorGuard:
    """Candidate-only requirements; never persisted as mounted part metadata."""
    requirements: tuple[ConnectorRequirement, ...]
    source_profile_version: str
    anchor_id: str | None
    side_studs_only: bool
    top_anchor: str | None


@dataclass(frozen=True)
class PreparedConnectorRequirements:
    guard: ConnectorGuard
    # Resolved backend connector offsets: (target instance, target index, optional source index).
    addresses: tuple
    # Conservative prefilter for point stud contacts only. Other families defer
    # to the full validator (e.g. a clip may mate anywhere along a bar).
    stud_checks: tuple

    def may_match(self, pose):
        return all(any(dist(pose.point(source),target) <= SNAP.mate_distance + 0.01
                       for source in sources) for target,sources in self.stud_checks)

    def report(self, pairs, mechanically_verified):
        rows = []
        for request, (instance, target, source) in zip(self.guard.requirements, self.addresses):
            matches = sorted({held for key, index, held in pairs
                              if key == instance and index == target and (source is None or held == source)})
            rows.append({**request.model_dump(exclude_none=True),
                         'status': ('matched' if matches else 'missing') if mechanically_verified else 'not_verified',
                         'matched_source_connector_ids': [f'c{i+1}' for i in matches] if mechanically_verified else []})
        return {'source_profile_version': self.guard.source_profile_version,
                'satisfied': mechanically_verified and all(r['status']=='matched' for r in rows),
                'requirements': rows}


def _identified(mechanics, info, label):
    valid, version, status = profile_identity(mechanics, info)
    if status != 'identified':
        raise ValueError(f'Connector profile unavailable or partial: {label}')
    return dict(valid), version


def _index(address, connectors):
    i = int(address[1:])-1
    if i not in connectors:
        raise ValueError(f'Unknown connector ID: {address}')
    return i


def prepare(mechanics, model, inventory, part_id, requirements, *, anchor_id=None,
            side_studs_only=False, top_anchor=None, expected_source_version=None):
    if requirements is None:
        return None
    if not 1 <= len(requirements) <= 16:
        raise ValueError('Provide one to 16 connector requirements')
    rows = tuple(ConnectorRequirement.model_validate(r) for r in requirements)
    if len(set(rows)) != len(rows):
        raise ValueError('Duplicate connector requirements')
    if part_id in model.mold_references:
        raise ValueError('Connector requirements do not support approximate source profiles')
    source_info = mechanics.info(inventory.geometry_id(model,part_id))
    sources, version = _identified(mechanics, source_info, 'source')
    if expected_source_version is not None and version != expected_source_version:
        raise ValueError('Stale source connector profile version')
    mounted = {p.id:p for p in model.pieces}
    targets = {}
    addresses, stud_checks = [], []
    registry = mechanics.service.registry
    for row in rows:
        instance = row.target_instance_id
        if instance not in targets:
            placed = model.index.get(instance)
            if placed is None or instance not in mounted:
                raise ValueError('Unknown connector target instance')
            if mounted[instance].part_id in model.mold_references:
                raise ValueError('Connector requirements do not support approximate target profiles')
            connectors, target_version = _identified(mechanics, placed.info, 'target')
            targets[instance] = (placed, connectors, target_version)
        placed, connectors, target_version = targets[instance]
        if target_version != row.target_profile_version:
            raise ValueError('Stale target connector profile version')
        target = _index(row.target_connector_id, connectors)
        source = None
        if row.source_connector_id is not None:
            if row.source_profile_version != version:
                raise ValueError('Stale source connector profile version')
            source = _index(row.source_connector_id, sources)
            if not registry.pair(sources[source].kind, connectors[target].kind):
                raise ValueError('Incompatible requested connector kinds')
        addresses.append((instance,target,source))
        fixed = placed.model_connectors[target]
        if fixed.kind in STUD_MATES:
            possible = tuple(c.position for i,c in sources.items()
                             if c.kind == STUD_MATES[fixed.kind] and (source is None or i == source))
            stud_checks.append((fixed.position,possible))
    return PreparedConnectorRequirements(ConnectorGuard(rows, version, anchor_id, side_studs_only, top_anchor),
                                        tuple(addresses),tuple(stud_checks))


def verify(mechanics, part_id, pose, index, prepared, **kwargs):
    """Use the shared final-pose validator; never infer proof from capped diagnostics."""
    if prepared is None:
        return mechanics.check(part_id,pose,index,**kwargs), None
    pairs = set()
    result = mechanics.check(part_id,pose,index,matched_pairs=pairs,**kwargs)
    return result, prepared.report(pairs, result[1]=='verified' and bool(result[0]))


@dataclass(frozen=True)
class PreparedSubmodelRequirements:
    rows: tuple
    # Per requirement: (draft instance, target instance, target index, optional source index).
    addresses: tuple

    def moving(self):
        return {source for source, *_ in self.addresses}

    def matched(self, instance, pairs):
        """The requirements that the contacts of this draft part satisfy."""
        return {n for n, (source, target, index, wanted) in enumerate(self.addresses) if source == instance
                and any(key == target and i == index and (wanted is None or held == wanted)
                        for key, i, held in pairs)}

    def report(self):
        """For a verified candidate, where every requirement is met."""
        return {'satisfied': True, 'requirements': [
            {**row.model_dump(exclude_none=True), 'status': 'matched'} for row in self.rows]}


def prepare_submodel(mechanics, parent, source, inventory, requirements):
    if requirements is None:
        return None
    if not 1 <= len(requirements) <= 16:
        raise ValueError('Provide one to 16 connector requirements')
    rows = tuple(SubmodelConnectorRequirement.model_validate(r) for r in requirements)
    if len(set(rows)) != len(rows):
        raise ValueError('Duplicate connector requirements')
    drafted = {p.id: p for p in source.pieces}
    mounted = {p.id: p for p in parent.pieces}
    addresses = []
    for row in rows:
        piece = drafted.get(row.source_instance_id)
        if piece is None:
            raise ValueError('Unknown connector source instance in the submodel')
        target = mounted.get(row.target_instance_id)
        placed = parent.index.get(row.target_instance_id)
        if target is None or placed is None:
            raise ValueError('Unknown connector target instance')
        if piece.part_id in source.mold_references or target.part_id in parent.mold_references:
            raise ValueError('Connector requirements do not support approximate profiles')
        targets, version = _identified(mechanics, placed.info, 'target')
        if version != row.target_profile_version:
            raise ValueError('Stale target connector profile version')
        index = _index(row.target_connector_id, targets)
        wanted = None
        if row.source_connector_id is not None:
            sources, version = _identified(
                mechanics, mechanics.info(inventory.piece_geometry(source, piece)), 'source')
            if version != row.source_profile_version:
                raise ValueError('Stale source connector profile version')
            wanted = _index(row.source_connector_id, sources)
            if not mechanics.service.registry.pair(sources[wanted].kind, targets[index].kind):
                raise ValueError('Incompatible requested connector kinds')
        addresses.append((row.source_instance_id, row.target_instance_id, index, wanted))
    return PreparedSubmodelRequirements(rows, tuple(addresses))
