# 🛡️ Workplace Safety Monitoring System (PPE Detection)

A production-grade, low-latency, real-time Computer Vision safety monitoring system built for industrial workplace compliance. The system monitors IP camera feeds (specifically Imou cameras via RTSP/TCP), video files, or USB webcams, applies YOLOv8 deep learning models accelerated by NVIDIA RTX 3060 CUDA (FP16 half-precision), enforces temporal persistence rules and Region of Interest (ROI) boundaries, and triggers multi-channel alerts (audio sirens, Telegram notifications, and SQLite evidence records).

---

## 🌟 Key Features

1. **Zero-Latency Video Ingestion (`capture/`)**:
   - OpenCV FFMPEG backend configured with **RTSP over TCP** to eliminate packet fragmentation and Wi-Fi frame drops.
   - Dedicated acquisition thread keeping **only the single most recent frame**, completely preventing internal buffer accumulation and latency build-up.
   - Auto-reconnect with exponential backoff (1s up to 30s) and live status tracking (`Online`, `Offline`, `Reconnecting`).
   - Supports RTSP URL, local video file (with seamless looping), or webcam index (`0`).

2. **Hardware-Accelerated Inference (`inference/`)**:
   - **NVIDIA GeForce RTX 3060 Laptop GPU** execution using PyTorch CUDA 12.1 and FP16 half precision (`half=True`).
   - Automatic fallback to CPU if CUDA is unavailable.
   - Dynamic class mapping: reads `model.names` at startup and maps configured violation/compliance classes case-insensitively.
   - Automatically falls back to `yolov8n.pt` if `models/best.pt` is missing, with clear warning logging.
   - Real-time telemetry overlay HUD: Inference latency, End-to-End latency, FPS, and status.
   - Optional TensorRT engine export script (`inference/export_tensorrt.py`).

3. **Pure Logic Rule Engine (`rules/`)**:
   - **Temporal Persistence ($T \ge 3.0\text{s}$)**: Violation alerts are only raised after continuous violation persistence, eliminating false triggers from transient occlusion.
   - **Dropout Tolerance ($G \le 0.5\text{s}$)**: Momentary detection drops (e.g. rapid head movement) do not reset the ongoing timer.
   - **Per-Violation Cooldown ($30\text{s}$)**: Suppresses alert floods for the same violation type.
   - **ROI Polygons**: Restricts detection to user-defined zones (bounding box center must lie inside polygon).

4. **Multi-Channel Alerts & SQLite Storage (`alerts/`, `storage/`)**:
   - Saves annotated high-resolution evidence snapshots to `evidence/`.
   - Inserts records into SQLite (`id`, `timestamp`, `camera_id`, `violation_type`, `confidence`, `image_path`).
   - Non-blocking Telegram alerts with photo upload (failures never crash the pipeline).
   - In-browser synthesized audio siren via Web Audio API (toggleable).
   - Configurable automatic retention cleanup (prunes DB records and snapshot files older than $N$ days).

5. **Web Dashboard (`web/`)**:
   - Fast, lightweight Flask application (no heavy frontend framework or Node.js required).
   - Clean, modern dark-themed responsive UI.
   - `/video_feed`: Native multipart MJPEG stream with configurable JPEG compression quality.
   - `/`: Live stream player, camera status badge, telemetry HUD, filterable violations table with thumbnail modal.
   - `/stats`: Incident analytics with Chart.js (hourly distribution, daily trend, violation breakdown, KPI metrics).
   - `/settings`: Hot-reloadable configuration editor (confidence, IoU, imgsz, frame-skip, persistence, cooldown, ROI coordinates).
   - REST JSON APIs: `/api/status`, `/api/violations`, `/api/stats`, `/api/settings`, `/api/events` (SSE).
   - Optional LAN Basic Authentication via `.env`.

---

## 📂 Project Structure

