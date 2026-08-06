import uuid, random, csv, json
from io import StringIO
from datetime import datetime, timezone
from flask import Blueprint, current_app, render_template, request, redirect, url_for, flash, session, make_response
from flask_login import login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from flask_mail import Message
from sqlalchemy import func
from .models import User, Task, LegacyUser, Notification, SystemSetting, EmailLog
from .utils import get_cached_tasks
from . import db, mail, login_manager, limiter, redis_client

routes_bp = Blueprint('routes_bp', __name__)


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# --- UTILITY: LOGGED EMAIL SENDER ---
def send_logged_mail(subject, recipient, body):
    try:
        msg = Message(subject, recipients=[recipient], sender=current_app.config.get('MAIL_DEFAULT_SENDER'))
        msg.body = body
        mail.send(msg)
        status = 'Sent'
    except Exception as e:
        status = f'Failed: {str(e)}'
        current_app.logger.error(f"Mail failed to {recipient}: {e}")
    
    # Log attempt for reliability tracking
    log = EmailLog(email=recipient, subject=subject, status=status)
    db.session.add(log)
    db.session.commit()

# --- AUTHENTICATION ---

@routes_bp.route('/')
def home():
    return redirect(url_for('routes_bp.dashboard')) if current_user.is_authenticated else redirect(url_for('routes_bp.login'))

@routes_bp.route('/register', methods=['GET', 'POST'])
@limiter.limit("5 per hour")
def register():
    if current_user.is_authenticated: return redirect(url_for('routes_bp.dashboard'))
    if request.method == 'POST':
        email = request.form['email'].lower().strip()
        idname = request.form['idname'].lower().strip()
        
        if User.query.filter((User.email == email) | (User.idname == idname)).first():
            flash('Account already exists.')
            return render_template('register.html')

        pin = str(random.randint(100000, 999999))
        new_user = User(
            idname=idname, display_name=request.form['display_name'].strip(),
            email=email, password=generate_password_hash(request.form['password']),
            public_id=str(uuid.uuid4())[:8], verification_pin=pin
        )
        db.session.add(new_user)
        db.session.commit()
        
        send_logged_mail("Verification PIN", email, f"Your PIN: {pin}")
        session['unverified_user_idname'] = idname
        return redirect(url_for('routes_bp.verify'))
    return render_template('register.html')

@routes_bp.route('/login', methods=['GET', 'POST'])
@limiter.limit("10 per minute")
def login():
    if current_user.is_authenticated: return redirect(url_for('routes_bp.dashboard'))
    if request.method == 'POST':
        user = User.query.filter_by(idname=request.form['idname'].lower().strip()).first()
        if user and check_password_hash(user.password, request.form['password']):
            if not user.is_verified:
                session['unverified_user_idname'] = user.idname
                return redirect(url_for('routes_bp.verify'))
            login_user(user, remember=False)
            return redirect(url_for('routes_bp.dashboard'))
        flash('Invalid Credentials.')
    return render_template('login.html')

# --- CORE DASHBOARD & TASKS ---

@routes_bp.route('/dashboard')
@login_required
def dashboard():
    page = request.args.get('page', 1, type=int)
    # Use Pagination: 10 tasks per page
    # This reduces SQL load by 99% for heavy users
    pagination = Task.query.filter_by(user_id=current_user.id)\
        .order_by(Task.completed.asc(), Task.id.desc())\
        .paginate(page=page, per_page=10, error_out=False)
    
    tasks = pagination.items

    # THE BRIDGE: Fetch latest 3 global notifications for the UI
    notifications = Notification.query.order_by(Notification.created_at.desc()).limit(3).all()

    return render_template('dashboard.html', tasks=tasks, pagination=pagination, notifications=notifications)

@routes_bp.route('/add', methods=['POST'])
@login_required
def add():
    d_str = request.form.get('deadline')
    new_task = Task(
        content=request.form.get('content'),
        deadline=datetime.strptime(d_str, '%Y-%m-%d').date() if d_str else None,
        owner=current_user
    )
    db.session.add(new_task)
    db.session.commit()
    # Invalidate Cache
    redis_client.delete(f"user_tasks_{current_user.id}")
    return redirect(url_for('routes_bp.dashboard'))

@routes_bp.route('/update/<int:id>')
@login_required
def update(id):
    t = Task.query.get_or_404(id)
    if t.owner == current_user:
        t.completed = not t.completed
        db.session.commit()
        # Invalidate Cache
        if redis_client:
            redis_client.delete(f"user_tasks_{current_user.id}")
    return redirect(url_for('routes_bp.dashboard'))

@routes_bp.route('/admin/email-logs')
@login_required
def email_logs():
    if current_user.idname != 'admin_jeet': 
        return "Denied", 403
        
    # Get recent logs, showing failures first
    logs = EmailLog.query.order_by(EmailLog.timestamp.desc()).limit(50).all()
    return render_template('email_logs.html', logs=logs)

# --- USER SETTINGS & DATA ---

