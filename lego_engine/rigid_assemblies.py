"""External verified contacts of source-defined fixed-pose shortcuts.

A shortcut is a single rigid inventory item, not an articulated submodel.
Use complete child-part geometry and the exact source transforms; never use
the flattened shortcut's inferred sockets.
"""
from dataclasses import replace
from math import isfinite
from re import fullmatch, search

import numpy as np
from app.connect.connector import merge
from app.connect.vec import Pose, columns, cross, determinant, dot, normalise
from app.library.headers import read_header
from . import minifig_body
from app.library.index import KIND_ALIAS, KIND_MOVED, KIND_PART, KIND_PHYSICAL_COLOUR, kind_of

MAX_DEPTH = 8
MAX_LEAVES = 64
EXTERNAL_KINDS = frozenset({'stud', 'anti_stud', 'clip'}) | minifig_body.KINDS


def admitted(header, category):
    """Expand only the newly supported head/headwear and body shortcut families."""
    if header.org_type.casefold() != 'shortcut' or kind_of(header) != KIND_PART:
        return False
    if category == 'minifig headwear':
        return True
    return category in {'minifig', 'minifig upper', 'minifig lower'} and bool(
        search(r'^minifig (?:head\b|torso\b|hips and legs\b)', header.description.casefold()))


def rigid(pose):
    axes = columns(pose.rotation)
    return (all(isfinite(v) for v in pose.as_list())
            and abs(determinant(pose.rotation) - 1) <= .005
            and all(abs(dot(a, b) - (i == j)) <= .005
                    for i, a in enumerate(axes) for j, b in enumerate(axes)))


def components(root, walker, reference):
    """Return fully expanded physical leaves, or None for an unproven tree."""
    leaves = []

    def visit(name, pose, stack):
        if (len(stack) > MAX_DEPTH or name in stack
                or not fullmatch(r'[a-z0-9][a-z0-9_-]*\.dat', name)):
            return False
        path = root / 'parts' / name
        if not path.is_file():
            return False
        header = read_header(path)
        org = header.org_type.casefold()
        wrapper = kind_of(header) in {KIND_ALIAS, KIND_MOVED, KIND_PHYSICAL_COLOUR}
        if org == 'shortcut' or wrapper:
            data = walker.source.get(name)
            if (data is None or data.triangles or not data.refs
                    or (wrapper and len(data.refs) != 1)):
                return False
            return all(rigid(child) and visit(ref.casefold(), pose.compose(child), (*stack, name))
                       for ref, child in data.refs)
        if org != 'part' or len(leaves) >= MAX_LEAVES:
            return False
        leaves.append((name, pose))
        return True

    return tuple(leaves) if visit(reference, Pose(), ()) else None


def contact_volume(connector):
    """Conservative discrete access probe at the standard stud mating plane.

    Test both stud insertion and the surrounding bearing region on the
    exterior side. Actual model placement still uses full collision checks.
    """
    axis = np.asarray(connector.axis)
    basis = (1, 0, 0) if abs(axis[0]) < .8 else (0, 1, 0)
    radial = np.asarray(normalise(cross(connector.axis, basis)))
    tangent = np.cross(axis, radial)
    centre = np.asarray(connector.position)
    # Half-LDU lattice against the existing one-LDU solids, avoiding the
    # bearing plane itself. This is a conservative screening probe, not a
    # replacement for the engine's full overlap validation.
    depths = np.arange(.5, 4, .5)
    def cylinder(layers, radius):
        grid = np.arange(-radius, radius + .01, .5)
        u, v = np.meshgrid(grid, grid)
        uv = np.stack((u.ravel(), v.ravel()), axis=1)
        uv = uv[(uv ** 2).sum(axis=1) < radius ** 2]
        ring = uv[:, :1] * radial + uv[:, 1:] * tangent
        return (centre + layers[:, None, None] * axis
                + ring[None, :, :]).reshape(-1, 3)
    if connector.kind == 'clip':
        return cylinder(np.arange(-connector.length/2+.5, connector.length/2, .5), 4)
    if connector.kind in minifig_body.KINDS:
        insert = np.arange(.5, connector.length, .5)
        if connector.kind in {minifig_body.HEAD, minifig_body.WAIST}:
            insert = -insert
        probes = np.concatenate((cylinder(insert, 6), cylinder(depths, 7.5)))
        if connector.kind in {minifig_body.HIP, minifig_body.WAIST}:
            offset = np.asarray(connector.ref)*10
            return np.concatenate((probes-offset,probes+offset))
        return probes
    insertion = depths if connector.kind == 'stud' else -depths
    return np.concatenate((cylinder(insertion, 6), cylinder(depths, 7.5)))



def external_contacts(mechanics, reference):
    walker, _ = mechanics.service.walker()
    leaves = components(mechanics.root, walker, reference)
    if not leaves:
        return ()
    contacts = []
    solids = []
    for index, (name, pose) in enumerate(leaves):
        # Even leaves with no supported contact must participate in obstruction.
        walked = walker.walk(name, with_mesh=False)
        if not walked.found or walked.missing or walked.cycles:
            return ()
        shape = mechanics.solids.get(name)
        if shape is None or not shape.grid.any() or shape.step > 1:
            return ()
        solids.append((shape, pose.inverse()))
        child = name.removesuffix('.dat')
        if mechanics.catalog_part(child) is None:
            continue
        info = mechanics.info(child)
        if not info.found or info.missing or info.shape.bounds is None:
            return ()
        contacts.extend((index, c.placed(pose)) for c in info.connectors if c.kind in EXTERNAL_KINDS and (c.kind != 'clip' or minifig_body.is_grip(c)))

    available = []
    registry = mechanics.service.registry
    for index, contact in contacts:
        if any(other_index != index and mate is not None and mate.residual <= .5
               for other_index, other in contacts
               for mate in (registry.mate(contact, other),)):
            continue
        probes = contact_volume(contact)
        if any(other_index != index and shape.inside(
                probes @ np.asarray(inverse.rotation).reshape(3, 3).T + inverse.translation).any()
               for other_index, (shape, inverse) in enumerate(solids)):
            continue
        name = leaves[index][0]
        available.append(replace(contact, source=f'assembly:{name}:{contact.source}'))
    return tuple(merge(available))
