(() => {
    const element = (tag, text = '') => {
        const node = document.createElement(tag);
        node.textContent = text;
        return node;
    };
    const statusLabel = status => {
        const text = (status || 'unknown').replaceAll('_', ' ');
        return text[0].toUpperCase() + text.slice(1);
    };

    function createViewer(dialog, request, onChange) {
        const title = dialog.querySelector('#team-result-title');
        const content = dialog.querySelector('#team-result-content');
        let stream;
        let view = 0;

        function stopStream() {
            stream?.close();
            stream = null;
        }

        async function showOutput(job, currentView, prefix = '/api') {
            const query = new URLSearchParams({ prompt_id: job.id, type: job.output_type });
            const output = await request(`${prefix}/outputs?${query}`);
            if (!dialog.open || view !== currentView) return;
            if (job.output_type === 'text') {
                content.replaceChildren(element('pre', output.text || 'No text result is available.'));
                return;
            }
            content.replaceChildren();
            for (const [index, item] of (output.items || []).entries()) {
                query.set('index', index);
                const source = `${prefix}/output?${query}`;
                const media = element({ image: 'img', video: 'video', audio: 'audio' }[job.output_type] || 'img');
                if (media.tagName === 'IMG') media.alt = `Result ${index + 1}`;
                else media.controls = true;
                media.src = source;
                const download = element('a');
                download.className = 'orange-history-download';
                download.href = source;
                download.download = item.filename || `result-${index + 1}`;
                const icon = element('i');
                icon.dataset.lucide = 'download';
                icon.setAttribute('aria-hidden', 'true');
                download.append(icon, element('span', 'Download result'));
                content.append(media, download);
            }
            if (!content.children.length) content.textContent = 'No media result is available.';
            else window.lucide?.createIcons({ attrs: { 'aria-hidden': 'true' } });
        }

        function track(job, currentView) {
            stopStream();
            content.textContent = 'Checking generation…';
            const query = new URLSearchParams({ prompt_id: job.id, client_id: job.id, tool_id: job.tool_id });
            const source = new EventSource(`/api/status?${query}`);
            stream = source;
            source.onmessage = async event => {
                if (stream !== source) return;
                let update;
                try { update = JSON.parse(event.data); } catch { return; }
                if (update.status === 'preview') return;
                content.textContent = update.detail || update.message || statusLabel(update.status);
                if (update.status !== 'completed' && update.status !== 'error') return;
                stopStream();
                if (update.retry_delivery) {
                    const retry = element('button', 'Retry delivery');
                    retry.type = 'button';
                    retry.addEventListener('click', async () => {
                        retry.disabled = true;
                        try {
                            await request(`/api/jobs/${encodeURIComponent(job.id)}/retry-download`, 'POST');
                            if (dialog.open && view === currentView) track(job, currentView);
                        } catch (error) {
                            if (dialog.open && view === currentView) content.prepend(element('p', error.message));
                        } finally {
                            retry.disabled = false;
                        }
                    });
                    content.append(retry);
                }
                try {
                    if (update.status === 'completed') await showOutput(job, currentView);
                    await onChange();
                } catch (error) {
                    if (dialog.open && view === currentView) content.textContent = error.message;
                }
            };
            source.onerror = () => {
                if (stream !== source) return;
                stopStream();
                content.textContent = 'Unable to connect. Refresh your generations and try again.';
            };
        }

        dialog.addEventListener('close', () => {
            view += 1;
            stopStream();
            content.replaceChildren();
        });

        return async (job, heading = job.tool_id, prefix) => {
            const currentView = ++view;
            title.textContent = heading;
            content.textContent = 'Loading result…';
            dialog.showModal();
            try {
                if (job.status === 'completed') await showOutput(job, currentView, prefix);
                else track(job, currentView);
            } catch (error) {
                if (dialog.open && view === currentView) content.textContent = error.message;
            }
        };
    }

    function mediaIcon(type) {
        const icon = element('i');
        icon.dataset.lucide = { image: 'image', video: 'film', audio: 'music', text: 'file-text' }[type] || 'file';
        icon.setAttribute('aria-hidden', 'true');
        return icon;
    }

    function thumbnailUrl(job) {
        return `/api/team/generations/${encodeURIComponent(job.id)}/thumbnail`;
    }

    function outputUrl(job, prefix) {
        return `${prefix}/output?${new URLSearchParams({ prompt_id: job.id, type: job.output_type })}`;
    }

    const imageUrls = new WeakMap();
    const activeBlobUrls = new Set();

    function revokeBlobUrl(url) {
        if (!url) return;
        URL.revokeObjectURL(url);
        activeBlobUrls.delete(url);
    }

    function revokeImages(images) {
        for (const image of images || []) {
            if (!image) continue;
            const url = imageUrls.get(image);
            if (url) {
                revokeBlobUrl(url);
                imageUrls.delete(image);
            }
        }
    }

    window.addEventListener('pagehide', () => {
        for (const url of [...activeBlobUrls]) revokeBlobUrl(url);
    });

    async function loadImage(url, signal) {
        const response = await fetch(url, { signal, cache: 'no-store' });
        if (!response.ok) return null;
        const source = URL.createObjectURL(await response.blob());
        activeBlobUrls.add(source);
        const image = new Image();
        image.alt = '';
        image.src = source;
        try {
            await image.decode();
            imageUrls.set(image, source);
            return image;
        } catch {
            revokeBlobUrl(source);
            return null;
        }
    }

    async function checkOutput(job, signal, prefix = '/api') {
        if (job.status !== 'completed' || !job.trackable) return null;
        try {
            if (job.output_type !== 'image') {
                const response = await fetch(outputUrl(job, prefix), {
                    signal, cache: 'no-store', headers: { Range: 'bytes=0-0' },
                });
                await response.body?.cancel();
                return response.ok ? { job } : null;
            }

            const preview = prefix === '/api' ? thumbnailUrl(job) : `${prefix}/thumbnail?${new URLSearchParams({ prompt_id: job.id })}`;
            const image = await loadImage(preview, signal) || await loadImage(outputUrl(job, prefix), signal);
            return image ? { job, image } : null;
        } catch {
            return null;
        }
    }

    window.OrangeTeamHistory = { createViewer, checkOutput, mediaIcon, revokeImages };

    const history = document.getElementById('generate-history');
    if (!history) return;
    const summary = history.querySelector('summary');
    const list = document.getElementById('generate-history-list');
    const feedback = document.getElementById('generate-history-feedback');
    const previous = document.getElementById('generate-history-prev');
    const next = document.getElementById('generate-history-next');
    const refresh = document.getElementById('generate-history-refresh');
    const strip = list.parentElement;
    let search;
    let start = 0;
    let pageSize = 1;
    let selectedId;

    async function request(path, signal) {
        const response = await fetch(path, { signal });
        if (response.status === 401) {
            location.replace('/team');
            const error = new Error('Sign in to continue.');
            error.name = 'AbortError';
            throw error;
        }
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || 'Could not load generation history.');
        return data;
    }

    async function openJob(job) {
        const current = search;
        try {
            await window.OrangeGeneration.openSavedResult(job);
        } catch (error) {
            if (error.name === 'AbortError' || current !== search || !history.open) return;
            if (error.status !== 404) {
                feedback.textContent = error.message;
                return;
            }
            const restoreFocus = document.activeElement?.dataset.jobId === job.id;
            current.available = current.available.filter(result => result.job.id !== job.id);
            renderPage();
            if (restoreFocus) (list.querySelector('button') || summary).focus({ preventScroll: true });
            await fillPage(current);
        }
    }

    function makeTile({ job, image }) {
        const row = element('li');
        const card = element('button');
        const name = window.OrangeGeneration?.toolName(job.tool_id) || job.tool_id;
        const date = new Date(job.created * 1000);
        const type = statusLabel(job.output_type);
        const label = `${name}, ${date.toLocaleString()}, ${type}`;
        card.className = 'orange-history-tile';
        card.title = label;
        if (image) card.append(image);
        else card.append(mediaIcon(job.output_type), element('span', type));
        card.type = 'button';
        card.setAttribute('aria-label', label);
        card.setAttribute('aria-pressed', String(job.id === selectedId));
        card.dataset.jobId = job.id;
        card.addEventListener('click', () => openJob(job));
        row.append(card);
        return row;
    }

    function renderPage() {
        const available = search?.available || [];
        start = Math.min(start, Math.max(0, Math.ceil(available.length / pageSize) - 1) * pageSize);
        const focusedId = list.contains(document.activeElement) ? document.activeElement.dataset.jobId : null;
        strip.style.setProperty('--history-columns', pageSize);
        list.replaceChildren(...available.slice(start, start + pageSize).map(makeTile));
        if (focusedId) {
            list.querySelector(`button[data-job-id="${CSS.escape(focusedId)}"]`)?.focus({ preventScroll: true });
        }
        previous.disabled = start === 0;
        next.disabled = start + pageSize >= available.length;
        if (window.lucide) lucide.createIcons({ attrs: { 'aria-hidden': 'true' } });
    }

    async function fillPage(current = search) {
        if (!current?.candidates || current.checking) return;
        const { candidates, controller } = current;
        current.checking = true;
        list.setAttribute('aria-busy', 'true');
        feedback.textContent = list.children.length ? '' : 'Loading saved results…';
        while (!controller.signal.aborted && current.offset < candidates.length && current.available.length <= start + pageSize) {
            const batch = candidates.slice(current.offset, current.offset + 6);
            const results = await Promise.all(batch.map(job => checkOutput(job, controller.signal)));
            if (controller.signal.aborted) return;
            current.offset += batch.length;
            current.available.push(...results.filter(Boolean));
            if (results.some(Boolean)) {
                renderPage();
                feedback.textContent = '';
            }
        }
        current.checking = false;
        list.setAttribute('aria-busy', 'false');
        feedback.textContent = current.available.length ? '' : 'No saved results available.';
    }

    async function load() {
        search?.controller.abort();
        revokeImages(search?.available.map(result => result.image));
        if (!history.open) {
            search = null;
            return;
        }
        const controller = new AbortController();
        const current = { controller, available: [], offset: 0 };
        search = current;
        start = 0;
        renderPage();
        list.setAttribute('aria-busy', 'true');
        feedback.textContent = 'Loading saved results…';
        try {
            const data = await request('/api/team/generations?status=completed&page=1&page_size=100', controller.signal);
            if (controller.signal.aborted) return;
            current.candidates = data.jobs.filter(job => job.status === 'completed' && job.trackable);
            await fillPage(current);
        } catch (error) {
            if (controller.signal.aborted) return;
            feedback.textContent = error.message;
            list.setAttribute('aria-busy', 'false');
        }
    }

    history.hidden = false;
    renderPage();
    new ResizeObserver(([entry]) => {
        const width = entry.contentRect.width;
        if (!width) return;
        const capacity = Math.min(9, Math.max(1, Math.floor((width + 8) / 76)));
        if (capacity === pageSize) return;
        pageSize = capacity;
        start = Math.floor(start / pageSize) * pageSize;
        renderPage();
        if (history.open) fillPage();
    }).observe(list);
    history.addEventListener('toggle', load);
    document.addEventListener('pointerdown', event => {
        if (!history.open || window.innerWidth <= 640) return;
        const resultLayer = document.getElementById('result-layer');
        if (resultLayer && !resultLayer.classList.contains('hidden')) return;
        if (!history.contains(event.target)) history.open = false;
    });
    history.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || !history.open) return;
        event.preventDefault();
        history.open = false;
        summary.focus({ preventScroll: true });
    });
    refresh.addEventListener('click', load);
    previous.addEventListener('click', () => {
        start -= pageSize;
        renderPage();
    });
    next.addEventListener('click', () => {
        start += pageSize;
        renderPage();
        fillPage();
    });
    document.addEventListener('orange:generation-history-changed', load);
    function selectResult(id) {
        selectedId = id;
        list.querySelectorAll('button[data-job-id]').forEach(button => {
            button.setAttribute('aria-pressed', String(button.dataset.jobId === id));
        });
    }
    document.addEventListener('orange:result-shown', event => selectResult(event.detail.promptId));
    document.addEventListener('orange:result-closed', () => selectResult(null));
})();
