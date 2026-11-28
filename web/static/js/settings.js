/**
 * PPE Sentinel - Settings, Real-time ROI Validation & Interactive Canvas Editor
 */

let initialSettingsSnapshot = null;
let roiPolygonsState = [];
let roiDraftPoints = [];

document.addEventListener("DOMContentLoaded", function () {
    loadCurrentSettings();
    setupDirtyTracking();
    setupROICanvas();
});

/* -------- Tabs -------- */
function switchSettingsTab(tabKey) {
    document.querySelectorAll(".settings-tab-btn").forEach((btn) => {
        const active = btn.dataset.tab === tabKey;
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".settings-panel").forEach((panel) => {
        panel.classList.toggle("active", panel.id === `panel-${tabKey}`);
    });
    const roiImg = document.getElementById("roi-preview-img");
    if (tabKey === "roi") {
        if (roiImg && !roiImg.getAttribute("src")) {
            roiImg.src = roiImg.dataset.streamSrc || "/video_feed";
        }
        requestAnimationFrame(() => {
            resizeROICanvas();
            drawROICanvas();
        });
    } else if (roiImg && roiImg.getAttribute("src")) {
        roiImg.removeAttribute("src");
    }
}

window.addEventListener("beforeunload", function () {
    const roiImg = document.getElementById("roi-preview-img");
    if (roiImg) roiImg.removeAttribute("src");
});

/* -------- Slider Sync -------- */
function syncRange(rangeId, numberId) {
    const val = document.getElementById(rangeId).value;
    document.getElementById(numberId).value = val;
    updateRangeBadges();
    checkDirtyState();
}

function syncNumber(numberId, rangeId) {
    const val = document.getElementById(numberId).value;
    document.getElementById(rangeId).value = val;
    updateRangeBadges();
    checkDirtyState();
}

function updateRangeBadges() {
    const conf = document.getElementById("set-conf");
    const iou = document.getElementById("set-iou");
    const badgeConf = document.getElementById("badge-conf");
    const badgeIou = document.getElementById("badge-iou");
    if (conf && badgeConf) badgeConf.textContent = Number(conf.value || 0).toFixed(2);
    if (iou && badgeIou) badgeIou.textContent = Number(iou.value || 0).toFixed(2);
}

/* -------- Snapshot & Dirty Tracking -------- */
function buildPayloadFromForm() {
    const rawJson = (document.getElementById("set-roi-json").value || "").trim();
    let roiPolygons = [];
    if (rawJson) {
        roiPolygons = JSON.parse(rawJson);
    }

    const rawClasses = document.getElementById("set-violation-classes").value || "";
    const violationClasses = rawClasses
        .split(",")
        .map((s) => s.trim().toLowerCase())
        .filter((s) => s.length > 0);

    return {
        model: {
            conf: parseFloat(document.getElementById("set-conf").value),
            iou: parseFloat(document.getElementById("set-iou").value),
            imgsz: parseInt(document.getElementById("set-imgsz").value, 10),
            frame_skip: parseInt(document.getElementById("set-frameskip").value, 10),
            half: document.getElementById("set-half").checked,
            violation_classes: violationClasses
        },
        rules: {
            persistence_seconds: parseFloat(document.getElementById("set-persistence").value),
            dropout_tolerance_seconds: parseFloat(document.getElementById("set-dropout").value),
            cooldown_seconds: parseFloat(document.getElementById("set-cooldown").value),
            roi_polygons: roiPolygons
        },
        alerts: {
            sound_enabled: document.getElementById("set-sound-alert").checked,
            telegram_enabled: document.getElementById("set-telegram-alert").checked,
            retention_days: parseInt(document.getElementById("set-retention").value, 10)
        },
        web: {
            mjpeg_quality: parseInt(document.getElementById("set-mjpeg-quality").value, 10)
        }
    };
}

function getFormFingerprint() {
    const ids = [
        "set-conf", "set-iou", "set-imgsz", "set-frameskip", "set-half",
        "set-persistence", "set-dropout", "set-cooldown", "set-violation-classes",
        "set-roi-json", "set-sound-alert", "set-telegram-alert", "set-retention", "set-mjpeg-quality"
    ];
    return JSON.stringify(
        ids.map((id) => {
            const el = document.getElementById(id);
            if (!el) return null;
            return el.type === "checkbox" ? el.checked : el.value;
        })
    );
}

function setupDirtyTracking() {
    const container = document.querySelector(".settings-page-container");
    if (!container) return;
    container.addEventListener("input", () => {
        checkDirtyState();
    });
    container.addEventListener("change", () => {
        checkDirtyState();
    });

    const roiTextarea = document.getElementById("set-roi-json");
    if (roiTextarea) {
        roiTextarea.addEventListener("input", () => {
            validateROIRealtime(true);
        });
    }
}

function checkDirtyState() {
    if (initialSettingsSnapshot === null) return;
    const isDirty = getFormFingerprint() !== initialSettingsSnapshot;
    const bar = document.getElementById("sticky-save-bar");
    if (bar) bar.classList.toggle("hidden", !isDirty);
}

function discardSettingsChanges() {
    roiDraftPoints = [];
    loadCurrentSettings();
    if (window.showToast) {
        showToast("Đã hủy thay đổi", "Khôi phục lại cấu hình đang áp dụng.", false);
    }
}

/* -------- Load & Save Settings -------- */
function loadCurrentSettings() {
    fetch("/api/settings")
        .then((res) => res.json())
        .then((cfg) => {
            const m = cfg.model || {};
            document.getElementById("set-conf").value = m.conf ?? 0.45;
            document.getElementById("set-conf-range").value = m.conf ?? 0.45;
            document.getElementById("set-iou").value = m.iou ?? 0.45;
            document.getElementById("set-iou-range").value = m.iou ?? 0.45;
            document.getElementById("set-imgsz").value = m.imgsz ?? 640;
            document.getElementById("set-frameskip").value = m.frame_skip ?? 1;
            document.getElementById("set-half").checked = m.half !== false;
            document.getElementById("set-violation-classes").value = (m.violation_classes || []).join(", ");

            const r = cfg.rules || {};
            document.getElementById("set-persistence").value = r.persistence_seconds ?? 3.0;
            document.getElementById("set-dropout").value = r.dropout_tolerance_seconds ?? 0.5;
            document.getElementById("set-cooldown").value = r.cooldown_seconds ?? 30.0;
            document.getElementById("set-roi-json").value = JSON.stringify(r.roi_polygons || [], null, 2);

            const a = cfg.alerts || {};
            document.getElementById("set-sound-alert").checked = a.sound_enabled !== false;
            document.getElementById("set-telegram-alert").checked = a.telegram_enabled === true;
            document.getElementById("set-retention").value = a.retention_days ?? 7;

            const w = cfg.web || {};
            document.getElementById("set-mjpeg-quality").value = w.mjpeg_quality ?? 75;

            updateRangeBadges();
            validateROIRealtime(true);

            initialSettingsSnapshot = getFormFingerprint();
            checkDirtyState();
        })
        .catch((err) => {
            console.error("Failed to load settings:", err);
            showAlert("Không thể tải cấu hình hiện tại từ máy chủ.", true);
        });
}

function setSaveButtonsState(state) {
    const topBtn = document.getElementById("save-settings-btn");
    const stickyBtn = document.getElementById("sticky-save-btn");
    const buttons = [topBtn, stickyBtn].filter(Boolean);

    buttons.forEach((btn) => {
        if (state === "saving") {
            btn.disabled = true;
            btn.dataset.origHtml = btn.dataset.origHtml || btn.innerHTML;
            btn.textContent = "Đang lưu...";
        } else if (state === "saved") {
            btn.disabled = false;
            btn.textContent = "✓ Đã lưu";
            setTimeout(() => {
                if (btn.dataset.origHtml) btn.innerHTML = btn.dataset.origHtml;
            }, 1400);
        } else {
            btn.disabled = false;
            if (btn.dataset.origHtml) btn.innerHTML = btn.dataset.origHtml;
        }
    });
}

function saveSettings() {
    if (!validateROIRealtime(false)) {
        switchSettingsTab("roi");
        showAlert("JSON vùng ROI không hợp lệ. Vui lòng kiểm tra lại trước khi lưu.", true);
        return;
    }

    setSaveButtonsState("saving");

    let payload;
    try {
        payload = buildPayloadFromForm();
    } catch (e) {
        showAlert("Dữ liệu cấu hình không hợp lệ: " + e.message, true);
        setSaveButtonsState("idle");
        return;
    }

    fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
    })
        .then((res) => res.json())
        .then((data) => {
            if (data.status === "success") {
                setSaveButtonsState("saved");
                initialSettingsSnapshot = getFormFingerprint();
                checkDirtyState();
                window.PPE_SOUND_ENABLED = payload.alerts.sound_enabled;
                showAlert("Đã lưu cấu hình vào config.yaml và áp dụng ngay lập tức!", false);
                if (window.showToast) {
                    showToast("Cấu hình đã được cập nhật", "Các tham số mới đang có hiệu lực.", "success");
                }
            } else {
                setSaveButtonsState("idle");
                showAlert("Lỗi lưu cấu hình: " + (data.message || "Không xác định"), true);
            }
        })
        .catch((err) => {
            setSaveButtonsState("idle");
            showAlert("Lỗi kết nối khi lưu cấu hình: " + err, true);
        });
}

