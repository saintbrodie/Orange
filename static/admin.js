lucide.createIcons();
const orangeTeamMode = document.documentElement.dataset.orangeMode === 'team';

        function escapeHtml(value) {
            return String(value ?? '')
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#039;');
        }

        window.roundTo16 = function(el) {
            let val = parseInt(el.value);
            if (isNaN(val)) return;
            el.value = Math.round(val / 16) * 16;
        };

        window.handleRatioChange = function(slot) {
            const name = document.getElementById(`setting-ar-slot-${slot}-name`).value;
            const mp = parseFloat(document.getElementById('setting-target-mp').value);
            if (name === 'custom' || isNaN(mp)) return;
            
            // Parse ratio (e.g. "16:9" -> 16/9)
            const parts = name.split(':');
            if (parts.length !== 2) return;
            const wRatio = parseInt(parts[0]);
            const hRatio = parseInt(parts[1]);
            const ratio = wRatio / hRatio;

            // Math: TotalPixels = MP * (1024 * 1024)
            // This multiplier (1048576) aligns 1.0 MP @ 1:1 exactly to 1024x1024
            const totalPixels = mp * 1048576;
            
            // Adjust ratio for common standards (e.g. SDXL/Flux standards)
            let effectiveRatio = ratio;
            if (name === '16:9') effectiveRatio = 1.75;
            else if (name === '9:16') effectiveRatio = 1 / 1.75;
            else if (name === '21:9') effectiveRatio = 2.39;
            else if (name === '9:21') effectiveRatio = 1 / 2.39;
            
            const hRaw = Math.sqrt(totalPixels / effectiveRatio);
            const h = Math.round(hRaw / 16) * 16;
            const w = Math.round((h * effectiveRatio) / 16) * 16;

            // Round to nearest multiple of 16
            document.getElementById(`setting-ar-slot-${slot}-h`).value = h;
            document.getElementById(`setting-ar-slot-${slot}-w`).value = w;
        };

        window.handleMPChange = function() {
            [1, 2, 3].forEach(slot => handleRatioChange(slot));
        };

        window.toggleModifyTool = function() {
            const cb = document.getElementById('setting-modify-enabled');
            const select = document.getElementById('setting-modify-tool');
            const dot = document.getElementById('modify-toggle-dot');
            if (cb.checked) {
                select.disabled = false;
                dot.classList.add('translate-x-3');
                dot.classList.replace('bg-white', 'bg-orange-500');
            } else {
                select.disabled = true;
                select.value = '';
                dot.classList.remove('translate-x-3');
                dot.classList.replace('bg-orange-500', 'bg-white');
            }
        };

        window.toggleGlobalLlm = function() {
            const cb = document.getElementById('setting-llm-enabled');
            const fields = document.getElementById('llm-settings-fields');
            const dot = document.getElementById('llm-toggle-dot');
            if (cb.checked) {
                fields.classList.remove('hidden');
                dot.classList.add('translate-x-3');
                dot.classList.replace('bg-white', 'bg-orange-500');
            } else {
                fields.classList.add('hidden');
                dot.classList.remove('translate-x-3');
                dot.classList.replace('bg-orange-500', 'bg-white');
            }
        };

        window.handleModelSelectChange = function() {
            const select = document.getElementById('setting-llm-model');
            const customContainer = document.getElementById('setting-llm-model-custom-container');
            const customInput = document.getElementById('setting-llm-model-custom');
            if (select.value === '__custom__') {
                customContainer.classList.remove('hidden');
            } else {
                customContainer.classList.add('hidden');
                customInput.value = '';
            }
        };

        window.handleToolModelSelectChange = function() {
            const select = document.getElementById('edit-tool-llm-model');
            const customContainer = document.getElementById('edit-tool-llm-model-custom-container');
            const customInput = document.getElementById('edit-tool-llm-model-custom');
            if (select.value === '__custom__') {
                customContainer.classList.remove('hidden');
            } else {
                customContainer.classList.add('hidden');
                customInput.value = '';
            }
        };

        window.populateModelSelect = function(selectEl, customContainerId, customInputId, provider, activeValue, fetchedModels = []) {
            if (!selectEl) return;
            if (activeValue === '__custom__') activeValue = '';
            selectEl.innerHTML = '';
            
            const isOverride = selectEl.id === 'edit-tool-llm-model';
            const defaultOpt = document.createElement('option');
            defaultOpt.value = '';
            defaultOpt.textContent = isOverride ? 'Use default global model' : 'Select a model...';
            selectEl.appendChild(defaultOpt);

            const allModels = Array.from(new Set([...fetchedModels]));

            allModels.forEach(m => {
                const opt = document.createElement('option');
                opt.value = m;
                opt.textContent = m;
                selectEl.appendChild(opt);
            });

            const customOpt = document.createElement('option');
            customOpt.value = '__custom__';
            customOpt.textContent = 'Custom Model...';
            selectEl.appendChild(customOpt);

            const customContainer = document.getElementById(customContainerId);
            const customInput = document.getElementById(customInputId);

            if (!activeValue) {
                selectEl.value = '';
                customContainer.classList.add('hidden');
                customInput.value = '';
            } else if (allModels.includes(activeValue)) {
                selectEl.value = activeValue;
                customContainer.classList.add('hidden');
                customInput.value = '';
            } else {
                selectEl.value = '__custom__';
                customContainer.classList.remove('hidden');
                customInput.value = activeValue;
            }
        };


        const loginContainer = document.getElementById('login-container');
        const dashboardContainer = document.getElementById('dashboard-container');
        const loginBtn = document.getElementById('login-btn');
        const logoutBtn = document.getElementById('logout-btn');
        const adminMenu = document.getElementById('admin-menu');
        const adminKeyInput = document.getElementById('admin-key');
        const loginError = document.getElementById('login-error');
        const loginErrorMessage = document.getElementById('login-error-message');

        let currentKey = orangeTeamMode ? null : localStorage.getItem('orange_admin_key');
        let currentPeriod = 'all';
        
        let activeFetchedModels = [];

        // Period filter events
        document.querySelectorAll('.period-btn').forEach(btn => {
            btn.addEventListener('click', (e) => {
                document.querySelectorAll('.period-btn').forEach(b => {
                    b.className = "period-btn px-3 py-1.5 rounded-md text-xs font-medium text-zinc-400 hover:text-zinc-200 transition-colors";
                });
                e.target.className = "period-btn px-3 py-1.5 rounded-md text-xs font-medium bg-zinc-800 text-zinc-100 shadow-sm transition-colors";
                currentPeriod = e.target.getAttribute('data-period');
                if (orangeTeamMode && teamContainer.dataset.view === 'analytics') {
                    teamContainer.dataset.period = currentPeriod;
                    teamContainer.dispatchEvent(new Event('orange:team-view'));
                }
                if (currentKey || orangeTeamMode) {
                    fetchData(currentKey);
                }
            });
        });

        if (orangeTeamMode) {
            localStorage.removeItem('orange_admin_key');
            localStorage.removeItem('orange_setup_recovery_key');
        }

        if (currentKey || orangeTeamMode) {
            fetchData(currentKey);
        }

        loginBtn.addEventListener('click', () => {
            const key = adminKeyInput.value.trim();
            if (!key) return;
            fetchData(key);
        });

        adminKeyInput.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') {
                loginBtn.click();
            }
        });

        logoutBtn.addEventListener('click', async () => {
            if (orangeTeamMode) {
                try {
                    const response = await fetch('/api/team/logout', { method: 'POST' });
                    if (!response.ok && response.status !== 401) throw new Error();
                    location.replace('/team');
                } catch {
                    alert('Could not sign out. Try again.');
                }
                return;
            }
            localStorage.removeItem('orange_admin_key');
            fetch('/api/admin/media/session', { method: 'DELETE' }).catch(() => {});
            currentKey = null;
            dashboardContainer.classList.add('hidden');
            settingsContainer.classList.add('hidden');
            toolsContainer.classList.add('hidden');
            if(galleryContainer) galleryContainer.classList.add('hidden');
            logoutBtn.classList.add('hidden');
            adminMenu.classList.add('hidden');
            adminMenu.classList.remove('flex');
            loginContainer.classList.remove('hidden');
            adminKeyInput.value = '';
        });

        async function fetchData(key) {
            const originalBtnText = loginBtn.innerHTML;
            loginBtn.innerHTML = '<i data-lucide="loader-2" class="w-5 h-5 animate-spin"></i> Authenticating...';
            lucide.createIcons();

            try {
                const headers = orangeTeamMode ? {} : { Authorization: 'Bearer ' + key };
                const requestedPeriod = currentPeriod;
                const filters = new URLSearchParams({ period: requestedPeriod, summary_only: orangeTeamMode });
                const res = await fetch(`/api/admin/usage?${filters}`, { headers });
                if (orangeTeamMode && (res.status === 401 || res.status === 403)) {
                    location.replace('/team');
                    return;
                }
                if (!res.ok) {
                    const error = await res.json().catch(() => ({}));
                    if (res.status === 401) {
                        currentKey = null;
                        localStorage.removeItem('orange_admin_key');
                    }
                    loginErrorMessage.textContent = res.status === 401 ? 'Invalid Admin Key'
                        : res.status === 403 && typeof error.detail === 'string' ? error.detail
                        : 'Orange could not load Admin. Try again.';
                    loginError.classList.remove('hidden');
                    return;
                }
                const data = await res.json();

                // Login Success
                if (!orangeTeamMode) localStorage.setItem('orange_admin_key', key);
                currentKey = key;
                loginError.classList.add('hidden');

                if (!loginContainer.classList.contains('hidden')) {
                    loginContainer.classList.add('hidden');
                    logoutBtn.classList.remove('hidden');
                    adminMenu.classList.remove('hidden');
                    adminMenu.classList.add('flex');
                    const params = new URLSearchParams(location.search);
                    const requested = params.get('settings') === 'keys' ? 'general' : orangeTeamMode && params.get('view');
                    const savedTab = requested || localStorage.getItem('orange_admin_tab') || 'general';
                    const tabMap = { general: tabGeneral, tools: tabTools, analytics: tabAnalytics, gallery: tabGallery };
                    if (orangeTeamMode) Object.assign(tabMap, { team: tabTeam, storage: tabStorage });
                    (Object.hasOwn(tabMap, savedTab) ? tabMap[savedTab] : tabGeneral).click();
                }

                if (requestedPeriod === currentPeriod) renderDashboard(data);
            } catch {
                loginErrorMessage.textContent = 'Orange could not load Admin. Check the connection and try again.';
                loginError.classList.remove('hidden');
            } finally {
                loginBtn.innerHTML = originalBtnText;
                lucide.createIcons();
            }
        }

        function renderBreakdown(elementId, records, field) {
            const list = document.getElementById(elementId);
            list.replaceChildren();
            for (const record of records) {
                const item = document.createElement('li');
                item.className = 'flex justify-between items-center gap-2 py-2 border-b border-zinc-800/50 last:border-0';
                const label = document.createElement('span');
                label.className = 'text-zinc-300 font-medium break-all';
                const value = record[field] || 'Unknown';
                label.textContent = field === 'status' ? value.replaceAll('_', ' ') : value;
                const count = document.createElement('strong');
                count.className = 'bg-zinc-800/50 text-orange-400 border border-zinc-700/50 px-2 py-1 rounded-md text-xs';
                count.textContent = record.count;
                item.append(label, count);
                list.append(item);
            }
        }

        function renderDashboard(data) {
            document.getElementById('total-count').textContent = data.total;
            renderBreakdown('tools-list', data.tools_summary, 'tool_id');
            renderBreakdown('provider-list', data.provider_summary, 'provider');
            renderBreakdown('status-list', data.status_summary, 'status');

            const logsBody = document.getElementById('logs-body');
            logsBody.replaceChildren();
            for (const log of data.logs) {
                const date = new Date(`${log.timestamp?.replace(' ', 'T').replace(/Z$/, '')}Z`);
                const time = Number.isNaN(date.getTime()) ? 'Unknown time' : date.toLocaleString();
                const provider = log.model ? `${log.provider} / ${log.model}` : log.provider;
                const row = document.createElement('tr');
                row.className = 'hover:bg-zinc-800/30 transition-colors';
                for (const value of [`#${log.id}`, time, log.tool_id, provider, log.status.replaceAll('_', ' ')]) {
                    const cell = document.createElement('td');
                    cell.className = 'px-6 py-3 text-zinc-300';
                    cell.textContent = value || 'Unknown';
                    row.append(cell);
                }
                logsBody.append(row);
            }
        }


        document.getElementById('export-csv-btn').addEventListener('click', async () => {
            const btn = document.getElementById('export-csv-btn');
            const originalBtnText = btn.innerHTML;
            btn.innerHTML = '<i data-lucide="loader-2" class="w-5 h-5 animate-spin inline-block align-text-bottom"></i> Exporting...';
            lucide.createIcons();

            try {
                const res = await adminFetch('/api/admin/usage?period=' + currentPeriod + '&export=true');
                if (!res.ok) throw new Error("Failed to fetch full logs");
                const data = await res.json();
                const logsToExport = data.logs;

                if (!logsToExport || logsToExport.length === 0) {
                    alert('No data to export.');
                    return;
                }

                const headers = ['ID', 'Timestamp', 'Tool ID', 'Provider', 'Model', 'Status'];

                const escapeCSV = (str) => {
                    if (str === null || str === undefined) return '';
                    const text = String(str);
                    const stringified = /^\s*[=+@-]|^[\t\r\n]/.test(text) ? "'" + text : text;
                    if (/[,"\r\n]/.test(stringified)) {
                        return '"' + stringified.replace(/"/g, '""') + '"';
                    }
                    return stringified;
                };

                const rows = logsToExport.map(log => [
                    escapeCSV(log.id),
                    escapeCSV(log.timestamp),
                    escapeCSV(log.tool_id),
                    escapeCSV(log.provider),
                    escapeCSV(log.model),
                    escapeCSV(log.status)
                ]);

                const csvContent = [headers.map(escapeCSV).join(','), ...rows.map(r => r.join(','))].join('\n');

                const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
                const url = URL.createObjectURL(blob);

                const link = document.createElement('a');
                link.setAttribute('href', url);
                link.setAttribute('download', `orange_analytics_${currentPeriod}.csv`);
                link.style.visibility = 'hidden';
                document.body.appendChild(link);
                link.click();
                document.body.removeChild(link);
                URL.revokeObjectURL(url);
            } catch (e) {
                alert('Export failed: ' + e);
            } finally {
                btn.innerHTML = originalBtnText;
                lucide.createIcons();
            }
        });


        // Helper for authenticated fetches
        function adminFetch(url, options = {}) {
            options.headers = options.headers || {};
            if (!orangeTeamMode) options.headers['Authorization'] = 'Bearer ' + currentKey;
            return fetch(url, options);
        }

        document.getElementById('backup-db-btn').addEventListener('click', async () => {
            try {
                const res = await adminFetch('/api/admin/db/backup');
                if (!res.ok) throw new Error('Backup failed');
                const blob = await res.blob();
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = 'usage_logs_backup.db';
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
                URL.revokeObjectURL(url);
            } catch (e) {
                alert('Backup failed: ' + e.message);
            }
        });

        const restoreInput = document.getElementById('restore-db-input');
        document.getElementById('restore-db-btn').addEventListener('click', () => {
            restoreInput.click();
        });

        restoreInput.addEventListener('change', async (e) => {
            const file = e.target.files[0];
            if (!file) return;

            if (!confirm('Are you sure you want to restore the database? This will overwrite current usage logs.')) {
                e.target.value = '';
                return;
            }

            const formData = new FormData();
            formData.append('file', file);

            try {
                const res = await adminFetch('/api/admin/db/restore', {
                    method: 'POST',
                    body: formData
                });
                if (res.ok) {
                    alert('Database restored successfully!');
                } else {
                    const data = await res.json();
                    alert('Restore failed: ' + (data.detail || 'Unknown error'));
                }
            } catch (err) {
                alert('Restore failed: ' + err);
            }

            e.target.value = '';
        });

        if(document.getElementById('restore-defaults-btn')) {
            document.getElementById('restore-defaults-btn').addEventListener('click', async () => {
                if (!confirm('Are you sure you want to restore default workflows? This will copy default .json files to your active folder.')) return;
                
                const overwrite = confirm('Do you want to overwrite existing workflows that share the same name as the defaults? (Click Cancel to only restore missing workflows)');
                
                const btn = document.getElementById('restore-defaults-btn');
                const orig = btn.innerHTML;
                btn.innerHTML = '<i data-lucide="loader-2" class="w-4 h-4 animate-spin"></i> Restoring...';
                
                try {
                    const res = await adminFetch(`/api/admin/workflows/restore-defaults?overwrite=${overwrite}`, { method: 'POST' });
                    const data = await res.json();
                    if (res.ok) {
                        alert('Defaults restored successfully! Refreshing tools...');
                        await loadEditorData();
                    } else {
                        alert('Restore failed: ' + data.detail);
                    }
                } catch(e) {
                    alert('Error restoring defaults: ' + e);
                }
                
                btn.innerHTML = orig;
                lucide.createIcons();
            });
        }

        // LLM Provider Base URL Defaults & Fetching Logic
        const llmDefaults = {
            managed: "",
            openai: "https://api.openai.com/v1",
            "openai-cloud": "",
            "openai-compatible": "http://127.0.0.1:11434/v1",
            ollama: "http://127.0.0.1:11434",
            gemini: "https://generativelanguage.googleapis.com",
            anthropic: "https://api.anthropic.com"
        };

        function isLocalLlmUi(provider, baseUrl) {
            if (provider === 'managed') return true;
            if (provider !== 'openai-compatible') return false;
            const raw = (baseUrl || llmDefaults['openai-compatible'] || '').trim();
            if (!raw) return false;
            try {
                const host = new URL(raw).hostname.toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '');
                if (!host) return false;
                if (host === 'localhost' || host === '::1' || host.endsWith('.local')) return true;
                if (/^127\./.test(host) || /^10\./.test(host) || /^192\.168\./.test(host) || /^169\.254\./.test(host)) return true;
                if (/^172\.(1[6-9]|2\d|3[01])\./.test(host)) return true;
                if (/^(fc|fd|fe8|fe9|fea|feb)/i.test(host) && host.includes(':')) return true;
                return !host.includes('.');
            } catch {
                return false;
            }
        }

        function updateLlmSharedAccessUi() {
            const row = document.getElementById('llm-shared-access-row');
            const note = document.getElementById('llm-local-access-note');
            if (!row || !note) return;
            const provider = document.getElementById('setting-llm-provider')?.value || '';
            const baseUrl = document.getElementById('setting-llm-baseurl')?.value.trim() || '';
            const local = isLocalLlmUi(provider, baseUrl);
            note.classList.toggle('hidden', !local);
            row.classList.toggle('hidden', local);
        }

        if (document.getElementById('setting-llm-provider')) {
            document.getElementById('setting-llm-provider').addEventListener('change', (e) => {
                const provider = e.target.value;
                const urlInput = document.getElementById('setting-llm-baseurl');
                const currentUrl = urlInput.value.trim();
                activeFetchedModels = [];
                document.getElementById('setting-llm-apikey').value = '';
                if (provider === 'openai-compatible') urlInput.value = llmDefaults[provider];
                else urlInput.value = '';
                
                const defaultUrls = Object.values(llmDefaults);
                if (!currentUrl || defaultUrls.includes(currentUrl)) {
                    urlInput.value = llmDefaults[provider] || '';
                }

                // Re-populate global model select with presets for the new provider
                populateModelSelect(
                    document.getElementById('setting-llm-model'),
                    'setting-llm-model-custom-container',
                    'setting-llm-model-custom',
                    provider,
                    '',
                    activeFetchedModels
                );
                updateLlmSharedAccessUi();
                if (window.syncManagedEnhancerProviderUI) window.syncManagedEnhancerProviderUI();
            });
        }
        if (document.getElementById('setting-llm-baseurl')) {
            document.getElementById('setting-llm-baseurl').addEventListener('input', updateLlmSharedAccessUi);
            document.getElementById('setting-llm-baseurl').addEventListener('change', updateLlmSharedAccessUi);
        }

        if (document.getElementById('setting-llm-model')) {
            document.getElementById('setting-llm-model').addEventListener('change', handleModelSelectChange);
        }
        if (document.getElementById('edit-tool-llm-model')) {
            document.getElementById('edit-tool-llm-model').addEventListener('change', handleToolModelSelectChange);
        }

        if (document.getElementById('fetch-models-btn')) {
            document.getElementById('fetch-models-btn').addEventListener('click', async (e) => {
                e.preventDefault();
                const btn = document.getElementById('fetch-models-btn');
                const provider = document.getElementById('setting-llm-provider').value;
                const baseUrl = provider === 'openai-compatible' ? document.getElementById('setting-llm-baseurl').value.trim() : '';
                const apiKey = provider === 'openai-compatible' ? document.getElementById('setting-llm-apikey').value.trim() : '';
                
                const origHTML = btn.innerHTML;
                btn.innerHTML = '<i data-lucide="loader-2" class="w-3.5 h-3.5 animate-spin"></i>';
                btn.disabled = true;
                lucide.createIcons();

                try {
                    const res = await adminFetch('/api/admin/llm/models', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ provider, baseUrl, apiKey })
                    });

                    if (!res.ok) {
                        const data = await res.json();
                        throw new Error(data.detail || "Failed to fetch models");
                    }

                    const data = await res.json();
                    if (data.models && data.models.length > 0) {
                        activeFetchedModels = data.models;

                        // Re-populate global model select with active fetched models
                        const currentGlobalModelVal = document.getElementById('setting-llm-model').value === '__custom__'
                            ? document.getElementById('setting-llm-model-custom').value
                            : document.getElementById('setting-llm-model').value;
                        populateModelSelect(
                            document.getElementById('setting-llm-model'),
                            'setting-llm-model-custom-container',
                            'setting-llm-model-custom',
                            provider,
                            currentGlobalModelVal,
                            activeFetchedModels
                        );

                        // If tool is actively editing, also re-populate its override select
                        if (editingToolIndex !== -1) {
                            const activeToolModelVal = document.getElementById('edit-tool-llm-model').value === '__custom__'
                                ? document.getElementById('edit-tool-llm-model-custom').value
                                : document.getElementById('edit-tool-llm-model').value;
                            populateModelSelect(
                                document.getElementById('edit-tool-llm-model'),
                                'edit-tool-llm-model-custom-container',
                                'edit-tool-llm-model-custom',
                                provider,
                                activeToolModelVal,
                                activeFetchedModels
                            );
                        }

                        alert(`Successfully loaded ${data.models.length} models! Choose one from the dropdown menu.`);
                    } else {
                        alert("No models returned by provider.");
                    }
                } catch (err) {
                    alert("Error fetching models: " + err.message);
                } finally {
                    btn.innerHTML = origHTML;
                    btn.disabled = false;
                    lucide.createIcons();
                }
            });
        }

        // Added Tool Editor JS
        const tabGeneral = document.getElementById('tab-general');
        const tabAnalytics = document.getElementById('tab-analytics');
        const tabTools = document.getElementById('tab-tools');
        const tabTeam = document.getElementById('tab-team');
        const teamContainer = document.getElementById('admin-team-container');
        const tabGallery = document.getElementById('tab-gallery');
        const tabStorage = document.getElementById('tab-storage');
        const settingsContainer = document.getElementById('settings-container');
        const toolsContainer = document.getElementById('tools-container');
        const galleryContainer = document.getElementById('gallery-container');

        const galleryModal = document.getElementById('gallery-modal');
        const galleryModalClose = document.getElementById('gallery-modal-close');
        const galleryModalPrev = document.getElementById('gallery-modal-prev');
        const galleryModalNext = document.getElementById('gallery-modal-next');
        const galleryModalMediaContainer = document.getElementById('gallery-modal-media-container');
        const galleryModalAnalytics = document.getElementById('gallery-modal-analytics');
        const galleryModalDownload = document.getElementById('gallery-modal-download');
        const galleryModalOpen = document.getElementById('gallery-modal-open');
        const galleryModalDelete = document.getElementById('gallery-modal-delete');

        let rawGalleryItems = [];
        let filteredGalleryItems = [];
        let galleryGroups = [];
        let currentGalleryIndex = 0;
        let renderedGroupsCount = 0;
        let selectedPromptIds = new Set();
        let lastSelectedGlobalIndex = null;
        const GROUPS_PER_PAGE = 3;
        
        const galleryToolFilter = document.getElementById('gallery-tool-filter');
        const galleryLoadingSentinel = document.getElementById('gallery-loading-sentinel');

        let appConfig = null;
        let teamToolVisibility = null;
        let availableWorkflowFiles = [];
        let editingToolIndex = -1;
        let parsedNodes = {}; // Cache of nodes from currently selected workflow json
        const MAPPING_TYPES = ['prompt', 'image', 'image2', 'resolution', 'seed', 'duration', 'outputText'];

        function resetTabs() {
            if (orangeTeamMode) {
                const url = new URL(location.href);
                if (url.searchParams.has('view') || url.searchParams.has('user')) {
                    url.searchParams.delete('view');
                    url.searchParams.delete('user');
                    history.replaceState(history.state, '', url);
                }
            }
            const defaultClass = "admin-tab flex items-center gap-2 text-zinc-400 hover:text-zinc-200 px-4 py-2 rounded-lg text-sm font-medium transition";
            tabGeneral.className = defaultClass;
            tabTools.className = defaultClass;
            tabTeam.className = defaultClass;
            tabAnalytics.className = defaultClass;
            if(tabGallery) tabGallery.className = defaultClass;
            tabStorage.className = defaultClass;

            settingsContainer.classList.add('hidden');
            toolsContainer.classList.add('hidden');
            teamContainer.classList.add('hidden');
            dashboardContainer.classList.add('hidden');
            if(galleryContainer) {
                galleryContainer.classList.add('hidden');
                galleryContainer.classList.remove('flex');
            }
        }

        const activeClass = "admin-tab active flex items-center gap-2 bg-zinc-800 text-orange-400 px-4 py-2 rounded-lg text-sm font-medium shadow-sm border border-zinc-700 transition";

        async function openGeneralSettings() {
            resetTabs();
            tabGeneral.className = activeClass;
            settingsContainer.classList.remove('hidden');
            localStorage.setItem('orange_admin_tab', 'general');
            await Promise.all([loadEditorData(), loadListenerSettings()]);
        }
        tabGeneral.addEventListener('click', openGeneralSettings);

        tabTools.addEventListener('click', async () => {
            resetTabs();
            tabTools.className = activeClass;
            toolsContainer.classList.remove('hidden');
            localStorage.setItem('orange_admin_tab', 'tools');
            await loadEditorData();
        });

        function openTeamView(view, tab) {
            resetTabs();
            tab.className = activeClass;
            teamContainer.classList.remove('hidden');
            localStorage.setItem('orange_admin_tab', view);
            teamContainer.dataset.period = currentPeriod;
            teamContainer.dataset.view = view;
            teamContainer.dispatchEvent(new Event('orange:team-view'));
        }

        tabTeam.addEventListener('click', () => {
            if (orangeTeamMode) openTeamView('team', tabTeam);
        });

        tabStorage.addEventListener('click', () => {
            if (orangeTeamMode) openTeamView('storage', tabStorage);
        });

        tabAnalytics.addEventListener('click', () => {
            if (orangeTeamMode) openTeamView('analytics', tabAnalytics);
            else {
                resetTabs();
                tabAnalytics.className = activeClass;
            }
            dashboardContainer.classList.remove('hidden');
            localStorage.setItem('orange_admin_tab', 'analytics');
        });

        if(tabGallery) {
            tabGallery.addEventListener('click', async () => {
                if (orangeTeamMode) {
                    openTeamView('gallery', tabGallery);
                    return;
                }
                resetTabs();
                tabGallery.className = activeClass;
                galleryContainer.classList.remove('hidden');
                galleryContainer.classList.add('flex');
                localStorage.setItem('orange_admin_tab', 'gallery');
                await loadGallery();
            });
        }
        
        if(document.getElementById('refresh-gallery-btn')) {
            document.getElementById('refresh-gallery-btn').addEventListener('click', loadGallery);
        }

        async function loadGallery() {
            const empty = document.getElementById('gallery-empty');
            const btn = document.getElementById('refresh-gallery-btn');
            
            btn.innerHTML = '<i data-lucide="loader-2" class="w-4 h-4 animate-spin"></i> Loading...';
            lucide.createIcons();
            
            try {
                const res = await adminFetch('/api/admin/media');
                if (res.ok) {
                    const data = await res.json();
                    if (data.media && data.media.length > 0) {
                        rawGalleryItems = data.media;
                        
                        // Populate tool filter dropdown
                        const tools = new Set();
                        rawGalleryItems.forEach(item => {
                            if (item.analytics && item.analytics.tool_id) {
                                tools.add(item.analytics.tool_id);
                            }
                        });
                        
                        const currentVal = galleryToolFilter.value;
                        galleryToolFilter.innerHTML = '<option value="all">All Tools</option>';
                        Array.from(tools).sort().forEach(t => {
                            const opt = document.createElement('option');
                            opt.value = t;
                            opt.textContent = t;
                            galleryToolFilter.appendChild(opt);
                        });
                        if (tools.has(currentVal)) {
                            galleryToolFilter.value = currentVal;
                        }
                        
                        applyGalleryFilters();
                    } else {
                        rawGalleryItems = [];
                        applyGalleryFilters();
                    }
                }
            } catch (e) {
                console.error("Gallery load error", e);
            }
            
            btn.innerHTML = '<i data-lucide="refresh-cw" class="w-4 h-4"></i> Refresh';
            lucide.createIcons();
        }

        function updateBulkActionsUI() {
            const bar = document.getElementById('gallery-bulk-actions');
            const countEl = document.getElementById('bulk-select-count');
            const count = selectedPromptIds.size;
            
            if (count > 0) {
                bar.classList.remove('hidden');
                bar.classList.add('flex');
                countEl.innerText = `${count} Items Selected`;
            } else {
                bar.classList.add('hidden');
                bar.classList.remove('flex');
            }
        }

        function renderSelectionStates() {
            // Find all gallery items and update their visual state
            document.querySelectorAll('[data-prompt-id]').forEach(el => {
                const pid = decodeURIComponent(el.dataset.promptId);
                const checkbox = el.querySelector('.gallery-item-checkbox');
                if (selectedPromptIds.has(pid)) {
                    el.classList.add('border-orange-500', 'bg-orange-500/10');
                    el.classList.remove('border-zinc-800');
                    if(checkbox) checkbox.checked = true;
                } else {
                    el.classList.remove('border-orange-500', 'bg-orange-500/10');
                    el.classList.add('border-zinc-800');
                    if(checkbox) checkbox.checked = false;
                }
            });
        }

        window.toggleSelect = function(globalIndex, event) {
            if (event) event.stopPropagation();
            const item = filteredGalleryItems[globalIndex];
            const isSelected = selectedPromptIds.has(item.prompt_id);
            
            if (event && event.shiftKey && lastSelectedGlobalIndex !== null) {
                const start = Math.min(globalIndex, lastSelectedGlobalIndex);
                const end = Math.max(globalIndex, lastSelectedGlobalIndex);
                // If the one we just clicked was selected, we are range selecting ON
                // If it was unselected, we are range selecting OFF
                // But usually shift-click is for ADDING to selection
                for (let i = start; i <= end; i++) {
                    selectedPromptIds.add(filteredGalleryItems[i].prompt_id);
                }
            } else {
                if (isSelected) {
                    selectedPromptIds.delete(item.prompt_id);
                } else {
                    selectedPromptIds.add(item.prompt_id);
                }
            }
            
            lastSelectedGlobalIndex = globalIndex;
            updateBulkActionsUI();
            renderSelectionStates();
        };

        window.toggleGroupSelect = function(groupIndex, event) {
            if(event) event.stopPropagation();
            const group = galleryGroups[groupIndex];
            const allSelected = group.items.every(item => selectedPromptIds.has(item.prompt_id));
            if (allSelected) {
                group.items.forEach(item => selectedPromptIds.delete(item.prompt_id));
            } else {
                group.items.forEach(item => selectedPromptIds.add(item.prompt_id));
            }
            updateBulkActionsUI();
            renderSelectionStates();
        };

        if(document.getElementById('bulk-clear-btn')) {
            document.getElementById('bulk-clear-btn').addEventListener('click', () => {
                selectedPromptIds.clear();
                updateBulkActionsUI();
                renderSelectionStates();
            });
        }

        if(document.getElementById('bulk-delete-btn')) {
            document.getElementById('bulk-delete-btn').addEventListener('click', async () => {
                const count = selectedPromptIds.size;
                if (!confirm(`Are you sure you want to delete ${count} selected generations?`)) return;
                
                const btn = document.getElementById('bulk-delete-btn');
                const origHTML = btn.innerHTML;
                btn.innerHTML = '<i data-lucide="loader-2" class="w-4 h-4 animate-spin"></i> Deleting...';
                btn.disabled = true;
                
                try {
                    const res = await adminFetch('/api/admin/bulk-delete', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ prompt_ids: Array.from(selectedPromptIds) })
                    });
                    if (res.ok) {
                        selectedPromptIds.clear();
                        updateBulkActionsUI();
                        loadGallery(); // Full refresh
                    } else {
                        alert("Bulk delete failed.");
                    }
                } catch(e) { alert("Error during bulk delete."); }
                
                btn.innerHTML = origHTML;
                btn.disabled = false;
                lucide.createIcons();
            });
        }

        function applyGalleryFilters() {
            const filterVal = galleryToolFilter.value;
            const empty = document.getElementById('gallery-empty');
            const grid = document.getElementById('gallery-grid');
            
            if (filterVal === 'all') {
                filteredGalleryItems = [...rawGalleryItems];
            } else {
                filteredGalleryItems = rawGalleryItems.filter(i => i.analytics && i.analytics.tool_id === filterVal);
            }
            
            if (filteredGalleryItems.length === 0) {
                grid.innerHTML = '';
                galleryGroups = [];
                if(galleryLoadingSentinel) galleryLoadingSentinel.classList.add('hidden');
                empty.classList.remove('hidden');
                empty.classList.add('flex');
                return;
            }
            
            empty.classList.add('hidden');
            empty.classList.remove('flex');
            
            const groupsMap = {};
            filteredGalleryItems.forEach((item, index) => {
                let dateStr = 'Unknown Date';
                if (item.analytics && item.analytics.timestamp) {
                    try {
                        const d = new Date(item.analytics.timestamp.endsWith('Z') ? item.analytics.timestamp : item.analytics.timestamp + "Z");
                        const today = new Date();
                        const yesterday = new Date(today);
                        yesterday.setDate(yesterday.getDate() - 1);
                        
                        if (d.toDateString() === today.toDateString()) {
                            dateStr = 'Today';
                        } else if (d.toDateString() === yesterday.toDateString()) {
                            dateStr = 'Yesterday';
                        } else {
                            dateStr = d.toLocaleDateString(undefined, { month: 'long', day: 'numeric', year: 'numeric' });
                        }
                    } catch(e) {}
                }
                if (!groupsMap[dateStr]) groupsMap[dateStr] = [];
                groupsMap[dateStr].push({ ...item, globalIndex: index });
            });
            
            galleryGroups = Object.keys(groupsMap).map(k => ({ label: k, items: groupsMap[k] }));
            
            grid.innerHTML = '';
            renderedGroupsCount = 0;
            renderNextGalleryGroups();
        }

        function renderNextGalleryGroups() {
            if (renderedGroupsCount >= galleryGroups.length) {
                if(galleryLoadingSentinel) galleryLoadingSentinel.classList.add('hidden');
                return;
            }
            
            const grid = document.getElementById('gallery-grid');
            const limit = Math.min(renderedGroupsCount + GROUPS_PER_PAGE, galleryGroups.length);
            
            for (let i = renderedGroupsCount; i < limit; i++) {
                const group = galleryGroups[i];
                let groupHtml = `<div class="space-y-4 animate-in fade-in duration-500">
                    <h3 class="text-sm font-semibold text-zinc-400 border-b border-zinc-800 pb-2">
                        <button type="button" class="w-full flex justify-between items-center cursor-pointer hover:text-zinc-200 transition-colors group/header text-left" onclick="toggleGroupSelect(${i}, event)">
                            <span>${escapeHtml(group.label)}</span>
                            <span class="text-[10px] uppercase tracking-widest opacity-0 group-hover/header:opacity-70 group-focus-visible/header:opacity-70 transition-opacity font-bold">Click to select all</span>
                        </button>
                    </h3>
                    <div class="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6 gap-3">
                `;
                
                group.items.forEach(item => {
                    let mediaEl = '';
                    const url = `/api/output?prompt_id=${encodeURIComponent(item.prompt_id)}&type=${encodeURIComponent(item.type)}`;
                    const labelText = item.filename || item.prompt_id || 'Generated output';
                    const filename = document.createElement('span');
                    filename.className = 'text-[10px] font-mono text-zinc-300 truncate';
                    filename.textContent = labelText;
                    
                    if (item.type === 'video') {
                        mediaEl = `<video src="${url}" class="w-full h-full object-cover rounded-xl" autoplay loop muted playsinline></video>`;
                    } else if (item.type === 'audio') {
                        mediaEl = `
                            <div class="w-full h-full flex flex-col items-center justify-center bg-zinc-800 rounded-xl p-4 gap-2">
                                <i data-lucide="music" class="w-6 h-6 text-orange-500"></i>
                            </div>
                        `;
                    } else {
                        mediaEl = `<img src="${url}" alt="${escapeHtml(labelText)}" class="w-full h-full object-cover rounded-xl shadow-lg border border-zinc-800/50" loading="lazy">`;
                    }
                    
                    const isSelected = selectedPromptIds.has(item.prompt_id);
                    groupHtml += `
                        <div class="aspect-square relative group overflow-hidden rounded-xl bg-zinc-900 border ${isSelected ? 'border-orange-500 bg-orange-500/10' : 'border-zinc-800'} hover:border-orange-500/50 transition-colors cursor-pointer" 
                             role="button"
                             tabindex="0"
                             aria-label="Preview ${escapeHtml(labelText)}"
                             data-prompt-id="${encodeURIComponent(item.prompt_id)}"
                             onclick="openGalleryModal(${item.globalIndex})"
                             onkeydown="if(event.target===this&&(event.key==='Enter'||event.key===' ')){event.preventDefault();openGalleryModal(${item.globalIndex});}">
                            ${mediaEl}
                            
                            <!-- Checkbox Overlay -->
                            <div class="absolute top-2 left-2 z-10 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 transition-opacity ${isSelected ? 'opacity-100' : ''}">
                                <input type="checkbox" class="gallery-item-checkbox w-5 h-5 rounded border-zinc-700 bg-zinc-900 text-orange-600 focus:ring-orange-500 focus:ring-offset-zinc-900 transition-all cursor-pointer" 
                                       aria-label="Select ${escapeHtml(labelText)}"
                                       ${isSelected ? 'checked' : ''} 
                                       onclick="toggleSelect(${item.globalIndex}, event)"
                                       onkeydown="event.stopPropagation()">
                            </div>

                            <div class="absolute inset-0 bg-gradient-to-t from-black/80 via-black/0 to-black/0 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 transition-opacity flex flex-col justify-end p-2 pointer-events-none">
                                ${filename.outerHTML}
                            </div>
                        </div>
                    `;
                });
                
                groupHtml += `</div></div>`;
                const wrapper = document.createElement('div');
                wrapper.innerHTML = groupHtml;
                grid.appendChild(wrapper.firstElementChild);
            }
            
            renderedGroupsCount = limit;
            lucide.createIcons();
            
            if (renderedGroupsCount < galleryGroups.length) {
                if(galleryLoadingSentinel) galleryLoadingSentinel.classList.remove('hidden');
            } else {
                if(galleryLoadingSentinel) galleryLoadingSentinel.classList.add('hidden');
            }
        }

        if(galleryToolFilter) {
            galleryToolFilter.addEventListener('change', applyGalleryFilters);
        }

        // Setup Intersection Observer for Infinite Scroll
        if (galleryLoadingSentinel) {
            const observer = new IntersectionObserver((entries) => {
                if (entries[0].isIntersecting) {
                    renderNextGalleryGroups();
                }
            }, { rootMargin: '200px' });
            observer.observe(galleryLoadingSentinel);
        }

        let lastGalleryFocus = null;

        window.openGalleryModal = function(index) {
            if (index < 0 || index >= filteredGalleryItems.length) return;
            const wasHidden = galleryModal.classList.contains('hidden');
            if (wasHidden) lastGalleryFocus = document.activeElement;
            currentGalleryIndex = index;
            const item = filteredGalleryItems[index];
            const url = `/api/output?prompt_id=${encodeURIComponent(item.prompt_id)}&type=${encodeURIComponent(item.type)}`;
            
            galleryModalMediaContainer.replaceChildren();
            if (item.type === 'video') {
                const video = document.createElement('video');
                video.src = url;
                video.className = 'max-w-full max-h-full object-contain rounded-lg shadow-lg';
                video.autoplay = true;
                video.loop = true;
                video.muted = true;
                video.playsInline = true;
                video.controls = true;
                galleryModalMediaContainer.appendChild(video);
            } else if (item.type === 'audio') {
                const audio = document.createElement('audio');
                audio.src = url;
                audio.controls = true;
                audio.className = 'w-full max-w-sm';
                galleryModalMediaContainer.appendChild(audio);
            } else {
                const img = document.createElement('img');
                img.src = url;
                img.alt = item.filename || item.prompt_id || 'Generated output';
                img.className = 'max-w-full max-h-full object-contain rounded-lg shadow-lg';
                galleryModalMediaContainer.appendChild(img);
            }
            
            galleryModalAnalytics.replaceChildren();
            if (item.analytics) {
                const a = item.analytics;
                let localTime = 'Unknown';
                try {
                    localTime = new Date(a.timestamp.endsWith('Z') ? a.timestamp : a.timestamp + "Z").toLocaleString();
                } catch(e){}
                
                let backendDisplay = a.backend_url || 'N/A';
                if (a.backend_url && appConfig && appConfig.comfyServers) {
                    const srv = appConfig.comfyServers.find(s => s.url === a.backend_url);
                    if (srv) backendDisplay = `Server ${srv.priority} (${a.backend_url})`;
                }
                
                const appendAnalyticsField = (labelText, valueText, valueClass, extraClass = '') => {
                    const wrap = document.createElement('div');
                    wrap.className = 'space-y-1';
                    const lbl = document.createElement('div');
                    lbl.className = 'text-[10px] text-zinc-400 uppercase font-bold tracking-wider';
                    lbl.textContent = labelText;
                    const val = document.createElement('div');
                    val.className = `${valueClass} text-xs bg-zinc-950 p-2 rounded border border-zinc-800 ${extraClass}`.trim();
                    val.textContent = valueText;
                    wrap.append(lbl, val);
                    galleryModalAnalytics.appendChild(wrap);
                };

                appendAnalyticsField('Timestamp', localTime, 'text-zinc-300 font-mono');
                appendAnalyticsField('Client IP', a.client_ip || 'N/A', 'text-zinc-300 font-mono');
                appendAnalyticsField('Tool ID', a.tool_id || 'N/A', 'text-orange-400 font-medium');
                appendAnalyticsField('Backend Server', backendDisplay, 'text-zinc-300 font-mono');
                appendAnalyticsField('Prompt', a.prompt || 'None', 'text-zinc-300', 'max-h-40 overflow-y-auto whitespace-pre-wrap');
            } else {
                const empty = document.createElement('div');
                empty.className = 'text-zinc-400 text-center py-4 italic';
                empty.textContent = 'No analytics data found for this generation.';
                galleryModalAnalytics.appendChild(empty);
            }
            
            galleryModalDownload.href = url;
            galleryModalOpen.href = url;
            
            galleryModal.classList.remove('hidden');
            document.body.style.overflow = 'hidden';
            
            galleryModalPrev.style.display = index > 0 ? 'block' : 'none';
            galleryModalNext.style.display = index < filteredGalleryItems.length - 1 ? 'block' : 'none';
            if (wasHidden && galleryModalClose) galleryModalClose.focus();
        };

        window.closeGalleryModal = function() {
            galleryModal.classList.add('hidden');
            document.body.style.overflow = '';
            galleryModalMediaContainer.replaceChildren();
            if (lastGalleryFocus && typeof lastGalleryFocus.focus === 'function') {
                lastGalleryFocus.focus();
            }
            lastGalleryFocus = null;
        };

        if(galleryModalClose) {
            galleryModalClose.addEventListener('click', closeGalleryModal);
            galleryModal.addEventListener('click', closeGalleryModal);
            galleryModalPrev.addEventListener('click', (e) => { e.stopPropagation(); openGalleryModal(currentGalleryIndex - 1); });
            galleryModalNext.addEventListener('click', (e) => { e.stopPropagation(); openGalleryModal(currentGalleryIndex + 1); });
            
            document.addEventListener('keydown', (e) => {
                if (!galleryModal.classList.contains('hidden')) {
                    if (e.key === 'Escape') closeGalleryModal();
                    else if (e.key === 'ArrowLeft') openGalleryModal(currentGalleryIndex - 1);
                    else if (e.key === 'ArrowRight') openGalleryModal(currentGalleryIndex + 1);
                    else if (e.key === 'Tab') {
                        const focusables = Array.from(
                            galleryModal.querySelectorAll('a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])')
                        ).filter(el => el.offsetParent !== null);
                        if (!focusables.length) return;
                        const first = focusables[0];
                        const last = focusables[focusables.length - 1];
                        if (e.shiftKey && (document.activeElement === first || !galleryModal.contains(document.activeElement))) {
                            e.preventDefault();
                            last.focus();
                        } else if (!e.shiftKey && document.activeElement === last) {
                            e.preventDefault();
                            first.focus();
                        }
                    }
                }
            });
        }

        if (galleryModalDelete) {
            galleryModalDelete.addEventListener('click', async (e) => {
                e.stopPropagation();
                const item = filteredGalleryItems[currentGalleryIndex];
                if (!confirm("Are you sure you want to delete this generation from history?")) return;
                
                galleryModalDelete.innerHTML = '<i data-lucide="loader-2" class="w-4 h-4 animate-spin"></i> Deleting...';
                lucide.createIcons();

                try {
                    const res = await adminFetch(`/api/admin/media/${encodeURIComponent(item.prompt_id)}`, { method: 'DELETE' });
                    if (res.ok) {
                        closeGalleryModal();
                        loadGallery(); // Refresh gallery
                    } else {
                        alert("Failed to delete.");
                    }
                } catch(e) { alert("Error deleting."); }
                
                galleryModalDelete.innerHTML = '<i data-lucide="trash-2" class="w-4 h-4"></i> Delete Generation';
                lucide.createIcons();
            });
        }

        function renderHfTokenStatus(data) {
            const status = document.getElementById('hf-token-status');
            status.textContent = data.source === 'environment'
                ? 'Using HF_TOKEN from the Orange server environment.'
                : data.configured ? 'Saved token available for downloads.' : 'No Hugging Face token configured.';
            document.getElementById('clear-hf-token-btn').disabled = !data.saved;
        }

        async function loadHfTokenStatus() {
            try {
                const res = await adminFetch('/api/admin/huggingface-token');
                const data = await res.json();
                if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not read token status.');
                renderHfTokenStatus(data);
            } catch (error) {
                document.getElementById('hf-token-status').textContent = error.message || 'Could not read token status. Try refreshing Settings.';
            }
        }

        async function updateHfToken(remove = false) {
            const input = document.getElementById('setting-hf-token');
            const status = document.getElementById('hf-token-status');
            if (!remove && !input.value.trim()) {
                status.textContent = 'Enter a token to save. The existing token has not changed.';
                return;
            }
            const save = document.getElementById('save-hf-token-btn');
            const clear = document.getElementById('clear-hf-token-btn');
            save.disabled = clear.disabled = true;
            try {
                const options = {method: remove ? 'DELETE' : 'POST'};
                if (!remove) {
                    options.headers = {'Content-Type': 'application/json'};
                    options.body = JSON.stringify({token: input.value.trim()});
                }
                const res = await adminFetch('/api/admin/huggingface-token', options);
                const data = await res.json();
                if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not update the Hugging Face token.');
                input.value = '';
                renderHfTokenStatus(data);
            } catch (error) {
                status.textContent = error.message || 'Could not update the Hugging Face token.';
                clear.disabled = false;
            } finally {
                save.disabled = false;
            }
        }

        document.getElementById('save-hf-token-btn').addEventListener('click', () => updateHfToken());
        document.getElementById('clear-hf-token-btn').addEventListener('click', () => updateHfToken(true));

        async function loadEditorData() {
            try {
                // Config
                const cRes = await adminFetch('/api/admin/config');
                if (cRes.ok) {
                    appConfig = await cRes.json();
                    if (orangeTeamMode) await loadTeamToolVisibility();
                    document.getElementById("setting-scrub-metadata").checked = appConfig.scrubMetadata !== false;
                    if (window.OrangeMediaAdmin) await OrangeMediaAdmin.refreshProviders();
                    if (window.OrangeCredentials) await OrangeCredentials.refresh();

                    await loadHfTokenStatus();

                    // Populate General Settings
                    if (!appConfig.comfyServers) {
                        appConfig.comfyServers = [];
                        if (appConfig.comfyServerUrl) {
                            appConfig.comfyServers.push({ url: appConfig.comfyServerUrl, priority: 1 });
                            delete appConfig.comfyServerUrl;
                        }
                    }
                    renderComfyServers();

                    document.getElementById('setting-admin-key').value = appConfig.adminKey || '';
                    document.getElementById('setting-target-mp').value = appConfig.targetMegapixels || '1.0';

                    // Populate global LLM settings
                    const llm = appConfig.llm || {};
                    const legacyOllamaProvider = llm.provider === 'ollama';
                    const legacyCompatible = llm.provider === 'openai' && llm.baseUrl && !/^https:\/\/api\.openai\.com(?:\/|$)/i.test(llm.baseUrl);
                    const llmUiProvider = legacyOllamaProvider || legacyCompatible ? 'openai-compatible' : llm.provider === 'openai' ? 'openai-cloud' : (llm.provider || 'openai-compatible');
                    let llmUiBaseUrl = llm.baseUrl || '';
                    if (legacyOllamaProvider) {
                        llmUiBaseUrl = (llmUiBaseUrl || 'http://127.0.0.1:11434').replace(/\/+$/, '');
                        if (!llmUiBaseUrl.endsWith('/v1')) llmUiBaseUrl += '/v1';
                    }
                    document.getElementById('setting-llm-enabled').checked = !!llm.enabled;
                    document.getElementById('setting-llm-provider').value = llmUiProvider;
                    document.getElementById('setting-llm-baseurl').value = llmUiProvider === 'openai-compatible' ? (llmUiBaseUrl || llmDefaults['openai-compatible']) : '';
                    document.getElementById('setting-llm-apikey').value = llmUiProvider === 'openai-compatible' ? (llm.apiKey || '') : '';
                    const allowSharedEl = document.getElementById('setting-llm-allow-shared');
                    if (allowSharedEl) allowSharedEl.checked = Boolean(llm.allowShared);
                    
                    try {
                        const gpRes = await adminFetch('/api/admin/prompts/global');
                        if (gpRes.ok) {
                            const gpData = await gpRes.json();
                            document.getElementById('setting-llm-systemprompt').value = gpData.prompt || '';
                        } else {
                            document.getElementById('setting-llm-systemprompt').value = '';
                        }
                    } catch(e) {
                        document.getElementById('setting-llm-systemprompt').value = '';
                    }

                    populateModelSelect(
                        document.getElementById('setting-llm-model'),
                        'setting-llm-model-custom-container',
                        'setting-llm-model-custom',
                        llm.provider || 'openai',
                        llm.model || '',
                        activeFetchedModels
                    );

                    toggleGlobalLlm();
                    updateLlmSharedAccessUi();
                    if (window.syncManagedEnhancerProviderUI) window.syncManagedEnhancerProviderUI();

                    if (appConfig.aspectRatios) {
                        const keys = Object.keys(appConfig.aspectRatios);
                        [1, 2, 3].forEach((slot, i) => {
                            const key = keys[i];
                            const select = document.getElementById(`setting-ar-slot-${slot}-name`);
                            const hInput = document.getElementById(`setting-ar-slot-${slot}-h`);
                            const wInput = document.getElementById(`setting-ar-slot-${slot}-w`);
                            
                            if (key) {
                                // Find if this key is in our preset list
                                let found = false;
                                for (let opt of select.options) {
                                    if (opt.value === key) {
                                        select.value = key;
                                        found = true;
                                        break;
                                    }
                                }
                                if (!found) select.value = 'custom';
                                
                                hInput.value = appConfig.aspectRatios[key].height;
                                wInput.value = appConfig.aspectRatios[key].width;
                            }
                        });
                    }

                    // Populate Modify Image Tool dropdown
                    const modifySelect = document.getElementById('setting-modify-tool');
                    const modifyCb = document.getElementById('setting-modify-enabled');
                    const modifyDot = document.getElementById('modify-toggle-dot');
                    modifySelect.innerHTML = '<option value="">Select a tool...</option>';
                    // Only show tools that accept image input
                    (appConfig.tools || []).forEach(t => {
                        if ((t.nodeMapping && t.nodeMapping.image) || (t.provider && t.api?.references > 0)) {
                            const option = new Option(`${t.name} (${t.id})`, t.id);
                            modifySelect.appendChild(option);
                        }
                    });
                    if (appConfig.modifyTool) {
                        modifyCb.checked = true;
                        modifySelect.disabled = false;
                        modifySelect.value = appConfig.modifyTool;
                        modifyDot.classList.add('translate-x-3');
                        modifyDot.classList.replace('bg-white', 'bg-orange-500');
                    } else {
                        modifyCb.checked = false;
                        modifySelect.disabled = true;
                        modifyDot.classList.remove('translate-x-3');
                        modifyDot.classList.replace('bg-orange-500', 'bg-white');
                    }
                }

                // Workflows
                const wRes = await adminFetch('/api/admin/workflows');
                if (wRes.ok) {
                    const data = await wRes.json();
                    availableWorkflowFiles = data.files || [];
                }

                renderToolsList();
                updateWorkflowDropdown();
            } catch (e) { console.error("Error loading tools data."); }
        }

        let draggedItemIndex = null;
        let dragSourceNode = null;

        function handleDragStart(e) {
            const node = e.target.closest('[draggable]');
            dragSourceNode = node;
            draggedItemIndex = Array.from(node.parentNode.children).indexOf(node);
            e.dataTransfer.effectAllowed = 'move';
            // Use a small timeout to allow the drag image to be created before we change the style
            setTimeout(() => { if (dragSourceNode) dragSourceNode.classList.add('opacity-10'); }, 0);
        }

        function handleDragOver(e) {
            e.preventDefault();
            e.dataTransfer.dropEffect = 'move';
            
            const targetNode = e.target.closest('[draggable]');
            if (!targetNode || targetNode === dragSourceNode || !dragSourceNode) return;
            
            const list = dragSourceNode.parentNode;
            const overIndex = Array.from(list.children).indexOf(targetNode);
            draggedItemIndex = Array.from(list.children).indexOf(dragSourceNode);
            
            if (draggedItemIndex === overIndex) return;
            
            // Move item in array in real-time
            const tools = appConfig.tools;
            const movedItem = tools.splice(draggedItemIndex, 1)[0];
            tools.splice(overIndex, 0, movedItem);
            
            // Move DOM node
            const isMovingDown = draggedItemIndex < overIndex;
            if (isMovingDown) {
                list.insertBefore(dragSourceNode, targetNode.nextSibling);
            } else {
                list.insertBefore(dragSourceNode, targetNode);
            }
            
            // Maintain selection
            const selectedToolId = appConfig.tools[editingToolIndex]?.id;
            if (selectedToolId) {
                editingToolIndex = appConfig.tools.findIndex(t => t.id === selectedToolId);
            }
        }

        function handleDragLeave(e) { }

        function handleDragEnd(e) {
            if (dragSourceNode) dragSourceNode.classList.remove('opacity-10');
            dragSourceNode = null;
            draggedItemIndex = null;
            renderToolsList(); // Final cleanup render
        }

        function handleDrop(e) {
            e.preventDefault();
            e.stopPropagation();
            if (dragSourceNode) dragSourceNode.classList.remove('opacity-10');
            dragSourceNode = null;
            draggedItemIndex = null;
            
            renderToolsList(); // Full re-render to ensure classes are correct
            syncToolsOrder();
        }

        async function loadTeamToolVisibility() {
            const status = document.getElementById('team-tool-availability-status');
            try {
                const response = await adminFetch('/api/team/tools');
                if (!response.ok) throw new Error('Could not load Team tool availability.');
                const { tools } = await response.json();
                teamToolVisibility = new Map(tools.map(tool => [tool.id, tool.enabled]));
                status.hidden = true;
            } catch (error) {
                status.textContent = error.message;
                status.hidden = false;
            }
        }

        async function toggleTeamTool(event, index) {
            event.stopPropagation();
            const button = event.currentTarget;
            const toolId = appConfig.tools[index].id;
            const enabled = teamToolVisibility.get(toolId) === false;
            const status = document.getElementById('team-tool-availability-status');
            button.disabled = true;
            status.hidden = true;
            try {
                const response = await adminFetch(`/api/team/tools/${encodeURIComponent(toolId)}`, {
                    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled }),
                });
                if (!response.ok) throw new Error((await response.json()).detail || 'Could not update Team tool availability.');
                teamToolVisibility.set(toolId, enabled);
                if (button.isConnected) {
                    button.textContent = enabled ? 'Team on' : 'Team off';
                    button.setAttribute('aria-pressed', String(enabled));
                } else {
                    renderToolsList();
                }
            } catch (error) {
                status.textContent = error.message;
                status.hidden = false;
            } finally {
                button.disabled = false;
            }
        }

        window.moveTool = async function(index, delta, event) {
            if (event) event.stopPropagation();
            if (!appConfig || !Array.isArray(appConfig.tools)) return;
            const target = index + delta;
            if (target < 0 || target >= appConfig.tools.length) return;
            const selectedToolId = appConfig.tools[editingToolIndex]?.id;
            const [moved] = appConfig.tools.splice(index, 1);
            appConfig.tools.splice(target, 0, moved);
            if (selectedToolId) {
                editingToolIndex = appConfig.tools.findIndex(t => t.id === selectedToolId);
            }
            renderToolsList();
            const targetBtn = document.querySelector(`#admin-tools-list [data-move-tool="${target}-${delta < 0 ? 'up' : 'down'}"]`);
            const fallbackRow = document.querySelector(`#admin-tools-list [data-tool-row="${target}"]`);
            if (targetBtn && !targetBtn.disabled) targetBtn.focus();
            else if (fallbackRow) fallbackRow.focus();
            await syncToolsOrder();
        };

        function renderToolsList() {
            const list = document.getElementById('admin-tools-list');
            list.innerHTML = '';

            if (!appConfig || !appConfig.tools) return;

            appConfig.tools.forEach((tool, index) => {
                const isSelected = index === editingToolIndex;
                const isDragging = index === draggedItemIndex;
                const activeClass = isSelected ? 'bg-orange-600/20 border-orange-600/50 text-orange-200' : 'bg-zinc-800/40 border-zinc-700 text-zinc-300 hover:bg-zinc-800';
                const draggingClass = isDragging ? 'opacity-10 pointer-events-none' : '';
                const teamEnabled = teamToolVisibility?.get(tool.id);

                list.innerHTML += `
                    <div class="p-3 rounded-xl border ${activeClass} transition flex items-center gap-3 group" 
                         draggable="true" 
                         role="button"
                         tabindex="0"
                         data-tool-row="${index}"
                         ondragstart="handleDragStart(event)" 
                         ondragend="handleDragEnd(event)"
                         ondragover="handleDragOver(event)"
                         ondragleave="handleDragLeave(event)"
                         ondrop="handleDrop(event)"
                         onclick="selectTool(${index})"
                         onkeydown="if(event.target===this&&(event.key==='Enter'||event.key===' ')){event.preventDefault();selectTool(${index});}">
                        <div class="cursor-grab active:cursor-grabbing text-zinc-600 group-hover:text-zinc-400 transition-colors">
                            <i data-lucide="grip-vertical" class="w-4 h-4"></i>
                        </div>
                        <div class="flex flex-col flex-1 cursor-pointer">
                            <span class="font-medium text-sm">${escapeHtml(tool.name)}</span>
                            <span class="text-xs opacity-60 font-mono">${escapeHtml(tool.id)}</span>
                        </div>
                        <div class="flex flex-col gap-0.5 shrink-0" onclick="event.stopPropagation()">
                            <button type="button" data-move-tool="${index}-up" aria-label="Move ${escapeHtml(tool.name)} up" ${index === 0 ? 'disabled' : ''} onclick="moveTool(${index}, -1, event)" class="rounded px-1 text-[10px] leading-none text-zinc-400 hover:text-zinc-100 disabled:opacity-25 disabled:cursor-not-allowed">&#9650;</button>
                            <button type="button" data-move-tool="${index}-down" aria-label="Move ${escapeHtml(tool.name)} down" ${index === appConfig.tools.length - 1 ? 'disabled' : ''} onclick="moveTool(${index}, 1, event)" class="rounded px-1 text-[10px] leading-none text-zinc-400 hover:text-zinc-100 disabled:opacity-25 disabled:cursor-not-allowed">&#9660;</button>
                        </div>
                        ${teamEnabled === undefined ? '' : `<button type="button" data-team-tool-index="${index}" aria-label="Available in Team Generate" aria-pressed="${teamEnabled}" class="shrink-0 rounded-lg border border-zinc-700 px-2 py-1 text-xs">${teamEnabled ? 'Team on' : 'Team off'}</button>`}
                        <i data-lucide="terminal" class="w-4 h-4 opacity-30"></i>
                    </div>
                `;
            });
            for (const button of list.querySelectorAll('[data-team-tool-index]')) {
                button.addEventListener('click', event => toggleTeamTool(event, Number(button.dataset.teamToolIndex)));
            }
            lucide.createIcons();
        }

        function updateWorkflowDropdown() {
            const datalist = document.getElementById('tool-workflow-files');
            if (!datalist) return;
            datalist.replaceChildren(...availableWorkflowFiles.map(file => {
                const option = document.createElement('option');
                option.value = file;
                return option;
            }));
        }

        document.getElementById('edit-tool-file').addEventListener('change', async (e) => {
            const filename = e.target.value;
            if (!filename) { parsedNodes = {}; return; }
            try {
                const res = await adminFetch(`/api/admin/workflows/${encodeURIComponent(filename)}`);
                if (res.ok) {
                    const data = await res.json();
                    const datalist = document.getElementById('nodes-list');
                    datalist.replaceChildren();
                    parsedNodes = data;
                    Object.keys(data).forEach(nodeId => {
                        const node = data[nodeId];
                        const option = document.createElement('option');
                        option.value = nodeId;
                        option.textContent = (node.class_type && node._meta && node._meta.title)
                            ? `${nodeId} (${node._meta.title} - ${node.class_type})`
                            : `${nodeId} (${node.class_type})`;
                        datalist.appendChild(option);
                    });
                }
            } catch (e) { }
        });

        async function selectTool(index) {
            if (appConfig.tools[index]?.provider && appConfig.tools[index].provider !== 'comfyui') {
                editingToolIndex = index;
                renderToolsList();
                return window.OrangeMediaAdmin.editTool(index);
            }
            document.getElementById('api-tool-editor')?.classList.add('hidden');
            editingToolIndex = index;
            renderToolsList();
            document.getElementById('tool-editor-empty').classList.add('hidden');
            document.getElementById('tool-editor-form').classList.remove('hidden');
            document.getElementById('tool-editor-form').classList.add('flex');
            document.getElementById('save-status').classList.add('hidden');

            const tool = appConfig.tools[index];
            document.getElementById('edit-tool-id').value = tool.id || '';
            document.getElementById('edit-tool-name').value = tool.name || '';
            document.getElementById('edit-tool-output-type').value = tool.outputType || 'image';
            document.getElementById('edit-tool-file').value = tool.workflowFile || '';

            // Populate tool LLM overrides
            const toolEnhance = tool.promptEnhance || {};
            document.getElementById('edit-tool-llm-enabled').checked = toolEnhance.enabled !== false;
            
            try {
                const tpRes = await adminFetch(`/api/admin/prompts/${encodeURIComponent(tool.id)}`);
                if (tpRes.ok) {
                    const tpData = await tpRes.json();
                    document.getElementById('edit-tool-llm-systemprompt').value = tpData.prompt || '';
                } else {
                    document.getElementById('edit-tool-llm-systemprompt').value = '';
                }
            } catch(e) {
                document.getElementById('edit-tool-llm-systemprompt').value = '';
            }

            const toolProvider = toolEnhance.provider || (appConfig.llm && appConfig.llm.provider) || 'openai';
            populateModelSelect(
                document.getElementById('edit-tool-llm-model'),
                'edit-tool-llm-model-custom-container',
                'edit-tool-llm-model-custom',
                toolProvider,
                toolEnhance.model || '',
                activeFetchedModels
            );

            // Trigger change to load nodes
            if (tool.workflowFile) {
                const ev = new Event('change');
                document.getElementById('edit-tool-file').dispatchEvent(ev);
            }

            renderMappings(tool.nodeMapping || {});
            ToolInputEditor.load(tool, availableWorkflowFiles, appConfig.aspectRatios);
        }

        window.toggleMapping = function (type, prefix = '') {
            const cb = document.getElementById(`${prefix}map-${type}-enable`);
            const isEnabled = cb.checked;
            const container = document.getElementById(`${prefix}map-${type}-container`);
            const nodeInput = document.getElementById(`${prefix}map-${type}-node`);
            const dot = cb.nextElementSibling.nextElementSibling;

            if (isEnabled) {
                container.classList.remove('opacity-50', 'grayscale');
                nodeInput.disabled = false;
                dot.classList.add('translate-x-3');
                dot.classList.replace('bg-white', 'bg-orange-500');
                if (type === 'resolution') {
                    document.getElementById(prefix + 'map-res-wfield').disabled = false;
                    document.getElementById(prefix + 'map-res-hfield').disabled = false;
                    const customArCheckbox = document.getElementById('map-res-custom-ar');
                    if (customArCheckbox) customArCheckbox.disabled = false;
                    Object.keys(appConfig.aspectRatios || {}).forEach(r => {
                        const idSuffix = r.replace(':', '');
                        const arw = document.getElementById(`ar-${idSuffix}-w`);
                        const arh = document.getElementById(`ar-${idSuffix}-h`);
                        if (arw) arw.disabled = false;
                        if (arh) arh.disabled = false;
                    });
                } else {
                    const fieldInput = document.getElementById(`${prefix}map-${type}-field`);
                    if (fieldInput) fieldInput.disabled = false;
                    const seedRand = document.getElementById(prefix + 'map-seed-rand');
                    if (type === 'seed' && seedRand) seedRand.disabled = false;
                }
            } else {
                container.classList.add('opacity-50', 'grayscale');
                nodeInput.disabled = true;
                dot.classList.remove('translate-x-3');
                dot.classList.replace('bg-orange-500', 'bg-white');
                if (type === 'resolution') {
                    document.getElementById(prefix + 'map-res-wfield').disabled = true;
                    document.getElementById(prefix + 'map-res-hfield').disabled = true;
                    const customArCheckbox = document.getElementById('map-res-custom-ar');
                    if (customArCheckbox) customArCheckbox.disabled = true;
                    Object.keys(appConfig.aspectRatios || {}).forEach(r => {
                        const idSuffix = r.replace(':', '');
                        const arw = document.getElementById(`ar-${idSuffix}-w`);
                        const arh = document.getElementById(`ar-${idSuffix}-h`);
                        if (arw) arw.disabled = true;
                        if (arh) arh.disabled = true;
                    });
                } else {
                    const fieldInput = document.getElementById(`${prefix}map-${type}-field`);
                    if (fieldInput) fieldInput.disabled = true;
                    const seedRand = document.getElementById(prefix + 'map-seed-rand');
                    if (type === 'seed' && seedRand) seedRand.disabled = true;
                }
            }

            if (type === 'prompt') {
                const overrides = document.getElementById('tool-llm-overrides-container');
                if (isEnabled) {
                    overrides.classList.remove('hidden');
                } else {
                    overrides.classList.add('hidden');
                }
            }
        };

        window.autoDetectField = function (type, nodeId) {
            if (!parsedNodes || !parsedNodes[nodeId]) return;
            const node = parsedNodes[nodeId];
            const classType = node.class_type;

            if (type === 'seed') {
                const field = document.getElementById('map-seed-field');
                if (field && !field.value) {
                    if (classType === 'RandomNoise' || classType === 'KSampler' || classType === 'KSamplerAdvanced') {
                        field.value = 'seed';
                    } else if (classType === 'PrimitiveNode') {
                        field.value = 'value';
                    }
                }
            } else if (type === 'prompt') {
                const field = document.getElementById('map-prompt-field');
                if (field && !field.value) {
                    if (classType === 'CLIPTextEncode') field.value = 'text';
                    else if (classType === 'PrimitiveNode' || classType === 'StringLiteral') field.value = 'value';
                }
            } else if (type === 'image' || type === 'image2') {
                const field = document.getElementById(`map-${type}-field`);
                if (field && !field.value) {
                    if (classType === 'LoadImage') field.value = 'image';
                }
            } else if (type === 'resolution') {
                const wf = document.getElementById('map-res-wfield');
                const hf = document.getElementById('map-res-hfield');
                if (wf && !wf.value && hf && !hf.value) {
                    if (classType.includes('LatentImage') || classType.includes('EmptyLatent')) {
                        wf.value = 'width';
                        hf.value = 'height';
                    }
                }
            }
        };

        function renderMappings(mappings, context = 'base') {
            const prefix = context === 'alternate' ? 'alt-' : '';
            const container = document.getElementById(context === 'alternate' ? 'alternate-node-mappings' : 'node-mappings-container');
            container.innerHTML = '';

            const mappingOrder = context === 'alternate' ? ['image', 'image2', 'prompt', 'resolution', 'seed', 'duration', 'outputText'] : MAPPING_TYPES;
            mappingOrder.forEach(type => {
                if (type === 'resolution' ? !(mappings.width || mappings.height) : !mappings[type]) return;
                let mapData, isEnabled, fieldUI, extraUI = '';

                if (type === 'resolution') {
                    mapData = {
                        nodeId: (mappings.width && mappings.width.nodeId) || (mappings.height && mappings.height.nodeId) || '',
                        wField: (mappings.width && mappings.width.field) || 'width',
                        hField: (mappings.height && mappings.height.field) || 'height'
                    };
                    isEnabled = !!(mappings.width || mappings.height);

                    fieldUI = `
                        <div class="flex-1">
                            <label class="text-[10px] uppercase text-zinc-500 font-bold tracking-wider">Width Field</label>
                            <input type="text" id="${prefix}map-res-wfield" value="${escapeHtml(mapData.wField)}" class="w-full bg-zinc-900 border border-zinc-700 rounded-lg p-2 text-sm focus:border-orange-500 outline-none text-zinc-300 font-mono" ${!isEnabled ? 'disabled' : ''}>
                        </div>
                        <div class="flex-1">
                            <label class="text-[10px] uppercase text-zinc-500 font-bold tracking-wider">Height Field</label>
                            <input type="text" id="${prefix}map-res-hfield" value="${escapeHtml(mapData.hField)}" class="w-full bg-zinc-900 border border-zinc-700 rounded-lg p-2 text-sm focus:border-orange-500 outline-none text-zinc-300 font-mono" ${!isEnabled ? 'disabled' : ''}>
                        </div>
                    `;

                } else {
                    mapData = mappings[type] || { nodeId: '', field: '' };
                    isEnabled = !!mappings[type];
                    fieldUI = `
                        <div class="flex-1">
                            <label class="text-[10px] uppercase text-zinc-500 font-bold tracking-wider">Field Name</label>
                            <input type="text" id="${prefix}map-${type}-field" value="${escapeHtml(mapData.field || '')}" class="w-full bg-zinc-900 border border-zinc-700 rounded-lg p-2 text-sm focus:border-orange-500 outline-none text-zinc-300 font-mono" placeholder="Input param" ${!isEnabled ? 'disabled' : ''}>
                        </div>
                    `;
                    extraUI = type === 'seed' ? `<label class="flex items-center gap-2 mt-2 text-xs text-zinc-400"><input type="checkbox" id="${prefix}map-seed-rand" ${mapData.generateRandom ? 'checked' : ''} class="rounded bg-zinc-900 border-zinc-700 text-orange-500 focus:ring-orange-500" ${!isEnabled ? 'disabled' : ''}> Generate Random</label>` : '';
                }

                container.innerHTML += `
                    <div class="bg-zinc-800/40 border border-zinc-700/50 p-4 rounded-xl transition-all ${!isEnabled ? 'opacity-50 grayscale' : ''}" id="${prefix}map-${type}-container">
                        <div class="font-medium text-sm text-zinc-200 capitalize mb-3 flex justify-between items-center">
                            <span class="flex items-center gap-2"><i data-lucide="link" class="w-3 h-3 text-orange-500"></i> ${({image:'Source image',image2:'Reference image',duration:'Video length',seed:'Random seed',outputText:'Text output',resolution:'Resolution',prompt:'Prompt'})[type]}</span>
                            <label class="flex items-center cursor-pointer">
                                <div class="relative">
                                    <input type="checkbox" id="${prefix}map-${type}-enable" class="sr-only" ${isEnabled ? 'checked' : ''} onchange="toggleMapping('${type}', '${prefix}')">
                                    <div class="block bg-zinc-700 w-8 h-5 rounded-full"></div>
                                    <div class="dot absolute left-1 top-1 ${isEnabled ? 'bg-orange-500 translate-x-3' : 'bg-white'} w-3 h-3 rounded-full transition transform"></div>
                                </div>
                            </label>
                        </div>
                        <div class="flex gap-3">
                            <div class="flex-1">
                                <label class="text-[10px] uppercase text-zinc-500 font-bold tracking-wider">Node ID</label>
                                <input type="text" id="${prefix}map-${type}-node" value="${escapeHtml(mapData.nodeId || '')}" list="nodes-list"  class="w-full bg-zinc-900 border border-zinc-700 rounded-lg p-2 text-sm focus:border-orange-500 outline-none text-zinc-300 font-mono" placeholder="Node ID" ${!isEnabled ? 'disabled' : ''}>
                            </div>
                            ${fieldUI}
                        </div>
                        ${extraUI}
                    </div>
                `;
            });
            
            const add = document.createElement('select');
            add.className = 'w-full bg-zinc-950 border border-zinc-700 rounded-lg p-3 text-xs text-zinc-300';
            add.setAttribute('aria-label', 'Add an input mapping');
            const placeholder = document.createElement('option'); placeholder.value = ''; placeholder.textContent = 'Add input…'; add.append(placeholder);
            for (const type of MAPPING_TYPES) {
                if (type === 'resolution' ? (mappings.width || mappings.height) : mappings[type]) continue;
                const option = document.createElement('option'); option.value = type;
                option.textContent = ({image: 'Source image', image2: 'Reference image', duration: 'Video length', outputText: 'Text output', seed: 'Random seed', resolution: 'Resolution', prompt: 'Prompt'})[type]; add.append(option);
            }
            add.addEventListener('change', () => {
                if (!add.value) return;
                const next = ToolInputEditor.currentMapping(context);
                if (add.value === 'resolution') { next.width = {nodeId: '', field: 'width'}; next.height = {nodeId: '', field: 'height'}; }
                else next[add.value] = {nodeId: '', field: ({image2:'image',prompt:'text',seed:'noise_seed',duration:'value'})[add.value] || add.value};
                for (const id of ['tool-timing-settings', 'tool-resolution-settings']) { const panel = document.getElementById(id); if (panel) document.getElementById('tool-input-options').append(panel); }
                renderMappings(next, context); ToolInputEditor.refreshMappings(context);
            });
            container.append(add);

            // Show tool overrides container if prompt input is enabled
            if (context === 'alternate') { lucide.createIcons(); return; }
            const promptMap = mappings.prompt;
            const overrides = document.getElementById('tool-llm-overrides-container');
            if (promptMap) {
                overrides.classList.remove('hidden');
            } else {
                overrides.classList.add('hidden');
            }

            lucide.createIcons();
        }



        document.getElementById('delete-tool-btn').addEventListener('click', async () => {
            if (editingToolIndex === -1) return;
            if (confirm('Are you sure you want to remove this tool configuration and permanently delete its workflow file?')) {
                const tool = appConfig.tools[editingToolIndex];
                if (tool.workflowFile) {
                    try {
                        await adminFetch(`/api/admin/workflows/${encodeURIComponent(tool.workflowFile)}`, { method: 'DELETE' });
                    } catch (e) { console.error("Error deleting workflow file", e); }
                }
                // Delete prompt override file
                try {
                    await adminFetch(`/api/admin/prompts/${encodeURIComponent(tool.id)}`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ prompt: "" })
                    });
                } catch(e) { console.error("Error deleting prompt override", e); }
                appConfig.tools.splice(editingToolIndex, 1);
                document.getElementById('tool-editor-empty').classList.remove('hidden');
                document.getElementById('tool-editor-form').classList.add('hidden');
                document.getElementById('tool-editor-form').classList.remove('flex');
                editingToolIndex = -1;
                saveConfigToBackend();
            }
        });

        document.getElementById('save-tool-btn').addEventListener('click', async () => {
            if (editingToolIndex === -1) return;
            const tool = structuredClone(appConfig.tools[editingToolIndex]);
            tool.id = document.getElementById('edit-tool-id').value.trim();
            tool.name = document.getElementById('edit-tool-name').value.trim();
            const outputType = document.getElementById('edit-tool-output-type').value;
            if (outputType && outputType !== 'image') {
                tool.outputType = outputType;
            } else {
                delete tool.outputType; // default is image, no need to store
            }

            tool.nodeMapping = {};
            MAPPING_TYPES.forEach(type => {
                const isEnabled = Boolean(document.getElementById(`map-${type}-enable`)?.checked);
                const nodeVal = document.getElementById(`map-${type}-node`)?.value.trim() || '';

                if (isEnabled && nodeVal) {
                    if (type === 'resolution') {
                        const wField = document.getElementById('map-res-wfield').value.trim() || 'width';
                        const hField = document.getElementById('map-res-hfield').value.trim() || 'height';
                        tool.nodeMapping.width = { nodeId: nodeVal, field: wField };
                        tool.nodeMapping.height = { nodeId: nodeVal, field: hField };

                    } else {
                        const fieldVal = document.getElementById(`map-${type}-field`).value.trim();
                        if (fieldVal) {
                            tool.nodeMapping[type] = { nodeId: nodeVal, field: fieldVal };
                            if (type === 'seed') {
                                tool.nodeMapping[type].generateRandom = document.getElementById('map-seed-rand').checked;
                            }
                        }
                    }
                }
            });

            try { ToolInputEditor.apply(tool); }
            catch (error) { alert(error.message); return; }

            // Save tool LLM overrides (only if prompt is mapped)
            const promptEnabled = Boolean(tool.nodeMapping.prompt);
            let systemPromptOverride = '';
            if (promptEnabled) {
                const modelSelectVal = document.getElementById('edit-tool-llm-model').value;
                const modelOverride = modelSelectVal === '__custom__'
                    ? document.getElementById('edit-tool-llm-model-custom').value.trim()
                    : modelSelectVal;
                systemPromptOverride = document.getElementById('edit-tool-llm-systemprompt').value.trim();
                
                tool.promptEnhance = {
                    enabled: document.getElementById('edit-tool-llm-enabled').checked
                };
                if (modelOverride) {
                    tool.promptEnhance.model = modelOverride;
                } else {
                    delete tool.promptEnhance.model;
                }
            } else {
                delete tool.promptEnhance;
            }

            appConfig.tools[editingToolIndex] = tool;

            // Save the prompt text file first
            try {
                await adminFetch(`/api/admin/prompts/${encodeURIComponent(tool.id)}`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ prompt: systemPromptOverride })
                });
            } catch(e) {
                console.error("Failed to save tool-specific prompt override", e);
            }

            saveConfigToBackend();
        });

        function renderComfyServers() {
            const container = document.getElementById('comfy-servers-container');
            container.replaceChildren();
            
            if (!appConfig.comfyServers) appConfig.comfyServers = [];
            
            appConfig.comfyServers.forEach((server, i) => {
                const el = document.createElement('div');
                el.className = "flex items-center gap-2";

                const urlWrap = document.createElement('div');
                urlWrap.className = "flex-1";
                const urlLabel = document.createElement('label');
                urlLabel.className = "text-[10px] text-zinc-500 font-bold uppercase block mb-1";
                urlLabel.textContent = "URL";
                const urlInput = document.createElement('input');
                urlInput.type = "text";
                urlInput.className = "w-full bg-zinc-950 border border-zinc-800 rounded p-2 text-xs focus:border-orange-500 outline-none text-zinc-300 font-mono";
                urlInput.value = server.url || '';
                urlInput.addEventListener('change', () => { appConfig.comfyServers[i].url = urlInput.value; });
                urlWrap.append(urlLabel, urlInput);

                const priWrap = document.createElement('div');
                priWrap.className = "w-20";
                const priLabel = document.createElement('label');
                priLabel.className = "text-[10px] text-zinc-500 font-bold uppercase block mb-1";
                priLabel.textContent = "Priority";
                const priInput = document.createElement('input');
                priInput.type = "number";
                priInput.className = "w-full bg-zinc-950 border border-zinc-800 rounded p-2 text-xs focus:border-orange-500 outline-none text-zinc-300 font-mono text-center";
                priInput.value = String(server.priority || 1);
                priInput.addEventListener('change', () => { appConfig.comfyServers[i].priority = parseInt(priInput.value, 10) || 1; });
                priWrap.append(priLabel, priInput);

                const removeBtn = document.createElement('button');
                removeBtn.type = "button";
                removeBtn.setAttribute('aria-label', `Remove ComfyUI server ${i + 1}`);
                removeBtn.className = "mt-4 text-zinc-500 hover:text-red-400 p-2 rounded hover:bg-red-950/30 transition";
                removeBtn.innerHTML = '<i data-lucide="trash-2" class="w-4 h-4"></i>';
                removeBtn.addEventListener('click', () => {
                    appConfig.comfyServers.splice(i, 1);
                    renderComfyServers();
                });

                el.append(urlWrap, priWrap, removeBtn);
                container.appendChild(el);
            });
            lucide.createIcons();
        }

        document.getElementById('add-server-btn').addEventListener('click', () => {
            if (!appConfig.comfyServers) appConfig.comfyServers = [];
            // Assign next priority
            let maxP = 0;
            appConfig.comfyServers.forEach(s => { if (s.priority > maxP) maxP = s.priority; });
            appConfig.comfyServers.push({ url: 'http://127.0.0.1:8188', priority: maxP + 1 });
            renderComfyServers();
        });

        function ensureSystemFieldVisible(field) {
            if (!field || field.checkValidity()) return true;
            const systemPanel = document.getElementById('settings-panel-system');
            if (systemPanel && systemPanel.hidden) {
                document.getElementById('settings-tab-system')?.click();
            }
            return field.reportValidity();
        }

        document.getElementById('save-settings-btn').addEventListener('click', async () => {
            if (!appConfig) return;
            if (listenerSettings && !ensureSystemFieldVisible(listenerPort)) return;
            const createOwner = needsTeamOwner();
            if (createOwner && (!ensureSystemFieldVisible(teamOwnerHandle) || !ensureSystemFieldVisible(teamOwnerPassword) || !ensureSystemFieldVisible(teamOwnerConfirm))) return;
            if (createOwner && teamOwnerPassword.value !== teamOwnerConfirm.value) {
                teamOwnerConfirm.setCustomValidity('The passwords do not match.');
                ensureSystemFieldVisible(teamOwnerConfirm);
                return;
            }

            appConfig.scrubMetadata = document.getElementById("setting-scrub-metadata").checked;
            appConfig.adminKey = document.getElementById('setting-admin-key').value.trim();
            appConfig.targetMegapixels = document.getElementById('setting-target-mp').value;

            // Save global LLM settings
            const providerVal = document.getElementById('setting-llm-provider').value;
            const modelSelectVal = document.getElementById('setting-llm-model').value;
            const selectedModelVal = modelSelectVal === '__custom__'
                ? document.getElementById('setting-llm-model-custom').value.trim()
                : modelSelectVal;
            const modelVal = providerVal === 'managed' ? 'gemma-4-e2b' : selectedModelVal;

            const globalSystemPromptVal = document.getElementById('setting-llm-systemprompt').value.trim();
            appConfig.llm = {
                enabled: document.getElementById('setting-llm-enabled').checked,
                provider: providerVal,
                model: modelVal,
                baseUrl: providerVal !== 'openai-compatible' ? '' : document.getElementById('setting-llm-baseurl').value.trim(),
                apiKey: providerVal !== 'openai-compatible' ? '' : document.getElementById('setting-llm-apikey').value.trim(),
                allowShared: Boolean(document.getElementById('setting-llm-allow-shared')?.checked)
            };

            appConfig.aspectRatios = {};
            [1, 2, 3].forEach(slot => {
                let name = document.getElementById(`setting-ar-slot-${slot}-name`).value;
                const h = parseInt(document.getElementById(`setting-ar-slot-${slot}-h`).value);
                const w = parseInt(document.getElementById(`setting-ar-slot-${slot}-w`).value);
                
                if (name === 'custom') {
                    name = `${w}:${h}`; // Fallback name for custom
                }
                
                if (!isNaN(w) && !isNaN(h)) {
                    appConfig.aspectRatios[name] = { width: w, height: h };
                }
            });

            // Modify Image Tool setting
            const modifyEnabled = document.getElementById('setting-modify-enabled').checked;
            const modifyToolVal = document.getElementById('setting-modify-tool').value;
            if (modifyEnabled && modifyToolVal) {
                appConfig.modifyTool = modifyToolVal;
            } else {
                delete appConfig.modifyTool;
            }

            const settings = { ...appConfig };
            if (listenerHasEdits() || createOwner) {
                settings.listenerSettings = { mode: listenerMode.value, port: listenerPort.valueAsNumber };
                if (listenerSupportsLanHttp()) settings.listenerSettings.allow_lan_http = listenerLanHttp.checked;
            }
            if (createOwner) {
                settings.teamOwner = { handle: teamOwnerHandle.value.trim(), password: teamOwnerPassword.value };
            }
            const originalText = saveSettingsButton.innerHTML;
            saveSettingsButton.disabled = true;
            saveSettingsButton.innerHTML = '<i data-lucide="loader-2" class="w-4 h-4 animate-spin"></i> Saving...';

            try {
                // Save global system prompt first
                const promptRes = await adminFetch('/api/admin/prompts/global', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ prompt: globalSystemPromptVal })
                });
                if (!promptRes.ok) {
                    throw new Error('Failed to save global system prompt.');
                }

                const endpoint = createOwner ? '/api/admin/system/team-setup' : '/api/admin/config';
                const res = await adminFetch(endpoint, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(settings)
                });
                const result = await res.json();
                if (res.ok) {
                    if (!orangeTeamMode) {
                        currentKey = appConfig.adminKey;
                        localStorage.setItem('orange_admin_key', currentKey);
                    }
                    if (settings.listenerSettings?.allow_lan_http !== undefined
                        && result.listenerSettings?.pending.allow_lan_http !== settings.listenerSettings.allow_lan_http) {
                        throw new Error('LAN HTTP was not saved. Restart Orange to load LAN HTTP support.');
                    }
                    if (createOwner && result.listenerSettings?.team_owner_exists !== true) {
                        throw new Error('Team owner setup needs the updated Orange server. Restart Orange and try again.');
                    }
                    if (result.listenerSettings) showListenerSettings(result.listenerSettings);
                    if (createOwner) listenerStatus.textContent = `Team owner created. ${listenerStatus.textContent}`;
                    const st = document.getElementById('settings-save-status');
                    st.classList.remove('hidden');
                    setTimeout(() => st.classList.add('hidden'), 3000);
                } else {
                    throw new Error(result.detail || 'Error saving settings.');
                }
            } catch (e) {
                alert('Save failed: ' + e.message);
            }

            saveSettingsButton.innerHTML = originalText;
            saveSettingsButton.disabled = false;
            lucide.createIcons();
        });

        async function syncToolsOrder() {
            try {
                const res = await adminFetch('/api/admin/config', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(appConfig)
                });

                if (res.ok) {
                    const st = document.getElementById('order-save-status');
                    if (st) {
                        st.classList.remove('hidden');
                        setTimeout(() => st.classList.add('hidden'), 3000);
                    }
                } else {
                    console.error('Error syncing tool order.');
                }
            } catch (e) {
                console.error('Failed to sync tool order.', e);
            }
        }

        let savingToolConfig = false;
        async function saveConfigToBackend() {
            if (savingToolConfig) return;
            const saveBtn = document.getElementById('save-tool-btn');
            const originalText = saveBtn.innerHTML;
            savingToolConfig = true;
            saveBtn.disabled = true;
            saveBtn.innerHTML = '<i data-lucide="loader-2" class="w-4 h-4 animate-spin"></i> Saving...';
            try {
                const res = await adminFetch('/api/admin/config', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(appConfig)
                });

                if (res.ok) {
                    renderToolsList();
                    const st = document.getElementById('save-status');
                    st.classList.remove('hidden');
                    setTimeout(() => st.classList.add('hidden'), 3000);
                } else {
                    alert('Error saving config.');
                }
            } catch (e) {
                alert('Save failed.');
            } finally {
                savingToolConfig = false;
                saveBtn.disabled = false;
                saveBtn.innerHTML = originalText;
                lucide.createIcons();
            }
        }

        // File Upload
        const uploadBtn = document.getElementById('upload-workflow-btn');
        const uploadInput = document.getElementById('workflow-upload-input');

        uploadBtn.addEventListener('click', () => {
            uploadInput.click();
        });

        uploadBtn.addEventListener('dragover', (e) => {
            e.preventDefault();
            uploadBtn.classList.add('border-orange-500');
        });

        uploadBtn.addEventListener('dragleave', (e) => {
            e.preventDefault();
            uploadBtn.classList.remove('border-orange-500');
        });

        uploadBtn.addEventListener('drop', (e) => {
            e.preventDefault();
            uploadBtn.classList.remove('border-orange-500');
            if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
                uploadInput.files = e.dataTransfer.files;
                uploadInput.dispatchEvent(new Event('change'));
            }
        });

        document.getElementById('workflow-upload-input').addEventListener('change', async (e) => {
            const file = e.target.files[0];
            if (!file || !file.name.endsWith('.json')) return;

            const formData = new FormData();
            formData.append('file', file);

            const btn = document.getElementById('upload-workflow-btn');
            const origHTML = btn.innerHTML;
            btn.innerHTML = '<i data-lucide="loader-2" class="w-4 h-4 animate-spin"></i> Uploading...';

            try {
                const res = await adminFetch('/api/admin/workflows/upload', {
                    method: 'POST',
                    body: formData
                });
                const data = await res.json();
                if (res.ok) {
                    if (!availableWorkflowFiles.includes(data.filename)) {
                        availableWorkflowFiles.push(data.filename);
                        updateWorkflowDropdown();
                    }

                    if (!appConfig) appConfig = { tools: [] };
                    if (!appConfig.tools) appConfig.tools = [];

                    let autoMapping = {};
                    try {
                        const text = await file.text();
                        const parsedNodes = JSON.parse(text);
                        if (parsedNodes) {
                            for (const [nodeId, node] of Object.entries(parsedNodes)) {
                                if (node.class_type === 'CLIPTextEncode' && !autoMapping.prompt) {
                                    autoMapping.prompt = { nodeId, field: 'text' };
                                } else if (node.class_type === 'LoadImage' && !autoMapping.image) {
                                    autoMapping.image = { nodeId, field: 'image' };
                                } else if (node.class_type === 'EmptyLatentImage' || node.class_type === 'EmptySD3LatentImage') {
                                    if (!autoMapping.width) autoMapping.width = { nodeId, field: 'width' };
                                    if (!autoMapping.height) autoMapping.height = { nodeId, field: 'height' };
                                } else if (node.class_type === 'KSampler' && !autoMapping.seed) {
                                    autoMapping.seed = { nodeId, field: 'seed', generateRandom: true };
                                } else if (node.class_type === 'KSamplerAdvanced' && !autoMapping.seed) {
                                    autoMapping.seed = { nodeId, field: 'noise_seed', generateRandom: true };
                                }
                            }
                        }
                    } catch (e) {
                        console.error("Failed to parse node mappings automatically", e);
                    }

                    const defaultName = data.filename.replace('.json', '');
                    const defaultId = defaultName.toLowerCase().replace(/[^a-z0-9]/g, '-');
                    appConfig.tools.push({ id: defaultId, name: defaultName, workflowFile: data.filename, nodeMapping: autoMapping });

                    selectTool(appConfig.tools.length - 1);
                    alert("Uploaded successfully! New tool auto-generated.");
                } else {
                    alert("Upload failed: " + data.detail);
                }
            } catch (err) {
                alert("Upload failed.");
            } finally {
                btn.innerHTML = origHTML;
                lucide.createIcons();
                e.target.value = ''; // reset
            }
        });

        // System Management
        document.getElementById('check-update-btn').addEventListener('click', async () => {
            const btn = document.getElementById('check-update-btn');
            const statusText = document.getElementById('update-status-text');
            const applyBtn = document.getElementById('apply-update-btn');
            
            btn.disabled = true;
            statusText.innerText = "Checking...";
            btn.innerHTML = '<i data-lucide="loader-2" class="w-4 h-4 animate-spin"></i> Checking...';
            lucide.createIcons();

            try {
                const res = await adminFetch('/api/admin/system/check-updates');
                const data = await res.json();
                
                if (res.ok) {
                    if (data.update_available) {
                        statusText.innerText = `New version available: ${data.remote_version}`;
                        statusText.classList.replace('text-zinc-500', 'text-emerald-500');
                        applyBtn.classList.remove('hidden');
                    } else {
                        statusText.innerText = `Up to date (${data.current_version})`;
                        statusText.classList.replace('text-emerald-500', 'text-zinc-500');
                        applyBtn.classList.add('hidden');
                    }
                } else {
                    statusText.innerText = "Check failed.";
                }
            } catch (e) {
                statusText.innerText = "Error checking updates.";
            } finally {
                btn.disabled = false;
                btn.innerHTML = '<i data-lucide="refresh-cw" class="w-4 h-4"></i> Check for Updates';
                lucide.createIcons();
            }
        });

        document.getElementById('apply-update-btn').addEventListener('click', async () => {
            if (!confirm("Are you sure you want to install the update? The server will need a restart after.")) return;
            
            const btn = document.getElementById('apply-update-btn');
            const statusText = document.getElementById('update-status-text');
            
            btn.disabled = true;
            btn.innerHTML = '<i data-lucide="loader-2" class="w-4 h-4 animate-spin"></i> Installing...';
            lucide.createIcons();

            try {
                const res = await adminFetch('/api/admin/system/update', { method: 'POST' });
                const data = await res.json();
                if (res.ok) {
                    statusText.innerText = "Update successful! Restart recommended.";
                    btn.classList.add('hidden');
                } else {
                    alert("Update failed: " + data.detail);
                }
            } catch (e) {
                alert("Update failed.");
            } finally {
                btn.disabled = false;
                btn.innerHTML = '<i data-lucide="sparkles" class="w-4 h-4"></i> Install Update';
                lucide.createIcons();
            }
        });

        const listenerMode = document.getElementById('listener-mode');
        const listenerPort = document.getElementById('listener-port');
        const listenerModeHelp = document.getElementById('listener-mode-help');
        const listenerLanHttpRow = document.getElementById('listener-lan-http-row');
        const listenerLanHttp = document.getElementById('listener-lan-http');
        const listenerLanHttpLabel = document.getElementById('listener-lan-http-label');
        const listenerLanHttpHelp = document.getElementById('listener-lan-http-help');
        const teamOwnerSetup = document.getElementById('team-owner-setup');
        const teamOwnerHandle = document.getElementById('team-owner-handle');
        const teamOwnerPassword = document.getElementById('team-owner-password');
        const teamOwnerConfirm = document.getElementById('team-owner-confirm');
        const teamEnterpriseStatus = document.getElementById('team-enterprise-status');
        const teamEnterpriseBadge = document.getElementById('team-enterprise-badge');
        const teamEnterpriseDetails = document.getElementById('team-enterprise-details');
        const teamEnterpriseIssues = document.getElementById('team-enterprise-issues');
        const saveSettingsButton = document.getElementById('save-settings-btn');
        const listenerStatus = document.getElementById('listener-status');
        const restartButton = document.getElementById('restart-server-btn');
        const modeLabels = { local: 'Local', 'open-lan': 'Open LAN', team: 'Team' };
        let listenerSettings;

        async function listenerRequest(path, options) {
            const response = await adminFetch(`/api/admin/system/${path}`, options);
            const result = await response.json();
            if (!response.ok) throw new Error(result.detail || 'Orange could not complete the request.');
            return result;
        }

        function showListenerSettings(settings) {
            listenerSettings = settings;
            const { active, pending, managed } = settings;
            listenerMode.value = pending.mode;
            listenerPort.value = pending.port;
            listenerLanHttp.checked = pending.allow_lan_http === true;
            listenerMode.disabled = false;
            listenerPort.disabled = false;
            updateLanHttpInput();
            updateTeamOwnerSetup();
            renderEnterpriseStatus();
            restartButton.disabled = !managed || settings.needs_launcher_relaunch;
            const current = `Running in ${modeLabels[active.mode]} mode on port ${active.port}.${active.allow_lan_http ? ' LAN HTTP is enabled.' : ''}`;
            const changed = active.mode !== pending.mode || active.port !== pending.port || active.allow_lan_http !== pending.allow_lan_http;
            const next = settings.needs_launcher_relaunch
                ? 'Stop and relaunch Orange to apply Team mode with LAN HTTP.'
                : managed ? 'Restart Server to apply.' : 'Restart using the Orange launcher to apply.';
            const messages = [current];
            if (changed || !managed) messages.push(next);
            if (!listenerSupportsLanHttp()) {
                messages.push(managed ? 'Restart Server to load LAN HTTP support.' : 'Restart Orange to load LAN HTTP support.');
            }
            listenerStatus.textContent = messages.join(' ');
        }

        async function loadListenerSettings() {
            try {
                showListenerSettings(await listenerRequest('listener'));
            } catch (error) {
                listenerStatus.textContent = error.message;
            }
        }

        function listenerHasEdits() {
            return listenerSettings && (listenerMode.value !== listenerSettings.pending.mode
                || listenerPort.valueAsNumber !== listenerSettings.pending.port
                || (listenerSupportsLanHttp() && listenerLanHttp.checked !== listenerSettings.pending.allow_lan_http));
        }

        function listenerSupportsLanHttp() {
            return typeof listenerSettings?.pending.allow_lan_http === 'boolean';
        }

        function updateLanHttpInput() {
            const mode = listenerMode.value;
            const modeHelp = {
                local: 'Only this computer can open Orange (binds to 127.0.0.1).',
                'open-lan': 'Anyone on your private network can use Generate over HTTP without signing in. Admin stays host-only unless allowed below or served over HTTPS.',
                team: 'Requires signed-in accounts with roles, tool policies, and budgets. Binds to 127.0.0.1 by default for an HTTPS reverse proxy.',
            };
            listenerModeHelp.textContent = modeHelp[mode] || '';
            const showLanHttp = mode === 'open-lan' || mode === 'team';
            listenerLanHttpRow.classList.toggle('hidden', !showLanHttp);
            listenerLanHttp.disabled = !showLanHttp || !listenerSupportsLanHttp();
            if (mode === 'local') {
                listenerLanHttp.checked = false;
                return;
            }
            if (mode === 'open-lan') {
                listenerLanHttpLabel.textContent = 'Allow remote Admin over LAN HTTP';
                listenerLanHttpHelp.textContent = 'Generate is already shared on your private LAN. Turn this on only to open Admin from other LAN devices without HTTPS (sends the Admin Key unencrypted).';
            } else {
                listenerLanHttpLabel.textContent = 'Allow direct LAN HTTP (without HTTPS proxy)';
                listenerLanHttpHelp.textContent = 'Binds Orange to your private LAN so teammates can sign in over plain HTTP. Passwords and session cookies travel unencrypted; organization sign-in (OIDC) still requires HTTPS.';
            }
        }

        function renderEnterpriseStatus() {
            const enterprise = listenerSettings?.enterprise;
            const visible = listenerMode.value === 'team' && Boolean(enterprise);
            teamEnterpriseStatus.classList.toggle('hidden', !visible);
            if (!visible) return;
            const issues = Array.isArray(enterprise.issues) ? enterprise.issues : [];
            let badgeText = 'Not configured';
            let badgeStyle = 'border-zinc-700 bg-zinc-900 text-zinc-300';
            if (issues.length) {
                badgeText = 'Needs attention';
                badgeStyle = 'border-amber-700/60 bg-amber-950/50 text-amber-300';
            } else if (enterprise.oidc_active) {
                badgeText = 'OIDC active';
                badgeStyle = 'border-emerald-700/60 bg-emerald-950/50 text-emerald-300';
            } else if (enterprise.oidc_configured) {
                badgeText = 'OIDC configured (open via HTTPS)';
                badgeStyle = 'border-sky-700/60 bg-sky-950/50 text-sky-300';
            }
            teamEnterpriseBadge.className = `rounded-full border px-2.5 py-0.5 text-xs font-medium ${badgeStyle}`;
            teamEnterpriseBadge.textContent = badgeText;

            const rows = [
                ['HTTPS origin', enterprise.https_origin || 'Not set'],
                ['Trusted proxies', enterprise.proxy_ips_configured ? 'Configured' : 'Not set'],
                ['OIDC issuer', enterprise.oidc_issuer || 'Not set'],
                ['OIDC client ID', enterprise.oidc_client_id || 'Not set'],
                ['OIDC client secret', enterprise.oidc_client_secret_set ? 'Configured' : 'Not set'],
                ['Callback URI', enterprise.oidc_redirect_uri || '/api/team/oidc/callback'],
            ];
            if (enterprise.oidc_configured || enterprise.oidc_token_auth_method !== 'auto') {
                rows.push(['Token auth', enterprise.oidc_token_auth_method]);
            }
            teamEnterpriseDetails.replaceChildren(...rows.flatMap(([term, value]) => {
                const dt = document.createElement('dt');
                dt.className = 'text-zinc-400';
                dt.textContent = term;
                const dd = document.createElement('dd');
                dd.className = 'font-mono text-zinc-200 break-all';
                dd.textContent = value;
                return [dt, dd];
            }));
            teamEnterpriseIssues.classList.toggle('hidden', !issues.length);
            teamEnterpriseIssues.replaceChildren(...issues.map(issue => {
                const item = document.createElement('li');
                item.textContent = issue;
                return item;
            }));
        }

        function needsTeamOwner() {
            return listenerMode.value === 'team' && listenerSettings?.team_owner_exists === false;
        }

        function updateTeamOwnerSetup() {
            const visible = needsTeamOwner();
            teamOwnerSetup.classList.toggle('hidden', !visible);
            if (!visible) {
                teamOwnerPassword.value = '';
                teamOwnerConfirm.value = '';
                teamOwnerConfirm.setCustomValidity('');
            }
        }

        listenerMode.addEventListener('change', () => {
            updateLanHttpInput();
            updateTeamOwnerSetup();
            renderEnterpriseStatus();
        });
        for (const input of [teamOwnerPassword, teamOwnerConfirm]) {
            input.addEventListener('input', () => teamOwnerConfirm.setCustomValidity(''));
        }

        restartButton.addEventListener('click', async () => {
            if (saveSettingsButton.disabled) return;
            if (listenerHasEdits()) {
                listenerStatus.textContent = 'Click Save Settings before restarting.';
                return;
            }
            const opensLan = listenerSettings?.pending.mode === 'open-lan' && listenerSettings.active.mode !== 'open-lan';
            const enablesLanHttp = listenerSettings?.pending.allow_lan_http && !listenerSettings.active.allow_lan_http;
            const confirmation = ['Restart Orange? This will temporarily disconnect everyone using it.'];
            if (opensLan) confirmation.push('Open LAN lets devices on your private network use Generate without signing in.');
            if (enablesLanHttp) confirmation.push('With LAN HTTP enabled, passwords and sessions can be read by anyone who can monitor network traffic.');
            if (enablesLanHttp && listenerSettings.pending.mode === 'open-lan' && appConfig?.adminKey === 'orangeadmin') {
                confirmation.push('Anyone who knows the factory Admin Key can sign in to Admin from the LAN.');
            }
            if (!confirm(confirmation.join('\n\n'))) return;
            restartButton.disabled = true;
            saveSettingsButton.disabled = true;
            const status = document.getElementById('listener-reconnect');
            status.classList.remove('hidden');
            status.textContent = 'Requesting restart…';
            try {
                const { pending } = await listenerRequest('restart', { method: 'POST' });
                const loopback = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
                const currentPort = Number(location.port || (location.protocol === 'https:' ? 443 : 80));
                const direct = location.protocol === 'http:' && currentPort === listenerSettings?.active.port;
                status.textContent = `Orange is restarting in ${modeLabels[pending.mode]} mode on port ${pending.port}. `;
                if (!loopback && (pending.mode === 'local' || (direct && !pending.allow_lan_http))) {
                    status.append(`On the Orange host, open http://localhost:${pending.port}/ when the launcher is ready.`);
                } else if (direct) {
                    const next = new URL('/admin', location.href);
                    next.port = pending.port;
                    const link = document.createElement('a');
                    link.href = next.href;
                    link.className = 'underline';
                    link.textContent = 'Open Orange after restart';
                    status.append(link);
                } else if (opensLan) {
                    status.append(`Open Generate using the Orange host's LAN address on port ${pending.port}.`);
                } else {
                    status.append('Update your reverse proxy upstream if the port changed, then reopen Orange.');
                }
                setTimeout(() => { restartButton.disabled = false; saveSettingsButton.disabled = false; }, 8000);
            } catch (error) {
                status.textContent = error.message;
                restartButton.disabled = false;
                saveSettingsButton.disabled = false;
            }
        });
