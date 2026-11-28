"""Unit tests for the Workplace Safety rule engine.

Tests:
1. Persistence threshold (>= T seconds) with realistic frame stream (dt = 0.1s)
2. Dropout tolerance (gaps <= G keep streak; gaps > G reset streak)
3. Cooldown suppression and reactivation
4. ROI polygon filtering (inside vs outside)
5. Multiple concurrent violation types
"""

import pytest
from rules.engine import Detection, RuleEngine


def test_persistence_threshold():
    """Verify that a violation is only raised once persistence threshold T is reached."""
    engine = RuleEngine(
        persistence_seconds=3.0,
        dropout_tolerance_seconds=0.5,
        cooldown_seconds=30.0,
        violation_classes=["no_helmet"],
    )

    det = Detection(class_name="no_helmet", confidence=0.88, bbox=(10, 10, 100, 100))

    # Stream frames every 0.1s from t=0.0 to t=2.9s (29 steps)
    t = 100.0
    for step in range(30):  # 0.0 to 2.9
        cur_t = round(t + step * 0.1, 2)
        events = engine.update(timestamp=cur_t, detections=[det])
        assert len(events) == 0, f"Should not trigger before threshold at t={cur_t:.1f}"

    # At t = 3.0s (3.0s elapsed)
    events = engine.update(timestamp=round(t + 3.0, 2), detections=[det])
    assert len(events) == 1, "Should trigger exactly once persistence threshold T=3.0s is reached"
    assert events[0].violation_type == "no_helmet"
    assert events[0].confidence == 0.88
    assert events[0].duration >= 3.0


def test_dropout_tolerance_within_limit():
    """Verify that brief detection dropouts (<= tolerance) do not reset the streak."""
    engine = RuleEngine(
        persistence_seconds=3.0,
        dropout_tolerance_seconds=0.5,
        cooldown_seconds=30.0,
        violation_classes=["no_helmet"],
    )

    t = 100.0
    det = Detection(class_name="no_helmet", confidence=0.85, bbox=(10, 10, 100, 100))

    # Stream from t=0.0 to t=1.0s (every 0.1s)
    for step in range(11):
        engine.update(timestamp=round(t + step * 0.1, 2), detections=[det])

    # Dropout gap of 0.4s (within 0.5s tolerance): no detection between 1.0 and 1.4
    # Resume at t=1.4s
    engine.update(timestamp=round(t + 1.4, 2), detections=[det])

    # Stream up to t=2.9s
    for step in range(15, 30):
        cur_t = round(t + step * 0.1, 2)
        events = engine.update(timestamp=cur_t, detections=[det])
        assert len(events) == 0, f"Premature trigger at t={cur_t}"

    # At t=3.0s (3.0s elapsed since start at 100.0s, dropout was tolerated)
    events = engine.update(timestamp=round(t + 3.0, 2), detections=[det])
    assert len(events) == 1, "Should trigger at 3.0s elapsed since dropout was within tolerance"
    assert events[0].violation_type == "no_helmet"


def test_dropout_tolerance_exceeded_resets_streak():
    """Verify that a detection gap exceeding dropout tolerance resets persistence."""
    engine = RuleEngine(
        persistence_seconds=3.0,
        dropout_tolerance_seconds=0.5,
        cooldown_seconds=30.0,
        violation_classes=["no_helmet"],
    )

    t = 100.0
    det = Detection(class_name="no_helmet", confidence=0.85, bbox=(10, 10, 100, 100))

    # Stream from t=0.0 to t=2.0s
    for step in range(21):
        engine.update(timestamp=round(t + step * 0.1, 2), detections=[det])

    # Gap of 0.8s (exceeds 0.5s tolerance): next detection at t = 2.8s
    events = engine.update(timestamp=round(t + 2.8, 2), detections=[det])
    assert len(events) == 0, "Streak must have reset after gap > 0.5s"

    # From t=2.9 to t=5.7 (2.9s into new streak, not yet 3.0s)
    for step in range(29, 58):
        cur_t = round(t + step * 0.1, 2)
        events = engine.update(timestamp=cur_t, detections=[det])
        assert len(events) == 0, f"Should not trigger before 3.0s of new streak at t={cur_t:.1f}"

    # At t = 5.8s (exactly 3.0s since streak reset at t=2.8s)
    events = engine.update(timestamp=round(t + 5.8, 2), detections=[det])
    assert len(events) == 1, "Should trigger when new streak reaches persistence threshold"