function showAlert(message, isError) {
    const banner = document.getElementById("settings-alert-banner");
    if (!banner) return;
    banner.className = `alert-banner ${isError ? "alert-danger" : "alert-success"}`;
    banner.textContent = message;
    banner.classList.remove("hidden");
    window.scrollTo({ top: 0, behavior: "smooth" });
    setTimeout(() => {
        banner.classList.add("hidden");
    }, 5000);
}

/* -------- ROI Validation & Canvas Interactive Drawer -------- */
function parseAndValidateROI(rawText) {
    const trimmed = (rawText || "").trim();
    if (!trimmed) return { valid: true, polygons: [] };
    const parsed = JSON.parse(trimmed);
    if (!Array.isArray(parsed)) {
        throw new Error("Phải là một mảng JSON chứa các đa giác.");
    }
    for (let i = 0; i < parsed.length; i++) {
        const poly = parsed[i];
        if (!Array.isArray(poly) || poly.length < 3) {
            throw new Error(`Đa giác #${i + 1} cần ít nhất 3 đỉnh [x, y].`);
        }
        for (let j = 0; j < poly.length; j++) {
            const pt = poly[j];
            if (!Array.isArray(pt) || pt.length !== 2 || typeof pt[0] !== "number" || typeof pt[1] !== "number") {
                throw new Error(`Đỉnh #${j + 1} của đa giác #${i + 1} phải có dạng [x, y] số.`);
            }
        }
    }
    return { valid: true, polygons: parsed };
}

