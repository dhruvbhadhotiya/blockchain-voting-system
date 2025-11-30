let resultsChart = null;
let trendChart = null;
let currentChartType = 'bar';
let trendChartInitialized = false; // Flag to prevent multiple initializations

async function fetchResults() {
    try {
        const summary = await window.apiRequest('/results/summary');
        updateStatistics(summary);
        
        const entries = Object.entries(summary.results || {}).sort((a, b) => b[1] - a[1]);
        updateLeaderCard(entries, summary.total_votes_cast);
        renderCandidateBars(entries, summary.total_votes_cast);
        updateCharts(entries, summary.total_votes_cast);
        
        // Update last refresh indicator
        document.getElementById('last-update').textContent = `Updated ${new Date().toLocaleTimeString()}`;
        
        // Only fetch voting trend once on initial load or manual refresh
        // Don't fetch on auto-refresh to prevent infinite loading
        if (!trendChartInitialized) {
            await updateVotingTrend();
            trendChartInitialized = true;
        }
    } catch (error) {
        console.error('Failed to fetch results:', error);
        showError('Failed to load results. Please try again.');
    }
}

function updateStatistics(summary) {
    document.getElementById('registered-count').textContent = summary.total_registered_voters;
    document.getElementById('votes-count').textContent = summary.total_votes_cast;
    document.getElementById('pending-count').textContent = summary.pending_transactions;
    document.getElementById('turnout').textContent = `${summary.turnout_percentage}%`;
}

function updateLeaderCard(entries, totalVotes) {
    const leaderboardContent = document.getElementById('leaderboard-content');
    
    if (!leaderboardContent) return;

    if (!entries.length) {
        leaderboardContent.innerHTML = `
            <div class="no-leader">
                <span class="no-leader-icon">🗳️</span>
                <p>Awaiting votes</p>
                <small>No ballots recorded yet</small>
            </div>
        `;
        return;
    }

    // Show top 3 candidates (or all if less than 3)
    const topCandidates = entries.slice(0, Math.min(3, entries.length));
    
    leaderboardContent.innerHTML = topCandidates.map(([candidate, votes], index) => {
        const share = totalVotes ? ((votes / totalVotes) * 100).toFixed(2) : '0.00';
        const medals = ['🥇', '🥈', '🥉'];
        const medal = medals[index] || '🏅';
        const rank = index + 1;
        
        return `
            <div class="leader-item ${index === 0 ? 'leader-first' : ''}">
                <div class="leader-rank-badge">${medal}</div>
                <div class="leader-details">
                    <div class="leader-name-row">
                        <span class="leader-position">#${rank}</span>
                        <h3 class="leader-name">${candidate}</h3>
                    </div>
                    <div class="leader-stats-row">
                        <span class="leader-votes">${votes} ${votes === 1 ? 'vote' : 'votes'}</span>
                        <span class="leader-percentage">${share}%</span>
                    </div>
                    <div class="leader-progress-bar">
                        <div class="leader-progress-fill" style="width: ${share}%"></div>
                    </div>
                </div>
            </div>
        `;
    }).join('');
}

function renderCandidateBars(entries, totalVotes) {
    const container = document.getElementById('candidate-bars');
    container.innerHTML = '';

    if (!entries.length) {
        container.innerHTML = '<div class="no-data">Votes will appear here once ballots are cast.</div>';
        return;
    }

    const maxVotes = Math.max(...entries.map(([, value]) => value));
    entries.forEach(([candidate, votes], index) => {
        const share = totalVotes ? ((votes / totalVotes) * 100).toFixed(2) : '0.00';
        const hue = (index * 55) % 360;

        const item = document.createElement('div');
        item.className = 'candidate-item';

        item.innerHTML = `
            <div class="candidate-header">
                <h3 class="candidate-name">${index + 1}. ${candidate}</h3>
                <span class="candidate-percentage">${Number(share).toFixed(2)}%</span>
            </div>
            <div class="progress-bar-container">
                <div class="progress-bar-fill" style="background: linear-gradient(90deg, hsl(${hue} 80% 60%), hsl(${(hue + 30) % 360} 80% 55%)); width: ${maxVotes ? (votes / maxVotes) * 100 : 0}%"></div>
            </div>
            <div class="candidate-stats">
                <span class="candidate-votes">${votes} ${votes === 1 ? 'vote' : 'votes'}</span>
                <span class="candidate-change">Δ ${Number(share).toFixed(2)}%</span>
            </div>
        `;

        container.appendChild(item);
    });
}