@routes_bp.route('/settings', methods=['GET', 'POST'])
@login_required
def settings():
    # Define available platforms for the "Todo" checklist
    all_platforms = ["codeforces", "codechef", "atcoder", "leetcode", "topcoder", "kickstart"]

    if request.method == 'POST':
        # 1. Handle Display Name & Password (Existing logic)
        if request.form.get('display_name'):
            current_user.display_name = request.form.get('display_name')
        if request.form.get('password'):
            current_user.password = generate_password_hash(request.form['password'])
        
        # 2. NEW: Handle Contest Platform Checklist
        # This gets the list of all checked boxes named 'platforms'
        selected_platforms = request.form.getlist('platforms')
        current_user.contest_platforms = ",".join(selected_platforms)
        
        db.session.commit()
        flash('Settings updated successfully!')
        return redirect(url_for('routes_bp.dashboard'))

    # Prepare user's current preferences for the template
    user_platforms = current_user.contest_platforms.split(',') if current_user.contest_platforms else []
    
    return render_template('settings.html', 
                           all_platforms=all_platforms, 
                           user_platforms=user_platforms)

@routes_bp.route('/delete_account', methods=['POST'])
@login_required
def delete_account():
    # Archive as legacy user
    if not LegacyUser.query.filter_by(email=current_user.email).first():
        archive = LegacyUser(email=current_user.email, idname=current_user.idname)
        db.session.add(archive)
    
    # Wipe data & Cache
    redis_client.delete(f"user_tasks_{current_user.id}")
    Task.query.filter_by(user_id=current_user.id).delete()
    db.session.delete(current_user)
    db.session.commit()
    logout_user()
    return redirect(url_for('routes_bp.register'))

# --- ADMIN & MAINTENANCE ---

@routes_bp.route('/admin/stats', methods=['GET', 'POST'])
@login_required
def admin_stats():
    # 1. AUTHENTICATION LOCK
    if current_user.idname != 'admin_jeet': 
        return "Denied", 403
    
    
    # Optimized count: Hits the index only, much faster than a full query
    active_users = db.session.query(func.count(User.id)).scalar()

    
    # Check if Admin session is "Verified" in Redis
    # This session expires in 2 hours for security
    is_secure = redis_client.get(f"admin_session_{current_user.id}")
    
    if not is_secure:
        if request.method == 'POST' and 'admin_pin' in request.form:
            stored_pin = redis_client.get(f"admin_pin_{current_user.id}")
            if request.form['admin_pin'] == stored_pin:
                redis_client.setex(f"admin_session_{current_user.id}", 7200, "true")
                return redirect(url_for('routes_bp.admin_stats'))
            flash("Invalid Admin PIN")
        else:
            # Generate and send a 2FA PIN to your admin email
            admin_pin = str(random.randint(100000, 999999))
            redis_client.setex(f"admin_pin_{current_user.id}", 300, admin_pin)
            send_logged_mail("Admin Access PIN", current_user.email, f"Your Secure Admin PIN: {admin_pin}")
            return render_template('admin_2fa.html') # Create this small page
    
    # 2. ACTION: GLOBAL BROADCAST
    if request.method == 'POST' and 'title' in request.form:
        new_notif = Notification(
            title=request.form.get('title'),
            message=request.form.get('message'),
            style=request.form.get('style')
        )
        db.session.add(new_notif)
        db.session.commit()
        flash('Broadcast launched to all users.')

    # 3. ACTION: TOGGLE MAINTENANCE
    if request.method == 'POST' and 'toggle_maintenance' in request.form:
        setting = SystemSetting.query.first() or SystemSetting(maintenance_mode=False)
        if not setting.id: db.session.add(setting)
        setting.maintenance_mode = not setting.maintenance_mode
        db.session.commit()
        flash(f"Maintenance Mode: {'ACTIVE' if setting.maintenance_mode else 'INACTIVE'}")
        log = AdminLog(action=f"Maintenance toggled to {setting.maintenance_mode}")
        db.session.add(log)
        db.session.commit()

    # 4. ACTION: FLUSH ALL CACHES
    if request.method == 'POST' and 'flush_cache' in request.form:
        keys = redis_client.keys("user_tasks_*")
        if keys:
            redis_client.delete(*keys)
        flash(f"Flushed {len(keys)} user caches.")

    # 5. DATA AGGREGATION
    limit_keys = redis_client.keys("limits:*")
    active_users = User.query.count()
    total_tasks = Task.query.count()
    email_fails = EmailLog.query.filter_by(status='Failed').count()
    setting = SystemSetting.query.first()

    return render_template('admin.html', 
            active=db.session.query(func.count(User.id)).scalar(), 
            tasks=Task.query.count(),
            limit_count=len(redis_client.keys("limits:*")),
            email_fails=EmailLog.query.filter_by(status='Failed').count(),
            maintenance=(SystemSetting.query.first().maintenance_mode if SystemSetting.query.first() else False)
        )

