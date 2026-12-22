"""Revision-independent profile addresses and read-only mating observations.

The backend registry owns mating compatibility. These observations are not
placement validation or a promise that a new part can use a connector.
"""
from hashlib import sha256
import json
from math import isfinite

from app.connect.snap import neighbours

from .mechanical_contacts import SNAP

MAX_CONNECTORS = 128
MAX_NUMBERED_CONNECTORS = 32
MAX_INSPECT_INSTANCES = 16
MAX_MATE_CHECKS = 8192


def valid_connector(c):
    return (len(c.position) == len(c.axis) == 3
            and all(isfinite(v) for v in (*c.position, *c.axis, c.length))
            and c.length >= 0 and any(c.axis)
            and (c.ref is None or (len(c.ref) == 3 and all(isfinite(v) for v in c.ref))))


def profile_identity(mechanics, info):
    """Shared address namespace for inspection and hard placement requirements."""
    registry = mechanics.service.registry
    valid = [(i, c) for i, c in enumerate(info.connectors) if valid_connector(c)] if info.found else []
    version = sha256(json.dumps({
        'schema': 1, 'geometry': info.name, 'registry': registry.versions(),
        'connectors': [(i, c.as_dict()) for i, c in valid],
        'source_connector_count': len(info.connectors), 'missing': info.missing,
    }, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest() if valid else None
    status = ('unavailable' if not info.found else 'not_identified' if not valid
              else 'partial' if info.missing or len(valid) != len(info.connectors) else 'identified')
    return valid, version, status


def describe_profile(mechanics, info, *, pose=None, instance_id=None, index=None, approximate=False, connector_indices=None, mate_budget=MAX_MATE_CHECKS):
    # IDs refer to the ordered effective profile including derived connectors.
    registry = mechanics.service.registry
    valid, version, status = profile_identity(mechanics, info)
    near = None
    if index is not None and pose is not None and status == 'identified' and not approximate and info.shape.bounds is not None:
        near = neighbours(index, info, pose, reach=SNAP.reach, exclude=[instance_id])
        # A part without verifiable nearby profile cannot establish absence
        # of mating. Geometry without bounds cannot be spatially excluded.
        if (any(not p.info.found or p.info.missing or not p.info.connectors
                or any(not valid_connector(c) for c in p.info.connectors) for p in near)
                or any(p.shape.bounds is None for p in index.all() if p.key != instance_id)):
            near = None

    rows = []
    remaining = mate_budget
    selected = valid if connector_indices is None else [(i,c) for i,c in valid if i in connector_indices]
    for i, c in selected[:MAX_CONNECTORS]:
        partners = sorted(registry.partners(c.kind))
        row = {'connector_id': f'c{i+1}', 'profile_version': version,
               'kind': c.kind, 'position_local_ldu': c.position, 'axis_local_ldu': c.axis,
               'length_ldu': c.length, 'compatible_kinds': partners, 'occupancy': 'unknown'}
        if pose is not None:
            row.update(position_ldu=pose.point(c.position), axis_ldu=pose.direction(c.axis))
        if instance_id is not None:
            row['instance_id'] = instance_id
        if near is not None and partners:
            moving = c.placed(pose)
            complete = True
            occupied = False
            for other in near:
                for target in other.model_connectors:
                    if remaining <= 0:
                        complete = False
                        break
                    remaining -= 1
                    if target.kind not in partners:
                        continue
                    mate = registry.mate(moving, target)
                    if mate is not None and mate.residual <= SNAP.mate_distance:
                        occupied = True
                        break
                if occupied or not complete:
                    break
            if occupied:
                # A shaft may still admit another connection on a free segment.
                row['occupancy'] = 'occupied_segment' if registry.spans(c.kind) and c.length > 0 else 'occupied'
            elif complete:
                row['occupancy'] = 'free'
        rows.append(row)
    return {'connector_metadata': status, 'connector_profile_version': version,
            'connector_profile_geometry': info.name, 'connector_count': len(valid),
            'connector_occupancy_basis': 'registry_mating_not_placement_validation',
            'connectors_truncated': len(valid) > len(rows), 'connectors': rows}
