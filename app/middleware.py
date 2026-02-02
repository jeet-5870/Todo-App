from flask import request, render_template
from flask_login import current_user
from .models import SystemSetting

def init_middlewares(app):
    @app.before_request
    def check_for_maintenance():
        if request.endpoint and 'static' in request.endpoint:
            return
        
        # Bypass for admin
        if current_user.is_authenticated and current_user.idname == 'admin_jeet':
            return
        
        # Public routes allowed during maintenance
        allowed = ['routes_bp.login', 'routes_bp.logout', 'routes_bp.verify']
        if request.endpoint in allowed:
            return

        setting = SystemSetting.query.first()
        if setting and setting.maintenance_mode:
            return render_template('maintenance.html'), 503