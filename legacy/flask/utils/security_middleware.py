"""Enhanced security middleware for comprehensive protection."""
from __future__ import annotations

import re
import time
from collections import defaultdict
from functools import wraps
from typing import Dict, List

from flask import current_app, request, jsonify, abort
from werkzeug.exceptions import TooManyRequests

# Advanced rate limiting with different tiers
RATE_LIMITS = {
    'critical': {'requests': 3, 'window': 300},    # 3 requests per 5 minutes
    'auth': {'requests': 5, 'window': 300},        # 5 requests per 5 minutes  
    'standard': {'requests': 30, 'window': 60},    # 30 requests per minute
    'bulk': {'requests': 100, 'window': 300}       # 100 requests per 5 minutes
}

# Suspicious pattern detection
SUSPICIOUS_PATTERNS = {
    'sql_injection': [
        r"(\b(SELECT|INSERT|UPDATE|DELETE|DROP|CREATE|ALTER)\b)",
        r"(\bunion\s+select\b)",
        r"(\bor\s+1\s*=\s*1\b)",
        r"(\band\s+1\s*=\s*1\b)",
        r"(\bxp_cmdshell\b)",
    ],
    'xss': [
        r"<script[^>]*>.*?</script>",
        r"javascript:",
        r"vbscript:",
        r"on\w+\s*=",
        r"<iframe[^>]*>",
    ],
    'path_traversal': [
        r"\.\./",
        r"\.\.\\",
        r"%2e%2e%2f",
        r"%2e%2e\\",
    ]
}

# Global storage for security monitoring
security_events: Dict[str, List[Dict]] = defaultdict(list)
blocked_ips: Dict[str, float] = {}


def detect_attack_patterns(data: str) -> List[str]:
    """Detect common attack patterns in input data."""
    detected = []
    
    for attack_type, patterns in SUSPICIOUS_PATTERNS.items():
        for pattern in patterns:
            if re.search(pattern, data, re.IGNORECASE):
                detected.append(attack_type)
                break
    
    return detected


def log_security_event(event_type: str, severity: str, details: Dict):
    """Log security events with cleanup of old entries."""
    ip = request.remote_addr
    now = time.time()
    
    event = {
        'timestamp': now,
        'ip': ip,
        'type': event_type,
        'severity': severity,
        'details': details,
        'user_agent': request.headers.get('User-Agent', 'Unknown'),
        'endpoint': request.endpoint
    }
    
    security_events[ip].append(event)
    
    # Cleanup old events (keep last 24 hours)
    cutoff = now - 86400  # 24 hours
    security_events[ip] = [e for e in security_events[ip] if e['timestamp'] > cutoff]
    
    # Log to app logger based on severity
    if severity == 'critical':
        current_app.logger.error(f"Security Event: {event}")
    elif severity == 'high':
        current_app.logger.warning(f"Security Event: {event}")
    else:
        current_app.logger.info(f"Security Event: {event}")


def check_ip_blocked(ip: str) -> bool:
    """Check if IP is currently blocked."""
    if ip in blocked_ips:
        if time.time() < blocked_ips[ip]:
            return True
        else:
            # Block expired, remove it
            del blocked_ips[ip]
    return False


def block_ip(ip: str, duration: int = 3600):
    """Block an IP for specified duration (default 1 hour)."""
    blocked_ips[ip] = time.time() + duration
    log_security_event('ip_blocked', 'high', {
        'duration': duration,
        'reason': 'automated_security_block'
    })


def advanced_rate_limit(tier: str = 'standard'):
    """Advanced rate limiting with automatic IP blocking."""
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            ip = request.remote_addr
            
            # Check if IP is blocked
            if check_ip_blocked(ip):
                log_security_event('blocked_ip_attempt', 'medium', {})
                return jsonify({'error': 'Access denied'}), 403
            
            # Rate limiting
            now = time.time()
            limits = RATE_LIMITS[tier]
            window_start = now - limits['window']
            
            # Get recent events for this IP and endpoint
            recent_events = [
                e for e in security_events[ip] 
                if e['timestamp'] > window_start and e['endpoint'] == request.endpoint
            ]
            
            if len(recent_events) >= limits['requests']:
                # Rate limit exceeded
                log_security_event('rate_limit_exceeded', 'medium', {
                    'tier': tier,
                    'requests': len(recent_events),
                    'limit': limits['requests']
                })
                
                # Check for repeated violations (auto-block)
                violations = [e for e in recent_events if e['type'] == 'rate_limit_exceeded']
                if len(violations) >= 3:  # 3 rate limit violations = block
                    block_ip(ip, 3600)  # Block for 1 hour
                    return jsonify({'error': 'Access denied'}), 403
                
                return jsonify({
                    'error': 'Rate limit exceeded',
                    'retry_after': limits['window']
                }), 429
            
            # Log this request
            log_security_event('request', 'low', {'tier': tier})
            
            return f(*args, **kwargs)
        return wrapper
    return decorator


