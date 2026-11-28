/**
 * PPE Sentinel - Statistics & Analytics JavaScript
 */

let hourlyChartInstance = null;
let dailyChartInstance = null;
let typeChartInstance = null;
let cachedStatsData = null;

document.addEventListener("DOMContentLoaded", function () {
    loadStats();
    window.addEventListener("ppe-theme-change", function () {
        if (cachedStatsData) {
            renderAllCharts(cachedStatsData);
        }
    });
});

function getChartThemeTokens() {
    const s = getComputedStyle(document.documentElement);
    const val = (name, fallback) => (s.getPropertyValue(name) || "").trim() || fallback;
    return {
        grid: val("--chart-grid", "rgba(148,163,184,0.1)"),
        tick: val("--chart-tick", "#94a3b8"),
        tooltipBg: val("--chart-tooltip-bg", "#0f1623"),
        tooltipBorder: val("--chart-tooltip-border", "rgba(148,163,184,0.28)"),
        donutBorder: val("--chart-donut-border", "#0f1623"),
        danger: val("--color-danger", "#ef4444"),
        orange: val("--color-orange", "#f97316"),
        warn: val("--color-warn", "#f59e0b"),
        info: val("--color-info", "#38bdf8"),
        safe: val("--color-safe", "#10b981"),
        purple: val("--color-purple", "#a78bfa"),
        font: val("--font-sans", "Inter, sans-serif")
    };
}

function selectStatsDays(days) {
    const sel = document.getElementById("stats-days-select");
    if (sel) sel.value = String(days);
    document.querySelectorAll(".segmented-btn").forEach((btn) => {
        btn.classList.toggle("active", Number(btn.dataset.days) === Number(days));
    });
    const sub = document.getElementById("daily-chart-subtitle");
    if (sub) sub.textContent = `Biến động trong ${days} ngày gần nhất`;
    loadStats();
}

function loadStats() {
    const sel = document.getElementById("stats-days-select");
    const days = (sel && sel.value) || 7;

    fetch(`/api/stats?days=${encodeURIComponent(days)}`)
        .then((res) => res.json())
        .then((data) => {
            cachedStatsData = data;
            renderKPICards(data);
            renderAllCharts(data);
        })
        .catch((err) => {
            console.error("Stats load error:", err);
            if (window.showToast) {
                showToast("Lỗi tải thống kê", "Không thể kết nối API thống kê.", true);
            }
        });
}

function renderAllCharts(data) {
    if (typeof Chart === "undefined") return;
    renderHourlyChart(data.hourly || []);
    renderDailyChart(data.daily || []);
    renderTypeChart(data.by_type || []);
}

function renderKPICards(data) {
    const byType = data.by_type || [];
    const total = byType.reduce((acc, cur) => acc + (cur.count || 0), 0);
    const totalEl = document.getElementById("kpi-total-violations");
    if (totalEl) totalEl.textContent = total.toLocaleString("vi-VN");

    // Today's total from hourly breakdown
    const hourly = data.hourly || [];
    const todayTotal = hourly.reduce((acc, cur) => acc + (cur.count || 0), 0);
    const todayEl = document.getElementById("kpi-today-violations");
    if (todayEl) todayEl.textContent = todayTotal.toLocaleString("vi-VN");

    // Top violation type
    const topEl = document.getElementById("kpi-top-violation");
    const topSubEl = document.getElementById("kpi-top-violation-sub");
    if (topEl) {
        if (byType.length > 0) {
            const top = byType[0];
            const meta = window.getViolationMeta ? window.getViolationMeta(top.violation_type) : { label: top.violation_type };
            topEl.textContent = meta.label;
            topEl.title = meta.label;
            if (topSubEl && total > 0) {
                const pct = ((top.count / total) * 100).toFixed(1);
                topSubEl.textContent = `${top.count} lượt (${pct}% tổng số)`;
            }
        } else {
            topEl.textContent = "Không có";
            if (topSubEl) topSubEl.textContent = "Chưa ghi nhận vi phạm";
        }
    }

    // Peak hour today
    let maxHour = "--";
    let maxCount = 0;
    hourly.forEach((h) => {
        if ((h.count || 0) > maxCount) {
            maxCount = h.count;
            maxHour = h.hour;
        }
    });
    const peakEl = document.getElementById("kpi-peak-hour");
    if (peakEl) {
        peakEl.textContent = maxCount > 0 ? `${maxHour}:00` : "--:--";
    }
}

