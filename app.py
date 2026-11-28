"""Main Application Entrypoint for Workplace Safety Monitoring System.

Orchestrates:
1. Video Capture Thread (RTSP over TCP, single latest frame, auto-reconnect)
2. YOLOv8 Inference Pipeline (CUDA RTX 3060, FP16 half precision, overlay rendering)
3. Rule Engine (Persistence threshold T, dropout tolerance, cooldown, ROI polygons)
4. Alert & Evidence Dispatcher (SQLite persistence, snapshot creation, Telegram alert)
5. Flask Web Dashboard (MJPEG streaming, real-time telemetry, Chart.js stats, hot-reload settings)
"""

import argparse
import logging
import os
import signal
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

# Fix Windows console UTF-8 encoding
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from alerts.notifier import AlertDispatcher
from alerts.snapshot import EvidenceManager
from capture.rtsp_stream import RTSPStreamCapture
from config.settings import AppConfig, get_config
from inference.detector import PPEInferencePipeline
from rules.engine import RuleEngine
from storage.db import ViolationDatabase, get_db
from web.app import create_web_app


def setup_logging(log_dir: str = "logs") -> logging.Logger:
    """Configure console logging and rotating file logging."""
    os.makedirs(log_dir, exist_ok=True)
    log_file = Path(log_dir) / "ppe_monitor.log"

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.handlers.clear()

    # Formatter
    formatter = logging.Formatter(
        "[%(asctime)s] [%(levelname)s] [%(name)s]: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    # Rotating file handler (5MB per file, up to 5 backups)
    file_handler = RotatingFileHandler(
        str(log_file),
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    return logging.getLogger("ppe.main")


def main():
    parser = argparse.ArgumentParser(
        description="Workplace Safety Monitoring System (PPE Detection)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--source",
        type=str,
        default=None,
        help="Video source: RTSP URL, local video file path, or webcam index (e.g. 0). If omitted, uses RTSP URL built from .env.",
    )
    parser.add_argument(
        "--host",
        type=str,
        default=None,
        help="Host address for web server (default from .env or 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Port for web server (default from .env or 5000)",
    )
    parser.add_argument(
        "--no-loop",
        action="store_true",
        help="Do not loop video files upon reaching EOF.",
    )
    args = parser.parse_args()

    logger = setup_logging()
    logger.info("Starting Workplace Safety Monitoring System...")

    # 1. Configuration
    cfg = get_config()

    # Determine video source
    source = args.source
    if source is None:
        source = cfg.build_rtsp_url()
        # If camera IP is default 127.0.0.1 and sample_ppe.mp4 exists, give helpful tip
        if cfg.env.camera_ip == "127.0.0.1" and Path("sample_ppe.mp4").exists():
            logger.info("No specific --source provided and default CAMERA_IP=127.0.0.1 detected. Using sample_ppe.mp4 for demonstration.")
            source = "sample_ppe.mp4"

    logger.info("Target Video Source: %s", source)

    # 2. Database and Evidence Storage
    db = get_db(cfg.storage.db_path)
    evidence_mgr = EvidenceManager(cfg.alerts.evidence_dir)

    # 3. Alert Dispatcher (Telegram + DB + Evidence Retention)
    dispatcher = AlertDispatcher(db=db, evidence_mgr=evidence_mgr, config=cfg)
    dispatcher.start_retention_worker()

    # 4. Rule Engine (Persistence, Dropout, Cooldown, ROI)
    rule_engine = RuleEngine(
        persistence_seconds=cfg.rules.persistence_seconds,
        dropout_tolerance_seconds=cfg.rules.dropout_tolerance_seconds,
        cooldown_seconds=cfg.rules.cooldown_seconds,
        roi_polygons=cfg.rules.roi_polygons,
        violation_classes=cfg.model.violation_classes,
    )

    # 5. Video Capture Thread (RTSP over TCP, single latest frame, auto-reconnect)
    capture = RTSPStreamCapture(
        source=source,
        loop=not args.no_loop,
        initial_delay=cfg.camera.reconnect_initial_delay_sec,
        max_delay=cfg.camera.reconnect_max_delay_sec,
        backoff_factor=cfg.camera.reconnect_backoff_factor,
        transport=cfg.camera.transport,
    )
    capture.start()

    # 6. Inference Pipeline Thread (RTX 3060 CUDA, FP16 half precision, overlay rendering)
    pipeline = PPEInferencePipeline(
        capture=capture,
        rule_engine=rule_engine,
        on_violation_callback=dispatcher.dispatch,
        config=cfg,
    )
    pipeline.start()

    # 7. Flask Web Dashboard
    app = create_web_app(pipeline=pipeline, dispatcher=dispatcher, config=cfg)

    host = args.host or cfg.env.web_host
    port = args.port or cfg.env.web_port

    logger.info("=" * 65)
    logger.info("PPE Safety Monitoring System is LIVE!")
    logger.info("  Web Dashboard: http://%s:%d", host, port)
    logger.info("  Live Stream:   http://%s:%d/video_feed", host, port)
    logger.info("  Analytics:     http://%s:%d/stats", host, port)
    logger.info("  Settings:      http://%s:%d/settings", host, port)
    logger.info("=" * 65)

    # Graceful Shutdown Handler
    def shutdown_gracefully(signum=None, frame=None):
        logger.info("\nReceived shutdown signal. Stopping pipeline gracefully...")
        pipeline.stop()
        capture.stop()
        dispatcher.stop()
        logger.info("All pipeline threads released. System exit.")
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown_gracefully)
    signal.signal(signal.SIGTERM, shutdown_gracefully)

    try:
        # Run Flask server (threaded=True for simultaneous video streaming & dashboard requests)
        app.run(host=host, port=port, debug=False, threaded=True, use_reloader=False)
    except KeyboardInterrupt:
        shutdown_gracefully()
    except Exception as e:
        logger.error("Web server error: %s", e)
        shutdown_gracefully()


if __name__ == "__main__":
    main()

