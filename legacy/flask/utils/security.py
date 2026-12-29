"""Security utilities for rate limiting, validation, and CSRF protection."""
from __future__ import annotations

import functools
import hashlib
import hmac
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, Optional

from flask import current_app, request, session, abort, jsonify
from werkzeug.exceptions import TooManyRequests


# Rate limiting storage (in production, use Redis or similar)
_rate_limit_storage: Dict[str, list] = defaultdict(list)
_failed_attempts: Dict[str, Dict[str, Any]] = defaultdict(dict)

# Input validation patterns
VALIDATION_PATTERNS = {
    'email': re.compile(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'),
    'aadhaar': re.compile(r'^\d{12}$'),
    'epic': re.compile(r'^[A-Za-z]{3}\d{7}$'),
    'mobile': re.compile(r'^\d{10}$'),
    'candidate_id': re.compile(r'^[A-Z0-9_-]{3,20}$'),
    'registration_id': re.compile(r'^VOTER-\d+-[A-Z0-9]+$'),
    'hash': re.compile(r'^[a-f0-9]{64}$'),
    'wallet_address': re.compile(r'^[a-f0-9]{64}$'),
}

# Security configuration
SECURITY_CONFIG = {
    'max_login_attempts': 5,
    'lockout_duration_minutes': 15,
    'csrf_token_expiry_hours': 2,
    'rate_limit_cleanup_interval': 300,  # 5 minutes
}


def rate_limit(max_requests: int, window_seconds: int, per_ip: bool = True):
    """Rate limiting decorator."""
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            # Determine the key for rate limiting
            if per_ip:
                key = f"{request.remote_addr}:{request.endpoint}"
            else:
                key = f"global:{request.endpoint}"
            
            now = time.time()
            window_start = now - window_seconds
            
            # Clean old entries
            _rate_limit_storage[key] = [
                timestamp for timestamp in _rate_limit_storage[key]
                if timestamp > window_start
            ]
            
            # Check if limit exceeded
            if len(_rate_limit_storage[key]) >= max_requests:
                current_app.logger.warning(
                    f"Rate limit exceeded for {key}: {len(_rate_limit_storage[key])} requests"
                )
                return jsonify({
                    "error": "Too many requests. Please try again later.",
                    "retry_after": int(window_seconds)
                }), 429
            
            # Record this request
            _rate_limit_storage[key].append(now)
            
            return func(*args, **kwargs)
        return wrapper
    return decorator


def login_attempt_limiter(identifier: str) -> bool:
    """Check if login attempts are within limits."""
    now = datetime.now()
    
    if identifier in _failed_attempts:
        attempts_data = _failed_attempts[identifier]
        
        # Check if currently locked out
        if 'locked_until' in attempts_data:
            if now < attempts_data['locked_until']:
                return False
            else:
                # Lockout expired, reset
                del _failed_attempts[identifier]
    
    return True


def record_failed_login(identifier: str) -> Dict[str, Any]:
    """Record a failed login attempt and return lockout info."""
    now = datetime.now()
    
    if identifier not in _failed_attempts:
        _failed_attempts[identifier] = {'count': 0, 'first_attempt': now}
    
    _failed_attempts[identifier]['count'] += 1
    _failed_attempts[identifier]['last_attempt'] = now
    
    # Check if lockout needed
    if _failed_attempts[identifier]['count'] >= SECURITY_CONFIG['max_login_attempts']:
        lockout_until = now + timedelta(minutes=SECURITY_CONFIG['lockout_duration_minutes'])
        _failed_attempts[identifier]['locked_until'] = lockout_until
        
        current_app.logger.warning(
            f"Account locked for {identifier} until {lockout_until}"
        )
        
        return {
            'locked': True,
            'locked_until': lockout_until,
            'attempts': _failed_attempts[identifier]['count']
        }
    
    return {
        'locked': False,
        'attempts': _failed_attempts[identifier]['count'],
        'remaining': SECURITY_CONFIG['max_login_attempts'] - _failed_attempts[identifier]['count']
    }


def clear_failed_login_attempts(identifier: str) -> None:
    """Clear failed login attempts for successful login."""
    if identifier in _failed_attempts:
        del _failed_attempts[identifier]


def generate_csrf_token() -> str:
    """Generate CSRF token for session."""
    if 'csrf_token' not in session or is_csrf_token_expired():
        token_data = f"{session.get('user_id', 'anonymous')}:{time.time()}:{current_app.secret_key}"
        session['csrf_token'] = hashlib.sha256(token_data.encode()).hexdigest()
        session['csrf_token_created'] = time.time()
    
    return session['csrf_token']


def is_csrf_token_expired() -> bool:
    """Check if CSRF token has expired."""
    if 'csrf_token_created' not in session:
        return True
    
    created = session['csrf_token_created']
    expiry_seconds = SECURITY_CONFIG['csrf_token_expiry_hours'] * 3600
    
    return time.time() - created > expiry_seconds


def validate_csrf_token(token: str) -> bool:
    """Validate CSRF token."""
    if not token or 'csrf_token' not in session:
        return False
    
    if is_csrf_token_expired():
        return False
    
    return hmac.compare_digest(session['csrf_token'], token)


def require_csrf_token(func: Callable) -> Callable:
    """Decorator to require CSRF token for POST requests."""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        if request.method in ['POST', 'PUT', 'PATCH', 'DELETE']:
            token = request.headers.get('X-CSRF-Token') or request.form.get('csrf_token')
            
            if not validate_csrf_token(token):
                current_app.logger.warning(
                    f"CSRF token validation failed for {request.endpoint}"
                )
                return jsonify({"error": "Invalid or missing CSRF token"}), 403
        
        return func(*args, **kwargs)
    return wrapper


def sanitize_input(value: str, max_length: int = 1000) -> str:
    """Sanitize input string to prevent XSS and injection attacks."""
    if not isinstance(value, str):
        return ""
    
    # Truncate to max length
    value = value[:max_length]
    
    # Remove null bytes
    value = value.replace('\x00', '')
    
    # Basic HTML entity encoding for XSS prevention
    value = (value
             .replace('&', '&amp;')
             .replace('<', '&lt;')
             .replace('>', '&gt;')
             .replace('"', '&quot;')
             .replace("'", '&#x27;')
             .replace('/', '&#x2F;'))
    
    return value.strip()


def validate_input(value: str, pattern_name: str, required: bool = True) -> tuple[bool, str]:
    """Validate input against predefined patterns."""
    if not value and required:
        return False, f"{pattern_name} is required"
    
    if not value and not required:
        return True, ""
    
    # Sanitize first
    clean_value = sanitize_input(value)
    
    # Check pattern
    if pattern_name in VALIDATION_PATTERNS:
        pattern = VALIDATION_PATTERNS[pattern_name]
        if not pattern.match(clean_value):
            return False, f"Invalid {pattern_name} format"
    
    return True, clean_value


def validate_form_data(data: Dict[str, Any], rules: Dict[str, Dict[str, Any]]) -> tuple[bool, Dict[str, Any], list[str]]:
    """Validate form data against rules."""
    errors = []
    sanitized_data = {}
    
    for field, rule in rules.items():
        value = data.get(field, "")
        required = rule.get('required', True)
        pattern = rule.get('pattern')
        max_length = rule.get('max_length', 1000)
        
        # Basic validation
        if required and not value:
            errors.append(f"{field} is required")
            continue
        
        if not required and not value:
            sanitized_data[field] = ""
            continue
        
        # Sanitize
        clean_value = sanitize_input(str(value), max_length)
        
        # Pattern validation
        if pattern:
            is_valid, result = validate_input(clean_value, pattern, required)
            if not is_valid:
                errors.append(result)
                continue
            clean_value = result
        
        sanitized_data[field] = clean_value
    
    return len(errors) == 0, sanitized_data, errors


def log_security_event(event_type: str, details: Dict[str, Any]) -> None:
    """Log security-related events."""
    event_data = {
        'timestamp': datetime.now().isoformat(),
        'event_type': event_type,
        'ip_address': request.remote_addr,
        'user_agent': request.headers.get('User-Agent', 'Unknown'),
        'endpoint': request.endpoint,
        **details
    }
    
    current_app.logger.warning(f"Security Event: {event_type} - {event_data}")


def check_suspicious_activity() -> bool:
    """Check for suspicious activity patterns."""
    ip = request.remote_addr
    now = time.time()
    
    # Check for rapid requests from same IP
    recent_requests = [
        timestamp for timestamp in _rate_limit_storage.get(f"{ip}:all", [])
        if now - timestamp < 60  # Last minute
    ]
    
    if len(recent_requests) > 30:  # More than 30 requests per minute
        log_security_event('suspicious_activity', {
            'reason': 'high_request_rate',
            'request_count': len(recent_requests)
        })
        return True
    
    return False


def security_headers(response):
    """Add security headers to response."""
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-XSS-Protection'] = '1; mode=block'
    response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
    response.headers['Content-Security-Policy'] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' 'unsafe-eval' cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' fonts.googleapis.com; "
        "font-src 'self' fonts.gstatic.com; "
        "img-src 'self' data:; "
        "connect-src 'self' cdn.jsdelivr.net"
    )
    return response


# Cleanup function for rate limiting storage
def cleanup_rate_limit_storage():
    """Clean up old rate limiting entries."""
    now = time.time()
    cutoff = now - SECURITY_CONFIG['rate_limit_cleanup_interval']
    
    for key in list(_rate_limit_storage.keys()):
        _rate_limit_storage[key] = [
            timestamp for timestamp in _rate_limit_storage[key]
            if timestamp > cutoff
        ]
        
        if not _rate_limit_storage[key]:
            del _rate_limit_storage[key]
