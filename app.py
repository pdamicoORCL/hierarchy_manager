"""Flask hierarchy manager. Run `flask --app app init-db` before first use."""
import csv
import hmac
import io
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path

import click
from flask import Flask, jsonify, redirect, render_template, request, send_file, session, url_for
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import update, text
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import HTTPException

from domain import diff, export_csv, import_csv, validate

db = SQLAlchemy()


class Hierarchy(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    revision = db.Column(db.Integer, nullable=False, default=1)
    nodes = db.Column(db.JSON, nullable=False)


class Change(db.Model):
    revision = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.String(40), nullable=False)
    actor = db.Column(db.String(200), nullable=False)
    changes = db.Column(db.JSON, nullable=False)


def create_app(config=None):
    app = Flask(__name__)
    url = os.environ.get('DATABASE_URL', 'sqlite:///hierarchy.db')
    if url.startswith(('postgres://', 'postgresql://')):
        url = 'postgresql+psycopg://' + url.split('://', 1)[1]
    app.config.update(SECRET_KEY=os.environ.get('SECRET_KEY') or secrets.token_hex(32),
                      SQLALCHEMY_DATABASE_URI=url, SQLALCHEMY_TRACK_MODIFICATIONS=False,
                      SQLALCHEMY_ENGINE_OPTIONS={'pool_pre_ping': True},
                      APP_USERNAME=os.environ.get('APP_USERNAME', 'admin'),
                      APP_PASSWORD=os.environ.get('APP_PASSWORD', ''),
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                      SESSION_COOKIE_SECURE=bool(os.environ.get('RENDER')),
                      MAX_CONTENT_LENGTH=5 * 1024 * 1024)
    if config:
        app.config.update(config)
    if os.environ.get('RENDER') and not all(os.environ.get(k) for k in
                                                       ('DATABASE_URL', 'SECRET_KEY', 'APP_PASSWORD')):
        raise RuntimeError('On Render, set DATABASE_URL, SECRET_KEY and APP_PASSWORD.')
    db.init_app(app)

    @app.before_request
    def protect():
        if request.endpoint in ('health', 'static'):
            return
        session.setdefault('csrf', secrets.token_urlsafe(32))
        if request.method in ('POST', 'PUT', 'DELETE', 'PATCH'):
            token = request.headers.get('X-CSRF-Token') or request.form.get('csrf', '')
            if not hmac.compare_digest(session['csrf'], token):
                return jsonify(error='Session expired. Reload the page and try again.'), 403
        if app.config['APP_PASSWORD'] and not session.get('user') and request.endpoint != 'login':
            if request.path.startswith('/api/'):
                return jsonify(error='Please sign in again.'), 401
            return redirect(url_for('login'))

    @app.after_request
    def headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; style-src 'self'; script-src 'self'; "
            "img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        if request.endpoint != 'static':
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.errorhandler(HTTPException)
    def http_error(error):
        if request.path.startswith('/api/'):
            return jsonify(error=error.description), error.code
        return error

    @app.get('/health')
    def health():
        try:
            db.session.execute(text('SELECT 1'))
            if not db.session.get(Hierarchy, 1):
                return jsonify(status='not_initialized'), 503
        except Exception:
            db.session.rollback()
            return jsonify(status='unavailable'), 503
        return jsonify(status='ok')

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        error = None
        if request.method == 'POST':
            user = request.form.get('username', '')
            password = request.form.get('password', '')
            if (hmac.compare_digest(user.encode(), app.config['APP_USERNAME'].encode()) and
                    hmac.compare_digest(password.encode(), app.config['APP_PASSWORD'].encode())):
                session.clear()
                session.update(user=user, csrf=secrets.token_urlsafe(32))
                return redirect(url_for('index'))
            error = 'Username or password is incorrect.'
        return render_template('login.html', error=error)

    @app.post('/logout')
    def logout():
        session.clear()
        return redirect(url_for('login'))

    @app.get('/')
    def index():
        return render_template('index.html', user=session.get('user', 'Local developer'),
                               auth=bool(app.config['APP_PASSWORD']))

    @app.get('/api/state')
    def get_state():
        current = db.get_or_404(Hierarchy, 1)
        return jsonify(nodes=validate(current.nodes), revision=current.revision)

    @app.put('/api/state')
    def save_state():
        body = request.get_json()
        if not isinstance(body, dict) or type(body.get('revision')) is not int:
            return jsonify(error='A numeric revision and node list are required.'), 400
        current = db.get_or_404(Hierarchy, 1)
        if current.revision != body['revision']:
            return jsonify(error='Someone saved a newer revision. Export your draft, then reload to reconcile.'), 409
        try:
            nodes = validate(body.get('nodes'))
        except ValueError as error:
            return jsonify(error=str(error)), 400
        before = validate(current.nodes)
        changes = diff(before, nodes)
        if not changes:
            return jsonify(revision=current.revision, nodes=before)
        new_revision = current.revision + 1
        result = db.session.execute(update(Hierarchy).where(
            Hierarchy.id == 1, Hierarchy.revision == body['revision']).values(
                nodes=nodes, revision=new_revision).execution_options(synchronize_session=False))
        if result.rowcount != 1:
            db.session.rollback()
            return jsonify(error='A newer revision was saved. Export your draft, then reload.'), 409
        db.session.add(Change(revision=new_revision, timestamp=datetime.now(timezone.utc).isoformat(),
                              actor=session.get('user', 'Local developer'), changes=changes))
        db.session.commit()
        return jsonify(nodes=nodes, revision=new_revision)

    @app.post('/api/import')
    def preview_import():
        body = request.get_json()
        if not isinstance(body, dict) or not isinstance(body.get('csv'), str):
            return jsonify(error='Provide CSV text and the current draft nodes.'), 400
        try:
            nodes = import_csv(body['csv'], body.get('nodes'), mode=body.get('mode', 'merge'))
        except (ValueError, csv.Error) as error:
            return jsonify(error=str(error)), 400
        return jsonify(nodes=nodes)

    @app.post('/api/export')
    def export():
        body = request.get_json()
        try:
            nodes = validate(body.get('nodes') if isinstance(body, dict) else None)
        except ValueError as error:
            return jsonify(error=str(error)), 400
        if body.get('format') == 'json':
            import json
            payload = json.dumps({'schema': 2, 'nodes': nodes}, indent=2)
            extension, mime = 'json', 'application/json'
        else:
            payload, extension, mime = export_csv(nodes), 'csv', 'text/csv'
        return send_file(io.BytesIO(payload.encode('utf-8')), mimetype=mime,
                         as_attachment=True, download_name=f'hierarchy.{extension}')

    @app.get('/api/history')
    def history():
        events = db.session.execute(db.select(Change).order_by(Change.revision.desc()).limit(100)).scalars()
        return jsonify(events=[dict(revision=e.revision, timestamp=e.timestamp,
                                    actor=e.actor, changes=e.changes) for e in events])

    @app.get('/api/example.csv')
    def download_example():
        return send_file(Path(app.root_path, 'data/parent_child_example.csv'),
                         mimetype='text/csv', as_attachment=True,
                         download_name='parent_child_example.csv')

    @app.cli.command('init-db')
    def init_db():
        """Create first-version tables and seed only a completely uninitialized database."""
        db.create_all()
        if not db.session.get(Hierarchy, 1):
            sample = Path(app.root_path, 'data/sample.csv').read_text()
            db.session.add(Hierarchy(id=1, revision=1, nodes=import_csv(sample, [])))
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                if not db.session.get(Hierarchy, 1):
                    raise
            click.echo('Hierarchy initialized with sample data.')
        else:
            click.echo('Existing hierarchy preserved.')
    return app


app = create_app()
