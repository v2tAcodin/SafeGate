/**
 * PPE Sentinel - Live Monitor Dashboard JavaScript
 */

let lastKnownViolationId = 0;
let newestHighlightId = 0;
let streamRetryTimer = null;
let activeEventSource = null;

document.addEventListener("DOMContentLoaded", function () {
    const imgEl = document.getElementById("video-stream");
    if (imgEl) {
        imgEl.addEventListener("load", () => handleStreamLoaded(imgEl));
        if (imgEl.complete && imgEl.naturalWidth > 0) {
            handleStreamLoaded(imgEl);
        }
    }

    localizeFilterOptions();
    fetchStatus();
    loadViolations(true);

    setInterval(fetchStatus, 1500);
    setInterval(checkForNewViolations, 3000);
    setInterval(refreshRelativeTimestamps, 30000);

    setupEventSource();
});

window.addEventListener("beforeunload", function () {
    if (activeEventSource) {
        try { activeEventSource.close(); } catch (e) {}
        activeEventSource = null;
    }
    const imgEl = document.getElementById("video-stream");
    if (imgEl) imgEl.src = "";
});

function localizeFilterOptions() {
    const sel = document.getElementById("filter-type");
    if (!sel) return;
    Array.from(sel.options).forEach((opt) => {
        if (opt.value && opt.value !== "all") {
            const meta = window.getViolationMeta(opt.value);
            opt.textContent = meta.label;
        }
    });
}

function handleStreamLoaded(imgElement) {
    if (imgElement) imgElement.style.opacity = "1";
    const overlay = document.getElementById("video-overlay-banner");
    if (overlay) overlay.classList.add("hidden");
}

function handleStreamError(imgElement) {
    if (imgElement) imgElement.style.opacity = "0";
    const overlay = document.getElementById("video-overlay-banner");
    if (overlay) overlay.classList.remove("hidden");

    if (streamRetryTimer) clearTimeout(streamRetryTimer);
    streamRetryTimer = setTimeout(() => {
        if (imgElement) {
            imgElement.src = "/video_feed?t=" + Date.now();
        }
    }, 2000);
}

function toggleVideoFullscreen() {
    const container = document.getElementById("video-container");
    if (!container) return;
    if (!document.fullscreenElement) {
        if (container.requestFullscreen) {
            container.requestFullscreen().catch(() => {});
        }
    } else if (document.exitFullscreen) {
        document.exitFullscreen().catch(() => {});
    }
}

function captureQuickSnapshot() {
    const img = document.getElementById("video-stream");
    if (!img || !img.naturalWidth || !img.naturalHeight) {
        showToast("Không thể chụp ảnh", "Luồng camera chưa sẵn sàng.", false);
        return;
    }
    try {
        const canvas = document.createElement("canvas");
        canvas.width = img.naturalWidth;
        canvas.height = img.naturalHeight;
        const ctx = canvas.getContext("2d");
        ctx.drawImage(img, 0, 0);
        const link = document.createElement("a");
        const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
        link.download = `ppe_snapshot_${stamp}.png`;
        link.href = canvas.toDataURL("image/png");
        link.click();
        showToast("Đã chụp khung hình", `Tệp ${link.download} đã được tải xuống.`, "success");
    } catch (e) {
        console.warn("Snapshot error:", e);
        showToast("Lỗi chụp ảnh", "Trình duyệt không hỗ trợ chụp khung hình hiện tại.", true);
    }
}

function applyLatencyThreshold(cardId, valueEl, ms) {
    const card = document.getElementById(cardId);
    if (!card || !valueEl) return;
    card.classList.remove("metric-ok", "metric-warn", "metric-danger");
    valueEl.classList.remove("text-safe", "text-warn", "text-danger", "text-accent");

    if (typeof ms !== "number" || isNaN(ms)) {
        valueEl.classList.add("text-accent");
        return;
    }
    if (ms > 100) {
        card.classList.add("metric-danger");
        valueEl.classList.add("text-danger");
    } else if (ms > 50) {
        card.classList.add("metric-warn");
        valueEl.classList.add("text-warn");
    } else {
        card.classList.add("metric-ok");
        valueEl.classList.add("text-safe");
    }
}

function triggerViolationVisualAlert() {
    const videoCard = document.getElementById("video-card");
    const activeCard = document.getElementById("card-active-viol");

    if (videoCard) {
        videoCard.classList.remove("alert-flash");
        void videoCard.offsetWidth;
        videoCard.classList.add("alert-flash");
        setTimeout(() => videoCard.classList.remove("alert-flash"), 1800);
    }
    if (activeCard) {
        activeCard.classList.remove("shake-alert");
        void activeCard.offsetWidth;
        activeCard.classList.add("shake-alert");
        setTimeout(() => activeCard.classList.remove("shake-alert"), 600);
    }
}

