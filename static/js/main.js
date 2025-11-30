let csrfToken = null;

// Fetch CSRF token on page load
async function fetchCSRFToken() {
    try {
        const response = await fetch('/csrf-token', { credentials: 'same-origin' });
        const data = await response.json();
        csrfToken = data.csrf_token;
    } catch (error) {
        console.warn('Failed to fetch CSRF token:', error);
    }
}

window.addEventListener('DOMContentLoaded', () => {
    const navToggle = document.getElementById('nav-toggle');
    const nav = document.getElementById('primary-nav');

    if (navToggle && nav) {
        navToggle.addEventListener('click', () => {
            nav.classList.toggle('open');
        });
    }

    // Fetch CSRF token
    fetchCSRFToken();
});

window.apiRequest = async function apiRequest(url, options = {}) {
    const config = {
        method: options.method || 'GET',
        headers: {
            'Content-Type': 'application/json',
            ...(options.headers || {}),
        },
        body: options.body,
    };

    // Add CSRF token for state-changing requests
    if (config.method !== 'GET' && csrfToken) {
        config.headers['X-CSRF-Token'] = csrfToken;
    }

    if (config.method === 'GET') {
        delete config.body;
    }

    const response = await fetch(url, {
        credentials: 'same-origin',
        ...config,
    });

    let payload;
    const text = await response.text();
    try {
        payload = text ? JSON.parse(text) : {};
    } catch (error) {
        payload = { message: text };
    }

    if (!response.ok) {
        const message = payload?.error || payload?.message || response.statusText;
        const error = new Error(message);
        error.status = response.status;
        error.payload = payload;

        // Handle specific security errors
        if (response.status === 429) {
            showSecurityAlert('Too many requests. Please wait before trying again.');
        } else if (response.status === 403) {
            showSecurityAlert('Security validation failed. Please refresh the page.');
            // Refresh CSRF token
            await fetchCSRFToken();
        }

        throw error;
    }

    return payload;
};

function showSecurityAlert(message) {
    const alertDiv = document.createElement('div');
    alertDiv.className = 'alert error security-alert';
    alertDiv.textContent = message;
    alertDiv.style.position = 'fixed';
    alertDiv.style.top = '20px';
    alertDiv.style.right = '20px';
    alertDiv.style.zIndex = '1000';
    alertDiv.style.display = 'block';

    document.body.appendChild(alertDiv);

    setTimeout(() => {
        alertDiv.remove();
    }, 8000);
}