def input_security_scanner(f):
    """Scan all input data for suspicious patterns."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        # Scan JSON data
        if request.is_json:
            json_data = request.get_json(silent=True) or {}
            for key, value in json_data.items():
                if isinstance(value, str):
                    attacks = detect_attack_patterns(value)
                    if attacks:
                        log_security_event('attack_attempt', 'high', {
                            'attack_types': attacks,
                            'field': key,
                            'value': value[:100]  # Log first 100 chars only
                        })
                        return jsonify({'error': 'Invalid input detected'}), 400
        
        # Scan form data
        for key, value in request.form.items():
            if isinstance(value, str):
                attacks = detect_attack_patterns(value)
                if attacks:
                    log_security_event('attack_attempt', 'high', {
                        'attack_types': attacks,
                        'field': key,
                        'value': value[:100]
                    })
                    return jsonify({'error': 'Invalid input detected'}), 400
        
        # Scan query parameters
        for key, value in request.args.items():
            attacks = detect_attack_patterns(value)
            if attacks:
                log_security_event('attack_attempt', 'high', {
                    'attack_types': attacks,
                    'field': key,
                    'value': value[:100]
                })
                return jsonify({'error': 'Invalid input detected'}), 400
        
        return f(*args, **kwargs)
    return wrapper


def honeypot_protection(f):
    """Add honeypot fields to detect automated attacks."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        # Check for honeypot field in form data
        honeypot = request.form.get('website') or request.json.get('website') if request.is_json else None
        
        if honeypot:
            # Bot detected (filled honeypot field)
            log_security_event('bot_detected', 'high', {
                'honeypot_value': honeypot
            })
            block_ip(request.remote_addr, 7200)  # Block for 2 hours
            return jsonify({'error': 'Access denied'}), 403
        
        return f(*args, **kwargs)
    return wrapper


def check_request_integrity(f):
    """Verify request integrity and detect anomalies."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        # Check for suspicious headers
        suspicious_headers = [
            'X-Forwarded-For', 'X-Real-IP', 'X-Originating-IP',
            'X-Remote-IP', 'X-Client-IP'
        ]
        
        forwarded_count = sum(1 for header in suspicious_headers if request.headers.get(header))
        
        if forwarded_count > 2:
            log_security_event('suspicious_headers', 'medium', {
                'forwarded_headers': forwarded_count
            })
        
        # Check User-Agent
        user_agent = request.headers.get('User-Agent', '')
        if not user_agent or len(user_agent) < 10:
            log_security_event('suspicious_user_agent', 'low', {
                'user_agent': user_agent
            })
        
        # Check for common bot patterns
        bot_patterns = ['bot', 'crawler', 'spider', 'scraper', 'curl', 'wget']
        if any(pattern in user_agent.lower() for pattern in bot_patterns):
            log_security_event('bot_user_agent', 'low', {
                'user_agent': user_agent
            })
        
        return f(*args, **kwargs)
    return wrapper


def get_security_stats():
    """Get security statistics for monitoring."""
    now = time.time()
    last_24h = now - 86400
    
    stats = {
        'total_ips': len(security_events),
        'blocked_ips': len(blocked_ips),
        'active_blocks': sum(1 for exp_time in blocked_ips.values() if exp_time > now),
        'events_24h': sum(
            len([e for e in events if e['timestamp'] > last_24h]) 
            for events in security_events.values()
        ),
        'attacks_24h': sum(
            len([e for e in events if e['timestamp'] > last_24h and e['type'] == 'attack_attempt']) 
            for events in security_events.values()
        ),
        'rate_limits_24h': sum(
            len([e for e in events if e['timestamp'] > last_24h and e['type'] == 'rate_limit_exceeded']) 
            for events in security_events.values()
        )
    }
    
    return stats