function fetchStatus() {
    fetch("/api/status")
        .then((res) => res.json())
        .then((data) => {
            const cam = data.camera || {};
            if (window.updateGlobalCameraPill) {
                window.updateGlobalCameraPill(cam);
            }

            const resEl = document.getElementById("stream-meta-resolution");
            if (resEl && cam.resolution) {
                resEl.textContent = cam.resolution;
                resEl.title = `Nguồn: ${cam.source || "Mặc định"}`;
            }

            const tel = data.telemetry || {};
            window.currentProcessedFrames = tel.processed_frames || 0;

            const fpsEl = document.getElementById("fps-val");
            const infLatEl = document.getElementById("inf-latency-val");
            const e2eLatEl = document.getElementById("e2e-latency-val");
            const devEl = document.getElementById("device-val");
            const violCountEl = document.getElementById("active-viol-count");
            const activeCard = document.getElementById("card-active-viol");

            if (fpsEl) {
                fpsEl.textContent = tel.fps !== undefined ? tel.fps : "--";
            }
            if (infLatEl) {
                const infMs = Number(tel.inference_latency_ms);
                infLatEl.textContent = tel.inference_latency_ms !== undefined ? `${tel.inference_latency_ms} ms` : "-- ms";
                applyLatencyThreshold("card-inf-latency", infLatEl, infMs);
            }
            if (e2eLatEl) {
                const e2eMs = Number(tel.e2e_latency_ms);
                e2eLatEl.textContent = tel.e2e_latency_ms !== undefined ? `${tel.e2e_latency_ms} ms` : "-- ms";
                applyLatencyThreshold("card-e2e-latency", e2eLatEl, e2eMs);
            }
            if (devEl && tel.device) {
                devEl.textContent = tel.device;
                devEl.title = tel.device;
            }
            if (violCountEl && Array.isArray(tel.active_violations)) {
                const count = tel.active_violations.length;
                violCountEl.textContent = count;
                if (activeCard) {
                    activeCard.classList.toggle("metric-danger", count > 0);
                    activeCard.classList.toggle("metric-ok", count === 0);
                }
                violCountEl.classList.toggle("text-danger", count > 0);
                violCountEl.classList.toggle("text-safe", count === 0);
            }
        })
        .catch((err) => {
            console.warn("Status fetch error:", err);
        });
}

function renderViolationsSkeleton() {
    const listEl = document.getElementById("violations-tbody");
    if (!listEl) return;
    listEl.innerHTML = Array.from({ length: 4 })
        .map(
            () => `
            <div class="skeleton-item">
                <div class="skeleton-box skeleton-thumb"></div>
                <div class="skeleton-lines">
                    <div class="skeleton-box skeleton-line"></div>
                    <div class="skeleton-box skeleton-line-short"></div>
                </div>
            </div>`
        )
        .join("");
}

function loadViolations(showSkeleton = false) {
    const typeEl = document.getElementById("filter-type");
    const dateEl = document.getElementById("filter-date");
    const vType = typeEl ? typeEl.value : "all";
    const dateVal = dateEl ? dateEl.value : "";

    if (showSkeleton) renderViolationsSkeleton();

    let url = `/api/violations?limit=50&type=${encodeURIComponent(vType)}`;
    if (dateVal) {
        url += `&start_date=${encodeURIComponent(dateVal)}`;
    }

    fetch(url)
        .then((res) => res.json())
        .then((data) => {
            const list = data.violations || [];
            renderViolationsTable(list);

            const totalLabel = document.getElementById("total-count-label");
            if (totalLabel) totalLabel.textContent = `Tổng: ${data.total || 0}`;

            if (list.length > 0) {
                const maxId = Math.max(...list.map((v) => v.id));
                if (maxId > lastKnownViolationId) {
                    lastKnownViolationId = maxId;
                }
            }
        })
        .catch((err) => {
            console.error("Violations fetch error:", err);
        });
}

function checkForNewViolations() {
    const typeEl = document.getElementById("filter-type");
    const dateEl = document.getElementById("filter-date");
    if (!typeEl || !dateEl) return;
    if (typeEl.value !== "all" || dateEl.value) return;

    fetch("/api/violations?limit=10")
        .then((res) => res.json())
        .then((data) => {
            const list = data.violations || [];
            if (list.length > 0) {
                const newest = list[0];
                if (lastKnownViolationId > 0 && newest.id > lastKnownViolationId) {
                    const meta = window.getViolationMeta(newest.violation_type);
                    newestHighlightId = newest.id;
                    lastKnownViolationId = newest.id;
                    playViolationSound();
                    triggerViolationVisualAlert();
                    showToast(
                        "Phát hiện vi phạm bảo hộ!",
                        `${meta.label} (${(newest.confidence * 100).toFixed(0)}%) lúc ${formatTime(newest.timestamp)}`
                    );
                    loadViolations(false);
                }
            }
        })
        .catch((e) => console.warn(e));
}

