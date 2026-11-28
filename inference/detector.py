"""YOLOv8 Inference Pipeline for Workplace Safety (PPE Detection).

Runs a dedicated inference thread utilizing NVIDIA RTX 3060 CUDA acceleration
with FP16 half precision. Automatically reads class names from model.names,
maps configured violation & compliant classes, annotates frames with telemetry
overlays, computes end-to-end latency, and connects to the rule engine.
"""

import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
import cv2
import numpy as np
import torch
from ultralytics import YOLO

from capture.rtsp_stream import RTSPStreamCapture
from config.settings import AppConfig, get_config
from rules.engine import Detection, RuleEngine, ViolationEvent

logger = logging.getLogger("ppe.inference")


class PPEInferencePipeline:
    """Dedicated inference thread and annotation pipeline for YOLOv8."""

    def __init__(
        self,
        capture: RTSPStreamCapture,
        rule_engine: RuleEngine,
        on_violation_callback: Optional[Callable[[ViolationEvent, np.ndarray], None]] = None,
        config: Optional[AppConfig] = None,
    ):
        """Initialize the inference pipeline.

        Args:
            capture: The video stream capture instance.
            rule_engine: The rule engine instance to evaluate persistence/ROI.
            on_violation_callback: Function called when a new violation is raised.
            config: Optional AppConfig instance.
        """
        self.config = config or get_config()
        self.capture = capture
        self.rule_engine = rule_engine
        self.on_violation_callback = on_violation_callback

        self._lock = threading.Lock()
        self._running = False
        self._thread: Optional[threading.Thread] = None

        # Model and device state
        self.model: Optional[YOLO] = None
        self.person_model: Optional[YOLO] = None
        self.device_str: str = "cpu"
        self.use_half: bool = False
        self.all_classes: Dict[int, str] = {}
        self.active_violation_classes: Set[str] = set()
        self.active_compliant_classes: Set[str] = set()

        # Telemetry
        self._annotated_frame: Optional[np.ndarray] = None
        self._inference_fps: float = 0.0
        self._inference_latency_ms: float = 0.0
        self._e2e_latency_ms: float = 0.0
        self._processed_frames: int = 0
        self._last_process_time: float = 0.0
        self._active_violations_summary: List[str] = []

        # Load the model
        self._load_model()

    def _resolve_device_and_precision(self) -> Tuple[str, bool]:
        """Detect hardware acceleration and configure CUDA with FP16 half precision."""
        req_device = self.config.model.device
        req_half = self.config.model.half

        if torch.cuda.is_available() and str(req_device).lower() not in ("cpu", "-1"):
            device_id = 0 if req_device in ("0", 0, "cuda", "cuda:0") else req_device
            device_name = torch.cuda.get_device_name(0)
            logger.info("CUDA detected: %s. Using device='%s' with FP16 half=%s", device_name, device_id, req_half)
            return str(device_id), req_half
        else:
            logger.warning("CUDA is not available or disabled. Falling back to CPU with FP32 precision.")
            return "cpu", False

    def _load_model(self) -> None:
        """Load YOLO model (TensorRT engine, best.pt, or fallback to yolov8n.pt)."""
        self.device_str, self.use_half = self._resolve_device_and_precision()

        model_path = Path(self.config.model.weights_path)
        tensorrt_path = Path(self.config.model.tensorrt_engine_path)

        target_path: str
        if self.config.model.use_tensorrt and tensorrt_path.exists():
            target_path = str(tensorrt_path)
            logger.info("Loading TensorRT engine from: %s", target_path)
        elif model_path.exists():
            target_path = str(model_path)
            logger.info("Loading primary PPE model weights from: %s", target_path)
        else:
            fallback = self.config.model.fallback_weights
            logger.warning(
                "[Model] WARNING: Primary model weights '%s' not found! Falling back to '%s' for development.",
                model_path,
                fallback,
            )
            target_path = fallback

        self.model = YOLO(target_path)

        # Load general person locator if PPE compliance association is enabled
        if self.config.model.enable_ppe_compliance_check:
            try:
                logger.info("Enabling Composite PPE Compliance: Loading Person detector (yolov8n.pt)...")
                self.person_model = YOLO("yolov8n.pt")
            except Exception as e:
                logger.warning("Could not load person detector yolov8n.pt: %s", e)
                self.person_model = None

        # Inspect class names dynamically from model.names
        raw_names = getattr(self.model, "names", {})
        if isinstance(raw_names, dict):
            self.all_classes = {int(k): str(v).strip() for k, v in raw_names.items()}
        elif isinstance(raw_names, list):
            self.all_classes = {i: str(v).strip() for i, v in enumerate(raw_names)}
        else:
            self.all_classes = {}

        logger.info("Model loaded successfully. Discovered %d classes from model.names: %s", len(self.all_classes), list(self.all_classes.values()))

        # Map configured violation and compliant classes
        self._refresh_class_mapping()

    def _refresh_class_mapping(self) -> None:
        """Map class names from config.yaml against model.names dynamically."""
        cfg_violations = {c.lower().strip() for c in self.config.model.violation_classes}
        cfg_compliant = {c.lower().strip() for c in self.config.model.compliant_classes}

        detected_violations = set()
        detected_compliant = set()

        for idx, cname in self.all_classes.items():
            cname_lower = cname.lower()
            if cname_lower in cfg_violations:
                detected_violations.add(cname_lower)
            if cname_lower in cfg_compliant:
                detected_compliant.add(cname_lower)

        self.active_violation_classes = detected_violations
        self.active_compliant_classes = detected_compliant

        # Ensure synthetic composite violations (no_helmet, no_vest) are registered if configured
        for cv in cfg_violations:
            if cv.startswith("no_"):
                self.active_violation_classes.add(cv)

        # Update rule engine with active violation classes
        self.rule_engine.set_violation_classes(list(self.active_violation_classes))

        logger.info(
            "Active Violation Classes mapped (%d): %s | Active Compliant Classes mapped (%d): %s",
            len(self.active_violation_classes),
            list(self.active_violation_classes),
            len(self.active_compliant_classes),
            list(self.active_compliant_classes),
        )

    def start(self) -> "PPEInferencePipeline":
        """Start the background inference processing thread."""
        with self._lock:
            if self._running:
                return self
            self._running = True
            self._thread = threading.Thread(target=self._inference_loop, name="InferenceThread", daemon=True)
            self._thread.start()
            logger.info("Inference pipeline thread started.")
        return self

    def stop(self) -> None:
        """Stop the inference thread gracefully."""
        with self._lock:
            self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        logger.info("Inference pipeline thread stopped.")

    def get_latest_annotated_frame(self) -> Optional[np.ndarray]:
        """Get the most recently rendered annotated frame (thread-safe)."""
        with self._lock:
            if self._annotated_frame is None:
                return None
            return self._annotated_frame.copy()

    def get_telemetry(self) -> Dict[str, Any]:
        """Retrieve real-time performance and detection metrics."""
        with self._lock:
            return {
                "device": f"CUDA:{self.device_str} (FP16)" if self.device_str != "cpu" and self.use_half else f"{self.device_str} (FP32)",
                "fps": round(self._inference_fps, 1),
                "inference_latency_ms": round(self._inference_latency_ms, 1),
                "e2e_latency_ms": round(self._e2e_latency_ms, 1),
                "processed_frames": self._processed_frames,
                "active_violations": list(self._active_violations_summary),
                "all_classes": list(self.all_classes.values()),
                "violation_classes": list(self.active_violation_classes),
                "compliant_classes": list(self.active_compliant_classes),
            }

    def _draw_overlay(
        self,
        frame: np.ndarray,
        detections: List[Detection],
        inf_latency_ms: float,
        e2e_latency_ms: float,
        fps: float,
    ) -> np.ndarray:
        """Render bounding boxes, class labels, ROI polygon, and telemetry HUD."""
        out = frame.copy()
        h, w = out.shape[:2]

        # 1. Draw ROI polygons if configured
        roi_polys = self.config.rules.roi_polygons
        if roi_polys:
            for poly in roi_polys:
                if len(poly) >= 3:
                    pts = []
                    for pt in poly:
                        px, py = pt[0], pt[1]
                        if px <= 1.0 and py <= 1.0:
                            px = int(px * w)
                            py = int(py * h)
                        else:
                            px, py = int(px), int(py)
                        pts.append([px, py])
                    pts_np = np.array(pts, np.int32).reshape((-1, 1, 2))
                    cv2.polylines(out, [pts_np], isClosed=True, color=(0, 255, 255), thickness=2)
                    cv2.putText(out, "MONITORED ROI", (pts[0][0] + 5, max(20, pts[0][1] - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)

        # 2. Draw Bounding Boxes and Labels
        for det in detections:
            raw_x1, raw_y1, raw_x2, raw_y2 = det.bbox
            x1 = max(0, min(w - 2, int(raw_x1)))
            y1 = max(0, min(h - 2, int(raw_y1)))
            x2 = max(x1 + 1, min(w - 1, int(raw_x2)))
            y2 = max(y1 + 1, min(h - 1, int(raw_y2)))

            cname = det.class_name.lower().strip()
            conf_str = f"{det.confidence * 100:.1f}%"

            # Determine color coding
            if cname in self.active_violation_classes:
                box_color = (0, 0, 255)  # Red for violations
                label_prefix = "[VIOLATION] "
            elif cname in self.active_compliant_classes:
                box_color = (0, 255, 0)  # Green for compliant PPE
                label_prefix = "[SAFE] "
            else:
                box_color = (255, 200, 0)  # Cyan/Yellow for other classes
                label_prefix = ""

            label = f"{label_prefix}{det.class_name} {conf_str}"

            # Box
            cv2.rectangle(out, (x1, y1), (x2, y2), box_color, 2)

            # Label banner
            (lw, lh), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            banner_y1 = max(0, y1 - 20)
            banner_y2 = max(20, y1)
            banner_x2 = min(w - 1, x1 + lw + 6)
            cv2.rectangle(out, (x1, banner_y1), (banner_x2, banner_y2), box_color, -1)
            cv2.putText(
                out,
                label,
                (x1 + 3, max(15, y1 - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (255, 255, 255) if box_color != (0, 255, 0) else (0, 0, 0),
                1,
                cv2.LINE_AA,
            )

        # 3. Telemetry HUD Overlay Banner (Top-Left)
        hud_bg_w, hud_bg_h = 360, 95
        sub_img = out[0:hud_bg_h, 0:hud_bg_w]
        black_rect = np.zeros(sub_img.shape, dtype=np.uint8)
        res = cv2.addWeighted(sub_img, 0.25, black_rect, 0.75, 1.0)
        out[0:hud_bg_h, 0:hud_bg_w] = res

        # HUD Text
        device_label = f"RTX 3060 CUDA (FP16)" if self.device_str != "cpu" and self.use_half else f"CPU (FP32)"
        cv2.putText(out, f"PPE SAFETY MONITOR | {device_label}", (10, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(out, f"Inference FPS: {fps:.1f} | Model: {inf_latency_ms:.1f}ms", (10, 42), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(out, f"End-to-End Latency: {e2e_latency_ms:.1f}ms", (10, 64), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 100) if e2e_latency_ms < 50 else (0, 165, 255), 1, cv2.LINE_AA)

        active_str = f"Active Violations: {len(self._active_violations_summary)}"
        status_color = (0, 255, 0) if len(self._active_violations_summary) == 0 else (0, 0, 255)
        cv2.putText(out, active_str, (10, 84), cv2.FONT_HERSHEY_SIMPLEX, 0.45, status_color, 1, cv2.LINE_AA)

        return out

    def _inference_loop(self) -> None:
        """Main inference worker thread."""
        frame_idx = 0
        fps_timer = time.time()
        fps_counter = 0

        # Allow stream capture to deliver first frame
        time.sleep(0.5)

        while self._running:
            try:
                # 1. Fetch latest raw frame from capture thread
                frame, capture_time = self.capture.get_latest_frame()
                if frame is None:
                    time.sleep(0.01)
                    continue

                frame_idx += 1
                # Frame skipping logic
                skip = max(1, self.config.model.frame_skip)
                if frame_idx % skip != 0:
                    time.sleep(0.005)
                    continue

                loop_start = time.time()
                h, w = frame.shape[:2]

                # 2. Run YOLOv8 inference with torch.inference_mode()
                inf_t0 = time.time()
                with torch.inference_mode():
                    results = self.model.predict(
                        source=frame,
                        conf=self.config.model.conf,
                        iou=self.config.model.iou,
                        imgsz=self.config.model.imgsz,
                        device=self.device_str,
                        half=self.use_half,
                        verbose=False,
                    )

                    person_results = None
                    if self.config.model.enable_ppe_compliance_check and self.person_model is not None:
                        person_results = self.person_model.predict(
                            source=frame,
                            classes=[0],  # COCO class 0: person
                            conf=0.40,
                            iou=0.45,
                            imgsz=self.config.model.imgsz,
                            device=self.device_str,
                            half=self.use_half,
                            verbose=False,
                        )
                inf_latency_ms = (time.time() - inf_t0) * 1000.0

                # 3. Parse detections
                parsed_detections: List[Detection] = []
                detected_ppe_items: List[Tuple[str, float, Tuple[float, float, float, float]]] = []

                if results and len(results) > 0:
                    boxes = results[0].boxes
                    for box in boxes:
                        xyxy = box.xyxy[0].cpu().numpy()
                        conf = float(box.conf[0].cpu().numpy())
                        cls_id = int(box.cls[0].cpu().numpy())
                        cname = self.all_classes.get(cls_id, f"class_{cls_id}")
                        bbox_tuple = (float(xyxy[0]), float(xyxy[1]), float(xyxy[2]), float(xyxy[3]))

                        # Record positive detections
                        detected_ppe_items.append((cname.lower(), conf, bbox_tuple))
                        parsed_detections.append(
                            Detection(
                                class_name=cname,
                                confidence=conf,
                                bbox=bbox_tuple,
                            )
                        )

                # 3b. Composite PPE Compliance Check: Associate people with PPE gear
                if self.config.model.enable_ppe_compliance_check and person_results and len(person_results) > 0:
                    p_boxes = person_results[0].boxes
                    for pbox in p_boxes:
                        pxy = pbox.xyxy[0].cpu().numpy()
                        pconf = float(pbox.conf[0].cpu().numpy())
                        px1, py1, px2, py2 = float(pxy[0]), float(pxy[1]), float(pxy[2]), float(pxy[3])
                        pw = px2 - px1
                        ph = py2 - py1

                        # Define anatomical sub-regions of person
                        head_box = (px1, py1, px2, py1 + 0.35 * ph)
                        torso_box = (px1, py1 + 0.15 * ph, px2, py1 + 0.70 * ph)

                        # Check for Helmet in head area
                        has_helmet = False
                        for cname, conf, (bx1, by1, bx2, by3) in detected_ppe_items:
                            if "helmet" in cname:
                                bcx = (bx1 + bx2) / 2.0
                                bcy = (by1 + by3) / 2.0
                                if px1 <= bcx <= px2 and py1 <= bcy <= (py1 + 0.40 * ph):
                                    has_helmet = True
                                    break

                        if not has_helmet and "helmet" in self.config.model.required_ppe:
                            parsed_detections.append(
                                Detection(
                                    class_name="no_helmet",
                                    confidence=round(pconf, 3),
                                    bbox=head_box,
                                )
                            )

                        # Check for Vest in torso area
                        has_vest = False
                        for cname, conf, (bx1, by1, bx2, by3) in detected_ppe_items:
                            if "vest" in cname:
                                bcx = (bx1 + bx2) / 2.0
                                bcy = (by1 + by3) / 2.0
                                if px1 <= bcx <= px2 and (py1 + 0.10 * ph) <= bcy <= (py1 + 0.80 * ph):
                                    has_vest = True
                                    break

                        if not has_vest and "vest" in self.config.model.required_ppe:
                            parsed_detections.append(
                                Detection(
                                    class_name="no_vest",
                                    confidence=round(pconf, 3),
                                    bbox=torso_box,
                                )
                            )

                # 4. Evaluate Rule Engine with current timestamp
                now = time.time()
                triggered_events = self.rule_engine.update(
                    timestamp=now,
                    detections=parsed_detections,
                    frame_width=w,
                    frame_height=h,
                )

                # 5. Calculate Latencies & Telemetry
                e2e_latency_ms = (now - capture_time) * 1000.0 if capture_time > 0 else inf_latency_ms
                fps_counter += 1
                if now - fps_timer >= 1.0:
                    with self._lock:
                        self._inference_fps = fps_counter / (now - fps_timer)
                    fps_counter = 0
                    fps_timer = now

                # 6. Render overlay
                annotated = self._draw_overlay(
                    frame=frame,
                    detections=parsed_detections,
                    inf_latency_ms=inf_latency_ms,
                    e2e_latency_ms=e2e_latency_ms,
                    fps=self._inference_fps,
                )

                # 7. Dispatch violations to callback (saving snapshot, DB, alerts) asynchronously
                for ev in triggered_events:
                    logger.warning(
                        "[RULE VIOLATION TRIGGERED] Type: %s | Conf: %.2f | Duration: %.1fs",
                        ev.violation_type,
                        ev.confidence,
                        ev.duration,
                    )
                    if self.on_violation_callback:
                        try:
                            cb = self.on_violation_callback
                            snap_copy = annotated.copy()
                            threading.Thread(
                                target=lambda e=ev, f=snap_copy: cb(e, f),
                                daemon=True,
                            ).start()
                        except Exception as e:
                            logger.error("Error invoking violation callback: %s", e)

                # 8. Update thread-safe latest annotated frame
                with self._lock:
                    self._annotated_frame = annotated
                    self._inference_latency_ms = inf_latency_ms
                    self._e2e_latency_ms = e2e_latency_ms
                    self._processed_frames += 1
                    self._active_violations_summary = [
                        d.class_name for d in parsed_detections if d.class_name.lower().strip() in self.active_violation_classes
                    ]
            except Exception as loop_err:
                logger.error("Inference worker iteration error: %s", loop_err, exc_info=True)
                time.sleep(0.02)