function validateROIRealtime(syncCanvas) {
    const textarea = document.getElementById("set-roi-json");
    const statusEl = document.getElementById("roi-validation-status");
    if (!textarea || !statusEl) return true;

    try {
        const res = parseAndValidateROI(textarea.value);
        textarea.classList.remove("input-error");
        textarea.classList.add("input-valid");
        statusEl.className = "validation-msg is-valid";
        statusEl.textContent =
            res.polygons.length === 0
                ? "JSON hợp lệ · Giám sát toàn khung hình"
                : `JSON hợp lệ · Đang cấu hình ${res.polygons.length} vùng ROI`;

        if (syncCanvas) {
            roiPolygonsState = res.polygons;
            drawROICanvas();
        }
        return true;
    } catch (e) {
        textarea.classList.remove("input-valid");
        textarea.classList.add("input-error");
        statusEl.className = "validation-msg is-error";
        statusEl.textContent = "Lỗi JSON: " + e.message;
        return false;
    }
}

function validateROI() {
    if (validateROIRealtime(true)) {
        showAlert(`JSON ROI hợp lệ (${roiPolygonsState.length} vùng đa giác).`, false);
    } else {
        showAlert("JSON ROI không hợp lệ. Xem chi tiết bên dưới ô nhập.", true);
    }
}

function clearROI() {
    roiPolygonsState = [];
    roiDraftPoints = [];
    document.getElementById("set-roi-json").value = "[]";
    validateROIRealtime(true);
    checkDirtyState();
}

function setPresetROI() {
    const preset = [
        [
            [0.1, 0.1],
            [0.9, 0.1],
            [0.9, 0.9],
            [0.1, 0.9]
        ]
    ];
    roiDraftPoints = [];
    document.getElementById("set-roi-json").value = JSON.stringify(preset, null, 2);
    validateROIRealtime(true);
    checkDirtyState();
}

