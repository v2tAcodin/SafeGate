"""Evidence snapshot manager for safety violations.

Saves high-quality annotated images to the evidence directory and provides
retention cleanup routines.
"""

import logging
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional
import cv2
import numpy as np

logger = logging.getLogger("ppe.alerts.snapshot")


class EvidenceManager:
    """Manages creation, storage, and lifecycle cleanup of evidence snapshots."""

    def __init__(self, evidence_dir: str = "evidence"):
        self.evidence_dir = Path(evidence_dir)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)

    def save_snapshot(
        self,
        frame: np.ndarray,
        violation_type: str,
        camera_id: str,
        timestamp: Optional[datetime] = None,
    ) -> str:
        """Save annotated frame to disk as an evidence snapshot.

        Args:
            frame: Annotated BGR image from OpenCV.
            violation_type: String violation category (e.g. 'no_helmet').
            camera_id: Camera identifier string.
            timestamp: Datetime of event.

        Returns:
            Relative file path string of saved image (e.g. 'evidence/CAM-01_no_helmet_...jpg').
        """
        if timestamp is None:
            timestamp = datetime.now()

        safe_type = re.sub(r"[^a-zA-Z0-9_\-]", "_", violation_type.lower())
        safe_cam = re.sub(r"[^a-zA-Z0-9_\-]", "_", camera_id)
        time_str = timestamp.strftime("%Y%m%d_%H%M%S_%f")
        filename = f"{safe_cam}_{safe_type}_{time_str}.jpg"
        filepath = self.evidence_dir / filename

        try:
            cv2.imwrite(str(filepath), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
            logger.info("Saved evidence snapshot: %s", filepath)
            return str(filepath).replace("\\", "/")
        except Exception as e:
            logger.error("Failed to save evidence snapshot '%s': %s", filepath, e)
            return ""

    def cleanup_untracked_files(self, retention_days: int) -> int:
        """Clean up orphaned or old image files directly from the evidence directory."""
        if retention_days <= 0:
            return 0

        cutoff = datetime.now() - timedelta(days=retention_days)
        removed_count = 0

        try:
            for item in self.evidence_dir.glob("*.jpg"):
                if item.is_file():
                    mtime = datetime.fromtimestamp(item.stat().st_mtime)
                    if mtime < cutoff:
                        item.unlink()
                        removed_count += 1
            if removed_count > 0:
                logger.info("Cleaned up %d expired evidence files (> %d days)", removed_count, retention_days)
        except Exception as e:
            logger.error("Error during evidence file cleanup: %s", e)

        return removed_count