function setupEventSource() {
    if (!window.EventSource) return;
    try {
        activeEventSource = new EventSource("/api/events");
        activeEventSource.onmessage = function (event) {
            try {
                const viol = JSON.parse(event.data);
                if (viol && viol.id) {
                    const meta = window.getViolationMeta(viol.violation_type);
                    newestHighlightId = viol.id;
                    if (viol.id > lastKnownViolationId) {
                        lastKnownViolationId = viol.id;
                    }
                    playViolationSound();
                    triggerViolationVisualAlert();
                    showToast(
                        "Cảnh báo vi phạm an toàn",
                        `${meta.label} tại ${viol.camera_id || "CAM-01"}`
                    );
                    loadViolations(false);
                }
            } catch (e) {}
        };
    } catch (e) {
        console.warn("SSE connection error:", e);
    }
}

function openViolationByIndex(idx) {
    const list = window.PPE_VIOLATIONS_LIST || [];
    const v = list[idx];
    if (!v) return;
    const imgSrc = v.image_path ? `/${v.image_path}` : "";
    const fullTime = window.formatDateTimeVN(v.timestamp);
    openEvidenceModal(imgSrc, v.violation_type, fullTime, v.confidence, {
        cameraId: v.camera_id || "CAM-01",
        fullTimestamp: fullTime,
        index: idx
    });
}

function renderViolationsTable(violations) {
    const container = document.getElementById("violations-tbody");
    if (!container) return;

    window.PPE_VIOLATIONS_LIST = violations || [];

    if (!violations || violations.length === 0) {
        container.innerHTML = `
            <div class="empty-state">
                <div class="empty-state-icon" aria-hidden="true">
                    <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
                        <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>
                        <polyline points="9 12 11 14 15 10"/>
                    </svg>
                </div>
                <div class="empty-state-title">Chưa có vi phạm nào – khu vực đang an toàn ✅</div>
                <div class="empty-state-desc">Hệ thống đang theo dõi liên tục. Các sự kiện vi phạm mới sẽ tự động hiển thị tại đây.</div>
            </div>
        `;
        return;
    }

    container.innerHTML = violations
        .map((v, idx) => {
            const imgSrc = v.image_path ? `/${v.image_path}` : "";
            const confPct = ((Number(v.confidence) || 0) * 100).toFixed(1) + "%";
            const fullTime = window.formatDateTimeVN(v.timestamp);
            const relTime = window.formatRelativeTimeVN(v.timestamp);
            const meta = window.getViolationMeta(v.violation_type);
            const isNew = v.id === newestHighlightId;

            return `
            <article
                class="violation-item ${isNew ? "item-new" : ""}"
                tabindex="0"
                role="button"
                aria-label="Xem bằng chứng ${meta.label} lúc ${fullTime}"
                onclick="openViolationByIndex(${idx})"
                onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();openViolationByIndex(${idx});}"
            >
                <div class="thumb-wrap">
                    ${
                        imgSrc
                            ? `<img src="${imgSrc}" class="thumb-img" alt="Ảnh vi phạm ${meta.label}" loading="lazy">`
                            : `<span class="text-muted text-sm">--</span>`
                    }
                </div>
                <div class="violation-info">
                    <div class="violation-top-row">
                        <span class="badge ${meta.badgeClass}">${meta.label}</span>
                        <span class="violation-conf" title="Độ tin cậy AI">${confPct}</span>
                    </div>
                    <div class="violation-bottom-row">
                        <span class="violation-time" data-iso="${v.timestamp || ""}" title="${fullTime}">${relTime}</span>
                        <span class="violation-cam">${v.camera_id || "CAM-01"}</span>
                    </div>
                </div>
            </article>
            `;
        })
        .join("");

    newestHighlightId = 0;
}

function refreshRelativeTimestamps() {
    document.querySelectorAll(".violation-time[data-iso]").forEach((el) => {
        const iso = el.getAttribute("data-iso");
        if (iso) el.textContent = window.formatRelativeTimeVN(iso);
    });
}

function resetFilters() {
    const typeEl = document.getElementById("filter-type");
    const dateEl = document.getElementById("filter-date");
    if (typeEl) typeEl.value = "all";
    if (dateEl) dateEl.value = "";
    loadViolations(true);
}

function formatTime(isoStr) {
    return window.formatDateTimeVN ? window.formatDateTimeVN(isoStr) : isoStr || "--";
}
