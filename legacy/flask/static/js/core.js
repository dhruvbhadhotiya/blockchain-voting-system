/**
 * Core JavaScript functionality for Blockchain Voting System
 * Handles navigation, API requests, security, and global utilities
 */

// Global state management
window.VotingSystem = {
    csrfToken: null,
    isAuthenticated: false,
    currentUser: null,
    roles: [],
    loadingStates: new Set(),
    toasts: []
};

// Initialize core functionality
document.addEventListener('DOMContentLoaded', () => {
    initializeNavigation();
    initializeToastSystem();
    initializeLoadingSystem();
    initializeSecurityFeatures();
    fetchCSRFToken();
});

// Navigation Management
function initializeNavigation() {
    const navToggle = document.getElementById('nav-toggle');
    const navMenu = document.getElementById('nav-menu');
    const logoutBtn = document.getElementById('quick-logout');

    // Mobile navigation toggle
    if (navToggle && navMenu) {
        navToggle.addEventListener('click', () => {
            navMenu.classList.toggle('active');
            navToggle.classList.toggle('active');
            document.body.classList.toggle('nav-open');
        });

        // Close mobile menu when clicking outside
        document.addEventListener('click', (e) => {
            if (!navToggle.contains(e.target) && !navMenu.contains(e.target)) {
                navMenu.classList.remove('active');
                navToggle.classList.remove('active');
                document.body.classList.remove('nav-open');
            }
        });
    }

    // Quick logout functionality
    if (logoutBtn) {
        logoutBtn.addEventListener('click', handleQuickLogout);
    }

    // Add active states to navigation items
    highlightActiveNavItem();
}

function highlightActiveNavItem() {
    const currentPath = window.location.pathname;
    const navItems = document.querySelectorAll('.nav-item');
    
    navItems.forEach(item => {
        // Remove active class from all items first
        item.classList.remove('active');
        
        const href = item.getAttribute('href');
        if (href) {
            // Exact match or starts with the path
            if (currentPath === href || 
                (href !== '/' && currentPath.startsWith(href))) {
                item.classList.add('active');
            }
            
            // Special case for home page
            if (currentPath === '/' && href === '/') {
                item.classList.add('active');
            }
        }
    });
}

async function handleQuickLogout() {
    try {
        showLoading('Logging out...');
        
        // Determine logout endpoint based on current role
        const logoutEndpoints = [
            '/registration/logout',
            '/officer/logout', 
            '/admin/logout'
        ];
        
        // Try each endpoint (the backend will handle which one is valid)
        for (const endpoint of logoutEndpoints) {
            try {
                await window.apiRequest(endpoint, { method: 'POST' });
                break;
            } catch (error) {
                // Continue to next endpoint if this one fails
                continue;
            }
        }
        
        showToast('Logged out successfully', 'success');
        
        // Redirect to home page after short delay
        setTimeout(() => {
            window.location.href = '/';
        }, 1000);
        
    } catch (error) {
        showToast('Logout failed: ' + error.message, 'error');
    } finally {
        hideLoading();
    }
}

// Enhanced API Request Handler with Security
async function fetchCSRFToken() {
    try {
        const response = await fetch('/csrf-token', { 
            credentials: 'same-origin',
            headers: { 'Accept': 'application/json' }
        });
        
        if (response.ok) {
            const data = await response.json();
            window.VotingSystem.csrfToken = data.csrf_token;
        }
    } catch (error) {
        console.warn('Failed to fetch CSRF token:', error);
    }
}

