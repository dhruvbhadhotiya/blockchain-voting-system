document.addEventListener('DOMContentLoaded', () => {
    const sessionStateEl = document.getElementById('session-state');
    const sessionUserEl = document.getElementById('session-user');
    const sessionRolesEl = document.getElementById('session-roles');
    const sessionStatusEl = document.getElementById('session-status');
    const form = document.getElementById('vote-form');
    const successAlert = document.getElementById('vote-success');
    const errorAlert = document.getElementById('vote-error');
    const candidateInput = document.getElementById('candidate-input');
    const pendingTableBody = document.querySelector('#pending-table tbody');
    const refreshButton = document.getElementById('refresh-pending');
    const voteButton = form.querySelector('button[type="submit"]');
    const statusPanel = document.getElementById('vote-status-panel');
    const statusBadge = document.getElementById('vote-status-badge');
    const statusTitle = document.getElementById('vote-status-title');
    const statusMessage = document.getElementById('vote-status-message');
    const statusTxid = document.getElementById('vote-status-txid');

    const POLL_INTERVAL_MS = 1500;
    const POLL_TIMEOUT_MS = 60000;
    let activePollToken = 0;

    function updateVoteStatus(kind, title, message, txid) {
        if (!statusPanel) return;
        statusPanel.hidden = false;
        statusBadge.className = `vote-status-badge ${kind}`;
        statusBadge.textContent = kind === 'mined'
            ? 'INCLUDED'
            : kind === 'pending'
                ? 'PENDING'
                : kind.toUpperCase();
        statusTitle.textContent = title;
        statusMessage.textContent = message;
        statusTxid.textContent = txid || '—';
    }

    function sleep(ms) {
        return new Promise((resolve) => setTimeout(resolve, ms));
    }

    async function pollTransactionStatus(txid, candidateName) {
        const token = ++activePollToken;
        const startedAt = Date.now();

        while (token === activePollToken && Date.now() - startedAt < POLL_TIMEOUT_MS) {
            try {
                const status = await window.apiRequest(`/voting/transactions/${encodeURIComponent(txid)}`);
                if (token !== activePollToken) return;

                if (status.status === 'mined') {
                    const blockNumber = status.block_index ?? status.height;
                    const message = `Vote for ${candidateName} is included in block #${blockNumber}.`;
                    updateVoteStatus('mined', 'Vote included on-chain', message, txid);
                    successAlert.textContent = `✅ ${message}`;
                    successAlert.style.display = 'block';
                    errorAlert.style.display = 'none';
                    await fetchPending();
                    return;
                }

                if (status.status === 'unknown') {
                    const message = 'The transaction is no longer in the mempool or chain. Please check your vote status or contact an officer.';
                    updateVoteStatus('warning', 'Transaction not found', message, txid);
                    errorAlert.textContent = `⚠️ ${message}`;
                    errorAlert.style.display = 'block';
                    await fetchPending();
                    return;
                }

                const elapsedSeconds = Math.floor((Date.now() - startedAt) / 1000);
                updateVoteStatus(
                    'pending',
                    'Vote accepted — waiting for mining',
                    `Vote for ${candidateName} is in the mempool and waiting for inclusion in a block (${elapsedSeconds}s elapsed).`,
                    txid
                );
            } catch (error) {
                if (token !== activePollToken) return;
                if (error.status === 401 || error.status === 403 || error.status === 404) {
                    updateVoteStatus(
                        'error',
                        'Unable to check transaction status',
                        error.message || 'Status polling failed.',
                        txid
                    );
                    return;
                }
                console.warn('Transaction status poll failed, retrying:', error);
            }
            await sleep(POLL_INTERVAL_MS);
        }

        if (token === activePollToken) {
            updateVoteStatus(
                'pending',
                'Vote still pending',
                `Vote for ${candidateName} is still waiting in the mempool. It will be included once a block is mined.`,
                txid
            );
            successAlert.textContent = '✅ Vote submitted and waiting for block inclusion. The transaction remains in the mempool.';
            successAlert.style.display = 'block';
            await fetchPending();
        }
    }

    async function fetchCandidates() {
        try {
            const data = await window.apiRequest('/voting/candidates');
            candidateInput.innerHTML = '<option value="">-- Choose a candidate --</option>';
            
            if (data.candidates.length === 0) {
                candidateInput.innerHTML = '<option value="">No candidates available</option>';
                voteButton.disabled = true;
                errorAlert.textContent = '⚠️ No candidates are currently registered. Please check back later.';
                errorAlert.style.display = 'block';
                return;
            }
            
            data.candidates.forEach(candidate => {
                const option = document.createElement('option');
                option.value = candidate.candidate_id;
                option.textContent = `${candidate.full_name} - ${candidate.candidate_id}`;
                candidateInput.appendChild(option);
            });
        } catch (error) {
            candidateInput.innerHTML = '<option value="">Error loading candidates</option>';
            errorAlert.textContent = '⚠️ Failed to load candidates. Please refresh the page.';
            errorAlert.style.display = 'block';
        }
    }

    async function fetchSession() {
        try {
            const session = await window.apiRequest('/voting/session');
            const statusCards = sessionStatusEl.querySelectorAll('.status-card');
            
            if (session.authenticated) {
                sessionStateEl.textContent = '✅ Authenticated';
                sessionUserEl.textContent = session.user;
                sessionRolesEl.textContent = (session.roles || []).join(', ');
                
                // Add authenticated styling to first card
                statusCards[0].classList.add('authenticated');
            } else {
                sessionStateEl.textContent = '❌ Not Authenticated';
                sessionUserEl.textContent = '—';
                sessionRolesEl.textContent = '—';
                
                // Show error and disable form
                errorAlert.textContent = '⚠️ You must be logged in to vote. Please login first.';
                errorAlert.style.display = 'block';
                voteButton.disabled = true;
            }
        } catch (error) {
            sessionStateEl.textContent = '⚠️ Error';
            errorAlert.textContent = 'Error retrieving session information.';
            errorAlert.style.display = 'block';
        }
    }

    async function fetchPending() {
        try {
            const data = await window.apiRequest('/voting/pending');
            pendingTableBody.innerHTML = '';
            
            if (data.pending_transactions.length === 0) {
                pendingTableBody.innerHTML = `
                    <tr>
                        <td colspan="4" class="empty-state">
                            <p>📭 No pending transactions at the moment.</p>
                        </td>
                    </tr>
                `;
                return;
            }
            
            data.pending_transactions.forEach((transaction, index) => {
                const row = document.createElement('tr');
                const timestamp = new Date(transaction.timestamp * 1000);
                const formattedTime = timestamp.toLocaleString('en-US', {
                    month: 'short',
                    day: 'numeric',
                    year: 'numeric',
                    hour: '2-digit',
                    minute: '2-digit'
                });
                
                row.innerHTML = `
                    <td>${index + 1}</td>
                    <td><strong>${transaction.candidate_id || transaction.type}</strong></td>
                    <td>${formattedTime}</td>
                    <td class="truncate" title="${transaction.vote_signature || transaction.signature || ''}">${transaction.vote_signature || transaction.signature || ''}</td>
                `;
                pendingTableBody.appendChild(row);
            });
        } catch (error) {
            pendingTableBody.innerHTML = `
                <tr>
                    <td colspan="4" class="empty-state">
                        <p>⚠️ Unable to load pending transactions.</p>
                    </td>
                </tr>
            `;
        }
    }

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        
        const candidateId = candidateInput.value;
        
        if (!candidateId) {
            errorAlert.textContent = '⚠️ Please select a candidate.';
            errorAlert.style.display = 'block';
            successAlert.style.display = 'none';
            return;
        }

        const selectedOption = candidateInput.options[candidateInput.selectedIndex];
        const candidateName = selectedOption ? selectedOption.textContent : candidateId;

        // Disable button and show loading state
        voteButton.disabled = true;
        voteButton.textContent = '⏳ Submitting...';

        try {
            const response = await window.apiRequest('/voting/transactions', {
                method: 'POST',
                body: JSON.stringify({ candidate_id: candidateId })
            });

            const txid = response.txid || (response.transaction && response.transaction.txid);
            candidateInput.value = '';

            if (response.mined) {
                const blockNumber = response.block_index;
                const message = `Vote for ${candidateName} is included in block #${blockNumber}.`;
                updateVoteStatus('mined', 'Vote included on-chain', message, txid);
                successAlert.textContent = `✅ ${message}`;
                successAlert.style.display = 'block';
                errorAlert.style.display = 'none';
                await fetchPending();
            } else {
                updateVoteStatus(
                    'pending',
                    'Vote accepted — waiting for mining',
                    `Vote for ${candidateName} has been signed and submitted to the mempool.`,
                    txid
                );
                successAlert.textContent = `✅ Vote submitted for ${candidateName}. Waiting for block inclusion...`;
                successAlert.style.display = 'block';
                errorAlert.style.display = 'none';

                // Refresh pending immediately, then poll inclusion status in the background.
                await fetchPending();
                pollTransactionStatus(txid, candidateName);
            }

            // Scroll to success message
            successAlert.scrollIntoView({ behavior: 'smooth', block: 'center' });
        } catch (error) {
            errorAlert.textContent = `❌ ${error.message || 'Failed to submit vote. Please try again.'}`;
            errorAlert.style.display = 'block';
            successAlert.style.display = 'none';
            
            // Scroll to error message
            errorAlert.scrollIntoView({ behavior: 'smooth', block: 'center' });
        } finally {
            // Re-enable button
            voteButton.disabled = false;
            voteButton.textContent = '🗳️ Submit Vote';
        }
    });

    refreshButton.addEventListener('click', async () => {
        refreshButton.textContent = '⏳ Refreshing...';
        refreshButton.disabled = true;
        
        await fetchPending();
        
        refreshButton.textContent = '🔄 Refresh';
        refreshButton.disabled = false;
    });

    // Add input validation feedback
    candidateInput.addEventListener('change', () => {
        if (candidateInput.value) {
            candidateInput.style.borderColor = 'rgba(16, 185, 129, 0.5)';
        } else {
            candidateInput.style.borderColor = 'rgba(102, 126, 234, 0.2)';
        }
    });

    // Initialize
    fetchCandidates();
    fetchSession();
    fetchPending();
    
    // Auto-refresh pending transactions every 10 seconds
    setInterval(fetchPending, 10000);
});
