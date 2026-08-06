from . import db
from flask_login import UserMixin
from datetime import datetime, timezone

# Pivot table for Notifications Dismissal
notification_reads = db.Table('notification_reads',
    db.Column('user_id', db.Integer, db.ForeignKey('user.id')),
    db.Column('notification_id', db.Integer, db.ForeignKey('notification.id'))
)

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(50), unique=True)
    idname = db.Column(db.String(50), unique=True, nullable=False, index=True) # Indexed
    display_name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True) # Indexed
    password = db.Column(db.String(200), nullable=False)
    is_verified = db.Column(db.Boolean, default=False)
    verification_pin = db.Column(db.String(6))
    reset_pin = db.Column(db.String(6), nullable=True)
    tasks = db.relationship('Task', backref='owner', lazy=True)
    read_notifications = db.relationship('Notification', secondary=notification_reads, backref='readers')
    contest_platforms = db.Column(db.String(200), default="codeforces,codechef,atcoder")

class LegacyUser(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    idname = db.Column(db.String(50), nullable=False)
    archived_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

class Task(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    content = db.Column(db.String(200), nullable=False)
    deadline = db.Column(db.Date, nullable=True)
    completed = db.Column(db.Boolean, default=False, index=True) # Indexed
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True) # Indexed

class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100), nullable=False)
    message = db.Column(db.String(500), nullable=False)
    style = db.Column(db.String(20), default='blue')
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

class SystemSetting(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    maintenance_mode = db.Column(db.Boolean, default=False)

class EmailLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120))
    subject = db.Column(db.String(100))
    status = db.Column(db.String(20), index=True) # Indexed
    timestamp = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), index=True) # Indexed

class AdminLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    action = db.Column(db.String(200))
    timestamp = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))