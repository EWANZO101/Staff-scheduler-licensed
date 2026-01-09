"""
License Validation Module for Staff Scheduler

This module validates the software license on startup and periodically.
"""
import os
import json
import hashlib
import requests
from datetime import datetime, timedelta
from functools import wraps
from flask import current_app, flash, redirect, url_for, render_template

# License server URL - change this to your license manager URL
LICENSE_SERVER = os.environ.get('LICENSE_SERVER', 'http://localhost:5010')

# Cache license validation
_license_cache = {
    'valid': False,
    'license': None,
    'checked_at': None,
    'error': None
}


def get_hardware_id():
    """Generate a hardware ID for this server"""
    import platform
    import uuid
    
    # Combine various system identifiers
    data = f"{platform.node()}-{platform.system()}-{platform.machine()}-{uuid.getnode()}"
    return hashlib.sha256(data.encode()).hexdigest()[:32]


def get_license_key():
    """Get license key from environment or config file"""
    # Try environment variable first
    key = os.environ.get('LICENSE_KEY')
    if key:
        return key.strip().upper()
    
    # Try license file
    license_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'license.key')
    if os.path.exists(license_file):
        with open(license_file, 'r') as f:
            return f.read().strip().upper()
    
    return None


def validate_license(force=False):
    """
    Validate license with the license server
    
    Returns dict with:
        - valid: bool
        - license: dict or None
        - error: str or None
    """
    global _license_cache
    
    # Check cache (valid for 1 hour)
    if not force and _license_cache['checked_at']:
        cache_age = datetime.utcnow() - _license_cache['checked_at']
        if cache_age < timedelta(hours=1):
            return _license_cache
    
    license_key = get_license_key()
    
    if not license_key:
        _license_cache = {
            'valid': False,
            'license': None,
            'checked_at': datetime.utcnow(),
            'error': 'No license key found. Please set LICENSE_KEY environment variable or create a license.key file.'
        }
        return _license_cache
    
    try:
        # Get domain from request if available
        domain = os.environ.get('LICENSE_DOMAIN', '')
        
        response = requests.post(
            f'{LICENSE_SERVER}/api/validate',
            json={
                'license_key': license_key,
                'domain': domain,
                'hardware_id': get_hardware_id()
            },
            timeout=10
        )
        
        data = response.json()
        
        if response.status_code == 200 and data.get('valid'):
            _license_cache = {
                'valid': True,
                'license': data.get('license'),
                'checked_at': datetime.utcnow(),
                'error': None
            }
        else:
            _license_cache = {
                'valid': False,
                'license': None,
                'checked_at': datetime.utcnow(),
                'error': data.get('error', 'License validation failed')
            }
        
    except requests.exceptions.ConnectionError:
        # Can't reach license server - use cached result if available
        if _license_cache['license']:
            # Allow grace period if previously valid
            _license_cache['error'] = 'Cannot reach license server (using cached license)'
        else:
            _license_cache = {
                'valid': False,
                'license': None,
                'checked_at': datetime.utcnow(),
                'error': 'Cannot connect to license server'
            }
    
    except Exception as e:
        _license_cache = {
            'valid': False,
            'license': None,
            'checked_at': datetime.utcnow(),
            'error': f'License validation error: {str(e)}'
        }
    
    return _license_cache


def activate_license():
    """Activate license on this server"""
    license_key = get_license_key()
    
    if not license_key:
        return {'success': False, 'error': 'No license key'}
    
    try:
        response = requests.post(
            f'{LICENSE_SERVER}/api/activate',
            json={
                'license_key': license_key,
                'domain': os.environ.get('LICENSE_DOMAIN', ''),
                'hardware_id': get_hardware_id(),
                'server_info': {
                    'python': os.sys.version,
                    'platform': os.sys.platform,
                }
            },
            timeout=10
        )
        
        return response.json()
    
    except Exception as e:
        return {'success': False, 'error': str(e)}


def get_license_info():
    """Get current license information"""
    result = validate_license()
    return result.get('license')


def is_feature_enabled(feature):
    """Check if a feature is enabled in the current license"""
    license_info = get_license_info()
    
    if not license_info:
        return False
    
    features = license_info.get('features', {})
    return features.get(feature, False)


def get_max_users():
    """Get maximum users allowed by license"""
    license_info = get_license_info()
    
    if not license_info:
        return 0
    
    return license_info.get('max_users', 0)


def license_required(f):
    """Decorator to require valid license"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        result = validate_license()
        
        if not result['valid']:
            return render_template('errors/license_error.html', error=result['error']), 403
        
        return f(*args, **kwargs)
    
    return decorated_function


def feature_required(feature):
    """Decorator to require a specific feature"""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not is_feature_enabled(feature):
                flash(f'This feature requires a license upgrade.', 'error')
                return redirect(url_for('main.dashboard'))
            
            return f(*args, **kwargs)
        return decorated_function
    return decorator


def check_user_limit():
    """Check if adding more users would exceed license limit"""
    from app.models import User
    
    max_users = get_max_users()
    
    if max_users == 0:  # Unlimited
        return True
    
    current_users = User.query.filter_by(is_active=True).count()
    return current_users < max_users


# Context processor for templates
def license_context():
    """Add license info to template context"""
    result = validate_license()
    
    return {
        'license_valid': result['valid'],
        'license_info': result.get('license'),
        'license_error': result.get('error'),
    }