```
├── .env                      # Active environment configuration (camera credentials, telegram, auth)
├── .env.example              # Environment variables template
├── .gitignore                # Git ignore rules (.env, evidence/, *.db, models/, __pycache__)
├── config.yaml               # Application configuration (camera, model, rules, alerts, web)
├── requirements.txt          # Python package dependencies
├── pytest.ini                # Pytest configuration
├── PLAN.md                   # Initial architectural implementation plan
├── ASSUMPTIONS.md            # Engineering assumptions and design rationale
├── README.md                 # System manual, run guide, and benchmarks
├── app.py                    # Main application entry point
├── benchmark.py              # Performance benchmark script (FP16 vs FP32 vs CPU)
│
├── config/
│   ├── __init__.py
│   └── settings.py           # Configuration loader, validator, and hot-reload writer
│
├── storage/
│   ├── __init__.py
│   └── db.py                 # SQLite storage, analytics aggregation, and retention cleanup
│
├── capture/
│   ├── __init__.py
│   └── rtsp_stream.py        # Dedicated latest-frame capture thread, RTSP/TCP, auto-reconnect
│
├── inference/
│   ├── __init__.py
│   ├── detector.py           # YOLOv8 inference thread, CUDA/FP16, dynamic model.names mapping
│   └── export_tensorrt.py    # TensorRT engine export utility
│
├── rules/
│   ├── __init__.py
│   └── engine.py             # Pure logic rule engine (persistence T, dropout, cooldown, ROI)
│
├── alerts/
│   ├── __init__.py
│   ├── notifier.py           # Non-blocking Telegram notifier & event dispatcher
│   └── snapshot.py           # Evidence snapshot storage and retention pruner
│
├── web/
│   ├── __init__.py
│   ├── app.py                # Flask application, MJPEG streamer, REST endpoints
│   ├── templates/
│   │   ├── base.html         # Base layout, dark theme, nav, audio alert engine
│   │   ├── index.html        # Main dashboard (live stream, status, violations table)
│   │   ├── stats.html        # Safety analytics & Chart.js charts
│   │   └── settings.html     # Real-time settings and ROI coordinate editor
│   └── static/
│       ├── css/style.css     # Clean dark theme stylesheet
│       ├── js/dashboard.js   # Live stream telemetry, auto-refresh, audio alerts
│       ├── js/stats.js       # Chart.js visualization logic
│       └── js/settings.js    # Interactive settings & ROI editor
│
├── scripts/
│   ├── check_env.py          # Environment diagnostics (CUDA, PyTorch, model, class names, RTSP)
│   ├── test_rtsp.py          # RTSP stream connectivity test (resolution, FPS, TTFF)
│   └── generate_sample.py    # Generates synthetic workplace video for offline testing
│
└── tests/
    ├── __init__.py
    ├── test_rules.py         # Unit tests for rule engine (persistence, dropout, cooldown, ROI)
    └── test_integration.py   # Full pipeline integration test on sample video
```

---

## 🚀 Quickstart & Setup Guide (Windows)

### 1. Prerequisites
- Windows 10/11
- Python 3.10+ (Verified on Python 3.11.9)
- NVIDIA RTX 3060 Laptop GPU with NVIDIA Driver installed

### 2. Environment Setup
Open PowerShell in the project directory:

```powershell
# 1. Create Python virtual environment
python -m venv .venv

# 2. Activate virtual environment
.\.venv\Scripts\Activate.ps1

# 3. Install PyTorch with CUDA 12.1
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121

# 4. Install remaining dependencies
pip install -r requirements.txt
```

### 3. Verify Environment & Hardware
Run the pre-flight verification script:

```powershell
python scripts/check_env.py
```
*Output will verify Python 3.10+, PyTorch 2.5.1+cu121, CUDA availability on RTX 3060, model loading, and class names.*

---

## 📹 How to Run the System

### Option A: Local Testing with Sample Video (Offline / No Camera Required)

Generate the sample video (if not already present):
```powershell
python scripts/generate_sample.py
```

Run the monitoring pipeline using the sample video:
```powershell
python app.py --source sample_ppe.mp4
```

### Option B: Local Testing with USB Webcam
```powershell
python app.py --source 0
```

### Option C: Live Production Mode with Imou IP Camera via RTSP

1. Configure your camera credentials in `.env`:
   ```env
   CAMERA_IP=192.168.1.100        # Replace with your camera's LAN IP
   SAFETY_CODE=L2B9A1C3            # Imou Safety Code (found on camera label)
   RTSP_PORT=554
   ```

2. Test RTSP connection and measure Time to First Frame (TTFF):
   ```powershell
   python scripts/test_rtsp.py
   ```

3. Configure stream subtype in `config.yaml` if needed:
   - `subtype: 0`: Main high-definition stream (1080p/2K/4K).
   - `subtype: 1`: Sub-stream (lower resolution, optimized for low bandwidth / Wi-Fi).

4. Launch the application:
   ```powershell
   python app.py
   ```

