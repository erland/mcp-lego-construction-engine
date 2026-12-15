"""FormBlocks integration for upright stud connections."""
from dataclasses import dataclass
from functools import cached_property, lru_cache
from re import fullmatch
from pathlib import Path
from threading import RLock

from app.connect import ConnectService, OverlapSettings, Pose, SnapSettings, neighbours
from app.connect import solid
from app.connect.overlap import measure
from app.connect.snap import snap
from app.connect.vec import apply, rotation_about, sub
from app.library import LibraryService
from app.library.categories import category_of
from app.library.headers import read_header
from app.library.index import KIND_MOVED, KIND_PART, kind_of, moved_target

FORMBLOCKS_COMMIT = '792ae9e274b6dd62220626e7ab301c2a181bffb2'
STUD_CATEGORIES = frozenset({'baseplate', 'brick', 'plate', 'slope', 'tile'})
ROTATIONS = tuple(rotation_about((0.0, 1.0, 0.0), turn) for turn in range(4))
SNAP = SnapSettings(reach=0.1, ground=False)
OVERLAP = OverlapSettings(enabled=True)
_SOLID_LOCK = RLock()


@dataclass(frozen=True)
class CatalogPart:
    part_id: str
    description: str
    category: str


def top_stud(connector):
    return connector.kind == 'stud' and connector.axis[1] < -0.99


def underside_stud_socket(connector):
    return connector.kind == 'anti_stud' and connector.axis[1] > 0.99


class Mechanics:
    def __init__(self, library_root: Path, cache: Path):
        self.library = LibraryService(cache, folder=library_root)
        self.root = self.library.require().root
        self.service = ConnectService(self.library, cache)
        self.solids = solid.for_library(self.library, cache)

    @lru_cache(maxsize=1024)
    def catalog_part(self, part_id):
        """Read a part's official header without loading its geometry."""
        current = part_id
        seen = set()
        while current not in seen and fullmatch(r'[a-z0-9][a-z0-9_-]*', current):
            seen.add(current)
            path = self.root / 'parts' / f'{current}.dat'
            if not path.is_file():
                return None
            header = read_header(path)
            kind = kind_of(header)
            if kind == KIND_MOVED:
                current = moved_target(header)
                continue
            category = category_of(header)
            if kind == KIND_PART and category.casefold() in STUD_CATEGORIES:
                return CatalogPart(part_id, header.description, category)
            return None
        return None

    @cached_property
    def catalog(self):
        """Index canonical catalog metadata once, without resolving meshes."""
        parts = []
        for path in sorted((self.root / 'parts').glob('*.dat')):
            if not fullmatch(r'[a-z0-9][a-z0-9_-]*', path.stem) or not path.is_file():
                continue
            header = read_header(path)
            category = category_of(header)
            if category.casefold() in STUD_CATEGORIES and kind_of(header) == KIND_PART:
                parts.append(CatalogPart(path.stem, header.description, category))
        return parts

    @lru_cache(maxsize=1024)
    def stud_capabilities(self, part_id):
        if self.catalog_part(part_id) is None:
            return ()
        info = self.info(part_id)
        if not info.found or info.shape.bounds is None:
            return ()
        return tuple(name for name, match in (
            ('top_stud', top_stud), ('underside_stud_socket', underside_stud_socket),
        ) if any(match(connector) for connector in info.connectors))

    @lru_cache(maxsize=32)
    def info(self, part_id):
        return self.service.info(f'{part_id}.dat')

    def check(self, part_id, pose, index):
        """Check the final pose against all relevant neighbours."""
        info = self.info(part_id)
        near = neighbours(index, info, pose, reach=SNAP.reach)
        with _SOLID_LOCK:
            previous = solid.current()
            solid.use(self.solids)
            try:
                collision = 'verified'
                for piece in near:
                    overlap = measure(info, pose, piece.info, piece.pose, OVERLAP)
                    if overlap is not None and overlap.kind == 'overlap':
                        return (), 'rejected'
                    if self.solids.get(info.name) is None or self.solids.get(piece.info.name) is None:
                        collision = 'unknown'
            finally:
                solid.use(previous)
        seat = snap(info, pose, near, registry=self.service.registry, settings=SNAP)
        if seat is None or any(abs(value) > 1e-6 for value in seat.correction):
            return (), collision
        return tuple(sorted({pair.key for pair in seat.pairs if pair.key is not None})), collision

    def proposals(self, part_id, anchors):
        underside = [c for c in self.info(part_id).connectors if underside_stud_socket(c)]
        seen = set()
        for anchor in anchors:
            for stud in anchor.model_connectors:
                if not top_stud(stud):
                    continue
                for rotation in ROTATIONS:
                    for connector in underside:
                        pose = Pose(rotation, sub(stud.position, apply(rotation, connector.position)))
                        if pose not in seen:
                            seen.add(pose)
                            yield pose
