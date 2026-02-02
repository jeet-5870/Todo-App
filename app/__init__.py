import os
import redis
from datetime import timedelta
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_mail import Mail
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect
from dotenv import load_dotenv

load_dotenv()

# Initialize extensions globally
db = SQLAlchemy()
mail = Mail()
csrf = CSRFProtect()
login_manager = LoginManager()
limiter = Limiter(key_func=get_remote_address)
redis_client = None

def create_app():
    global redis_client
    flask_app = Flask(__name__)

    remote_db = os.getenv('DATABASE_URL')
    redis_url = os.getenv('REDIS_URL')

    if not remote_db or not redis_url:
        raise ValueError("FATAL: DATABASE_URL and REDIS_URL are required.")

    if remote_db.startswith("postgres://"):
        remote_db = remote_db.replace("postgres://", "postgresql://", 1)

    redis_client = redis.from_url(redis_url, decode_responses=True)

    flask_app.config.update(
        SECRET_KEY=os.getenv('SECRET_KEY', 'prod-secret-2026'),
        SQLALCHEMY_DATABASE_URI=remote_db,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SQLALCHEMY_ENGINE_OPTIONS={
            "pool_size": 15,
            "max_overflow": 25,
            "pool_timeout": 30,
            "pool_recycle": 1800,
        },
        RATELIMIT_STORAGE_URI=redis_url,
        RATELIMIT_STRATEGY="fixed-window",
        REMEMBER_COOKIE_DURATION=timedelta(days=30),
        MAIL_SERVER='smtp.gmail.com',
        MAIL_PORT=587,
        MAIL_USE_TLS=True,
        MAIL_USERNAME=os.getenv('EMAIL_USER'),
        MAIL_PASSWORD=os.getenv('EMAIL_PASS'),
        MAIL_DEFAULT_SENDER=os.getenv('EMAIL_USER')
    )

    db.init_app(flask_app)
    mail.init_app(flask_app)
    csrf.init_app(flask_app)
    limiter.init_app(flask_app)
    login_manager.init_app(flask_app)
    login_manager.login_view = 'routes_bp.login'

    # --- THE FIX: IMPORT ROUTES ONLY AFTER EXTENSIONS ARE READY ---
    from .routes import routes_bp
    flask_app.register_blueprint(routes_bp)

    with flask_app.app_context():
        db.create_all()

    return flask_app