"""Optional browser smoke/integration tests; isolated from all real user data.

Run from the project folder:
    python -m pip install playwright
    python -m playwright install chromium
    python tests/browser_builder.py

For a custom compatible Chromium binary/arguments, set
RESUMELENS_CHROMIUM_CONFIG to a JSON file containing executable and args.
"""
import json
import os
import secrets
import sys
import tempfile
import threading
import unittest
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
scratch = tempfile.TemporaryDirectory()
os.environ['SECRET_KEY'] = secrets.token_hex(32)
os.environ['DATABASE_URL'] = 'sqlite:///' + (Path(scratch.name) / 'browser.db').as_posix()
os.environ.pop('APP_ENV', None)
os.environ.pop('TRUST_PROXY_HOPS', None)

from app import app
from accounts import db

TEMPLATES = {
    'professional': 'Professional', 'modern': 'Modern',
    'minimal': 'Minimal', 'ats': 'ATS-friendly',
}
FIELDS = {
    'name': 'Alex Morgan',
    'email': 'alex@example.com',
    'education': 'B.Tech Computer Science\nExample University',
    'skills': 'Python, SQL, Flask, Git',
    'projects': 'Campus Planner\nBuilt a scheduling tool <strong>literally</strong>.',
    'experience': 'Software Intern\nImproved report generation.',
}


class BuilderBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with app.app_context():
            db.create_all()
        cls.server = make_server('127.0.0.1', 0, app, threaded=True)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f'http://127.0.0.1:{cls.server.server_port}'
        cls.playwright = sync_playwright().start()
        launch_options = {'headless': True}
        config_path = os.environ.get('RESUMELENS_CHROMIUM_CONFIG')
        if config_path:
            config = json.loads(Path(config_path).read_text())
            launch_options.update(executable_path=config['executable'], args=config.get('args', []))
        cls.browser = cls.playwright.chromium.launch(**launch_options)
        cls.page = cls.browser.new_page(viewport={'width': 1440, 'height': 1000})
        cls.page_errors = []
        cls.page.on('pageerror', lambda error: cls.page_errors.append(str(error)))
        cls.addClassCleanup(cls.cleanup_resources)

    @classmethod
    def cleanup_resources(cls):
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
        self.page_errors.clear()
        self.page.set_viewport_size({'width': 1440, 'height': 1000})
        response = self.page.goto(self.base_url + '/builder')
        self.assertEqual(response.status, 200)
        self.assertTrue(self.page.locator('input[value="professional"]').is_checked())

    def tearDown(self):
        self.assertEqual(self.page_errors, [])

    def fill(self, values=FIELDS):
        for field, value in values.items():
            self.page.locator('#' + field).fill(value)

    def choose(self, key):
        self.page.locator(f'input[name="resume-template"][value="{key}"]').check()
        self.assertEqual(self.page.locator('#resume-preview').get_attribute('data-template'), key)
        self.assertEqual(self.page.locator('#active-template').inner_text(), TEMPLATES[key])

    def pdf(self):
        # Use Chromium's normal print path without any screen-media override.
        return self.page.pdf(
            print_background=True, prefer_css_page_size=True, display_header_footer=False
        )

    def check_a4(self, reader):
        for page in reader.pages:
            self.assertAlmostEqual(float(page.mediabox.width), 595.28, delta=1.5)
            self.assertAlmostEqual(float(page.mediabox.height), 841.89, delta=1.5)

    def snapshot(self, filename, *, pdf=None):
        output = os.environ.get('RESUMELENS_TEST_OUTPUT')
        if output:
            path = Path(output)
            path.mkdir(parents=True, exist_ok=True)
            if pdf is None:
                self.page.screenshot(path=str(path / filename), full_page=True)
            else:
                (path / filename).write_bytes(pdf)

    def test_template_switching_live_data_and_distinct_layouts(self):
        self.assertEqual(self.page.locator('.template-card').count(), 4)
        self.fill()
        initial_url = self.page.url
        before = self.page.locator('#name').element_handle()
        styles = {}
        for key in TEMPLATES:
            with self.subTest(template=key):
                self.choose(key)
                self.assertEqual(self.page.url, initial_url)
                self.assertTrue(before.evaluate('(node) => node === document.getElementById("name")'))
                for field, value in FIELDS.items():
                    self.assertEqual(self.page.locator('#' + field).input_value(), value)
                    self.assertEqual(self.page.locator(f'[data-preview="{field}"]').text_content(), value)
                self.assertEqual(self.page.locator('[data-preview="projects"] strong').count(), 0)
                styles[key] = self.page.locator('#resume-preview').evaluate('''el => ({
                    family: getComputedStyle(el).fontFamily,
                    color: getComputedStyle(el.querySelector('h3')).color,
                    heading: getComputedStyle(el.querySelector('h3')).textTransform,
                    layout: getComputedStyle(el.querySelector('.resume-body')).display,
                    columns: getComputedStyle(el.querySelector('.resume-body')).gridTemplateColumns
                })''')
        self.assertEqual(styles['modern']['layout'], 'grid')
        self.assertEqual(len(styles['modern']['columns'].split()), 2)
        self.assertEqual(styles['ats']['layout'], 'block')
        self.assertEqual(styles['ats']['heading'], 'uppercase')
        self.assertIn('Georgia', styles['minimal']['family'])
        self.assertNotEqual(styles['professional']['color'], styles['modern']['color'])
        self.page.locator('#name').fill('New Name')
        self.assertEqual(self.page.locator('[data-preview="name"]').inner_text(), 'New Name')
        self.choose('professional')
        self.assertEqual(self.page.locator('[data-preview="name"]').inner_text(), 'New Name')

    def test_empty_sections_and_one_column(self):
        self.choose('modern')
        self.assertTrue(self.page.locator('.preview-placeholder').is_visible())
        self.assertTrue(self.page.locator('.resume-side').is_hidden())
        self.assertTrue(self.page.locator('.resume-main').is_hidden())
        self.page.locator('#skills').fill('Python')
        self.assertTrue(self.page.locator('.resume-side').is_visible())
        self.assertTrue(self.page.locator('.resume-main').is_hidden())
        self.assertFalse(self.page.locator('#resume-preview').evaluate('el => el.classList.contains("has-both-columns")'))
        self.page.locator('#experience').fill('Intern')
        self.assertTrue(self.page.locator('#resume-preview').evaluate('el => el.classList.contains("has-both-columns")'))
        self.page.locator('#skills').fill('')
        self.assertTrue(self.page.locator('[data-section="skills"]').is_hidden())
        self.assertTrue(self.page.locator('.resume-side').is_hidden())
        self.page.locator('#experience').fill('')
        self.assertTrue(self.page.locator('.preview-placeholder').is_visible())

    def test_keyboard_navigation_responsiveness_and_print_button(self):
        self.fill()
        self.page.locator('input[value="professional"]').focus()
        self.page.keyboard.press('ArrowRight')
        self.assertTrue(self.page.locator('input[value="modern"]').is_checked())
        self.assertEqual(self.page.locator('#active-template').inner_text(), 'Modern')
        for width in (1440, 768, 390, 320):
            self.page.set_viewport_size({'width': width, 'height': 900})
            for key in TEMPLATES:
                self.choose(key)
                self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'),
                                f'Page overflow at {width}px with {key}')
                self.assertTrue(self.page.locator('#resume-preview').evaluate(
                    'el => el.scrollWidth <= el.clientWidth + 1'))
            self.choose('modern')
            if width in (1440, 390):
                self.snapshot(f'builder-{width}.png')
        self.page.evaluate('window.print = () => { window.printCalled = true; }')
        self.page.locator('#print-resume').click()
        self.assertTrue(self.page.evaluate('window.printCalled === true'))

    def test_all_templates_export_selectable_a4_pdf(self):
        self.fill()
        for key in TEMPLATES:
            with self.subTest(template=key):
                self.choose(key)
                pdf = self.pdf()
                self.snapshot(f'{key}.pdf', pdf=pdf)
                reader = PdfReader(BytesIO(pdf))
                self.check_a4(reader)
                self.assertEqual(len(reader.pages), 1)
                content = reader.pages[0].extract_text()
                for token in ('Alex Morgan', 'alex@example.com', 'Example University',
                              'Python', 'Campus Planner', 'Software Intern'):
                    self.assertIn(token, content)
                for text in ('Download PDF', 'Your details', 'Choose a template', 'Live preview', 'Your sections will appear'):
                    self.assertNotIn(text, content)
                if key == 'ats':
                    positions = [content.upper().index(header) for header in ('EDUCATION', 'SKILLS', 'PROJECTS', 'EXPERIENCE')]
                    self.assertEqual(positions, sorted(positions))

    def test_exported_resume_can_be_analyzed(self):
        self.fill()
        self.choose('ats')
        pdf = self.pdf()
        self.page.goto(self.base_url + '/')
        self.page.locator('#resume').set_input_files({
            'name': 'resume-v6.pdf', 'mimeType': 'application/pdf', 'buffer': pdf
        })
        self.page.locator('#job').fill('Python SQL Flask Git')
        self.page.locator('button[name="analyze"]').click()
        self.assertIn('100%', self.page.locator('.score').inner_text())
        self.assertIn('Python', self.page.locator('.results').inner_text())

    def test_multipage_pdf_keeps_all_sections_and_lines(self):
        long_fields = {'name': 'Multi Page Test', 'email': 'test@example.com'}
        markers = []
        for field, prefix, line_count in [('education', 'EDU', 24), ('skills', 'SKL', 24),
                                            ('projects', 'PRJ', 72), ('experience', 'EXP', 72)]:
            lines = [f'{prefix}{i:03d} example content for test.' for i in range(line_count)]
            long_fields[field] = '\n'.join(lines)
            markers.extend(line.split()[0] for line in lines)
        self.fill(long_fields)
        for key in TEMPLATES:
            with self.subTest(template=key):
                self.choose(key)
                pdf = self.pdf()
                self.snapshot(f'{key}-long.pdf', pdf=pdf)
                reader = PdfReader(BytesIO(pdf))
                self.check_a4(reader)
                self.assertGreater(len(reader.pages), 1)
                content = '\n'.join(page.extract_text() for page in reader.pages)
                missing = [marker for marker in markers if marker not in content]
                self.assertEqual(missing, [], f'{key}: missing content in multi-page export')
                self.assertNotIn('Download PDF', content)
                self.assertNotIn('Your details', content)
                for marker in markers:
                    self.assertEqual(content.count(marker), 1, f'{key}: duplicate {marker}')
                self.assertTrue(all(page.extract_text().strip() for page in reader.pages),
                                f'{key}: unexpected blank page')


if __name__ == '__main__':
    unittest.main(verbosity=2)
