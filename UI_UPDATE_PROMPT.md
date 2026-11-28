# Prompt: Cập nhật giao diện PPE Sentinel

> Copy toàn bộ phần bên dưới đường kẻ và dán cho AI agent. Các chỗ `[TÙY CHỌN]` có thể sửa theo ý muốn trước khi gửi.

---

## Vai trò
Bạn là một Senior Frontend Engineer / UI Designer chuyên về dashboard giám sát công nghiệp (SCADA, VMS, SOC). Hãy nâng cấp giao diện web của dự án **PPE Sentinel** – hệ thống giám sát an toàn lao động realtime (YOLOv8 phát hiện thiếu mũ bảo hộ `no_helmet`, thiếu áo phản quang `no_vest`) trong thư mục hiện tại.

## Bối cảnh kỹ thuật (BẮT BUỘC đọc trước khi sửa)
- Backend: Flask + Jinja2 (`web/app.py`). **Không** dùng React/Vue/Node/build step. Chỉ HTML + CSS thuần + Vanilla JS. Chart.js 4 qua CDN đã có.
- File giao diện:
  - `web/templates/base.html` – layout, navbar, modal bằng chứng, toast, âm thanh cảnh báo Web Audio
  - `web/templates/index.html` – Live Stream + bảng vi phạm
  - `web/templates/stats.html` – KPI + 3 biểu đồ Chart.js
  - `web/templates/settings.html` – form cấu hình (slider, number, select, checkbox, textarea JSON ROI)
  - `web/static/css/style.css` – theme tối, CSS variables trong `:root`
  - `web/static/js/dashboard.js`, `stats.js`, `settings.js`
- API (giữ nguyên, không đổi contract): `/video_feed` (MJPEG), `/api/status`, `/api/violations`, `/api/stats?days=N`, `/api/settings` (GET/POST), `/api/events` (SSE), `/evidence/<file>`.

## Ràng buộc KHÔNG được phá vỡ
1. **Giữ nguyên toàn bộ `id` mà JS đang dùng**, ví dụ: `video-stream`, `video-overlay-banner`, `stream-meta-resolution`, `fps-val`, `inf-latency-val`, `e2e-latency-val`, `device-val`, `active-viol-count`, `violations-tbody`, `filter-type`, `filter-date`, `total-count-label`, `camera-status-pill`, `camera-status-text`, `sound-toggle-btn`, `sound-state-text`, `evidence-modal`, `modal-image`, `modal-title`, `modal-details`, `toast-container`, `kpi-total-violations`, `kpi-top-violation`, `kpi-peak-hour`, `hourlyChart`, `dailyChart`, `typeChart`, `stats-days-select`, tất cả `set-*`, `save-settings-btn`, `settings-alert-banner`. Trước khi sửa, hãy grep `getElementById` / `querySelector` trong `web/static/js/` để lập danh sách đầy đủ.
2. Giữ các hàm global đang được gọi từ HTML: `loadViolations()`, `resetFilters()`, `handleStreamError()`, `loadStats()`, `saveSettings()`, `syncRange()`, `syncNumber()`, `openEvidenceModal()`, `closeEvidenceModal()`, `showToast()`, `playViolationSound()`.
3. Giữ các class trạng thái mà JS toggle (`hidden`, `status-online/offline/connecting/reconnecting`, `sound-muted`, `toast-*`, `active`…) – nếu đổi tên thì phải sửa đồng bộ trong JS.
4. Không thay đổi logic Python ngoài `web/` (capture, inference, rules, alerts, storage).
5. Không thêm thư viện nặng. Cho phép: Google Fonts (Inter + JetBrains Mono) và một bộ icon SVG inline hoặc Lucide qua CDN `[TÙY CHỌN]`. Phải có fallback khi offline (hệ thống chạy trong mạng LAN nhà máy).

