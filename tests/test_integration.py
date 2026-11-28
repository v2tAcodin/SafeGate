"""End-to-End Integration Test for Workplace Safety Monitoring System.

Verifies the complete pipeline running on a sample video:
1. Video Capture thread ingestion (sample_ppe.mp4)
2. YOLOv8 Inference thread with CUDA/CPU execution and overlay rendering
3. Rule Engine persistence and violation detection
4. Storage: SQLite insertion and querying via REST API
5. Alerts: Evidence snapshot image generation on disk
6. Web: /video_feed multipart MJPEG streaming, /api/status, /api/violations, /api/stats
"""

import os
import shutil
import sys
import time
from pathlib import Path
import pytest
import requests

# Fix Windows console UTF-8 encoding
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from alerts.notifier import AlertDispatcher
from alerts.snapshot import EvidenceManager
from capture.rtsp_stream import RTSPStreamCapture
from config.settings import AppConfig
from inference.detector import PPEInferencePipeline
from rules.engine import RuleEngine
from storage.db import ViolationDatabase
from web.app import create_web_app


def test_full_pipeline_integration():
    """Run the complete pipeline end-to-end on sample_ppe.mp4."""
    test_db_path = "storage/test_safety.db"
    test_evidence_dir = "evidence_test"

    # Clean up any leftover test artifacts
    if Path(test_db_path).exists():
        Path(test_db_path).unlink()
    if Path(test_evidence_dir).exists():
        shutil.rmtree(test_evidence_dir, ignore_errors=True)

    # 1. Ensure test video exists
    video_path = "sample_ppe.mp4"
    if not Path(video_path).exists():
        from scripts.generate_sample import generate_synthetic_ppe_video
        generate_synthetic_ppe_video(video_path)

    # 2. Configure with fast thresholds for deterministic test execution
    cfg = AppConfig()
    cfg.storage.db_path = test_db_path
    cfg.alerts.evidence_dir = test_evidence_dir
    cfg.rules.persistence_seconds = 0.5   # 0.5s persistence threshold for test speed
    cfg.rules.dropout_tolerance_seconds = 0.5
    cfg.rules.cooldown_seconds = 2.0
    # Enable Vest as violation class for deterministic synthetic test detection
    cfg.model.violation_classes = ["vest", "no_helmet", "no_vest", "person"]

    # 3. Instantiate components
    db = ViolationDatabase(test_db_path)
    evidence_mgr = EvidenceManager(test_evidence_dir)
    dispatcher = AlertDispatcher(db=db, evidence_mgr=evidence_mgr, config=cfg)

    rule_engine = RuleEngine(
        persistence_seconds=cfg.rules.persistence_seconds,
        dropout_tolerance_seconds=cfg.rules.dropout_tolerance_seconds,
        cooldown_seconds=cfg.rules.cooldown_seconds,
        roi_polygons=[],
        violation_classes=cfg.model.violation_classes,
    )

    capture = RTSPStreamCapture(
        source=video_path,
        loop=True,
    )
    capture.start()

    pipeline = PPEInferencePipeline(
        capture=capture,
        rule_engine=rule_engine,
        on_violation_callback=dispatcher.dispatch,
        config=cfg,
    )
    pipeline._refresh_class_mapping()
    pipeline.start()

    # Create Flask test client
    flask_app = create_web_app(pipeline=pipeline, dispatcher=dispatcher, config=cfg)
    client = flask_app.test_client()

    try:
        # Wait a short duration for video capture and inference to process frames
        print("\nAllowing pipeline to run on sample video for 4.0 seconds...")
        time.sleep(4.0)

        # 4. Verify /api/status endpoint
        status_resp = client.get("/api/status")
        assert status_resp.status_code == 200, "API status should return 200"
        status_data = status_resp.get_json()
        assert status_data["camera"]["status"] == "Online", "Camera status must be Online"
        assert status_data["telemetry"]["processed_frames"] > 0, "Pipeline must have processed frames"
        print(f"✅ /api/status verified: {status_data['telemetry']['processed_frames']} frames processed at {status_data['telemetry']['fps']} FPS")

        # 5. Verify /video_feed MJPEG stream
        feed_resp = client.get("/video_feed")
        assert feed_resp.status_code == 200, "Video feed should return 200"
        assert "multipart/x-mixed-replace" in feed_resp.content_type, "Must return multipart stream"

        # Read first chunk of bytes
        chunk = next(feed_resp.response)
        assert b"--frame" in chunk, "Chunk must contain MJPEG frame boundary"
        assert b"Content-Type: image/jpeg" in chunk, "Chunk must contain JPEG header"
        print("✅ /video_feed verified: Valid MJPEG stream bytes received.")

        # 6. Verify SQLite violations table
        violations = db.get_violations(limit=10)
        print(f"Violations recorded in DB: {len(violations)}")
        assert len(violations) >= 1, "At least 1 violation should be detected and recorded in DB"

        first_v = violations[0]
        assert "id" in first_v
        assert "timestamp" in first_v
        assert "violation_type" in first_v
        assert "confidence" in first_v
        assert "image_path" in first_v
        print(f"✅ SQLite record verified: ID={first_v['id']}, Type={first_v['violation_type']}, Conf={first_v['confidence']}")

        # 7. Verify evidence image file on disk
        img_path = Path(first_v["image_path"])
        assert img_path.exists(), f"Evidence image file must exist on disk: {img_path}"
        assert img_path.stat().st_size > 1000, "Evidence image file must not be empty"
        print(f"✅ Evidence snapshot verified: {img_path} ({img_path.stat().st_size} bytes)")

        # 8. Verify /api/violations REST endpoint
        api_viol_resp = client.get("/api/violations")
        assert api_viol_resp.status_code == 200
        api_viol_data = api_viol_resp.get_json()
        assert api_viol_data["total"] >= 1
        assert len(api_viol_data["violations"]) >= 1
        print(f"✅ /api/violations verified: {api_viol_data['total']} total violations reported via REST API")

        # 9. Verify /api/stats REST endpoint
        stats_resp = client.get("/api/stats")
        assert stats_resp.status_code == 200
        stats_data = stats_resp.get_json()
        assert "hourly" in stats_data
        assert "daily" in stats_data
        assert "by_type" in stats_data
        print(f"✅ /api/stats verified: Hourly, daily, and categorical breakdowns returned")

    finally:
        # Graceful teardown
        pipeline.stop()
        capture.stop()
        dispatcher.stop()

        # Clean up test files
        if Path(test_db_path).exists():
            try:
                Path(test_db_path).unlink()
            except Exception:
                pass
        if Path(test_evidence_dir).exists():
            try:
                shutil.rmtree(test_evidence_dir, ignore_errors=True)
            except Exception:
                pass
        print("✅ Pipeline stopped and test resources cleaned up.")


if __name__ == "__main__":
    test_full_pipeline_integration()
