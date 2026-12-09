(() => {
    const byId = id => document.getElementById(id);
    const sessionNotice = byId('team-error');
    const { createViewer, checkOutput, mediaIcon, revokeImages } = window.OrangeTeamHistory;
    const openJob = createViewer(byId('team-result'), api,
        () => Promise.all([loadHistory(), loadSpend(), loadDirectory()]));
    const adminWorkspace = byId('admin-team-container');
    const params = new URLSearchParams(location.search);
    const teamUrl = adminWorkspace ? '/admin?view=team' : '/team';
    const currentProfileId = () => new URLSearchParams(location.search).get('user');
    const oidcResult = params.get('oidc');
    let oidcLinked = false;
    const oidcInvite = token => token?.startsWith('oidc.') || token?.startsWith('oidc-account.');
    const profileUrl = id => `${teamUrl}${adminWorkspace ? '&' : '?'}user=${encodeURIComponent(id)}`;
    const monthFormat = new Intl.DateTimeFormat(undefined, { month: 'long', year: 'numeric', timeZone: 'UTC' });
    const addedFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' });
    const providerNames = { comfyui: 'ComfyUI', openai: 'OpenAI', openrouter: 'OpenRouter', xai: 'xAI', fal: 'fal.ai' };
    const linkDialog = byId('team-link-dialog');
    let inviteToken;
    let account;
    let profile;
    const directory = { accounts: [], total: 0, page: 1, sort: 'user', descending: false, request: 0, pending: false };
    const selected = new Set();
    let directoryTimer;
    let groups = [];
    let groupTools = [];
    let editingGroup = null;
    let signOutAfterLink = false;
    const activity = { period: 'all', page: 1, query: '', request: 0 };
    const generationHistory = { jobs: [], available: new Map(), page: 1, total: 0, pageSize: 24, pending: false, canDelete: false, tools: new Map(), people: [], message: '',
        view: localStorage.getItem('orange_team_history_view') === 'list' ? 'list' : 'grid' };
    let activePersonIndex = -1;

    byId('team-profile-back').href = `${teamUrl}#team-management`;

    window.addEventListener('orange:personalization-applied', ({ detail }) => {
        if (adminWorkspace) return;
        const appName = detail.config.branding.appName || 'Orange';
        const signIn = detail.config.signIn || {};
        byId('team-brand-name').textContent = `${appName} Team`;
        byId('team-login-title').textContent = signIn.title || `Sign in to ${appName}`;
        byId('team-login-message').textContent = signIn.message || '';
        byId('team-login-message').hidden = !signIn.message;
        byId('team-login-submit').textContent = signIn.buttonText || 'Sign in';
        byId('team-auth-lock').hidden = signIn.mark === 'logo' || signIn.mark === 'none';
        const logo = byId('team-auth-logo');
        logo.hidden = signIn.mark !== 'logo';
        if (!logo.hidden) logo.src = document.querySelector('.team-brand img').src;
        document.title = `${appName} Team`;
    });

    function element(tag, text) {
        const node = document.createElement(tag);
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function notice(message = '', target = sessionNotice) {
        target.textContent = message;
        target.hidden = !message;
    }

    function leaveTeam() {
        location.replace('/team');
    }

    async function api(path, method = 'GET', body, { signal } = {}) {
        const options = { method, signal };
        if (body !== undefined) {
            options.headers = { 'Content-Type': 'application/json' };
            options.body = JSON.stringify(body);
        }
        const response = await fetch(path, options);
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            if (response.status === 401 && account) leaveTeam();
            throw new Error(typeof data.detail === 'string' ? data.detail : 'Check the form and try again.');
        }
        return data;
    }

    function bindForm(form, handler) {
        const alert = form.closest('dialog, #team-profile-settings')?.querySelector('[role="alert"]') || sessionNotice;
        form.addEventListener('submit', async event => {
            event.preventDefault();
            const button = event.submitter || form.querySelector('button[type="submit"]');
            const values = Object.fromEntries(new FormData(form));
            button.disabled = true;
            notice('', alert);
            try {
                await handler(values);
            } catch (error) {
                notice(error.message, alert);
            } finally {
                button.disabled = false;
            }
        });
    }

    function action(text, handler) {
        const button = element('button', text);
        button.type = 'button';
        bindAction(button, handler);
        return button;
    }

    function bindAction(button, handler) {
        const alert = button.closest('dialog, #team-profile-settings')?.querySelector('[role="alert"]') || sessionNotice;
        button.addEventListener('click', async () => {
            button.disabled = true;
            notice('', alert);
            try {
                await handler();
            } catch (error) {
                notice(error.message, alert);
            } finally {
                button.disabled = false;
            }
        });
    }

    function appendCell(row, ...children) {
        const cell = element('td');
        cell.append(...children);
        row.append(cell);
        return cell;
    }

    function emptyTable(tbody, columns, text) {
        const row = tbody.insertRow();
        const cell = appendCell(row, text);
        cell.colSpan = columns;
    }

    function amountText(micros) {
        return new Intl.NumberFormat(undefined, { style: 'currency', currency: 'USD', maximumFractionDigits: 6 }).format(micros / 1e6);
    }

    function inputAmount(micros) {
        return micros == null ? '' : String(micros / 1e6);
    }

    function dateText(seconds) {
        return new Date(seconds * 1000).toLocaleString();
    }

    function monthText(month) {
        return `${monthFormat.format(new Date(`${month}-01T00:00:00Z`))} · UTC`;
    }

    function addedDate(seconds) {
        if (seconds == null) return element('span', 'Unknown');
        const date = new Date(seconds * 1000);
        const time = element('time', addedFormat.format(date));
        time.dateTime = date.toISOString();
        return time;
    }

    function label(value) {
        const text = (value || 'unknown').replaceAll('_', ' ');
        return text[0].toUpperCase() + text.slice(1);
    }

    function statusMetrics(target, summary) {
        const fields = {
            'Remaining': amountText(summary.remaining_micros),
            'Monthly limit': amountText(summary.limit_micros),
            'Provider-reported': amountText(summary.reported_micros),
            'Estimated charges': amountText(summary.estimated_micros),
            'Pending reservations': amountText(summary.reserved_micros),
            'Blocked submissions': String(summary.blocked),
        };
        target.replaceChildren(...Object.entries(fields).map(([title, value]) => {
            const item = element('div');
            item.append(element('dt', title), element('dd', value));
            return item;
        }));
    }

    function inlineForm() {
        const form = element('form');
        form.className = 'team-inline';
        return form;
    }

    function limitForm(endpoint, accessibleLabel, micros, placeholder) {
        const form = inlineForm();
        const input = element('input');
        input.name = 'usd';
        input.inputMode = 'decimal';
        input.value = inputAmount(micros);
        input.placeholder = placeholder;
        input.maxLength = 32;
        input.setAttribute('aria-label', accessibleLabel);
        const button = element('button', 'Save');
        button.type = 'submit';
        form.append(input, button);
        bindForm(form, async ({ usd }) => {
            await api(endpoint, 'PUT', { usd: usd.trim() || null });
            await loadSpend();
        });
        return form;
    }

    function showInvitation(data, title) {
        const link = new URL('/team', location.origin);
        link.hash = new URLSearchParams({ invite: data.token }).toString();
        const input = byId('team-invitation-link');
        input.value = link.href;
        byId('team-link-title').textContent = title;
        byId('team-invitation-expires').textContent = `Expires ${dateText(data.expires)}.`;
        byId('team-copy').textContent = 'Copy link';
        notice('', linkDialog.querySelector('[role="alert"]'));
        linkDialog.showModal();
        input.focus();
        input.select();
    }

    async function changeMember(payload, message) {
        const member = profile.user;
        byId('team-profile-feedback').textContent = '';
        if (payload.role === member.role) return;
        const result = await api(`/api/team/users/${encodeURIComponent(member.id)}`, 'PATCH', payload);
        const signOut = member.id === account?.id && (payload.reset || payload.enabled === false || payload.role);
        if (result.invitation) {
            signOutAfterLink = Boolean(signOut);
            const title = oidcInvite(result.invitation.token) ? 'Organization sign-in link'
                : payload.reset ? 'Password reset link' : 'Set password link';
            showInvitation(result.invitation, title);
        }
        if (signOut) {
            if (!signOutAfterLink) leaveTeam();
            return;
        }
        await loadProfile();
        byId('team-profile-feedback').textContent = message;
    }

    async function removeMember() {
        const member = profile.user;
        if (!window.confirm(`Remove ${member.handle}? This signs them out and removes access to their account.`)) return;
        await api(`/api/team/users/${encodeURIComponent(member.id)}`, 'DELETE');
        if (member.id === account.id) leaveTeam();
        else location.replace(`${teamUrl}#team-management`);
    }

    function badge(member) {
        const state = !member.enabled ? 'disabled' : member.accepted ? 'active' : 'pending';
        const item = element('span', { disabled: 'Disabled', active: 'Active', pending: 'Pending password' }[state]);
        item.className = `team-status team-status-${state}`;
        return item;
    }

    function directoryFilters() {
        const filters = {
            query: byId('team-account-search').value.trim(), team: byId('team-account-team').value,
            role: byId('team-account-role').value, status: byId('team-account-state').value,
        };
        return new URLSearchParams(Object.entries(filters).filter(([, value]) => value));
    }

    async function loadDirectory(targetPage = directory.page) {
        if (!account || account.role === 'member') return;
        const request = ++directory.request;
        const params = directoryFilters();
        params.set('sort', directory.sort);
        params.set('descending', directory.descending);
        params.set('page', targetPage);
        params.set('page_size', byId('team-page-size').value);
        directory.pending = true;
        updateSelection();
        try {
            const result = await api(`/api/team/accounts?${params}`);
            if (request !== directory.request || !account) return;
            directory.accounts = result.accounts;
            directory.total = result.total;
            directory.page = result.page;
            byId('team-management').hidden = false;
            renderMembers();
        } catch (error) {
            if (request === directory.request && account) {
                directory.accounts = [];
                directory.total = 0;
                renderMembers();
                throw error;
            }
        } finally {
            if (request === directory.request) {
                directory.pending = false;
                updateSelection();
            }
        }
    }

    function changeDirectoryFilters(delay = 0) {
        selected.clear();
        directory.page = 1;
        directory.request += 1;
        directory.pending = true;
        updateSelection();
        window.clearTimeout(directoryTimer);
        directoryTimer = window.setTimeout(() => loadDirectory().catch(error => notice(error.message)), delay);
    }

    function selectionBox(member) {
        const box = element('input');
        box.type = 'checkbox';
        box.setAttribute('aria-label', `Select ${member.handle}`);
        box.dataset.userId = member.id;
        box.addEventListener('change', () => {
            if (box.checked) selected.add(member.id);
            else selected.delete(member.id);
            updateSelection();
        });
        return box;
    }

    function updateSelection() {
        const owner = account?.role === 'owner';
        const allOnPage = byId('team-select-page');
        byId('team-select-heading').hidden = !owner;
        byId('team-bulk-bar').hidden = !owner || (!selected.size && directory.total <= directory.accounts.length);
        byId('team-selected-count').textContent = selected.size ? `${selected.size.toLocaleString()} selected` : '';
        const matches = byId('team-select-matches');
        matches.hidden = directory.total <= directory.accounts.length || selected.size >= directory.total;
        matches.disabled = directory.pending;
        matches.textContent = `Select all ${directory.total.toLocaleString()} matches`;
        byId('team-clear-selection').hidden = !selected.size;
        const manage = byId('team-open-memberships');
        manage.hidden = !selected.size;
        manage.disabled = directory.pending || !groups.length;
        manage.title = groups.length ? '' : 'Create a team first';
        const boxes = byId('team-members').querySelectorAll('input[type="checkbox"]');
        let selectedOnPage = 0;
        for (const box of boxes) {
            box.disabled = directory.pending;
            box.checked = selected.has(box.dataset.userId);
            if (box.checked) selectedOnPage++;
        }
        allOnPage.checked = boxes.length > 0 && selectedOnPage === boxes.length;
        allOnPage.indeterminate = selectedOnPage > 0 && selectedOnPage < boxes.length;
        allOnPage.disabled = directory.pending || !boxes.length;
        const start = (directory.page - 1) * Number(byId('team-page-size').value);
        const end = start + directory.accounts.length;
        byId('team-previous-page').disabled = directory.pending || directory.page <= 1;
        byId('team-next-page').disabled = directory.pending || end >= directory.total;
    }

    function teamLabels(teams) {
        const list = element('span');
        list.className = 'team-membership-labels';
        list.title = teams.map(group => group.name).join(', ');
        for (const group of teams.slice(0, 2)) list.append(element('span', group.name));
        if (teams.length > 2) list.append(element('span', `+${teams.length - 2}`));
        return teams.length ? list : element('span', 'No team');
    }

    function renderMembers() {
        const table = byId('team-members');
        const owner = account.role === 'owner';
        table.replaceChildren();
        if (!directory.accounts.length) emptyTable(table, owner ? 7 : 6, 'No accounts match your filters.');
        for (const member of directory.accounts) {
            const row = table.insertRow();
            if (owner) appendCell(row, selectionBox(member)).className = 'team-select-cell';
            const avatar = element('span', member.handle.slice(0, 2).toUpperCase());
            avatar.className = 'team-avatar';
            avatar.setAttribute('aria-hidden', 'true');
            const canView = account?.role === 'owner' || member.role === 'member' || member.id === account?.id;
            const identity = element(canView ? 'a' : 'span');
            identity.className = 'team-user';
            identity.append(avatar, element('span', member.handle));
            if (canView) identity.href = profileUrl(member.id);
            appendCell(row, identity);
            appendCell(row, label(member.role));
            appendCell(row, badge(member));
            appendCell(row, teamLabels(member.teams));
            appendCell(row, addedDate(member.created_at));
            appendCell(row, (member.generation_count ?? 0).toLocaleString());
        }
        const start = (directory.page - 1) * Number(byId('team-page-size').value) + 1;
        const end = start + directory.accounts.length - 1;
        byId('team-page-range').textContent = directory.total
            ? `${start.toLocaleString()}–${end.toLocaleString()} of ${directory.total.toLocaleString()}`
            : '0 accounts';
    }

    async function loadProfile() {
        const profileId = currentProfileId();
        const data = await api(`/api/team/users/${encodeURIComponent(profileId)}`);
        profile = data;
        const member = data.user;
        byId('team-profile-avatar').textContent = member.handle.slice(0, 2).toUpperCase();
        byId('team-profile-name').textContent = member.handle;
        byId('team-profile-role').textContent = label(member.role);
        byId('team-profile-status').replaceChildren(badge(member));
        byId('team-profile-added').replaceChildren(...(member.created_at == null
            ? ['Date added unknown'] : ['Added ', addedDate(member.created_at)]));
        byId('team-profile-month').textContent = monthText(data.month);
        statusMetrics(byId('team-profile-usage'), data.usage);

        const table = byId('team-profile-history');
        table.replaceChildren();
        for (const job of data.jobs) {
            const row = table.insertRow();
            const tool = appendCell(row, job.tool_id);
            const source = providerNames[job.provider] || label(job.provider);
            const provider = element('span', job.output_type ? `${source} · ${label(job.output_type)}` : source);
            provider.className = 'team-muted team-job-provider';
            tool.append(provider);
            appendCell(row, dateText(job.created));
            appendCell(row, label(job.status));
        }
        if (!data.jobs.length) emptyTable(table, 3, 'No generations for this account.');

        const settings = byId('team-profile-settings');
        for (const control of settings.querySelectorAll('[data-permission]')) {
            control.hidden = !data.permissions[control.dataset.permission];
        }
        byId('team-profile-limit').value = inputAmount(data.configured_limit_micros);
        const budgetHelp = byId('team-profile-budget-help');
        if (budgetHelp) {
            budgetHelp.textContent = data.configured_limit_micros != null && data.configured_limit_micros > data.usage.limit_micros
                ? `Capped by the workspace monthly limit (${amountText(data.usage.limit_micros)}). Leave blank to use the workspace limit.`
                : 'Leave blank to use the workspace limit.';
        }
        byId('team-profile-role-select').value = member.role;
        byId('team-profile-generation-deletion').hidden = !data.generation_deletion?.can_manage;
        byId('team-profile-generation-delete').checked = Boolean(data.generation_deletion?.enabled);
        byId('team-profile-enable').textContent = member.enabled ? 'Disable account' : 'Enable account';
        byId('team-profile-reset').textContent = data.user.oidc_only ? 'Reset organization sign-in' : 'Reset password';
        byId('team-profile-actions').hidden = !(data.permissions.enable || data.permissions.reset || data.permissions.remove);
        byId('team-profile-teams').textContent = data.teams.length ? data.teams.map(group => group.name).join(', ') : 'No team memberships';
        byId('team-profile-tools').textContent = data.can_edit_tools ? 'Manage tool access' : 'View tool access';
        byId('team-profile-data').hidden = false;
    }

    function renderPrices(tools) {
        const table = byId('team-prices');
        table.replaceChildren();
        for (const tool of tools) {
            const row = table.insertRow();
            appendCell(row, tool.name || tool.id);
            appendCell(row, [tool.provider, tool.model].filter(Boolean).join(' / '));
            appendCell(row, limitForm(`/api/team/budgets/tools/${encodeURIComponent(tool.id)}`,
                `USD cost estimate for ${tool.name || tool.id}`, tool.estimate_micros, 'Disabled'));
        }
        if (!tools.length) emptyTable(table, 3, 'No cloud tools configured.');
    }

    async function loadSpend() {
        const spend = await api('/api/team/spend?include_members=false');
        byId('team-month').textContent = monthText(spend.month);
        statusMetrics(byId('team-own-totals'), spend.own);
        if (spend.workspace) {
            byId('team-workspace-usage').hidden = false;
            byId('team-workspace-month').textContent = monthText(spend.month);
            statusMetrics(byId('team-workspace-totals'), spend.workspace);
            byId('team-workspace-limit').value = inputAmount(spend.workspace.limit_micros);
        }
        if (spend.tools) {
            byId('team-pricing').hidden = spend.tools.length === 0;
            renderPrices(spend.tools);
        }
    }

    async function loadGroups() {
        if (!account || account.role === 'member') return;
        const result = await api('/api/team/groups');
        groups = result.groups;
        groupTools = result.tools;
        const teamFilter = byId('team-account-team');
        const previous = teamFilter.value;
        setTeamOptions(teamFilter, 'All teams', true);
        if (previous === 'unassigned' || groups.some(group => group.id === previous)) {
            teamFilter.value = previous;
        } else if (previous) {
            selected.clear();
            directory.page = 1;
        }
        const owner = account.role === 'owner';
        byId('team-groups-panel').hidden = !owner && groups.length === 0;
        byId('team-new-group').hidden = !owner;
        const table = byId('team-groups');
        table.replaceChildren();
        for (const group of groups) {
            const row = table.insertRow();
            const name = owner ? action(group.name, () => openGroup(group)) : group.name;
            if (owner) name.className = 'team-text-button';
            appendCell(row, name);
            const count = action(group.member_count.toLocaleString(), () => {
                byId('team-account-search').value = '';
                byId('team-account-role').value = '';
                byId('team-account-state').value = '';
                teamFilter.value = group.id;
                changeDirectoryFilters();
                byId('team-management').scrollIntoView();
            });
            count.className = 'team-text-button';
            count.setAttribute('aria-label', `View ${group.name} members`);
            appendCell(row, count);
            appendCell(row, group.restricted ? 'Selected tools' : 'All available tools');
        }
        if (!groups.length) emptyTable(table, 3, 'No teams yet.');
        updateSelection();
    }

    async function loadDirectoryAndTeams() {
        await loadGroups();
        await loadDirectory();
    }

    function refreshDashboard() {
        if (account?.role === 'member') return Promise.all([loadHistory(), loadSpend()]);
        return Promise.all([loadSpend(), loadDirectoryAndTeams()]);
    }

    function formatStorageSize(bytes) {
        const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
        let unit = 0;
        while (bytes >= 1024 && unit < units.length - 1) {
            bytes /= 1024;
            unit += 1;
        }
        return `${bytes.toLocaleString(undefined, { maximumFractionDigits: 1 })} ${units[unit]}`;
    }

    async function loadStorageManagement() {
        if (account.role !== 'owner') return;
        const feedback = byId('team-storage-feedback');
        feedback.textContent = 'Loading storage…';
        try {
            const storage = await api('/api/team/storage');
            const sizes = [['ComfyUI copies', storage.comfy_bytes], ['Cloud provider results', storage.cloud_bytes]];
            byId('team-storage-usage').replaceChildren(...sizes.map(([name, bytes]) => {
                const metric = element('div');
                metric.append(element('dt', name), element('dd', formatStorageSize(bytes)));
                return metric;
            }));
            const backends = storage.backends.map(backend => {
                const field = element('label');
                const select = element('select');
                select.append(new Option('Save a copy in Orange', 'save'), new Option('Keep files on the backend', 'reference'));
                select.value = backend.save ? 'save' : 'reference';
                select.addEventListener('change', async () => {
                    select.disabled = true;
                    try {
                        const result = await api('/api/team/storage/backend', 'PUT', { url: backend.url, save: select.value === 'save' });
                        backend.save = result.saved;
                        feedback.textContent = `Storage preference saved for ${backend.name}.`;
                    } catch (error) {
                        select.value = backend.save ? 'save' : 'reference';
                        feedback.textContent = error.message;
                    } finally {
                        select.disabled = false;
                    }
                });
                const backendLabel = element('span');
                backendLabel.append(element('strong', backend.name));
                if (backend.name !== backend.url) {
                    const address = element('small', backend.url);
                    address.className = 'team-muted';
                    backendLabel.append(address);
                }
                field.append(backendLabel, select);
                return field;
            });
            byId('team-storage-backends').replaceChildren(...backends);
            feedback.textContent = backends.length ? '' : 'No ComfyUI backends configured.';
        } catch (error) {
            feedback.textContent = error.message;
        }
    }

    function loadStorage() {
        byId('team-storage-admin').hidden = false;
        byId('team-storage-refresh').hidden = false;
        return Promise.all([loadHistoryPrivacy(), loadStorageManagement()]);
    }

    function showHistoryPrivacy(preferences) {
        byId('team-save-history').checked = preferences.enabled;
        byId('team-history-privacy-detail').textContent = `With history off, new results are available to download for up to ${preferences.temporary_result_hours} hours. Clear history to remove results you already saved.`;
        byId('team-history-privacy').hidden = false;
    }

    async function loadHistoryPrivacy() {
        byId('team-history-privacy').hidden = false;
        const controls = [byId('team-save-history'), byId('team-clear-history')];
        controls.forEach(control => control.disabled = true);
        try {
            showHistoryPrivacy(await api('/api/team/history/preferences'));
            controls.forEach(control => control.disabled = false);
        } catch (error) {
            byId('team-history-privacy-feedback').textContent = error.message;
        }
    }

    function setTeamOptions(select, prompt, includeUnassigned = false) {
        const options = [new Option(prompt, '')];
        if (includeUnassigned) options.push(new Option('No team', 'unassigned'));
        select.replaceChildren(...options, ...groups.map(group => new Option(group.name, group.id)));
    }

    function updateMembershipAction() {
        const mode = byId('team-memberships-action').value;
        const moving = mode === 'move';
        const source = byId('team-memberships-source');
        source.hidden = source.disabled = !moving;
        byId('team-memberships-source-label').hidden = !moving;
        byId('team-memberships-target-label').textContent = moving ? 'To team' : 'Team';
        const current = byId('team-account-team').value;
        if (groups.some(group => group.id === current)) {
            if (moving && !source.value) source.value = current;
            const target = byId('team-memberships-target');
            if (mode === 'remove' && !target.value) target.value = current;
        }
    }

    function openMemberships() {
        const action = byId('team-memberships-action');
        action.value = 'add';
        action.querySelector('option[value="move"]').disabled = groups.length < 2;
        setTeamOptions(byId('team-memberships-source'), 'Choose a team');
        setTeamOptions(byId('team-memberships-target'), 'Choose a team');
        updateMembershipAction();
        byId('team-memberships-count').textContent = `${selected.size.toLocaleString()} selected`;
        const panel = byId('team-memberships-dialog');
        notice('', panel.querySelector('[role="alert"]'));
        panel.showModal();
    }

    function checklist(container, items, selected, name) {
        const checked = new Set(selected);
        container.replaceChildren(...items.map(item => {
            const label = element('label');
            const input = element('input');
            input.type = 'checkbox';
            input.name = name;
            input.value = item.id;
            input.checked = checked.has(item.id);
            label.append(input, element('span', item.name));
            return label;
        }));
        if (!items.length) container.append(element('p', 'None available.'));
    }

    function openGroup(group = null) {
        editingGroup = group;
        byId('team-group-title').textContent = group?.name || 'New team';
        byId('team-group-name').value = group?.name || '';
        byId('team-group-policy').value = group?.restricted ? 'selected' : 'all';
        byId('team-group-tool-field').hidden = !group?.restricted;
        byId('team-remove-group').hidden = !group;
        checklist(byId('team-group-tools'), groupTools.map(tool => ({ ...tool, name: tool.enabled ? tool.name : `${tool.name} (off in Admin)` })), group?.tool_ids, 'tools');
        const panel = byId('team-group-dialog');
        notice('', panel.querySelector('[role="alert"]'));
        panel.showModal();
    }

    function openUserTools() {
        const table = byId('team-user-tools');
        table.replaceChildren();
        for (const tool of profile.tools) {
            const row = table.insertRow();
            appendCell(row, tool.name);
            appendCell(row, !tool.enabled ? 'Off in Admin' : tool.available ? 'Available' : 'Unavailable');
            const override = element('select');
            override.name = tool.id;
            override.setAttribute('aria-label', `Override for ${tool.name}`);
            for (const mode of ['inherit', 'allow', 'deny']) {
                const option = element('option', label(mode));
                option.value = mode;
                override.append(option);
            }
            override.value = tool.override;
            override.disabled = !profile.can_edit_tools;
            appendCell(row, override);
        }
        if (!profile.tools.length) emptyTable(table, 3, 'No tools configured.');
        byId('team-save-user-tools').hidden = !profile.can_edit_tools || !profile.tools.length;
        const panel = byId('team-user-tools-dialog');
        notice('', panel.querySelector('[role="alert"]'));
        panel.showModal();
    }

    function historyPreview(job, result) {
        const preview = element('span');
        preview.className = 'team-history-preview';
        preview.append(result?.image || mediaIcon(job.output_type));
        return preview;
    }

    function historySource(job) {
        if (!job.user_id || job.user_id === account.id) return '/api';
        return job.output_type === 'image' && job.status === 'completed' ? '/api/team/gallery' : null;
    }

    function openHistoryJob(job) {
        const tool = historyTool(job);
        return openJob(job, job.handle ? `${job.handle} · ${tool}` : tool, historySource(job));
    }

    function canDeleteHistoryJob(job) {
        return generationHistory.canDelete && (!job.user_id || job.user_id === account.id);
    }

    function historyDeleteButton(job) {
        const button = action('Delete', () => confirmHistoryDeletion(job));
        button.className = 'team-remove team-history-delete';
        button.setAttribute('aria-label', `Delete ${historyTool(job)} generation from ${dateText(job.created)}`);
        return button;
    }

    const _ACTIVE_JOB_STATUSES = new Set(['queued', 'running', 'processing', 'dispatched', 'pending', 'submitting', 'downloading', 'scrubbing', 'delivering']);

    function historyStatus(job) {
        const status = element('span', label(job.status));
        const tone = job.status === 'completed' ? ' team-status-active'
            : _ACTIVE_JOB_STATUSES.has(job.status) ? ' team-status-pending'
            : ' team-status-disabled';
        status.className = `team-status${tone}`;
        return status;
    }

    function historyCard(job, result) {
        const item = element('li');
        const source = historySource(job);
        const interactive = Boolean(result || (job.status !== 'completed' && job.trackable && source));
        const card = interactive ? action('', () => openHistoryJob(job)) : element('div');
        card.className = interactive ? 'team-history-card' : 'team-history-card team-history-card-static';
        const metadata = element('span');
        metadata.className = 'team-history-meta';
        const date = element('span', dateText(job.created));
        date.className = 'team-muted';
        const status = historyStatus(job);
        const tool = historyTool(job);
        if (job.handle) {
            const author = element('span', job.handle);
            author.className = 'team-muted';
            metadata.append(author);
        }
        metadata.append(element('strong', tool), date, status);
        if (interactive) {
            const actionLabel = result ? 'View result' : 'Check status';
            card.setAttribute('aria-label', `${actionLabel} for ${[job.handle, tool, date.textContent, label(job.output_type)].filter(Boolean).join(', ')}`);
        }
        card.append(historyPreview(job, result), metadata);
        item.append(card);
        if (canDeleteHistoryJob(job)) {
            item.classList.add('team-history-deletable');
            item.append(historyDeleteButton(job));
        }
        return item;
    }

    function historyTool(job) {
        return generationHistory.tools.get(job.tool_id) || job.tool_id;
    }

    function historyRow(job) {
        const row = element('tr');
        const identity = element('div');
        identity.className = 'team-history-identity';
        const available = generationHistory.available.get(job.id);
        const source = historySource(job);
        if (available) identity.append(historyPreview(job, available));
        const name = element('div');
        const submitted = dateText(job.created);
        const compact = element('span');
        compact.className = 'team-history-compact';
        compact.append(element('small', submitted), historyStatus(job));
        name.append(element('strong', historyTool(job)), element('small', [job.handle, label(job.output_type)].filter(Boolean).join(' · ')), compact);
        identity.append(name);
        appendCell(row, identity);
        appendCell(row, submitted);
        appendCell(row, historyStatus(job));
        const controls = element('div');
        controls.className = 'team-actions team-history-row-actions';
        if (job.status === 'completed') {
            const unavailable = source ? 'Result unavailable' : 'Private';
            controls.append(available ? action('View result', () => openHistoryJob(job)) : unavailable);
        } else {
            controls.append(job.trackable && source ? action('Check status', () => openHistoryJob(job)) : '—');
        }
        if (canDeleteHistoryJob(job)) controls.append(historyDeleteButton(job));
        appendCell(row, controls);
        return row;
    }

    function renderHistoryPager() {
        const { jobs, page, total, pageSize, pending } = generationHistory;
        const pages = Math.max(1, Math.ceil(total / pageSize));
        const start = (page - 1) * pageSize;
        const range = `${(start + 1).toLocaleString()}–${(start + jobs.length).toLocaleString()} of ${total.toLocaleString()}`;
        byId('team-history-feedback').textContent = total ? range : '';
        byId('team-history-pages').hidden = !total;
        byId('team-history-page-nav').hidden = pages <= 1;
        byId('team-history-previous').disabled = pending || page === 1;
        byId('team-history-next').disabled = pending || page >= pages;
        const input = byId('team-history-page');
        input.disabled = pending;
        input.max = pages;
        if (!pending) input.value = page;
        byId('team-history-page-total').textContent = `of ${pages.toLocaleString()}`;
        byId('team-history-jump').querySelector('button').disabled = pending;
    }

    function renderHistory() {
        const { jobs, available, view, message, pending } = generationHistory;
        const list = view === 'list';
        byId('team-history').hidden = list || !jobs.length;
        byId('team-history-list').hidden = !list || !jobs.length;
        byId('team-history').replaceChildren(...(list ? [] : jobs.map(job => historyCard(job, available.get(job.id)))));
        byId('team-history-rows').replaceChildren(...(list ? jobs.map(historyRow) : []));
        byId('team-history-message').textContent = pending ? 'Loading history…' : message;
        for (const button of document.querySelectorAll('[data-history-view]')) {
            button.setAttribute('aria-pressed', String(button.dataset.historyView === view));
        }
        const clearButton = byId('team-history-clear');
        if (clearButton) {
            clearButton.hidden = !generationHistory.canDelete;
            clearButton.disabled = Boolean(pending || !generationHistory.total);
        }
        renderHistoryPager();
        window.lucide?.createIcons();
    }

    function personLabel(user) {
        return user.id === account?.id ? 'Me' : user.handle;
    }

    function syncPersonTrigger() {
        const selected = byId('team-history-person').value;
        const current = generationHistory.people.find(user => user.id === selected);
        byId('team-history-person-value').textContent = current ? personLabel(current) : 'All people';
    }

    function setActivePersonOption(index) {
        const options = [...byId('team-history-person-options').children];
        const search = byId('team-history-person-search');
        if (!options.length) {
            activePersonIndex = -1;
            search.removeAttribute('aria-activedescendant');
            return;
        }
        activePersonIndex = ((index % options.length) + options.length) % options.length;
        options.forEach((button, idx) => button.classList.toggle('is-active', idx === activePersonIndex));
        const active = options[activePersonIndex];
        search.setAttribute('aria-activedescendant', active.id);
        active.scrollIntoView({ block: 'nearest' });
    }

    function setPersonMenuOpen(open, { focusTrigger = false } = {}) {
        const menu = byId('team-history-person-menu');
        const trigger = byId('team-history-person-trigger');
        const search = byId('team-history-person-search');
        menu.hidden = !open;
        trigger.setAttribute('aria-expanded', String(open));
        search.setAttribute('aria-expanded', String(open));
        if (open) {
            search.value = '';
            activePersonIndex = -1;
            renderHistoryPeople();
            search.focus();
        } else {
            activePersonIndex = -1;
            search.removeAttribute('aria-activedescendant');
            search.value = '';
            if (focusTrigger) trigger.focus({ preventScroll: true });
        }
    }

    function selectHistoryPerson(value) {
        const person = byId('team-history-person');
        const previous = person.value;
        person.value = value;
        syncPersonTrigger();
        setPersonMenuOpen(false, { focusTrigger: true });
        if (value !== previous) loadHistory(1);
    }

    function renderHistoryPeople() {
        const person = byId('team-history-person');
        const selected = person.value;
        const current = generationHistory.people.find(user => user.id === selected);
        if (selected && !current) person.value = '';
        syncPersonTrigger();
        const query = byId('team-history-person-search').value.trim().toLowerCase();
        const matches = generationHistory.people.filter(user =>
            user.handle.toLowerCase().includes(query) || personLabel(user).toLowerCase().includes(query),
        );
        const items = [
            ...(!query || 'all people'.includes(query) ? [{ id: '', text: 'All people' }] : []),
            ...matches.map(user => ({ id: user.id, text: personLabel(user) })),
        ];
        const options = byId('team-history-person-options');
        options.replaceChildren(...items.map((item, index) => {
            const button = element('button', item.text);
            button.type = 'button';
            button.tabIndex = -1;
            button.id = `team-history-person-opt-${index}`;
            button.className = 'team-person-option';
            button.setAttribute('role', 'option');
            button.setAttribute('aria-selected', String(item.id === person.value));
            button.dataset.value = item.id;
            button.addEventListener('click', () => selectHistoryPerson(item.id));
            return button;
        }));
        byId('team-history-person-feedback').textContent = query && !items.length ? 'No people match.' : '';
        if (!byId('team-history-person-menu').hidden && items.length) {
            const selectedIndex = items.findIndex(item => item.id === person.value);
            setActivePersonOption(selectedIndex >= 0 ? selectedIndex : 0);
        } else {
            activePersonIndex = -1;
            byId('team-history-person-search').removeAttribute('aria-activedescendant');
        }
    }

    async function loadHistory(page = generationHistory.page) {
        generationHistory.controller?.abort();
        const controller = new AbortController();
        generationHistory.controller = controller;
        const { signal } = controller;
        const pageSize = Number(byId('team-history-size').value);
        const tool = byId('team-history-tool');
        const person = byId('team-history-person');
        const gallery = account.role !== 'member';
        const params = new URLSearchParams({
            page, page_size: pageSize, tool: tool.value, output_type: byId('team-history-type').value,
            status: byId('team-history-status').value, period: byId('team-history-period').value,
            order: byId('team-history-order').value,
        });
        if (gallery && person.value) params.set('person', person.value);
        const message = byId('team-history-message');
        const results = byId('team-history-results');
        generationHistory.pending = true;
        results.setAttribute('aria-busy', 'true');
        message.textContent = 'Loading history…';
        const clearButton = byId('team-history-clear');
        if (clearButton) {
            clearButton.hidden = !generationHistory.canDelete;
            clearButton.disabled = true;
        }
        renderHistoryPager();
        try {
            const endpoint = gallery ? '/api/team/gallery/generations' : '/api/team/generations';
            const data = await api(`${endpoint}?${params}`, 'GET', undefined, { signal });
            if (signal.aborted) return;
            const legacy = data.total == null;
            const actualPage = legacy ? Math.min(page, Math.max(1, Math.ceil(data.jobs.length / pageSize))) : data.page;
            const start = (actualPage - 1) * pageSize;
            const jobs = legacy ? data.jobs.slice(start, start + pageSize) : data.jobs;
            const available = new Map();
            for (let offset = 0; offset < jobs.length; offset += 6) {
                const batch = await Promise.all(jobs.slice(offset, offset + 6).map(job => {
                    const prefix = historySource(job);
                    return prefix ? checkOutput(job, signal, prefix) : null;
                }));
                if (signal.aborted) {
                    revokeImages([...available.values()].map(result => result.image));
                    return;
                }
                for (const result of batch.filter(Boolean)) available.set(result.job.id, result);
            }

            byId('team-history-filters').hidden = legacy;
            byId('team-history-filter-toggle').hidden = legacy;
            if (gallery && !legacy && Array.isArray(data.people)) {
                const selection = person.value;
                generationHistory.people = [account, ...data.people.filter(user => user.id !== account.id)];
                renderHistoryPeople();
                if (selection && !person.value) {
                    revokeImages([...available.values()].map(result => result.image));
                    return loadHistory(1);
                }
            }
            if (!legacy) {
                const selection = tool.value;
                const tools = [...data.tools].sort((a, b) => a.name.localeCompare(b.name));
                generationHistory.tools = new Map(tools.map(item => [item.id, item.name]));
                tool.replaceChildren(new Option('All tools', ''), ...tools.map(item => new Option(item.name, item.id)));
                tool.value = generationHistory.tools.has(selection) ? selection : '';
            }
            const filtered = ['person', 'tool', 'output_type', 'status', 'period'].some(key => params.get(key));
            revokeImages([...generationHistory.available.values()].map(result => result.image));
            Object.assign(generationHistory, {
                jobs, available, page: actualPage, total: legacy ? data.jobs.length : data.total,
                pageSize: legacy ? pageSize : data.page_size,
                canDelete: Boolean(data.can_delete_generations),
                message: legacy ? 'Restart Orange to enable filters and full generation history.' : data.total ? ''
                    : filtered ? 'No generations match these filters.' : gallery ? 'No generations to show.'
                    : 'Your generations will appear here after you run a tool.',
            });
        } catch (error) {
            if (!signal.aborted) generationHistory.message = `${error.message} Use Refresh to try again.`;
        } finally {
            if (!signal.aborted) {
                generationHistory.pending = false;
                results.setAttribute('aria-busy', 'false');
                renderHistory();
            }
        }
    }

    async function showIncomingInvitation() {
        if (adminWorkspace) return false;
        const token = new URLSearchParams(location.hash.slice(1)).get('invite');
        if (!token) return false;
        inviteToken = token;
        account = null;
        history.replaceState(null, '', '/team');
        notice();
        byId('team-nav').hidden = true;
        byId('team-account').hidden = true;
        byId('team-profile').hidden = true;
        byId('team-activity').hidden = true;
        byId('team-auth').hidden = false;
        byId('team-login').hidden = true;
        const form = byId('team-accept');
        form.reset();
        form.hidden = false;
        const choosesUsername = ['team.', 'member.', 'oidc.'].some(prefix => token.startsWith(prefix));
        byId('team-accept-handle-label').hidden = !choosesUsername;
        const handle = byId('team-accept-handle');
        handle.hidden = !choosesUsername;
        handle.disabled = !choosesUsername;
        const submit = byId('team-accept-submit');
        const help = byId('team-accept-oidc-help');
        const password = byId('team-new-password');
        if (oidcInvite(token)) {
            byId('team-new-password-label').hidden = true;
            password.hidden = password.disabled = true;
            byId('team-password-help').hidden = true;
            submit.textContent = 'Continue with your organization';
            submit.disabled = true;
            help.hidden = false;
            help.textContent = 'Checking organization sign-in…';
            const provider = await api('/api/team/oidc/status').catch(() => ({}));
            submit.disabled = !provider.enabled;
            help.textContent = provider.enabled ? 'Sign in with your work account to join Orange.'
                : 'Organization sign-in is unavailable at this address. Contact your Orange manager.';
        } else {
            byId('team-new-password-label').hidden = false;
            password.hidden = password.disabled = false;
            byId('team-password-help').hidden = false;
            help.hidden = true;
            help.textContent = '';
            submit.textContent = 'Activate account';
            submit.disabled = false;
        }
        return true;
    }

    async function loadActivity(targetPage = activity.page) {
        const request = ++activity.request;
        const feedback = byId('team-activity-feedback');
        const table = byId('team-activity-rows');
        const previous = byId('team-activity-previous');
        const next = byId('team-activity-next');
        const query = new URLSearchParams({ page: targetPage, query: activity.query, period: activity.period });
        feedback.textContent = 'Loading…';
        previous.disabled = next.disabled = true;
        table.replaceChildren();
        try {
            const { jobs, has_more } = await api(`/api/team/activity?${query}`);
            if (request !== activity.request) return;
            activity.page = targetPage;
            for (const job of jobs) {
                const row = table.insertRow();
                if (job.user_id) {
                    const link = element('a', job.handle);
                    link.href = profileUrl(job.user_id);
                    appendCell(row, link);
                } else {
                    appendCell(row, '—');
                }
                const identifier = appendCell(row, job.log_id ? `#${job.log_id}` : job.id.slice(0, 8));
                if (job.id) identifier.title = job.id;
                appendCell(row, job.created == null ? 'Unknown time' : dateText(job.created));
                appendCell(row, job.tool_id);
                const provider = providerNames[job.provider] || label(job.provider);
                appendCell(row, job.model ? `${provider} / ${job.model}` : provider);
                appendCell(row, label(job.status));
            }
            feedback.textContent = jobs.length ? `Page ${activity.page}` : 'No generation activity found.';
            next.disabled = !has_more;
        } catch (error) {
            if (request === activity.request) feedback.textContent = error.message;
        } finally {
            if (request === activity.request) previous.disabled = activity.page <= 1;
        }
    }

    async function showView() {
        if (!account) return;
        const requested = adminWorkspace ? adminWorkspace.dataset.view : params.get('view') || 'team';
        if (!requested) return;
        const staff = account.role !== 'member';
        const gallery = staff && requested === 'gallery';
        const analytics = staff && requested === 'analytics';
        const storage = account.role === 'owner' && requested === 'storage';
        const showProfile = !gallery && !analytics && !storage && staff && Boolean(currentProfileId());
        byId('team-account').hidden = gallery || analytics || storage || showProfile;
        byId('team-profile').hidden = !showProfile;
        byId('team-activity').hidden = !analytics;
        byId('team-storage').hidden = !storage;
        byId('team-history-panel').hidden = staff && !gallery;
        if (!adminWorkspace) {
            for (const name of ['home', 'analytics', 'gallery']) {
                const tab = byId(`team-${name}-tab`);
                if (!tab) continue;
                if (name === (gallery || analytics ? requested : 'home')) tab.setAttribute('aria-current', 'page');
                else tab.removeAttribute('aria-current');
            }
        }
        if (gallery) {
            await loadHistory();
        } else if (storage) {
            await loadStorage();
        } else if (analytics) {
            const period = adminWorkspace?.dataset.period || 'all';
            if (activity.period !== period) activity.page = 1;
            activity.period = period;
            await loadActivity();
        } else if (showProfile) {
            await loadProfile();
        } else {
            await refreshDashboard();
            if (location.hash === '#team-management' && !byId('team-management').hidden) {
                byId('team-management').scrollIntoView();
            }
        }
    }

    async function init() {
        const session = await api('/api/team/session');
        localStorage.removeItem('orange_admin_key');
        localStorage.removeItem('orange_setup_recovery_key');
        if (inviteToken || await showIncomingInvitation()) return;
        account = session.user;
        const inviteMessages = {
            'invite-failed': 'This invitation could not be accepted. Reopen the original link to try again, or ask your Orange manager for a new one.',
            'invite-linked': 'This organization account is already linked to Orange. Sign in with it or reopen the invitation and choose a different account.',
        };
        if (Object.hasOwn(inviteMessages, oidcResult)) notice(inviteMessages[oidcResult]);
        if (!account) {
            if (adminWorkspace) leaveTeam();
            else {
                byId('team-auth').hidden = false;
                const provider = await api('/api/team/oidc/status').catch(() => ({}));
                const oidcEnabled = Boolean(provider.enabled);
                byId('team-oidc-sign-in').hidden = !oidcEnabled;
                byId('team-login-divider').hidden = !oidcEnabled;
                byId('team-oidc-sign-in').classList.toggle('team-primary', oidcEnabled);
                byId('team-login-submit').classList.toggle('team-primary', !oidcEnabled);
                const messages = {
                    'link-required': 'Sign in with your Orange password once, then link your organization account.',
                    unavailable: 'Organization sign-in is temporarily unavailable.',
                    failed: 'Organization sign-in did not complete. Try again.',
                    'link-failed': 'Sign in to Orange to try linking your organization account again.',
                };
                if (Object.hasOwn(messages, oidcResult)) notice(messages[oidcResult]);
            }
            return;
        }
        if (!adminWorkspace && oidcResult === 'signed-in' && account.role === 'member') {
            location.replace('/');
            return;
        }
        const owner = account.role === 'owner';
        if (owner && !adminWorkspace) {
            const url = new URL('/admin', location.href);
            const view = params.get('view');
            url.searchParams.set('view', ['analytics', 'gallery', 'storage'].includes(view) ? view : 'team');
            const profileId = currentProfileId();
            if (profileId) url.searchParams.set('user', profileId);
            if (['linked', 'link-failed'].includes(oidcResult) || Object.hasOwn(inviteMessages, oidcResult)) {
                url.searchParams.set('oidc', oidcResult);
            }
            url.hash = location.hash;
            location.replace(url);
            return;
        }
        const member = account.role === 'member';
        if (!member) {
            const panel = byId('team-history-panel');
            byId('team-account').after(panel);
            panel.dataset.gallery = '';
            byId('team-history-title').textContent = 'Gallery';
            byId('team-history').setAttribute('aria-label', 'Gallery results');
            byId('team-history-person-field').hidden = false;
        }
        if (!adminWorkspace) {
            byId('team-nav').hidden = false;
            byId('team-analytics-tab').hidden = member;
            byId('team-gallery-tab').hidden = member;
        }
        byId('team-own-heading').hidden = !member;
        byId('team-name').textContent = account.handle;
        byId('team-role').textContent = label(account.role);
        if (member) {
            byId('team-spend-title').textContent = 'My API usage';
            byId('team-own-heading').after(byId('team-spend'));
            const { teams } = await api('/api/team/account');
            byId('team-own-memberships').textContent = teams.map(group => group.name).join(', ') || 'No team assigned';
        }
        for (const id of ['team-invite-role', 'team-add-role']) {
            byId(`${id}-label`).hidden = !owner;
            byId(id).hidden = !owner;
            byId(id).disabled = !owner;
        }
        byId('team-workspace').hidden = !owner;
        const provider = await api('/api/team/oidc/status').catch(() => ({}));
        const authMethod = byId('team-invite-auth');
        authMethod.disabled = authMethod.hidden = byId('team-invite-auth-label').hidden = !provider.enabled;
        updateInviteHelp();
        if (provider.enabled) {
            renderOidcAccount(provider.linked, provider.password_available);
            if (['linked', 'link-failed'].includes(oidcResult)) {
                byId('team-oidc-account').open = true;
                byId('team-oidc-feedback').textContent = oidcResult === 'linked'
                    ? 'Organization account linked.' : 'Your organization account could not be linked. Try again.';
            }
        }
        await showView();
    }

    function renderOidcAccount(linked, passwordAvailable = true) {
        oidcLinked = linked;
        byId('team-oidc-account').hidden = false;
        byId('team-oidc-account-form').hidden = !passwordAvailable;
        byId('team-oidc-account-status').textContent = !passwordAvailable ? 'This Orange account uses organization sign-in.'
            : linked ? 'Your organization account is linked. Unlinking signs you out on other devices.'
                : 'Link your organization account to use it the next time you sign in.';
        byId('team-oidc-account-action').textContent = linked ? 'Unlink organization account' : 'Link organization account';
    }

    adminWorkspace?.addEventListener('orange:team-view', () => showView().catch(error => notice(error.message)));
    byId('team-logout')?.addEventListener('click', async () => {
        try {
            await api('/api/team/logout', 'POST');
            leaveTeam();
        } catch (error) {
            notice(error.message);
        }
    });
    bindForm(byId('team-activity-filter'), async ({ query }) => {
        activity.query = query.trim();
        activity.page = 1;
        await loadActivity();
    });
    bindAction(byId('team-activity-refresh'), loadActivity);
    byId('team-activity-previous').addEventListener('click', () => {
        loadActivity(Math.max(1, activity.page - 1));
    });
    byId('team-activity-next').addEventListener('click', () => {
        loadActivity(activity.page + 1);
    });
    bindAction(byId('team-refresh'), loadHistory);
    bindAction(byId('team-storage-refresh'), loadStorage);
    const saveHistory = byId('team-save-history');
    const privacyFeedback = byId('team-history-privacy-feedback');
    saveHistory.addEventListener('change', async () => {
        const enabled = saveHistory.checked;
        saveHistory.disabled = true;
        privacyFeedback.textContent = '';
        try {
            showHistoryPrivacy(await api('/api/team/history/preferences', 'PUT', { enabled }));
            privacyFeedback.textContent = enabled ? 'History is on for new generations.' : 'History is off for new generations.';
        } catch (error) {
            saveHistory.checked = !enabled;
            privacyFeedback.textContent = error.message;
        } finally {
            saveHistory.disabled = false;
        }
    });
    const clearHistory = byId('team-clear-history-dialog');
    const clearError = clearHistory.querySelector('[role="alert"]');
    const clearConfirm = byId('team-confirm-clear-history');
    const clearCancel = clearHistory.querySelector('button[type="submit"]');
    let deletionJob = null;
    function confirmHistoryDeletion(job = null) {
        deletionJob = job;
        byId('team-clear-history-title').textContent = job ? 'Delete this generation?' : 'Clear your generation history?';
        byId('team-clear-history-description').textContent = job
            ? `Orange will remove the result, generation details, and analytics count for ${historyTool(job)} from ${dateText(job.created)}. Provider copies, downloads, backups and billing records follow their own retention rules.`
            : 'This removes generation details, results held by Orange, and their analytics counts, including access to current jobs. Provider copies, downloads, backups and billing records follow their own retention rules.';
        clearConfirm.textContent = job ? 'Delete generation' : 'Clear history';
        notice('', clearError);
        clearHistory.showModal();
    }
    byId('team-clear-history').addEventListener('click', () => confirmHistoryDeletion());
    byId('team-history-clear')?.addEventListener('click', () => confirmHistoryDeletion());
    clearHistory.addEventListener('cancel', event => {
        if (clearConfirm.disabled) event.preventDefault();
    });
    clearConfirm.addEventListener('click', async () => {
        const job = deletionJob;
        clearConfirm.disabled = clearCancel.disabled = true;
        try {
            const endpoint = job ? `/api/team/generations/${encodeURIComponent(job.id)}` : '/api/team/history';
            const { cleanup_pending: pending } = await api(endpoint, 'DELETE');
            clearHistory.close();
            const cleanup = pending ? ' Orange is finishing file cleanup.' : '';
            if (job) {
                await loadHistory();
                const message = byId('team-history-message');
                message.textContent = ['Generation deleted.' + cleanup, message.textContent].filter(Boolean).join(' ');
                if (document.activeElement === document.body) byId('team-refresh').focus({ preventScroll: true });
            } else if (!byId('team-history-panel').hidden) {
                await loadHistory(1);
                const message = byId('team-history-message');
                message.textContent = ['History cleared.' + cleanup, message.textContent].filter(Boolean).join(' ');
                if (document.activeElement === document.body) byId('team-refresh').focus({ preventScroll: true });
            } else {
                privacyFeedback.textContent = 'History cleared.' + cleanup;
                await loadStorageManagement();
            }
        } catch (error) {
            notice(error.message, clearError);
        } finally {
            clearConfirm.disabled = clearCancel.disabled = false;
        }
    });
    byId('team-history-filter-toggle').addEventListener('click', event => {
        const toggle = event.currentTarget;
        const expanded = toggle.getAttribute('aria-expanded') !== 'true';
        toggle.setAttribute('aria-expanded', String(expanded));
        byId('team-history-filters').classList.toggle('team-history-filters-open', expanded);
    });
    byId('team-history-previous').addEventListener('click', () => {
        loadHistory(generationHistory.page - 1);
    });
    byId('team-history-next').addEventListener('click', () => {
        loadHistory(generationHistory.page + 1);
    });
    byId('team-history-jump').addEventListener('submit', event => {
        event.preventDefault();
        loadHistory(Number(byId('team-history-page').value));
    });
    const historyPersonField = byId('team-history-person-field');
    const historyPersonTrigger = byId('team-history-person-trigger');
    const historyPersonMenu = byId('team-history-person-menu');
    const historyPersonSearch = byId('team-history-person-search');
    const historyPersonOptions = byId('team-history-person-options');
    historyPersonTrigger.addEventListener('click', () => setPersonMenuOpen(historyPersonMenu.hidden));
    historyPersonTrigger.addEventListener('keydown', event => {
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
        event.preventDefault();
        setPersonMenuOpen(true);
    });
    historyPersonSearch.addEventListener('input', renderHistoryPeople);
    historyPersonSearch.addEventListener('keydown', event => {
        if (event.key === 'ArrowDown') {
            event.preventDefault();
            setActivePersonOption(activePersonIndex < 0 ? 0 : activePersonIndex + 1);
        } else if (event.key === 'ArrowUp') {
            event.preventDefault();
            setActivePersonOption(activePersonIndex < 0 ? historyPersonOptions.children.length - 1 : activePersonIndex - 1);
        } else if (event.key === 'Enter') {
            event.preventDefault();
            const options = historyPersonOptions.children;
            const target = options[activePersonIndex] || options[0];
            if (target) selectHistoryPerson(target.dataset.value);
        } else if (event.key === 'Escape') {
            event.preventDefault();
            setPersonMenuOpen(false, { focusTrigger: true });
        }
    });
    historyPersonMenu.addEventListener('keydown', event => {
        if (event.key !== 'Escape') return;
        event.preventDefault();
        setPersonMenuOpen(false, { focusTrigger: true });
    });
    historyPersonField.addEventListener('focusout', event => {
        if (!historyPersonMenu.hidden && !historyPersonField.contains(event.relatedTarget)) {
            setPersonMenuOpen(false);
        }
    });
    document.addEventListener('pointerdown', event => {
        if (!historyPersonMenu.hidden && !historyPersonField.contains(event.target)) {
            setPersonMenuOpen(false);
        }
    });
    for (const id of ['tool', 'type', 'status', 'period', 'order', 'size']) {
        byId(`team-history-${id}`).addEventListener('change', () => loadHistory(1));
    }
    for (const button of document.querySelectorAll('[data-history-view]')) {
        button.addEventListener('click', () => {
            generationHistory.view = button.dataset.historyView;
            localStorage.setItem('orange_team_history_view', generationHistory.view);
            renderHistory();
        });
    }
    byId('team-account-search').addEventListener('input', () => changeDirectoryFilters(180));
    for (const id of ['team-account-team', 'team-account-role', 'team-account-state']) {
        byId(id).addEventListener('change', () => changeDirectoryFilters());
    }
    const sortButtons = byId('team-management').querySelectorAll('[data-sort]');
    for (const button of sortButtons) {
        bindAction(button, async () => {
            const sort = button.dataset.sort;
            directory.descending = directory.sort === sort ? !directory.descending : ['date', 'generations'].includes(sort);
            directory.sort = sort;
            directory.page = 1;
            for (const other of sortButtons) other.closest('th').removeAttribute('aria-sort');
            button.closest('th').setAttribute('aria-sort', directory.descending ? 'descending' : 'ascending');
            await loadDirectory();
        });
    }
    byId('team-page-size').addEventListener('change', () => {
        loadDirectory(1).catch(error => notice(error.message));
    });
    byId('team-previous-page').addEventListener('click', () => {
        loadDirectory(Math.max(1, directory.page - 1)).catch(error => notice(error.message));
    });
    byId('team-next-page').addEventListener('click', () => {
        loadDirectory(directory.page + 1).catch(error => notice(error.message));
    });
    byId('team-select-page').addEventListener('change', event => {
        for (const user of directory.accounts) {
            if (event.target.checked) selected.add(user.id);
            else selected.delete(user.id);
        }
        updateSelection();
    });
    bindAction(byId('team-select-matches'), async () => {
        const filterKey = directoryFilters().toString();
        const params = new URLSearchParams(filterKey);
        params.set('selection', 'true');
        const { ids } = await api(`/api/team/accounts?${params}`);
        if (filterKey !== directoryFilters().toString()) return;
        selected.clear();
        for (const id of ids) selected.add(id);
        updateSelection();
    });
    byId('team-clear-selection').addEventListener('click', () => {
        selected.clear();
        updateSelection();
    });
    byId('team-open-memberships').addEventListener('click', openMemberships);
    byId('team-memberships-action').addEventListener('change', updateMembershipAction);
    byId('team-new-group').addEventListener('click', () => openGroup());
    byId('team-group-policy').addEventListener('change', event => {
        byId('team-group-tool-field').hidden = event.target.value !== 'selected';
    });
    bindAction(byId('team-remove-group'), async () => {
        const group = editingGroup;
        if (!window.confirm(`Delete ${group.name}? Members without another team will inherit all tools available in Team Generate.`)) return;
        await api(`/api/team/groups/${encodeURIComponent(group.id)}`, 'DELETE');
        byId('team-group-dialog').close();
        await loadDirectoryAndTeams().catch(error => notice(error.message));
    });
    byId('team-profile-tools').addEventListener('click', openUserTools);
    byId('team-open-add').addEventListener('click', () => {
        const panel = byId('team-add-dialog');
        notice('', panel.querySelector('[role="alert"]'));
        panel.showModal();
    });
    byId('team-add-dialog').addEventListener('close', () => byId('team-add-user').reset());
    function updateInviteHelp() {
        const authMethod = byId('team-invite-auth');
        byId('team-invite-auth-help').textContent = !authMethod.disabled && authMethod.value === 'oidc'
            ? 'Share this one-time link directly with the recipient. They’ll sign in with an organization account before it expires.'
            : 'Anyone with the link can choose a username and password before it expires.';
    }
    byId('team-invite-auth').addEventListener('change', updateInviteHelp);
    byId('team-open-invite').addEventListener('click', () => {
        const panel = byId('team-invite-dialog');
        const expires = new Date(Date.now() + 24 * 60 * 60 * 1000);
        const localExpiry = new Date(expires.getTime() - expires.getTimezoneOffset() * 60 * 1000);
        byId('team-invite-expiry').value = localExpiry.toISOString().slice(0, 16);
        notice('', panel.querySelector('[role="alert"]'));
        panel.showModal();
    });
    bindAction(byId('team-profile-refresh'), loadProfile);
    bindAction(byId('team-profile-reset'), () => {
        const kind = profile.user.oidc_only ? 'organization sign-in' : 'password';
        if (!window.confirm(`Reset ${kind} for ${profile.user.handle}? Active sessions will be signed out until they accept the new link.`)) return;
        return changeMember({ reset: true },
            profile.user.oidc_only ? 'Organization sign-in link created.' : 'Password reset link created.');
    });
    bindAction(byId('team-profile-enable'), () => {
        const enabled = !profile.user.enabled;
        if (!enabled && !window.confirm(`Disable ${profile.user.handle}? This signs them out immediately and blocks sign-in until re-enabled.`)) return;
        return changeMember({ enabled }, enabled ? 'Account enabled.' : 'Account disabled.');
    });
    bindAction(byId('team-profile-remove'), removeMember);
    byId('team-copy').addEventListener('click', async () => {
        const input = byId('team-invitation-link');
        input.select();
        try {
            await navigator.clipboard.writeText(input.value);
            byId('team-copy').textContent = 'Copied';
        } catch {
            notice('Copy the selected link to share it.', linkDialog.querySelector('[role="alert"]'));
        }
    });
    linkDialog.addEventListener('close', () => {
        byId('team-invitation-link').value = '';
        if (signOutAfterLink) leaveTeam();
    });
    bindForm(byId('team-login'), async values => {
        const { role } = await api('/api/team/login', 'POST', values);
        if (role === 'member') location.replace('/');
        else location.reload();
    });
    bindForm(byId('team-oidc-account-form'), async values => {
        byId('team-oidc-feedback').textContent = '';
        if (oidcLinked) {
            await api('/api/team/oidc/unlink', 'POST', values);
            renderOidcAccount(false);
            byId('team-oidc-feedback').textContent = 'Organization account unlinked.';
        } else {
            const { authorization_url: authorizationUrl } = await api('/api/team/oidc/link', 'POST', values);
            location.assign(authorizationUrl);
        }
        byId('team-oidc-password').value = '';
    });
    bindForm(byId('team-accept'), async ({ password, handle }) => {
        if (oidcInvite(inviteToken)) {
            const { authorization_url: authorizationUrl } = await api('/api/team/oidc/invite', 'POST', { token: inviteToken, handle });
            location.assign(authorizationUrl);
            return;
        }
        const { role } = await api('/api/team/accept-invitation', 'POST', { token: inviteToken, password, handle });
        location.replace(role === 'member' ? '/' : '/team');
    });
    bindForm(byId('team-add-user'), async values => {
        const status = byId('team-account-status');
        status.textContent = '';
        const user = await api('/api/team/users', 'POST', values);
        byId('team-add-dialog').close();
        status.textContent = `Added ${user.handle}.`;
        await loadDirectory().catch(error => notice(error.message));
    });
    bindForm(byId('team-invite'), async ({ role, expires, auth }) => {
        const expiryTime = new Date(expires).getTime();
        if (!Number.isFinite(expiryTime) || expiryTime <= Date.now()) {
            throw new Error('Choose an expiration time in the future.');
        }
        const oidcOnly = auth === 'oidc';
        const invitation = await api('/api/team/invitations', 'POST', { role, expires: Math.floor(expiryTime / 1000), oidc_only: oidcOnly });
        byId('team-invite-dialog').close();
        showInvitation(invitation, oidcOnly ? 'Organization sign-in link' : 'Reusable invite link');
    });
    bindForm(byId('team-profile-budget'), async ({ usd }) => {
        await api(`/api/team/budgets/members/${encodeURIComponent(currentProfileId())}`, 'PUT', { usd: usd.trim() || null });
        await loadProfile();
        byId('team-profile-feedback').textContent = 'Monthly API budget saved.';
    });
    bindForm(byId('team-profile-role-form'), ({ role }) => changeMember({ role }, 'Role saved.'));
    bindForm(byId('team-profile-generation-deletion'), async () => {
        const enabled = byId('team-profile-generation-delete').checked;
        await api(`/api/team/users/${encodeURIComponent(currentProfileId())}/generation-deletion`, 'PUT', { enabled });
        byId('team-profile-feedback').textContent = enabled ? 'Generation history deletion allowed.' : 'Generation history deletion disabled.';
    });
    bindForm(byId('team-group-form'), async ({ name, policy }) => {
        const selections = new FormData(byId('team-group-form'));
        const restricted = policy === 'selected';
        const endpoint = '/api/team/groups';
        const group = editingGroup;
        await api(group ? `${endpoint}/${encodeURIComponent(group.id)}` : endpoint, group ? 'PUT' : 'POST', {
            name, restricted, tool_ids: restricted ? selections.getAll('tools') : [],
        });
        byId('team-group-dialog').close();
        await loadDirectoryAndTeams().catch(error => notice(error.message));
    });
    bindForm(byId('team-memberships-form'), async values => {
        const user_ids = [...selected];
        const { updated } = await api('/api/team/memberships', 'PUT', { ...values, user_ids });
        byId('team-memberships-dialog').close();
        selected.clear();
        byId('team-account-status').textContent = `Updated ${updated.toLocaleString()} of ${user_ids.length.toLocaleString()} selected accounts.`;
        await loadDirectoryAndTeams().catch(error => notice(error.message));
    });
    bindForm(byId('team-user-tools-form'), async values => {
        const overrides = Object.fromEntries(Object.entries(values).filter(([, mode]) => mode !== 'inherit'));
        await api(`/api/team/users/${encodeURIComponent(currentProfileId())}/tools`, 'PUT', { overrides });
        byId('team-user-tools-dialog').close();
        await loadProfile().catch(error => notice(error.message));
        byId('team-profile-feedback').textContent = 'Tool access saved.';
    });
    bindForm(byId('team-workspace'), async ({ usd }) => {
        await api('/api/team/budgets/workspace', 'PUT', { usd: usd.trim() });
        await loadSpend();
    });
    window.addEventListener('hashchange', showIncomingInvitation);
    init().catch(error => notice(error.message));
})();
