document.addEventListener('DOMContentLoaded', () => {
    const successAlert = document.getElementById('officer-success');
    const errorAlert = document.getElementById('officer-error');
    const registeredEl = document.getElementById('officer-registered');
    const votesEl = document.getElementById('officer-votes');
    const pendingEl = document.getElementById('officer-pending');
    const healthEl = document.getElementById('officer-health');
    const mineForm = document.getElementById('mine-form');
    const mineButton = mineForm ? mineForm.querySelector('button[type="submit"]') : null;
    const minimumInput = document.getElementById('mine-minimum');
    const controlButtons = document.querySelectorAll('.control-buttons button');
    const electionStateEl = document.getElementById('officer-election-state');
    const electionUpdatedEl = document.getElementById('officer-election-updated');
    const heightEl = document.getElementById('officer-height');
    const nodeIdEl = document.getElementById('officer-node-id');
    const peersCountEl = document.getElementById('officer-peers-count');
    const minerStateEl = document.getElementById('officer-miner-state');
    const difficultyEl = document.getElementById('officer-difficulty');
    const nextDifficultyEl = document.getElementById('officer-next-difficulty');
    const workEl = document.getElementById('officer-work');
    const tipEl = document.getElementById('officer-tip');
    const mempoolSummaryEl = document.getElementById('officer-mempool-summary');
    const mempoolBody = document.getElementById('officer-mempool-body');
    const refreshMempoolButton = document.getElementById('refresh-mempool');
    const nodeSummaryEl = document.getElementById('officer-node-summary');
    const peersBody = document.getElementById('officer-peers-body');
    const refreshNetworkButton = document.getElementById('refresh-network');
    const exportJsonButton = document.getElementById('export-json');
    const exportCsvButton = document.getElementById('export-csv');
    const exportStatusEl = document.getElementById('export-status');
    const candidateForm = document.getElementById('candidate-form');
    const candidateIdInput = document.getElementById('candidate-id');
    const candidateNameInput = document.getElementById('candidate-name');
    const candidateManifestoInput = document.getElementById('candidate-manifesto');
    const candidateTableBody = document.getElementById('candidate-table-body');
    const auditList = document.getElementById('audit-log');
    const voterTableBody = document.getElementById('voter-table-body');

    function escapeHtml(value) {
        const text = value === null || value === undefined ? '' : String(value);
        return text
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function truncate(value, max = 18) {
        if (!value) return '—';
        const text = String(value);
        if (text.length <= max) return text;
        return `${text.slice(0, 8)}…${text.slice(-6)}`;
    }

    function formatTimestamp(value) {
        if (value === null || value === undefined || value === '') return '—';
        const number = Number(value);
        if (Number.isFinite(number) && number > 0) {
            return new Date(number * 1000).toLocaleString();
        }
        const parsed = new Date(value);
        return Number.isNaN(parsed.getTime()) ? '—' : parsed.toLocaleString();
    }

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
            if (heightEl) heightEl.textContent = data.height;
            if (nodeIdEl) nodeIdEl.textContent = `Node ${truncate(data.node_id, 16)}`;
            if (peersCountEl) peersCountEl.textContent = data.peer_count;
            if (minerStateEl) {
                minerStateEl.textContent = `Miner ${data.miner_enabled ? 'enabled' : 'manual'} · ${data.running ? 'running' : 'idle'}`;
            }
            if (difficultyEl) difficultyEl.textContent = data.difficulty;
            if (nextDifficultyEl) nextDifficultyEl.textContent = `Next ${data.next_difficulty}`;
            if (workEl) workEl.textContent = Number(data.cumulative_work).toLocaleString();
            if (tipEl) tipEl.textContent = `Tip ${truncate(data.tip_hash, 16)}`;
            if (tipEl) tipEl.title = data.tip_hash || '';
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

    function transactionDetails(tx) {
        const payload = (tx && typeof tx.payload === 'object' && tx.payload) || {};
        switch (tx.type) {
            case 'vote':
                return `Vote for ${tx.candidate_id || payload.candidate_id || '—'}`;
            case 'add_candidate':
            case 'update_candidate':
            case 'delete_candidate':
                return `Candidate ${tx.candidate_id || payload.candidate_id || '—'}`;
            case 'register_voter':
                return `Voter ${tx.voter_id || payload.voter_id || tx.wallet_address || payload.wallet_address || '—'}`;
            case 'election_start':
            case 'election_pause':
            case 'election_end':
                return `Election ${tx.election_id || payload.election_id || '—'}`;
            case 'add_officer':
            case 'revoke_officer':
                return `Officer ${tx.wallet_address || payload.wallet_address || '—'}`;
            default: {
                const keys = Object.keys(payload);
                if (!keys.length) return '—';
                const first = payload[keys[0]];
                return `${keys[0]}: ${typeof first === 'object' ? JSON.stringify(first) : first}`;
            }
        }
    }

    function renderMempool(data) {
        if (!mempoolBody) return;
        const transactions = data.transactions || [];
        if (mempoolSummaryEl) {
            mempoolSummaryEl.textContent = transactions.length
                ? `${transactions.length} pending transaction${transactions.length === 1 ? '' : 's'} waiting for inclusion in block #${data.next_height}.`
                : `No pending transactions. The next block will be #${data.next_height}.`;
        }
        mempoolBody.innerHTML = '';
        if (!transactions.length) {
            mempoolBody.innerHTML = `
                <tr class="no-data-row">
                    <td colspan="5" class="no-data">Mempool is empty — nothing waiting to be mined.</td>
                </tr>
            `;
            return;
        }
        transactions.forEach((tx) => {
            const row = document.createElement('tr');
            const txid = tx.txid || '';
            row.innerHTML = `
                <td><code title="${escapeHtml(txid)}">${escapeHtml(truncate(txid, 20))}</code></td>
                <td><span class="tx-type-pill">${escapeHtml(tx.type || 'unknown')}</span></td>
                <td>${escapeHtml(transactionDetails(tx))}</td>
                <td><code title="${escapeHtml(tx.sender_address || '')}">${escapeHtml(truncate(tx.sender_address, 20))}</code></td>
                <td>${escapeHtml(formatTimestamp(tx.timestamp))}</td>
            `;
            mempoolBody.appendChild(row);
        });
    }

    async function refreshMempool() {
        if (!mempoolBody) return;
        try {
            const data = await window.apiRequest('/officer/mempool');
            renderMempool(data);
        } catch (error) {
            if (mempoolSummaryEl) mempoolSummaryEl.textContent = 'Unable to load mempool.';
            mempoolBody.innerHTML = `
                <tr class="no-data-row">
                    <td colspan="5" class="no-data">Unable to load pending transactions.</td>
                </tr>
            `;
        }
    }

    function peerHealth(peer) {
        if (peer.consecutive_failures > 0) return { label: 'Degraded', cls: 'degraded' };
        if (peer.last_success_at !== null && peer.last_success_at !== undefined) {
            return { label: 'Healthy', cls: 'healthy' };
        }
        return { label: 'Unseen', cls: 'unknown' };
    }

    function renderPeers(data) {
        if (!peersBody) return;
        const peers = data.peers || [];
        if (nodeSummaryEl) {
            const known = (data.known_peers || []).length;
            const parts = [
                `Node ${truncate(data.node_id, 16)}`,
                data.node_url ? `advertised at ${data.node_url}` : 'no public node URL advertised',
                `${peers.length} configured peer${peers.length === 1 ? '' : 's'}`,
                `${known} known node ID${known === 1 ? '' : 's'}`,
                `network ${data.network_id || '—'}`,
                `height ${data.height ?? '—'}`,
            ];
            nodeSummaryEl.textContent = parts.join(' · ');
        }
        peersBody.innerHTML = '';
        if (!peers.length) {
            peersBody.innerHTML = `
                <tr class="no-data-row">
                    <td colspan="6" class="no-data">No peers configured — this node is running in single-node mode.</td>
                </tr>
            `;
            return;
        }
        peers.forEach((peer) => {
            const health = peerHealth(peer);
            const row = document.createElement('tr');
            row.innerHTML = `
                <td><code title="${escapeHtml(peer.url || '')}">${escapeHtml(peer.url || '—')}</code></td>
                <td><code title="${escapeHtml(peer.node_id || '')}">${escapeHtml(truncate(peer.node_id, 18))}</code></td>
                <td><span class="peer-health ${health.cls}">${health.label}</span></td>
                <td>${escapeHtml(peer.consecutive_failures ?? 0)}</td>
                <td>${escapeHtml(formatTimestamp(peer.last_success_at))}</td>
                <td>${peer.last_error ? escapeHtml(peer.last_error) : '—'}</td>
            `;
            peersBody.appendChild(row);
        });
    }

    async function refreshNetwork() {
        if (!peersBody) return;
        try {
            const data = await window.apiRequest('/officer/peers');
            renderPeers(data);
        } catch (error) {
            if (nodeSummaryEl) nodeSummaryEl.textContent = 'Unable to load node status.';
            peersBody.innerHTML = `
                <tr class="no-data-row">
                    <td colspan="6" class="no-data">Unable to load network peers.</td>
                </tr>
            `;
        }
    }

    async function downloadAudit(format) {
        if (!exportStatusEl) return;
        exportStatusEl.textContent = `Preparing ${format.toUpperCase()} export...`;
        try {
            const response = await fetch(`/officer/audit/export?format=${encodeURIComponent(format)}`, {
                method: 'GET',
                credentials: 'same-origin',
                headers: { 'Accept': format === 'json' ? 'application/json' : 'text/csv' },
            });
            if (!response.ok) {
                let message = `Export failed (HTTP ${response.status})`;
                try {
                    const data = await response.json();
                    if (data && data.error) message = data.error;
                } catch (parseError) {
                    // keep default message
                }
                throw new Error(message);
            }
            const blob = await response.blob();
            const disposition = response.headers.get('Content-Disposition') || '';
            const match = /filename="?([^";]+)"?/i.exec(disposition);
            const filename = match ? match[1] : `chain-audit.${format}`;
            const url = URL.createObjectURL(blob);
            const anchor = document.createElement('a');
            anchor.href = url;
            anchor.download = filename;
            document.body.appendChild(anchor);
            anchor.click();
            anchor.remove();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
            exportStatusEl.textContent = `Exported ${format.toUpperCase()} as ${filename}.`;
            showSuccess(`Chain audit ${format.toUpperCase()} exported.`);
            await refreshAuditLogs();
        } catch (error) {
            exportStatusEl.textContent = error.message || `Unable to export ${format.toUpperCase()}.`;
            showError(error.message || `Unable to export ${format.toUpperCase()}.`);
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
                <td><code>${escapeHtml(candidate.candidate_id)}</code></td>
                <td>${escapeHtml(candidate.full_name)}</td>
                <td>${escapeHtml(candidate.manifesto)}</td>
                <td>${escapeHtml(new Date(candidate.updated_at).toLocaleString())}</td>
                <td>
                    <button class="secondary" data-edit="${escapeHtml(candidate.candidate_id)}">Edit</button>
                    <button class="secondary" data-delete="${escapeHtml(candidate.candidate_id)}">Delete</button>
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
                <strong>${escapeHtml(log.action.replace(/_/g, ' ').toUpperCase())}</strong>
                <span class="muted">by ${escapeHtml(log.actor)} — ${escapeHtml(new Date(log.created_at).toLocaleString())}</span>
                <p>${escapeHtml(log.details || 'No details provided.')}</p>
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
                <td>${escapeHtml(voter.registration_id)}</td>
                <td>${escapeHtml(voter.full_name)}</td>
                <td><code>${escapeHtml(voter.wallet_address)}</code></td>
                <td>${escapeHtml(voter.registered_on ? new Date(voter.registered_on).toLocaleString() : '—')}</td>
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
        const originalLabel = mineButton ? mineButton.textContent : '';
        if (mineButton) {
            mineButton.disabled = true;
            mineButton.textContent = '⏳ Mining...';
        }
        try {
            const minimum = Number(minimumInput.value) || 1;
            const response = await window.apiRequest('/officer/mine', {
                method: 'POST',
                body: JSON.stringify({ minimum_transactions: minimum })
            });
            const message = response.mined ? `Block #${response.block_index} mined successfully.` : 'No block mined, not enough transactions.';
            showSuccess(message);
            await Promise.all([
                refreshStats(),
                refreshMempool(),
                refreshNetwork(),
                refreshElectionState(),
                refreshAuditLogs(),
            ]);
        } catch (error) {
            showError(error.message || 'Mining failed.');
        } finally {
            if (mineButton) {
                mineButton.disabled = false;
                mineButton.textContent = originalLabel;
            }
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
                await Promise.all([
                    refreshElectionState(),
                    refreshStats(),
                    refreshMempool(),
                    refreshAuditLogs(),
                ]);
            } catch (error) {
                showError(error.message || 'Action failed.');
            }
        });
    });

    if (refreshMempoolButton) {
        refreshMempoolButton.addEventListener('click', async () => {
            refreshMempoolButton.disabled = true;
            refreshMempoolButton.textContent = '⏳ Refreshing...';
            await refreshMempool();
            refreshMempoolButton.disabled = false;
            refreshMempoolButton.textContent = '🔄 Refresh';
        });
    }

    if (refreshNetworkButton) {
        refreshNetworkButton.addEventListener('click', async () => {
            refreshNetworkButton.disabled = true;
            refreshNetworkButton.textContent = '⏳ Refreshing...';
            await Promise.all([refreshNetwork(), refreshStats()]);
            refreshNetworkButton.disabled = false;
            refreshNetworkButton.textContent = '🔄 Refresh';
        });
    }

    if (exportJsonButton) {
        exportJsonButton.addEventListener('click', () => downloadAudit('json'));
    }
    if (exportCsvButton) {
        exportCsvButton.addEventListener('click', () => downloadAudit('csv'));
    }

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
                await Promise.all([refreshCandidates(), refreshAuditLogs(), refreshStats()]);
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
            await Promise.all([refreshCandidates(), refreshAuditLogs(), refreshStats()]);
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
            refreshMempool(),
            refreshNetwork(),
        ]);
    }

    initialLoad();
});
