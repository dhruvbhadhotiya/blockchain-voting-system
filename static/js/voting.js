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
                    <td><strong>${transaction.candidate_id}</strong></td>
                    <td>${formattedTime}</td>
                    <td class="truncate" title="${transaction.vote_signature}">${transaction.vote_signature}</td>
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

        // Disable button and show loading state
        voteButton.disabled = true;
        voteButton.textContent = '⏳ Submitting...';

        try {
            const response = await window.apiRequest('/voting/transactions', {
                method: 'POST',
                body: JSON.stringify({ candidate_id: candidateId })
            });

            const selectedOption = candidateInput.options[candidateInput.selectedIndex];
            const candidateName = selectedOption.textContent;
            
            successAlert.textContent = `✅ Vote submitted successfully for ${candidateName}! Your vote has been recorded on the blockchain.`;
            successAlert.style.display = 'block';
            errorAlert.style.display = 'none';
            candidateInput.value = '';
            
            // Refresh pending transactions
            await fetchPending();
            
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
