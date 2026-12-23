"""Account routes, database models and authentication protection."""
import hashlib
import hmac
import os
import secrets
import time
from datetime import datetime, timezone

from email_validator import EmailNotValidError, validate_email
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import LoginManager, UserMixin, current_user, login_required, login_user, logout_user
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix

db = SQLAlchemy()
csrf = CSRFProtect()
login_manager = LoginManager()
accounts = Blueprint('accounts', __name__)
DUMMY_HASH = generate_password_hash(secrets.token_hex(32), method='scrypt')


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(254), nullable=False, unique=True)
    password_hash = db.Column(db.String(512), nullable=False)


class ResumeAnalysis(db.Model):
    """Derived analysis data only; never store the uploaded PDF or extracted resume."""
    __tablename__ = 'resume_analysis_history'
    __table_args__ = (
        db.Index('ix_analysis_user_created', 'user_id', 'created_at', 'id'),
        db.CheckConstraint('score IS NULL OR (score >= 0 AND score <= 100)',
                           name='ck_analysis_score_range'),
        {'sqlite_autoincrement': True},
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    job_description = db.Column(db.Text, nullable=False)
    score = db.Column(db.Integer, nullable=True)
    matched_skills = db.Column(db.JSON, nullable=False)
    missing_skills = db.Column(db.JSON, nullable=False)
    ai_feedback = db.Column(db.Text, nullable=True)
    # UTC, stored without a timezone so SQLite and PostgreSQL behave identically.
    created_at = db.Column(db.DateTime, nullable=False,
                           default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    @property
    def result(self):
        return {'score': self.score, 'matched': self.matched_skills,
                'missing': self.missing_skills,
                'total': len(self.matched_skills) + len(self.missing_skills),
                'ai': self.ai_feedback}


class SkillRoadmap(db.Model):
    """A private snapshot of a study plan, independent of analysis deletion."""
    __tablename__ = 'skill_roadmap'
    __table_args__ = (
        db.Index('ix_roadmap_user_created', 'user_id', 'created_at', 'id'),
        db.CheckConstraint('hours_per_week >= 2 AND hours_per_week <= 20',
                           name='ck_roadmap_hours_range'),
        db.CheckConstraint('duration_weeks IN (2, 4, 6, 8, 12)',
                           name='ck_roadmap_duration'),
        {'sqlite_autoincrement': True},
    )
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    title = db.Column(db.String(120), nullable=False)
    skills = db.Column(db.JSON, nullable=False)
    level = db.Column(db.String(20), nullable=False)
    hours_per_week = db.Column(db.Integer, nullable=False)
    duration_weeks = db.Column(db.Integer, nullable=False)
    plan = db.Column(db.JSON, nullable=False)
    completed = db.Column(db.JSON, nullable=False, default=list)
    mode = db.Column(db.String(20), nullable=False, default='rule')
    created_at = db.Column(db.DateTime, nullable=False,
                           default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    @property
    def progress(self):
        from roadmap_generator import summary
        return summary(self.plan, self.completed)


class ResumeOptimization(db.Model):
    """Private derived report only: no uploads, resume text, or job descriptions."""
    __tablename__ = 'resume_optimization'
    __table_args__ = (
        db.Index('ix_optimization_user_created', 'user_id', 'created_at', 'id'),
        db.CheckConstraint('before_score IS NULL OR before_score BETWEEN 0 AND 100', name='ck_optimization_before'),
        db.CheckConstraint('after_score IS NULL OR after_score BETWEEN 0 AND 100', name='ck_optimization_after'),
        {'sqlite_autoincrement': True},
    )
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    source_format = db.Column(db.String(8), nullable=False)
    role = db.Column(db.String(120), nullable=True)
    mode = db.Column(db.String(20), nullable=False)
    keywords = db.Column(db.JSON, nullable=False)
    before_score = db.Column(db.Integer, nullable=True)
    after_score = db.Column(db.Integer, nullable=True)
    before_matched = db.Column(db.JSON, nullable=False)
    after_matched = db.Column(db.JSON, nullable=False)
    edit_count = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False,
                           default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))
    updated_at = db.Column(db.DateTime, nullable=False,
                           default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))


