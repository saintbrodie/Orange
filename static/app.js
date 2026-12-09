document.addEventListener("DOMContentLoaded", () => {
    lucide.createIcons();

    const configUrl = '/api/workflows';
    let config = null;
    let selectedToolId = null;
    let selectedAspectRatio = null;
    let selectedImageFile = null;
    let selectedImage2File = null;
    let secondImageRequired = false;
    let optionalReference = false;
    let currentOutputType = 'image';
    let lastResultBlob = null;
    let resultUrl;
    let viewedResult = null;
    let historyRequest;
    let activeEventSource = null;
    const recentRecipes = new Map();
    let wavesurfer = null;

    // DOM Elements
    const uiContainer = document.getElementById('ui-container');
    const generatingLayer = document.getElementById('generating-layer');
    const resultLayer = document.getElementById('result-layer');

    const toolTabs = document.getElementById('tool-tabs');
    const aspectRatios = document.getElementById('aspect-ratios');
    
    const promptContainer = document.getElementById('prompt-container');
    const promptInput = document.getElementById('prompt-input');
    const enhancePromptBtn = document.getElementById('enhance-prompt-btn');
    
    const imageUploadContainer = document.getElementById('image-upload-container');
    const image1Box = document.getElementById('image1-box');
    const image2Box = document.getElementById('image2-box');

    const dropzone = document.getElementById('dropzone');
    const imageInput = document.getElementById('image-input');
    const imagePreview = document.getElementById('image-preview');
    const previewImg = document.getElementById('preview-img');
    const clearImageBtn = document.getElementById('clear-image-btn');

    const dropzone2 = document.getElementById('dropzone2');
    const image2Input = document.getElementById('image2-input');
    const image2Preview = document.getElementById('image2-preview');
    const previewImg2 = document.getElementById('preview-img2');
    const clearImage2Btn = document.getElementById('clear-image2-btn');
    const addReferenceBtn = document.getElementById('add-reference-btn');

    const aspectRatioContainer = document.getElementById('aspect-ratio-container');
    const generateBtn = document.getElementById('generate-btn');
    const queueStatus = document.getElementById('queue-status');
    const resultImage = document.getElementById('result-image');
    const resultVideo = document.getElementById('result-video');
    const resultAudio = document.getElementById('result-audio');
    const audioUI = document.getElementById('audio-ui');
    const backBtn = document.getElementById('back-btn');
    const useAsInputBtn = document.getElementById('use-as-input-btn');
    const modifyBtn = document.getElementById('modify-btn');
    const downloadBtn = document.getElementById('download-btn');
    const downloadBtnText = document.getElementById('download-btn-text');
    const outputTextContainer = document.getElementById('output-text-container');
    const outputTextDisplay = document.getElementById('output-text-display');
    const copyTextBtn = document.getElementById('copy-text-btn');
    const errorBanner = document.getElementById('error-banner');
    const errorMessage = document.getElementById('error-message');
    const retryDownloadBtn = document.getElementById('retry-download-btn');
    const errorActionLink = document.getElementById('error-action-link');
    const teamBudgetHint = document.getElementById('team-budget-hint');
    const cancelGeneratingBtn = document.getElementById('cancel-generating-btn');

    // Init
    generateBtn.disabled = true;
    const toolsLoaded = fetch(configUrl).then(res => {
        if (!res.ok) throw new Error('Could not load tools.');
        return res.json();
    }).then(data => {
        config = data;
        renderTools();
        if (!config.tools.length) {
            aiStatusText.innerText = 'No tools available';
            generateBtn.classList.add('opacity-50', 'cursor-not-allowed');
            showError('No generation tools are available.');
            return;
        }
        selectTool(config.tools[0].id);
    }).catch(err => {
        showError("Failed to load tools.");
    });

    function renderTools() {
        toolTabs.innerHTML = '';
        config.tools.forEach(tool => {
            const btn = document.createElement('button');
            const isActive = tool.id === selectedToolId;
            if (isActive) btn.setAttribute('aria-current', 'true');
            btn.className = `w-full text-left px-4 py-3 rounded-xl text-sm font-medium transition-all border flex items-center justify-between group ${
                isActive 
                ? 'bg-orange-500/10 border-orange-500/30 text-orange-400' 
                : 'bg-zinc-900 border-zinc-800 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200'
            }`;
            
            // Choose icon based on output type
            let iconName = 'chevron-right';
            
            const nameSpan = document.createElement('span');
            nameSpan.textContent = tool.name || tool.id;
            const icon = document.createElement('i');
            icon.setAttribute('data-lucide', iconName);
            icon.className = `w-4 h-4 opacity-50 ${isActive ? 'text-orange-400 opacity-100' : 'group-hover:opacity-100'}`;
            btn.append(nameSpan, icon);
            
            btn.onclick = () => {
                if (!generatingLayer.classList.contains('hidden')) return;
                historyRequest?.abort();
                if (!resultLayer.classList.contains('hidden')) goBackToForm();
                selectTool(tool.id);
            };
            toolTabs.appendChild(btn);
        });
        lucide.createIcons();
    }

    function renderAspectRatios() {
        aspectRatios.innerHTML = '';
        if(!config || !selectedToolId) return;
        const tool = config.tools.find(t => t.id === selectedToolId);
        let ratiosObj = config.aspectRatios || {};
        if(tool && tool.aspectRatios) {
            ratiosObj = tool.aspectRatios;
        }
        
        const ratios = Object.keys(ratiosObj);
        if(ratios.length === 0) return;

        if(!selectedAspectRatio || !ratios.includes(selectedAspectRatio)) {
            selectedAspectRatio = ratios[0];
        }

        ratios.forEach(ratio => {
            const option = new Option(ratio, ratio);
            if (tool.outputScale) {
                const size = ratiosObj[ratio];
                option.textContent += ` (${size.width * tool.outputScale}×${size.height * tool.outputScale})`;
            }
            aspectRatios.appendChild(option);
        });
        aspectRatios.value = selectedAspectRatio;
    }

    aspectRatios.addEventListener('change', () => { selectedAspectRatio = aspectRatios.value; });

    function selectTool(toolId) {
        if (selectedToolId !== toolId) errorBanner.classList.add('hidden');
        selectedToolId = toolId;
        renderTools();
        renderAspectRatios();
        
        const tool = config.tools.find(t => t.id === toolId);
        if(!tool) return;

        // Track output type
        currentOutputType = tool.outputType || 'image';

        const mapping = tool.nodeMapping;
        
        const sourceLabel = mapping.image || !tool.firstFrame ? 'Source image' : tool.provider ? 'Reference image (optional)' : 'First frame (optional)';
        document.getElementById('image1-label').textContent = sourceLabel;
        const sourceName = sourceLabel.replace(' (optional)', '').toLowerCase();
        previewImg.alt = `Selected ${sourceName}`;
        clearImageBtn.setAttribute('aria-label', `Remove ${sourceName}`);
        secondImageRequired = Boolean(mapping.image2);
        optionalReference = Boolean(tool.optionalReference && !secondImageRequired);
        const secondLabel = optionalReference ? 'Reference image' : 'Second image';
        document.getElementById('image2-label').textContent = secondLabel;
        previewImg2.alt = `Selected ${secondLabel.toLowerCase()}`;
        clearImage2Btn.setAttribute('aria-label', `Remove ${secondLabel.toLowerCase()}`);
        const durationContainer = document.getElementById('duration-container');
        const durationInput = document.getElementById('duration-input');
        durationContainer.classList.toggle('hidden', !tool.duration);
        durationInput.replaceChildren();
        if (tool.duration) {
            tool.duration.options.forEach(seconds => {
                const option = document.createElement('option');
                option.value = String(seconds);
                option.textContent = `${seconds} seconds`;
                durationInput.appendChild(option);
            });
            durationInput.value = String(tool.duration.default);
        }
        const resolutionContainer = document.getElementById('resolution-container');
        const resolutionInput = document.getElementById('resolution-input');
        resolutionContainer.classList.toggle('hidden', !tool.resolution || tool.resolution.options.length < 2);
        resolutionInput.replaceChildren();
        for (const value of tool.resolution?.options || []) {
            const option = document.createElement('option');
            option.value = value;
            option.textContent = value;
            resolutionInput.appendChild(option);
        }
        if (tool.resolution) resolutionInput.value = tool.resolution.default;

        const hasSourceInput = Boolean(mapping.image || tool.firstFrame);
        image1Box.classList.toggle('hidden', !hasSourceInput);
        if (!hasSourceInput) clearImage();
        if (!secondImageRequired && !optionalReference) clearImage2();
        else syncReferenceInput();

        // Prompt
        if(mapping.prompt) {
            promptContainer.classList.remove('hidden');
            
            const toolEnhance = tool.promptEnhance || {};
            const isToolEnabled = toolEnhance.enabled !== false;
            
            if (config.llmEnabled && isToolEnabled) {
                enhancePromptBtn.classList.remove('hidden');
            } else {
                enhancePromptBtn.classList.add('hidden');
            }
        } else {
            promptContainer.classList.add('hidden');
            enhancePromptBtn.classList.add('hidden');
        }

        // Aspect Ratio
        if(mapping.width && mapping.height) {
            aspectRatioContainer.classList.remove('hidden');
        } else {
            aspectRatioContainer.classList.add('hidden');
        }

        updateBudgetHint(tool);
        checkAiStatus();
    }

    function formatMicrosUsd(micros) {
        return new Intl.NumberFormat(undefined, { style: 'currency', currency: 'USD', maximumFractionDigits: 4 }).format(micros / 1e6);
    }

    function updateBudgetHint(tool) {
        if (!teamBudgetHint) return;
        const budget = config?.teamBudget;
        if (!budget || !tool || (tool.provider || 'comfyui') === 'comfyui') {
            teamBudgetHint.classList.add('hidden');
            teamBudgetHint.textContent = '';
            return;
        }
        teamBudgetHint.classList.remove('hidden');
        if (tool.needsEstimate) {
            teamBudgetHint.textContent = budget.role === 'owner'
                ? 'Set a cost estimate under Team → Cloud tool estimates before generating.'
                : 'Needs a cost estimate from a Team owner before generating.';
            return;
        }
        teamBudgetHint.textContent = `Est. ${formatMicrosUsd(tool.estimateMicros)} · ${formatMicrosUsd(budget.remainingMicros)} left this month`;
    }

    promptInput.addEventListener('keydown', event => {
        if ((event.metaKey || event.ctrlKey) && event.key === 'Enter' && !generateBtn.disabled) {
            event.preventDefault();
            generateBtn.click();
        }
    });

    cancelGeneratingBtn?.addEventListener('click', () => {
        if (activeEventSource) {
            activeEventSource.close();
            activeEventSource = null;
        }
        generatingLayer.classList.add('hidden');
        generatingLayer.classList.remove('flex');
        uiContainer.classList.remove('hidden');
        checkAiStatus();
        if (!promptContainer.classList.contains('hidden')) promptInput.focus({ preventScroll: true });
        else generateBtn.focus({ preventScroll: true });
    });

    // Prompt Enhancement Logic
    if (enhancePromptBtn) {
        enhancePromptBtn.addEventListener('click', async (e) => {
            e.preventDefault();
            errorBanner.classList.add('hidden');
            
            const originalText = promptInput.value.trim();
            if (!originalText) {
                showError("Please enter a short prompt to enhance.");
                return;
            }

            // Enter loading state
            enhancePromptBtn.disabled = true;
            enhancePromptBtn.classList.add('opacity-50', 'cursor-not-allowed');
            const originalBtnHTML = enhancePromptBtn.innerHTML;
            enhancePromptBtn.innerHTML = '<i data-lucide="loader-2" class="w-3.5 h-3.5 animate-spin"></i> Enhancing...';
            lucide.createIcons();
            promptInput.disabled = true;
            promptInput.classList.add('opacity-50');

            try {
                const formData = new FormData();
                formData.append('prompt', originalText);
                formData.append('tool_id', selectedToolId);

                const res = await fetch('/api/enhance-prompt', {
                    method: 'POST',
                    body: formData
                });

                if (!res.ok) {
                    const data = await res.json();
                    throw new Error(data.detail || "Failed to enhance prompt");
                }

                const data = await res.json();
                promptInput.value = data.enhanced_prompt;
            } catch (err) {
                showError(err.message || "Failed to connect to LLM server.");
            } finally {
                // Exit loading state
                enhancePromptBtn.disabled = false;
                enhancePromptBtn.classList.remove('opacity-50', 'cursor-not-allowed');
                enhancePromptBtn.innerHTML = originalBtnHTML;
                lucide.createIcons();
                promptInput.disabled = false;
                promptInput.classList.remove('opacity-50');
            }
        });
    }

    function bindUploadButton(button, input, selectImage) {
        button.addEventListener('click', () => input.click());
        button.addEventListener('dragover', event => {
            event.preventDefault();
            button.classList.add('is-dragging');
        });
        button.addEventListener('dragleave', () => button.classList.remove('is-dragging'));
        button.addEventListener('drop', event => {
            event.preventDefault();
            button.classList.remove('is-dragging');
            const file = event.dataTransfer.files[0];
            if (file) selectImage(file);
        });
    }

    bindUploadButton(dropzone, imageInput, handleImageSelected);
    bindUploadButton(dropzone2, image2Input, handleImage2Selected);
    bindUploadButton(addReferenceBtn, image2Input, handleImage2Selected);

    imageInput.addEventListener('change', (e) => {
        if(e.target.files && e.target.files[0]) {
            handleImageSelected(e.target.files[0]);
        }
    });

    function handleImageSelected(file) {
        const hasFocus = document.activeElement === dropzone;
        selectedImageFile = file;
        const url = URL.createObjectURL(file);
        previewImg.src = url;
        dropzone.classList.add('hidden');
        imagePreview.classList.remove('hidden');
        errorBanner.classList.add('hidden');
        if (hasFocus) clearImageBtn.focus({ preventScroll: true });
    }

    function clearImage() {
        selectedImageFile = null;
        imageInput.value = '';
        previewImg.removeAttribute('src');
        imagePreview.classList.add('hidden');
        dropzone.classList.remove('hidden');
    }
    clearImageBtn.addEventListener('click', () => {
        clearImage();
        dropzone.focus({ preventScroll: true });
    });

    function syncReferenceInput() {
        const showReference = secondImageRequired || (optionalReference && Boolean(selectedImage2File));
        const canAddReference = optionalReference && !selectedImage2File;
        image2Box.classList.toggle('hidden', !showReference);
        addReferenceBtn.classList.toggle('hidden', !canAddReference);
        imageUploadContainer.classList.toggle('hidden', image1Box.classList.contains('hidden') && !showReference && !canAddReference);
    }

    image2Input.addEventListener('change', (e) => {
        if(e.target.files && e.target.files[0]) {
            handleImage2Selected(e.target.files[0]);
        }
    });

    function handleImage2Selected(file) {
        const hasFocus = document.activeElement === dropzone2 || document.activeElement === addReferenceBtn;
        selectedImage2File = file;
        const url = URL.createObjectURL(file);
        previewImg2.src = url;
        dropzone2.classList.add('hidden');
        image2Preview.classList.remove('hidden');
        errorBanner.classList.add('hidden');
        syncReferenceInput();
        if (hasFocus) clearImage2Btn.focus({ preventScroll: true });
    }

    function clearImage2() {
        selectedImage2File = null;
        image2Input.value = '';
        previewImg2.removeAttribute('src');
        image2Preview.classList.add('hidden');
        dropzone2.classList.remove('hidden');
        syncReferenceInput();
    }
    clearImage2Btn.addEventListener('click', () => {
        clearImage2();
        (optionalReference ? addReferenceBtn : dropzone2).focus({ preventScroll: true });
    });

    function showError(msg, { actionHref, actionLabel } = {}) {
        retryDownloadBtn.classList.add('hidden');
        if (errorActionLink) {
            if (actionHref && actionLabel) {
                errorActionLink.href = actionHref;
                errorActionLink.textContent = actionLabel;
                errorActionLink.classList.remove('hidden');
            } else {
                errorActionLink.classList.add('hidden');
            }
        }
        errorMessage.innerText = msg;
        errorBanner.classList.remove('hidden');
    }

    // Generation Logic
    generateBtn.addEventListener('click', async () => {
        errorBanner.classList.add('hidden');
        const tool = config.tools.find(t => t.id === selectedToolId);
        
        // Validation
        if(tool.nodeMapping.prompt && !promptInput.value.trim()) {
            return showError("Please enter a prompt.");
        }
        if(tool.nodeMapping.image && !selectedImageFile) {
            return showError("Please upload an image.");
        }
        if(tool.nodeMapping.image2 && !selectedImage2File) {
            return showError("Please upload a second image.");
        }

        // Setup Form Data
        const formData = new FormData();
        formData.append("tool_id", selectedToolId);
        if(tool.nodeMapping.prompt) formData.append("prompt", promptInput.value.trim());
        if(tool.nodeMapping.width && tool.nodeMapping.height) formData.append("aspect_ratio", selectedAspectRatio);
        if((tool.nodeMapping.image || tool.firstFrame) && selectedImageFile) formData.append("image", selectedImageFile);
        if(tool.duration) formData.append("duration", document.getElementById("duration-input").value);
        if(tool.resolution) formData.append("resolution", document.getElementById("resolution-input").value);
        if((tool.nodeMapping.image2 || tool.optionalReference) && selectedImage2File) formData.append("image2", selectedImage2File);
        const recipe = {
            prompt: formData.get('prompt'),
            aspect_ratio: formData.get('aspect_ratio'),
            duration: formData.get('duration'),
            resolution: formData.get('resolution'),
            image: formData.get('image'),
            image2: formData.get('image2'),
        };
        historyRequest?.abort();

        // UI Reset
        uiContainer.classList.add('hidden');
        generatingLayer.classList.remove('hidden');
        generatingLayer.classList.add('flex');
        cancelGeneratingBtn?.focus({ preventScroll: true });
        
        const generatingTitle = document.getElementById('generating-title');
        const queueStatus = document.getElementById('queue-status');
        const progressContainer = document.getElementById('progress-container');
        
        const spinner = document.getElementById('loading-spinner');
        const previewContainer = document.getElementById('live-preview-container');
        const previewImage = document.getElementById('live-preview-image');
        if (spinner) spinner.classList.remove('hidden');
        if (previewContainer) {
            previewContainer.classList.add('hidden');
            previewContainer.classList.remove('opacity-100');
        }
        if (previewImage) {
            previewImage.removeAttribute('src');
            previewImage.classList.add('opacity-0');
        }
        
        progressContainer.classList.add('hidden');
        queueStatus.classList.remove('hidden');
        generatingTitle.innerText = tool.provider ? "Generating..." : "Initializing connection...";
        queueStatus.innerText = tool.provider ? "Contacting provider..." : "Contacting Cluster...";
        generateBtn.disabled = true;

        try {
            const res = await fetch('/api/generate', {
                method: 'POST',
                body: formData
            });

            if(!res.ok) {
                const err = await res.json().catch(() => ({}));
                const error = new Error(err.detail || "Failed to start generation");
                error.status = res.status;
                throw error;
            }

            const data = await res.json();
            const promptId = data.prompt_id;
            const clientId = data.client_id;
            recentRecipes.set(promptId, recipe);
            if (recentRecipes.size > 8) recentRecipes.delete(recentRecipes.keys().next().value);
            document.dispatchEvent(new Event('orange:generation-history-changed'));

            // Update status with the actual server that was selected (no race condition)
            if (data.server_priority) {
                queueStatus.innerText = `Connecting to server ${data.server_priority}...`;
            }

            listenToQueue(promptId, clientId, selectedToolId);

        } catch (e) {
            const role = config?.teamBudget?.role;
            if (e.status === 402 || (e.status === 403 && /cost estimate/i.test(e.message))) {
                const href = role === 'owner' ? '/admin?view=team#team-spend' : '/team#team-spend';
                showGenerationError(e.message, { actionHref: href, actionLabel: 'Open API budget & estimates' });
            } else {
                showGenerationError(e.message);
            }
        }
    });

    function listenToQueue(promptId, clientId, toolId) {
        activeEventSource?.close();
        const statusQuery = new URLSearchParams({ prompt_id: promptId, client_id: clientId, tool_id: toolId });
        const evtSource = new EventSource(`/api/status?${statusQuery}`);
        activeEventSource = evtSource;
        let transientErrors = 0;
        
        const progressBarFill = document.getElementById('progress-bar-fill');
        const progressContainer = document.getElementById('progress-container');
        const progressPercentage = document.getElementById('progress-percentage');
        const progressSteps = document.getElementById('progress-steps');
        const generatingTitle = document.getElementById('generating-title');
        const queueStatus = document.getElementById('queue-status');

        evtSource.onmessage = (event) => {
            if (activeEventSource !== evtSource) return;
            transientErrors = 0;
            let data;
            try { data = JSON.parse(event.data); } catch { return; }
            if(data.status === 'queue') {
                generatingTitle.innerText = "Waiting in Queue...";
                queueStatus.innerText = `Queue position: ${data.position}`;
            } else if (data.status === 'generating') {
                const apiTool = config.tools.find(t => t.id === toolId)?.provider;
                generatingTitle.innerText = apiTool ? 'Generating...' : 'Setting things up...';
                queueStatus.innerText = apiTool ? 'Generating media' : 'Getting ready';
            } else if (data.status === 'executing') {
                generatingTitle.innerText = data.message;
            } else if (data.status === 'preview' && data.image) {
                const spinner = document.getElementById('loading-spinner');
                const previewContainer = document.getElementById('live-preview-container');
                const previewImage = document.getElementById('live-preview-image');
                
                if (previewImage) {
                    previewImage.onload = () => {
                        if (spinner) spinner.classList.add('hidden');
                        if (previewContainer) {
                            previewContainer.classList.remove('hidden');
                            requestAnimationFrame(() => previewContainer.classList.add('opacity-100'));
                        }
                        previewImage.classList.remove('opacity-0');
                    };
                    previewImage.onerror = () => {
                        previewImage.classList.add('opacity-0');
                        previewImage.removeAttribute('src');
                        if (previewContainer) {
                            previewContainer.classList.add('hidden');
                            previewContainer.classList.remove('opacity-100');
                        }
                        if (spinner) spinner.classList.remove('hidden');
                    };
                    previewImage.src = `data:${data.mime || 'image/jpeg'};base64,${data.image}`;
                }
            } else if (data.status === 'progress') {
                progressContainer.classList.remove('hidden');
                queueStatus.classList.add('hidden');

                const typeLabel = currentOutputType === 'video' ? 'Video' : currentOutputType === 'audio' ? 'Audio' : 'Image';
                generatingTitle.innerText = `Generating ${typeLabel}...`;
                
                const percent = Math.round((data.value / data.max) * 100);
                progressBarFill.style.width = `${percent}%`;
                progressPercentage.innerText = `${percent}%`;
                progressSteps.innerText = `${data.value} / ${data.max}`;
                
            } else if (data.status === 'completed') {
                evtSource.close();
                if (activeEventSource === evtSource) activeEventSource = null;
                document.dispatchEvent(new Event('orange:generation-history-changed'));
                showFreshResult(promptId);
            } else if (data.status === 'error') {
                evtSource.close();
                if (activeEventSource === evtSource) activeEventSource = null;
                document.dispatchEvent(new Event('orange:generation-history-changed'));
                showGenerationError(data.detail || "An error occurred during generation.");
                if (data.retry_delivery && selectedToolId === toolId) {
                    offerDownloadRetry(promptId, clientId, toolId);
                }
            }
        };

        evtSource.onerror = async () => {
            if (activeEventSource !== evtSource) return;
            transientErrors += 1;
            if (evtSource.readyState !== EventSource.CLOSED && transientErrors < 2) {
                queueStatus.innerText = 'Reconnecting…';
                return;
            }
            evtSource.close();
            if (activeEventSource === evtSource) activeEventSource = null;
            try {
                const check = await fetch(`/api/outputs?${new URLSearchParams({ prompt_id: promptId, type: currentOutputType })}`);
                if (check.ok) {
                    const data = await check.json().catch(() => ({}));
                    if (data.count > 0) {
                        await showFreshResult(promptId);
                        return;
                    }
                }
            } catch { /* fall through to friendly connection-lost message */ }
            showGenerationError('Connection lost while checking status. Your generation may still be running — check Generation history or try again.');
        };
    }

    async function showFreshResult(promptId) {
        const generatingTitle = document.getElementById('generating-title');
        const typeLabel = currentOutputType === 'video' ? 'Video' : currentOutputType === 'audio' ? 'Audio' : 'Image';
        const tool = config.tools.find(t => t.id === selectedToolId);
        try {
            generatingTitle.innerText = `Finalizing ${typeLabel}...`;
            queueStatus.classList.remove('hidden');
            queueStatus.innerText = tool?.provider || currentOutputType !== 'image' ? 'Preparing file' : 'Stripping metadata';
            await fetchAndShowResult(promptId, currentOutputType, tool, recentRecipes.get(promptId));
        } catch (error) {
            showGenerationError(error.status ? error.message : `Could not load the final ${typeLabel.toLowerCase()}.`);
        }
    }

    async function fetchAndShowResult(promptId, outputType, tool, recipe, signal, index = 0, { preserveGallery = false } = {}) {
        const outputUrl = (type, itemIndex) => {
            const query = { prompt_id: promptId, type };
            if (itemIndex != null) query.index = itemIndex;
            return `/api/media?${new URLSearchParams(query)}`;
        };
        const options = { signal };
        const outputRes = await fetch(outputUrl(outputType, index), options);
        if (!outputRes.ok) {
            const data = await outputRes.json().catch(() => ({}));
            const error = new Error(data.detail || 'This result is unavailable.');
            error.status = outputRes.status;
            throw error;
        }
        let text;
        let blob;
        if (outputType === 'text') {
            text = (await outputRes.json()).text;
            blob = new Blob([text || ''], { type: 'text/plain' });
        } else {
            blob = await outputRes.blob();
            if (tool?.nodeMapping?.outputText) {
                const response = await fetch(outputUrl('text'), options).catch(() => null);
                if (response?.ok) text = (await response.json().catch(() => ({}))).text;
            }
        }
        signal?.throwIfAborted();
        displayResult({ promptId, outputType, tool, recipe, blob, text, index, preserveGallery });
    }

    function displayResult({ promptId, outputType, tool, recipe, blob, text, index = 0, preserveGallery = false }) {
        releaseResultMedia();
        lastResultBlob = blob;
        const url = URL.createObjectURL(blob);
        resultUrl = url;

        // Reset all result elements
        resultImage.classList.add('hidden');
        resultVideo.classList.add('hidden');
        if (audioUI) audioUI.classList.add('hidden');
        if (outputTextContainer) outputTextContainer.classList.add('hidden');
        resultAudio.classList.add('hidden');
        document.getElementById('audio-play-pause').classList.toggle('hidden', !window.WaveSurfer);
        document.getElementById('result-media').classList.toggle('hidden', outputType === 'text');

        // File extension and download label
        let ext = '.jpg';
        let downloadLabel = 'Download Image';

        if (outputType === 'text') {
            ext = '.txt';
            downloadLabel = 'Download Text';
        } else if (outputType === 'audio') {
            resultAudio.src = url;
            if (audioUI) audioUI.classList.remove('hidden');

            if (!window.WaveSurfer) {
                resultAudio.classList.remove('hidden');
            } else if (!wavesurfer) {
                wavesurfer = WaveSurfer.create({
                    container: '#waveform',
                    waveColor: '#3f3f46',
                    progressColor: '#ea580c',
                    cursorColor: '#f97316',
                    barWidth: 2,
                    barRadius: 3,
                    cursorWidth: 1,
                    height: 64,
                    barGap: 3
                });

                wavesurfer.on('play', () => {
                    document.getElementById('audio-play-pause').innerHTML = '<i data-lucide="pause" class="w-8 h-8 fill-current"></i>';
                    lucide.createIcons();
                });

                wavesurfer.on('pause', () => {
                    document.getElementById('audio-play-pause').innerHTML = '<i data-lucide="play" class="w-8 h-8 fill-current"></i>';
                    lucide.createIcons();
                });

                wavesurfer.on('timeupdate', (currentTime) => {
                    const duration = wavesurfer.getDuration();
                    document.getElementById('audio-timer').innerText = `${formatTime(currentTime)} / ${formatTime(duration)}`;
                });
            }

            wavesurfer?.load(url).catch(() => {
                if (resultUrl === url) resultAudio.classList.remove('hidden');
            });

            const mimeExtMap = {
                'audio/wav': '.wav',
                'audio/mpeg': '.mp3',
                'audio/flac': '.flac',
                'audio/ogg': '.ogg',
                'audio/mp4': '.m4a'
            };
            ext = mimeExtMap[blob.type] || '.flac';
            downloadLabel = 'Download Audio';
        } else if (blob.type.startsWith('image/')) {
            // Handle images, gifs, and animated webps in the image element
            resultImage.src = url;
            resultImage.classList.remove('hidden');

            // Get extension from MIME type
            const mimeExtMap = { 'image/gif': '.gif', 'image/webp': '.webp', 'image/png': '.png' };
            ext = mimeExtMap[blob.type] || '.jpg';
            downloadLabel = outputType === 'video' ? 'Download Video' : 'Download Image';
        } else {
            // Handle actual video files (mp4, webm, etc)
            resultVideo.src = url;
            resultVideo.classList.remove('hidden');

            const mimeExtMap = { 'video/webm': '.webm', 'video/x-matroska': '.mkv', 'video/quicktime': '.mov' };
            ext = mimeExtMap[blob.type] || '.mp4';
            downloadLabel = 'Download Video';
        }

        if (text != null) {
            outputTextDisplay.textContent = text;
            outputTextContainer.classList.remove('hidden');
        }

        downloadBtnText.innerText = downloadLabel;

        const outputIsImage = blob.type.startsWith('image/');
        const selectedTool = config?.tools.find(t => t.id === selectedToolId);
        const inputTool = acceptsImage(tool) ? tool : acceptsImage(selectedTool) ? selectedTool : null;
        const modifyTool = config?.tools.find(t => t.id === config.modifyTool);
        useAsInputBtn.classList.toggle('hidden', !outputIsImage || !inputTool);
        modifyBtn.classList.toggle('hidden', !outputIsImage || !!inputTool || !acceptsImage(modifyTool));
        viewedResult = { tool, recipe, inputTool, modifyTool };

        generatingLayer.classList.add('hidden');
        generatingLayer.classList.remove('flex');
        uiContainer.classList.add('hidden');
        resultLayer.classList.remove('hidden');
        resultLayer.classList.add('flex');
        if (!preserveGallery) backBtn.focus({ preventScroll: true });

        // Setup download
        downloadBtn.onclick = () => {
            const a = document.createElement('a');
            a.href = url;
            const suffix = index > 0 ? `-${index + 1}` : '';
            a.download = `creation-${promptId.substring(0,8)}${suffix}${ext}`;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
        };

        if (!preserveGallery) {
            document.dispatchEvent(new CustomEvent('orange:result-shown', {
                detail: { promptId, outputType, prompt: recipe?.prompt, canRegenerate: !!tool },
            }));
        }
    }

    resultLayer.addEventListener('orange:select-output', async event => {
        const { promptId, outputType, index } = event.detail || {};
        if (!promptId || index == null) return;
        const current = viewedResult;
        try {
            await fetchAndShowResult(promptId, outputType, current?.tool, current?.recipe, undefined, index, { preserveGallery: true });
        } catch (error) {
            showGenerationError(error.message || 'Could not load that output.');
        }
    });

    function showGenerationError(msg, options) {
        generatingLayer.classList.add('hidden');
        generatingLayer.classList.remove('flex');
        uiContainer.classList.remove('hidden');
        generateBtn.disabled = false;
        showError(msg, options);
    }

    function offerDownloadRetry(promptId, clientId, toolId) {
        retryDownloadBtn.classList.remove('hidden');
        retryDownloadBtn.onclick = async () => {
            errorBanner.classList.add('hidden');
            uiContainer.classList.add('hidden');
            generatingLayer.classList.remove('hidden');
            generatingLayer.classList.add('flex');
            generateBtn.disabled = true;
            document.getElementById('generating-title').innerText = 'Retrieving your result…';
            document.getElementById('queue-status').innerText = 'Checking the existing job';

            try {
                const res = await fetch(`/api/jobs/${encodeURIComponent(promptId)}/retry-download`, {method: 'POST'});
                if (!res.ok) {
                    const data = await res.json();
                    throw new Error(data.detail || 'Could not retry the download.');
                }
                listenToQueue(promptId, clientId, toolId);
            } catch (error) {
                showGenerationError(error.message);
                offerDownloadRetry(promptId, clientId, toolId);
            }
        };
    }

    function goBackToForm() {
        historyRequest?.abort();
        resultLayer.classList.add('hidden');
        resultLayer.classList.remove('flex');
        uiContainer.classList.remove('hidden');
        generateBtn.disabled = false;
        useAsInputBtn.classList.add('hidden');
        modifyBtn.classList.add('hidden');
        // Reset progress visually
        document.getElementById('progress-bar-fill').style.width = '0%';
        document.getElementById('progress-percentage').innerText = '0%';
        document.getElementById('progress-steps').innerText = '0 / 0';
        viewedResult = null;
        releaseResultMedia();
        document.dispatchEvent(new Event('orange:result-closed'));
        if (!promptContainer.classList.contains('hidden')) promptInput.focus({ preventScroll: true });
        else generateBtn.focus({ preventScroll: true });
    }

    function releaseResultMedia() {
        resultVideo.pause();
        resultAudio.pause();
        wavesurfer?.pause();
        [resultImage, resultVideo, resultAudio].forEach(media => media.removeAttribute('src'));
        if (resultUrl) URL.revokeObjectURL(resultUrl);
        resultUrl = null;
        lastResultBlob = null;
    }

    backBtn.addEventListener('click', goBackToForm);

    function acceptsImage(tool) {
        return tool?.nodeMapping?.image || tool?.firstFrame || tool?.nodeMapping?.image2 || tool?.optionalReference;
    }

    function useResultAsInput(tool) {
        if (!lastResultBlob || !tool) return;
        if (selectedToolId !== tool.id) selectTool(tool.id);
        const extension = lastResultBlob.type.split('/')[1] || 'png';
        const file = new File([lastResultBlob], `output.${extension}`, { type: lastResultBlob.type });
        if (tool.nodeMapping.image || tool.firstFrame) handleImageSelected(file);
        else handleImage2Selected(file);
        goBackToForm();
    }

    useAsInputBtn.addEventListener('click', () => useResultAsInput(viewedResult?.inputTool));
    modifyBtn.addEventListener('click', () => useResultAsInput(viewedResult?.modifyTool));

    resultLayer.addEventListener('orange:regenerate-result', () => {
        const { tool, recipe } = viewedResult || {};
        if (!tool) return;
        goBackToForm();
        errorBanner.classList.add('hidden');
        selectTool(tool.id);
        clearImage();
        clearImage2();
        promptInput.value = recipe?.prompt ?? '';
        if ([...aspectRatios.options].some(option => option.value === recipe?.aspect_ratio)) {
            aspectRatios.value = recipe.aspect_ratio;
            selectedAspectRatio = recipe.aspect_ratio;
        }
        for (const [field, id] of [['duration', 'duration-input'], ['resolution', 'resolution-input']]) {
            const control = document.getElementById(id);
            const value = String(recipe?.[field] ?? '');
            if ([...control.options].some(option => option.value === value)) control.value = value;
        }
        if (recipe?.image) handleImageSelected(recipe.image);
        if (recipe?.image2) handleImage2Selected(recipe.image2);
        const missingImage = (recipe?.had_image || tool.nodeMapping.image) && !recipe?.image;
        const missingImage2 = (recipe?.had_image2 || tool.nodeMapping.image2) && !recipe?.image2;
        if (missingImage || missingImage2) {
            showError(`Reattach the original ${missingImage && missingImage2 ? 'images' : 'image'} to regenerate this result.`);
        } else if (!recipe || recipe.legacy || (tool.nodeMapping.prompt && !promptInput.value.trim())) {
            showError('Review the prompt and settings, then select Generate.');
        } else {
            generateBtn.click();
        }
    });

    window.OrangeGeneration = {
        toolName: id => config?.tools.find(tool => tool.id === id)?.name || id,
        async openSavedResult(job, viewSignal) {
            if (!generatingLayer.classList.contains('hidden')) throw new Error('Wait for the current generation to finish.');
            historyRequest?.abort();
            const controller = new AbortController();
            historyRequest = controller;
            const signal = viewSignal ? AbortSignal.any([controller.signal, viewSignal]) : controller.signal;
            try {
                await toolsLoaded;
                signal.throwIfAborted();
                const tool = config?.tools.find(tool => tool.id === job.tool_id);
                let recipe = recentRecipes.get(job.id);
                if (!recipe && tool) {
                    const response = await fetch(`/api/team/generations/${encodeURIComponent(job.id)}/settings`, { signal }).catch(() => null);
                    if (response?.ok) recipe = await response.json().catch(() => null);
                }
                await fetchAndShowResult(job.id, job.output_type, tool, recipe, signal);
            } finally {
                if (historyRequest === controller) historyRequest = null;
            }
        },
    };

    document.getElementById('audio-play-pause').onclick = () => {
        if (wavesurfer) wavesurfer.playPause();
    };

    copyTextBtn.onclick = () => {
        const text = outputTextDisplay.innerText;
        navigator.clipboard.writeText(text).then(() => {
            const originalHTML = copyTextBtn.innerHTML;
            copyTextBtn.innerHTML = '<i data-lucide="check" class="w-3.5 h-3.5"></i> Copied';
            lucide.createIcons();
            setTimeout(() => {
                copyTextBtn.innerHTML = originalHTML;
                lucide.createIcons();
            }, 2000);
        });
    };

    function formatTime(seconds) {
        const minutes = Math.floor(seconds / 60);
        const secondsRemainder = Math.floor(seconds % 60);
        return `${minutes.toString().padStart(2, '0')}:${secondsRemainder.toString().padStart(2, '0')}`;
    }

    // AI Status Polling
    const aiStatusDot = document.getElementById('ai-status-dot');
    const aiStatusText = document.getElementById('ai-status-text');
    let healthCheckInFlight = false;

    function setMobileAiStatus(state, text) {
        const badge = document.getElementById('mobile-ai-status');
        if (!badge) return;
        badge.dataset.state = state;
        badge.textContent = text;
        badge.hidden = state === 'ready';
    }

    async function checkAiStatus() {
        if (!selectedToolId || document.hidden || !generatingLayer.classList.contains('hidden') || healthCheckInFlight) return;
        const vramWarning = document.getElementById('vram-warning');
        healthCheckInFlight = true;
        try {
            const checkingTool = selectedToolId;
            const res = await fetch('/api/health?tool_id=' + encodeURIComponent(checkingTool || ''));
            if (checkingTool !== selectedToolId || !generatingLayer.classList.contains('hidden')) return;
            if(res.ok) {
                const resData = await res.json();
                aiStatusDot.className = 'w-2 h-2 rounded-full bg-emerald-500 shadow-[0_0_8px_rgba(16,185,129,0.5)]';
                aiStatusText.innerText = 'AI Ready';
                generateBtn.disabled = false;
                generateBtn.classList.remove('opacity-50', 'cursor-not-allowed');
                setMobileAiStatus(resData.busy ? 'busy' : 'ready', resData.busy ? 'Queue busy' : '');
                
                if (vramWarning) {
                    if (resData.busy) {
                        vramWarning.classList.remove('hidden');
                    } else {
                        vramWarning.classList.add('hidden');
                    }
                }
            } else {
                vramWarning?.classList.add('hidden');
                aiStatusDot.className = 'w-2 h-2 rounded-full bg-red-500 shadow-[0_0_8px_rgba(239,68,68,0.5)] animate-pulse';
                aiStatusText.innerText = 'AI Offline';
                generateBtn.disabled = true;
                generateBtn.classList.add('opacity-50', 'cursor-not-allowed');
                setMobileAiStatus('offline', 'AI Offline');
            }
        } catch(e) {
            vramWarning?.classList.add('hidden');
            aiStatusDot.className = 'w-2 h-2 rounded-full bg-red-500 shadow-[0_0_8px_rgba(239,68,68,0.5)] animate-pulse';
            aiStatusText.innerText = 'AI Offline';
            generateBtn.disabled = true;
            generateBtn.classList.add('opacity-50', 'cursor-not-allowed');
            setMobileAiStatus('offline', 'AI Offline');
        } finally {
            healthCheckInFlight = false;
        }
    }

    // Check immediately and then every 10 seconds
    if (aiStatusDot && aiStatusText) {
        checkAiStatus();
        setInterval(checkAiStatus, 10000);
        document.addEventListener('visibilitychange', () => {
            if (!document.hidden) checkAiStatus();
        });
    }
});