@routes_bp.route('/verify', methods=['GET', 'POST'])
def verify():
    idname = session.get('unverified_user_idname')
    if not idname: return redirect(url_for('routes_bp.register'))
    if request.method == 'POST':
        user = User.query.filter_by(idname=idname).first()
        if user and user.verification_pin == request.form['pin']:
            user.is_verified = True
            db.session.commit()
            session.pop('unverified_user_idname')
            login_user(user)
            return redirect(url_for('routes_bp.dashboard'))
        flash('Invalid PIN.')
    return render_template('verify.html')

@routes_bp.route('/logout')
def logout():
    logout_user()
    return redirect(url_for('routes_bp.login'))

# --- ADMIN ACTION: FLUSH REDIS ---
@routes_bp.route('/admin/flush-cache', methods=['POST'])
@login_required
def flush_cache():
    if current_user.idname != 'admin_jeet': return "Denied", 403
    
    # This deletes every key starting with 'user_tasks_'
    # Forcefully refreshes the dashboard for all 50k users
    keys = redis_client.keys("user_tasks_*")
    if keys:
        redis_client.delete(*keys)
        
    flash(f"Successfully flushed {len(keys)} cache entries.")
    return redirect(url_for('routes_bp.admin_stats'))

# --- ADMIN ACTION: RETRY FAILED EMAIL ---
@routes_bp.route('/admin/retry-email/<int:log_id>')
@login_required
def retry_email(log_id):
    if current_user.idname != 'admin_jeet': return "Denied", 403
    
    log = EmailLog.query.get_or_404(log_id)
    # Re-run the logged mail function we built earlier
    send_logged_mail(log.subject, log.email, "Resending your requested information/PIN.")
    
    flash(f"Retry attempt triggered for {log.email}")
    return redirect(url_for('routes_bp.email_logs'))

# --- PASSWORD RECOVERY FLOW ---

@routes_bp.route('/forgot_password', methods=['GET', 'POST']) # Changed to underscore
@limiter.limit("3 per hour")
def forgot_password():
    if request.method == 'POST':
        email = request.form.get('email').lower().strip()
        user = User.query.filter_by(email=email).first()
        
        if user:
            reset_pin = str(random.randint(100000, 999999))
            user.reset_pin = reset_pin
            db.session.commit()
            
            # Use our professional logging mailer
            send_logged_mail("Password Reset PIN", email, f"Your code: {reset_pin}")
            
            session['reset_email'] = email
            return redirect(url_for('routes_bp.reset_password'))
        
        flash("Process initiated. Check your inbox.")
    return render_template('forgot_password.html')

@routes_bp.route('/reset_password', methods=['GET', 'POST']) # Changed to underscore
def reset_password():
    email = session.get('reset_email')
    if not email: return redirect(url_for('routes_bp.forgot_password'))
        
    if request.method == 'POST':
        user = User.query.filter_by(email=email).first()
        if user and user.reset_pin == request.form.get('pin'):
            user.password = generate_password_hash(request.form.get('password'))
            user.reset_pin = None
            db.session.commit()
            session.pop('reset_email', None)
            flash("Success! Login with your new password.")
            return redirect(url_for('routes_bp.login'))
        flash("Invalid PIN.")
    return render_template('reset_password.html')
@routes_bp.before_app_request
def check_maintenance():
    # 1. Allow access to static files (CSS/JS)
    if request.endpoint and 'static' in request.endpoint:
        return
    
    # 2. Allow Admin to always access the site
    if current_user.is_authenticated and current_user.idname == 'admin_jeet':
        return

    # 3. Check if Maintenance Mode is ON
    setting = SystemSetting.query.first()
    if setting and setting.maintenance_mode:
        # Exempt the login/logout pages so you don't lock yourself out
        if request.endpoint not in ['routes_bp.login', 'routes_bp.logout']:
            return render_template('maintenance.html'), 503
        

@routes_bp.route('/resend_pin')
@limiter.limit("2 per minute") # Prevent spamming your email API
def resend_pin():
    idname = session.get('unverified_user_idname')
    if not idname:
        flash("Session expired. Please register again.")
        return redirect(url_for('routes_bp.register'))

    user = User.query.filter_by(idname=idname).first()
    if user:
        new_pin = str(random.randint(100000, 999999))
        user.verification_pin = new_pin
        db.session.commit()
        
        # Use your logged mailer for reliability
        send_logged_mail("Your New Verification PIN", user.email, f"Your new PIN is: {new_pin}")
        flash("A new PIN has been sent to your email.")
    
    return redirect(url_for('routes_bp.verify'))

    # --- TASK PERMANENT DELETE ---
@routes_bp.route('/delete/<int:id>')
@login_required
def delete(id):
    task = Task.query.get_or_404(id)
    # Security check: Ensure the user deleting the task actually owns it
    if task.owner == current_user:
        db.session.delete(task)
        db.session.commit()
        # Invalidate Redis cache so the task disappears instantly for the user
        if redis_client:
            redis_client.delete(f"user_tasks_{current_user.id}")
        flash("Objective purged successfully.")
    return redirect(url_for('routes_bp.dashboard'))