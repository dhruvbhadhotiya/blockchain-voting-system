document.addEventListener('DOMContentLoaded', () => {
    const successAlert = document.getElementById('security-success');
    const errorAlert = document.getElementById('security-error');
    const totalIpsEl = document.getElementById('total-ips');
    const blockedCountEl = document.getElementById('blocked-count');
    const attacks24hEl = document.getElementById('attacks-24h');
    const blockedTableBody = document.querySelector('#blocked-table tbody');
    const eventsContainer = document.getElementById('events-container');
    const severityFilter = document.getElementById('severity-filter');

    let securityData = null;

    function showSuccess(message) {
        successAlert.textContent = message;
        successAlert.style.display = 'block';
        errorAlert.style.display = 'none';
        setTimeout(() => {
            successAlert.style.display = 'none';
        }, 5000);
    }

    function showError(message) {
        errorAlert.textContent = message;
        errorAlert.style.display = 'block';
        successAlert.style.display = 'none';
    }

    async function loadSecurityDashboard() {
        try {
            const data = await window.apiRequest('/admin/security/dashboard');
            securityData = data;
            updateDashboard(data);
        } catch (error) {
            showError('Failed to load security dashboard: ' + error.message);
        }
    }

    function updateDashboard(data) {
        // Update statistics
        totalIpsEl.textContent = data.stats.total_ips;
        blockedCountEl.textContent = data.stats.active_blocks;
        attacks24hEl.textContent = data.stats.attacks_24h;

        // Update blocked IPs table
        updateBlockedIpsTable(data.blocked_ips);

        // Update security events
        updateSecurityEvents(data.recent_events);
    }

    function updateBlockedIpsTable(blockedIps) {
        blockedTableBody.innerHTML = '';

        if (!blockedIps.length) {
            blockedTableBody.innerHTML = `
                <tr class="no-data-row">
                    <td colspan="4" class="no-data">No IPs currently blocked.</td>
                </tr>
            `;
            return;
        }

        blockedIps.forEach(item => {
            const row = document.createElement('tr');
            const remainingTime = formatTimeRemaining(item.remaining);
            const expiresAt = new Date(item.expires * 1000).toLocaleString();

            row.innerHTML = `
                <td><code>${item.ip}</code></td>
                <td>${expiresAt}</td>
                <td>${remainingTime}</td>
                <td>
                    <button class="secondary unblock-btn" data-ip="${item.ip}">Unblock</button>
                </td>
            `;
            blockedTableBody.appendChild(row);
        });

        // Add event listeners for unblock buttons
        document.querySelectorAll('.unblock-btn').forEach(btn => {
            btn.addEventListener('click', async (e) => {
                const ip = e.target.dataset.ip;
                if (confirm(`Unblock IP ${ip}?`)) {
                    await unblockIP(ip);
                }
            });
        });
    }

    function updateSecurityEvents(events) {
        eventsContainer.innerHTML = '';

        if (!events.length) {
            eventsContainer.innerHTML = '<div class="no-data">No recent security events.</div>';
            return;
        }

        // Filter events by severity if selected
        const filterSeverity = severityFilter.value;
        const filteredEvents = filterSeverity ? 
            events.filter(event => event.severity === filterSeverity) : 
            events;

        filteredEvents.forEach(event => {
            const eventDiv = document.createElement('div');
            eventDiv.className = `security-event severity-${event.severity}`;
            
            const timestamp = new Date(event.timestamp * 1000).toLocaleString();
            const timeAgo = formatTimeAgo(event.timestamp);

            eventDiv.innerHTML = `
                <div class="event-header">
                    <span class="event-type">${formatEventType(event.type)}</span>
                    <span class="event-severity severity-${event.severity}">${event.severity.toUpperCase()}</span>
                    <span class="event-time">${timeAgo}</span>
                </div>
                <div class="event-details">
                    <strong>IP:</strong> <code>${event.ip}</code> | 
                    <strong>Endpoint:</strong> ${event.endpoint} | 
                    <strong>Time:</strong> ${timestamp}
                </div>
            `;

            eventsContainer.appendChild(eventDiv);
        });
    }

    async function unblockIP(ip) {
        try {
            await window.apiRequest('/admin/security/unblock-ip', {
                method: 'POST',
                body: JSON.stringify({ ip: ip })
            });

            showSuccess(`IP ${ip} unblocked successfully`);
            await loadSecurityDashboard(); // Refresh data
        } catch (error) {
            showError('Failed to unblock IP: ' + error.message);
        }
    }

    function formatTimeRemaining(seconds) {
        if (seconds <= 0) return 'Expired';
        
        const hours = Math.floor(seconds / 3600);
        const minutes = Math.floor((seconds % 3600) / 60);
        
        if (hours > 0) {
            return `${hours}h ${minutes}m`;
        } else {
            return `${minutes}m`;
        }
    }

    function formatTimeAgo(timestamp) {
        const now = Date.now() / 1000;
        const diff = now - timestamp;
        
        if (diff < 60) return 'Just now';
        if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
        if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
        return `${Math.floor(diff / 86400)}d ago`;
    }

    function formatEventType(type) {
        return type.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase());
    }

    // Event listeners
    document.getElementById('refresh-blocked').addEventListener('click', loadSecurityDashboard);
    document.getElementById('refresh-events').addEventListener('click', loadSecurityDashboard);
    severityFilter.addEventListener('change', () => {
        if (securityData) {
            updateSecurityEvents(securityData.recent_events);
        }
    });

    // Auto-refresh every 30 seconds
    setInterval(loadSecurityDashboard, 30000);

    // Initial load
    loadSecurityDashboard();
});
