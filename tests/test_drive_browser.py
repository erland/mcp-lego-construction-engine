"""The test drive page in a real browser: choose, drag a part and leave the model as it was."""
import os
import time
import unittest

import test_builder_browser as builder
from test_motion import FIXED, build, car
from test_transmission import AWAY, CHAIN, SPUR
from test_axle_slide import rows


@unittest.skipUnless(builder.ENABLED, 'Requires LEGO_TEST_BROWSER=1, LDraw and Chromium')
class DriveBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        builder.BuilderBrowserTest.setUpClass.__func__(cls)

    def open_drive(self, model, width=1200, height=900, **device):
        page = self.browser.new_page(viewport={'width': width, 'height': height}, **device)
        self.addCleanup(page.close)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        self.addCleanup(lambda: self.assertEqual(errors, []))

        def serve(route):
            request = route.request
            headers = {k: v for k, v in request.headers.items() if k in ('content-type', 'origin')}
            answer = self.http.request(request.method, request.url.removeprefix(builder.ORIGIN),
                                       content=request.post_data_buffer, headers=headers)
            route.fulfill(status=answer.status_code, body=answer.content, headers=dict(answer.headers))

        page.route('**/*', serve)
        page.goto(f'{builder.ORIGIN}/models/{model}')
        page.get_by_role('link', name='Testkör').click()
        page.wait_for_selector('#drive-canvas[data-ready]', timeout=120_000)
        return page

    def test_a_steering_wheel_is_dragged_and_nothing_is_saved(self):
        engine, model, ids = build(None, car(), self.engine)
        revision = engine.inspect_model(model, owner='alice')['revision']
        page = self.open_drive(model)
        canvas = page.locator('#drive-canvas')
        status = page.locator('#drive-status')
        self.expect(status).to_contain_text('Välj först vad som står still')
        # Choosing what stands still: a click on the model counts it, a second takes it back.
        page.get_by_role('button', name='Välj vad som står still').click()
        self.tap_until(page, lambda: canvas.get_attribute('data-fixed') == '1')
        page.mouse.click(*self.last)
        self.expect(canvas).to_have_attribute('data-fixed', '0')
        page.get_by_role('button', name='Klar').click()

        current = engine.inspect_model(model, owner='alice')['revision']
        revision = engine.set_mechanism(model, current, fixed=[ids[ref] for ref in FIXED], owner='alice')['revision']
        page.reload()
        page.wait_for_selector('#drive-canvas[data-ready][data-fixed="6"]', timeout=120_000)
        # What is being worked out is said over the model, and goes away again.
        page.evaluate("""() => {
          window.said = [];
          const note = document.querySelector('#drive-working');
          new MutationObserver(() => window.said.push(note.textContent)).observe(note, {childList: true});
        }""")
        self.tap_until(page, lambda: canvas.get_attribute('data-frames') is not None)
        self.assertIn('Räknar ut rörelsen…', page.evaluate('window.said'))
        self.expect(page.locator('#test-drive .stage .working')).to_be_hidden()
        start = canvas.get_attribute('data-value')
        page.get_by_role('button', name='Spela').click()
        self.expect(status).to_contain_text('Stopp', timeout=60_000)
        self.assertNotEqual(canvas.get_attribute('data-value'), start)
        if os.environ.get('LEGO_TEST_SHOTS'):
            page.screenshot(path=os.environ['LEGO_TEST_SHOTS'] + '/test-drive.png')
        self.assertEqual(engine.inspect_model(model, owner='alice')['revision'], revision)

    def test_an_overlay_covers_the_page_while_the_next_one_is_on_its_way(self):
        engine, model, ids = build(None, SPUR, self.engine)
        page = self.open_drive(model)
        overlay = page.locator('#page-busy')
        self.expect(overlay).to_be_hidden()
        # The page that is left cannot be asked while it waits, so it notes what it showed.
        page.evaluate("""() => new MutationObserver(() => {
          if (!document.querySelector('#page-busy').hidden) sessionStorage.setItem('covered', '1');
        }).observe(document.querySelector('#page-busy'), {attributes: true})""")

        def slowly(route):
            time.sleep(1.5)
            route.fallback()

        page.route(f'**/models/{model}', slowly)
        page.get_by_role('link', name='← Modellen').click()
        page.wait_for_url(f'**/models/{model}')
        self.assertEqual(page.evaluate("sessionStorage.getItem('covered')"), '1')
        # The model page: its 3D view says that it is loading until the model is drawn.
        page.wait_for_selector('#model-canvas[data-ready]', timeout=120_000)
        self.expect(overlay).to_be_hidden()
        self.expect(page.locator('.viewer .stage .working')).to_be_hidden()
        # A download leaves the page where it is, so nothing covers it.
        page.get_by_role('link', name='Ladda ned MPD').click()
        page.wait_for_timeout(600)
        self.expect(overlay).to_be_hidden()

    def test_gears_are_played_round_past_a_turn_and_back(self):
        engine, model, ids = build(None, SPUR, self.engine)
        current = engine.inspect_model(model, owner='alice')['revision']
        engine.set_mechanism(model, current, fixed=[ids['beam']], owner='alice')
        page = self.open_drive(model)
        canvas = page.locator('#drive-canvas')
        self.tap_until(page, lambda: canvas.get_attribute('data-frames') is not None)
        value = lambda: float(canvas.get_attribute('data-value'))
        page.get_by_role('button', name='⟳ Framåt').click()
        self.assertEqual(value(), 5)
        page.get_by_role('button', name='Spela').click()
        # More than is fetched at first, so the page has carried the movement on.
        self.wait_until(page, lambda: value() > 400)
        page.get_by_role('button', name='Stoppa').click()
        self.expect(page.locator('#drive-value')).to_contain_text('varv')
        reached = value()
        page.get_by_role('button', name='⟲ Bakåt').click()
        self.assertEqual(value(), reached - 5)
        page.get_by_role('button', name='Spela').click()
        self.wait_until(page, lambda: value() < -200)
        page.get_by_role('button', name='Stoppa').click()

    def test_an_axis_is_picked_from_those_drawn_over_the_model(self):
        # Close to the seed, so that the chain fills the view.
        near = [row if row['ref'] == 'seed' else
                {**row, 'position_ldu': [row['position_ldu'][0] - AWAY + 60, *row['position_ldu'][1:]]}
                for row in CHAIN]
        engine, model, ids = build(None, near, self.engine)
        current = engine.inspect_model(model, owner='alice')['revision']
        engine.set_mechanism(model, current, fixed=[ids['seed']], owner='alice')
        page = self.open_drive(model)
        canvas = page.locator('#drive-canvas')
        self.tap_until(page, lambda: canvas.get_attribute('data-choices') == '2')
        self.expect(page.locator('#drive-status')).to_contain_text('flera sätt')
        knob = page.locator('#drive-axes circle').first
        box = knob.bounding_box()
        middle = (box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
        page.mouse.move(*middle)
        self.expect(canvas).not_to_have_attribute('data-preview', '')
        if os.environ.get('LEGO_TEST_SHOTS'):
            page.screenshot(path=os.environ['LEGO_TEST_SHOTS'] + '/drive-axes.png')
        page.mouse.click(*middle)
        page.wait_for_selector('#drive-canvas[data-frames]:not([data-busy])', timeout=60_000)
        self.expect(page.locator('#drive-axes circle')).to_have_count(0)

    def test_a_beam_is_slid_along_its_axle_by_the_arrow(self):
        def moved(row):
            x, y, z = row['position_ldu']
            return {**row, 'position_ldu': [x - AWAY, y, z + 60]}

        near = [row if row['ref'] == 'seed' else moved(row) for row in rows()]
        engine, model, ids = build(None, near, self.engine)
        current = engine.inspect_model(model, owner='alice')['revision']
        current = engine.set_mechanism(model, current, fixed=[ids['seed']], owner='alice')['revision']
        page = self.open_drive(model)
        canvas = page.locator('#drive-canvas')
        arrow = page.locator('#drive-axes polygon').first
        # Click across the view until the beam is hit: only it has an arrow.
        self.tap_until(page, lambda: page.locator('#drive-axes polygon').count() > 0)
        if os.environ.get('LEGO_TEST_SHOTS'):
            page.screenshot(path=os.environ['LEGO_TEST_SHOTS'] + '/drive-slide-choice.png')
        box = arrow.bounding_box()
        page.mouse.click(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
        page.wait_for_selector('#drive-canvas[data-frames]:not([data-busy])', timeout=60_000)
        slider = page.locator('#drive-slider')
        self.expect(slider).to_be_visible()
        slider.fill(slider.get_attribute('max'))
        self.expect(page.locator('#drive-status')).to_contain_text('delen lämnar axeln')
        self.expect(page.locator('#drive-value')).to_contain_text('studs')
        self.assertEqual(engine.inspect_model(model, owner='alice')['revision'], current)

    def test_on_a_phone_the_first_tap_shows_an_axis_and_the_second_picks_it(self):
        near = [row if row['ref'] == 'seed' else
                {**row, 'position_ldu': [row['position_ldu'][0] - AWAY + 60, *row['position_ldu'][1:]]}
                for row in CHAIN]
        engine, model, ids = build(None, near, self.engine)
        current = engine.inspect_model(model, owner='alice')['revision']
        engine.set_mechanism(model, current, fixed=[ids['seed']], owner='alice')
        page = self.open_drive(model, 390, 844, has_touch=True, is_mobile=True)
        canvas = page.locator('#drive-canvas')
        canvas.scroll_into_view_if_needed()
        box = canvas.bounding_box()
        for row, column in ((r, c) for r in (0, -1, 1, -2, 2, -3, 3) for c in (0, -1, 1, -2, 2, -3, 3)):
            page.touchscreen.tap(box['x'] + box['width'] * (.5 + column * .08),
                                 box['y'] + box['height'] * (.5 + row * .08))
            page.wait_for_selector('#test-drive:has(#drive-canvas:not([data-busy]))', timeout=60_000)
            if canvas.get_attribute('data-choices') == '2':
                break
        self.expect(canvas).to_have_attribute('data-choices', '2')
        knob = page.locator('#drive-axes circle').first
        knob.scroll_into_view_if_needed()

        def tap_knob():
            at = knob.bounding_box()
            page.touchscreen.tap(at['x'] + at['width'] / 2, at['y'] + at['height'] / 2)

        tap_knob()
        self.expect(canvas).to_have_attribute('data-preview', '0')
        self.assertIsNone(canvas.get_attribute('data-frames'))
        if os.environ.get('LEGO_TEST_SHOTS'):
            page.screenshot(path=os.environ['LEGO_TEST_SHOTS'] + '/drive-phone.png')
        tap_knob()
        page.wait_for_selector('#drive-canvas[data-frames]:not([data-busy])', timeout=60_000)

    def wait_until(self, page, done):
        for _ in range(600):
            if done():
                return
            page.wait_for_timeout(100)
        self.fail('The movement never got there')

    def tap_until(self, page, done):
        """Click across the view until a part under the pointer does what is waited for."""
        box = page.locator('#drive-canvas').bounding_box()
        for row in (0, -1, 1, -2, 2, -3, 3):
            for column in (0, -1, 1, -2, 2, -3, 3):
                self.last = (box['x'] + box['width'] * (.5 + column * .06),
                             box['y'] + box['height'] * (.5 + row * .08))
                page.mouse.click(*self.last)
                page.wait_for_selector('#test-drive:has(#drive-canvas:not([data-busy]))', timeout=60_000)
                if done():
                    return
        self.fail('No part did what was waited for')


if __name__ == '__main__':
    unittest.main()
