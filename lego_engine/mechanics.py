"""FormBlocks integration for upright stud connections."""
from functools import lru_cache
from pathlib import Path
from threading import RLock

from app.connect import ConnectService, OverlapSettings, Pose, SnapSettings, neighbours
from app.connect import solid
from app.connect.overlap import measure
from app.connect.snap import snap
from app.connect.vec import apply, rotation_about, sub
from app.library import LibraryService

FORMBLOCKS_COMMIT = '792ae9e274b6dd62220626e7ab301c2a181bffb2'
DEFAULT_PARTS = ('3001', '3003', '3004', '3005', '3020', '3022', '3023', '3034')
ROTATIONS = tuple(rotation_about((0.0, 1.0, 0.0), turn) for turn in range(4))
SNAP = SnapSettings(reach=0.1, ground=False)
OVERLAP = OverlapSettings(enabled=True)
_SOLID_LOCK = RLock()


class Mechanics:
    def __init__(self, library_root: Path, cache: Path):
        self.library = LibraryService(cache, folder=library_root)
        self.root = self.library.require().root
        self.service = ConnectService(self.library, cache)
        self.solids = solid.for_library(self.library, cache)
        self.parts = {}
        for part_id in DEFAULT_PARTS:
            info = self.info(part_id)
            if info.found and info.shape.bounds and {'stud', 'anti_stud'} <= {c.kind for c in info.connectors}:
                path = self.root / 'parts' / f'{part_id}.dat'
                with path.open(encoding='utf-8-sig', errors='replace') as source:
                    self.parts[part_id] = source.readline().strip().removeprefix('0 ')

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
        underside = [c for c in self.info(part_id).connectors if c.kind == 'anti_stud' and c.axis[1] > 0.99]
        seen = set()
        for anchor in anchors:
            for stud in anchor.model_connectors:
                if stud.kind != 'stud' or stud.axis[1] > -0.99:
                    continue
                for rotation in ROTATIONS:
                    for connector in underside:
                        pose = Pose(rotation, sub(stud.position, apply(rotation, connector.position)))
                        if pose not in seen:
                            seen.add(pose)
                            yield pose
