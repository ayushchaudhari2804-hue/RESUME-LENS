"""Optional Chromium end-to-end tests with isolated local test data.

    python -m pip install playwright
    python -m playwright install chromium
    python tests/browser_roadmap.py

Supports the same optional RESUMELENS_CHROMIUM_CONFIG and
RESUMELENS_TEST_OUTPUT environment variables as browser_builder.py.
"""
import json
import os
import secrets
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
scratch = tempfile.TemporaryDirectory()
os.environ['SECRET_KEY'] = secrets.token_hex(32)
os.environ['DATABASE_URL'] = 'sqlite:///' + (Path(scratch.name) / 'roadmap-browser.db').as_posix()
os.environ.pop('APP_ENV', None)
os.environ.pop('TRUST_PROXY_HOPS', None)
os.environ.pop('OPENAI_API_KEY', None)
os.environ.pop('OPENAI_MODEL', None)
from app import app
from accounts import db, SkillRoadmap


class RoadmapBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with app.app_context():
            db.create_all()
        cls.server = make_server('127.0.0.1', 0, app, threaded=True)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.server.server_port}'
        cls.playwright = sync_playwright().start()
        options = {'headless': True}
        if os.environ.get('RESUMELENS_CHROMIUM_CONFIG'):
            config = json.loads(Path(os.environ['RESUMELENS_CHROMIUM_CONFIG']).read_text())
            options.update(executable_path=config['executable'], args=config.get('args', []))
        cls.browser = cls.playwright.chromium.launch(**options)
        cls.page = cls.browser.new_page(viewport={'width': 1440, 'height': 1000})
        cls.errors = []
        cls.page.on('pageerror', lambda error: cls.errors.append(str(error)))
        cls.addClassCleanup(cls.cleanup)

    @classmethod
    def cleanup(cls):
        cls.browser.close()
        cls.playwright.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        with app.app_context():
            db.session.remove()
            db.engine.dispose()
        scratch.cleanup()

    def setUp(self):
        self.page.context.clear_cookies()
        self.page.set_viewport_size({'width':1440, 'height':1000})
        self.errors.clear()

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def snapshot(self, name):
        output = os.environ.get('RESUMELENS_TEST_OUTPUT')
        if output:
            folder = Path(output); folder.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(folder/name), full_page=True)

    def check_width(self):
        for width in (1440,768,390,320):
            self.page.set_viewport_size({'width':width,'height':900})
            self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'),
                            f'Horizontal overflow at {width}px on {self.page.url}')
            if width in (1440,390):
                self.snapshot(f'{self._testMethodName}-{width}.png')
        self.page.set_viewport_size({'width':1440,'height':1000})

    def generate_from_sample(self):
        self.page.goto(self.base+'/')
        self.page.locator('button[name=sample]').click()
        self.page.get_by_role('button',name='Generate learning roadmap').click()
        expect(self.page.locator('input[value=Docker]')).to_be_checked()
        expect(self.page.locator('input[value=JavaScript]')).to_be_checked()
        self.page.locator('#title').fill('Web developer study plan')
        self.page.locator('#hours').fill('6')
        self.page.locator('#weeks').select_option('4')
        self.page.locator('#generate-roadmap').click()
        expect(self.page.get_by_role('heading',name='Weekly learning plan')).to_be_visible()
        expect(self.page.locator('#progress-percent')).to_have_text('0%')

    def test_guest_from_sample_and_progress(self):
        with app.app_context():
            previous = db.session.scalar(db.select(db.func.count(SkillRoadmap.id)))
        self.generate_from_sample()
        self.page.locator('#m1').check()
        expect(self.page.locator('#progress-percent')).to_have_text('17%')
        expect(self.page.locator('#save-status')).to_contain_text('page only')
        self.check_width()
        with app.app_context():
            self.assertEqual(db.session.scalar(db.select(db.func.count(SkillRoadmap.id))), previous)

    def test_saved_progress_refresh_dashboard_and_delete(self):
        self.page.goto(self.base+'/signup')
        self.page.locator('#name').fill('Roadmap Tester')
        self.page.locator('#email').fill('roadmap-tester@example.com')
        self.page.locator('#password').fill('test-password-12345')
        self.page.locator('#confirm').fill('test-password-12345')
        self.page.locator('button[type=submit]').click()
        self.page.wait_for_url('**/dashboard')
        self.generate_from_sample()
        url = self.page.url
        self.page.locator('#m1').check()
        self.page.locator('#m2').check()
        expect(self.page.locator('#save-status')).to_have_text('Progress saved.')
        expect(self.page.locator('#progress-percent')).to_have_text('33%')
        self.page.reload()
        expect(self.page.locator('#m1')).to_be_checked()
        expect(self.page.locator('#m2')).to_be_checked()
        self.check_width()
        self.page.get_by_role('link',name='Dashboard',exact=True).click()
        expect(self.page.locator('.saved-roadmap-card')).to_contain_text('33%')
        self.page.get_by_role('link',name='View all',exact=True).click()
        expect(self.page.locator('.saved-roadmap-card')).to_contain_text('Web developer study plan')
        self.page.once('dialog',lambda d:d.dismiss())
        self.page.get_by_role('button',name='Delete roadmap Web developer study plan').click()
        expect(self.page.locator('.saved-roadmap-card')).to_have_count(1)
        self.page.once('dialog',lambda d:d.accept())
        self.page.get_by_role('button',name='Delete roadmap Web developer study plan').click()
        expect(self.page.get_by_text('No saved roadmaps yet')).to_be_visible()
        self.assertEqual(self.page.goto(url).status,404)

    def test_standalone_preferences_and_responsive_selection(self):
        self.page.goto(self.base+'/roadmaps/new')
        expect(self.page.locator('#generate-roadmap')).to_be_disabled()
        self.page.locator('input[value="Python"]').check()
        self.page.locator('input[value="Docker"]').check()
        expect(self.page.locator('#selection-count')).to_have_text('2 selected')
        self.check_width()
        self.page.locator('#clear-skills').click()
        expect(self.page.locator('#selection-count')).to_have_text('0 selected')
        expect(self.page.locator('#generate-roadmap')).to_be_disabled()
        self.page.locator('input[value="Python"]').check()
        self.page.locator('input[value="Docker"]').check()
        self.page.locator('#hours').fill('2')
        self.page.locator('#weeks').select_option('2')
        self.page.locator('#generate-roadmap').click()
        expect(self.page.get_by_text('Not fully scheduled in this time budget')).to_be_visible()
        self.assertEqual(self.page.locator('.week-card').count(),2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