window.apiRequest = async function(url, options = {}) {
    const config = {
        method: options.method || 'GET',
        headers: {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            ...(options.headers || {})
        },
        credentials: 'same-origin'
    };

    // Add CSRF token for state-changing requests
    if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(config.method) && window.VotingSystem.csrfToken) {
        config.headers['X-CSRF-Token'] = window.VotingSystem.csrfToken;
    }

    // Handle request body - FIX: Don't stringify if already a string
    if (config.method === 'GET') {
        delete config.body;
    } else if (options.body) {
        if (typeof options.body === 'string') {
            config.body = options.body;
        } else if (typeof options.body === 'object') {
            config.body = JSON.stringify(options.body);
        }
    }

    try {
        console.log('Making API request:', url, config); // Debug log
        
        const response = await fetch(url, config);
        
        console.log('Response status:', response.status); // Debug log
        
        // Handle response
        let data = {};
        const contentType = response.headers.get('Content-Type') || '';
        
        if (contentType.includes('application/json')) {
            const text = await response.text();
            console.log('Response text:', text); // Debug log
            if (text) {
                try {
                    data = JSON.parse(text);
                } catch (parseError) {
                    console.warn('Failed to parse JSON response:', parseError);
                    data = { message: text };
                }
            }
        } else {
            data = { message: await response.text() };
        }

        // Handle HTTP errors
        if (!response.ok) {
            const errorMessage = data.error || data.message || `HTTP ${response.status}: ${response.statusText}`;
            
            console.error('API Error:', errorMessage, data); // Debug log
            
            // Handle specific error codes
            switch (response.status) {
                case 401:
                    handleAuthError();
                    break;
                case 403:
                    if (errorMessage.includes('CSRF')) {
                        await fetchCSRFToken();
                        showToast('Security token refreshed. Please try again.', 'warning');
                    } else {
                        showToast('Access denied', 'error');
                    }
                    break;
                case 429:
                    const retryAfter = response.headers.get('Retry-After');
                    showToast(`Rate limit exceeded. ${retryAfter ? `Try again in ${retryAfter} seconds.` : 'Please wait before trying again.'}`, 'warning');
                    break;
                case 500:
                    showToast('Server error occurred. Please try again later.', 'error');
                    break;
            }
            
            const error = new Error(errorMessage);
            error.status = response.status;
            error.data = data;
            throw error;
        }

        console.log('API Success:', data); // Debug log
        return data;
        
    } catch (networkError) {
        console.error('Network error:', networkError); // Debug log
        if (networkError.name === 'TypeError' && networkError.message.includes('fetch')) {
            showToast('Network error. Please check your connection.', 'error');
        }
        throw networkError;
    }
};

function handleAuthError() {
    showToast('Session expired. Please log in again.', 'warning');
    setTimeout(() => {
        window.location.href = '/registration/login';
    }, 2000);
}

// Toast Notification System
function initializeToastSystem() {
    // Create toast container if it doesn't exist
    if (!document.getElementById('toast-container')) {
        const container = document.createElement('div');
        container.id = 'toast-container';
        container.className = 'toast-container';
        document.body.appendChild(container);
    }
}

function showToast(message, type = 'info', duration = 5000) {
    const container = document.getElementById('toast-container');
    if (!container) return;

    const toast = document.createElement('div');
    const toastId = Date.now() + Math.random();
    
    toast.className = `toast toast-${type}`;
    toast.setAttribute('data-toast-id', toastId);
    
    // Choose appropriate icon
    let icon = '';
    switch (type) {
        case 'success':
            icon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 13l4 4L19 7"/></svg>';
            break;
        case 'error':
            icon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12"/></svg>';
            break;
        case 'warning':
            icon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z"/></svg>';
            break;
        default:
            icon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"/></svg>';
    }
    
    toast.innerHTML = `
        <div class="toast-icon">${icon}</div>
        <div class="toast-content">${message}</div>
        <button class="toast-close" type="button" aria-label="Close notification">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12"/></svg>
        </button>
    `;

    // Add close functionality
    const closeBtn = toast.querySelector('.toast-close');
    closeBtn.addEventListener('click', () => removeToast(toastId));

    // Add to container with animation
    container.appendChild(toast);
    
    // Trigger animation
    setTimeout(() => toast.classList.add('toast-show'), 10);
    
    // Auto-remove after duration
    if (duration > 0) {
        setTimeout(() => removeToast(toastId), duration);
    }
    
    // Track toast
    window.VotingSystem.toasts.push({ id: toastId, element: toast });
    
    return toastId;
}

