// XLYTICS frontend interactions

document.addEventListener('DOMContentLoaded', async () => {
    // In-memory auth state only (access token never persisted in localStorage; refresh token lives in HttpOnly cookie).
    let accessToken = null;
    let currentUser = null;
    let refreshPromise = null;

    const authLoggedOutEl = document.getElementById('auth-logged-out');
    const authLoggedInEl = document.getElementById('auth-logged-in');
    const authUserLabelEl = document.getElementById('auth-user-label');
    const openLoginBtn = document.getElementById('open-login-btn');
    const openRegisterBtn = document.getElementById('open-register-btn');
    const logoutBtn = document.getElementById('logout-btn');
    const authModal = document.getElementById('auth-modal');
    const authCloseBtn = document.getElementById('auth-close-btn');
    const authModalTitle = document.getElementById('auth-modal-title');
    const tabLogin = document.getElementById('tab-login');
    const tabRegister = document.getElementById('tab-register');
    const loginForm = document.getElementById('login-form');
    const registerForm = document.getElementById('register-form');
    const authErrorEl = document.getElementById('auth-error');
    const authSuccessEl = document.getElementById('auth-success');
    const myDatasetsSection = document.getElementById('my-datasets-section');
    const myDatasetsList = document.getElementById('my-datasets-list');

    function updateAuthUI() {
        if (currentUser && accessToken) {
            if (authLoggedOutEl) authLoggedOutEl.hidden = true;
            if (authLoggedInEl) authLoggedInEl.hidden = false;
            if (authUserLabelEl) {
                authUserLabelEl.textContent = currentUser.full_name || currentUser.email;
            }
            if (myDatasetsSection) loadMyDatasets();
        } else {
            if (authLoggedOutEl) authLoggedOutEl.hidden = false;
            if (authLoggedInEl) authLoggedInEl.hidden = true;
            if (authUserLabelEl) authUserLabelEl.textContent = '';
            if (myDatasetsSection) myDatasetsSection.hidden = true;
        }
    }

    function openAuthModal(mode = 'login', message = '') {
        if (!authModal) return;
        authModal.hidden = false;
        if (authErrorEl) {
            authErrorEl.hidden = !message;
            authErrorEl.textContent = message;
        }
        if (authSuccessEl) authSuccessEl.hidden = true;
        switchAuthTab(mode);
    }

    function closeAuthModal() {
        if (authModal) authModal.hidden = true;
    }

    function switchAuthTab(mode) {
        const isLogin = mode === 'login';
        if (tabLogin) tabLogin.classList.toggle('active', isLogin);
        if (tabRegister) tabRegister.classList.toggle('active', !isLogin);
        if (loginForm) loginForm.hidden = !isLogin;
        if (registerForm) registerForm.hidden = isLogin;
        if (authModalTitle) {
            authModalTitle.textContent = isLogin ? 'Sign in to XLytics' : 'Create your XLytics account';
        }
    }

    async function refreshAccessToken() {
        if (refreshPromise) return refreshPromise;
        refreshPromise = (async () => {
            try {
                const res = await fetch('/api/auth/refresh', {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: { 'Content-Type': 'application/json' }
                });
                if (!res.ok) {
                    accessToken = null;
                    currentUser = null;
                    return false;
                }
                const data = await res.json();
                accessToken = data.access_token || null;
                currentUser = data.user || null;
                return Boolean(accessToken);
            } catch (err) {
                accessToken = null;
                currentUser = null;
                return false;
            } finally {
                refreshPromise = null;
                updateAuthUI();
            }
        })();
        return refreshPromise;
    }

    async function authFetch(url, options = {}) {
        const opts = { ...options, credentials: 'same-origin' };
        const headers = new Headers(options.headers || {});
        if (accessToken) {
            headers.set('Authorization', `Bearer ${accessToken}`);
        }
        opts.headers = headers;

        let res = await fetch(url, opts);
        if (res.status === 401) {
            const refreshed = await refreshAccessToken();
            if (refreshed && accessToken) {
                headers.set('Authorization', `Bearer ${accessToken}`);
                opts.headers = headers;
                res = await fetch(url, opts);
            }
        }
        return res;
    }

    if (openLoginBtn) openLoginBtn.addEventListener('click', () => openAuthModal('login'));
    if (openRegisterBtn) openRegisterBtn.addEventListener('click', () => openAuthModal('register'));
    if (authCloseBtn) authCloseBtn.addEventListener('click', closeAuthModal);
    if (tabLogin) tabLogin.addEventListener('click', () => switchAuthTab('login'));
    if (tabRegister) tabRegister.addEventListener('click', () => switchAuthTab('register'));

    if (logoutBtn) {
        logoutBtn.addEventListener('click', async () => {
            await fetch('/api/auth/logout', {
                method: 'POST',
                credentials: 'same-origin',
                headers: { 'Content-Type': 'application/json' }
            });
            accessToken = null;
            currentUser = null;
            updateAuthUI();
        });
    }

    if (loginForm) {
        loginForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            const submitBtn = document.getElementById('login-submit-btn');
            const email = document.getElementById('login-email').value.trim();
            const password = document.getElementById('login-password').value;

            if (authErrorEl) authErrorEl.hidden = true;
            if (authSuccessEl) authSuccessEl.hidden = true;
            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.textContent = 'Signing in...';
            }

            try {
                const res = await fetch('/api/auth/login', {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ email, password })
                });
                const data = await res.json();
                if (!res.ok) {
                    throw new Error(data.detail || 'Invalid credentials.');
                }
                accessToken = data.access_token;
                currentUser = data.user;
                document.getElementById('login-password').value = '';
                updateAuthUI();
                closeAuthModal();

                if (document.getElementById('dashboard-view')) {
                    window.location.reload();
                }
            } catch (err) {
                if (authErrorEl) {
                    authErrorEl.hidden = false;
                    authErrorEl.textContent = err.message || 'Sign in failed.';
                }
            } finally {
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.textContent = 'Sign In';
                }
            }
        });
    }

    if (registerForm) {
        registerForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            const submitBtn = document.getElementById('register-submit-btn');
            const fullName = document.getElementById('register-name').value.trim();
            const email = document.getElementById('register-email').value.trim();
            const password = document.getElementById('register-password').value;
            const confirm = document.getElementById('register-confirm').value;

            if (authErrorEl) authErrorEl.hidden = true;
            if (authSuccessEl) authSuccessEl.hidden = true;

            if (password !== confirm) {
                if (authErrorEl) {
                    authErrorEl.hidden = false;
                    authErrorEl.textContent = 'Passwords do not match.';
                }
                return;
            }

            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.textContent = 'Creating account...';
            }

            try {
                const res = await fetch('/api/auth/register', {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ full_name: fullName, email, password })
                });
                const data = await res.json();
                if (!res.ok) {
                    throw new Error(data.detail || 'Registration failed.');
                }
                document.getElementById('register-password').value = '';
                document.getElementById('register-confirm').value = '';
                switchAuthTab('login');
                document.getElementById('login-email').value = email;
                if (authSuccessEl) {
                    authSuccessEl.hidden = false;
                    authSuccessEl.textContent = 'Account created successfully! Please sign in.';
                }
            } catch (err) {
                if (authErrorEl) {
                    authErrorEl.hidden = false;
                    authErrorEl.textContent = err.message || 'Registration failed.';
                }
            } finally {
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.textContent = 'Create Account';
                }
            }
        });
    }

    async function loadMyDatasets() {
        if (!myDatasetsSection || !myDatasetsList || !accessToken) return;
        try {
            const res = await authFetch('/api/datasets');
            if (!res.ok) return;
            const data = await res.json();
            myDatasetsSection.hidden = false;
            myDatasetsList.innerHTML = '';

            if (!data.datasets || data.datasets.length === 0) {
                myDatasetsList.innerHTML = '<p style="color: var(--text-muted); font-size: 0.9rem;">No uploaded datasets yet.</p>';
                return;
            }

            data.datasets.forEach((ds) => {
                const row = document.createElement('div');
                row.className = 'my-dataset-row';
                row.innerHTML = `
                    <div>
                        <strong>${escapeHtml(ds.filename)}</strong>
                        <div style="font-size: 0.8rem; color: var(--text-muted);">
                            ${ds.rows_count.toLocaleString()} rows · ${ds.columns_count} cols · ${escapeHtml(ds.file_type.toUpperCase())}
                        </div>
                    </div>
                    <div class="my-dataset-actions">
                        <a class="btn btn-primary btn-sm" href="/dashboard?file_id=${encodeURIComponent(ds.file_id)}">Open</a>
                        <button type="button" class="btn btn-secondary btn-sm delete-ds-btn" data-file-id="${escapeHtml(ds.file_id)}">Delete</button>
                    </div>
                `;
                myDatasetsList.appendChild(row);
            });

            myDatasetsList.querySelectorAll('.delete-ds-btn').forEach((btn) => {
                btn.addEventListener('click', async () => {
                    const id = btn.getAttribute('data-file-id');
                    const delRes = await authFetch(`/api/datasets/${id}`, { method: 'DELETE' });
                    if (delRes.ok) loadMyDatasets();
                });
            });
        } catch (err) {
            console.error(err);
        }
    }

    await refreshAccessToken();

    const themeToggleBtn = document.getElementById('theme-toggle');
    if (themeToggleBtn) {
        const savedTheme = localStorage.getItem('theme') || 'dark';
        document.documentElement.setAttribute('data-theme', savedTheme);
        updateThemeIcon(savedTheme);

        themeToggleBtn.addEventListener('click', () => {
            const currentTheme = document.documentElement.getAttribute('data-theme');
            const newTheme = currentTheme === 'light' ? 'dark' : 'light';
            document.documentElement.setAttribute('data-theme', newTheme);
            localStorage.setItem('theme', newTheme);
            updateThemeIcon(newTheme);
        });
    }

    function updateThemeIcon(theme) {
        if (!themeToggleBtn) return;
        themeToggleBtn.textContent = theme === 'light' ? 'Dark' : 'Light';
    }

    const dropZone = document.getElementById('drop-zone');
    const fileInput = document.getElementById('file-input');
    const uploadStatus = document.getElementById('upload-status');
    const progressBarFill = document.getElementById('progress-bar-fill');
    const progressText = document.getElementById('progress-text');
    const heroUploadBtn = document.getElementById('hero-upload-btn');
    const tryDemoBtn = document.getElementById('try-demo-btn');
    const uploadSection = document.getElementById('upload-section');
    const demoPanel = document.getElementById('demo-panel');
    const demoStatus = document.getElementById('demo-status');
    const demoOptions = document.querySelectorAll('.demo-option');

    if (dropZone && fileInput) {
        dropZone.addEventListener('click', () => fileInput.click());

        ['dragenter', 'dragover'].forEach((eventName) => {
            dropZone.addEventListener(eventName, (e) => {
                e.preventDefault();
                dropZone.classList.add('dragover');
            }, false);
        });

        ['dragleave', 'drop'].forEach((eventName) => {
            dropZone.addEventListener(eventName, (e) => {
                e.preventDefault();
                dropZone.classList.remove('dragover');
            }, false);
        });

        dropZone.addEventListener('drop', (e) => {
            const dt = e.dataTransfer;
            const files = dt.files;
            if (files.length > 0) {
                handleFileUpload(files[0]);
            }
        });

        fileInput.addEventListener('change', (e) => {
            if (e.target.files.length > 0) {
                handleFileUpload(e.target.files[0]);
            }
        });
    }

    if (heroUploadBtn && fileInput) {
        heroUploadBtn.addEventListener('click', () => {
            if (uploadSection) {
                uploadSection.scrollIntoView({ behavior: 'smooth', block: 'center' });
            } else {
                fileInput.click();
            }
        });
    }

    if (tryDemoBtn && demoPanel) {
        tryDemoBtn.addEventListener('click', () => {
            demoPanel.hidden = false;
            demoPanel.scrollIntoView({ behavior: 'smooth', block: 'center' });
        });
    }

    demoOptions.forEach((option) => {
        option.addEventListener('click', async () => {
            const datasetId = option.getAttribute('data-demo-id');
            if (!datasetId) return;
            await loadDemoDataset(datasetId, option);
        });
    });

    async function handleFileUpload(file) {
        const allowedExtensions = /(\.csv|\.xlsx|\.xls)$/i;
        if (!allowedExtensions.exec(file.name)) {
            alert('Invalid file format. Please upload a CSV or Excel (.xlsx/.xls) file.');
            return;
        }

        if (!accessToken) {
            const refreshed = await refreshAccessToken();
            if (!refreshed) {
                openAuthModal('login', 'Please sign in to upload private datasets.');
                return;
            }
        }

        const formData = new FormData();
        formData.append('file', file);

        uploadStatus.style.display = 'flex';
        progressBarFill.style.width = '0%';
        progressText.textContent = 'Uploading file...';

        const xhr = new XMLHttpRequest();
        xhr.open('POST', '/upload', true);
        xhr.withCredentials = true;
        if (accessToken) {
            xhr.setRequestHeader('Authorization', `Bearer ${accessToken}`);
        }

        xhr.upload.addEventListener('progress', (e) => {
            if (e.lengthComputable) {
                const percentComplete = Math.round((e.loaded / e.total) * 100);
                const displayPercent = Math.min(percentComplete, 95);
                progressBarFill.style.width = `${displayPercent}%`;
                progressText.textContent = `Uploading dataset: ${displayPercent}%`;
            }
        });

        xhr.onload = function() {
            if (xhr.status === 200) {
                progressBarFill.style.width = '100%';
                progressText.textContent = 'Dataset parsed successfully! Redirecting...';
                const response = JSON.parse(xhr.responseText);
                setTimeout(() => {
                    window.location.href = `/dashboard?file_id=${response.file_id}`;
                }, 800);
            } else if (xhr.status === 401) {
                resetUploadUI();
                openAuthModal('login', 'Your session expired. Please sign in to upload datasets.');
            } else {
                let errorMsg = 'Failed to upload file.';
                try {
                    const response = JSON.parse(xhr.responseText);
                    errorMsg = response.detail || errorMsg;
                } catch (e) {
                    console.error(e);
                }

                resetUploadUI();
                alert(`Error: ${errorMsg}`);
            }
        };

        xhr.onerror = function() {
            resetUploadUI();
            alert('A network error occurred during upload. Please try again.');
        };

        xhr.send(formData);
    }

    async function loadDemoDataset(datasetId, selectedButton) {
        if (demoStatus) {
            demoStatus.textContent = 'Loading demo dataset and preparing dashboard...';
        }
        demoOptions.forEach((button) => { button.disabled = true; });
        if (selectedButton) selectedButton.classList.add('is-loading');

        try {
            const res = await authFetch(`/api/demo-dataset/${datasetId}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' }
            });
            const data = await res.json();
            if (!res.ok) {
                throw new Error(data.detail || 'Could not load demo dataset.');
            }
            if (demoStatus) {
                demoStatus.textContent = `Opening ${data.dataset} dashboard...`;
            }
            window.location.href = `/dashboard?file_id=${data.file_id}`;
        } catch (err) {
            console.error(err);
            if (demoStatus) {
                demoStatus.textContent = err.message || 'Could not load demo dataset.';
            }
            demoOptions.forEach((button) => { button.disabled = false; });
            if (selectedButton) selectedButton.classList.remove('is-loading');
        }
    }

    function resetUploadUI() {
        uploadStatus.style.display = 'none';
        progressBarFill.style.width = '0%';
        if (fileInput) fileInput.value = '';
    }

    const urlParams = new URLSearchParams(window.location.search);
    const fileId = urlParams.get('file_id');

    if (fileId && document.getElementById('dashboard-view')) {
        loadAiProviderIndicator();
        loadSummary();
        loadQuality();
        loadCharts();
        loadInsights();
        loadChatHistory();
        setupDatasetChat();
        setupExportActions();
    }

    async function loadSummary() {
        try {
            const res = await authFetch(`/api/summary/${fileId}`);
            if (res.status === 401 || res.status === 403) {
                openAuthModal('login', 'Sign in with the owning account to view this private dataset.');
                return;
            }
            if (!res.ok) throw new Error('Summary API failed');
            const data = await res.json();
            if (!data || !Array.isArray(data.columns)) {
                throw new Error('Summary response did not include a column profile.');
            }

            const memEl = document.getElementById('meta-memory');
            if (memEl && data.memory_usage) memEl.textContent = data.memory_usage;

            animateMetric(document.getElementById('metric-rows'), data.rows || 0);
            animateMetric(document.getElementById('metric-cols'), data.columns_count || 0);
            animateMetric(document.getElementById('metric-dups'), data.duplicates || 0);

            const dupPct = data.rows > 0 ? (data.duplicates / data.rows) * 100 : 0;
            const dupBadge = document.getElementById('dup-badge');
            if (dupPct > 5) {
                dupBadge.className = 'metric-footer danger';
                dupBadge.innerHTML = `${dupPct.toFixed(1)}% duplication rate`;
            } else {
                dupBadge.className = 'metric-footer success';
                dupBadge.innerHTML = `Clean profile (${dupPct.toFixed(1)}%)`;
            }

            const tableBody = document.getElementById('columns-table-body');
            tableBody.innerHTML = '';

            data.columns.forEach((col, idx) => {
                const tr = document.createElement('tr');
                tr.innerHTML = `
                    <td>${idx + 1}</td>
                    <td style="font-weight: 600; color: var(--text-primary);">${escapeHtml(col.name)}</td>
                    <td>
                        <span class="file-type-badge">${escapeHtml(col.type)}</span>
                        <small style="color: var(--text-muted);">(${escapeHtml(col.raw_type)})</small>
                    </td>
                    <td>${col.missing_count} (${col.missing_pct.toFixed(1)}%)</td>
                    <td>${col.unique_count.toLocaleString()}</td>
                `;
                tableBody.appendChild(tr);
            });

            document.querySelectorAll('.summary-skeleton').forEach((el) => el.classList.remove('skeleton', 'skeleton-card', 'skeleton-title'));
        } catch (err) {
            console.error(err);
            showErrorState('summary-section', err.message);
        }
    }

    async function loadQuality() {
        try {
            const res = await authFetch(`/api/quality/${fileId}`);
            if (res.status === 401 || res.status === 403) return;
            if (!res.ok) throw new Error('Quality API failed');
            const data = await res.json();
            if (!data || typeof data !== 'object') {
                throw new Error('Quality response was not a valid object.');
            }

            const scoreVal = document.getElementById('metric-quality');
            animateMetric(scoreVal, data.quality_score || 0, '%');

            const qualityBadge = document.getElementById('quality-badge');
            if (data.quality_score >= 85) {
                qualityBadge.className = 'metric-footer success';
                qualityBadge.innerHTML = 'Excellent data health';
            } else if (data.quality_score >= 60) {
                qualityBadge.className = 'metric-footer warning';
                qualityBadge.innerHTML = 'Minor structural issues';
            } else {
                qualityBadge.className = 'metric-footer danger';
                qualityBadge.innerHTML = 'Action required: Poor quality';
            }

            const warningsList = document.getElementById('quality-findings-list');
            warningsList.innerHTML = '';

            if (Array.isArray(data.warnings) && data.warnings.length > 0) {
                data.warnings.forEach((warn) => {
                    const isOutlier = warn.includes('outlier') || warn.includes('anomaly');
                    const isDup = warn.includes('duplicate');
                    const alertType = isOutlier ? 'info' : isDup ? 'warning' : 'danger';
                    const alertLabel = isOutlier ? 'Insight' : isDup ? 'Warning' : 'Issue';

                    const div = document.createElement('div');
                    div.className = `warning-item ${alertType}`;
                    div.innerHTML = `
                        <span class="warning-icon">${alertLabel}</span>
                        <div>${escapeHtml(warn)}</div>
                    `;
                    warningsList.appendChild(div);
                });
            } else {
                warningsList.innerHTML = `
                    <div class="warning-item success" style="background-color: rgba(16, 185, 129, 0.06); border-color: rgba(16, 185, 129, 0.15); color: #10b981;">
                        <span class="warning-icon">OK</span>
                        <div>All structural parameters are clean. No warnings detected.</div>
                    </div>
                `;
            }

            const statsBody = document.getElementById('stats-table-body');
            statsBody.innerHTML = '';

            const stats = data.stats && typeof data.stats === 'object' ? data.stats : {};
            if (stats && Object.keys(stats).length > 0) {
                Object.keys(stats).forEach((col) => {
                    const row = stats[col];
                    const tr = document.createElement('tr');
                    tr.innerHTML = `
                        <td style="font-weight: 600; color: var(--text-primary);">${escapeHtml(col)}</td>
                        <td>${formatNumber(row.mean)}</td>
                        <td>${formatNumber(row.median)}</td>
                        <td>${formatNumber(row.std)}</td>
                        <td>${formatNumber(row.min)}</td>
                        <td>${formatNumber(row.max)}</td>
                        <td>${formatNumber(row.q25)} - ${formatNumber(row.q75)}</td>
                    `;
                    statsBody.appendChild(tr);
                });
            } else {
                statsBody.innerHTML = `
                    <tr>
                        <td colspan="7" style="text-align: center; color: var(--text-muted);">No numerical columns available for statistics.</td>
                    </tr>
                `;
            }

            document.querySelectorAll('.quality-skeleton').forEach((el) => el.classList.remove('skeleton', 'skeleton-card', 'skeleton-title'));
        } catch (err) {
            console.error(err);
            showErrorState('quality-section', err.message);
        }
    }

    async function loadCharts() {
        try {
            const res = await authFetch(`/api/charts/${fileId}`);
            if (res.status === 401 || res.status === 403) return;
            if (!res.ok) throw new Error('Charts API failed');
            const chartData = await res.json();
            if (!chartData || typeof chartData !== 'object') {
                throw new Error('Charts response was not a valid object.');
            }

            const visualGrid = document.getElementById('visualizations-grid');
            visualGrid.innerHTML = '';

            const activeTheme = document.documentElement.getAttribute('data-theme') || 'dark';

            if (Object.keys(chartData).length > 0) {
                for (const chartKey of Object.keys(chartData)) {
                    const colDiv = document.createElement('div');
                    colDiv.className = 'chart-card-wrapper';
                    colDiv.innerHTML = `
                        <div class="card">
                            <div class="chart-heading"><span>Auto-generated view</span><strong>${escapeHtml(chartKey.replaceAll('_', ' '))}</strong></div>
                            <div class="chart-container" id="chart-${chartKey}"></div>
                        </div>
                    `;
                    visualGrid.appendChild(colDiv);

                    const chartContainer = document.getElementById(`chart-${chartKey}`);
                    try {
                        const figure = parseChartFigure(chartData[chartKey], chartKey);
                        adjustPlotlyLayout(figure, activeTheme);
                        await renderPlotlyChart(chartContainer, chartKey, figure);
                    } catch (chartError) {
                        console.error(`Could not render chart ${chartKey}`, chartError);
                        chartContainer.innerHTML = '<div class="chart-empty-state">This chart could not be rendered. The rest of the dashboard is still available.</div>';
                    }
                }

                const observer = new MutationObserver((mutations) => {
                    mutations.forEach((mutation) => {
                        if (mutation.attributeName === 'data-theme') {
                            const newTheme = document.documentElement.getAttribute('data-theme');
                            Object.keys(chartData).forEach((chartKey) => {
                                const chartDiv = document.getElementById(`chart-${chartKey}`);
                                if (chartDiv) {
                                    const figure = parseChartFigure(chartData[chartKey], chartKey);
                                    adjustPlotlyLayout(figure, newTheme);
                                    Plotly.relayout(chartDiv, figure.layout);
                                }
                            });
                        }
                    });
                });
                observer.observe(document.documentElement, { attributes: true });
            } else {
                visualGrid.innerHTML = `
                    <div class="card full-width" style="text-align: center; padding: 3rem; color: var(--text-muted);">
                        No charts could be auto-generated. Please check dataset columns.
                    </div>
                `;
            }

            document.querySelectorAll('.charts-skeleton').forEach((el) => { el.style.display = 'none'; });
        } catch (err) {
            console.error(err);
            showErrorState('visualizations-section', err.message);
        }
    }

    function adjustPlotlyLayout(parsedChart, theme) {
        if (!parsedChart.layout) parsedChart.layout = {};

        const isDark = theme === 'dark';
        const txtColor = isDark ? '#cbd5e1' : '#1e293b';
        const gridColor = isDark ? 'rgba(148, 163, 184, 0.08)' : 'rgba(148, 163, 184, 0.15)';

        parsedChart.layout.paper_bgcolor = 'rgba(0,0,0,0)';
        parsedChart.layout.plot_bgcolor = 'rgba(0,0,0,0)';
        parsedChart.layout.font = { color: txtColor, family: 'Inter, system-ui, sans-serif' };

        if (parsedChart.layout.xaxis) {
            parsedChart.layout.xaxis.gridcolor = gridColor;
            parsedChart.layout.xaxis.zerolinecolor = gridColor;
        }
        if (parsedChart.layout.yaxis) {
            parsedChart.layout.yaxis.gridcolor = gridColor;
            parsedChart.layout.yaxis.zerolinecolor = gridColor;
        }
    }

    function parseChartFigure(chartJson, chartKey) {
        console.debug(`[charts] raw chart object for ${chartKey}:`, chartJson);

        let figure;
        if (typeof chartJson === 'string') {
            figure = JSON.parse(chartJson);
        } else {
            figure = chartJson;
        }

        if (!figure || !Array.isArray(figure.data)) {
            throw new Error(`Invalid Plotly figure payload for ${chartKey}`);
        }

        console.debug(`[charts] ${chartKey} figure.data:`, figure.data);
        console.debug(`[charts] ${chartKey} figure.layout:`, figure.layout);
        console.debug(`[charts] ${chartKey} figure.data.length:`, figure.data.length);

        return figure;
    }

    async function renderPlotlyChart(container, chartKey, figure) {
        if (!container) {
            throw new Error(`Missing chart container for ${chartKey}`);
        }

        const { width, height } = container.getBoundingClientRect();
        console.debug(`[charts] ${chartKey} container size:`, { width, height });
        if (width === 0 || height === 0) {
            console.warn(`[charts] ${chartKey} container has zero dimensions before render`);
        }

        if (!window.Plotly || typeof Plotly.newPlot !== 'function') {
            throw new Error('Plotly did not load. Check the chart library connection.');
        }

        await Plotly.newPlot(
            container,
            figure.data,
            figure.layout,
            { responsive: true }
        );
    }

    async function loadInsights() {
        try {
            const res = await authFetch(`/api/insights/${fileId}`);
            if (res.status === 401 || res.status === 403) return;
            if (!res.ok) throw new Error('Insights API failed');
            const data = await res.json();
            if (!data || !Array.isArray(data.insights)) {
                throw new Error('Insights response did not include an insight list.');
            }

            const insightsContainer = document.getElementById('insights-cards-container');
            insightsContainer.innerHTML = '';

            if (data.insights.length === 0) {
                insightsContainer.innerHTML = '<div class="empty-state">No automated insights were generated for this dataset yet.</div>';
            }

            data.insights.forEach((insight) => {
                const card = document.createElement('div');
                card.className = `insight-card ${insight.type}`;
                card.innerHTML = `
                    <div class="insight-title">${escapeHtml(insight.title || 'Dataset signal')}</div>
                    <div class="insight-desc">${escapeHtml(insight.text)}</div>
                `;
                insightsContainer.appendChild(card);
            });

            document.querySelectorAll('.insights-skeleton').forEach((el) => el.classList.remove('skeleton', 'skeleton-card', 'skeleton-title'));
        } catch (err) {
            console.error(err);
            showErrorState('insights-section', err.message);
        }
    }

    async function loadAiProviderIndicator() {
        const indicator = document.getElementById('provider-indicator');
        if (!indicator) return;

        try {
            const res = await fetch('/api/ai-provider');
            if (!res.ok) throw new Error('Provider API failed');
            const data = await res.json();
            indicator.textContent = `Active provider: ${data.provider || 'unknown'}`;
        } catch (err) {
            console.error(err);
            indicator.textContent = 'Active provider: unavailable';
        }
    }

    async function loadChatHistory() {
        try {
            const res = await authFetch(`/api/chat/${fileId}/history`);
            if (!res.ok) return;
            const data = await res.json();
            if (data.messages && data.messages.length > 0) {
                data.messages.forEach((msg) => {
                    const label = msg.role === 'user' ? 'You' : 'Dataset Assistant';
                    appendChatMessage(msg.role, label, msg.content);
                });
            }
        } catch (err) {
            console.error(err);
        }
    }

    function setupDatasetChat() {
        const chatForm = document.getElementById('chat-form');
        const chatInput = document.getElementById('chat-input');
        const chatSubmitBtn = document.getElementById('chat-submit-btn');
        const chatHistory = document.getElementById('chat-history');
        const chatStatus = document.getElementById('chat-status');
        const chatError = document.getElementById('chat-error');
        const suggestionChips = document.querySelectorAll('.suggestion-chip');

        if (!chatForm || !chatInput || !chatSubmitBtn || !chatHistory || !chatStatus || !chatError) {
            return;
        }

        suggestionChips.forEach((chip) => {
            chip.addEventListener('click', () => {
                chatInput.value = chip.textContent.trim();
                chatInput.focus();
            });
        });

        chatForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            const queryText = chatInput.value.trim();
            if (!queryText) return;

            appendChatMessage('user', 'You', queryText);
            chatInput.value = '';
            chatError.hidden = true;
            setChatLoadingState(true, chatSubmitBtn, chatStatus);

            try {
                const res = await authFetch('/api/chat', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        file_id: fileId,
                        query: queryText
                    })
                });

                const response = await res.json();
                if (!res.ok) {
                    throw new Error(response.detail || 'Dataset chat request failed.');
                }

                const providerLabel = String(response.provider || 'assistant');
                appendChatMessage('assistant', `Dataset Assistant (${providerLabel})`, response.answer || 'No answer returned.');
            } catch (err) {
                console.error(err);
                chatError.hidden = false;
                chatError.textContent = err.message || 'The dataset assistant could not answer right now.';
                const fallbackMessage = err.message || 'I could not answer that right now.';
                appendChatMessage(
                    'assistant',
                    'Dataset Assistant',
                    fallbackMessage
                );
            } finally {
                setChatLoadingState(false, chatSubmitBtn, chatStatus);
            }
        });
    }

    function setChatLoadingState(isLoading, buttonEl, statusEl) {
        buttonEl.disabled = isLoading;
        buttonEl.innerHTML = isLoading
            ? '<span class="chat-loading-dots" aria-hidden="true"><i></i><i></i><i></i></span> Thinking...'
            : '<span class="btn-icon">&#8593;</span> Ask XLYTICS';
        buttonEl.classList.toggle('is-loading', isLoading);
        statusEl.textContent = isLoading ? 'Analyzing dataset context...' : '';
    }

    function appendChatMessage(role, label, message) {
        const chatHistory = document.getElementById('chat-history');
        if (!chatHistory) return;

        const messageEl = document.createElement('div');
        messageEl.className = `chat-message ${role}`;
        const roleEl = document.createElement('div');
        roleEl.className = 'chat-role';
        roleEl.textContent = label;
        const bubbleEl = document.createElement('div');
        bubbleEl.className = 'chat-bubble';
        if (role === 'assistant') {
            // Markdown is escaped before only the supported, controlled tags are added.
            bubbleEl.innerHTML = renderSafeMarkdown(message);
        } else {
            bubbleEl.textContent = String(message ?? '');
        }
        messageEl.append(roleEl, bubbleEl);
        chatHistory.appendChild(messageEl);
        chatHistory.scrollTop = chatHistory.scrollHeight;
    }

    function renderSafeMarkdown(markdown) {
        const escaped = escapeHtml(String(markdown ?? ''));
        const lines = escaped.split(/\r?\n/);
        const output = [];
        let listType = null;
        let inCodeBlock = false;
        let codeLines = [];

        const closeList = () => {
            if (listType) {
                output.push(`</${listType}>`);
                listType = null;
            }
        };
        const inline = (value) => value
            .replace(/`([^`]+)`/g, '<code>$1</code>')
            .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
            .replace(/__([^_\n]+)__/g, '<strong>$1</strong>')
            .replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>')
            .replace(/(^|[^_])_([^_\n]+)_(?!_)/g, '$1<em>$2</em>');

        lines.forEach((line) => {
            if (line.trim().startsWith('```')) {
                if (inCodeBlock) {
                    output.push(`<pre><code>${codeLines.join('\n')}</code></pre>`);
                    codeLines = [];
                    inCodeBlock = false;
                } else {
                    closeList();
                    inCodeBlock = true;
                }
                return;
            }
            if (inCodeBlock) {
                codeLines.push(line);
                return;
            }

            const heading = line.match(/^#{1,3}\s+(.+)$/);
            const unordered = line.match(/^[-*]\s+(.+)$/);
            const ordered = line.match(/^\d+[.]\s+(.+)$/);
            if (heading) {
                closeList();
                const level = Math.min(line.match(/^#+/)[0].length + 2, 5);
                output.push(`<h${level}>${inline(heading[1])}</h${level}>`);
            } else if (unordered || ordered) {
                const nextType = unordered ? 'ul' : 'ol';
                if (listType !== nextType) {
                    closeList();
                    listType = nextType;
                    output.push(`<${listType}>`);
                }
                output.push(`<li>${inline((unordered || ordered)[1])}</li>`);
            } else if (line.trim() === '') {
                closeList();
            } else {
                closeList();
                output.push(`<p>${inline(line)}</p>`);
            }
        });

        if (inCodeBlock) output.push(`<pre><code>${codeLines.join('\n')}</code></pre>`);
        closeList();
        return output.join('');
    }

    function setupExportActions() {
        const btnPrint = document.getElementById('btn-export-pdf');
        const btnJson = document.getElementById('btn-export-json');

        if (btnPrint) {
            btnPrint.addEventListener('click', () => {
                window.print();
            });
        }

        if (btnJson) {
            btnJson.addEventListener('click', async () => {
                try {
                    btnJson.disabled = true;
                    btnJson.textContent = 'Exporting...';

                    const res = await authFetch(`/api/download-export/${fileId}`);
                    if (!res.ok) throw new Error('JSON export failed');
                    const data = await res.json();

                    const dataStr = `data:text/json;charset=utf-8,${encodeURIComponent(JSON.stringify(data, null, 2))}`;
                    const downloadAnchor = document.createElement('a');
                    downloadAnchor.setAttribute('href', dataStr);
                    downloadAnchor.setAttribute('download', `analytics_profile_${fileId}.json`);
                    document.body.appendChild(downloadAnchor);
                    downloadAnchor.click();
                    downloadAnchor.remove();

                    btnJson.disabled = false;
                    btnJson.textContent = 'Export JSON';
                } catch (err) {
                    console.error(err);
                    alert('Could not export dataset parameters.');
                    btnJson.disabled = false;
                    btnJson.textContent = 'Export JSON';
                }
            });
        }
    }

    function escapeHtml(str) {
        if (typeof str !== 'string') return str;
        return str.replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#039;');
    }

    function formatNumber(num) {
        if (num === null || num === undefined) return '-';
        if (typeof num !== 'number') return num;
        if (Number.isInteger(num)) return num.toLocaleString();
        return num.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }

    function animateMetric(element, target, suffix = '') {
        if (!element) return;
        const numericTarget = Number(target);
        if (!Number.isFinite(numericTarget)) {
            element.textContent = `-${suffix}`;
            return;
        }
        const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        const render = (value) => {
            const formatted = suffix === '%' ? value.toFixed(1) : Math.round(value).toLocaleString();
            element.textContent = `${formatted}${suffix}`;
        };
        if (reducedMotion) {
            render(numericTarget);
            return;
        }
        const startedAt = performance.now();
        const duration = 520;
        const tick = (now) => {
            const progress = Math.min((now - startedAt) / duration, 1);
            const eased = 1 - Math.pow(1 - progress, 3);
            render(numericTarget * eased);
            if (progress < 1) window.requestAnimationFrame(tick);
        };
        window.requestAnimationFrame(tick);
    }

    function setupMotion() {
        if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
        const targets = document.querySelectorAll('.minimal-hero, .workflow-section, .minimal-upload, .demo-panel, .landing-features, .metrics-grid, .section-grid, #visualizations-section, #insights-section, #query-section');
        if (!targets.length) return;
        document.body.classList.add('motion-ready');
        targets.forEach((target) => target.classList.add('reveal-on-scroll'));
        if (!('IntersectionObserver' in window)) {
            targets.forEach((target) => target.classList.add('is-visible'));
            return;
        }
        const observer = new IntersectionObserver((entries, currentObserver) => {
            entries.forEach((entry) => {
                if (!entry.isIntersecting) return;
                entry.target.classList.add('is-visible');
                currentObserver.unobserve(entry.target);
            });
        }, { threshold: 0.08 });
        targets.forEach((target) => observer.observe(target));
    }

    function showErrorState(sectionId, message = '') {
        const section = document.getElementById(sectionId);
        if (section) {
            section.innerHTML = `
                <div class="card section-error-state">
                    <div class="section-error-title">
                        <span>Error</span> We could not load this section.
                    </div>
                    <p>
                        ${escapeHtml(message || 'The server returned an unexpected response.')} Refresh the dashboard to try again.
                    </p>
                </div>
            `;
        }
    }

    setupMotion();
});
