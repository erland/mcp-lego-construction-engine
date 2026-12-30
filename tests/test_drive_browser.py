"""The test drive page in a real browser: choose, drag a part and leave the model as it was."""
import os
import unittest

import test_builder_browser as builder
from test_motion import FIXED, build, car


@unittest.skipUnless(builder.ENABLED, 'Requires LEGO_TEST_BROWSER=1, LDraw and Chromium')
class DriveBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        builder.BuilderBrowserTest.setUpClass.__func__(cls)

    def open_drive(self, model, width=1200, height=900):
        page = self.browser.new_page(viewport={'width': width, 'height': height})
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
        self.tap_until(page, lambda: canvas.get_attribute('data-frames') is not None)
        slider = page.locator('#drive-slider')
        start = canvas.get_attribute('data-value')
        slider.fill(slider.get_attribute('max'))
        self.expect(status).to_contain_text('Stopp')
        self.assertNotEqual(canvas.get_attribute('data-value'), start)
        if os.environ.get('LEGO_TEST_SHOTS'):
            page.screenshot(path=os.environ['LEGO_TEST_SHOTS'] + '/test-drive.png')
        self.assertEqual(engine.inspect_model(model, owner='alice')['revision'], revision)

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
