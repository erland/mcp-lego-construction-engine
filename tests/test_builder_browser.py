"""The builder page in a real browser: build, change, cancel, drag and search.

Set LEGO_TEST_BROWSER=1 with requirements-browser.txt installed and a Chromium
that Playwright can find. The page is served by the application itself; the
browser's requests are handed to it without opening a port.
"""
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from starlette.testclient import TestClient

from lego_engine import manual_build
from lego_engine.auth import Config, GoogleOAuth
from lego_engine.engine import Engine
from lego_engine.mcp_server import http_app
from lego_engine.mechanics import Mechanics
from lego_engine.web import Portal, SESSION_COOKIE
from test_auth import ORIGIN, SignedIdentity

ENABLED = os.environ.get('LEGO_TEST_BROWSER') == '1'
UPRIGHT = 1  # The first entry of an unturned part's rotation.


@unittest.skipUnless(ENABLED, 'Requires LEGO_TEST_BROWSER=1, LDraw and Chromium')
class BuilderBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import expect, sync_playwright
        cls.expect = staticmethod(expect)
        expect.set_options(timeout=30_000)
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        config = Config(ORIGIN, 'test-client', 'test-secret', frozenset({'alice@example.org'}), frozenset())
        oauth = GoogleOAuth(config, Path(cache.name) / 'oauth', SignedIdentity(config))
        cls.engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name)))
        identity = patch.object(Portal, 'identity', new=AsyncMock(return_value=('alice', 'alice@example.org')))
        identity.start()
        cls.addClassCleanup(identity.stop)
        cls.http = TestClient(http_app(cls.engine, oauth), base_url=ORIGIN, follow_redirects=False)
        cls.http.__enter__()
        cls.addClassCleanup(cls.http.__exit__, None, None, None)
        cls.http.cookies.set(SESSION_COOKIE, 'session-test')
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch(args=['--use-gl=swiftshader', '--enable-unsafe-swiftshader'])
        cls.addClassCleanup(cls.browser.close)

    # The model, built directly in the engine before the page is opened.

    def model(self, *pieces, stock=None):
        options = {} if stock is None else {'inventory': stock}
        model = self.engine.create_model(owner='alice', **options)['model_id']
        revision = 0
        for number, (part, colour, position) in enumerate(pieces):
            if not number:
                revision = self.engine.seed_part(model, 0, part, color=colour, owner='alice')['revision']
                continue
            found = manual_build.placements(self.engine, model, revision, part, colour, position, owner='alice')
            chosen = next(c for c in found['candidates']
                          if tuple(c['position']) == position and c['rotation'][0] == UPRIGHT)
            revision = self.engine.add_part(model, revision, chosen['id'], owner='alice')['revision']
        return model

    def pieces(self, model):
        return [(p['part_id'], p['color'], tuple(round(v) for v in p['position_ldu']))
                for p in self.engine.inspect_model(model, owner='alice')['pieces']]

    def revision(self, model):
        return self.engine.inspect_model(model, owner='alice')['revision']

    # The page.

    def open(self, model, width=1200, height=800):
        page = self.browser.new_page(viewport={'width': width, 'height': height})
        self.addCleanup(page.close)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        self.addCleanup(lambda: self.assertEqual(errors, []))

        def serve(route):
            request = route.request
            headers = {k: v for k, v in request.headers.items() if k in ('content-type', 'origin')}
            answer = self.http.request(request.method, request.url.removeprefix(ORIGIN),
                                       content=request.post_data_buffer, headers=headers)
            route.fulfill(status=answer.status_code, body=answer.content, headers=dict(answer.headers))

        page.route('**/*', serve)
        page.goto(f'{ORIGIN}/models/{model}/build')
        page.wait_for_selector('#build-canvas[data-ready]', timeout=120_000)
        self.page = page
        return page

    def idle(self):
        self.page.wait_for_selector('#builder:not([data-busy])', timeout=60_000)

    def button(self, name):
        return self.page.get_by_role('button', name=name, exact=True)

    def press(self, name):
        self.button(name).click()
        self.idle()

    def view(self, name):
        self.page.locator('#view-menu summary').click()
        self.press(name)

    def point(self, below=0.0, right=0.0):
        """A point in the view, in fractions of half its height and width from the middle."""
        box = self.page.locator('#build-canvas').bounding_box()
        return (box['x'] + box['width'] * (1 + right) / 2, box['y'] + box['height'] * (1 + below) / 2)

    def click_view(self, below=0.0, right=0.0):
        self.page.mouse.click(*self.point(below, right))
        self.idle()

    def select_part(self, part):
        self.page.locator(f'#part-list button[data-part="{part}"]').click()
        self.idle()

    def find(self, part):
        self.page.get_by_role('textbox', name='Del').fill(part)
        # The list searches by itself once the typing pauses.
        self.expect(self.page.locator(f'#part-list button[data-part="{part}"]')).to_be_visible()
        self.idle()

    def status(self, text):
        self.expect(self.page.locator('#build-status')).to_contain_text(text)

    # Building.

    def click_part(self, page, part_id):
        """Mark a mounted part by trying points round the middle of the view."""
        for below in (0, -0.05, 0.05, -0.1, 0.1, -0.2, 0.2):
            for right in (0, -0.05, 0.05, -0.1, 0.1, -0.2, 0.2):
                page.mouse.click(*self.point(below, right))
                self.idle()
                if f'Vald del: {part_id}' in page.locator('#edited').inner_text():
                    return
        self.fail(f'{part_id} was not found in the view')

    def test_a_joint_is_aimed_at_another_and_the_axle_fitted(self):
        model = self.engine.create_model(owner='alice')['model_id']
        self.engine.seed_part(model, 0, '3705', color=0, owner='alice')
        along, back = [0, 0, -1, 0, 1, 0, 1, 0, 0], [0, 0, 1, 0, 1, 0, -1, 0, 0]
        step = self.engine.build_step(model, 1, [
            {'ref': 'a', 'part_id': '61903', 'color': 4, 'position_ldu': [50, 0, 0],
             'rotation_ldraw': along, 'loose': True},
            {'ref': 'b', 'part_id': '61903', 'color': 1, 'position_ldu': [150, 20, 0],
             'rotation_ldraw': back, 'loose': True},
            {'ref': 'out', 'part_id': '3705', 'color': 0, 'position_ldu': [200, 20, 0], 'loose': True}],
            dry_run=False, owner='alice')
        self.assertTrue(step['valid'], step)
        page = self.open(model)
        ids = [p['instance_id'] for p in self.engine.inspect_model(model, owner='alice')['pieces']]
        canvas = page.locator('#build-canvas')

        def mark(instance):
            for right in [v / 40 for v in range(-18, 19)]:
                for below in (0, 0.03, -0.03, 0.08, -0.08):
                    page.mouse.click(*self.point(below, right))
                    self.idle()
                    if canvas.get_attribute('data-marked') == instance:
                        return
            self.fail('not found')

        mark(ids[1])
        self.press('Rikta mot…')
        for below, right in ((b, v / 40) for b in (0.02, -0.02, 0.06, -0.06) for v in range(-18, 19)):
            if self.button('Rikta mot…').get_attribute('aria-pressed') != 'true':
                self.press('Rikta mot…')
            page.mouse.click(*self.point(below, right))
            self.idle()
            if canvas.get_attribute('data-bend') not in ('0,0', None, ''):
                break
        self.expect(canvas).to_have_attribute('data-marked', ids[1])
        self.press('Sätt dit axel 4 (3705)')
        pieces = self.engine.inspect_model(model, owner='alice')['pieces']
        self.assertEqual(len(pieces), 5)
        self.assertTrue({ids[1], ids[2]} <= set(pieces[-1]['contacts']), pieces[-1])
        page.screenshot(path=os.environ.get('LEGO_SHOT', os.devnull), type='png')

    def test_a_marked_gear_says_whether_it_engages(self):
        model = self.model(('3647', 7, (0, 0, 0)))
        page = self.open(model)
        self.click_part(page, '3647')
        self.expect(page.locator('#edited')).to_contain_text('inget ingrepp')
        self.assertTrue(self.engine.build_step(model, 1, [
            {'ref': 'b', 'part_id': '3647', 'color': 7, 'position_ldu': [20, 0, 0], 'loose': True}],
            dry_run=False, owner='alice')['valid'])
        page.reload()
        page.wait_for_selector('#build-canvas[data-ready]', timeout=120_000)
        self.click_part(page, '3647')
        self.expect(page.locator('#edited')).to_contain_text('i ingrepp med 3647')
        page.screenshot(path=os.environ.get('LEGO_SHOT', os.devnull), type='png')

    def test_the_drive_train_of_a_marked_gear_is_shown(self):
        model = self.model(('3647', 7, (0, 0, 0)))
        self.assertTrue(self.engine.build_step(model, 1, [
            {'ref': 'b', 'part_id': '3647', 'color': 7, 'position_ldu': [20, 0, 0], 'loose': True},
            {'ref': 'brick', 'part_id': '3001', 'color': 4, 'position_ldu': [0, 40, 0], 'loose': True}],
            dry_run=False, owner='alice')['valid'])
        page = self.open(model)
        canvas = page.locator('#build-canvas')
        self.click_part(page, '3647')
        self.press('Visa drivkedja')
        self.expect(canvas).to_have_attribute('data-chain', '2')
        self.expect(page.locator('#drive-note')).to_have_text('Drivkedja: 2 kugghjul')
        page.screenshot(path=os.environ.get('LEGO_SHOT', os.devnull), type='png')
        self.press('Visa drivkedja')
        self.expect(canvas).to_have_attribute('data-chain', '')
        self.expect(page.locator('#drive-note')).to_be_hidden()

    def test_the_only_part_of_a_model_can_be_turned_and_tipped(self):
        model = self.model(('3001', 4, (0, 0, 0)))
        page = self.open(model)
        self.click_part(page, '3001')
        self.press('Vrid höger')
        self.press('Tippa ner')
        self.press('✓ Montera')
        turned = self.engine.inspect_model(model, owner='alice')['pieces'][0]['rotation_ldraw']
        self.assertNotIn(1, (turned[0], turned[4], turned[8]), turned)

    def test_the_whole_model_is_turned_from_the_view_menu(self):
        model = self.model(('3001', 4, (0, 0, 0)), ('3001', 1, (0, -24, 0)))
        page = self.open(model)
        page.locator('#view-menu summary').click()
        page.screenshot(path=os.environ.get('LEGO_SHOT', os.devnull), type='png')
        self.press('⟳ Höger')
        self.status('Hela modellen är vriden.')
        pieces = self.engine.inspect_model(model, owner='alice')['pieces']
        self.assertEqual([p['quarter_turns'] % 2 for p in pieces], [1, 1], pieces)

    def test_a_shock_absorber_is_pushed_together_and_extended(self):
        model = self.model(('76537', 7, (0, 0, 0)))
        page = self.open(model)
        canvas = page.locator('#build-canvas')
        self.click_part(page, '76537')
        self.expect(canvas).to_have_attribute('data-compression', '0')
        self.expect(self.button('Fäll ut')).to_be_disabled()
        self.press('Tryck ihop')
        self.press('Tryck ihop')
        self.expect(canvas).to_have_attribute('data-compression', '10')
        page.screenshot(path=os.environ.get('LEGO_SHOT', os.devnull), type='png')
        self.press('Fäll ut')
        self.expect(canvas).to_have_attribute('data-compression', '5')
        self.assertEqual(self.engine.inspect_model(model, owner='alice')['pieces'][0]['compression_ldu'], 5)

    def test_a_universal_joint_is_bent_and_straightened(self):
        model = self.model(('61903', 7, (0, 0, 0)))
        page = self.open(model)
        canvas = page.locator('#build-canvas')
        self.click_part(page, '61903')
        self.press('Vinkla')
        self.press('Led 1 +')
        self.press('Led 2 −')
        self.expect(canvas).to_have_attribute('data-bend', '15,-15')
        page.screenshot(path=os.environ.get('LEGO_SHOT2', os.devnull), type='png')
        self.press('Rakt')
        self.expect(canvas).to_have_attribute('data-bend', '0,0')
        self.press('Vinkla')
        self.expect(page.locator('#bend-bar')).to_be_hidden()

    def test_a_part_is_placed_loose_on_a_tile_and_stepped(self):
        model = self.model(('6636', 7, (0, 0, 0)))
        page = self.open(model)
        canvas = page.locator('#build-canvas')
        page.locator('#part-list button', has_text='3004').first.click()
        self.idle()
        self.press('Placera löst')
        page.mouse.click(*self.point())
        self.idle()
        self.expect(canvas).to_have_attribute('data-ghost', re.compile('^loose:'))
        start = [int(v) for v in canvas.get_attribute('data-position').split(',')]
        self.assertEqual(start[1], -24)  # resting on the tile
        page.keyboard.press('ArrowRight')
        self.idle()
        stepped = [int(v) for v in canvas.get_attribute('data-position').split(',')]
        self.assertEqual(abs(stepped[0] - start[0]) + abs(stepped[2] - start[2]), 10)
        page.keyboard.press('PageUp')
        self.idle()
        page.keyboard.press('r')
        self.idle()
        self.press('✓ Montera')
        saved = self.engine.inspect_model(model, owner='alice')['pieces'][1]
        self.assertTrue(saved['loose'])
        self.assertEqual(round(saved['position_ldu'][1]), -32)
        # Mounted, it is still moved freely: marked, stepped up and saved.
        for below, right in ((b, r) for b in (0, -0.05, 0.05, -0.1, 0.1) for r in (0, -0.1, 0.1, -0.2, 0.2)):
            page.mouse.click(*self.point(below, right))
            self.idle()
            if '(lös)' in page.locator('#edited').inner_text():
                break
        self.assertIn('(lös)', page.locator('#edited').inner_text())
        page.screenshot(path=os.environ.get('LEGO_SHOT', os.devnull), type='png')
        page.keyboard.press('PageUp')
        self.idle()
        self.press('✓ Montera')
        moved = self.engine.inspect_model(model, owner='alice')['pieces'][1]
        self.assertEqual(round(moved['position_ldu'][1]), -40)

    def test_a_part_is_declared_sliding_and_slid(self):
        model = self.engine.create_model(owner='alice')['model_id']
        self.engine.seed_part(model, 0, '6636', color=7, owner='alice')
        step = self.engine.build_step(model, 1, [
            {'ref': 'door', 'part_id': '3004', 'color': 4, 'position_ldu': [-30, -24, 0], 'loose': True}],
            dry_run=False, owner='alice')
        self.assertTrue(step['valid'], step)
        page = self.open(model)
        canvas = page.locator('#build-canvas')
        for below in (0.0, -0.05, 0.05, -0.1, 0.1):
            for right in (0.0, -0.15, -0.25, -0.1):
                page.mouse.click(*self.point(below, right))
                self.idle()
                piece = page.locator('#edited').inner_text()
                if '3004' in piece:
                    break
            if '3004' in piece:
                break
        self.assertIn('3004', piece)
        self.press('Skjut')
        self.expect(page.locator('#slide-bar')).to_be_visible()
        self.press('Spara')
        self.expect(canvas).to_have_attribute('data-slider', '0')
        self.press('Skjut +')
        self.expect(canvas).to_have_attribute('data-slider', '5')
        page.keyboard.press(',')
        self.idle()
        self.expect(canvas).to_have_attribute('data-slider', '0')
        self.press('Ta bort glidning')
        self.expect(canvas).to_have_attribute('data-slider', '')
        self.press('Skjut')
        self.expect(page.locator('#slide-bar')).to_be_hidden()
        self.press('Står still')
        self.expect(self.button('Står still')).to_have_attribute('aria-pressed', 'true')

    def test_first_part_proposal_cancel_mount_and_undo(self):
        model = self.model()
        self.open(model)
        self.find('3001')
        self.select_part('3001')
        self.press('Montera första delen')
        self.assertEqual(len(self.pieces(model)), 1)
        self.select_part('3001')  # Mounting puts the part back.
        self.view('Uppifrån')
        self.click_view()
        self.expect(self.button('✓ Montera')).to_be_enabled()
        self.press('✕ Avbryt')
        self.expect(self.button('✓ Montera')).to_be_hidden()  # Nothing is left to mount.
        self.assertEqual(self.revision(model), 1)
        self.select_part('3001')
        self.click_view()
        self.press('✓ Montera')
        self.assertEqual(len(self.pieces(model)), 2)
        self.press('Ångra senaste')
        self.assertEqual(len(self.pieces(model)), 1)

    def test_mounting_returns_to_changing_with_nothing_chosen(self):
        model = self.model(('3001', 4, None))
        page = self.open(model)
        remove = self.button('Ta bort')
        self.expect(remove).to_be_visible()
        self.find('3001')
        self.select_part('3001')
        self.expect(remove).to_be_hidden()  # Building hides the tools for mounted parts.
        self.expect(page.locator('#edited')).to_contain_text('3001')  # Shown as a marked part is.
        self.view('Uppifrån')
        self.click_view()
        self.press('✓ Montera')
        self.assertEqual(len(self.pieces(model)), 2)
        self.expect(remove).to_be_visible()
        self.expect(remove).to_be_disabled()
        self.expect(page.locator('#edited')).to_be_hidden()
        self.expect(page.locator('#part-list button[aria-pressed="true"]')).to_have_count(0)
        self.click_view()  # The same click now marks what was mounted.
        self.expect(remove).to_be_enabled()
        self.press('Höger')
        self.press('✓ Montera')
        self.expect(remove).to_be_disabled()
        self.assertEqual(page.locator('#build-canvas').get_attribute('data-marked'), '')

    def test_one_cancel_lets_go_of_a_new_and_a_mounted_part(self):
        model = self.model(('3001', 4, None))
        page = self.open(model)
        self.find('3001')
        self.select_part('3001')
        self.view('Uppifrån')
        self.click_view()
        self.press('✕ Avbryt')
        self.expect(page.locator('#edited')).to_be_hidden()
        self.expect(self.button('✕ Avbryt')).to_be_hidden()
        self.click_view()  # Marks the mounted part.
        self.press('Höger')
        self.press('✕ Avbryt')
        self.expect(page.locator('#edited')).to_be_hidden()
        self.expect(self.button('✕ Avbryt')).to_be_hidden()
        self.assertEqual(self.revision(model), 1)

    def test_choosing_a_part_saves_the_pending_change(self):
        model = self.model(('3001', 4, None), ('3001', 1, (0, -24, 0)))
        self.mark_top_part(model)
        self.press('Höger')
        self.find('3024')
        self.select_part('3024')
        self.assertIn(('3001', 1, (20, -24, 0)), self.pieces(model))

    def test_leaving_the_page_mounts_the_proposal(self):
        model = self.model(('3001', 4, None))
        self.open(model)
        self.find('3001')
        self.select_part('3001')
        self.view('Uppifrån')
        self.click_view()
        self.assertEqual(len(self.pieces(model)), 1)
        self.page.get_by_role('link', name='← Modellen').click()
        self.page.wait_for_url(f'{ORIGIN}/models/{model}')
        self.assertEqual(len(self.pieces(model)), 2)

    # Changing a mounted part.

    def mark_top_part(self, model):
        self.open(model)
        self.view('Uppifrån')
        self.click_view()
        self.expect(self.button('Ta bort')).to_be_enabled()

    def test_a_move_is_saved_only_when_mounted(self):
        model = self.model(('3001', 4, None), ('3001', 1, (0, -24, 0)))
        before = self.pieces(model)
        self.mark_top_part(model)
        self.press('Höger')
        self.press('✕ Avbryt')
        self.assertEqual(self.pieces(model), before)
        self.click_view()
        self.press('Höger')
        self.assertEqual(self.pieces(model), before)
        self.press('✓ Montera')
        self.assertIn(('3001', 1, (20, -24, 0)), self.pieces(model))

    def test_turn_colour_and_removal(self):
        model = self.model(('3001', 4, None), ('3001', 1, (0, -24, 0)))
        self.mark_top_part(model)
        self.page.get_by_role('combobox', name='Delens färg').select_option('14')
        self.idle()
        self.press('Vrid höger')
        self.press('✓ Montera')
        top = self.engine.inspect_model(model, owner='alice')['pieces'][-1]
        self.assertEqual(top['color'], 14)
        self.assertNotEqual(round(top['rotation_ldraw'][0]), UPRIGHT)
        self.click_view()
        self.press('Ta bort')
        self.assertEqual(len(self.pieces(model)), 1)

    def test_dragging_the_marked_part(self):
        model = self.model(('3001', 4, None), ('3001', 1, (0, -24, 0)))
        before = self.pieces(model)
        self.mark_top_part(model)
        self.page.mouse.move(*self.point())
        self.page.mouse.down()
        self.page.mouse.move(*self.point(right=0.25), steps=8)
        self.page.mouse.up()
        self.expect(self.button('✓ Montera')).to_be_enabled()
        self.idle()
        self.assertEqual(self.pieces(model), before)
        self.press('✓ Montera')
        moved = self.pieces(model)[-1][2]
        self.assertGreater(moved[0], 0)

    def test_parts_hanging_on_the_moved_one_follow_unless_told_otherwise(self):
        model = self.model(('3001', 4, None), ('3001', 1, (0, -24, 0)), ('3001', 14, (0, -48, 0)))
        self.open(model)
        self.view('Framifrån')
        self.click_view(below=0.02)  # The middle brick of the three.
        self.expect(self.page.locator('#edited')).to_contain_text('3001')
        self.status('följer med')
        self.press('Höger')
        self.press('✓ Montera')
        self.assertEqual([p[2][0] for p in self.pieces(model)], [0, 20, 20])
        self.click_view(below=0.02, right=0.05)  # Mounting unmarked it.
        self.page.get_by_label('Flytta bara den här delen').check()
        self.idle()
        self.press('Höger')
        self.press('✓ Montera')
        self.assertEqual([p[2][0] for p in self.pieces(model)], [0, 40, 20])

    # Other ways to work.

    def test_keyboard_moves_mounts_undoes_and_cancels(self):
        model = self.model(('3001', 4, None))
        self.open(model)
        self.find('3001')
        self.select_part('3001')
        self.view('Uppifrån')
        self.click_view()
        canvas = self.page.locator('#build-canvas')
        proposed = canvas.get_attribute('data-position')

        def key(name):
            self.page.keyboard.press(name)
            self.idle()

        key('ArrowRight')
        self.assertNotEqual(canvas.get_attribute('data-position'), proposed)
        key('Enter')
        self.assertEqual(len(self.pieces(model)), 2)
        key('Control+z')
        self.assertEqual(len(self.pieces(model)), 1)
        self.select_part('3001')
        key('Escape')
        self.expect(self.button('Ta bort')).to_be_visible()

    def test_arrow_keys_move_the_marked_part(self):
        model = self.model(('3001', 4, None), ('3001', 1, (0, -24, 0)))
        self.mark_top_part(model)
        canvas = self.page.locator('#build-canvas')

        def key(name):
            self.page.keyboard.press(name)
            self.idle()

        key('Shift+ArrowRight')  # With Shift the view turns instead.
        self.assertIsNone(canvas.get_attribute('data-pending'))
        self.view('Uppifrån')
        key('ArrowRight')
        self.assertEqual(canvas.get_attribute('data-pending'), '20,-24,0')
        key('Enter')
        self.assertIn(('3001', 1, (20, -24, 0)), self.pieces(model))

    def test_eyedropper_picks_part_and_colour(self):
        model = self.model(('3001', 4, None), ('3001', 1, (0, -24, 0)))
        self.open(model)
        self.view('Uppifrån')
        self.press('Pipett')
        self.click_view()
        self.expect(self.page.locator('#edited')).to_contain_text('3001')
        self.expect(self.page.locator('#colour')).to_have_value('1')
        self.assertEqual(len(self.pieces(model)), 2)

    def test_turning_a_joint(self):
        model = self.model(('3005', 4, None), ('3024', 1, (0, -8, 0)))
        self.mark_top_part(model)
        before = self.engine.inspect_model(model, owner='alice')['pieces'][-1]['rotation_ldraw']
        self.press('Vrid led')
        self.press('↻ +22,5°')
        after = self.engine.inspect_model(model, owner='alice')['pieces'][-1]['rotation_ldraw']
        self.assertNotEqual(after, before)

    def test_a_new_colour_keeps_the_proposal_and_leaving_mounts_it(self):
        model = self.model(('3001', 4, None))
        page = self.open(model)
        self.find('3001')
        self.select_part('3001')
        self.view('Uppifrån')
        self.click_view()
        canvas = page.locator('#build-canvas')
        proposed = canvas.get_attribute('data-position')
        page.locator('#colour').select_option('14')
        self.idle()
        self.assertEqual(canvas.get_attribute('data-position'), proposed)
        page.get_by_role('link', name='← Modellen').click()
        page.wait_for_url(f'{ORIGIN}/models/{model}')
        self.assertEqual([colour for _, colour, _ in self.pieces(model)], [4, 14])

    def test_choosing_a_category_fills_the_list(self):
        page = self.open(self.model(('3001', 4, None)))
        listed = page.locator('#part-list button')
        page.locator('#part-category').select_option('Plate')
        self.idle()
        self.expect(listed.first).to_contain_text('Plate')
        before = listed.count()
        page.get_by_role('button', name='Visa fler').click()
        self.idle()
        self.assertGreater(listed.count(), before)

    # The page around the view.

    def test_stock_limits_the_list_and_the_colours(self):
        model = self.model(('3001', 4, None), stock={'3001': 2, '3024': 1})
        self.open(model)
        self.expect(self.page.locator('#part-list button[data-part="3001"]')).to_contain_text('1 kvar')
        self.expect(self.page.locator('#part-list button')).to_have_count(2)

    def test_the_tools_are_within_reach_on_a_phone(self):
        model = self.model(('3001', 4, None), ('3001', 1, (0, -24, 0)))
        self.open(model, width=390, height=740)
        self.view('Uppifrån')
        self.click_view()
        self.press('Höger')  # A change to save brings out Montera and Avbryt.
        for name in ('Pipett', 'Ångra senaste', '✓ Montera', '✕ Avbryt',
                     'Vänster', 'Höger', 'Upp', 'Ner', 'Vrid höger', 'Ta bort'):
            self.expect(self.button(name)).to_be_in_viewport(ratio=1)
        self.page.locator('#view-menu summary').click()
        self.press('Underifrån')
        self.expect(self.page.locator('#view-menu')).not_to_have_attribute('open', '')


if __name__ == '__main__':
    unittest.main()
