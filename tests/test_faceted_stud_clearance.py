"""Source-proven triangular-mesh clearance in faceted cutouts."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from math import cos, sin, pi

import numpy as np

from app.connect import Pose
from app.connect.connector import make

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.faceted_stud_clearance import (
    intersects_open_prism, primitive_planes, mesh_clear, clears_faceted_stud,
)
from lego_engine.mechanics import Mechanics, ROTATIONS, SNAP
from lego_engine.stud_clearance import clears_footprint
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


CASES = (
    ('18973',(0,-32,90)), ('18973p01',(0,-32,90)),
    ('18972',(0,-32,50)), ('65632',(0,-32,90)),
    ('65633',(0,-32,90)), ('76796',(0,-32,50)),
    ('41883',(0,0,40)),
)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class FacetedClearanceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_curved_windscreens_both_build_orders(self):
        for part,position in CASES:
            # 41883 has a separate inverse snap/no-seat limitation; only
            # its forward faceted-clearance case is in this regression.
            for reverse in ((False,) if part=="41883" else (False,True)):
                with self.subTest(part=part,reverse=reverse):
                    base,moving,pos = ((part,'3020',tuple(-v for v in position))
                                       if reverse else ('3020',part,position))
                    e=Engine(self.mechanics); model=e.create_model()['model_id']
                    anchor=e.seed_part(model,0,base)['instance_id']
                    with patch('lego_engine.stud_clearance.clears_faceted_stud',return_value=False):
                        before=e.diagnose_placement(model,1,moving,position_ldu=pos)
                    self.assertFalse(before['valid'],before)
                    self.assertEqual(before['collision_check'],'verified')
                    exact=e.diagnose_placement(model,1,moving,position_ldu=pos)
                    self.assertTrue(exact['valid'],exact)
                    self.assertEqual(exact['collision_check'],'verified')
                    self.assertTrue(exact['evidence']['matched_connections'])
                    if part=='18973':
                        self.assertEqual(len(exact['evidence']['matched_connections']),2)
                    found=e.find_placements(model,1,moving,anchor_id=anchor,
                        placement_filter=PlacementFilter(position_ldu=pos,quarter_turns=[0]))
                    self.assertEqual(len(found['candidates']),1,found)
                    e.add_part(model,1,found['candidates'][0]['placement_id'])
                    occupied=e.diagnose_placement(model,2,moving,position_ldu=pos)
                    self.assertFalse(occupied['valid'],occupied)

    def test_primitive_orientation_and_intrusion(self):
        m=self.mechanics
        for primitive in ('stud.dat','stud2.dat'):
            planes=primitive_planes(m.service,primitive)
            self.assertEqual(len(planes),18)
            # Facet normals differ from an ideal cylindrical radius.
            for x in (-30,30):
                self.assertTrue(mesh_clear(m.service,'18973.dat',primitive,Pose(translation=(x,32,-80))))
                angle=pi/16
                rot=(cos(angle),0,sin(angle),0,1,0,-sin(angle),0,cos(angle))
                self.assertFalse(mesh_clear(m.service,'18973.dat',primitive,Pose(rot,(x,32,-80))))
            self.assertFalse(mesh_clear(m.service,'18973.dat',primitive,Pose(translation=(-32,32,-80))))
            self.assertFalse(mesh_clear(m.service,'18973.dat',primitive,Pose(translation=(0,32,-100))))
            self.assertFalse(mesh_clear(m.service,'18973.dat',primitive,Pose(translation=(-30,31,-80))))
        # A thin rib crossing the volume is rejected even when all its
        # vertices are outside the prism; touching the nominal tip is allowed.
        planes=primitive_planes(m.service,'stud.dat')
        for vertices,expected in (
                (((-9,-2,0),(9,-2,0),(9,-2.001,0)),True),
                (((-9,-4,0),(9,-4,0),(0,-4,4)),False),
                (((5.9,-2,0),(6.1,-2,0),(6,-3,0)),True),
                (((7,-2,0),(8,-2,0),(8,-3,0)),False)):
            self.assertEqual(intersects_open_prism(np.array(vertices),planes),expected)
        self.assertFalse(mesh_clear(m.service,'nonexistent.dat','stud.dat',Pose()))

    def test_occupancy_and_source_guards(self):
        m=self.mechanics
        owner=m.info('3020'); receiver=m.info('18973')
        owner_pose=Pose(); receiver_pose=Pose(translation=(0,-32,90))
        shape=m.solids.get(receiver.name)
        for x,z in [(-30,10),(30,10)]:
            stud=next(c for c in owner.connectors if c.kind=='stud' and c.position==(x,0,z))
            args=(stud,receiver,receiver_pose,shape,m.service.registry,SNAP.mate_distance)
            self.assertFalse(clears_footprint(*args))
            self.assertTrue(clears_footprint(*args,service=m.service,stud_owner=owner,stud_owner_pose=owner_pose))
            self.assertFalse(clears_faceted_stud(m.service,receiver,receiver_pose,stud,owner,
                                                Pose(translation=(.1,0,0))))
            unknown=make('stud',stud.position,stud.axis,source='unknown')
            self.assertFalse(clears_faceted_stud(m.service,receiver,receiver_pose,unknown,owner,owner_pose))
        for x in (-10,10):
            aligned=next(c for c in owner.connectors if c.kind=='stud' and c.position==(x,0,-10))
            self.assertFalse(clears_footprint(aligned,receiver,receiver_pose,shape,m.service.registry,
                SNAP.mate_distance,service=m.service,stud_owner=owner,stud_owner_pose=owner_pose))


class FacetedClearanceMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_windscreen_search_and_commit(self,call,session,ldraw):
        ref={'model_id':(await call('create_model',allowed_parts=['3020','18973']))['model_id']}
        anchor=(await seed_first(call, **ref,expected_revision=0,part_id='3020',color=368))['instance_id']
        args={**ref,'expected_revision':1,'part_id':'18973','color':40,'anchor_id':anchor}
        pos=[0,-32,90]
        exact=await call('diagnose_placement',**args,position_ldu=pos)
        self.assertTrue(exact['valid'],exact)
        self.assertEqual(len(exact['evidence']['matched_connections']),2)
        found=await call('find_placements',**args,position_ldu=pos,quarter_turns=[0])
        self.assertEqual(len(found['candidates']),1,found)
        await call('add_part',**ref,expected_revision=1,placement_id=found['candidates'][0]['placement_id'])
        state=await call('inspect_model',**ref,expected_revision=2)
        self.assertEqual(state['pieces'][-1]['contacts'],[anchor])
