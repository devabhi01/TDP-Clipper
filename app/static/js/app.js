document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("clipForm");
    const submitBtn = document.getElementById("submitBtn");
    const stopBtn = document.getElementById("stopBtn");
    const idleState = document.getElementById("idleState");
    const progressState = document.getElementById("progressState");
    const stoppedState = document.getElementById("stoppedState");
    const stoppedMessage = document.getElementById("stoppedMessage");
    const errorState = document.getElementById("errorState");
    const progressMessage = document.getElementById("progressMessage");
    const progressPercent = document.getElementById("progressPercent");
    const progressBar = document.getElementById("progressBar");
    const errorMessage = document.getElementById("errorMessage");
    const shortsGrid = document.getElementById("shortsGrid");
    const resultsCount = document.getElementById("resultsCount");
    const emptyPlaceholder = document.getElementById("emptyPlaceholder");
    const geminiInput = document.getElementById("gemini_api_key");

    const stepDl = document.getElementById("stepDl");
    const stepAudio = document.getElementById("stepAudio");
    const stepWhisper = document.getElementById("stepWhisper");
    const stepRender = document.getElementById("stepRender");

    let pollInterval = null;
    let currentTaskId = null;
    let customFacecam = null;
    const renderedShortKeys = new Set();

    // Load saved Gemini Key from localStorage if present
    if (geminiInput) {
        const savedKey = localStorage.getItem("gta6_gemini_key");
        if (savedKey) geminiInput.value = savedKey;

        geminiInput.addEventListener("change", () => {
            if (geminiInput.value.trim()) {
                localStorage.setItem("gta6_gemini_key", geminiInput.value.trim());
            } else {
                localStorage.removeItem("gta6_gemini_key");
            }
        });
    }

    // Load saved YouTube Auto-Upload status & sync header badge
    const autoUploadCheck = document.getElementById("auto_upload");
    const ytNavLabel = document.getElementById("ytNavLabel");
    fetch("/api/youtube/config")
        .then(r => r.json())
        .then(cfg => {
            if (autoUploadCheck && cfg.settings) {
                autoUploadCheck.checked = Boolean(cfg.settings.auto_upload);
            }
            if (ytNavLabel && cfg.connected && cfg.channel) {
                ytNavLabel.textContent = `YouTube: ${cfg.channel.title}`;
                const navBtn = document.getElementById("ytNavBtn");
                if (navBtn) {
                    navBtn.style.borderColor = "rgba(16, 185, 129, 0.5)";
                    navBtn.style.color = "#6ee7b7";
                }
            }
        })
        .catch(() => {});

    const seriesCheck = document.getElementById("series_mode");
    const seriesContainer = document.getElementById("seriesTitleContainer");
    if (seriesCheck && seriesContainer) {
        seriesCheck.addEventListener("change", () => {
            seriesContainer.style.display = seriesCheck.checked ? "block" : "none";
        });
    }

    // Quick prompt chips click handler
    const customPromptArea = document.getElementById("custom_prompt");
    document.querySelectorAll(".prompt-chip").forEach(chip => {
        chip.addEventListener("click", () => {
            if (!customPromptArea) return;
            customPromptArea.value = chip.getAttribute("data-prompt") || "";
            customPromptArea.focus();
        });
    });

    form.addEventListener("submit", async (e) => {
        e.preventDefault();

        const url = document.getElementById("url").value.trim();
        let num_shorts = parseInt(document.getElementById("num_shorts").value);
        const video_quality = document.getElementById("video_quality") ? document.getElementById("video_quality").value : "1080p";
        const whisper_model = document.getElementById("whisper_model") ? document.getElementById("whisper_model").value : "tiny";
        const mode = document.getElementById("mode").value;
        const burnEl = document.getElementById("burn_captions");
        const burn_captions = burnEl ? (burnEl.tagName === "SELECT" ? burnEl.value === "true" : burnEl.checked) : true;
        const caption_position = document.getElementById("caption_position") ? document.getElementById("caption_position").value : "near_facecam";
        const series_mode = seriesCheck ? seriesCheck.checked : false;
        const full_video_series = document.getElementById("full_video_series") ? document.getElementById("full_video_series").checked : false;
        const series_title = document.getElementById("series_title") ? document.getElementById("series_title").value.trim() : null;
        const delete_source = document.getElementById("delete_source") ? document.getElementById("delete_source").checked : true;
        const gemini_api_key = geminiInput ? geminiInput.value.trim() : null;
        const customPromptEl = document.getElementById("custom_prompt");
        const custom_prompt = customPromptEl ? customPromptEl.value.trim() : "";
        const promptSingleEl = document.getElementById("prompt_single_clip");
        const prompt_single_clip = promptSingleEl ? promptSingleEl.checked : true;
        const liveCapEl = document.getElementById("live_capture_seconds");
        const live_capture_seconds = liveCapEl ? parseInt(liveCapEl.value) : 300;
        const liveContEl = document.getElementById("live_continuous");
        const live_continuous = liveContEl ? liveContEl.checked : true;
        const liveChatEl = document.getElementById("use_live_chat");
        const use_live_chat = liveChatEl ? liveChatEl.checked : true;
        const thumbStyleEl = document.getElementById("thumbnail_style");
        const thumbnail_style = thumbStyleEl ? thumbStyleEl.value : "auto";
        const autoUploadEl = document.getElementById("auto_upload");
        const auto_upload = autoUploadEl ? autoUploadEl.checked : null;

        if (!url) return;

        if (custom_prompt && prompt_single_clip && !full_video_series) {
            num_shorts = 1;
        }

        // Reset UI
        submitBtn.disabled = true;
        if (stopBtn) {
            stopBtn.disabled = false;
            stopBtn.innerHTML = `<span>🛑</span><span>Stop Generation</span>`;
        }
        idleState.classList.add("hidden");
        errorState.classList.add("hidden");
        if (stoppedState) stoppedState.classList.add("hidden");
        progressState.classList.remove("hidden");
        const initMsg = full_video_series ? "Partitioning full video into episodic series..." : (num_shorts <= 0 ? "Analyzing video for all possible viral clips..." : "Submitting task to video engine...");
        updateProgress(0, initMsg);
        updateSteps(0);

        try {
            const resp = await fetch("/api/create", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ 
                    url, 
                    num_shorts, 
                    mode, 
                    burn_captions,
                    caption_position,
                    video_quality,
                    whisper_model,
                    series_mode: series_mode || full_video_series,
                    series_title: series_title || null,
                    full_video_series: full_video_series,
                    delete_source,
                    gemini_api_key: gemini_api_key || null,
                    custom_prompt: custom_prompt || null,
                    live_capture_seconds,
                    live_continuous,
                    use_live_chat,
                    thumbnail_style,
                    auto_upload,
                    custom_facecam: customFacecam
                })
            });

            if (!resp.ok) {
                const errData = await resp.json();
                throw new Error(errData.detail || "Failed to start clipping task");
            }

            const data = await resp.json();
            const taskId = data.task_id;
            startPolling(taskId);

        } catch (err) {
            showError("Request Failed", err.message);
        }
    });

    let pollRetries = 0;
    const MAX_POLL_RETRIES = 30;

    function startPolling(taskId) {
        if (pollInterval) clearInterval(pollInterval);
        currentTaskId = taskId;
        pollRetries = 0;

        pollInterval = setInterval(async () => {
            try {
                const resp = await fetch(`/api/status/${taskId}`);
                if (!resp.ok) {
                    pollRetries++;
                    console.warn(`Status poll retry (${pollRetries}/${MAX_POLL_RETRIES}). Re-connecting in 1.5s...`);
                    if (pollRetries < MAX_POLL_RETRIES) {
                        return; // Keep retrying quietly through temporary blips
                    }
                    const errData = await resp.json().catch(() => ({}));
                    throw new Error(errData.detail || "Server communication interrupted");
                }

                // Successful poll: reset retry counter
                pollRetries = 0;
                const task = await resp.json();

                updateProgress(task.progress, task.message);
                updateSteps(task.progress);

                if (task.status === "processing" && task.results && task.results.shorts && task.results.shorts.length > 0) {
                    renderResults(task.results);
                }

                if (task.status === "completed") {
                    clearInterval(pollInterval);
                    pollInterval = null;
                    submitBtn.disabled = false;
                    progressMessage.textContent = "Completed! Shorts generated successfully.";
                    renderResults(task.results);
                } else if (task.status === "stopped") {
                    clearInterval(pollInterval);
                    pollInterval = null;
                    submitBtn.disabled = false;
                    showStopped(task.message || "Video generation was stopped by user.");
                } else if (task.status === "failed") {
                    clearInterval(pollInterval);
                    pollInterval = null;
                    submitBtn.disabled = false;
                    showError("Processing Failed", task.message || "An error occurred during video clipping.");
                }
            } catch (err) {
                pollRetries++;
                console.warn(`Poll network blip (${pollRetries}/${MAX_POLL_RETRIES}):`, err);
                if (pollRetries >= MAX_POLL_RETRIES) {
                    clearInterval(pollInterval);
                    pollInterval = null;
                    submitBtn.disabled = false;
                    showError("Connection / Polling Error", `${err.message}. If the engine restarted, click '🔄 Try Again' or 'Extract Viral Shorts' to run again.`);
                }
            }
        }, 1500);
    }

    if (stopBtn) {
        stopBtn.addEventListener("click", async () => {
            if (!currentTaskId) {
                resetToIdle();
                return;
            }

            stopBtn.disabled = true;
            stopBtn.innerHTML = `<span>⏳</span><span>Stopping...</span>`;
            progressMessage.textContent = "Stopping generation and terminating active processes...";

            try {
                const resp = await fetch(`/api/stop/${currentTaskId}`, { method: "POST" });
                const data = await resp.json().catch(() => ({}));
                if (pollInterval) {
                    clearInterval(pollInterval);
                    pollInterval = null;
                }
                showStopped(data.message || "Video generation was stopped by user.");
            } catch (err) {
                console.error("Stop error:", err);
                if (pollInterval) {
                    clearInterval(pollInterval);
                    pollInterval = null;
                }
                showStopped("Video generation stopped.");
            } finally {
                submitBtn.disabled = false;
                stopBtn.disabled = false;
                stopBtn.innerHTML = `<span>🛑</span><span>Stop Generation</span>`;
            }
        });
    }

    function showStopped(msg) {
        submitBtn.disabled = false;
        progressState.classList.add("hidden");
        errorState.classList.add("hidden");
        if (stoppedState) {
            stoppedState.classList.remove("hidden");
            if (stoppedMessage) stoppedMessage.textContent = msg || "Video generation was stopped by user.";
        } else {
            idleState.classList.remove("hidden");
        }
    }

    window.resetToIdle = function() {
        if (pollInterval) {
            clearInterval(pollInterval);
            pollInterval = null;
        }
        submitBtn.disabled = false;
        if (stopBtn) {
            stopBtn.disabled = false;
            stopBtn.innerHTML = `<span>🛑</span><span>Stop Generation</span>`;
        }
        errorState.classList.add("hidden");
        if (stoppedState) stoppedState.classList.add("hidden");
        progressState.classList.add("hidden");
        idleState.classList.remove("hidden");
    };

    window.startFresh = async function() {
        // Stop currently active clipping task if running
        if (currentTaskId) {
            try {
                await fetch(`/api/stop/${currentTaskId}`, { method: "POST" });
            } catch (err) {
                console.warn("Stop active job notice:", err);
            }
        }
        if (pollInterval) {
            clearInterval(pollInterval);
            pollInterval = null;
        }
        currentTaskId = null;
        pollRetries = 0;

        // Reset form inputs to default values
        document.getElementById("url").value = "";
        document.getElementById("num_shorts").value = "3";
        const qEl = document.getElementById("video_quality");
        if (qEl) qEl.value = "1080p";
        const mEl = document.getElementById("mode");
        if (mEl) mEl.value = "auto_split_facecam";
        const bEl = document.getElementById("burn_captions");
        if (bEl) bEl.value = "true";
        const cEl = document.getElementById("caption_position");
        if (cEl) cEl.value = "near_facecam";
        const wEl = document.getElementById("whisper_model");
        if (wEl) wEl.value = "tiny";

        if (seriesCheck) {
            seriesCheck.checked = false;
            if (seriesContainer) seriesContainer.style.display = "none";
        }
        const sTitle = document.getElementById("series_title");
        if (sTitle) sTitle.value = "";
        const fSeries = document.getElementById("full_video_series");
        if (fSeries) fSeries.checked = false;
        const dSource = document.getElementById("delete_source");
        if (dSource) dSource.checked = true;
        const cPrompt = document.getElementById("custom_prompt");
        if (cPrompt) cPrompt.value = "";
        const pSingle = document.getElementById("prompt_single_clip");
        if (pSingle) pSingle.checked = true;
        const lCap = document.getElementById("live_capture_seconds");
        if (lCap) lCap.value = "300";
        const lCont = document.getElementById("live_continuous");
        if (lCont) lCont.checked = true;
        const lChat = document.getElementById("use_live_chat");
        if (lChat) lChat.checked = true;
        const tStyle = document.getElementById("thumbnail_style");
        if (tStyle) tStyle.value = "auto";

        clearCustomFacecam();

        // Keep saved Gemini Key if already saved
        const savedKey = localStorage.getItem("gta6_gemini_key");
        if (savedKey && geminiInput) geminiInput.value = savedKey;

        // Reset Monitor States
        submitBtn.disabled = false;
        if (stopBtn) {
            stopBtn.disabled = false;
            stopBtn.innerHTML = `<span>🛑</span><span>Stop Generation</span>`;
        }
        progressState.classList.add("hidden");
        errorState.classList.add("hidden");
        if (stoppedState) stoppedState.classList.add("hidden");
        idleState.classList.remove("hidden");

        updateProgress(0, "Ready to extract viral shorts");
        updateSteps(0);

        // Focus URL input for immediate paste
        const urlInput = document.getElementById("url");
        if (urlInput) urlInput.focus();
    };

    function updateProgress(percent, message) {
        const p = Math.min(100, Math.max(0, percent || 0));
        progressBar.style.width = `${p}%`;
        progressPercent.textContent = `${Math.round(p)}%`;
        if (message) progressMessage.textContent = message;
    }

    function updateSteps(percent) {
        [stepDl, stepAudio, stepWhisper, stepRender].forEach(s => s.classList.remove("active"));
        if (percent < 32) {
            stepDl.classList.add("active");
        } else if (percent < 45) {
            stepAudio.classList.add("active");
        } else if (percent < 65) {
            stepWhisper.classList.add("active");
        } else {
            stepRender.classList.add("active");
        }
    }

    function showError(title, msg) {
        submitBtn.disabled = false;
        progressState.classList.add("hidden");
        errorState.classList.remove("hidden");
        document.getElementById("errorTitle").textContent = title;
        errorMessage.textContent = msg;
    }

    window.copyText = function(text, btnElement) {
        navigator.clipboard.writeText(text).then(() => {
            const originalText = btnElement.innerText;
            btnElement.innerText = "✓ Copied!";
            btnElement.style.color = "#10b981";
            setTimeout(() => {
                btnElement.innerText = originalText;
                btnElement.style.color = "";
            }, 1800);
        });
    };

    function renderResults(results) {
        if (emptyPlaceholder) emptyPlaceholder.remove();
        if (!results || !results.shorts) return;

        if (results.output_folder) {
            const existingBanner = document.querySelector(".agent-folder-banner");
            if (existingBanner) existingBanner.remove();

            const folderNotice = document.createElement("div");
            folderNotice.className = "agent-folder-banner";
            folderNotice.style.cssText = "grid-column: 1/-1; background: #1e1b4b; border: 1px solid #6366f1; border-radius: 8px; padding: 14px 18px; display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; color: #e0e7ff; font-size: 0.9rem;";
            folderNotice.innerHTML = `
                <span>📁 <strong>Agent Folder Ready:</strong> <code style="background: rgba(0,0,0,0.4); padding: 3px 8px; border-radius: 4px; color: #a5b4fc;">outputs/${results.output_folder}/</code> (Includes <code>manifest.json</code> for API/Agents)</span>
                <span style="color: #10b981; font-weight: 600; font-size: 0.85rem;">✓ Source video storage cleaned</span>
            `;
            shortsGrid.prepend(folderNotice);
        }

        results.shorts.forEach(s => {
            const key = s.filename || s.file_path || s.title;
            if (renderedShortKeys.has(key)) return;
            renderedShortKeys.add(key);

            const card = document.createElement("div");
            card.className = "short-card";

            const thumbHtml = s.thumbnail_url ? `
                <div class="thumb-container">
                    <img src="${s.thumbnail_url}" alt="Thumbnail" class="thumb-preview" />
                    <a href="${s.thumbnail_url}" class="thumb-dl-btn" download="${s.thumbnail_file || 'thumb.jpg'}">📥 Save Thumbnail</a>
                </div>
            ` : '';

            const descEnc = encodeURIComponent(s.description || '');
            const titleEnc = encodeURIComponent(s.title || '');
            const tagsEnc = encodeURIComponent(s.hashtags_str || '');
            const ytTagsEnc = encodeURIComponent(s.tags_csv || '');
            const videoSrc = s.video_url || `/outputs/${s.filename}`;

            card.innerHTML = `
                <div class="video-wrapper">
                    <video controls preload="metadata" loop playsinline>
                        <source src="${videoSrc}" type="video/mp4">
                    </video>
                </div>

                ${thumbHtml}

                <div class="short-info">
                    <div class="meta-field">
                        <div class="field-header">
                            <span class="field-label">${s.series_part ? `🎬 Part ${s.series_part} YouTube Title` : '🔥 YouTube Title'}</span>
                            <button class="btn-copy" onclick="copyText(decodeURIComponent('${titleEnc}'), this)">Copy</button>
                        </div>
                        <p class="field-val title-val">${s.title}</p>
                    </div>

                    ${s.description ? `
                    <div class="meta-field">
                        <div class="field-header">
                            <span class="field-label">📝 YouTube Description</span>
                            <button class="btn-copy" onclick="copyText(decodeURIComponent('${descEnc}'), this)">Copy</button>
                        </div>
                        <p class="field-val desc-val" style="white-space: pre-line;">${s.description}</p>
                    </div>
                    ` : ''}

                    ${s.hashtags_str ? `
                    <div class="meta-field">
                        <div class="field-header">
                            <span class="field-label">#️⃣ Hashtags</span>
                            <button class="btn-copy" onclick="copyText(decodeURIComponent('${tagsEnc}'), this)">Copy</button>
                        </div>
                        <p class="field-val tags-val">${s.hashtags_str}</p>
                    </div>
                    ` : ''}

                    ${s.tags_csv ? `
                    <div class="meta-field">
                        <div class="field-header">
                            <span class="field-label">🏷️ YouTube Studio Tags</span>
                            <button class="btn-copy" onclick="copyText(decodeURIComponent('${ytTagsEnc}'), this)">Copy</button>
                        </div>
                        <p class="field-val tags-val">${s.tags_csv}</p>
                    </div>
                    ` : ''}

                    <div class="meta-summary">
                        <span>⏱ ${s.duration}s</span>
                        <span>⭐ Score: ${s.score}/100</span>
                    </div>

                    <a href="/api/download/${s.filename}" class="btn-download" download>
                        📥 Download High Quality Short (1080x1920)
                    </a>

                    ${s.youtube_url ? `
                    <a href="${s.youtube_url}" target="_blank" class="btn-primary" style="margin-top: 8px; text-decoration: none; background: linear-gradient(135deg, #10b981 0%, #059669 100%);">
                        ✅ Uploaded on YouTube (${s.youtube_privacy || 'private'})
                    </a>
                    ` : `
                    <button type="button" class="btn-primary yt-card-upload-btn" style="margin-top: 8px; background: linear-gradient(135deg, #ef4444 0%, #dc2626 100%);">
                        📤 Upload to YouTube
                    </button>
                    `}
                </div>
            `;

            const ytBtn = card.querySelector(".yt-card-upload-btn");
            if (ytBtn) {
                ytBtn.addEventListener("click", async () => {
                    ytBtn.disabled = true;
                    ytBtn.textContent = "⏳ Uploading to YouTube...";
                    try {
                        const upResp = await fetch("/api/youtube/upload-clip", {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({
                                video_path: s.file_path || s.filename,
                                title: s.title,
                                description: s.description || "",
                                tags: s.tags || [],
                                category_id: s.youtube_category_id || "20",
                                thumbnail_path: s.absolute_thumbnail_path || null,
                                meta_path: s.absolute_metadata_path || null,
                            }),
                        });
                        const upData = await upResp.json();
                        if (!upResp.ok) throw new Error(upData.detail || "Upload failed");
                        ytBtn.outerHTML = `<a href="${upData.shorts_url}" target="_blank" class="btn-primary" style="margin-top: 8px; text-decoration: none; background: linear-gradient(135deg, #10b981 0%, #059669 100%);">✅ Uploaded: ${upData.shorts_url}</a>`;
                    } catch (err) {
                        ytBtn.disabled = false;
                        ytBtn.textContent = "❌ Upload Failed (Configure /youtube)";
                        alert("YouTube Upload Error: " + err.message + "\n\nOpen /youtube to connect your channel first.");
                    }
                });
            }

            shortsGrid.prepend(card);
        });

        const currentTotal = document.querySelectorAll(".short-card").length;
        resultsCount.textContent = `${currentTotal} Ready`;
    }

    // =========================================================================
    // Interactive Facecam Snapshot Selector
    // =========================================================================
    const openFcBtn = document.getElementById("openFacecamPickerBtn");
    const clearFcBtn = document.getElementById("clearFacecamBtn");
    const fcStatus = document.getElementById("facecamSelectionStatus");
    const fcModal = document.getElementById("facecamModal");
    const fcLoading = document.getElementById("fcLoading");
    const fcStage = document.getElementById("fcStage");
    const fcImg = document.getElementById("fcPreviewImg");
    const fcBox = document.getElementById("fcBox");
    const fcNextBtn = document.getElementById("fcNextFrameBtn");
    const fcApplyBtn = document.getElementById("fcApplyBtn");
    const fcCancelBtn = document.getElementById("fcCancelBtn");
    const fcCloseX = document.getElementById("fcCloseX");

    let previewTimestamp = 15.0;
    let boxNorm = { x: 0.72, y: 0.05, w: 0.25, h: 0.25 };
    let dragState = null;

    function clearCustomFacecam() {
        customFacecam = null;
        if (fcStatus) {
            fcStatus.textContent = "Auto-detecting corner facecam";
            fcStatus.style.color = "";
        }
        if (clearFcBtn) clearFcBtn.classList.add("hidden");
    }

    function positionBoxFromNorm() {
        if (!fcStage || !fcBox) return;
        const sw = fcStage.clientWidth;
        const sh = fcStage.clientHeight;
        if (sw <= 0 || sh <= 0) return;
        fcBox.style.left = `${boxNorm.x * sw}px`;
        fcBox.style.top = `${boxNorm.y * sh}px`;
        fcBox.style.width = `${boxNorm.w * sw}px`;
        fcBox.style.height = `${boxNorm.h * sh}px`;
    }

    async function loadSnapshotFrame(ts) {
        const url = document.getElementById("url").value.trim();
        if (!url) {
            alert("Please paste a YouTube Video or Live Stream URL first.");
            document.getElementById("url").focus();
            return false;
        }
        fcModal.classList.remove("hidden");
        fcLoading.classList.remove("hidden");
        fcStage.classList.add("hidden");
        fcLoading.textContent = "⏳ Capturing snapshot frame from YouTube stream...";

        try {
            const resp = await fetch("/api/facecam/preview", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ url, timestamp: ts }),
            });
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || "Snapshot failed");

            if (customFacecam) {
                boxNorm = { ...customFacecam };
            }

            fcImg.onload = () => {
                fcLoading.classList.add("hidden");
                fcStage.classList.remove("hidden");
                positionBoxFromNorm();
            };
            fcImg.src = data.image_url + "?t=" + Date.now();
            return true;
        } catch (err) {
            fcLoading.textContent = "❌ " + err.message;
            return false;
        }
    }

    if (openFcBtn) {
        openFcBtn.addEventListener("click", () => {
            previewTimestamp = 15.0;
            loadSnapshotFrame(previewTimestamp);
        });
    }

    if (fcNextBtn) {
        fcNextBtn.addEventListener("click", () => {
            previewTimestamp += 30.0;
            loadSnapshotFrame(previewTimestamp);
        });
    }

    if (clearFcBtn) {
        clearFcBtn.addEventListener("click", clearCustomFacecam);
    }

    function closeFcModal() {
        if (fcModal) fcModal.classList.add("hidden");
    }
    if (fcCancelBtn) fcCancelBtn.addEventListener("click", closeFcModal);
    if (fcCloseX) fcCloseX.addEventListener("click", closeFcModal);

    if (fcApplyBtn) {
        fcApplyBtn.addEventListener("click", () => {
            customFacecam = {
                x: Number(boxNorm.x.toFixed(4)),
                y: Number(boxNorm.y.toFixed(4)),
                w: Number(boxNorm.w.toFixed(4)),
                h: Number(boxNorm.h.toFixed(4)),
            };
            if (fcStatus) {
                const pw = Math.round(customFacecam.w * 100);
                const ph = Math.round(customFacecam.h * 100);
                fcStatus.textContent = `✅ Custom Facecam Locked (${pw}% × ${ph}%)`;
                fcStatus.style.color = "#10b981";
            }
            if (clearFcBtn) clearFcBtn.classList.remove("hidden");

            const modeEl = document.getElementById("mode");
            if (modeEl && (modeEl.value === "blur_background" || modeEl.value === "crop_center" || modeEl.value === "podcast_split")) {
                modeEl.value = "auto_split_facecam";
            }
            closeFcModal();
        });
    }

    if (fcBox) {
        fcBox.addEventListener("pointerdown", (e) => {
            e.preventDefault();
            const handle = e.target.closest(".fc-handle");
            const dir = handle ? handle.getAttribute("data-dir") : "move";
            dragState = {
                dir,
                startX: e.clientX,
                startY: e.clientY,
                orig: { ...boxNorm },
                sw: fcStage.clientWidth || 1,
                sh: fcStage.clientHeight || 1,
            };
            fcBox.setPointerCapture(e.pointerId);
        });

        window.addEventListener("pointermove", (e) => {
            if (!dragState) return;
            const dx = (e.clientX - dragState.startX) / dragState.sw;
            const dy = (e.clientY - dragState.startY) / dragState.sh;
            const o = dragState.orig;
            const minS = 0.06;

            if (dragState.dir === "move") {
                boxNorm.x = Math.max(0, Math.min(1 - o.w, o.x + dx));
                boxNorm.y = Math.max(0, Math.min(1 - o.h, o.y + dy));
            } else {
                let x = o.x, y = o.y, w = o.w, h = o.h;
                if (dragState.dir.includes("e")) {
                    w = Math.max(minS, Math.min(1 - x, o.w + dx));
                }
                if (dragState.dir.includes("s")) {
                    h = Math.max(minS, Math.min(1 - y, o.h + dy));
                }
                if (dragState.dir.includes("w")) {
                    const nx = Math.max(0, Math.min(o.x + o.w - minS, o.x + dx));
                    w = o.w + (o.x - nx);
                    x = nx;
                }
                if (dragState.dir.includes("n")) {
                    const ny = Math.max(0, Math.min(o.y + o.h - minS, o.y + dy));
                    h = o.h + (o.y - ny);
                    y = ny;
                }
                boxNorm = { x, y, w, h };
            }
            positionBoxFromNorm();
        });

        window.addEventListener("pointerup", () => {
            dragState = null;
        });
        window.addEventListener("resize", positionBoxFromNorm);
    }
});
