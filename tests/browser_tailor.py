"""Optional isolated Chromium tests: python tests/browser_tailor.py."""
import io
import json
import os
import secrets
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import pymupdf as fitz
from docx import Document
from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
scratch=tempfile.TemporaryDirectory()
os.environ['SECRET_KEY']=secrets.token_hex(32)
os.environ['DATABASE_URL']='sqlite:///'+(Path(scratch.name)/'tailor-browser.db').as_posix()
for key in ('APP_ENV','TRUST_PROXY_HOPS','OPENAI_API_KEY','OPENAI_MODEL'):
    os.environ.pop(key,None)
from app import app
from accounts import db, ResumeOptimization


class TailorBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with app.app_context(): db.create_all()
        cls.server=make_server('127.0.0.1',0,app,threaded=True)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.base=f'http://127.0.0.1:{cls.server.server_port}'
        cls.pw=sync_playwright().start(); options={'headless':True}
        if os.environ.get('RESUMELENS_CHROMIUM_CONFIG'):
            conf=json.loads(Path(os.environ['RESUMELENS_CHROMIUM_CONFIG']).read_text())
            options.update(executable_path=conf['executable'],args=conf.get('args',[]))
        cls.browser=cls.pw.chromium.launch(**options)
        cls.addClassCleanup(cls.cleanup)

    @classmethod
    def cleanup(cls):
        cls.browser.close();cls.pw.stop();cls.server.shutdown();cls.server.server_close();cls.thread.join(5)
        with app.app_context():db.session.remove();db.engine.dispose()
        scratch.cleanup()

    def setUp(self):
        self.ctx=self.browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True)
        self.page=self.ctx.new_page();self.errors=[];self.page.on('pageerror',lambda e:self.errors.append(str(e)))
        self.addCleanup(self.ctx.close)
        self.docx=Path(scratch.name)/'source.docx'
        d=Document();d.add_heading('Sample Candidate',0);d.add_paragraph('Skills: JS, Postgres, Git')
        d.add_paragraph('Utilized SQL for a course project');d.save(self.docx)
        self.pdf=Path(scratch.name)/'source.pdf'
        with fitz.open() as p:
            p.new_page().insert_text((50,75),'Skills: JS, Postgres, Git',fontname='hebo',fontsize=14);p.save(self.pdf)

    def tearDown(self):self.assertEqual(self.errors,[])

    def generate(self,file):
        self.page.goto(self.base+'/tailor/')
        self.page.locator('#tailor-file').set_input_files(str(file))
        self.page.locator('#tailor-job').fill('Required skills: JavaScript, PostgreSQL, Docker')
        self.page.locator('#generate-tailor').click()
        expect(self.page.locator('#tailored-score')).to_have_text('67%')
        expect(self.page.locator('#added-keywords')).to_contain_text('JavaScript')
        expect(self.page.locator('#missing-keywords')).to_contain_text('Docker')

    def check_width(self):
        for width in (1440,768,390,320):
            self.page.set_viewport_size({'width':width,'height':900})
            self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'),f'overflow {width}')
            if os.environ.get('RESUMELENS_TEST_OUTPUT') and width in (1440,390):
                path=Path(os.environ['RESUMELENS_TEST_OUTPUT']);path.mkdir(parents=True,exist_ok=True)
                self.page.screenshot(path=str(path/f'{self._testMethodName}-{width}.png'),full_page=True)
        self.page.set_viewport_size({'width':1440,'height':1000})

    def test_docx_guest_live_edit_and_download(self):
        self.generate(self.docx)
        self.check_width()
        expect(self.page.locator('#download-docx')).to_be_disabled()
        self.page.locator('#edit-2').fill('Skills: JavaScript, Git')
        expect(self.page.locator('#tailored-score')).to_have_text('33%')
        expect(self.page.locator('#missing-keywords')).to_contain_text('PostgreSQL')
        self.page.locator('#reviewed').check()
        with self.page.expect_download() as item:self.page.locator('#download-docx').click()
        downloaded=item.value
        self.assertEqual(downloaded.suggested_filename,'resumelens-tailored.docx')
        self.assertEqual(Document(downloaded.path()).paragraphs[1].text,'Skills: JavaScript, Git')
        with app.app_context():self.assertEqual(db.session.scalar(db.select(db.func.count(ResumeOptimization.id))),0)
        self.page.locator('#reset-draft').click()
        expect(self.page.locator('#tailored-score')).to_have_text('67%')
        expect(self.page.locator('#download-docx')).to_be_disabled()

    def test_pdf_preview_download_and_history(self):
        self.page.goto(self.base+'/signup')
        self.page.locator('input[name=name]').fill('Example User')
        self.page.locator('input[name=email]').fill('tailor-browser@example.com')
        self.page.locator('input[name=password]').fill('secure password 123')
        self.page.locator('input[name=confirm]').fill('secure password 123')
        self.page.locator('button[type=submit]').click()
        expect(self.page).to_have_url(self.base+'/dashboard')
        self.generate(self.pdf)
        self.page.locator('#preview-edited').click()
        expect(self.page.locator('#pdf-image')).to_be_visible()
        expect(self.page.locator('#preview-status')).to_contain_text('Edited original-layout preview')
        self.page.locator('#reviewed').check()
        with self.page.expect_download() as item:self.page.locator('#download-pdf').click()
        with fitz.open(item.value.path()) as out:self.assertIn('JavaScript, PostgreSQL',out[0].get_text())
        expect(self.page.locator('#export-status')).to_contain_text('Final summary saved')
        self.page.goto(self.base+'/tailor/history')
        expect(self.page.get_by_text('67%',exact=True)).to_be_visible()
        self.page.get_by_role('link',name='View details').click()
        expect(self.page.get_by_text('JavaScript',exact=True).first).to_be_visible()
        self.page.once('dialog',lambda d:d.accept());self.page.get_by_role('button',name='Delete summary').click()
        expect(self.page.get_by_text('No optimizations yet')).to_be_visible()


if __name__=='__main__':unittest.main(verbosity=2)
