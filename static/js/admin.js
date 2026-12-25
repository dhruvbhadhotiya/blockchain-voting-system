document.addEventListener('DOMContentLoaded', () => {
    const successAlert = document.getElementById('admin-success');
    const errorAlert = document.getElementById('admin-error');
    const registeredEl = document.getElementById('admin-registered');
    const blocksEl = document.getElementById('admin-blocks');
    const pendingEl = document.getElementById('admin-pending');
    const validEl = document.getElementById('admin-valid');
    const usersTableBody = document.querySelector('#admin-users-table tbody');
    const refreshButton = document.getElementById('refresh-admin');
    const timeoutForm = document.getElementById('session-timeout-form');
    const autoMineForm = document.getElementById('auto-mine-form');
    const timeoutInput = document.getElementById('setting-timeout');
    const autoMineInput = document.getElementById('setting-auto-mine');
    const timeoutHint = document.getElementById('timeout-hint');
    const autoMineHint = document.getElementById('automine-hint');
    const createBackupButton = document.getElementById('create-backup');
    const refreshBackupsButton = document.getElementById('refresh-backups');
    const backupRows = document.getElementById('backup-rows');
    const resetBlockchainButton = document.getElementById('reset-blockchain');
    const officerForm = document.getElementById('officer-form');
    const officersTableBody = document.querySelector('#officers-table tbody');
    const refreshOfficersButton = document.getElementById('refresh-officers');

    function showSuccess(message) {
        successAlert.textContent = message;
        successAlert.style.display = 'block';
        errorAlert.style.display = 'none';
    }

    function showError(message) {
        errorAlert.textContent = message;
        errorAlert.style.display = 'block';
        successAlert.style.display = 'none';
    }

    async function loadSystemStatus() {
        try {
            const status = await window.apiRequest('/admin/system-status');
            registeredEl.textContent = status.registered_voters;
            blocksEl.textContent = status.total_blocks;
            pendingEl.textContent = status.pending_transactions;
            validEl.textContent = status.blockchain_valid ? 'Valid' : 'Tampered';
            validEl.style.color = status.blockchain_valid ? 'var(--success)' : 'var(--danger)';
        } catch (error) {
            showError(error.message || 'Failed to load system status. Ensure you are logged in as admin.');
        }
    }

    async function loadUsers() {
        try {
            const data = await window.apiRequest('/admin/users');
            usersTableBody.innerHTML = '';
            data.users.forEach((user) => {
                const row = document.createElement('tr');
                row.innerHTML = `
                    <td>${user.full_name}</td>
                    <td>${user.registration_id}</td>
                    <td>${user.email}</td>
                    <td class="truncate">${user.wallet_address}</td>
                    <td>${new Date(user.created_at).toLocaleString()}</td>
                `;
                usersTableBody.appendChild(row);
            });
            showSuccess(`Loaded ${data.count} users.`);
        } catch (error) {
            showError(error.message || 'Failed to load users.');
        }
    }

    function renderOfficers(officers) {
        if (!officersTableBody) {
            return;
        }
        officersTableBody.innerHTML = '';

        if (!officers.length) {
            const emptyRow = document.createElement('tr');
            const cell = document.createElement('td');
            cell.colSpan = 5;
            cell.textContent = 'No officer accounts created yet.';
            emptyRow.appendChild(cell);
            officersTableBody.appendChild(emptyRow);
            return;
        }

        officers.forEach((officer) => {
            const row = document.createElement('tr');
            [
                officer.username,
                officer.full_name,
                officer.is_active ? 'Active' : 'Disabled',
                new Date(officer.created_at).toLocaleString(),
            ].forEach((value) => {
                const cell = document.createElement('td');
                cell.textContent = value;
                row.appendChild(cell);
            });

            const actions = document.createElement('td');
            const actionList = document.createElement('div');
            actionList.className = 'backup-actions';

            const toggleButton = document.createElement('button');
            toggleButton.type = 'button';
            toggleButton.className = 'secondary';
            toggleButton.textContent = officer.is_active ? 'Deactivate' : 'Activate';
            toggleButton.addEventListener('click', async () => {
                try {
                    await window.apiRequest(`/admin/officers/${encodeURIComponent(officer.username)}`, {
                        method: 'PATCH',
                        body: JSON.stringify({ is_active: !officer.is_active }),
                    });
                    showSuccess(`Officer ${officer.username} ${officer.is_active ? 'deactivated' : 'activated'}.`);
                    await loadOfficers();
                } catch (error) {
                    showError(error.message || 'Failed to update officer.');
                }
            });

            const resetButton = document.createElement('button');
            resetButton.type = 'button';
            resetButton.className = 'secondary';
            resetButton.textContent = 'Reset Password';
            resetButton.addEventListener('click', async () => {
                const newPassword = window.prompt(`Enter a new password for ${officer.username} (min 8 characters):`);
                if (newPassword === null) {
                    return;
                }
                if (newPassword.length < 8) {
                    showError('Password must be at least 8 characters.');
                    return;
                }
                try {
                    await window.apiRequest(`/admin/officers/${encodeURIComponent(officer.username)}`, {
                        method: 'PATCH',
                        body: JSON.stringify({ password: newPassword }),
                    });
                    showSuccess(`Password reset for ${officer.username}.`);
                } catch (error) {
                    showError(error.message || 'Failed to reset password.');
                }
            });

            const deleteButton = document.createElement('button');
            deleteButton.type = 'button';
            deleteButton.className = 'danger';
            deleteButton.textContent = 'Delete';
            deleteButton.addEventListener('click', async () => {
                const confirmed = window.confirm(`Delete officer "${officer.username}"? This cannot be undone.`);
                if (!confirmed) {
                    return;
                }
                try {
                    await window.apiRequest(`/admin/officers/${encodeURIComponent(officer.username)}`, {
                        method: 'DELETE',
                    });
                    showSuccess(`Officer ${officer.username} deleted.`);
                    await loadOfficers();
                } catch (error) {
                    showError(error.message || 'Failed to delete officer.');
                }
            });

            actionList.append(toggleButton, resetButton, deleteButton);
            actions.appendChild(actionList);
            row.appendChild(actions);
            officersTableBody.appendChild(row);
        });
    }

    async function loadOfficers() {
        if (!officersTableBody) {
            return;
        }
        try {
            const data = await window.apiRequest('/admin/officers');
            renderOfficers(data.officers || []);
        } catch (error) {
            showError(error.message || 'Failed to load officers.');
        }
    }

    async function createOfficer(event) {
        event.preventDefault();
        const usernameInput = document.getElementById('officer-username');
        const fullNameInput = document.getElementById('officer-full-name');
        const passwordInput = document.getElementById('officer-password');
        if (!usernameInput || !fullNameInput || !passwordInput) {
            return;
        }
        try {
            await window.apiRequest('/admin/officers', {
                method: 'POST',
                body: JSON.stringify({
                    username: usernameInput.value.trim(),
                    full_name: fullNameInput.value.trim(),
                    password: passwordInput.value,
                }),
            });
            showSuccess(`Officer ${usernameInput.value.trim()} created.`);
            officerForm.reset();
            await loadOfficers();
        } catch (error) {
            showError(error.message || 'Failed to create officer.');
        }
    }

    async function loadSettings() {
        if (!timeoutInput || !autoMineInput) {
            return;
        }
        try {
            const data = await window.apiRequest('/admin/settings');
            timeoutInput.value = data.effective.session_timeout_minutes;
            autoMineInput.value = data.effective.auto_mine_threshold;

            const allowed = data.allowed || {};
            if (allowed.session_timeout_minutes && timeoutHint) {
                const { min, max } = allowed.session_timeout_minutes;
                timeoutHint.textContent = `Allowed range: ${min} - ${max} minutes.`;
            }
            if (allowed.auto_mine_threshold && autoMineHint) {
                const { min, max } = allowed.auto_mine_threshold;
                autoMineHint.textContent = `Allowed range: ${min} - ${max} pending votes.`;
            }
        } catch (error) {
            showError(error.message || 'Failed to load settings.');
        }
    }

    async function submitSetting(event) {
        event.preventDefault();
        const form = event.currentTarget;
        const submitButton = form.querySelector('button[type="submit"]');
        if (!submitButton) {
            return;
        }
        const key = submitButton.dataset.setting;
        const input = form.querySelector('input');
        if (!key || !input) {
            return;
        }

        try {
            const value = Number.parseInt(input.value, 10);
            const response = await window.apiRequest('/admin/settings', {
                method: 'POST',
                body: JSON.stringify({ key, value }),
            });
            showSuccess(response.message || 'Setting updated.');
            await loadSettings();
        } catch (error) {
            showError(error.message || 'Failed to update setting.');
        }
    }

    function renderBackups(backups) {
        if (!backupRows) {
            return;
        }
        backupRows.innerHTML = '';

        if (!backups.length) {
            const emptyRow = document.createElement('tr');
            emptyRow.className = 'empty';
            emptyRow.innerHTML = '<td colspan="4">No backups found yet.</td>';
            backupRows.appendChild(emptyRow);
            return;
        }

        backups.forEach((backup) => {
            const row = document.createElement('tr');
            const sizeKb = Math.max(1, Math.round(backup.size_bytes / 1024));
            row.innerHTML = `
                <td>${backup.filename}</td>
                <td>${new Date(backup.modified_at).toLocaleString()}</td>
                <td>${sizeKb.toLocaleString()} KB</td>
                <td><button class="restore-button" data-filename="${backup.filename}">Restore</button></td>
            `;
            backupRows.appendChild(row);
        });

        backupRows.querySelectorAll('.restore-button').forEach((button) => {
            button.addEventListener('click', async (event) => {
                const target = event.currentTarget;
                const filename = target.dataset.filename;
                if (!filename) {
                    return;
                }
                const confirmed = window.confirm(`Restore backup \"${filename}\"? This will overwrite the current database.`);
                if (!confirmed) {
                    return;
                }
                try {
                    const response = await window.apiRequest('/admin/restore', {
                        method: 'POST',
                        body: JSON.stringify({ filename }),
                    });
                    showSuccess(response.message || 'Restore completed.');
                    await Promise.all([loadSettings(), loadBackups()]);
                } catch (error) {
                    showError(error.message || 'Failed to restore backup.');
                }
            });
        });
    }

    async function loadBackups() {
        if (!backupRows) {
            return;
        }
        try {
            const data = await window.apiRequest('/admin/backups');
            renderBackups(data.backups || []);
        } catch (error) {
            showError(error.message || 'Failed to load backups.');
        }
    }

    async function createBackup() {
        try {
            const response = await window.apiRequest('/admin/backup', { method: 'POST' });
            showSuccess(response.message || 'Backup created.');
            await loadBackups();
        } catch (error) {
            showError(error.message || 'Failed to create backup.');
        }
    }

    async function resetBlockchain() {
        const confirmed = window.confirm('This will reset the blockchain to the genesis block and delete all mined data. Continue?');
        if (!confirmed) {
            return;
        }
        const doubleCheck = window.prompt('Type RESET to confirm blockchain reset.');
        if (doubleCheck !== 'RESET') {
            showError('Blockchain reset cancelled.');
            return;
        }
        try {
            const response = await window.apiRequest('/admin/blockchain/reset', {
                method: 'POST',
                body: JSON.stringify({ confirm: true }),
            });
            showSuccess(response.message || 'Blockchain reset.');
            await loadSystemStatus();
        } catch (error) {
            showError(error.message || 'Failed to reset blockchain.');
        }
    }

    async function refreshDashboard() {
        await Promise.all([loadSystemStatus(), loadUsers(), loadOfficers(), loadSettings(), loadBackups()]);
    }

    refreshButton?.addEventListener('click', refreshDashboard);
    refreshOfficersButton?.addEventListener('click', loadOfficers);
    officerForm?.addEventListener('submit', createOfficer);
    timeoutForm?.addEventListener('submit', submitSetting);
    autoMineForm?.addEventListener('submit', submitSetting);
    createBackupButton?.addEventListener('click', createBackup);
    refreshBackupsButton?.addEventListener('click', loadBackups);
    resetBlockchainButton?.addEventListener('click', resetBlockchain);

    refreshDashboard();
});
