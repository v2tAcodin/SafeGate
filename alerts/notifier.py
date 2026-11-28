"""Alert notifier and dispatcher.

Handles asynchronous, non-blocking Telegram messaging, SQLite persistence,
evidence snapshot saving, and real-time event broadcasting to the web dashboard.
Failures in alerting NEVER crash the video processing pipeline.
"""

import logging
import queue
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
import numpy as np
import requests

from alerts.snapshot import EvidenceManager
from config.settings import AppConfig, get_config
from rules.engine import ViolationEvent
from storage.db import ViolationDatabase, get_db

logger = logging.getLogger("ppe.alerts.notifier")


class TelegramNotifier:
    """Non-blocking Telegram alert worker thread."""

    def __init__(self, token: str, chat_id: str):
        self.token = token.strip()
        self.chat_id = chat_id.strip()
        self._queue: queue.Queue = queue.Queue(maxsize=100)
        self._running = False
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        """Start background worker thread."""
        if not self.token or not self.chat_id:
            logger.info("Telegram notifier disabled (missing token or chat_id).")
            return

        self._running = True
        self._thread = threading.Thread(target=self._worker_loop, name="TelegramNotifierWorker", daemon=True)
        self._thread.start()
        logger.info("Telegram notifier background worker started.")

    def stop(self) -> None:
        """Stop background worker thread."""
        self._running = False
        if self._thread and self._thread.is_alive():
            self._queue.put(None)  # Sentinel to unblock queue.get
            self._thread.join(timeout=2.0)

    def send_violation(
        self,
        camera_id: str,
        violation_type: str,
        confidence: float,
        timestamp_str: str,
        image_path: str,
    ) -> None:
        """Enqueue a violation notification non-blockingly."""
        if not self._running:
            return

        try:
            item = {
                "camera_id": camera_id,
                "violation_type": violation_type,
                "confidence": confidence,
                "timestamp_str": timestamp_str,
                "image_path": image_path,
            }
            self._queue.put_nowait(item)
        except queue.Full:
            logger.warning("Telegram notification queue full; dropping message for %s", violation_type)

    def _worker_loop(self) -> None:
        """Background worker loop executing HTTP requests."""
        while self._running:
            try:
                item = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue

            if item is None:
                break

            try:
                self._dispatch_telegram(item)
            except Exception as e:
                logger.error("Failed to send Telegram alert: %s", e)
            finally:
                self._queue.task_done()

    def _dispatch_telegram(self, item: Dict[str, Any]) -> None:
        """Post photo and caption to Telegram Bot API."""
        url = f"https://api.telegram.org/bot{self.token}/sendPhoto"
        caption = (
            f"⚠️ *WORKPLACE SAFETY VIOLATION DETECTED*\n\n"
            f"📹 *Camera:* `{item['camera_id']}`\n"
            f"🚨 *Violation:* *{item['violation_type'].upper()}*\n"
            f"🎯 *Confidence:* `{item['confidence'] * 100:.1f}%`\n"
            f"🕒 *Timestamp:* `{item['timestamp_str']}`"
        )

        img_path = Path(item["image_path"])
        if img_path.exists() and img_path.is_file():
            with open(img_path, "rb") as f:
                files = {"photo": f}
                data = {
                    "chat_id": self.chat_id,
                    "caption": caption,
                    "parse_mode": "Markdown",
                }
                resp = requests.post(url, data=data, files=files, timeout=10.0)
                if resp.status_code == 200:
                    logger.info("Telegram alert sent successfully for violation %s", item["violation_type"])
                else:
                    logger.warning("Telegram API responded with status %d: %s", resp.status_code, resp.text)
        else:
            # Fallback to text message if image missing
            msg_url = f"https://api.telegram.org/bot{self.token}/sendMessage"
            data = {
                "chat_id": self.chat_id,
                "text": caption,
                "parse_mode": "Markdown",
            }
            requests.post(msg_url, data=data, timeout=10.0)


