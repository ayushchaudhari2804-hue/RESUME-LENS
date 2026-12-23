import os
import json
import re
import secrets
import tempfile
import unittest
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

# Isolate tests from real accounts and environment configuration.
test_dir = tempfile.TemporaryDirectory()
os.environ['SECRET_KEY'] = secrets.token_hex(32)
os.environ['DATABASE_URL'] = 'sqlite:///' + (Path(test_dir.name) / 'test.db').as_posix()
os.environ.pop('APP_ENV', None)
os.environ.pop('TRUST_PROXY_HOPS', None)

from app import app, analyze
from accounts import db, User, ResumeAnalysis, SkillRoadmap
from roadmap_catalog import CATALOG
from roadmap_generator import build_roadmap, task_ids, LEVELS, WEEK_OPTIONS, add_ai_tips, summary
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.schema import CreateTable
from sqlalchemy.exc import SQLAlchemyError


class ResumeLensTests(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        with app.app_context():
            db.drop_all()
            db.create_all()
        self.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        with app.app_context():
            db.session.remove()
            db.engine.dispose()
        test_dir.cleanup()

    def token(self, path):
        response = self.client.get(path)
        match = re.search(rb'name="csrf_token" value="([^"]+)"', response.data)
        self.assertIsNotNone(match)
        return match.group(1).decode()

    def signup(self, email='alex@example.com'):
        return self.client.post('/signup', data={
            'csrf_token': self.token('/signup'), 'name': 'Alex',
            'email': email, 'password': 'correct horse battery',
            'confirm': 'correct horse battery'
        })

    def test_public_pages_and_analysis(self):
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(self.client.get('/builder').status_code, 200)
        response = self.client.post('/', data={'sample': 'yes', 'csrf_token': self.token('/')})
        self.assertIn(b'71%', response.data)
        self.assertEqual(analyze('Python SQL', 'Python SQL Docker')['score'], 67)

    def test_private_dashboard_and_csrf(self):
        self.assertEqual(self.client.get('/dashboard').status_code, 302)
        self.assertEqual(self.client.post('/signup', data={}).status_code, 400)
        self.assertEqual(self.client.post('/', data={'sample': 'yes'}).status_code, 400)
        self.assertEqual(self.client.post('/logout').status_code, 400)

    @staticmethod
    def make_pdf(text='Python SQL'):
        writer = PdfWriter()
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject({
            NameObject('/Type'): NameObject('/Font'),
            NameObject('/Subtype'): NameObject('/Type1'),
            NameObject('/BaseFont'): NameObject('/Helvetica')
        })
        page[NameObject('/Resources')] = DictionaryObject({
            NameObject('/Font'): DictionaryObject({NameObject('/F1'): writer._add_object(font)})
        })
        content = DecodedStreamObject()
        content.set_data(b'BT /F1 12 Tf 72 720 Td (' + text.encode('ascii') + b') Tj ET')
        page[NameObject('/Contents')] = writer._add_object(content)
        pdf = BytesIO()
        writer.write(pdf)
        pdf.seek(0)
        return pdf

    def test_pdf_upload(self):
        pdf = self.make_pdf()
        response = self.client.post('/', data={
            'csrf_token': self.token('/'), 'job': 'Python SQL Docker',
            'resume': (pdf, 'resume.pdf')
        })
        self.assertIn(b'67%', response.data)
        self.assertIn(b'Docker', response.data)

    def test_dashboard_shows_only_signed_in_user(self):
        self.signup()
        other = app.test_client()
        token = re.search(rb'name="csrf_token" value="([^"]+)"', other.get('/signup').data).group(1).decode()
        other.post('/signup', data={
            'csrf_token': token, 'name': 'Taylor', 'email': 'taylor@example.com',
            'password': 'another good password', 'confirm': 'another good password'
        })
        self.assertIn(b'Welcome, Alex', self.client.get('/dashboard').data)
        self.assertNotIn(b'taylor@example.com', self.client.get('/dashboard').data)
        self.assertIn(b'Welcome, Taylor', other.get('/dashboard').data)

    def test_signup_hash_login_logout(self):
        self.assertEqual(self.signup().status_code, 302)
        with app.app_context():
            user = db.session.scalar(db.select(User))
            self.assertNotEqual(user.password_hash, 'correct horse battery')
        self.assertIn(b'Welcome, Alex', self.client.get('/dashboard').data)
        self.assertEqual(self.client.get('/logout').status_code, 405)
        token = self.token('/dashboard')
        self.assertEqual(self.client.post('/logout', data={'csrf_token': token}).status_code, 302)
        self.assertEqual(self.client.get('/dashboard').status_code, 302)
        token = self.token('/login')
        response = self.client.post('/login', data={
            'csrf_token': token, 'email': 'alex@example.com', 'password': 'wrong'
        })
        self.assertIn(b'Invalid email or password', response.data)
        response = self.client.post('/login', data={
            'csrf_token': token, 'email': 'alex@example.com', 'password': 'correct horse battery'
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get('/dashboard').status_code, 200)

    def test_duplicate_and_password_confirmation(self):
        self.signup()
        other = app.test_client()
        response = other.get('/signup')
        token = re.search(rb'name="csrf_token" value="([^"]+)"', response.data).group(1).decode()
        response = other.post('/signup', data={
            'csrf_token': token, 'name': 'Other', 'email': 'ALEX@example.com',
            'password': 'another good password', 'confirm': 'another good password'
        })
        self.assertIn(b'already exists', response.data)
        response = other.post('/signup', data={
            'csrf_token': token, 'name': 'Other', 'email': 'other@example.com',
            'password': 'another good password', 'confirm': 'different'
        })
        self.assertIn(b'Passwords do not match', response.data)

    def test_login_rate_limit(self):
        token = self.token('/login')
        with patch('accounts.check_password_hash', return_value=False):
            for _ in range(10):
                response = self.client.post('/login', data={
                    'csrf_token': token, 'email': 'nobody@example.com', 'password': 'wrong'
                })
                self.assertEqual(response.status_code, 200)
            response = self.client.post('/login', data={
                'csrf_token': token, 'email': 'nobody@example.com', 'password': 'wrong'
            })
            self.assertEqual(response.status_code, 429)

    def submit_pdf(self, job='Python SQL Docker', filename='resume.pdf',
                   text='Python SQL PRIVATE_RESUME_MARKER', **extra):
        return self.client.post('/', data={
            'csrf_token': self.token('/'), 'job': job,
            'resume': (self.make_pdf(text), filename), **extra
        })

    def test_guest_and_failed_analyses_are_not_saved(self):
        guest = self.submit_pdf()
        self.assertEqual(guest.status_code, 200)
        self.assertIn(b'67%', guest.data)
        self.signup()
        invalid = self.client.post('/', data={
            'csrf_token': self.token('/'), 'job': 'Python',
            'resume': (BytesIO(b'not a PDF'), 'broken.pdf'),
        })
        self.assertIn(b'Could not read this PDF', invalid.data)
        with app.app_context():
            self.assertEqual(db.session.scalar(db.select(db.func.count(ResumeAnalysis.id))), 0)

    def test_saved_report_redirect_refresh_and_persistence(self):
        self.signup()
        response = self.submit_pdf(filename='C:/fakepath/resume-v2.pdf')
        self.assertEqual(response.status_code, 303)
        location = response.headers['Location']
        for _ in range(2):
            report = self.client.get(location)
            self.assertEqual(report.status_code, 200)
            self.assertIn(b'resume-v2.pdf', report.data)
            self.assertIn(b'67%', report.data)
            self.assertIn(b'Python SQL Docker', report.data)
            self.assertIn(b'Docker', report.data)
            self.assertEqual(report.headers['Cache-Control'], 'no-store')
            self.assertNotIn(b'PRIVATE_RESUME_MARKER', report.data)
        with app.app_context():
            rows = db.session.scalars(db.select(ResumeAnalysis)).all()
            self.assertEqual(len(rows), 1)
            record = rows[0]
            self.assertEqual(record.filename, 'resume-v2.pdf')
            self.assertEqual(record.matched_skills, ['Python', 'SQL'])
            self.assertEqual(record.missing_skills, ['Docker'])
            self.assertEqual(record.user_id, db.session.scalar(db.select(User.id)))
            self.assertNotIn('PRIVATE_RESUME_MARKER', repr(record.result))
            self.assertNotIn('resume_text', ResumeAnalysis.__table__.columns.keys())
            self.assertNotIn('resume_file', ResumeAnalysis.__table__.columns.keys())
            db.session.remove()
            db.engine.dispose()
        self.client.post('/logout', data={'csrf_token': self.token('/dashboard')})
        self.client = app.test_client()
        login = self.client.post('/login', data={
            'csrf_token': self.token('/login'), 'email': 'alex@example.com',
            'password': 'correct horse battery',
        })
        self.assertEqual(login.status_code, 302)
        self.assertIn(b'resume-v2.pdf', self.client.get('/dashboard').data)
        self.assertEqual(self.client.get(location).status_code, 200)

    def test_ai_feedback_saved_when_selected(self):
        self.signup()
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'test-not-a-real-key', 'OPENAI_MODEL': 'test-model'}):
            with patch('app.ai_feedback', return_value='Highlight a relevant SQL project.') as mock_ai:
                response = self.submit_pdf(ai='yes')
                mock_ai.assert_called_once()
        self.assertIn(b'Highlight a relevant SQL project.', self.client.get(response.headers['Location']).data)
        with app.app_context():
            self.assertEqual(db.session.scalar(db.select(ResumeAnalysis.ai_feedback)),
                             'Highlight a relevant SQL project.')

    def test_history_ownership_delete_and_csrf(self):
        self.signup()
        response = self.submit_pdf(filename='alex-private.pdf')
        location = response.headers['Location']
        delete_url = location + '/delete'
        owner_client = self.client
        self.client = app.test_client()
        self.assertEqual(self.client.get(location).status_code, 302)
        self.signup('taylor@example.com')
        self.assertNotIn(b'alex-private.pdf', self.client.get('/dashboard').data)
        other_response = self.submit_pdf(filename='taylor-private.pdf')
        self.assertEqual(other_response.status_code, 303)
        self.assertEqual(self.client.get(location).status_code, 404)
        self.assertEqual(self.client.post(delete_url, data={
            'csrf_token': self.token('/dashboard')
        }).status_code, 404)
        self.client = owner_client
        self.assertNotIn(b'taylor-private.pdf', self.client.get('/dashboard').data)
        self.assertEqual(self.client.get(delete_url).status_code, 405)
        self.assertEqual(self.client.post(delete_url).status_code, 400)
        self.assertEqual(self.client.post(delete_url, data={
            'csrf_token': self.token('/dashboard')
        }).status_code, 303)
        self.assertEqual(self.client.get(location).status_code, 404)
        self.assertIn(b'Analysis deleted.', self.client.get('/dashboard').data)
        with app.app_context():
            self.assertEqual(db.session.scalar(db.select(ResumeAnalysis.filename)), 'taylor-private.pdf')

    def test_statistics_graph_and_no_score(self):
        self.signup()
        self.assertIn(b'No analyses yet', self.client.get('/dashboard').data)
        for job, name in [('Python SQL', 'perfect.pdf'), ('Docker', 'zero.pdf'),
                          ('Unrecognized skill', 'unknown.pdf')]:
            self.assertEqual(self.submit_pdf(job=job, filename=name).status_code, 303)
        dashboard = self.client.get('/dashboard')
        data = dashboard.data
        self.assertIn(b'id="total-analyses">3<', data)
        self.assertIn(b'id="average-score">50%<', data)
        self.assertIn(b'id="highest-score">100%<', data)
        self.assertIn('id="latest-score">—<'.encode(), data)
        self.assertIn(b'--value: 100%', data)
        self.assertIn(b'--value: 0%', data)
        self.assertIn(b'class="bar-na">N/A<', data)
        table = data.split(b'<tbody>')[1]
        self.assertLess(table.index(b'unknown.pdf'), table.index(b'zero.pdf'))
        self.assertLess(table.index(b'zero.pdf'), table.index(b'perfect.pdf'))
        self.assertEqual(dashboard.headers['Cache-Control'], 'no-store')

    def test_history_pagination_and_sample(self):
        self.signup()
        response = self.client.post('/', data={'sample': 'yes', 'csrf_token': self.token('/')})
        self.assertEqual(response.status_code, 303)
        self.assertIn(b'Sample resume', self.client.get(response.headers['Location']).data)
        with app.app_context():
            user_id = db.session.scalar(db.select(User.id))
            base = datetime(2025, 1, 1)
            for i in range(24):
                db.session.add(ResumeAnalysis(
                    user_id=user_id, filename=f'old-{i}.pdf', job_description='Python',
                    score=100, matched_skills=['Python'], missing_skills=[],
                    created_at=base + timedelta(days=i),
                ))
            db.session.commit()
        first = self.client.get('/dashboard').data
        self.assertIn(b'id="total-analyses">25<', first)
        self.assertIn(b'Page 1 of 3', first)
        self.assertEqual(first.count(b'class="chart-column"'), 20)
        self.assertEqual(first.split(b'<tbody>')[1].count(b'<tr>'), 10)
        last = self.client.get('/dashboard?page=3').data
        self.assertIn(b'Page 3 of 3', last)
        self.assertEqual(last.split(b'<tbody>')[1].count(b'<tr>'), 5)

    def test_v4_database_upgrade_preserves_users(self):
        self.signup()
        with app.app_context():
            existing = db.session.scalar(db.select(User))
            before = (existing.id, existing.email, existing.password_hash)
            # Release the read transaction before DDL (PostgreSQL locks referenced tables).
            db.session.remove()
            # Simulate the V4 schema: user and rate bucket tables already exist.
            ResumeAnalysis.__table__.drop(db.engine)
        runner = app.test_cli_runner()
        self.assertEqual(runner.invoke(args=['init-db']).exit_code, 0)
        self.assertEqual(runner.invoke(args=['init-db']).exit_code, 0)
        with app.app_context():
            existing = db.session.scalar(db.select(User))
            self.assertEqual((existing.id, existing.email, existing.password_hash), before)
        self.assertEqual(self.submit_pdf().status_code, 303)

    def test_save_failure_preserves_analysis_result(self):
        self.signup()
        with patch.object(db.session, 'commit', side_effect=SQLAlchemyError('test failure')):
            response = self.submit_pdf()
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'67%', response.data)
        self.assertIn(b'could not be saved', response.data)
        with app.app_context():
            self.assertEqual(db.session.scalar(db.select(db.func.count(ResumeAnalysis.id))), 0)

    def test_history_schema_compiles_for_both_database_dialects(self):
        for dialect in (sqlite.dialect(), postgresql.dialect()):
            ddl = str(CreateTable(ResumeAnalysis.__table__).compile(dialect=dialect))
            self.assertIn('resume_analysis_history', ddl)
            self.assertIn('JSON', ddl)
            self.assertIn('FOREIGN KEY', ddl)


    def test_v6_builder_template_options_and_existing_fields(self):
        html = self.client.get('/builder').data
        for template in ('professional', 'modern', 'minimal', 'ats'):
            self.assertIn(f'name="resume-template" value="{template}"'.encode(), html)
            self.assertIn(f'mini-paper mini-{template}'.encode(), html)
        for field in ('name', 'email', 'education', 'skills', 'projects', 'experience'):
            self.assertIn(f'name="{field}"'.encode(), html)
            self.assertIn(f'data-preview="{field}"'.encode(), html)
        self.assertIn(b'id="print-resume"', html)
        self.assertIn(b'data-template="professional"', html)

    def test_v6_database_init_preserves_account_and_saved_history(self):
        self.signup()
        response = self.client.post('/', data={
            'csrf_token': self.token('/'), 'sample': 'yes'
        })
        self.assertEqual(response.status_code, 303)
        location = response.headers['Location']
        with app.app_context():
            user = db.session.scalar(db.select(User))
            report = db.session.scalar(db.select(ResumeAnalysis))
            before = (user.id, user.email, user.password_hash, report.id,
                      report.user_id, report.filename, report.score, report.created_at)
        self.assertEqual(app.test_cli_runner().invoke(args=['init-db']).exit_code, 0)
        with app.app_context():
            user = db.session.scalar(db.select(User))
            report = db.session.scalar(db.select(ResumeAnalysis))
            after = (user.id, user.email, user.password_hash, report.id,
                     report.user_id, report.filename, report.score, report.created_at)
            self.assertEqual(before, after)
        self.assertEqual(self.client.get(location).status_code, 200)
        self.assertIn(b'Sample resume', self.client.get('/dashboard').data)

    def submit_roadmap(self, skills=None, **extra):
        data = {
            'csrf_token': self.token('/roadmaps/new'),
            'skills': skills if skills is not None else ['Python', 'Docker'],
            'title': 'Backend learning plan',
            'level': 'beginner', 'hours': '6', 'weeks': '4',
        }
        data.update(extra)
        return self.client.post('/roadmaps/new', data=data)

    def test_v7_catalog_and_budgets(self):
        expected = {'Python', 'Java', 'JavaScript', 'TypeScript', 'React', 'HTML', 'CSS',
                    'SQL', 'Flask', 'Django', 'Docker', 'Git', 'C++', 'C#', 'Node.js',
                    'MongoDB', 'PostgreSQL', 'AWS', 'Figma', 'Excel', 'Pandas', 'Linux'}
        self.assertEqual(set(CATALOG), expected)
        for level in LEVELS:
            for hours in range(2, 21):
                for weeks in WEEK_OPTIONS:
                    plan = build_roadmap(list(CATALOG), level, hours, weeks)
                    self.assertEqual(len(plan['weeks']), weeks)
                    self.assertEqual(set(plan['scheduled_skills']) | set(plan['deferred_skills']), expected)
                    self.assertFalse(set(plan['scheduled_skills']) & set(plan['deferred_skills']))
                    tasks = [t for w in plan['weeks'] for t in w['tasks']]
                    self.assertEqual(len(task_ids(plan)), len(tasks))
                    self.assertGreater(len(tasks), 0)
                    self.assertEqual(plan['total_hours'], sum(t['hours'] for t in tasks))
                    for week in plan['weeks']:
                        self.assertEqual(week['hours'], sum(t['hours'] for t in week['tasks']))
                        self.assertLessEqual(week['hours'], hours)
                    for skill in plan['scheduled_skills']:
                        self.assertEqual([t['kind'] for t in tasks if t['skill'] == skill],
                                         ['Learn', 'Practice', 'Project'])
        # Match browser Math.round for a half-percent boundary (1 / 8).
        half = {'weeks': [{'tasks': [{'id': str(i)} for i in range(8)]}]}
        self.assertEqual(summary(half, ['0'])['percent'], 13)
        for skill, path in CATALOG.items():
            self.assertTrue(path.url.startswith('https://'))
            plan = build_roadmap([skill], 'beginner', 6, 2)
            self.assertEqual(plan['scheduled_skills'], [skill])
            self.assertEqual(plan['weeks'][0]['tasks'][0]['resource']['url'], path.url)
            self.assertEqual(plan['weeks'][0]['tasks'][-1]['detail'], path.project)

    def test_v7_guest_analysis_prefill_and_temporary_progress(self):
        report = self.client.post('/', data={'sample': 'yes', 'csrf_token': self.token('/')})
        self.assertIn(b'Generate learning roadmap', report.data)
        self.assertIn(b'name="skills" value="Docker"', report.data)
        self.assertIn(b'name="skills" value="JavaScript"', report.data)
        form = self.client.get('/roadmaps/new?skills=Docker&skills=JavaScript&skills=unrecognized')
        self.assertIn(b'value="Docker" checked', form.data)
        self.assertIn(b'value="JavaScript" checked', form.data)
        self.assertEqual(form.headers['Cache-Control'], 'no-store')
        result = self.submit_roadmap(['Docker', 'JavaScript'])
        self.assertEqual(result.status_code, 200)
        self.assertIn(b'Weekly learning plan', result.data)
        self.assertIn(b'Progress stays on this page only', result.data)
        self.assertIn(b'Docker Get Started', result.data)
        self.assertNotIn(b'id="save-progress"', result.data)
        with app.app_context():
            self.assertEqual(db.session.scalar(db.select(db.func.count(SkillRoadmap.id))), 0)

    def test_v7_no_missing_skills_allows_manual_plan(self):
        response = self.submit_pdf(job='Python SQL')
        self.assertIn(b'Choose skills manually', response.data)
        self.assertNotIn(b'Generate learning roadmap', response.data)

    def test_v7_preferences_and_invalid_values(self):
        cases = [({'skills': []}), ({'skills': ['UNKNOWN']}), ({'hours': '0'}),
                 ({'hours': '21'}), ({'hours': 'abc'}), ({'weeks': '99'}),
                 ({'level': 'not-real'}), ({'title': 't' * 121})]
        for case in cases:
            with self.subTest(case=case):
                skills = case.get('skills', ['Python'])
                extra = {key: value for key, value in case.items() if key != 'skills'}
                self.assertEqual(self.submit_roadmap(skills, **extra).status_code, 400)
        tight = self.submit_roadmap(['Python','Docker'], hours='2', weeks='2')
        self.assertIn(b'Not fully scheduled', tight.data)
        self.assertEqual(self.client.post('/roadmaps/new', data={}).status_code, 400)

    def test_v7_private_saved_roadmap_progress_and_migration(self):
        self.signup()
        report = self.client.post('/', data={'sample': 'yes', 'csrf_token': self.token('/')})
        analysis_url = report.headers['Location']
        analysis_id = int(analysis_url.rsplit('/', 1)[-1])
        prefilled = self.client.get(f'/roadmaps/new?analysis_id={analysis_id}')
        self.assertIn(b'value="Docker" checked', prefilled.data)
        self.assertIn(b'value="JavaScript" checked', prefilled.data)
        response = self.submit_roadmap(['Docker','JavaScript'], title='Personal skills')
        self.assertEqual(response.status_code, 303)
        url = response.headers['Location']
        self.assertIn(b'Personal skills', self.client.get(url).data)
        self.assertIn(b'Personal skills', self.client.get('/dashboard').data)
        token = self.token(url)
        update = self.client.post(url+'/progress', data={'csrf_token':token,'completed':['m1','m2']},
                                  headers={'Accept':'application/json'})
        self.assertEqual(update.status_code, 200)
        self.assertEqual(update.json['progress']['done'],2)
        self.assertIn(b'2 of 6 milestones complete', self.client.get(url).data)
        invalid = self.client.post(url+'/progress',data={'csrf_token':token,'completed':'bad'},
                                   headers={'Accept':'application/json'})
        self.assertEqual(invalid.status_code,400)
        self.assertEqual(self.client.post(url+'/progress', data={'completed':'m3'}).status_code,400)
        with app.app_context():
            r = db.session.scalar(db.select(SkillRoadmap))
            self.assertEqual(r.completed,['m1','m2'])
            self.assertEqual(r.mode,'rule')
        self.assertEqual(app.test_cli_runner().invoke(args=['init-db']).exit_code,0)
        self.client.post('/logout',data={'csrf_token':self.token('/dashboard')})
        self.assertEqual(self.client.get(url).status_code,302)
        self.client = app.test_client()
        login = self.client.post('/login',data={'csrf_token':self.token('/login'),
                           'email':'alex@example.com','password':'correct horse battery'})
        self.assertEqual(login.status_code,302)
        self.assertIn(b'2 of 6 milestones complete',self.client.get(url).data)
        delete_analysis = self.client.post(analysis_url+'/delete',data={'csrf_token':self.token('/dashboard')})
        self.assertEqual(delete_analysis.status_code,303)
        self.assertEqual(self.client.get(url).status_code,200)

    def test_v7_roadmap_isolation_delete_and_progress_reset(self):
        self.signup()
        response = self.submit_roadmap(title='Alex only')
        url = response.headers['Location']
        analysis_url = self.client.post('/', data={'sample':'yes','csrf_token':self.token('/')}).headers['Location']
        owner = self.client
        self.client = app.test_client()
        self.signup('taylor@example.com')
        self.assertNotIn(b'Alex only', self.client.get('/dashboard').data)
        self.assertNotIn(b'Alex only', self.client.get('/roadmaps').data)
        self.assertEqual(self.client.get(url).status_code,404)
        self.assertEqual(self.client.get('/roadmaps/new?analysis_id='+analysis_url.rsplit('/',1)[-1]).status_code,404)
        token = self.token('/dashboard')
        self.assertEqual(self.client.post(url+'/progress',data={'csrf_token':token,'completed':'m1'}).status_code,404)
        self.assertEqual(self.client.post(url+'/delete',data={'csrf_token':token}).status_code,404)
        self.client = owner
        token = self.token(url)
        self.assertEqual(self.client.post(url+'/progress',data={'csrf_token':token,'completed':'m1'}).status_code,303)
        self.assertEqual(self.client.post(url+'/progress',data={'csrf_token':token}).status_code,303)
        self.assertIn(b'0 of 6 milestones complete',self.client.get(url).data)
        self.assertEqual(self.client.get(url+'/delete').status_code,405)
        self.assertEqual(self.client.post(url+'/delete').status_code,400)
        self.assertEqual(self.client.post(url+'/delete',data={'csrf_token':token}).status_code,303)
        self.assertEqual(self.client.get(url).status_code,404)

    def test_v7_ai_optional_personalization_and_privacy(self):
        self.signup()
        with patch.dict(os.environ, {'OPENAI_API_KEY':'mock-key','OPENAI_MODEL':'mock-model'}):
            with patch('openai.OpenAI') as mock:
                mock.return_value.responses.create.return_value.output_text = json.dumps({'tips':{'m1':'Practice one short example before moving on.'}})
                response = self.submit_roadmap(['Python'], title='Private user title', ai='yes')
                self.assertEqual(response.status_code,303)
                kwargs = mock.return_value.responses.create.call_args.kwargs
                self.assertFalse(kwargs['store'])
                sent = json.loads(kwargs['input'])
                self.assertEqual(set(sent),{'level','hours_per_week','weeks','tasks'})
                self.assertNotIn('Private user title', kwargs['input'])
                self.assertNotIn('alex@example.com', kwargs['input'])
                self.assertIn(b'Practice one short example', self.client.get(response.headers['Location']).data)
                with app.app_context():
                    self.assertEqual(db.session.scalar(db.select(SkillRoadmap.mode)), 'ai')
                mock.reset_mock()
                self.assertEqual(self.submit_roadmap(['Python']).status_code,303)
                mock.assert_not_called()

    def test_v7_ai_fallbacks(self):
        with patch.dict(os.environ, {'OPENAI_API_KEY':'','OPENAI_MODEL':''}):
            response = self.submit_roadmap(['Python'], ai='yes')
            self.assertIn(b'AI is not configured', response.data)
            self.assertIn(b'Rule-based', response.data)
        with patch.dict(os.environ, {'OPENAI_API_KEY':'mock','OPENAI_MODEL':'mock'}):
            with patch('openai.OpenAI') as mock:
                mock.return_value.responses.create.return_value.output_text = '{"tips":{"m999":"not real"}}'
                response = self.submit_roadmap(['Python'], ai='yes')
                self.assertIn(b'AI personalization is unavailable', response.data)
                self.assertIn(b'Rule-based', response.data)
            with patch('roadmaps.limited', return_value=True), patch('openai.OpenAI') as mock:
                response = self.submit_roadmap(['Python'], ai='yes')
                self.assertIn(b'AI request limit reached', response.data)
                mock.assert_not_called()
        with app.app_context():
            self.assertEqual(db.session.scalar(db.select(db.func.count(SkillRoadmap.id))),0)

    def test_v7_upgrade_from_v6_schema_preserves_existing_records(self):
        self.signup()
        self.client.post('/',data={'csrf_token':self.token('/'),'sample':'yes'})
        with app.app_context():
            user = db.session.scalar(db.select(User))
            report = db.session.scalar(db.select(ResumeAnalysis))
            before = (user.id,user.password_hash,report.id,report.score,report.missing_skills)
            db.session.remove()
            SkillRoadmap.__table__.drop(db.engine)
        self.assertEqual(app.test_cli_runner().invoke(args=['init-db']).exit_code,0)
        with app.app_context():
            user = db.session.scalar(db.select(User))
            report = db.session.scalar(db.select(ResumeAnalysis))
            self.assertEqual(before,(user.id,user.password_hash,report.id,report.score,report.missing_skills))
        self.assertEqual(self.submit_roadmap().status_code,303)

    def test_v7_save_failure_and_ddl_compatibility(self):
        self.signup()
        with patch.object(db.session,'commit',side_effect=SQLAlchemyError('test failure')):
            response = self.submit_roadmap(['Python'])
        self.assertEqual(response.status_code,200)
        self.assertIn(b'could not be saved',response.data)
        self.assertIn(b'Weekly learning plan', response.data)
        for dialect in (sqlite.dialect(), postgresql.dialect()):
            ddl = str(CreateTable(SkillRoadmap.__table__).compile(dialect=dialect))
            self.assertIn('skill_roadmap', ddl)
            self.assertIn('FOREIGN KEY', ddl)
            self.assertIn('JSON', ddl)

    def test_v7_saved_roadmap_pagination(self):
        self.signup()
        for i in range(11):
            self.assertEqual(self.submit_roadmap(['Python'], title=f'Roadmap number {i:02d}').status_code,303)
        first = self.client.get('/roadmaps').data
        self.assertIn(b'Page 1 of 2',first)
        self.assertIn(b'Roadmap number 10',first)
        self.assertNotIn(b'Roadmap number 00',first)
        self.assertIn(b'Roadmap number 00',self.client.get('/roadmaps?page=2').data)
        dashboard = self.client.get('/dashboard').data
        self.assertIn(b'11 saved roadmaps',dashboard)
        self.assertIn(b'Roadmap number 10',dashboard)
        self.assertNotIn(b'Roadmap number 00',dashboard)


    # V8: synthetic sources only (no real resume or account data).
    def tailor_docx(self):
        from docx import Document
        from docx.shared import RGBColor, Pt
        doc = Document()
        doc.add_heading('Example Candidate', 0)
        p = doc.add_paragraph()
        p.add_run('Skills: ').bold = True
        r = p.add_run('JS, Postgres, Git')
        r.font.color.rgb = RGBColor(0x21, 0x40, 0x80)
        r.font.size = Pt(12)
        table = doc.add_table(rows=1, cols=2)
        table.cell(0,0).text = 'Project'
        table.cell(0,1).text = 'Utilized SQL in a student project'
        doc.sections[0].header.paragraphs[0].text = 'Confidential Example'
        buf = BytesIO(); doc.save(buf)
        return buf.getvalue()

    def tailor_pdf(self, tight=False):
        import pymupdf as fitz
        with fitz.open() as pdf:
            p=pdf.new_page(width=420,height=550)
            p.insert_text((35,65),'Skills: JS, Postgres, Git',fontname='hebo',fontsize=13,color=(0.15,0.2,0.4))
            if tight:
                p.insert_text((180,65),'Adjacent text',fontname='helv',fontsize=12)
            p.insert_text((35,115),'Built a campus app using SQL.',fontsize=12)
            p.draw_rect(fitz.Rect(30,35,390,145),color=(0.3,0.3,0.5))
            return pdf.tobytes()

    def tailor_generate(self, raw=None, filename='resume.docx', job='Required: JavaScript, PostgreSQL, Docker', **extra):
        data={'csrf_token':self.token('/tailor/'),'resume':(BytesIO(raw if raw is not None else self.tailor_docx()),filename),
              'job':job,'kind':'description'}
        data.update(extra)
        return self.client.post('/tailor/generate',data=data,content_type='multipart/form-data')

    def tailor_action(self, path, result, raw, filename='resume.docx', **extra):
        data={'csrf_token': self.token('/tailor/'),'resume':(BytesIO(raw),filename),
              'token':result['token'],'edits':json.dumps(result['edits']),'reviewed':'yes'}
        data.update(extra)
        return self.client.post('/tailor/'+path,data=data,content_type='multipart/form-data')

    def test_v8_rule_keywords_and_safe_rewrite(self):
        from tailor_keywords import target_keywords, candidates, score
        keywords, role = target_keywords('Frontend developer','title')
        self.assertIn('JavaScript',keywords); self.assertEqual(role,'frontend developer')
        self.assertIn('Kubernetes',target_keywords('Cloud platform','title','Kubernetes')[0])
        source=[{'id':'1','text':'Skills: JS, Postgres, Git','editable':True},
                {'id':'2','text':'Utilized SQL','editable':True},
                {'id':'3','text':'JS and SQL','editable':False}]
        targets=['JavaScript','PostgreSQL','Docker']
        edits=candidates(source,targets)
        self.assertEqual(edits,{'1':'Skills: JavaScript, PostgreSQL, Git','2':'Used SQL'})
        self.assertEqual(score([edits['1']],targets)['missing'],['Docker'])
        self.assertIsNone(score(['text'],[])['score'])

    def test_v8_docx_preserves_original_structures(self):
        from docx import Document
        from zipfile import ZipFile
        raw=self.tailor_docx()
        res=self.tailor_generate(raw); self.assertEqual(res.status_code,200,res.data)
        r=res.json
        self.assertEqual(r['before']['score'],0)
        self.assertEqual(r['after']['score'],67)
        self.assertEqual(r['after']['missing'],['Docker'])
        export=self.tailor_action('download/docx',r,raw)
        self.assertEqual(export.status_code,200,export.data[:200])
        self.assertEqual(export.headers['X-ResumeLens-Layout'],'original')
        doc=Document(BytesIO(export.data))
        self.assertEqual(doc.paragraphs[0].text,'Example Candidate')
        self.assertEqual(doc.paragraphs[1].text,'Skills: JavaScript, PostgreSQL, Git')
        self.assertTrue(doc.paragraphs[1].runs[0].bold)
        self.assertEqual(str(doc.paragraphs[1].runs[1].font.color.rgb),'214080')
        self.assertEqual(doc.paragraphs[1].runs[1].font.size.pt,12)
        self.assertEqual(doc.tables[0].cell(0,1).text,'Used SQL in a student project')
        self.assertEqual(doc.sections[0].header.paragraphs[0].text,'Confidential Example')
        with ZipFile(BytesIO(raw)) as old, ZipFile(BytesIO(export.data)) as new:
            self.assertEqual(set(old.namelist()),set(new.namelist()))
            for n in old.namelist():
                if n!='word/document.xml':
                    self.assertEqual(old.read(n),new.read(n),n)
        self.assertEqual(Document(BytesIO(raw)).paragraphs[1].text,'Skills: JS, Postgres, Git')

    def test_v8_pdf_original_and_preview(self):
        import pymupdf as fitz
        raw=self.tailor_pdf()
        r=self.tailor_generate(raw,'resume.pdf').json
        self.assertEqual(r['after']['score'],67)
        res=self.tailor_action('download/pdf',r,raw,'resume.pdf')
        self.assertEqual(res.status_code,200,res.data[:200])
        self.assertEqual(res.headers['X-ResumeLens-Layout'],'original')
        with fitz.open(stream=res.data,filetype='pdf') as pdf:
            self.assertEqual(len(pdf),1)
            self.assertEqual(pdf[0].rect,fitz.Rect(0,0,420,550))
            self.assertIn('JavaScript, PostgreSQL, Git',pdf[0].get_text())
            self.assertIn('Built a campus app using SQL.',pdf[0].get_text())
            self.assertEqual(len(pdf[0].get_drawings()),1)
            span=next(s for b in pdf[0].get_text('dict')['blocks'] for l in b.get('lines',[]) for s in l['spans'] if 'JavaScript' in s['text'])
            self.assertEqual(span['font'],'Helvetica-Bold');self.assertAlmostEqual(span['size'],13)
        preview=self.tailor_action('preview',r,raw,'resume.pdf',page='1')
        self.assertEqual(preview.status_code,200)
        import base64
        self.assertTrue(base64.b64decode(preview.json['image']).startswith(b'\x89PNG'))
        self.assertEqual(preview.json['layout'],'original')
        self.assertEqual(self.tailor_action('preview',r,raw,'resume.pdf',page='99').status_code,400)

    def test_v8_compatible_embedded_pdf_font(self):
        import pymupdf as fitz
        from tailor_documents import ParsedDocument
        with fitz.open() as pdf:
            page=pdf.new_page()
            page.insert_font(fontname='OriginalFont',fontbuffer=fitz.Font('cjk').buffer)
            page.insert_text((40,55),'Skills: JS',fontname='OriginalFont')
            raw=pdf.tobytes()
        doc=ParsedDocument(raw,'example.pdf')
        try:
            out,layout=doc.export('pdf',{'1':'Skills: JavaScript'})
            self.assertEqual(layout,'original')
            with fitz.open(stream=out,filetype='pdf') as pdf:
                self.assertIn('Skills: JavaScript',pdf[0].get_text())
                self.assertTrue(any('Droid' in span['font'] for block in pdf[0].get_text('dict')['blocks']
                    for line in block.get('lines',[]) for span in line['spans']))
        finally:
            doc.close()

    def test_v8_layout_warning_and_cross_format(self):
        import pymupdf as fitz
        from docx import Document
        raw=self.tailor_pdf(tight=True)
        r=self.tailor_generate(raw,'resume.pdf').json
        # force a deliberately lengthy replacement that won't fit beside neighboring text
        unit=next(u for u in r['units'] if 'Skills:' in u['text'])
        r['edits'][unit['id']]='Skills: JavaScript, PostgreSQL, Git '+ 'very long text '*25
        bad=self.tailor_action('download/pdf',r,raw,'resume.pdf')
        self.assertEqual(bad.status_code,422,bad.data)
        self.assertTrue(bad.json['layout_warning'])
        fallback=self.tailor_action('download/pdf',r,raw,'resume.pdf',reflow='yes')
        self.assertEqual(fallback.status_code,200,fallback.data[:100])
        self.assertEqual(fallback.headers['X-ResumeLens-Layout'],'reformatted')
        with fitz.open(stream=fallback.data,filetype='pdf') as pdf:
            self.assertIn('JavaScript', ''.join(p.get_text() for p in pdf))
        cross=self.tailor_action('download/docx',r,raw,'resume.pdf')
        self.assertEqual(cross.status_code,422)
        converted=self.tailor_action('download/docx',r,raw,'resume.pdf',reflow='yes')
        self.assertEqual(converted.status_code,200)
        self.assertIn('JavaScript',' '.join(p.text for p in Document(BytesIO(converted.data)).paragraphs))
        docx=self.tailor_docx(); d=self.tailor_generate(docx).json
        self.assertEqual(self.tailor_action('download/pdf',d,docx).status_code,422)
        pdf_out=self.tailor_action('download/pdf',d,docx,reflow='yes')
        self.assertEqual(pdf_out.status_code,200)
        with fitz.open(stream=pdf_out.data,filetype='pdf') as pdf:
            self.assertIn('JavaScript', ''.join(p.get_text() for p in pdf))

    def test_v8_guest_invalid_and_csrf(self):
        from accounts import ResumeOptimization
        import pymupdf as fitz
        a=self.tailor_generate(); self.assertEqual(a.status_code,200);self.assertFalse(a.json['saved'])
        self.assertEqual(a.headers['Cache-Control'],'no-store')
        self.assertEqual(self.client.get('/tailor/history').status_code,302)
        self.assertEqual(self.client.post('/tailor/generate',data={}).status_code,400)
        self.assertEqual(self.tailor_generate(b'not a document').status_code,400)
        with fitz.open() as doc:
            doc.new_page()
            self.assertEqual(self.tailor_generate(doc.tobytes(),'blank.pdf').status_code,400)
        self.assertEqual(self.tailor_generate(job='').status_code,400)
        self.assertEqual(self.tailor_generate(job='unrecognized',kind='title').json['after']['score'],None)
        with app.app_context():
            self.assertEqual(db.session.scalar(db.select(db.func.count(ResumeOptimization.id))),0)

    def test_v8_manual_edits_and_token_binding(self):
        raw=self.tailor_docx();r=self.tailor_generate(raw).json
        self.assertEqual(self.tailor_action('download/docx',r,raw,reviewed='no').status_code,400)
        self.assertEqual(self.tailor_action('download/docx',r,raw+b'changed').status_code,400)
        self.assertEqual(self.tailor_action('download/docx',r,raw,edits='{"999":"fake"}').status_code,400)
        self.assertEqual(self.tailor_action('download/docx',r,raw,token=r['token']+'x').status_code,400)
        other=app.test_client();self.client=other
        self.assertEqual(self.tailor_action('download/docx',r,raw).status_code,400)

    def test_v8_private_history_and_final_save(self):
        from accounts import ResumeOptimization
        self.signup()
        raw=self.tailor_docx();r=self.tailor_generate(raw).json
        self.assertTrue(r['saved'])
        with app.app_context():
            record=db.session.scalar(db.select(ResumeOptimization))
            id=record.id
            self.assertEqual(record.after_score,67); self.assertEqual(record.before_score,0)
            fields=set(record.__table__.columns.keys())
            self.assertFalse({'resume','filename','job_description','text','file','draft'} & fields)
        self.assertIn(b'Optimization history',self.client.get('/dashboard').data)
        self.assertIn(b'67%',self.client.get('/tailor/history').data)
        r['edits']={}  # user chooses original wording instead
        saved=self.tailor_action('save',r,raw)
        self.assertEqual(saved.status_code,200);self.assertEqual(saved.json['after']['score'],0)
        with app.app_context():
            record=db.session.get(ResumeOptimization,id)
            self.assertEqual(record.after_score,0); self.assertEqual(record.edit_count,0)
        self.client.post('/logout',data={'csrf_token':self.token('/dashboard')})
        self.client=app.test_client(); self.signup('different@example.com')
        self.assertEqual(self.client.get('/tailor/history/'+str(id)).status_code,404)
        self.assertEqual(self.client.post('/tailor/history/'+str(id)+'/delete',data={'csrf_token':self.token('/dashboard')}).status_code,404)
        self.assertEqual(self.tailor_action('save',r,raw).status_code,400)
        self.assertIn(b'No optimizations yet',self.client.get('/tailor/history').data)

    def test_v8_user_delete_summary(self):
        from accounts import ResumeOptimization
        self.signup(); self.tailor_generate()
        with app.app_context(): id=db.session.scalar(db.select(ResumeOptimization.id))
        self.assertEqual(self.client.post(f'/tailor/history/{id}/delete',data={}).status_code,400)
        self.assertEqual(self.client.post(f'/tailor/history/{id}/delete',data={'csrf_token':self.token('/dashboard')}).status_code,303)
        self.assertEqual(self.client.get(f'/tailor/history/{id}').status_code,404)

    def test_v8_ai_grounding_and_fallback(self):
        from types import SimpleNamespace
        from tailor_keywords import ai_plan
        raw=self.tailor_docx()
        with patch.dict(os.environ,{'OPENAI_API_KEY':'test-key','OPENAI_MODEL':'test-model'}):
            with patch('openai.OpenAI') as OpenAI:
                create=OpenAI.return_value.responses.create
                create.return_value=SimpleNamespace(output_text=json.dumps({'keywords':['Docker'],'edits':[]}))
                r=self.tailor_generate(raw,ai='yes')
                self.assertEqual(r.status_code,200); self.assertEqual(r.json['mode'],'ai')
                request=create.call_args.kwargs
                self.assertFalse(request['store'])
                self.assertNotIn('Example Candidate',request['input'])
                self.assertNotIn('Confidential Example',request['input'])
                self.assertNotIn('Skills: JS',request['input'])
                create.return_value=SimpleNamespace(output_text=json.dumps({'keywords':['unmentioned invented skill'],'edits':['999']}))
                r=self.tailor_generate(raw,ai='yes').json
                self.assertEqual(r['mode'],'rule'); self.assertEqual(r['after']['score'],67)
                self.assertTrue(any('unavailable' in w for w in r['warnings']))
        with patch.dict(os.environ,{'OPENAI_API_KEY':'','OPENAI_MODEL':''}):
            r=self.tailor_generate(raw,ai='yes').json
            self.assertEqual(r['mode'],'rule');self.assertEqual(r['after']['score'],67)

    def test_v8_upgrade_and_database_dialects(self):
        from accounts import ResumeOptimization
        self.signup()
        self.client.post('/',data={'sample':'yes','csrf_token':self.token('/')})
        self.client.post('/roadmaps/new',data={'csrf_token':self.token('/roadmaps/new'),'skills':'Python','title':'Test','level':'beginner','hours':'6','weeks':'4'})
        with app.app_context():
            users=db.session.scalar(db.select(db.func.count(User.id)))
            analyses=db.session.scalar(db.select(db.func.count(ResumeAnalysis.id)))
            roadmaps=db.session.scalar(db.select(db.func.count(SkillRoadmap.id)))
            self.assertEqual((users,analyses,roadmaps),(1,1,1))
            db.session.remove()
            ResumeOptimization.__table__.drop(db.engine)
        self.assertEqual(app.test_cli_runner().invoke(args=['init-db']).exit_code,0)
        with app.app_context():
            self.assertEqual(db.session.scalar(db.select(db.func.count(User.id))),users)
            self.assertEqual(db.session.scalar(db.select(db.func.count(ResumeAnalysis.id))),analyses)
            self.assertEqual(db.session.scalar(db.select(db.func.count(SkillRoadmap.id))),roadmaps)
            for dialect in (sqlite.dialect(),postgresql.dialect()):
                self.assertIn('resume_optimization',str(CreateTable(ResumeOptimization.__table__).compile(dialect=dialect)))
        self.assertEqual(self.tailor_generate().status_code,200)


if __name__ == '__main__':
    unittest.main()