function baseTooltipConfig(t) {
    return {
        backgroundColor: t.tooltipBg,
        borderColor: t.tooltipBorder,
        borderWidth: 1,
        titleColor: "#f8fafc",
        bodyColor: "#cbd5e1",
        padding: 10,
        cornerRadius: 8,
        titleFont: { family: t.font, weight: "600", size: 12 },
        bodyFont: { family: t.font, size: 12 }
    };
}

function renderHourlyChart(hourlyData) {
    const ctx = document.getElementById("hourlyChart");
    if (!ctx) return;

    const t = getChartThemeTokens();
    const labels = hourlyData.map((d) => `${d.hour}:00`);
    const counts = hourlyData.map((d) => d.count);

    if (hourlyChartInstance) hourlyChartInstance.destroy();

    hourlyChartInstance = new Chart(ctx, {
        type: "bar",
        data: {
            labels: labels,
            datasets: [
                {
                    label: "Vi phạm hôm nay",
                    data: counts,
                    backgroundColor: "rgba(239, 68, 68, 0.78)",
                    hoverBackgroundColor: t.danger,
                    borderColor: t.danger,
                    borderWidth: 1,
                    borderRadius: 6,
                    maxBarThickness: 28
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
                tooltip: baseTooltipConfig(t)
            },
            scales: {
                x: {
                    grid: { display: false },
                    ticks: { color: t.tick, font: { family: t.font, size: 11 }, maxRotation: 45 }
                },
                y: {
                    beginAtZero: true,
                    grid: { color: t.grid },
                    ticks: { color: t.tick, font: { family: t.font, size: 11 }, precision: 0 }
                }
            }
        }
    });
}

function renderDailyChart(dailyData) {
    const canvas = document.getElementById("dailyChart");
    if (!canvas) return;

    const t = getChartThemeTokens();
    const labels = dailyData.map((d) => {
        const parts = String(d.date || "").split("-");
        return parts.length === 3 ? `${parts[2]}/${parts[1]}` : d.date;
    });
    const counts = dailyData.map((d) => d.count);

    if (dailyChartInstance) dailyChartInstance.destroy();

    const ctx2d = canvas.getContext("2d");
    const gradient = ctx2d.createLinearGradient(0, 0, 0, 280);
    gradient.addColorStop(0, "rgba(245, 158, 11, 0.34)");
    gradient.addColorStop(1, "rgba(245, 158, 11, 0.0)");

    dailyChartInstance = new Chart(canvas, {
        type: "line",
        data: {
            labels: labels,
            datasets: [
                {
                    label: "Số vi phạm",
                    data: counts,
                    fill: true,
                    backgroundColor: gradient,
                    borderColor: t.warn,
                    tension: 0.35,
                    borderWidth: 2.5,
                    pointBackgroundColor: t.warn,
                    pointBorderColor: t.donutBorder,
                    pointBorderWidth: 2,
                    pointRadius: 4,
                    pointHoverRadius: 6
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
                tooltip: baseTooltipConfig(t)
            },
            scales: {
                x: {
                    grid: { color: t.grid },
                    ticks: { color: t.tick, font: { family: t.font, size: 11 } }
                },
                y: {
                    beginAtZero: true,
                    grid: { color: t.grid },
                    ticks: { color: t.tick, font: { family: t.font, size: 11 }, precision: 0 }
                }
            }
        }
    });
}

function renderTypeChart(typeData) {
    const ctx = document.getElementById("typeChart");
    if (!ctx) return;

    const t = getChartThemeTokens();
    const labels = typeData.map((d) => {
        const meta = window.getViolationMeta ? window.getViolationMeta(d.violation_type) : { label: d.violation_type };
        return meta.label;
    });
    const counts = typeData.map((d) => d.count);

    const colorForType = (vType, idx) => {
        const key = String(vType || "").toLowerCase();
        if (key === "no_helmet") return t.danger;
        if (key === "no_vest") return t.orange;
        if (key === "no_mask") return t.warn;
        if (key === "person") return t.purple;
        const fallback = [t.danger, t.orange, t.info, t.purple, t.safe, t.warn];
        return fallback[idx % fallback.length];
    };

    const bgColors = typeData.map((d, idx) => colorForType(d.violation_type, idx));

    if (typeChartInstance) typeChartInstance.destroy();

    typeChartInstance = new Chart(ctx, {
        type: "doughnut",
        data: {
            labels: labels.length > 0 ? labels : ["Chưa có vi phạm"],
            datasets: [
                {
                    data: counts.length > 0 ? counts : [1],
                    backgroundColor: counts.length > 0 ? bgColors : ["rgba(148,163,184,0.25)"],
                    borderWidth: 2,
                    borderColor: t.donutBorder,
                    hoverOffset: 8
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            cutout: "62%",
            plugins: {
                tooltip: baseTooltipConfig(t),
                legend: {
                    position: "right",
                    labels: {
                        color: t.tick,
                        padding: 16,
                        usePointStyle: true,
                        pointStyle: "circle",
                        font: { family: t.font, size: 12, weight: "500" }
                    }
                }
            }
        }
    });
}

function exportViolationsCSV() {
    const btn = document.getElementById("export-csv-btn");
    if (btn) btn.disabled = true;

    fetch("/api/violations?limit=200")
        .then((res) => res.json())
        .then((data) => {
            const rows = data.violations || [];
            if (rows.length === 0) {
                showToast("Không có dữ liệu", "Hiện chưa có bản ghi vi phạm để xuất CSV.", false);
                return;
            }
            const headers = ["ID", "Thời gian", "Camera", "Loại vi phạm", "Nhãn tiếng Việt", "Độ tin cậy (%)", "Đường dẫn ảnh"];
            const escapeCSV = (val) => `"${String(val ?? "").replace(/"/g, '""')}"`;

            const csvLines = [headers.map(escapeCSV).join(",")];
            rows.forEach((r) => {
                const meta = window.getViolationMeta ? window.getViolationMeta(r.violation_type) : { label: r.violation_type };
                const timeVN = window.formatDateTimeVN ? window.formatDateTimeVN(r.timestamp) : r.timestamp;
                const conf = ((Number(r.confidence) || 0) * 100).toFixed(1);
                csvLines.push(
                    [r.id, timeVN, r.camera_id, r.violation_type, meta.label, conf, r.image_path].map(escapeCSV).join(",")
                );
            });

            // UTF-8 BOM for proper Vietnamese rendering in Excel
            const blob = new Blob(["\uFEFF" + csvLines.join("\r\n")], { type: "text/csv;charset=utf-8;" });
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            const dateStr = new Date().toISOString().slice(0, 10).replace(/-/g, "");
            a.href = url;
            a.download = `ppe_violations_${dateStr}.csv`;
            a.click();
            URL.revokeObjectURL(url);

            showToast("Xuất CSV thành công", `Đã tải xuống ${rows.length} bản ghi vi phạm.`, "success");
        })
        .catch((err) => {
            console.error("CSV export error:", err);
            showToast("Lỗi xuất CSV", "Không thể tải dữ liệu vi phạm.", true);
        })
        .finally(() => {
            if (btn) btn.disabled = false;
        });
}
