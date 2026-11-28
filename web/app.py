"""Flask Web Application for Workplace Safety Monitoring System.

Provides MJPEG streaming, live dashboard, statistics with Chart.js,
dynamic configuration editing with hot reload, REST APIs, and optional LAN Basic Auth.
"""

import base64
import json
import logging
import os
import queue
import threading
import time
from functools import wraps
from pathlib import Path
from typing import Any, Dict, Generator, Optional, Tuple
import cv2
import numpy as np
from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    render_template,
    request,
    send_from_directory,
)

from alerts.notifier import AlertDispatcher
from config.settings import AppConfig, get_config, update_config
from inference.detector import PPEInferencePipeline
from storage.db import ViolationDatabase, get_db

logger = logging.getLogger("ppe.web")


def check_auth(auth_header: Optional[str], username: str, password: str) -> bool:
    """Verify HTTP Basic Auth header."""
    if not auth_header or not auth_header.startswith("Basic "):
        return False
    try:
        encoded = auth_header.split(" ", 1)[1].strip()
        decoded = base64.b64decode(encoded).decode("utf-8")
        u, p = decoded.split(":", 1)
        return u == username and p == password
    except Exception:
        return False


def create_web_app(
    pipeline: PPEInferencePipeline,
    dispatcher: AlertDispatcher,
    config: Optional[AppConfig] = None,
) -> Flask:
    """Factory function creating configured Flask application."""
    app = Flask(
        __name__,
        template_folder=str(Path(__file__).parent / "templates"),
        static_folder=str(Path(__file__).parent / "static"),
    )
    app.config["SECRET_KEY"] = (config or get_config()).env.secret_key

    cfg = config or get_config()
    db = dispatcher.db
    evidence_dir = Path(cfg.alerts.evidence_dir).resolve()

    # In-memory queue for Server-Sent Events (SSE) notification streaming
    event_subscribers: list[queue.Queue] = []
    subscriber_lock = threading.Lock()

    def broadcast_to_sse(payload: Dict[str, Any]) -> None:
        with subscriber_lock:
            for q in list(event_subscribers):
                try:
                    q.put_nowait(payload)
                except queue.Full:
                    pass

    dispatcher.add_listener(broadcast_to_sse)

    def auth_required(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if cfg.env.auth_enabled:
                auth = request.headers.get("Authorization")
                if not check_auth(auth, cfg.env.auth_username, cfg.env.auth_password):
                    return Response(
                        "Authentication required for Safety Monitoring System.\n",
                        401,
                        {"WWW-Authenticate": 'Basic realm="PPE Safety Monitoring"'},
                    )
            return f(*args, **kwargs)

        return decorated

    # ==========================================
    # HTML Pages
    # ==========================================

    @app.route("/")
    @auth_required
    def index():
        """Main real-time PPE monitoring dashboard."""
        distinct_types = db.get_distinct_types()
        return render_template("index.html", distinct_types=distinct_types, config=cfg)

    @app.route("/stats")
    @auth_required
    def stats():
        """Historical statistics and safety analytics page."""
        return render_template("stats.html", config=cfg)

    @app.route("/settings")
    @auth_required
    def settings_page():
        """Runtime configuration and ROI polygon editor."""
        return render_template("settings.html", config=cfg)

    # ==========================================
    # Evidence Snapshots Serving
    # ==========================================

    @app.route("/evidence/<path:filename>")
    @auth_required
    def serve_evidence(filename: str):
        """Serve captured violation image snapshots."""
        return send_from_directory(str(evidence_dir), filename)

    # ==========================================
    # Video Streaming (MJPEG)
    # ==========================================

    def generate_mjpeg_stream() -> Generator[bytes, None, None]:
        """Generate multipart MJPEG byte stream with configurable JPEG quality."""
        while True:
            annotated = pipeline.get_latest_annotated_frame()
            if annotated is None:
                # If no frame yet, render a blank waiting canvas
                blank = np.zeros((480, 640, 3), dtype=np.uint8)
                cv2.putText(
                    blank,
                    "CONNECTING TO CAMERA STREAM...",
                    (80, 240),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.7,
                    (0, 255, 255),
                    2,
                )
                annotated = blank
            elif cfg.web.max_stream_width > 0:
                h_orig, w_orig = annotated.shape[:2]
                if w_orig > cfg.web.max_stream_width:
                    scale = cfg.web.max_stream_width / float(w_orig)
                    annotated = cv2.resize(annotated, (cfg.web.max_stream_width, int(h_orig * scale)), interpolation=cv2.INTER_LINEAR)

            quality = max(10, min(100, cfg.web.mjpeg_quality))
            encode_param = [int(cv2.IMWRITE_JPEG_QUALITY), quality]
            ret, jpeg = cv2.imencode(".jpg", annotated, encode_param)

            if ret:
                frame_bytes = jpeg.tobytes()
                try:
                    yield (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n\r\n" + frame_bytes + b"\r\n"
                    )
                except (GeneratorExit, ConnectionResetError, BrokenPipeError):
                    break
            time.sleep(0.035)

    @app.route("/video_feed")
    @auth_required
    def video_feed():
        """MJPEG video streaming endpoint."""
        return Response(
            generate_mjpeg_stream(),
            mimetype="multipart/x-mixed-replace; boundary=frame",
        )

    # ==========================================
    # REST APIs
    # ==========================================

    @app.route("/api/status")
    @auth_required
    def api_status():
        """Return real-time stream status and pipeline telemetry."""
        cap_status = pipeline.capture.get_status()
        telemetry = pipeline.get_telemetry()
        return jsonify(
            {
                "camera": cap_status,
                "telemetry": telemetry,
                "alerts": {
                    "sound_enabled": cfg.alerts.sound_enabled,
                    "telegram_enabled": cfg.alerts.telegram_enabled,
                },
            }
        )

    @app.route("/api/violations")
    @auth_required
    def api_violations():
        """Query paginated violations with filters."""
        limit = min(200, int(request.args.get("limit", 50)))
        offset = int(request.args.get("offset", 0))
        v_type = request.args.get("type", "all")
        start_date = request.args.get("start_date")
        end_date = request.args.get("end_date")

        rows = db.get_violations(
            limit=limit,
            offset=offset,
            violation_type=v_type if v_type != "all" else None,
            start_date=start_date,
            end_date=end_date,
        )
        total = db.count_violations(
            violation_type=v_type if v_type != "all" else None,
            start_date=start_date,
            end_date=end_date,
        )

        return jsonify({"violations": rows, "total": total, "limit": limit, "offset": offset})

    @app.route("/api/stats")
    @auth_required
    def api_stats():
        """Return analytics datasets for Chart.js."""
        target_date = request.args.get("date")
        days = int(request.args.get("days", 7))

        hourly = db.get_stats_by_hour(target_date)
        daily = db.get_stats_by_day(days)
        by_type = db.get_stats_by_type()

        return jsonify({"hourly": hourly, "daily": daily, "by_type": by_type})

    @app.route("/api/settings", methods=["GET", "POST"])
    @auth_required
    def api_settings():
        """Get or update application settings in real-time."""
        if request.method == "GET":
            return jsonify(cfg.to_dict())

        # POST: apply updates
        try:
            updates = request.get_json(force=True) or {}
            update_config(updates)
            cfg.load()
            # Hot apply to pipeline and rule engine
            pipeline.rule_engine.persistence_seconds = cfg.rules.persistence_seconds
            pipeline.rule_engine.dropout_tolerance_seconds = cfg.rules.dropout_tolerance_seconds
            pipeline.rule_engine.cooldown_seconds = cfg.rules.cooldown_seconds
            pipeline.rule_engine.set_roi_polygons(cfg.rules.roi_polygons)
            pipeline._refresh_class_mapping()
            return jsonify({"status": "success", "message": "Settings updated and saved successfully", "config": cfg.to_dict()})
        except Exception as e:
            logger.error("Failed to update settings: %s", e)
            return jsonify({"status": "error", "message": str(e)}), 400

    @app.route("/api/events")
    @auth_required
    def api_events():
        """Server-Sent Events (SSE) stream for real-time violation popups & audio alerts."""
        def event_stream():
            q: queue.Queue = queue.Queue(maxsize=50)
            with subscriber_lock:
                event_subscribers.append(q)
            try:
                # Send initial ping
                yield "event: ping\ndata: {}\n\n"
                while True:
                    try:
                        data = q.get(timeout=25.0)
                        yield f"data: {json.dumps(data)}\n\n"
                    except queue.Empty:
                        # Keep-alive heartbeat
                        yield "event: heartbeat\ndata: {}\n\n"
            finally:
                with subscriber_lock:
                    if q in event_subscribers:
                        event_subscribers.remove(q)

        return Response(event_stream(), mimetype="text/event-stream")

    return app

