(() => {
    const resultLayer = document.getElementById('result-layer');
    const actionRow = document.getElementById('result-actions-bar');
    const downloadButton = document.getElementById('download-btn');
    if (!resultLayer || !actionRow || !downloadButton) return;

    const promptCard = document.createElement('div');
    promptCard.id = 'result-prompt-card';
    promptCard.className = 'hidden w-full max-w-2xl bg-zinc-950/45 border border-zinc-800 rounded-xl';
    promptCard.innerHTML = `<div class="flex items-center gap-2 text-zinc-500 mb-1">
        <i data-lucide="message-square-text" class="w-4 h-4 text-orange-500" aria-hidden="true"></i>
        <span class="text-[10px] font-bold uppercase tracking-widest">Prompt</span>
    </div><div class="text-sm text-zinc-300 leading-snug whitespace-pre-wrap break-words min-h-0 overflow-y-auto"></div>`;
    const promptText = promptCard.lastElementChild;
    resultLayer.insertBefore(promptCard, document.getElementById('output-text-container'));

    const outputGallery = document.createElement('section');
    outputGallery.id = 'multi-output-gallery';
    outputGallery.className = 'hidden w-full max-w-2xl';
    outputGallery.setAttribute('aria-label', 'Generation outputs');
    const galleryFiles = document.createElement('div');
    galleryFiles.className = 'output-gallery-files';
    outputGallery.append(galleryFiles);
    resultLayer.insertBefore(outputGallery, promptCard);

    const regenerateButton = document.createElement('button');
    regenerateButton.id = 'regenerate-btn';
    regenerateButton.type = 'button';
    regenerateButton.className = 'hidden bg-orange-950/50 border border-orange-800/50 text-orange-300 font-medium hover:bg-orange-900/50 hover:text-orange-200 transition-colors flex items-center gap-2';
    regenerateButton.innerHTML = '<i data-lucide="refresh-cw" aria-hidden="true"></i> Regenerate';
    regenerateButton.addEventListener('click', () => resultLayer.dispatchEvent(new Event('orange:regenerate-result')));
    actionRow.insertBefore(regenerateButton, downloadButton);

    let galleryRequest;

    function makeOutputButton(item, promptId, type) {
        const button = document.createElement('button');
        button.type = 'button';
        const src = `/api/media?${new URLSearchParams({ prompt_id: promptId, type, index: item.index })}`;
        const label = `View output ${item.index + 1}`;
        button.title = item.filename ? `${label} (${item.filename})` : label;
        button.setAttribute('aria-label', label);
        button.setAttribute('aria-pressed', String(item.index === 0));
        button.className = 'output-gallery-item relative grid place-items-center overflow-hidden rounded-lg border border-zinc-700 bg-zinc-950 text-zinc-400 hover:border-orange-500 hover:text-orange-400';

        if (item.media_type?.startsWith('image/')) {
            const image = document.createElement('img');
            image.src = src;
            image.alt = '';
            image.loading = 'lazy';
            image.className = 'absolute inset-0 w-full h-full object-cover';
            button.append(image);
        } else if (item.media_type?.startsWith('video/')) {
            const video = document.createElement('video');
            video.src = src;
            video.muted = true;
            video.loop = true;
            video.playsInline = true;
            video.preload = 'metadata';
            video.className = 'absolute inset-0 w-full h-full object-cover';
            button.addEventListener('mouseenter', () => video.play().catch(() => {}));
            button.addEventListener('mouseleave', () => video.pause());
            button.append(video);
        } else {
            const icon = document.createElement('i');
            icon.dataset.lucide = item.media_type?.startsWith('audio/') ? 'music' : 'file';
            icon.setAttribute('aria-hidden', 'true');
            icon.className = 'relative w-5 h-5';
            button.append(icon);
        }
        button.addEventListener('click', () => {
            for (const other of galleryFiles.querySelectorAll('.output-gallery-item')) {
                other.setAttribute('aria-pressed', String(other === button));
            }
            resultLayer.dispatchEvent(new CustomEvent('orange:select-output', {
                detail: { promptId, outputType: type, index: item.index, filename: item.filename },
            }));
        });
        return button;
    }

    function resetGallery() {
        galleryRequest?.abort();
        outputGallery.classList.add('hidden');
        galleryFiles.replaceChildren();
    }

    async function renderOutputGallery(promptId, outputType) {
        resetGallery();
        if (outputType === 'text') return;
        galleryRequest = new AbortController();
        const { signal } = galleryRequest;
        try {
            const query = new URLSearchParams({ prompt_id: promptId, type: outputType });
            const response = await fetch(`/api/outputs?${query}`, { signal });
            if (!response.ok) return;
            const { items } = await response.json();
            if (signal.aborted || !Array.isArray(items) || items.length <= 1) return;
            galleryFiles.replaceChildren(...items.map(item => makeOutputButton(item, promptId, outputType)));
            outputGallery.classList.remove('hidden');
            window.lucide?.createIcons();
        } catch {
            // The primary result is already available if listing extra files fails.
        }
    }

    document.addEventListener('orange:result-shown', ({ detail }) => {
        promptText.textContent = detail.prompt || '';
        promptCard.classList.toggle('hidden', !detail.prompt);
        regenerateButton.classList.toggle('hidden', !detail.canRegenerate);
        renderOutputGallery(detail.promptId, detail.outputType);
    });
    document.addEventListener('orange:result-closed', resetGallery);

    for (const id of ['preview-img', 'preview-img2']) {
        const image = document.getElementById(id);
        if (!image) continue;
        new MutationObserver(mutations => {
            for (const { oldValue } of mutations) {
                if (oldValue?.startsWith('blob:') && oldValue !== image.getAttribute('src')) URL.revokeObjectURL(oldValue);
            }
        }).observe(image, { attributeFilter: ['src'], attributeOldValue: true });
    }

    window.lucide?.createIcons();
})();
