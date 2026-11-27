document.addEventListener("DOMContentLoaded", () => {
    const ytAlert = document.getElementById("ytAlert");
    const headerConnBadge = document.getElementById("headerConnBadge");
    const channelAvatar = document.getElementById("channelAvatar");
    const channelTitle = document.getElementById("channelTitle");
    const channelMeta = document.getElementById("channelMeta");
    const testConnBtn = document.getElementById("testConnBtn");
    const disconnectBtn = document.getElementById("disconnectBtn");
    const redirectUriBox = document.getElementById("redirectUriBox");

    const clientSecretFile = document.getElementById("client_secret_file");
    const clientIdInput = document.getElementById("client_id");
    const clientSecretInput = document.getElementById("client_secret");
    const credentialsForm = document.getElementById("credentialsForm");
    const connectYtBtn = document.getElementById("connectYtBtn");

    const settingsForm = document.getElementById("settingsForm");
    const autoUploadCheck = document.getElementById("auto_upload");
    const privacySelect = document.getElementById("privacy_status");
    const categorySelect = document.getElementById("category_id");
    const scheduleCheck = document.getElementById("schedule_enabled");
    const scheduleOptions = document.getElementById("scheduleOptions");
    const scheduleInterval = document.getElementById("schedule_interval_hours");
    const uploadThumbCheck = document.getElementById("upload_thumbnail");
    const madeForKidsCheck = document.getElementById("made_for_kids");
    const extraTagsInput = document.getElementById("extra_tags");

    const readyClipsGrid = document.getElementById("readyClipsGrid");
    const refreshClipsBtn = document.getElementById("refreshClipsBtn");
    const historyList = document.getElementById("historyList");
    const historyCount = document.getElementById("historyCount");

    let uploadedJsonRaw = null;

    function showAlert(msg, isError = false) {
        ytAlert.textContent = msg;
        ytAlert.classList.remove("hidden");
        ytAlert.style.background = isError ? "rgba(239, 68, 68, 0.14)" : "rgba(16, 185, 129, 0.14)";
        ytAlert.style.border = isError ? "1px solid rgba(239, 68, 68, 0.4)" : "1px solid rgba(16, 185, 129, 0.4)";
        ytAlert.style.color = isError ? "#fca5a5" : "#6ee7b7";
    }

    // Check URL params after OAuth redirect
    const params = new URLSearchParams(window.location.search);
    if (params.get("connected") === "1") {
        showAlert("✅ YouTube channel connected successfully! You can now enable Auto-Upload or upload Shorts in 1 click.");
        window.history.replaceState({}, document.title, "/youtube");
    } else if (params.get("error")) {
        showAlert("⚠️ OAuth Connection Error: " + params.get("error"), true);
        window.history.replaceState({}, document.title, "/youtube");
    }

    window.copyRedirectUri = function(btn) {
        const txt = redirectUriBox.textContent.trim();
        navigator.clipboard.writeText(txt).then(() => {
            const orig = btn.innerText;
            btn.innerText = "✓ Copied!";
            setTimeout(() => { btn.innerText = orig; }, 1500);
        });
    };

    if (scheduleCheck && scheduleOptions) {
        scheduleCheck.addEventListener("change", () => {
            scheduleOptions.style.display = scheduleCheck.checked ? "block" : "none";
        });
    }

    if (clientSecretFile) {
        clientSecretFile.addEventListener("change", (e) => {
            const file = e.target.files[0];
            if (!file) return;
            const reader = new FileReader();
            reader.onload = (ev) => {
                uploadedJsonRaw = ev.target.result;
                try {
                    const parsed = JSON.parse(uploadedJsonRaw);
                    const blk = parsed.web || parsed.installed || parsed;
                    if (blk.client_id) clientIdInput.value = blk.client_id;
                    if (blk.client_secret) clientSecretInput.value = blk.client_secret;
                    showAlert("📄 Loaded client_secret.json — click 'Save Credentials' or 'Connect YouTube Channel'.");
                } catch (err) {
                    showAlert("Invalid JSON file selected.", true);
                }
            };
            reader.readAsText(file);
        });
    }

    async function loadConfig() {
        try {
            const resp = await fetch("/api/youtube/config");
            const data = await resp.json();

            if (data.redirect_uri && redirectUriBox) {
                redirectUriBox.textContent = data.redirect_uri;
            }
            if (data.client_id) clientIdInput.value = data.client_id;
            if (data.client_secret_masked && !clientSecretInput.value) {
                clientSecretInput.placeholder = data.client_secret_masked + " (saved)";
            }

            if (data.connected && data.channel) {
                headerConnBadge.textContent = "🟢 Connected: " + data.channel.title;
                headerConnBadge.style.color = "#10b981";
                channelTitle.textContent = data.channel.title + (data.channel.custom_url ? ` (${data.channel.custom_url})` : "");
                channelMeta.textContent = `${data.channel.subscribers || 0} subscribers • ${data.channel.video_count || 0} videos`;
                if (data.channel.avatar) {
                    channelAvatar.src = data.channel.avatar;
                    channelAvatar.style.display = "block";
                }
                testConnBtn.classList.remove("hidden");
                disconnectBtn.classList.remove("hidden");
            } else {
                headerConnBadge.textContent = "⚪ Not Connected";
                headerConnBadge.style.color = "#94a3b8";
                channelTitle.textContent = "Not Connected";
                channelMeta.textContent = data.has_credentials
                    ? "Credentials saved — click 'Connect YouTube Channel' to authorize."
                    : "Save your Google OAuth credentials below and click Connect Channel.";
                channelAvatar.style.display = "none";
                testConnBtn.classList.add("hidden");
                disconnectBtn.classList.add("hidden");
            }

            const s = data.settings || {};
            autoUploadCheck.checked = Boolean(s.auto_upload);
            privacySelect.value = s.privacy_status || "private";
            categorySelect.value = s.category_id || "auto";
            scheduleCheck.checked = Boolean(s.schedule_enabled);
            scheduleOptions.style.display = scheduleCheck.checked ? "block" : "none";
            scheduleInterval.value = String(s.schedule_interval_hours || 4);
            uploadThumbCheck.checked = s.upload_thumbnail !== false;
            madeForKidsCheck.checked = Boolean(s.made_for_kids);
            extraTagsInput.value = s.extra_tags || "";

            renderHistory(data.history || []);
        } catch (err) {
            showAlert("Failed to load YouTube configuration: " + err.message, true);
        }
    }

    async function saveCredentials() {
        const body = uploadedJsonRaw
            ? { client_secret_json: uploadedJsonRaw }
            : { client_id: clientIdInput.value.trim(), client_secret: clientSecretInput.value.trim() };

        const resp = await fetch("/api/youtube/credentials", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || "Failed to save credentials");
        uploadedJsonRaw = null;
        return data;
    }

    credentialsForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
            await saveCredentials();
            showAlert("✅ OAuth credentials saved! Click 'Connect YouTube Channel' to sign in with Google.");
            await loadConfig();
        } catch (err) {
            showAlert("❌ " + err.message, true);
        }
    });

    connectYtBtn.addEventListener("click", async () => {
        try {
            if (uploadedJsonRaw || (clientIdInput.value.trim() && clientSecretInput.value.trim())) {
                await saveCredentials();
            }
            const resp = await fetch("/api/youtube/oauth/start");
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || "Could not start OAuth flow");
            window.location.href = data.auth_url;
        } catch (err) {
            showAlert("❌ " + err.message, true);
        }
    });

    testConnBtn.addEventListener("click", async () => {
        try {
            const resp = await fetch("/api/youtube/test", { method: "POST" });
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || "Connection test failed");
            showAlert(`✅ Connection verified for channel: ${data.channel.title}`);
            await loadConfig();
        } catch (err) {
            showAlert("❌ " + err.message, true);
        }
    });

    disconnectBtn.addEventListener("click", async () => {
        await fetch("/api/youtube/disconnect", { method: "POST" });
        showAlert("Channel disconnected.");
        await loadConfig();
    });

    settingsForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
            const resp = await fetch("/api/youtube/settings", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    auto_upload: autoUploadCheck.checked,
                    privacy_status: privacySelect.value,
                    category_id: categorySelect.value,
                    made_for_kids: madeForKidsCheck.checked,
                    upload_thumbnail: uploadThumbCheck.checked,
                    schedule_enabled: scheduleCheck.checked,
                    schedule_interval_hours: parseInt(scheduleInterval.value),
                    extra_tags: extraTagsInput.value.trim(),
                }),
            });
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || "Failed to save settings");
            showAlert("✅ YouTube automation settings saved!");
        } catch (err) {
            showAlert("❌ " + err.message, true);
        }
    });

    async function loadReadyClips() {
        try {
            const resp = await fetch("/api/youtube/clips");
            const data = await resp.json();
            const clips = data.clips || [];

            if (!clips.length) {
                readyClipsGrid.innerHTML = `<div class="empty-results"><p>No generated Shorts found yet. Clip a video on the main studio first!</p></div>`;
                return;
            }

            readyClipsGrid.innerHTML = "";
            clips.forEach((c) => {
                const card = document.createElement("div");
                card.className = "short-card";
                const uploadedBadge = c.youtube_url
                    ? `<a href="${c.youtube_url}" target="_blank" style="display:inline-block; margin-bottom:8px; color:#10b981; font-weight:700; text-decoration:none;">✅ Uploaded: ${c.youtube_url}</a>`
                    : "";

                card.innerHTML = `
                    <div class="video-wrapper">
                        <video controls preload="metadata" playsinline>
                            <source src="${c.video_url}" type="video/mp4">
                        </video>
                    </div>
                    <div class="short-info">
                        ${uploadedBadge}
                        <p class="field-val title-val" style="margin-bottom:6px;">${c.title}</p>
                        <p class="field-val tags-val" style="margin-bottom:10px; font-size:0.8rem;">${c.hashtags_str || ""}</p>
                        <button type="button" class="btn-primary upload-now-btn" style="margin-top:0; padding:10px;">
                            📤 Upload This Short to YouTube
                        </button>
                    </div>
                `;

                const btn = card.querySelector(".upload-now-btn");
                btn.addEventListener("click", async () => {
                    btn.disabled = true;
                    btn.textContent = "⏳ Uploading to YouTube...";
                    try {
                        const upResp = await fetch("/api/youtube/upload-clip", {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({
                                video_path: c.absolute_video_path,
                                title: c.title,
                                description: c.description || "",
                                tags: c.tags || [],
                                category_id: c.youtube_category_id || "20",
                                thumbnail_path: c.absolute_thumbnail_path || null,
                                meta_path: c.meta_path || null,
                            }),
                        });
                        const upData = await upResp.json();
                        if (!upResp.ok) throw new Error(upData.detail || "Upload failed");
                        showAlert(`🎉 Uploaded! ${upData.shorts_url}` + (upData.warning ? ` (${upData.warning})` : ""));
                        await loadConfig();
                        await loadReadyClips();
                    } catch (err) {
                        showAlert("❌ Upload failed: " + err.message, true);
                        btn.disabled = false;
                        btn.textContent = "📤 Upload This Short to YouTube";
                    }
                });

                readyClipsGrid.appendChild(card);
            });
        } catch (err) {
            readyClipsGrid.innerHTML = `<div class="empty-results"><p>Failed to load clips.</p></div>`;
        }
    }

    function renderHistory(history) {
        historyCount.textContent = `${history.length} Uploaded`;
        if (!history.length) {
            historyList.innerHTML = `<div class="empty-results"><p>No YouTube uploads yet.</p></div>`;
            return;
        }
        historyList.innerHTML = "";
        history.forEach((h) => {
            const row = document.createElement("div");
            row.style.cssText = "background:#141824; border:1px solid #23293e; border-radius:8px; padding:12px 16px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;";
            row.innerHTML = `
                <div>
                    <div style="font-weight:700; color:#f8fafc;">${h.title}</div>
                    <div style="font-size:0.82rem; color:#94a3b8;">
                        Privacy: <strong>${h.privacy_status}</strong>
                        ${h.publish_at ? ` • Scheduled: ${h.publish_at}` : ""}
                        • Thumbnail: ${h.thumbnail_uploaded ? "✅ Set" : "⚠️ Skipped"}
                        • ${h.uploaded_at || ""}
                    </div>
                </div>
                <a href="${h.shorts_url || h.youtube_url}" target="_blank" class="btn-download" style="width:auto; padding:8px 14px; text-decoration:none;">
                    ▶ View on YouTube
                </a>
            `;
            historyList.appendChild(row);
        });
    }

    if (refreshClipsBtn) refreshClipsBtn.addEventListener("click", loadReadyClips);

    loadConfig();
    loadReadyClips();
});
