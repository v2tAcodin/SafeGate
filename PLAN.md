# Workplace Safety Monitoring System (PPE Detection) - Implementation Plan

## Overview
A complete, robust, low-latency, real-time PPE detection and safety violation monitoring system designed for industrial and workplace environments. Ingests video from RTSP IP cameras (specifically Imou cameras via RTSP/TCP), video files, or webcams, runs YOLOv8 inference with CUDA acceleration and FP16 half precision, detects safety violations based on temporal persistence and ROI polygon rules, records violations into SQLite and evidence snapshots, sends notifications (browser audio and Telegram), and serves an interactive web dashboard with MJPEG live streaming, statistics, and hot-reloadable settings.

---

## Architecture & Module Layout

```
.
├── .env.example              # Environment variables template (camera, telegram, auth, ports)
├── .gitignore                # Ignore .env, evidence/, *.db, models/, __pycache__, .venv
├── config.yaml               # Application configuration (model, RTSP, rules, alerts, web)
├── requirements.txt          # Python dependencies
├── PLAN.md                   # This implementation plan
├── ASSUMPTIONS.md            # Recorded engineering assumptions
├── README.md                 # Setup, run commands, camera configuration, benchmark results
├── app.py                    # Main application entry point (pipeline orchestration + web app)
├── benchmark.py              # Performance benchmark script (FP32 vs FP16 vs TensorRT)
│
├── config/
│   ├── __init__.py
│   └── settings.py           # Configuration loader, validator, and hot-reloader
│
├── storage/
│   ├── __init__.py
│   └── db.py                 # SQLite violation storage, statistics aggregation, retention cleanup
│
├── capture/
│   ├── __init__.py
│   └── rtsp_stream.py        # Dedicated latest-frame capture thread, RTSP/TCP, auto-reconnect with backoff
│
├── inference/
│   ├── __init__.py
│   ├── detector.py           # YOLOv8 inference thread, CUDA/FP16, dynamic model.names mapping, box drawing
│   └── export_tensorrt.py    # TensorRT engine export utility
│
├── rules/
│   ├── __init__.py
│   └── engine.py             # Pure logic rule engine (persistence T, dropout tolerance, cooldown, ROI polygons)
│
├── alerts/
│   ├── __init__.py
│   ├── notifier.py           # Non-blocking Telegram alerts, alert dispatcher
│   └── snapshot.py           # Evidence image saving and retention management
│
├── web/
│   ├── __init__.py
│   ├── app.py                # Flask application, MJPEG streaming, REST APIs (/api/...)
│   ├── templates/
│   │   ├── base.html         # Common layout, dark theme, nav, audio alert engine
│   │   ├── index.html        # Main dashboard (live stream, status badge, latency, violation table)
│   │   ├── stats.html        # Violation stats charts (Chart.js), hourly/daily breakdown
│   │   └── settings.html     # Real-time config & ROI editor
│   └── static/
│       ├── css/style.css     # Clean modern dark theme UI
│       ├── js/dashboard.js   # Live stream telemetry, auto-refresh, audio alerts
│       ├── js/stats.js       # Chart.js visualization logic
│       ├── js/settings.js    # Interactive settings & ROI editor
│       └── audio/alert.mp3   # Violation sound file (or synthesized audio)
│
├── scripts/
│   ├── check_env.py          # Environment diagnostics (CUDA, PyTorch, model, class names, RTSP)
│   ├── test_rtsp.py          # RTSP stream connectivity test (resolution, FPS, TTFF)
│   └── generate_sample.py    # Generates a synthetic/simulated test video with safety violations for tests
│
└── tests/
    ├── __init__.py
    ├── test_rules.py         # Unit tests for rule engine (persistence, dropout, cooldown, ROI, multi-class)
    └── test_integration.py   # Full pipeline integration test (video stream -> inference -> rules -> DB -> evidence)
```

---

## Implementation Order
1. **Config + Storage**: `config/settings.py`, `storage/db.py`, `config.yaml`, `.env.example`, `.gitignore`
2. **Video Capture**: `capture/rtsp_stream.py` (latest frame only, OpenCV FFMPEG TCP, auto-reconnect, status)
3. **Inference Pipeline**: `inference/detector.py` (CUDA device=0, half=True, dynamic class names, fallback to yolov8n.pt, overlay rendering)
4. **Rule Engine & Unit Tests**: `rules/engine.py`, `tests/test_rules.py` (pytest with synthetic detections & fake clock)
5. **Alerts & Storage Integration**: `alerts/notifier.py`, `alerts/snapshot.py`, retention cleanup
6. **Web Dashboard & REST APIs**: `web/app.py`, templates, static CSS/JS, MJPEG generator, basic auth
7. **Diagnostics & Benchmarks**: `scripts/check_env.py`, `scripts/test_rtsp.py`, `inference/export_tensorrt.py`, `benchmark.py`
8. **End-to-End Integration & Verification**: `scripts/generate_sample.py`, `tests/test_integration.py`, live pipeline verification
9. **Documentation**: `README.md`, `ASSUMPTIONS.md`, and comprehensive final report.