class AlertDispatcher:
    """Coordinates persistence, evidence snapshot creation, Telegram alert, and web notifications."""

    def __init__(
        self,
        db: Optional[ViolationDatabase] = None,
        evidence_mgr: Optional[EvidenceManager] = None,
        config: Optional[AppConfig] = None,
    ):
        self.config = config or get_config()
        self.db = db or get_db(self.config.storage.db_path)
        self.evidence_mgr = evidence_mgr or EvidenceManager(self.config.alerts.evidence_dir)

        # Telegram notifier
        self.telegram = TelegramNotifier(
            token=self.config.env.telegram_token,
            chat_id=self.config.env.telegram_chat_id,
        )
        if self.config.alerts.telegram_enabled:
            self.telegram.start()

        # Web subscriber callbacks (for SSE or in-memory notification queue)
        self._listeners: List[Callable[[Dict[str, Any]], None]] = []
        self._listener_lock = threading.RLock()

        # Retention thread
        self._retention_timer: Optional[threading.Thread] = None
        self._retention_running = False

    def start_retention_worker(self) -> None:
        """Start periodic background retention cleanup worker (runs once on startup then every hour)."""
        if self._retention_running:
            return
        self._retention_running = True
        self._retention_timer = threading.Thread(target=self._retention_loop, name="RetentionWorker", daemon=True)
        self._retention_timer.start()

    def stop_retention_worker(self) -> None:
        self._retention_running = False

    def _retention_loop(self) -> None:
        """Hourly retention cleanup."""
        while self._retention_running:
            days = self.config.alerts.retention_days
            if days > 0:
                try:
                    deleted_count, _ = self.db.cleanup_old_records(days)
                    orphaned = self.evidence_mgr.cleanup_untracked_files(days)
                    if deleted_count > 0 or orphaned > 0:
                        logger.info("Retention cleanup: %d DB rows removed, %d image files pruned.", deleted_count, orphaned)
                except Exception as e:
                    logger.error("Error during scheduled retention cleanup: %s", e)
            # Sleep 1 hour (check every 5 seconds for shutdown)
            for _ in range(720):
                if not self._retention_running:
                    break
                time.sleep(5)

    def add_listener(self, callback: Callable[[Dict[str, Any]], None]) -> None:
        """Register a callback for real-time web dashboard event streaming."""
        with self._listener_lock:
            self._listeners.append(callback)

    def dispatch(self, event: ViolationEvent, annotated_frame: np.ndarray) -> Dict[str, Any]:
        """Process violation: save snapshot, insert DB, dispatch Telegram & web notifications."""
        now = datetime.now()
        timestamp_iso = now.isoformat()
        camera_id = self.config.camera.camera_id

        # 1. Save evidence snapshot to disk
        image_path = self.evidence_mgr.save_snapshot(
            frame=annotated_frame,
            violation_type=event.violation_type,
            camera_id=camera_id,
            timestamp=now,
        )

        # 2. Insert row into SQLite DB
        record_id = self.db.insert_violation(
            camera_id=camera_id,
            violation_type=event.violation_type,
            confidence=event.confidence,
            image_path=image_path,
            timestamp=timestamp_iso,
        )

        payload = {
            "id": record_id,
            "timestamp": timestamp_iso,
            "camera_id": camera_id,
            "violation_type": event.violation_type,
            "confidence": round(event.confidence, 4),
            "image_path": image_path,
            "duration": round(event.duration, 2),
        }

        # 3. Trigger Telegram Alert if enabled
        if self.config.alerts.telegram_enabled:
            self.telegram.send_violation(
                camera_id=camera_id,
                violation_type=event.violation_type,
                confidence=event.confidence,
                timestamp_str=now.strftime("%Y-%m-%d %H:%M:%S"),
                image_path=image_path,
            )

        # 4. Notify web listeners (SSE or event subscribers) outside lock to prevent deadlocks
        with self._listener_lock:
            listeners_copy = list(self._listeners)
        for listener in listeners_copy:
            try:
                listener(payload)
            except Exception as e:
                logger.error("Error calling violation listener: %s", e)

        return payload

    def stop(self) -> None:
        """Stop all background workers."""
        self.stop_retention_worker()
        self.telegram.stop()

