"""FixMyCampus Flask application factory and configuration."""

from __future__ import annotations

import os
from pathlib import Path

from flask import Flask, flash, redirect, render_template, url_for
from flask_login import LoginManager, current_user, logout_user
from flask_wtf.csrf import CSRFProtect

from models import Notification, User, db
from routes.admin import admin_bp, reports_bp
from routes.shared import auth_bp, notifications_bp, uploads_bp
from routes.staff import staff_bp
from routes.student import student_bp
from seed import seed_initial_data

BASE_DIR = Path(__file__).resolve().parent

login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message_category = "warning"
csrf = CSRFProtect()


class Config:
    """Default Flask configuration using SQLite and private uploads directory."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "fixmycampus-dev-secret-change-me")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{BASE_DIR / 'instance' / 'fixmycampus.db'}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    UPLOAD_FOLDER = str(BASE_DIR / "uploads")
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024
    WTF_CSRF_ENABLED = True


class TestConfig(Config):
    """Isolated in-memory testing configuration."""

    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"


def create_app(config_class: type[Config] = Config, *, auto_seed: bool = True) -> Flask:
    """Create and configure the FixMyCampus Flask application."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    @login_manager.user_loader
    def load_user(user_id: str) -> User | None:
        return db.session.get(User, int(user_id))

    @app.context_processor
    def inject_unread_notifications() -> dict[str, int]:
        if current_user.is_authenticated:
            count = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
            return {"unread_notifications_count": count}
        return {"unread_notifications_count": 0}

    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(staff_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(uploads_bp)

    @app.before_request
    def enforce_active_session():
        if current_user.is_authenticated and not current_user.is_active:
            logout_user()
            flash("Your account has been deactivated. Please contact an administrator.", "danger")
            return redirect(url_for("auth.login"))
        return None

    @app.after_request
    def add_no_cache_headers(response):
        if current_user.is_authenticated:
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    @app.errorhandler(403)
    def forbidden(_err: Exception):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_err: Exception):
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def file_too_large(_err: Exception):
        return render_template("errors/413.html"), 413

    with app.app_context():
        db.create_all()
        if auto_seed:
            seed_initial_data()

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host="127.0.0.1", port=5050, debug=True)