## Mục tiêu thiết kế
**Phong cách:** “Industrial Command Center” – tối, chuyên nghiệp, dễ đọc từ xa trên màn hình giám sát, màu cảnh báo nổi bật nhưng không chói. `[TÙY CHỌN: hoặc Light theme / Glassmorphism / theo màu nhận diện công ty: ___ ]`

**Design system (định nghĩa lại trong `:root`):**
- Nền nhiều lớp: `--bg-base`, `--bg-surface`, `--bg-elevated`, viền mảnh 1px bán trong suốt.
- Màu ngữ nghĩa: an toàn (xanh lá), cảnh báo (vàng hổ phách – màu đặc trưng ngành an toàn), nguy hiểm (đỏ), thông tin (xanh dương). Mỗi màu có biến `-soft` cho nền badge.
- Typography: Inter cho UI, JetBrains Mono (tabular-nums) cho số liệu FPS/latency/timestamp. Thang cỡ chữ nhất quán.
- Spacing 4px grid, radius 8/12/16, shadow 3 cấp, transition 150–250ms.
- Hỗ trợ **toggle Dark/Light** (lưu `localStorage`, tôn trọng `prefers-color-scheme`) `[TÙY CHỌN]`.

## Yêu cầu theo từng màn hình

### 1. Layout chung (`base.html`)
- Chuyển navbar ngang thành **sidebar trái thu gọn được** (icon + nhãn; thu thành icon-only, lưu trạng thái), topbar mỏng chứa: tên trang, trạng thái camera (pill có chấm nhấp nháy theo trạng thái), đồng hồ thời gian thực, nút âm thanh, nút đổi theme.
- Trên mobile (<768px): sidebar thành drawer/bottom nav.
- Toast: đặt góc trên phải, có icon, thanh tiến trình thời gian, nút đóng, xếp chồng mượt.
- Modal bằng chứng: ảnh lớn có zoom (click để phóng to), thông tin dạng lưới (loại vi phạm, camera, thời gian, độ tin cậy dạng progress bar), nút **Tải ảnh** và điều hướng ← → giữa các vi phạm, đóng bằng phím `Esc`.

### 2. Live Monitor (`index.html`)
- Video chiếm vùng chính, tỉ lệ 16:9, góc bo, overlay góc trên trái: badge `● LIVE` + tên camera + độ phân giải; góc trên phải: nút fullscreen và chụp nhanh `[TÙY CHỌN]`.
- Trạng thái mất kết nối: overlay mờ + spinner + thông báo “Đang kết nối lại…”, không để icon ảnh vỡ.
- Thanh telemetry thành **dãy stat card nhỏ** (FPS, Model latency, E2E latency, Thiết bị, Vi phạm đang diễn ra) với icon, số mono lớn, màu theo ngưỡng (ví dụ latency > 50ms chuyển vàng, > 100ms chuyển đỏ).
- Khi có vi phạm mới (SSE): viền video nháy đỏ 1–2 giây, card “Vi phạm đang diễn ra” rung nhẹ, toast hiện ra.
- Nhật ký vi phạm (cột phải): chuyển từ bảng sang **danh sách card/timeline** gồm thumbnail, badge loại vi phạm có màu riêng (no_helmet = đỏ, no_vest = cam), thời gian tương đối (“2 phút trước”, hover hiện giờ đầy đủ), độ tin cậy. Mục mới chèn có animation slide-in + highlight. Vẫn render vào `#violations-tbody` hoặc cập nhật JS tương ứng.
- Bộ lọc gọn trên một hàng; empty state có minh họa + câu “Chưa có vi phạm nào – khu vực đang an toàn ✅”; skeleton loading thay cho chữ “Loading…”.

