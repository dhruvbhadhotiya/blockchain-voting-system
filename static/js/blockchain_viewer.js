document.addEventListener('DOMContentLoaded', () => {
    const lengthEl = document.getElementById('chain-length');
    const validEl = document.getElementById('chain-valid');
    const pendingEl = document.getElementById('chain-pending');
    const latestBlockEl = document.getElementById('latest-block');
    const totalTransactionsEl = document.getElementById('total-transactions');
    const badgeEl = document.getElementById('chain-valid-badge');
    const nodeStatusEl = document.getElementById('node-status');
    const nodeIdCaptionEl = document.getElementById('node-id-caption');
    const difficultyEl = document.getElementById('chain-difficulty');
    const nextDifficultyCaptionEl = document.getElementById('next-difficulty-caption');
    const workEl = document.getElementById('chain-work');
    const tipCaptionEl = document.getElementById('tip-caption');
    const peersStatEl = document.getElementById('chain-peers');
    const carousel = document.getElementById('blocks-carousel');
    const carouselButtons = document.querySelectorAll('.carousel-btn');
    const searchForm = document.getElementById('search-form');
    const searchInput = document.getElementById('search-query');
    const searchType = document.getElementById('search-type');
    const searchError = document.getElementById('search-error');
    const searchResults = document.getElementById('search-results');
    const advancedFilters = document.getElementById('advanced-filters');
    const advancedToggle = document.getElementById('advanced-search-toggle');
    const mempoolSummaryEl = document.getElementById('mempool-summary');
    const mempoolListEl = document.getElementById('mempool-list');
    const peersSummaryEl = document.getElementById('peers-summary');
    const peersListEl = document.getElementById('peers-list');
    const refreshNetworkDataBtn = document.getElementById('refresh-network-data');
    const proofDrawer = document.getElementById('proof-drawer');
    const proofBackdrop = document.getElementById('proof-backdrop');
    const proofCloseButton = document.getElementById('proof-close');
    const proofTitleEl = document.getElementById('proof-title');
    const proofStatusEl = document.getElementById('proof-status');
    const proofMessageEl = document.getElementById('proof-message');
    const proofDetailsEl = document.getElementById('proof-details');
    const proofStepsSection = document.getElementById('proof-steps-section');
    const proofSiblingsEl = document.getElementById('proof-siblings');

    let blocksCache = [];
    let filteredBlocks = [];
    let currentFilter = 'all';
    let cumulativeWorkByHeight = new Map();
    let proofRequestToken = 0;

    // Carousel navigation
    carouselButtons.forEach((button) => {
        button.addEventListener('click', () => {
            if (!carousel) return;
            const direction = button.dataset.direction === 'next' ? 1 : -1;
            const sampleCard = carousel.querySelector('.block-card');
            const cardWidth = sampleCard ? sampleCard.getBoundingClientRect().width : 320;
            const gap = 24;
            carousel.scrollBy({ left: (cardWidth + gap) * direction, behavior: 'smooth' });
        });
    });

    // Advanced search toggle
    advancedToggle.addEventListener('click', () => {
        const isVisible = advancedFilters.style.display !== 'none';
        advancedFilters.style.display = isVisible ? 'none' : 'block';
        advancedToggle.textContent = isVisible ? 'Advanced Filters' : 'Hide Filters';
    });

    // Filter buttons
    document.getElementById('filter-all').addEventListener('click', () => setFilter('all'));
    document.getElementById('filter-with-votes').addEventListener('click', () => setFilter('votes'));
    document.getElementById('filter-recent').addEventListener('click', () => setFilter('recent'));
    document.getElementById('refresh-chain').addEventListener('click', loadChain);
    if (refreshNetworkDataBtn) {
        refreshNetworkDataBtn.addEventListener('click', loadChain);
    }

    // Proof drawer controls
    if (proofCloseButton) proofCloseButton.addEventListener('click', closeProofDrawer);
    if (proofBackdrop) proofBackdrop.addEventListener('click', closeProofDrawer);
    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && proofDrawer && proofDrawer.classList.contains('open')) {
            closeProofDrawer();
        }
    });
    document.addEventListener('click', (event) => {
        const trigger = event.target.closest('[data-proof-txid]');
        if (!trigger) return;
        event.preventDefault();
        openProofDrawer(trigger.getAttribute('data-proof-txid'));
    });

    function escapeHtml(value) {
        const text = value === null || value === undefined ? '' : String(value);
        return text
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function formatTimestamp(timestamp) {
        if (!timestamp) return '—';
        const date = new Date(Number(timestamp) * 1000);
        if (Number.isNaN(date.getTime())) return '—';
        return date.toLocaleString();
    }

    function formatEpoch(value) {
        if (value === null || value === undefined || value === '') return '—';
        const number = Number(value);
        if (!Number.isFinite(number)) return '—';
        return new Date(number * 1000).toLocaleString();
    }

    function truncate(value, max = 20) {
        if (!value) return '—';
        const text = String(value);
        if (text.length <= max) return text;
        return `${text.slice(0, 8)}…${text.slice(-6)}`;
    }

    function setProofStatus(kind, label) {
        if (!proofStatusEl) return;
        proofStatusEl.className = `proof-status ${kind}`;
        proofStatusEl.textContent = label;
    }

    function setProofDetails(entries) {
        if (!proofDetailsEl) return;
        proofDetailsEl.innerHTML = '';
        entries.forEach(([label, value, isCode]) => {
            const wrapper = document.createElement('div');
            const dt = document.createElement('dt');
            dt.textContent = label;
            const dd = document.createElement('dd');
            if (isCode) {
                const code = document.createElement('code');
                code.textContent = value === null || value === undefined ? '—' : String(value);
                dd.appendChild(code);
            } else {
                dd.textContent = value === null || value === undefined ? '—' : String(value);
            }
            wrapper.append(dt, dd);
            proofDetailsEl.appendChild(wrapper);
        });
    }

    function closeProofDrawer() {
        if (!proofDrawer) return;
        proofDrawer.classList.remove('open');
        proofDrawer.setAttribute('aria-hidden', 'true');
        if (proofBackdrop) proofBackdrop.hidden = true;
        proofRequestToken += 1;
    }

    async function openProofDrawer(txid) {
        if (!proofDrawer || !txid) return;
        proofDrawer.classList.add('open');
        proofDrawer.setAttribute('aria-hidden', 'false');
        if (proofBackdrop) proofBackdrop.hidden = false;
        proofTitleEl.textContent = `Transaction ${truncate(txid, 22)}`;
        proofMessageEl.textContent = '';
        setProofDetails([['Transaction ID', txid, true]]);
        proofStepsSection.hidden = true;
        proofSiblingsEl.innerHTML = '';
        setProofStatus('loading', 'Loading proof…');

        const token = ++proofRequestToken;
        try {
            const data = await window.apiRequest(`/api/tx/${encodeURIComponent(txid)}/proof`);
            if (token !== proofRequestToken) return;

            let clientVerified = null;
            if (window.crypto && window.crypto.subtle) {
                try {
                    clientVerified = await verifyMerkleProofLocally(data);
                } catch (error) {
                    console.warn('Browser Merkle verification unavailable:', error);
                }
                if (token !== proofRequestToken) return;
            }

            const valid = Boolean(data.verified) && clientVerified !== false;
            setProofStatus(valid ? 'valid' : 'invalid', valid ? 'Proof verified' : 'Proof failed verification');
            if (clientVerified === true) {
                proofMessageEl.textContent = 'The server verified this inclusion proof and the browser independently reproduced the Merkle root.';
            } else if (clientVerified === false) {
                proofMessageEl.textContent = 'Browser verification could not reproduce the Merkle root from the supplied proof.';
            } else {
                proofMessageEl.textContent = 'The server verified this inclusion proof. Browser-side SHA-256 verification is unavailable in this context.';
            }

            setProofDetails([
                ['Transaction ID', data.txid, true],
                ['Block height', data.block ? `#${data.block.height}` : '—', false],
                ['Block hash', data.block ? data.block.hash : '—', true],
                ['Merkle root', data.merkle_root, true],
                ['Leaf position', `${Number(data.leaf_index) + 1} of ${data.leaves_count}`, false],
                ['Proof steps', `${(data.siblings || []).length}`, false],
                ['Server verification', data.verified ? 'Passed' : 'Failed', false],
                ['Browser verification', clientVerified === null ? 'Unavailable' : (clientVerified ? 'Passed' : 'Failed'), false],
            ]);

            proofStepsSection.hidden = false;
            proofSiblingsEl.innerHTML = '';
            (data.siblings || []).forEach((step) => {
                const item = document.createElement('li');
                item.dataset.position = step.position;
                const code = document.createElement('code');
                code.textContent = step.hash;
                item.appendChild(code);
                proofSiblingsEl.appendChild(item);
            });
        } catch (error) {
            if (token !== proofRequestToken) return;
            if (error.status === 409) {
                setProofStatus('pending', 'Transaction pending');
                proofMessageEl.textContent = error.message || 'The transaction is still in the mempool. A Merkle proof becomes available once it is mined into a block.';
            } else if (error.status === 404) {
                setProofStatus('error', 'Transaction not found');
                proofMessageEl.textContent = error.message || 'No transaction with that ID exists in the chain or mempool.';
            } else {
                setProofStatus('error', 'Unable to load proof');
                proofMessageEl.textContent = error.message || 'The proof could not be loaded. Please try again.';
            }
            proofStepsSection.hidden = true;
        }
    }

    function hexToBytes(hex) {
        const bytes = new Uint8Array(hex.length / 2);
        for (let i = 0; i < bytes.length; i += 1) {
            bytes[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
        }
        return bytes;
    }

    function bytesToHex(buffer) {
        return Array.from(new Uint8Array(buffer))
            .map((byte) => byte.toString(16).padStart(2, '0'))
            .join('');
    }

    async function verifyMerkleProofLocally(data) {
        let current = String(data.txid).toLowerCase();
        const proof = data.proof || {};
        for (const step of data.siblings || []) {
            const left = step.position === 'left' ? step.hash : current;
            const right = step.position === 'left' ? current : step.hash;
            const combined = new Uint8Array([...hexToBytes(left), ...hexToBytes(right)]);
            const digest = await window.crypto.subtle.digest('SHA-256', combined);
            current = bytesToHex(digest);
        }
        const expectedRoot = data.merkle_root || proof.root;
        return current === expectedRoot;
    }

    function setFilter(filterType) {
        currentFilter = filterType;
        document.querySelectorAll('.filter-btn').forEach(btn => btn.classList.remove('active'));
        document.getElementById(`filter-${filterType}`).classList.add('active');
        applyFilter();
    }

    function applyFilter() {
        switch (currentFilter) {
            case 'votes':
                filteredBlocks = blocksCache.filter(block => block.transactions && block.transactions.length > 0);
                break;
            case 'recent':
                filteredBlocks = blocksCache.slice(-10);
                break;
            default:
                filteredBlocks = [...blocksCache];
        }
        renderBlocks(filteredBlocks);
    }

    function updateStatusUI(status, peersData) {
        if (!status) return;
        if (nodeStatusEl) {
            nodeStatusEl.textContent = `${status.running ? 'Running' : 'Idle'} · ${status.miner_enabled ? 'miner on' : 'miner off'}`;
        }
        if (nodeIdCaptionEl) {
            nodeIdCaptionEl.textContent = `Node ${truncate(status.node_id, 22)}`;
            nodeIdCaptionEl.title = status.node_id || '';
        }
        if (difficultyEl) difficultyEl.textContent = status.difficulty;
        if (nextDifficultyCaptionEl) nextDifficultyCaptionEl.textContent = `Next ${status.next_difficulty}`;
        if (workEl) workEl.textContent = Number(status.cumulative_work).toLocaleString();
        if (tipCaptionEl) {
            tipCaptionEl.textContent = `Tip ${truncate(status.tip_hash, 18)}`;
            tipCaptionEl.title = status.tip_hash || '';
        }
        if (peersStatEl) {
            const count = status.peer_count ?? (peersData ? (peersData.peers || []).length : 0);
            peersStatEl.textContent = count;
        }
    }

    function renderMempool(data) {
        if (!mempoolListEl) return;
        if (!data) {
            if (mempoolSummaryEl) mempoolSummaryEl.textContent = 'Mempool unavailable.';
            mempoolListEl.innerHTML = '<p class="compact-empty">Unable to load mempool.</p>';
            return;
        }
        const transactions = data.transactions || [];
        if (mempoolSummaryEl) {
            mempoolSummaryEl.textContent = transactions.length
                ? `${transactions.length} pending transaction${transactions.length === 1 ? '' : 's'} waiting for block #${data.next_height}.`
                : 'Mempool is empty — no transactions waiting for the next block.';
        }
        mempoolListEl.innerHTML = '';
        if (!transactions.length) {
            mempoolListEl.innerHTML = '<p class="compact-empty">No pending transactions.</p>';
            return;
        }
        transactions.forEach((tx) => {
            const item = document.createElement('div');
            item.className = 'compact-item';
            const txid = tx.txid || '';
            item.innerHTML = `
                <div class="compact-item-top">
                    <span class="compact-item-title">${escapeHtml(transactionTitle(tx))}</span>
                    <span class="pill type">${escapeHtml(tx.type || 'tx')}</span>
                </div>
                <div class="compact-item-meta">TXID: <code title="${escapeHtml(txid)}">${escapeHtml(truncate(txid, 34))}</code></div>
                <div class="compact-item-meta">Sender: <code title="${escapeHtml(tx.sender_address || '')}">${escapeHtml(truncate(tx.sender_address, 34))}</code> · ${escapeHtml(formatTimestamp(tx.timestamp))}</div>
                <div>
                    <button type="button" class="proof-trigger" data-proof-txid="${escapeHtml(txid)}">Check inclusion</button>
                </div>
            `;
            mempoolListEl.appendChild(item);
        });
    }

    function renderPeers(data) {
        if (!peersListEl) return;
        if (!data) {
            if (peersSummaryEl) peersSummaryEl.textContent = 'Peer data unavailable.';
            peersListEl.innerHTML = '<p class="compact-empty">Unable to load network peers.</p>';
            return;
        }
        const peers = data.peers || [];
        const known = data.known_peers || [];
        if (peersSummaryEl) {
            peersSummaryEl.textContent = `${peers.length} configured peer${peers.length === 1 ? '' : 's'} · ${known.length} known node ID${known.length === 1 ? '' : 's'} · ${data.node_url || 'no public node URL'}`;
        }
        peersListEl.innerHTML = '';
        if (!peers.length) {
            peersListEl.innerHTML = '<p class="compact-empty">No peers configured — single-node mode.</p>';
            return;
        }
        peers.forEach((peer) => {
            let healthClass = 'unseen';
            let healthLabel = 'Unseen';
            if (peer.consecutive_failures > 0) {
                healthClass = 'degraded';
                healthLabel = 'Degraded';
            } else if (peer.last_success_at !== null && peer.last_success_at !== undefined) {
                healthClass = 'healthy';
                healthLabel = 'Healthy';
            }
            const item = document.createElement('div');
            item.className = 'compact-item';
            item.innerHTML = `
                <div class="compact-item-top">
                    <span class="compact-item-title">${escapeHtml(peer.url || 'Peer')}</span>
                    <span class="pill ${healthClass}">${healthLabel}</span>
                </div>
                <div class="compact-item-meta">Node ID: <code title="${escapeHtml(peer.node_id || '')}">${escapeHtml(truncate(peer.node_id, 34))}</code></div>
                <div class="compact-item-meta">Failures: ${escapeHtml(peer.consecutive_failures ?? 0)} · Last success: ${escapeHtml(formatEpoch(peer.last_success_at))}${peer.last_error ? ` · Last error: ${escapeHtml(peer.last_error)}` : ''}</div>
            `;
            peersListEl.appendChild(item);
        });
    }

    async function loadChain() {
        try {
            const chainData = await window.apiRequest('/blockchain/chain');
            const [status, validation, mempool, peers] = await Promise.all([
                window.apiRequest('/api/status').catch(() => null),
                window.apiRequest('/api/validate').catch(() => null),
                window.apiRequest('/api/mempool').catch(() => null),
                window.apiRequest('/api/peers').catch(() => null),
            ]);

            blocksCache = chainData.blocks || [];
            cumulativeWorkByHeight = new Map();
            let runningWork = 0;
            blocksCache.forEach((block) => {
                runningWork += 16 ** Number(block.difficulty || 0);
                cumulativeWorkByHeight.set(block.index, runningWork);
            });

            const chainIsValid = validation ? Boolean(validation.valid) : Boolean(chainData.valid);
            lengthEl.textContent = chainData.length;
            validEl.textContent = chainIsValid ? 'Valid' : 'Tampered';
            validEl.style.color = chainIsValid ? 'var(--success)' : 'var(--danger)';
            if (badgeEl) {
                badgeEl.className = `chain-valid-badge ${chainIsValid ? 'valid' : 'invalid'}`;
                badgeEl.textContent = chainIsValid ? 'Chain valid' : 'Chain invalid';
            }

            const mempoolSize = mempool ? mempool.size : chainData.pending_transactions.length;
            pendingEl.textContent = mempoolSize;

            const latestBlock = blocksCache.at(-1);
            latestBlockEl.textContent = latestBlock ? `#${latestBlock.index}` : '—';
            const totalTransactions = blocksCache.reduce((sum, block) => sum + (block.transaction_count || 0), 0);
            totalTransactionsEl.textContent = totalTransactions;

            updateStatusUI(status, peers);
            renderMempool(mempool);
            renderPeers(peers);

            applyFilter();
            await analyzeChainIntegrity(chainData, validation, status, mempoolSize);
        } catch (error) {
            console.error('Failed to load blockchain:', error);
            if (badgeEl) {
                badgeEl.className = 'chain-valid-badge invalid';
                badgeEl.textContent = 'Status unavailable';
            }
            if (carousel) {
                carousel.innerHTML = '<p class="no-data">Unable to load blockchain data.</p>';
            }
        }
    }

    function renderBlocks(blocks) {
        if (!carousel) return;
        carousel.innerHTML = '';
        if (!blocks.length) {
            carousel.innerHTML = '<p class="no-data">No blocks match the current filter.</p>';
            return;
        }
        blocks.forEach((block) => {
            carousel.appendChild(buildBlockCard(block));
        });
    }

    function buildBlockCard(block) {
        const card = document.createElement('article');
        card.className = 'card block-card';
        card.dataset.blockIndex = block.index;

        const minedAt = formatTimestamp(block.timestamp);
        const status = block.index === 0 ? 'Genesis Block' : 'Verified';
        const transactionCount = block.transactions ? block.transactions.length : 0;
        const cumulativeWork = cumulativeWorkByHeight.get(block.index) || (16 ** Number(block.difficulty || 0));

        card.innerHTML = `
            <header>
                <h3>Block #${block.index}</h3>
                <p class="lead">Mined ${escapeHtml(minedAt)}</p>
            </header>
            <div class="block-meta">
                <div class="block-status ${block.index === 0 ? 'is-genesis' : 'is-verified'}">${status}</div>
                <div class="transaction-count">${transactionCount} transactions</div>
            </div>
            <dl class="block-facts">
                <div>
                    <dt>Timestamp</dt>
                    <dd>${escapeHtml(minedAt)}</dd>
                </div>
                <div>
                    <dt>Block Hash</dt>
                    <dd class="hash-field" title="${escapeHtml(block.hash)}">${escapeHtml(truncate(block.hash, 28))}</dd>
                </div>
                <div>
                    <dt>Previous Hash</dt>
                    <dd class="hash-field" title="${escapeHtml(block.previous_hash)}">${escapeHtml(truncate(block.previous_hash, 28))}</dd>
                </div>
                <div>
                    <dt>Difficulty</dt>
                    <dd>${escapeHtml(block.difficulty)}</dd>
                </div>
                <div>
                    <dt>Cumulative Work</dt>
                    <dd>${escapeHtml(Number(cumulativeWork).toLocaleString())}</dd>
                </div>
                <div>
                    <dt>Proof Attempts</dt>
                    <dd>${escapeHtml(block.nonce)}</dd>
                </div>
            </dl>
            ${transactionCount > 0 ? buildTransactionList(block.transactions) : ''}
            <button class="secondary block-details-btn" data-block-index="${block.index}">View Details</button>
        `;

        return card;
    }

    function transactionTitle(tx) {
        const payload = (tx && typeof tx.payload === 'object' && tx.payload) || {};
        switch (tx.type) {
            case 'vote':
                return `Vote for ${tx.candidate_id || payload.candidate_id || '—'}`;
            case 'add_candidate':
            case 'update_candidate':
            case 'delete_candidate':
                return `Candidate ${tx.candidate_id || payload.candidate_id || '—'}`;
            case 'register_voter':
                return `Registered voter ${tx.voter_id || payload.voter_id || '—'}`;
            case 'election_start':
            case 'election_pause':
            case 'election_end':
                return `Election ${tx.election_id || payload.election_id || '—'}`;
            case 'add_officer':
            case 'revoke_officer':
                return `Officer ${truncate(tx.wallet_address || payload.wallet_address, 16)}`;
            case 'genesis':
                return 'Genesis configuration';
            default:
                return tx.type || 'Transaction';
        }
    }

    function buildTransactionList(transactions) {
        if (!transactions || !transactions.length) return '';

        const list = transactions.slice(0, 3).map((tx) => `
            <div class="transaction-pill">
                <div>
                    <strong>${escapeHtml(transactionTitle(tx))}</strong>
                    <div class="compact-item-meta">${escapeHtml(truncate(tx.txid, 24))}${tx.sender_address ? ` · ${escapeHtml(truncate(tx.sender_address, 16))}` : ''}</div>
                </div>
                <button type="button" class="proof-trigger" data-proof-txid="${escapeHtml(tx.txid)}">Merkle proof</button>
            </div>
        `).join('');

        const remaining = transactions.length - 3;
        const moreText = remaining > 0
            ? `<div class="transaction-pill"><span class="compact-item-meta">+${remaining} more transaction${remaining === 1 ? '' : 's'} in this block</span></div>`
            : '';

        return `<div class="transaction-list">${list}${moreText}</div>`;
    }

    // Block details modal
    carousel.addEventListener('click', (e) => {
        if (e.target.classList.contains('block-details-btn')) {
            const blockIndex = parseInt(e.target.dataset.blockIndex, 10);
            showBlockDetails(blockIndex);
        }
    });

    function showBlockDetails(blockIndex) {
        const block = blocksCache.find(b => b.index === blockIndex);
        if (!block) return;
        const transactions = block.transactions || [];
        if (transactions.length) {
            openProofDrawer(transactions[0].txid);
        }
    }

    async function searchChain(query, searchType = 'auto') {
        try {
            let searchUrl = `/blockchain/search?q=${encodeURIComponent(query)}`;
            if (searchType !== 'auto') {
                searchUrl += `&type=${encodeURIComponent(searchType)}`;
            }

            // Add advanced filters
            const filters = gatherAdvancedFilters();
            if (Object.keys(filters).length > 0) {
                searchUrl += '&' + new URLSearchParams(filters).toString();
            }

            const data = await window.apiRequest(searchUrl);
            displaySearchResults(data, query);
        } catch (error) {
            searchError.textContent = error.message || 'Search failed';
            searchError.style.display = 'block';
            searchResults.style.display = 'none';
        }
    }

    function gatherAdvancedFilters() {
        const filters = {};

        const dateFrom = document.getElementById('date-from').value;
        const dateTo = document.getElementById('date-to').value;
        const minTx = document.getElementById('min-transactions').value;
        const maxTx = document.getElementById('max-transactions').value;
        const includeGenesis = document.getElementById('filter-genesis').checked;
        const includeEmpty = document.getElementById('filter-empty').checked;

        if (dateFrom) filters.date_from = dateFrom;
        if (dateTo) filters.date_to = dateTo;
        if (minTx) filters.min_transactions = minTx;
        if (maxTx) filters.max_transactions = maxTx;
        if (!includeGenesis) filters.exclude_genesis = 'true';
        if (!includeEmpty) filters.exclude_empty = 'true';

        return filters;
    }

    function displaySearchResults(data, query) {
        searchError.style.display = 'none';
        searchResults.innerHTML = '';

        if (!data.matches.length) {
            searchResults.style.display = 'block';
            searchResults.innerHTML = `
                <div class="no-data">
                    <h3>No Results Found</h3>
                    <p>No matches found for "${escapeHtml(query)}". Try adjusting your search terms or filters.</p>
                </div>
            `;
            return;
        }

        const resultsHeader = document.createElement('div');
        resultsHeader.className = 'search-results-header';
        resultsHeader.innerHTML = `
            <h3>Search Results (${data.matches.length} found)</h3>
            <p>Showing results for "${escapeHtml(query)}"</p>
        `;
        searchResults.appendChild(resultsHeader);

        data.matches.forEach((match) => {
            if (match.type === 'block') {
                const card = buildBlockCard(match.block);
                card.classList.add('search-result');
                searchResults.appendChild(card);
            } else {
                const card = buildTransactionResult(match);
                searchResults.appendChild(card);
            }
        });

        searchResults.style.display = 'block';
    }

    function buildTransactionResult(match) {
        const tx = match.transaction || {};
        const card = document.createElement('article');
        card.className = 'card search-result';
        card.innerHTML = `
            <header>
                <h3>${escapeHtml(transactionTitle(tx))}</h3>
                <p class="lead">Found in Block #${escapeHtml(match.block_index)}</p>
            </header>
            <dl class="block-facts">
                <div>
                    <dt>Type</dt>
                    <dd>${escapeHtml(tx.type || 'transaction')}</dd>
                </div>
                <div>
                    <dt>Transaction ID</dt>
                    <dd class="hash-field" title="${escapeHtml(tx.txid || '')}">${escapeHtml(truncate(tx.txid, 28))}</dd>
                </div>
                <div>
                    <dt>Sender</dt>
                    <dd class="hash-field" title="${escapeHtml(tx.sender_address || tx.voter_address || '')}">${escapeHtml(truncate(tx.sender_address || tx.voter_address, 28))}</dd>
                </div>
                <div>
                    <dt>Timestamp</dt>
                    <dd>${escapeHtml(formatTimestamp(tx.timestamp))}</dd>
                </div>
            </dl>
            <div style="display:flex; gap:0.65rem; flex-wrap:wrap; margin-top:1rem;">
                <button type="button" class="secondary proof-trigger" data-proof-txid="${escapeHtml(tx.txid || '')}" style="margin-top:0;">Verify Merkle inclusion</button>
                <button type="button" class="secondary" data-goto-block="${escapeHtml(match.block_index)}" style="margin-top:0;">Go to Block #${escapeHtml(match.block_index)}</button>
            </div>
        `;
        return card;
    }

    searchResults.addEventListener('click', (event) => {
        const button = event.target.closest('[data-goto-block]');
        if (!button) return;
        const blockIndex = parseInt(button.getAttribute('data-goto-block'), 10);
        if (!Number.isNaN(blockIndex)) highlightBlock(blockIndex);
    });

    window.highlightBlock = function(blockIndex) {
        const blockCard = carousel.querySelector(`[data-block-index="${blockIndex}"]`);
        if (blockCard) {
            blockCard.scrollIntoView({ behavior: 'smooth', block: 'center' });
            blockCard.classList.add('highlight');
            setTimeout(() => blockCard.classList.remove('highlight'), 2000);
        }
    };

    async function analyzeChainIntegrity(chainData, validation, status, mempoolSize) {
        const indicator = document.getElementById('integrity-indicator');
        const details = document.getElementById('integrity-details');
        const issues = document.getElementById('integrity-issues');
        const chainIsValid = validation ? Boolean(validation.valid) : Boolean(chainData.valid);

        if (chainIsValid) {
            indicator.innerHTML = '<div class="indicator-light valid"></div><span>Chain Integrity: VALID</span>';
            details.innerHTML = `
                <div class="integrity-stat">
                    <strong>${validation ? validation.verified_blocks : chainData.blocks.length}</strong> blocks validated
                </div>
                <div class="integrity-stat">
                    <strong>0</strong> integrity issues found
                </div>
                <div class="integrity-stat">
                    <strong>${mempoolSize}</strong> pending transactions
                </div>
                ${status ? `
                <div class="integrity-stat">
                    <strong>${escapeHtml(Number(status.cumulative_work).toLocaleString())}</strong> cumulative work
                </div>
                <div class="integrity-stat">
                    <strong>${escapeHtml(status.peer_count)}</strong> network peers
                </div>` : ''}
            `;
            issues.innerHTML = '';
            return;
        }

        indicator.innerHTML = '<div class="indicator-light invalid"></div><span>Chain Integrity: COMPROMISED</span>';
        details.innerHTML = `
            <div class="integrity-stat warning">
                <strong>⚠️</strong> Chain validation failed
            </div>
        `;

        const validationIssues = [];
        if (validation && validation.error) {
            validationIssues.push(validation.error);
        }
        const analysisResult = await analyzeIntegrityIssues(chainData.blocks || []);
        const allIssues = [...validationIssues, ...analysisResult];
        issues.innerHTML = `
            <h4>Detected Issues:</h4>
            <ul class="issue-list">
                ${(allIssues.length ? allIssues : ['Validation failed for an unknown reason']).map(issue => `<li class="issue-item">${escapeHtml(issue)}</li>`).join('')}
            </ul>
        `;
    }

    async function analyzeIntegrityIssues(blocks) {
        const issues = [];

        for (let i = 1; i < blocks.length; i++) {
            const currentBlock = blocks[i];
            const previousBlock = blocks[i - 1];

            // Check hash chain linkage
            if (currentBlock.previous_hash !== previousBlock.hash) {
                issues.push(`Block #${i}: Previous hash mismatch`);
            }

            // Check timestamp sequence
            if (currentBlock.timestamp < previousBlock.timestamp) {
                issues.push(`Block #${i}: Timestamp inconsistency`);
            }
        }

        return issues;
    }

    // Search form handler
    searchForm.addEventListener('submit', (event) => {
        event.preventDefault();
        const query = searchInput.value.trim();
        const type = searchType.value;

        if (!query) {
            searchError.textContent = 'Please enter a search term.';
            searchError.style.display = 'block';
            return;
        }

        searchChain(query, type);
    });

    // Initialize
    loadChain();
});