function updateCharts(entries, totalVotes) {
    if (!entries.length) {
        if (resultsChart) {
            resultsChart.destroy();
            resultsChart = null;
        }
        return;
    }

    const ctx = document.getElementById('results-chart').getContext('2d');
    const labels = entries.map(([candidate]) => candidate);
    const data = entries.map(([, votes]) => votes);
    const colors = entries.map((_, index) => {
        const hue = (index * 55) % 360;
        return `hsl(${hue}, 70%, 60%)`;
    });

    const chartData = {
        labels: labels,
        datasets: [{
            label: 'Votes',
            data: data,
            backgroundColor: colors,
            borderColor: colors.map(color => color.replace('60%', '50%')),
            borderWidth: 2
        }]
    };

    const chartOptions = {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
            legend: {
                display: currentChartType !== 'bar'
            },
            tooltip: {
                callbacks: {
                    label: function(context) {
                        const percentage = totalVotes ? ((context.parsed / totalVotes) * 100).toFixed(2) : 0;
                        return `${context.label}: ${context.parsed} votes (${percentage}%)`;
                    }
                }
            }
        },
        scales: currentChartType === 'bar' ? {
            y: {
                beginAtZero: true,
                ticks: {
                    stepSize: 1
                }
            }
        } : {}
    };

    if (resultsChart) {
        resultsChart.destroy();
    }

    resultsChart = new Chart(ctx, {
        type: currentChartType,
        data: chartData,
        options: chartOptions
    });

    // Update legend for non-bar charts
    if (currentChartType !== 'bar') {
        updateChartLegend(entries, totalVotes, colors);
    } else {
        document.getElementById('chart-legend').innerHTML = '';
    }
}

function updateChartLegend(entries, totalVotes, colors) {
    const legend = document.getElementById('chart-legend');
    legend.innerHTML = '';

    entries.forEach(([candidate, votes], index) => {
        const percentage = totalVotes ? ((votes / totalVotes) * 100).toFixed(2) : 0;
        const span = document.createElement('span');
        span.innerHTML = `
            <svg width="16" height="16" style="flex-shrink: 0;">
                <circle cx="8" cy="8" r="6" fill="${colors[index]}" />
            </svg>
            ${candidate}: ${votes} votes (${percentage}%)
        `;
        legend.appendChild(span);
    });
}

async function updateVotingTrend() {
    try {
        const trendData = await window.apiRequest('/results/trend');
        renderTrendChart(trendData);
    } catch (error) {
        console.error('Failed to fetch trend data:', error);
        const trendSection = document.querySelector('.trend-section');
        if (trendSection) {
            const wrapper = trendSection.querySelector('.trend-chart-wrapper');
            if (wrapper) {
                wrapper.innerHTML = '<p style="text-align: center; padding: 3rem; color: #64748b; font-size: 1rem;">Trend data unavailable</p>';
            }
        }
    }
}

