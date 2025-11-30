document.addEventListener('DOMContentLoaded', () => {
    const successAlert = document.getElementById('officer-success');
    const errorAlert = document.getElementById('officer-error');
    const registeredEl = document.getElementById('officer-registered');
    const votesEl = document.getElementById('officer-votes');
    const pendingEl = document.getElementById('officer-pending');
    const healthEl = document.getElementById('officer-health');
    const mineForm = document.getElementById('mine-form');
    const minimumInput = document.getElementById('mine-minimum');
    const controlButtons = document.querySelectorAll('.control-buttons button');
    const electionStateEl = document.getElementById('officer-election-state');
    const electionUpdatedEl = document.getElementById('officer-election-updated');
    const candidateForm = document.getElementById('candidate-form');
    const candidateIdInput = document.getElementById('candidate-id');
    const candidateNameInput = document.getElementById('candidate-name');
    const candidateManifestoInput = document.getElementById('candidate-manifesto');
    const candidateTableBody = document.getElementById('candidate-table-body');
    const auditList = document.getElementById('audit-log');
    const voterTableBody = document.getElementById('voter-table-body');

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

    async function refreshStats() {
        try {
            const data = await window.apiRequest('/officer/dashboard');
            registeredEl.textContent = data.total_registered_voters;
            votesEl.textContent = data.total_votes_cast;
            pendingEl.textContent = data.pending_transactions;
            healthEl.textContent = data.blockchain_valid ? 'Healthy' : 'Warning';
            healthEl.style.color = data.blockchain_valid ? 'var(--success)' : 'var(--danger)';
        } catch (error) {
            showError(error.message || 'Unable to load dashboard, please ensure you are logged in.');
        }
    }

    async function refreshElectionState() {
        try {
            const state = await window.apiRequest('/officer/election/state');
            electionStateEl.textContent = state.status.replace(/_/g, ' ').toUpperCase();
            const updated = new Date(state.updated_at);
            electionUpdatedEl.textContent = `Last updated ${updated.toLocaleString()}`;
        } catch (error) {
            electionStateEl.textContent = 'Unknown';
            electionUpdatedEl.textContent = 'Last updated —';
        }
    }

    function renderCandidates(candidates) {
        candidateTableBody.innerHTML = '';
        if (!candidates.length) {
            candidateTableBody.innerHTML = `
                <tr class="no-data-row">
                    <td colspan="5" class="no-data">No candidates registered yet.</td>
                </tr>
            `;
            return;
        }

        candidates.forEach((candidate) => {
            const row = document.createElement('tr');
            row.innerHTML = `
                <td><code>${candidate.candidate_id}</code></td>
                <td>${candidate.full_name}</td>
                <td>${candidate.manifesto}</td>
                <td>${new Date(candidate.updated_at).toLocaleString()}</td>
                <td>
                    <button class="secondary" data-edit="${candidate.candidate_id}">Edit</button>
                    <button class="secondary" data-delete="${candidate.candidate_id}">Delete</button>
                </td>
            `;
            candidateTableBody.appendChild(row);
        });
    }

    async function refreshCandidates() {
        try {
            const data = await window.apiRequest('/officer/candidates');
            renderCandidates(data.candidates || []);
        } catch (error) {
            showError(error.message || 'Failed to load candidates.');
        }
    }

    function renderAuditLogs(logs) {
        auditList.innerHTML = '';
        if (!logs.length) {
            auditList.innerHTML = '<li class="no-data">No audit events recorded yet.</li>';
            return;
        }
        logs.forEach((log) => {
            const item = document.createElement('li');
            item.innerHTML = `
                <strong>${log.action.replace(/_/g, ' ').toUpperCase()}</strong>
                <span class="muted">by ${log.actor} — ${new Date(log.created_at).toLocaleString()}</span>
                <p>${log.details || 'No details provided.'}</p>
            `;
            auditList.appendChild(item);
        });
    }

    async function refreshAuditLogs() {
        try {
            const data = await window.apiRequest('/officer/logs?limit=10');
            renderAuditLogs(data.logs || []);
        } catch (error) {
            auditList.innerHTML = '<li class="no-data">Unable to load audit logs.</li>';
        }
    }

    function renderVoters(voters) {
        voterTableBody.innerHTML = '';
        if (!voters.length) {
            voterTableBody.innerHTML = `
                <tr class="no-data-row">
                    <td colspan="4" class="no-data">No voters registered yet.</td>
                </tr>
            `;
            return;
        }

        voters.forEach((voter) => {
            const row = document.createElement('tr');
            row.innerHTML = `
                <td>${voter.registration_id}</td>
                <td>${voter.full_name}</td>
                <td><code>${voter.wallet_address}</code></td>
                <td>${voter.registered_on ? new Date(voter.registered_on).toLocaleString() : '—'}</td>
            `;
            voterTableBody.appendChild(row);
        });
    }

    async function refreshVoters() {
        try {
            const data = await window.apiRequest('/officer/voters');
            renderVoters(data.voters || []);
        } catch (error) {
            voterTableBody.innerHTML = `
                <tr class="no-data-row">
                    <td colspan="4" class="no-data">Unable to load voter roster.</td>
                </tr>
            `;
        }
    }

    mineForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        try {
            const minimum = Number(minimumInput.value) || 1;
            const response = await window.apiRequest('/officer/mine', {
                method: 'POST',
                body: JSON.stringify({ minimum_transactions: minimum })
            });
            const message = response.mined ? `Block #${response.block_index} mined successfully.` : 'No block mined, not enough transactions.';
            showSuccess(message);
            await refreshStats();
        } catch (error) {
            showError(error.message || 'Mining failed.');
        }
    });

    controlButtons.forEach((button) => {
        button.addEventListener('click', async () => {
            const action = button.getAttribute('data-action');
            try {
                const response = await window.apiRequest('/officer/election/control', {
                    method: 'POST',
                    body: JSON.stringify({ action })
                });
                showSuccess(response.message);
            } catch (error) {
                showError(error.message || 'Action failed.');
            }
        });
    });

    candidateTableBody.addEventListener('click', async (event) => {
        const target = event.target;
        if (!(target instanceof HTMLButtonElement)) {
            return;
        }

        const candidateId = target.getAttribute('data-edit') || target.getAttribute('data-delete');
        if (!candidateId) {
            return;
        }

        if (target.hasAttribute('data-delete')) {
            if (!window.confirm(`Delete candidate ${candidateId}?`)) {
                return;
            }
            try {
                await window.apiRequest(`/officer/candidates/${encodeURIComponent(candidateId)}`, {
                    method: 'DELETE'
                });
                showSuccess(`Candidate ${candidateId} removed.`);
                await Promise.all([refreshCandidates(), refreshAuditLogs()]);
            } catch (error) {
                showError(error.message || 'Failed to delete candidate.');
            }
            return;
        }

        const existingRow = target.closest('tr');
        if (!existingRow) {
            return;
        }
        const cells = existingRow.querySelectorAll('td');
        candidateIdInput.value = candidateId;
        candidateNameInput.value = cells[1]?.textContent?.trim() || '';
        candidateManifestoInput.value = cells[2]?.textContent?.trim() || '';
        candidateIdInput.setAttribute('readonly', 'readonly');
        candidateForm.dataset.mode = 'edit';
        candidateForm.dataset.candidateId = candidateId;
        showSuccess(`Editing candidate ${candidateId}. Update fields and submit.`);
    });

    candidateForm.addEventListener('reset', () => {
        delete candidateForm.dataset.mode;
        delete candidateForm.dataset.candidateId;
        candidateIdInput.removeAttribute('readonly');
    });

    candidateForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        const isEdit = candidateForm.dataset.mode === 'edit';
        const candidateId = isEdit ? candidateForm.dataset.candidateId : candidateIdInput.value.trim();
        const fullName = candidateNameInput.value.trim();
        const manifesto = candidateManifestoInput.value.trim();

        if (!candidateId || !fullName || !manifesto) {
            showError('All candidate fields are required.');
            return;
        }

        try {
            if (isEdit) {
                await window.apiRequest(`/officer/candidates/${encodeURIComponent(candidateId)}`, {
                    method: 'PATCH',
                    body: JSON.stringify({ full_name: fullName, manifesto })
                });
                showSuccess(`Candidate ${candidateId} updated.`);
            } else {
                await window.apiRequest('/officer/candidates', {
                    method: 'POST',
                    body: JSON.stringify({ candidate_id: candidateId, full_name: fullName, manifesto })
                });
                showSuccess(`Candidate ${candidateId} added.`);
            }

            candidateForm.reset();
            delete candidateForm.dataset.mode;
            delete candidateForm.dataset.candidateId;
            candidateIdInput.removeAttribute('readonly');
            await Promise.all([refreshCandidates(), refreshAuditLogs()]);
        } catch (error) {
            showError(error.message || `Failed to ${isEdit ? 'update' : 'add'} candidate.`);
        }
    });

    async function initialLoad() {
        await Promise.all([
            refreshStats(),
            refreshElectionState(),
            refreshCandidates(),
            refreshAuditLogs(),
            refreshVoters(),
        ]);
    }

    initialLoad();
});