def test_cooldown_suppression_and_reactivation():
    """Verify that once triggered, a violation cannot re-trigger until cooldown elapses."""
    engine = RuleEngine(
        persistence_seconds=2.0,
        dropout_tolerance_seconds=0.5,
        cooldown_seconds=10.0,
        violation_classes=["no_vest"],
    )

    t = 50.0
    det = Detection(class_name="no_vest", confidence=0.90, bbox=(50, 50, 150, 150))

    # Stream from t=0.0 to t=1.9s -> no trigger yet
    for step in range(20):
        events = engine.update(timestamp=round(t + step * 0.1, 2), detections=[det])
        assert len(events) == 0

    # At t=2.0s -> first violation triggers!
    events = engine.update(timestamp=round(t + 2.0, 2), detections=[det])
    assert len(events) == 1, "First violation must trigger at t=2.0s"
    assert events[0].violation_type == "no_vest"

    # Feed detections during cooldown window (t=2.1s to t=11.9s, cooldown is 10s)
    for step in range(21, 120):
        cur_t = round(t + step * 0.1, 2)
        events = engine.update(timestamp=cur_t, detections=[det])
        assert len(events) == 0, f"Alert must be suppressed during cooldown at t={cur_t:.1f}"

    # Cooldown expires at t = 12.0s. At t = 12.0s (step 120), cooldown is complete.
    # New streak begins: from step 120 to step 139 (1.9s of new streak)
    for step in range(120, 140):
        cur_t = round(t + step * 0.1, 2)
        events = engine.update(timestamp=cur_t, detections=[det])
        assert len(events) == 0, f"Premature trigger during new streak at t={cur_t:.1f}"

    # At step 140 (t = 14.0s, which is 12.0s + 2.0s persistence)
    events = engine.update(timestamp=round(t + 14.0, 2), detections=[det])
    assert len(events) == 1, "Second violation must trigger after cooldown expired and new persistence satisfied"


def test_roi_inside_vs_outside():
    """Verify that detections outside configured ROI polygon are ignored."""
    # Define an ROI polygon in top-left quadrant [0..500, 0..500]
    roi_polygon = [(0.0, 0.0), (500.0, 0.0), (500.0, 500.0), (0.0, 500.0)]
    engine = RuleEngine(
        persistence_seconds=1.0,
        dropout_tolerance_seconds=0.5,
        cooldown_seconds=10.0,
        roi_polygons=[roi_polygon],
        violation_classes=["no_helmet"],
    )

    t = 10.0

    # Detection 1: Center is (700, 700) -> OUTSIDE ROI
    det_outside = Detection(class_name="no_helmet", confidence=0.95, bbox=(650, 650, 750, 750))
    for step in range(20):  # Stream 2.0s
        events = engine.update(timestamp=round(t + step * 0.1, 2), detections=[det_outside])
        assert len(events) == 0, "Detection outside ROI must NOT trigger a violation"

    # Detection 2: Center is (250, 250) -> INSIDE ROI
    det_inside = Detection(class_name="no_helmet", confidence=0.95, bbox=(200, 200, 300, 300))
    t2 = 30.0
    for step in range(10):
        engine.update(timestamp=round(t2 + step * 0.1, 2), detections=[det_inside])

    events = engine.update(timestamp=round(t2 + 1.0, 2), detections=[det_inside])
    assert len(events) == 1, "Detection inside ROI MUST trigger a violation"


def test_multiple_violation_types_concurrently():
    """Verify that multiple violation classes are tracked independently."""
    engine = RuleEngine(
        persistence_seconds=2.0,
        dropout_tolerance_seconds=0.5,
        cooldown_seconds=15.0,
        violation_classes=["no_helmet", "no_vest"],
    )

    t = 200.0
    det_helmet = Detection(class_name="no_helmet", confidence=0.91, bbox=(10, 10, 50, 50))
    det_vest = Detection(class_name="no_vest", confidence=0.89, bbox=(10, 60, 50, 120))

    # Helmet starts at t = 200.0s, Vest starts at t = 201.0s
    for step in range(40):
        cur_t = round(t + step * 0.1, 2)
        dets = []
        if cur_t >= 200.0:
            dets.append(det_helmet)
        if cur_t >= 201.0:
            dets.append(det_vest)

        events = engine.update(timestamp=cur_t, detections=dets)

        if cur_t == 202.0:
            assert len(events) == 1, "Helmet should trigger at t=202.0"
            assert events[0].violation_type == "no_helmet"
        elif cur_t == 203.0:
            assert len(events) == 1, "Vest should trigger at t=203.0"
            assert events[0].violation_type == "no_vest"
        else:
            assert len(events) == 0, f"No trigger expected at t={cur_t}"