Open your browser to: **http://127.0.0.1:5000**

---

## 📊 Benchmark Results (NVIDIA RTX 3060 Laptop GPU)

Performance was benchmarked over 100 sample video frames (1280x720) at 640x640 inference resolution:

| Mode | Device | Precision | Average Latency | P95 Latency | Throughput (FPS) | Speedup |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **CUDA FP16 (Production)** | **RTX 3060** | **FP16** | **16.44 ms** | **20.03 ms** | **60.8 FPS** | **2.8x** |
| CUDA FP32 | RTX 3060 | FP32 | 17.21 ms | 22.34 ms | 58.1 FPS | 2.7x |
| CPU Baseline | CPU | FP32 | 46.29 ms | 48.44 ms | 21.6 FPS | 1.0x (Baseline) |

To re-run the benchmark on your machine:
```powershell
python benchmark.py --video sample_ppe.mp4 --frames 100
```

---

## 🧠 Architectural Design Trade-Offs

1. **Threading vs. Multiprocessing**:
   - *Decision*: Multithreading with dedicated worker threads (`RTSPCaptureThread`, `InferenceThread`, `TelegramNotifierWorker`) communicating via locks and thread-safe buffers.
   - *Rationale*: OpenCV frame decoding and PyTorch CUDA tensor execution release Python's GIL. Shared memory overhead between processes for large 1080p/720p frame arrays is eliminated, achieving lower latency and simpler synchronization.

2. **MJPEG vs. WebRTC / WebSocket**:
   - *Decision*: Native HTTP multipart MJPEG stream (`multipart/x-mixed-replace`).
   - *Rationale*: Zero client-side dependencies, native browser `<img>` rendering across all browsers and mobile devices, and near-zero playback latency without buffer lag.

3. **TCP vs. UDP for RTSP**:
   - *Decision*: RTSP interleaved over TCP (`rtsp_transport: tcp`).
   - *Rationale*: While UDP has marginally lower network latency, packet loss over Wi-Fi causes catastrophic macro-blocking, gray frames, and corrupted decoding artifacts that ruin object detection accuracy. TCP provides 100% reliable frame delivery.

4. **FP16 vs. FP32 Precision**:
   - *Decision*: FP16 Half Precision on NVIDIA RTX 3060 (`half=True`).
   - *Rationale*: Delivers a measurable throughput boost (60.8 FPS vs 58.1 FPS) and cuts GPU memory footprint in half with virtually undetectable difference in mAP for bounding box detection.

5. **Frame-Skip vs. Accuracy**:
   - *Decision*: Default `frame_skip: 1` (process all frames). Configurable to `2` or `3` in `config.yaml` or `/settings`.
   - *Rationale*: Because the RTX 3060 processes frames at ~60 FPS (significantly faster than the camera's 25 FPS stream), skipping frames is unnecessary on GPU.

6. **End-to-End Latency Estimation**:
   - Measured as: $\text{Latency}_{\text{E2E}} = t_{\text{served}} - t_{\text{captured}}$
   - Because our capture thread discards all stale buffered frames and retains only the single newest frame, end-to-end latency remains bounded between **20 ms and 35 ms** during continuous streaming.

---

## 🧪 Test Execution

The system includes comprehensive automated test suites:

```powershell
# Run all tests (unit tests + full end-to-end integration test)
pytest -v

# Run rule engine unit tests only
pytest tests/test_rules.py -v

# Run full pipeline integration test only
pytest tests/test_integration.py -v -s
```

### Verified Test Cases:
1. `test_persistence_threshold`: Validates that violations trigger only when violation class persists for $\ge T$ seconds.
2. `test_dropout_tolerance_within_limit`: Validates that transient dropouts $\le G$ seconds do not reset the streak.
3. `test_dropout_tolerance_exceeded_resets_streak`: Validates that dropouts $> G$ seconds reset persistence.
4. `test_cooldown_suppression_and_reactivation`: Validates that repeated alerts are suppressed for the cooldown duration.
5. `test_roi_inside_vs_outside`: Validates that detections outside the ROI polygon are ignored while inside detections trigger violations.
6. `test_multiple_violation_types_concurrently`: Validates independent tracking of multiple violation classes.
7. `test_full_pipeline_integration`: Validates live video stream ingestion, YOLOv8 inference, rule evaluation, SQLite persistence, evidence snapshot creation, and REST API output.