function removeToast(toastId) {
    const toast = document.querySelector(`[data-toast-id="${toastId}"]`);
    if (toast) {
        toast.classList.add('toast-hide');
        setTimeout(() => {
            if (toast.parentNode) {
                toast.parentNode.removeChild(toast);
            }
            // Remove from tracking
            window.VotingSystem.toasts = window.VotingSystem.toasts.filter(t => t.id !== toastId);
        }, 300);
    }
}

// Loading System
function initializeLoadingSystem() {
    // Global loading overlay
    if (!document.getElementById('loading-overlay')) {
        const overlay = document.createElement('div');
        overlay.id = 'loading-overlay';
        overlay.className = 'loading-overlay';
        overlay.innerHTML = `
            <div class="loading-spinner"></div>
            <p>Processing...</p>
        `;
        document.body.appendChild(overlay);
    }
}

function showLoading(message = 'Processing...') {
    const overlay = document.getElementById('loading-overlay');
    if (overlay) {
        overlay.querySelector('p').textContent = message;
        overlay.classList.add('active');
        document.body.classList.add('loading');
    }
}

function hideLoading() {
    const overlay = document.getElementById('loading-overlay');
    if (overlay) {
        overlay.classList.remove('active');
        document.body.classList.remove('loading');
    }
}

// Form Enhancement Utilities
function enhanceForm(formElement) {
    if (!formElement) return;
    
    // Add loading states to submit buttons
    const submitBtns = formElement.querySelectorAll('button[type="submit"]');
    submitBtns.forEach(btn => {
        btn.addEventListener('click', () => {
            if (formElement.checkValidity()) {
                btn.classList.add('btn-loading');
                btn.disabled = true;
            }
        });
    });
    
    // Add input validation styling
    const inputs = formElement.querySelectorAll('input, select, textarea');
    inputs.forEach(input => {
        input.addEventListener('blur', () => {
            if (input.validity.valid) {
                input.classList.remove('input-error');
                input.classList.add('input-success');
            } else {
                input.classList.remove('input-success');
                input.classList.add('input-error');
            }
        });
        
        input.addEventListener('input', () => {
            input.classList.remove('input-error', 'input-success');
        });
    });
}

// Security Features
function initializeSecurityFeatures() {
    // Detect and warn about suspicious activity
    let rapidClickCount = 0;
    let rapidClickTimer = null;
    
    document.addEventListener('click', () => {
        rapidClickCount++;
        
        if (rapidClickTimer) {
            clearTimeout(rapidClickTimer);
        }
        
        rapidClickTimer = setTimeout(() => {
            rapidClickCount = 0;
        }, 1000);
        
        if (rapidClickCount > 10) {
            console.warn('Rapid clicking detected - potential automated activity');
            showToast('Please slow down your interactions', 'warning');
            rapidClickCount = 0;
        }
    });
    
    // Keyboard shortcut detection
    document.addEventListener('keydown', (e) => {
        // Disable F12, Ctrl+Shift+I, etc. in production
        if (e.key === 'F12' || (e.ctrlKey && e.shiftKey && e.key === 'I')) {
            if (window.location.hostname !== 'localhost') {
                e.preventDefault();
                showToast('Developer tools access restricted', 'warning');
            }
        }
    });
    
    // Session activity tracking
    let lastActivity = Date.now();
    const sessionWarningTime = 25 * 60 * 1000; // 25 minutes
    const sessionTimeoutTime = 30 * 60 * 1000; // 30 minutes
    
    function updateActivity() {
        lastActivity = Date.now();
    }
    
    ['mousedown', 'mousemove', 'keypress', 'scroll', 'touchstart'].forEach(event => {
        document.addEventListener(event, updateActivity, true);
    });
    
    // Check session periodically
    setInterval(() => {
        const timeSinceActivity = Date.now() - lastActivity;
        
        if (timeSinceActivity > sessionTimeoutTime) {
            showToast('Session expired due to inactivity', 'warning');
            setTimeout(() => {
                window.location.href = '/';
            }, 2000);
        } else if (timeSinceActivity > sessionWarningTime) {
            showToast('Session will expire soon due to inactivity', 'warning');
        }
    }, 60000); // Check every minute
}