class RateBucket(db.Model):
    key = db.Column(db.String(64), primary_key=True)
    window = db.Column(db.BigInteger, nullable=False, index=True)
    count = db.Column(db.Integer, nullable=False)


def normalized_email(value):
    try:
        return validate_email(value.strip(), check_deliverability=False).normalized.casefold()
    except EmailNotValidError:
        return None


def limited(scope, limit):
    """Atomic, database-backed fixed-window limit shared by workers."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    window = int(time.time()) // 900
    ip = request.remote_addr or 'unknown'
    payload = f'{scope}:{window}:{ip}'.encode()
    key = hmac.new(current_app.config['SECRET_KEY'].encode(), payload, hashlib.sha256).hexdigest()
    insert = pg_insert if db.engine.dialect.name == 'postgresql' else sqlite_insert
    stmt = insert(RateBucket).values(key=key, window=window, count=1)
    stmt = stmt.on_conflict_do_update(
        index_elements=['key'], set_={'count': RateBucket.count + 1}
    ).returning(RateBucket.count)
    try:
        db.session.execute(delete(RateBucket).where(RateBucket.window < window - 1))
        count = db.session.execute(stmt).scalar_one()
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return count > limit


@login_manager.user_loader
def load_user(user_id):
    try:
        return db.session.get(User, int(user_id))
    except (ValueError, TypeError):
        return None


@accounts.route('/signup', methods=['GET', 'POST'])
def signup():
    if current_user.is_authenticated:
        return redirect(url_for('accounts.dashboard'))
    error = None
    name = ''
    email = ''
    if request.method == 'POST':
        if limited('signup', 8):
            return render_template('auth.html', mode='signup', error='Too many attempts. Try again in 15 minutes.', name='', email=''), 429
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        confirm = request.form.get('confirm', '')
        normalized = normalized_email(email)
        if not 1 <= len(name) <= 100:
            error = 'Enter a name of up to 100 characters.'
        elif not normalized or len(normalized) > 254:
            error = 'Enter a valid email address.'
        elif not 10 <= len(password) <= 128:
            error = 'Use a password between 10 and 128 characters.'
        elif password != confirm:
            error = 'Passwords do not match.'
        else:
            user = User(name=name, email=normalized,
                        password_hash=generate_password_hash(password, method='scrypt'))
            db.session.add(user)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                error = 'An account with that email already exists.'
            else:
                session.clear()
                login_user(user)
                return redirect(url_for('accounts.dashboard'))
    return render_template('auth.html', mode='signup', error=error, name=name, email=email)


@accounts.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('accounts.dashboard'))
    error = None
    email = ''
    if request.method == 'POST':
        if limited('login', 10):
            return render_template('auth.html', mode='login', error='Too many attempts. Try again in 15 minutes.', name='', email=''), 429
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        normalized = normalized_email(email)
        user = db.session.scalar(select(User).where(User.email == normalized)) if normalized else None
        valid = check_password_hash(user.password_hash if user else DUMMY_HASH, password) if len(password) <= 128 else False
        if not user or not valid:
            error = 'Invalid email or password.'
        else:
            session.clear()
            login_user(user)
            return redirect(url_for('accounts.dashboard'))
    return render_template('auth.html', mode='login', error=error, name='', email=email)


@accounts.route('/dashboard')
@login_required
def dashboard():
    owner = ResumeAnalysis.user_id == current_user.id
    total, average, highest = db.session.execute(
        select(func.count(ResumeAnalysis.id), func.avg(ResumeAnalysis.score),
               func.max(ResumeAnalysis.score)).where(owner)
    ).one()
    ordered = select(ResumeAnalysis).where(owner).order_by(
        ResumeAnalysis.created_at.desc(), ResumeAnalysis.id.desc())
    recent = db.session.scalars(ordered.limit(20)).all()
    latest = recent[0].score if recent else None
    per_page = 10
    page = max(1, min(request.args.get('page', 1, type=int),
                      max(1, (total + per_page - 1) // per_page)))
    history = db.paginate(ordered, page=page, per_page=per_page, error_out=False)
    roadmap_query = select(SkillRoadmap).where(SkillRoadmap.user_id == current_user.id)
    roadmap_count = db.session.scalar(select(func.count()).select_from(roadmap_query.subquery()))
    recent_roadmaps = db.session.scalars(roadmap_query.order_by(
        SkillRoadmap.created_at.desc(), SkillRoadmap.id.desc()).limit(3)).all()
    optimization_count = db.session.scalar(select(func.count(ResumeOptimization.id)).where(
        ResumeOptimization.user_id == current_user.id))
    return render_template('dashboard.html', history=history, total=total,
                           optimization_count=optimization_count,
                           roadmap_count=roadmap_count, recent_roadmaps=recent_roadmaps,
                           average=round(float(average), 1) if average is not None else None,
                           highest=highest, latest=latest, chart=list(reversed(recent)))


def owned_analysis_or_404(analysis_id):
    if not 1 <= analysis_id <= 2147483647:
        abort(404)
    return db.one_or_404(select(ResumeAnalysis).where(
        ResumeAnalysis.id == analysis_id, ResumeAnalysis.user_id == current_user.id))


@accounts.route('/analyses/<int:analysis_id>')
@login_required
def analysis_detail(analysis_id):
    analysis = owned_analysis_or_404(analysis_id)
    return render_template('analysis_detail.html', analysis=analysis, result=analysis.result)


@accounts.route('/analyses/<int:analysis_id>/delete', methods=['POST'])
@login_required
def delete_analysis(analysis_id):
    analysis = owned_analysis_or_404(analysis_id)
    db.session.delete(analysis)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.warning('Could not delete analysis %s', analysis_id)
        flash('Could not delete the analysis. Please try again.', 'error')
    else:
        flash('Analysis deleted.', 'success')
    return redirect(url_for('accounts.dashboard'), code=303)


@accounts.route('/logout', methods=['POST'])
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for('home'))


def setup_accounts(app):
    secret = os.environ.get('SECRET_KEY', '')
    if len(secret) < 32:
        raise RuntimeError('Set SECRET_KEY to a random value of at least 32 characters. See README.md.')
    production = os.environ.get('APP_ENV') == 'production'
    database = os.environ.get('DATABASE_URL', '')
    if production and not database.startswith(('postgres://', 'postgresql://', 'postgresql+psycopg://')):
        raise RuntimeError('Production requires a PostgreSQL DATABASE_URL.')
    if database.startswith('postgres://'):
        database = 'postgresql://' + database[len('postgres://'):]
    if database.startswith('postgresql://'):
        database = 'postgresql+psycopg://' + database[len('postgresql://'):]
    app.config.update(
        SECRET_KEY=secret,
        SQLALCHEMY_DATABASE_URI=database or 'sqlite:///resumelens.db',
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=production,
        MAX_FORM_MEMORY_SIZE=512 * 1024,
    )
    if os.environ.get('TRUST_PROXY_HOPS') == '1':
        # Enable only behind exactly one trusted proxy that overwrites forwarded headers.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=0, x_port=0, x_prefix=0)
    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = 'accounts.login'
    app.register_blueprint(accounts)

    @app.cli.command('init-db')
    def init_db():
        db.create_all()
        print('Database tables are ready.')

    @app.after_request
    def private_headers(response):
        if request.blueprint in ('accounts', 'roadmaps', 'tailor') or (request.endpoint == 'home' and
                (request.method == 'POST' or current_user.is_authenticated)):
            response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        return response
