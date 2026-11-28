"""Rule engine for Workplace Safety (PPE) Violations.

Pure logic module with NO I/O, completely unit-testable with synthetic detections
and fake clock timestamps. Handles persistence duration, dropout tolerance,
per-violation-type cooldown, and Region of Interest (ROI) polygon filtering.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple


@dataclass
class Detection:
    """Represents a single bounding box detection."""

    class_name: str
    confidence: float
    bbox: Tuple[float, float, float, float]  # (x1, y1, x2, y2)
    track_id: Optional[int] = None

    @property
    def center(self) -> Tuple[float, float]:
        """Return center point (cx, cy) of bounding box."""
        x1, y1, x2, y2 = self.bbox
        return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)


@dataclass
class ViolationEvent:
    """Represents a confirmed violation event raised by the rule engine."""

    violation_type: str
    confidence: float
    timestamp: float
    bbox: Tuple[float, float, float, float]
    duration: float
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ViolationTrack:
    """Internal state tracking an ongoing candidate violation."""

    violation_type: str
    start_time: float
    last_seen_time: float
    max_confidence: float
    best_bbox: Tuple[float, float, float, float]
    detection_count: int = 1


def is_point_in_polygon(x: float, y: float, polygon: List[Tuple[float, float]]) -> bool:
    """Pure-Python Ray-Casting algorithm to check if point (x, y) is inside polygon.

    Args:
        x: X-coordinate of point.
        y: Y-coordinate of point.
        polygon: List of (px, py) vertices defining polygon.

    Returns:
        True if (x, y) is inside or on the boundary of polygon.
    """
    n = len(polygon)
    if n < 3:
        return False

    inside = False
    p1x, p1y = polygon[0]
    for i in range(n + 1):
        p2x, p2y = polygon[i % n]
        if y > min(p1y, p2y):
            if y <= max(p1y, p2y):
                if x <= max(p1x, p2x):
                    if p1y != p2y:
                        xinters = (y - p1y) * (p2x - p1x) / (p2y - p1y) + p1x
                    else:
                        xinters = p1x
                    if p1x == p2x or x <= xinters:
                        inside = not inside
        p1x, p1y = p2x, p2y

    return inside


class RuleEngine:
    """Evaluates temporal persistence, dropout tolerance, cooldown, and ROI constraints."""

    def __init__(
        self,
        persistence_seconds: float = 3.0,
        dropout_tolerance_seconds: float = 0.5,
        cooldown_seconds: float = 30.0,
        roi_polygons: Optional[List[List[Tuple[float, float]]]] = None,
        violation_classes: Optional[List[str]] = None,
    ):
        """Initialize the rule engine.

        Args:
            persistence_seconds: Required continuous presence in seconds before violation is raised.
            dropout_tolerance_seconds: Maximum allowed gap without detection before timer resets.
            cooldown_seconds: Time after a violation before the same violation type can trigger again.
            roi_polygons: Optional list of polygons. Detections outside all polygons are ignored.
            violation_classes: Set of class names considered violations (e.g. ['no_helmet', 'no_vest']).
        """
        self.persistence_seconds = float(persistence_seconds)
        self.dropout_tolerance_seconds = float(dropout_tolerance_seconds)
        self.cooldown_seconds = float(cooldown_seconds)
        self.roi_polygons = roi_polygons or []
        self.violation_classes: Set[str] = {c.lower().strip() for c in (violation_classes or [])}

        # State tracking: violation_type -> ViolationTrack
        self._active_tracks: Dict[str, ViolationTrack] = {}
        # Cooldown tracking: violation_type -> last_alert_timestamp
        self._last_alert_times: Dict[str, float] = {}

    def set_roi_polygons(self, polygons: List[List[Tuple[float, float]]]) -> None:
        """Update ROI polygons dynamically."""
        self.roi_polygons = polygons or []

    def set_violation_classes(self, classes: List[str]) -> None:
        """Update active violation classes dynamically."""
        self.violation_classes = {c.lower().strip() for c in classes}

    def reset(self) -> None:
        """Reset all active tracks and cooldown timers."""
        self._active_tracks.clear()
        self._last_alert_times.clear()

    def is_inside_roi(
        self,
        cx: float,
        cy: float,
        frame_width: int = 0,
        frame_height: int = 0,
    ) -> bool:
        """Check if center point (cx, cy) is inside any configured ROI polygon.

        If no ROI polygons are configured, returns True (whole frame active).
        Handles both normalized [0..1] and absolute pixel coordinates.
        """
        if not self.roi_polygons:
            return True

        for poly in self.roi_polygons:
            if not poly or len(poly) < 3:
                continue

            # Determine if polygon coordinates are normalized ([0..1]) or absolute pixels
            is_poly_normalized = all(0.0 <= pt[0] <= 1.0 and 0.0 <= pt[1] <= 1.0 for pt in poly)

            test_x, test_y = cx, cy
            if is_poly_normalized and frame_width > 0 and frame_height > 0:
                if test_x > 1.0 or test_y > 1.0:
                    test_x = test_x / frame_width
                    test_y = test_y / frame_height
            elif not is_poly_normalized and cx <= 1.0 and cy <= 1.0 and frame_width > 0 and frame_height > 0:
                # Point is normalized but polygon is in pixels
                test_x = cx * frame_width
                test_y = cy * frame_height

            poly_tuples = [(float(pt[0]), float(pt[1])) for pt in poly]
            if is_point_in_polygon(test_x, test_y, poly_tuples):
                return True

        return False

    def update(
        self,
        timestamp: float,
        detections: List[Detection],
        frame_width: int = 0,
        frame_height: int = 0,
    ) -> List[ViolationEvent]:
        """Process incoming detections at a specific timestamp and return any raised violations.

        Args:
            timestamp: Monotonic or epoch timestamp in seconds.
            detections: List of Detection instances.
            frame_width: Width of image for ROI coordinate scaling.
            frame_height: Height of image for ROI coordinate scaling.

        Returns:
            List of ViolationEvent objects triggered in this tick.
        """
        # Filter detections: only violation classes & inside active ROI
        seen_violations: Dict[str, List[Detection]] = {}
        for det in detections:
            v_type = det.class_name.lower().strip()
            # If violation_classes is specified, enforce it; otherwise treat any class as candidate
            if self.violation_classes and v_type not in self.violation_classes:
                continue

            cx, cy = det.center
            if not self.is_inside_roi(cx, cy, frame_width, frame_height):
                continue

            if v_type not in seen_violations:
                seen_violations[v_type] = []
            seen_violations[v_type].append(det)

        triggered_events: List[ViolationEvent] = []

        # 1. Update active violations seen in this frame
        for v_type, dets in seen_violations.items():
            best_det = max(dets, key=lambda d: d.confidence)

            # Check cooldown
            last_alert = self._last_alert_times.get(v_type, -float("inf"))
            if (timestamp - last_alert) < self.cooldown_seconds:
                # In cooldown, discard tracking so we don't immediately trigger after cooldown ends
                continue

            track = self._active_tracks.get(v_type)

            if track is None:
                # Start new tracking sequence
                self._active_tracks[v_type] = ViolationTrack(
                    violation_type=v_type,
                    start_time=timestamp,
                    last_seen_time=timestamp,
                    max_confidence=best_det.confidence,
                    best_bbox=best_det.bbox,
                    detection_count=1,
                )
            else:
                # Existing track
                gap = timestamp - track.last_seen_time
                if gap <= self.dropout_tolerance_seconds:
                    # Within dropout tolerance, advance streak
                    track.last_seen_time = timestamp
                    track.detection_count += 1
                    if best_det.confidence > track.max_confidence:
                        track.max_confidence = best_det.confidence
                        track.best_bbox = best_det.bbox

                    duration = track.last_seen_time - track.start_time
                    if duration >= self.persistence_seconds:
                        # Persistence threshold reached! Trigger violation alert!
                        event = ViolationEvent(
                            violation_type=v_type,
                            confidence=track.max_confidence,
                            timestamp=timestamp,
                            bbox=track.best_bbox,
                            duration=duration,
                            extra={"detection_count": track.detection_count},
                        )
                        triggered_events.append(event)

                        # Set cooldown and remove active track
                        self._last_alert_times[v_type] = timestamp
                        del self._active_tracks[v_type]
                else:
                    # Dropout exceeded tolerance! Reset streak starting at current timestamp
                    self._active_tracks[v_type] = ViolationTrack(
                        violation_type=v_type,
                        start_time=timestamp,
                        last_seen_time=timestamp,
                        max_confidence=best_det.confidence,
                        best_bbox=best_det.bbox,
                        detection_count=1,
                    )

        # 2. Check for tracks that weren't seen in this frame
        unseen_types = [
            v_type
            for v_type in list(self._active_tracks.keys())
            if v_type not in seen_violations
        ]
        for v_type in unseen_types:
            track = self._active_tracks[v_type]
            gap = timestamp - track.last_seen_time
            if gap > self.dropout_tolerance_seconds:
                # Gap exceeded dropout tolerance, prune track
                del self._active_tracks[v_type]

        return triggered_events