// Utility Functions
function formatTimestamp(timestamp) {
    if (!timestamp) return '—';
    
    const date = new Date(typeof timestamp === 'number' ? timestamp * 1000 : timestamp);
    if (isNaN(date.getTime())) return '—';
    
    return date.toLocaleString();
}

function formatTimeAgo(timestamp) {
    if (!timestamp) return '—';
    
    const date = new Date(typeof timestamp === 'number' ? timestamp * 1000 : timestamp);
    const now = new Date();
    const diffMs = now - date;
    const diffMins = Math.floor(diffMs / 60000);
    const diffHours = Math.floor(diffMs / 3600000);
    const diffDays = Math.floor(diffMs / 86400000);
    
    if (diffMins < 1) return 'Just now';
    if (diffMins < 60) return `${diffMins}m ago`;
    if (diffHours < 24) return `${diffHours}h ago`;
    if (diffDays < 7) return `${diffDays}d ago`;
    
    return date.toLocaleDateString();
}

function truncateHash(hash, length = 16) {
    if (!hash || hash.length <= length) return hash || '—';
    return `${hash.slice(0, 8)}…${hash.slice(-6)}`;
}

function copyToClipboard(text, successMessage = 'Copied to clipboard') {
    if (navigator.clipboard) {
        navigator.clipboard.writeText(text).then(() => {
            showToast(successMessage, 'success');
        }).catch(() => {
            fallbackCopy(text, successMessage);
        });
    } else {
        fallbackCopy(text, successMessage);
    }
}

function fallbackCopy(text, successMessage) {
    const textArea = document.createElement('textarea');
    textArea.value = text;
    textArea.style.position = 'fixed';
    textArea.style.left = '-999999px';
    textArea.style.top = '-999999px';
    document.body.appendChild(textArea);
    textArea.focus();
    textArea.select();
    
    try {
        document.execCommand('copy');
        showToast(successMessage, 'success');
    } catch (err) {
        showToast('Failed to copy to clipboard', 'error');
    }
    
    textArea.remove();
}

// Animation utilities
function animateValue(element, start, end, duration, suffix = '') {
    if (!element) return;
    
    const startTime = performance.now();
    const change = end - start;
    
    function updateValue(currentTime) {
        const elapsed = currentTime - startTime;
        const progress = Math.min(elapsed / duration, 1);
        const easeProgress = progress * (2 - progress); // Ease out
        const currentValue = Math.round(start + (change * easeProgress));
        
        element.textContent = currentValue + suffix;
        
        if (progress < 1) {
            requestAnimationFrame(updateValue);
        }
    }
    
    requestAnimationFrame(updateValue);
}

// Enhanced error handling
window.addEventListener('error', (event) => {
    console.error('Global error:', event.error);
    showToast('An unexpected error occurred. Please refresh the page.', 'error');
});

window.addEventListener('unhandledrejection', (event) => {
    console.error('Unhandled promise rejection:', event.reason);
    showToast('A network error occurred. Please check your connection.', 'error');
});

// Export global utilities
window.VotingSystem.utils = {
    showToast,
    removeToast,
    showLoading,
    hideLoading,
    enhanceForm,
    formatTimestamp,
    formatTimeAgo,
    truncateHash,
    copyToClipboard,
    animateValue
};