function setupROICanvas() {
    const canvas = document.getElementById("roi-canvas");
    if (!canvas) return;

    window.addEventListener("resize", () => {
        resizeROICanvas();
        drawROICanvas();
    });

    canvas.addEventListener("click", (e) => {
        const rect = canvas.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        const nx = Number(((e.clientX - rect.left) / rect.width).toFixed(3));
        const ny = Number(((e.clientY - rect.top) / rect.height).toFixed(3));
        roiDraftPoints.push([Math.max(0, Math.min(1, nx)), Math.max(0, Math.min(1, ny))]);
        drawROICanvas();
        updateDrawHint();
    });

    resizeROICanvas();
    drawROICanvas();
}

function resizeROICanvas() {
    const canvas = document.getElementById("roi-canvas");
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) {
        canvas.width = Math.round(rect.width);
        canvas.height = Math.round(rect.height);
    }
}

function updateDrawHint() {
    const hint = document.getElementById("roi-draw-hint");
    if (!hint) return;
    if (roiDraftPoints.length === 0) {
        hint.textContent = "Nhấp chuột trái để thêm đỉnh · Nhấp “Chốt vùng” khi đủ ≥ 3 điểm";
    } else {
        hint.textContent = `Đang vẽ vùng mới: ${roiDraftPoints.length} điểm${roiDraftPoints.length >= 3 ? " (có thể Chốt vùng)" : " (cần thêm điểm)"}`;
    }
}

function roiUndoPoint() {
    if (roiDraftPoints.length > 0) {
        roiDraftPoints.pop();
        drawROICanvas();
        updateDrawHint();
    } else if (roiPolygonsState.length > 0) {
        roiPolygonsState.pop();
        document.getElementById("set-roi-json").value = JSON.stringify(roiPolygonsState, null, 2);
        validateROIRealtime(true);
        checkDirtyState();
    }
}

function roiFinishPolygon() {
    if (roiDraftPoints.length < 3) {
        showToast("Chưa đủ đỉnh", "Một vùng ROI cần tối thiểu 3 điểm trên khung hình.", false);
        return;
    }
    roiPolygonsState.push(roiDraftPoints.slice());
    roiDraftPoints = [];
    document.getElementById("set-roi-json").value = JSON.stringify(roiPolygonsState, null, 2);
    validateROIRealtime(true);
    updateDrawHint();
    checkDirtyState();
}

function drawROICanvas() {
    const canvas = document.getElementById("roi-canvas");
    if (!canvas || !canvas.width || !canvas.height) return;
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    const toPx = (pt) => {
        const x = pt[0] <= 1 ? pt[0] * w : pt[0];
        const y = pt[1] <= 1 ? pt[1] * h : pt[1];
        return [x, y];
    };

    // Draw saved polygons
    roiPolygonsState.forEach((poly, idx) => {
        if (!Array.isArray(poly) || poly.length < 3) return;
        ctx.beginPath();
        poly.forEach((pt, i) => {
            const [x, y] = toPx(pt);
            if (i === 0) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
        });
        ctx.closePath();
        ctx.fillStyle = "rgba(245, 158, 11, 0.22)";
        ctx.fill();
        ctx.strokeStyle = "#f59e0b";
        ctx.lineWidth = 2;
        ctx.stroke();

        // Label
        const [lx, ly] = toPx(poly[0]);
        ctx.fillStyle = "#070b12";
        ctx.fillRect(lx + 4, ly + 4, 54, 18);
        ctx.fillStyle = "#f59e0b";
        ctx.font = "600 11px Inter, sans-serif";
        ctx.fillText(`ROI #${idx + 1}`, lx + 9, ly + 17);

        poly.forEach((pt) => {
            const [x, y] = toPx(pt);
            ctx.beginPath();
            ctx.arc(x, y, 4, 0, Math.PI * 2);
            ctx.fillStyle = "#f59e0b";
            ctx.fill();
        });
    });

    // Draw active draft polygon
    if (roiDraftPoints.length > 0) {
        ctx.beginPath();
        roiDraftPoints.forEach((pt, i) => {
            const [x, y] = toPx(pt);
            if (i === 0) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = "#38bdf8";
        ctx.lineWidth = 2;
        ctx.setLineDash([5, 4]);
        ctx.stroke();
        ctx.setLineDash([]);

        roiDraftPoints.forEach((pt) => {
            const [x, y] = toPx(pt);
            ctx.beginPath();
            ctx.arc(x, y, 5, 0, Math.PI * 2);
            ctx.fillStyle = "#38bdf8";
            ctx.fill();
            ctx.strokeStyle = "#ffffff";
            ctx.lineWidth = 1.5;
            ctx.stroke();
        });
    }
}