function renderTrendChart(trendData) {
    const canvas = document.getElementById('trend-chart');
    if (!canvas) return;
    
    const ctx = canvas.getContext('2d');
    
    if (trendChart) {
        trendChart.destroy();
    }

    const blocks = trendData.blocks || [];
    
    if (blocks.length === 0) {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        ctx.font = '14px sans-serif';
        ctx.fillStyle = '#64748b';
        ctx.textAlign = 'center';
        ctx.fillText('No voting data available yet', canvas.width / 2, canvas.height / 2);
        return;
    }

    const labels = blocks.map(block => `Block #${block.index}`);
    const datasets = {};

    // Organize data by candidate
    blocks.forEach(block => {
        Object.entries(block.vote_counts || {}).forEach(([candidate, count]) => {
            if (!datasets[candidate]) {
                const hue = Object.keys(datasets).length * 55;
                datasets[candidate] = {
                    label: candidate,
                    data: [],
                    borderColor: `hsl(${hue}, 70%, 60%)`,
                    backgroundColor: `hsl(${hue}, 70%, 60%, 0.1)`,
                    tension: 0.4,
                    fill: true,
                    borderWidth: 2,
                    pointRadius: 4,
                    pointHoverRadius: 6
                };
            }
        });
    });

    // Fill data arrays
    Object.keys(datasets).forEach(candidate => {
        datasets[candidate].data = blocks.map(block => 
            block.vote_counts?.[candidate] || 0
        );
    });

    trendChart = new Chart(ctx, {
        type: 'line',
        data: {
            labels: labels,
            datasets: Object.values(datasets)
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: {
                mode: 'index',
                intersect: false
            },
            plugins: {
                legend: {
                    display: true,
                    position: 'top',
                    labels: {
                        usePointStyle: true,
                        padding: 15,
                        font: {
                            size: 12,
                            weight: '500'
                        }
                    }
                },
                tooltip: {
                    backgroundColor: 'rgba(15, 23, 42, 0.9)',
                    padding: 12,
                    titleFont: {
                        size: 14,
                        weight: 'bold'
                    },
                    bodyFont: {
                        size: 13
                    },
                    callbacks: {
                        label: function(context) {
                            return `${context.dataset.label}: ${context.parsed.y} vote${context.parsed.y !== 1 ? 's' : ''}`;
                        }
                    }
                }
            },
            scales: {
                y: {
                    beginAtZero: true,
                    ticks: {
                        stepSize: 1,
                        font: {
                            size: 11
                        }
                    },
                    grid: {
                        color: 'rgba(203, 213, 225, 0.3)'
                    }
                },
                x: {
                    ticks: {
                        font: {
                            size: 11
                        },
                        maxRotation: 45,
                        minRotation: 45
                    },
                    grid: {
                        display: false
                    }
                }
            }
        }
    });
}

function setupAutoRefresh() {
    let timer;
    const select = document.getElementById('auto-refresh');
    const refreshButton = document.getElementById('refresh-results');

    const startTimer = () => {
        const seconds = Number(select.value);
        if (timer) {
            clearInterval(timer);
            timer = undefined;
        }
        if (seconds > 0) {
            timer = setInterval(() => {
                // Only refresh main results, not trend chart
                fetchResults();
            }, seconds * 1000);
        }
    };

    select.addEventListener('change', startTimer);
    
    refreshButton.addEventListener('click', async () => {
        trendChartInitialized = false; // Reset flag to allow manual refresh of trend
        await fetchResults();
    });
    
    startTimer();
}

function setupChartControls() {
    const chartButtons = document.querySelectorAll('.chart-type-btn');
    
    chartButtons.forEach(button => {
        button.addEventListener('click', () => {
            // Update active state
            chartButtons.forEach(btn => btn.classList.remove('active'));
            button.classList.add('active');
            
            // Update chart type
            if (button.id === 'chart-type-bar') currentChartType = 'bar';
            else if (button.id === 'chart-type-pie') currentChartType = 'pie';
            else if (button.id === 'chart-type-doughnut') currentChartType = 'doughnut';
            
            // Refresh charts
            fetchResults();
        });
    });
}

function showError(message) {
    // Create error notification
    const errorDiv = document.createElement('div');
    errorDiv.className = 'alert error';
    errorDiv.textContent = message;
    errorDiv.style.position = 'fixed';
    errorDiv.style.top = '20px';
    errorDiv.style.right = '20px';
    errorDiv.style.zIndex = '1000';
    errorDiv.style.display = 'block';
    
    document.body.appendChild(errorDiv);
    
    setTimeout(() => {
        errorDiv.remove();
    }, 5000);
}

window.addEventListener('DOMContentLoaded', () => {
    setupAutoRefresh();
    setupChartControls();
    fetchResults().catch((error) => console.error('Failed to load initial results', error));
});