### 3. Thống kê (`stats.html`)
- 4 KPI card (thêm “Vi phạm hôm nay” nếu dữ liệu `/api/stats` cho phép, nếu không thì giữ 3), có icon nền tròn, số lớn, mô tả nhỏ.
- Chọn khoảng thời gian dạng **segmented control** (7 / 14 / 30 ngày) thay cho `<select>` (giữ `#stats-days-select` hoặc cập nhật `stats.js`).
- Biểu đồ: đồng bộ màu với design system, gradient fill cho line chart, bo góc cột, doughnut cho phân loại, tooltip tối, font Inter, tự đổi màu khi đổi theme, `maintainAspectRatio:false` với chiều cao cố định.
- Thêm nút **Xuất CSV** dữ liệu vi phạm (client-side từ `/api/violations`) `[TÙY CHỌN]`.

### 4. Cấu hình (`settings.html`)
- Chia thành các nhóm có tab hoặc card có tiêu đề + mô tả: Mô hình & Suy luận / Luật & Thời gian / Vùng giám sát ROI / Cảnh báo & Lưu trữ.
- Slider có hiển thị giá trị trực tiếp, tooltip giải thích từng tham số (icon ⓘ).
- Checkbox thành **toggle switch**.
- ROI: giữ textarea JSON nhưng thêm validate JSON realtime (viền đỏ + thông báo lỗi) `[TÙY CHỌN nâng cao: canvas vẽ polygon trực tiếp lên ảnh snapshot từ /video_feed, đồng bộ ra textarea]`.
- Thanh **sticky save bar** xuất hiện ở đáy khi có thay đổi chưa lưu (“Bạn có thay đổi chưa lưu · Hủy · Lưu cấu hình”), nút lưu có trạng thái loading/thành công.

## Ngôn ngữ
`[TÙY CHỌN]` Việt hóa toàn bộ nhãn giao diện sang **tiếng Việt** (giữ thuật ngữ kỹ thuật như FPS, IoU, ROI). Định dạng thời gian `dd/MM/yyyy HH:mm:ss`, múi giờ Asia/Ho_Chi_Minh. Đặt `<html lang="vi">`.

## Chất lượng & Accessibility
- Responsive: 1920px (màn hình giám sát), 1366px (laptop), 768px (tablet), 375px (điện thoại).
- Tương phản màu đạt WCAG AA; focus ring rõ ràng; điều hướng được bằng bàn phím; `aria-label` cho nút chỉ có icon; `aria-live="polite"` cho toast và số vi phạm.
- Tôn trọng `prefers-reduced-motion`.
- Không có lỗi console; không làm giảm FPS stream (không đặt filter/blur nặng lên thẻ `<img>` video).
- CSS tổ chức theo section có comment: tokens → base → layout → components → pages → utilities → responsive.

## Quy trình thực hiện
1. Đọc toàn bộ file trong `web/` và lập danh sách id/class/hàm mà JS phụ thuộc.
2. Trình bày ngắn gọn kế hoạch thay đổi (cấu trúc layout mới + bảng màu) trước khi code.
3. Cập nhật theo thứ tự: `style.css` (tokens + components) → `base.html` → `index.html` + `dashboard.js` → `stats.html` + `stats.js` → `settings.html` + `settings.js`.
4. Chạy `python app.py --source sample_ppe.mp4`, mở http://127.0.0.1:5000, kiểm tra cả 3 trang: stream hiển thị, bảng vi phạm tải được, biểu đồ vẽ đúng, lưu cấu hình thành công, âm thanh + toast hoạt động khi có vi phạm.
5. Chạy `pytest -v` để đảm bảo không hỏng test hiện có.
6. Báo cáo: danh sách file đã sửa, ảnh chụp màn hình trước/sau, và mọi id/hàm đã đổi tên (nếu có).

## Tiêu chí hoàn thành
- [ ] Giao diện mới nhất quán trên cả 3 trang, đúng design system.
- [ ] Mọi chức năng cũ vẫn hoạt động (stream, SSE, lọc, modal, biểu đồ, lưu cấu hình, âm thanh).
- [ ] Responsive và không có lỗi console.
- [ ] `pytest -v` pass.
