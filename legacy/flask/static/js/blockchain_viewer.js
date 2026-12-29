document.addEventListener('DOMContentLoaded', () => {
    const lengthEl = document.getElementById('chain-length');
    const validEl = document.getElementById('chain-valid');
    const pendingEl = document.getElementById('chain-pending');
    const latestBlockEl = document.getElementById('latest-block');
    const totalTransactionsEl = document.getElementById('total-transactions');
    const carousel = document.getElementById('blocks-carousel');
    const carouselButtons = document.querySelectorAll('.carousel-btn');
    const searchForm = document.getElementById('search-form');
    const searchInput = document.getElementById('search-query');
    const searchType = document.getElementById('search-type');
    const searchError = document.getElementById('search-error');
    const searchResults = document.getElementById('search-results');
    const advancedFilters = document.getElementById('advanced-filters');
    const advancedToggle = document.getElementById('advanced-search-toggle');

    let blocksCache = [];
    let filteredBlocks = [];
    let currentFilter = 'all';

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

    async function loadChain() {
        try {
            const data = await window.apiRequest('/blockchain/chain');
            blocksCache = data.blocks || [];

            lengthEl.textContent = data.length;
            validEl.textContent = data.valid ? 'Valid' : 'Tampered';
            validEl.style.color = data.valid ? 'var(--success)' : 'var(--danger)';
            pendingEl.textContent = data.pending_transactions.length;

            const latestBlock = blocksCache.at(-1);
            latestBlockEl.textContent = latestBlock ? `#${latestBlock.index}` : '—';
            const totalVotes = blocksCache.reduce((sum, block) => sum + (block.transaction_count || 0), 0);
            totalTransactionsEl.textContent = totalVotes;

            applyFilter();
            await analyzeChainIntegrity(data);
        } catch (error) {
            console.error('Failed to load blockchain:', error);
            if (carousel) {
                carousel.innerHTML = '<p>Unable to load blockchain data.</p>';
            }
        }
    }

    function renderBlocks(blocks) {
        if (!carousel) return;
        carousel.innerHTML = '';
        if (!blocks.length) {
            carousel.innerHTML = '<p>No blocks match the current filter.</p>';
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

        card.innerHTML = `
            <header>
                <h3>Block #${block.index}</h3>
                <p class="lead">Mined ${minedAt}</p>
            </header>
            <div class="block-meta">
                <div class="block-status ${block.index === 0 ? 'is-genesis' : 'is-verified'}">${status}</div>
                <div class="transaction-count">${transactionCount} transactions</div>
            </div>
            <dl class="block-facts">
                <div>
                    <dt>Timestamp</dt>
                    <dd>${minedAt}</dd>
                </div>
                <div>
                    <dt>Block Hash</dt>
                    <dd class="hash-field" title="${block.hash}">${truncate(block.hash, 28)}</dd>
                </div>
                <div>
                    <dt>Previous Hash</dt>
                    <dd class="hash-field" title="${block.previous_hash}">${truncate(block.previous_hash, 28)}</dd>
                </div>
                <div>
                    <dt>Proof Attempts</dt>
                    <dd>${block.nonce}</dd>
                </div>
            </dl>
            ${transactionCount > 0 ? buildTransactionList(block.transactions) : ''}
            <button class="secondary block-details-btn" data-block-index="${block.index}">View Details</button>
        `;

        return card;
    }

    function buildTransactionList(transactions) {
        if (!transactions || !transactions.length) return '';
        
        const list = transactions.slice(0, 3).map(tx => `
            <div class="transaction-pill">
                <strong>Vote for: ${tx.candidate_id}</strong>
                <code>${truncate(tx.voter_address, 20)}</code>
            </div>
        `).join('');

        const remaining = transactions.length - 3;
        const moreText = remaining > 0 ? `<div class="transaction-pill">+${remaining} more votes</div>` : '';

        return `<div class="transaction-list">${list}${moreText}</div>`;
    }

    // Block details modal
    carousel.addEventListener('click', (e) => {
        if (e.target.classList.contains('block-details-btn')) {
            const blockIndex = parseInt(e.target.dataset.blockIndex);
            showBlockDetails(blockIndex);
        }
    });

    function showBlockDetails(blockIndex) {
        const block = blocksCache.find(b => b.index === blockIndex);
        if (!block) return;

        // Create and show modal with full block details
        // This would integrate with the existing modal system
        console.log('Block details for block', blockIndex, block);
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
                    <p>No matches found for "${query}". Try adjusting your search terms or filters.</p>
                </div>
            `;
            return;
        }

        const resultsHeader = document.createElement('div');
        resultsHeader.className = 'search-results-header';
        resultsHeader.innerHTML = `
            <h3>Search Results (${data.matches.length} found)</h3>
            <p>Showing results for "${query}"</p>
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
        const card = document.createElement('article');
        card.className = 'card search-result';
        card.innerHTML = `
            <header>
                <h3>Vote Transaction</h3>
                <p class="lead">Found in Block #${match.block_index}</p>
            </header>
            <dl class="block-facts">
                <div>
                    <dt>Candidate</dt>
                    <dd>${match.transaction.candidate_id}</dd>
                </div>
                <div>
                    <dt>Voter Wallet</dt>
                    <dd class="hash-field" title="${match.transaction.voter_address}">${truncate(match.transaction.voter_address, 28)}</dd>
                </div>
                <div>
                    <dt>Cast At</dt>
                    <dd>${formatTimestamp(match.transaction.timestamp)}</dd>
                </div>
                <div>
                    <dt>Signature</dt>
                    <dd class="hash-field" title="${match.transaction.vote_signature}">${truncate(match.transaction.vote_signature, 28)}</dd>
                </div>
            </dl>
            <button class="secondary" onclick="highlightBlock(${match.block_index})">Go to Block #${match.block_index}</button>
        `;
        return card;
    }

    window.highlightBlock = function(blockIndex) {
        const blockCard = carousel.querySelector(`[data-block-index="${blockIndex}"]`);
        if (blockCard) {
            blockCard.scrollIntoView({ behavior: 'smooth', block: 'center' });
            blockCard.classList.add('highlight');
            setTimeout(() => blockCard.classList.remove('highlight'), 2000);
        }
    };

    async function analyzeChainIntegrity(chainData) {
        const indicator = document.getElementById('integrity-indicator');
        const details = document.getElementById('integrity-details');
        const issues = document.getElementById('integrity-issues');

        if (chainData.valid) {
            indicator.innerHTML = '<div class="indicator-light valid"></div><span>Chain Integrity: VALID</span>';
            details.innerHTML = `
                <div class="integrity-stat">
                    <strong>${chainData.blocks.length}</strong> blocks validated
                </div>
                <div class="integrity-stat">
                    <strong>0</strong> integrity issues found
                </div>
                <div class="integrity-stat">
                    <strong>${chainData.pending_transactions.length}</strong> pending transactions
                </div>
            `;
            issues.innerHTML = '';
        } else {
            indicator.innerHTML = '<div class="indicator-light invalid"></div><span>Chain Integrity: COMPROMISED</span>';
            details.innerHTML = `
                <div class="integrity-stat warning">
                    <strong>⚠️</strong> Chain validation failed
                </div>
            `;
            
            // Analyze specific issues
            const analysisResult = await analyzeIntegrityIssues(chainData.blocks);
            issues.innerHTML = `
                <h4>Detected Issues:</h4>
                <ul class="issue-list">
                    ${analysisResult.map(issue => `<li class="issue-item">${issue}</li>`).join('')}
                </ul>
            `;
        }
    }

    async function analyzeIntegrityIssues(blocks) {
        const issues = [];
        
        for (let i = 1; i < blocks.length; i++) {
            const currentBlock = blocks[i];
            const previousBlock = blocks[i - 1];
            
            // Check hash chain
            if (currentBlock.previous_hash !== previousBlock.hash) {
                issues.push(`Block #${i}: Previous hash mismatch`);
            }
            
            // Check hash validity
            const expectedHash = await calculateBlockHash(currentBlock);
            if (expectedHash !== currentBlock.hash) {
                issues.push(`Block #${i}: Invalid block hash`);
            }
            
            // Check timestamp sequence
            if (currentBlock.timestamp < previousBlock.timestamp) {
                issues.push(`Block #${i}: Timestamp inconsistency`);
            }
        }
        
        return issues;
    }

    async function calculateBlockHash(block) {
        // This would integrate with your hash calculation logic
        // For now, return a placeholder
        return 'placeholder-hash';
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

    // Utility functions
    function formatTimestamp(timestamp) {
        if (!timestamp) return '—';
        const date = new Date(Number(timestamp) * 1000);
        if (Number.isNaN(date.getTime())) return '—';
        return date.toLocaleString();
    }

    function truncate(value, max = 20) {
        if (!value) return '—';
        if (value.length <= max) return value;
        return `${value.slice(0, 8)}…${value.slice(-6)}`;
    }

    // Initialize
    loadChain();
});
