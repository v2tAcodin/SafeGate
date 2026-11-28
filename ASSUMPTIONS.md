# System Assumptions & Design Decisions

This document records all engineering assumptions and design decisions made during the autonomous implementation of the Workplace Safety Monitoring System.

## 1. Camera & RTSP Connection
- **RTSP URL Format**: Imou IP cameras typically use the Dahua/Imou RTSP format:
  `rtsp://admin:{SAFETY_CODE}@{CAMERA_IP}:{RTSP_PORT}/cam/realmonitor?channel=1&subtype={SUBTYPE}`
  - `subtype=0` selects the high-definition main stream.
  - `subtype=1` selects the lower-bandwidth sub stream.
  - If no physical camera is present during local development and testing, `--source` flag can specify a video file path (or `0` for webcam).
- **Transport**: Defaulted to `RTSP over TCP` (`rtsp_transport: tcp` in OpenCV/FFMPEG) to eliminate packet loss, frame dropping, and UDP packet fragmentation artifacts common on Wi-Fi/Ethernet links.
- **Latency Prevention**: A dedicated capture thread reads continuously from the camera and stores only the latest frame in a thread-safe single-slot container, throwing away buffered/queued frames so that display and inference never suffer from latency build-up.

## 2. Model & Fallback Mechanism
- **Model Path**: Expected at `models/best.pt`.
- **Dynamic Class Mapping**: We never hardcode class indices. The detector reads `model.names` (a dict mapping class index `id -> class_name`) at runtime.
- **Violation Class Matching**: The configured `violation_classes` in `config.yaml` are matched against `model.names` values case-insensitively.
- **COCO Fallback Support**: When `models/best.pt` is not present, `yolov8n.pt` (pre-trained on COCO) is automatically downloaded/loaded with a prominent log warning. Because standard COCO does not have `no_helmet`, we included `"person"` in `violation_classes` with a note so that the entire pipeline (detection -> persistence -> violation alert -> snapshot -> SQLite -> audio alert) can be smoke-tested immediately even without a custom trained safety dataset. Once a custom `best.pt` with classes like `no_helmet`, `no_vest` is supplied, it seamlessly switches to PPE classes.

## 3. Hardware & Precision
- **Device**: CUDA `device=0` with FP16 half-precision (`half=True`) for high-throughput inference on the NVIDIA GeForce RTX 3060.
- **Graceful Fallback**: Automatically falls back to CPU (FP32) if CUDA is unavailable, with explicit logging of device and precision.

## 4. Rule Engine (Persistence, Dropout & Cooldown)
- **Temporal Persistence (T)**: An object violation must be continuously detected for at least `persistence_seconds` (default 3.0s) before an incident alert is raised.
- **Dropout Tolerance (G)**: If a target is occluded or momentarily missed for `<= dropout_tolerance_seconds` (default 0.5s), the ongoing persistence timer is NOT reset. If the gap exceeds 0.5s, the state resets.
- **Cooldown**: Once a violation of type `violation_type` is triggered, subsequent alerts for that violation type are suppressed for `cooldown_seconds` (default 30.0s) to prevent spamming SQLite and alerts.
- **ROI Filtering**: If ROI polygon(s) are defined in `config.yaml`, a detection is only evaluated if its bounding box center `(cx, cy)` lies inside at least one active polygon. If `roi_polygons` is empty, the entire frame is evaluated.

## 5. Storage & Evidence Retention
- **Database**: SQLite database stored in `storage/safety_violations.db`. Schema includes `id`, `timestamp`, `camera_id`, `violation_type`, `confidence`, and `image_path`.
- **Retention**: Periodic retention worker checks the evidence directory and database on startup and hourly, purging records and snapshot files older than `retention_days` (default 7 days).

## 6. Web Dashboard & Security
- **Web Framework**: Flask with native Jinja2 templates and vanilla JavaScript (no heavy node/npm dependencies required).
- **Streaming**: Native MJPEG multipart HTTP stream (`multipart/x-mixed-replace; boundary=frame`) for low latency and zero client-side installation.
- **Authentication**: Optional HTTP Basic Auth via `.env` (`AUTH_ENABLED=true`) to secure the dashboard and streaming endpoints if exposed to LAN.

