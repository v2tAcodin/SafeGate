"""Settings and configuration management module.

Handles reading .env and config.yaml, building RTSP URLs, and supporting
hot-reloading of runtime settings (confidence, IoU, ROI, cooldown, etc.).
"""

import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
import yaml
from dotenv import load_dotenv

# Base project directory
BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from .env
load_dotenv(dotenv_path=BASE_DIR / ".env", override=True)


@dataclass
class CameraConfig:
    subtype: int = 0
    reconnect_initial_delay_sec: float = 1.0
    reconnect_max_delay_sec: float = 30.0
    reconnect_backoff_factor: float = 2.0
    transport: str = "tcp"
    camera_id: str = "CAM-01"


@dataclass
class ModelConfig:
    weights_path: str = "models/best.pt"
    fallback_weights: str = "yolov8n.pt"
    enable_ppe_compliance_check: bool = True
    required_ppe: List[str] = field(default_factory=lambda: ["helmet", "vest"])
    imgsz: int = 640
    conf: float = 0.45
    iou: float = 0.45
    frame_skip: int = 1
    device: Any = 0
    half: bool = True
    use_tensorrt: bool = False
    tensorrt_engine_path: str = "models/best.engine"
    violation_classes: List[str] = field(default_factory=lambda: ["no_helmet", "no_vest", "person"])
    compliant_classes: List[str] = field(default_factory=lambda: ["helmet", "vest"])


@dataclass
class RulesConfig:
    persistence_seconds: float = 3.0
    dropout_tolerance_seconds: float = 0.5
    cooldown_seconds: float = 30.0
    roi_polygons: List[List[List[float]]] = field(default_factory=list)


@dataclass
class AlertsConfig:
    sound_enabled: bool = True
    telegram_enabled: bool = False
    evidence_dir: str = "evidence"
    retention_days: int = 7


@dataclass
class StorageConfig:
    db_path: str = "storage/safety_violations.db"


@dataclass
class WebConfig:
    mjpeg_quality: int = 75
    max_stream_width: int = 1280


@dataclass
class EnvConfig:
    camera_ip: str = "127.0.0.1"
    safety_code: str = ""
    rtsp_port: int = 554
    auth_enabled: bool = False
    auth_username: str = "admin"
    auth_password: str = "safetyadmin"
    telegram_token: str = ""
    telegram_chat_id: str = ""
    telegram_enabled: bool = False
    web_host: str = "127.0.0.1"
    web_port: int = 5000
    secret_key: str = "ppe-safety-monitor-secret-key-2026"


class AppConfig:
    """Master application configuration with thread-safe hot reload."""

    def __init__(self, config_path: Optional[Path] = None):
        self._lock = threading.RLock()
        self.config_path = config_path or (BASE_DIR / "config.yaml")
        self.camera = CameraConfig()
        self.model = ModelConfig()
        self.rules = RulesConfig()
        self.alerts = AlertsConfig()
        self.storage = StorageConfig()
        self.web = WebConfig()
        self.env = EnvConfig()
        self.load()

    def load(self) -> None:
        """Load settings from .env and config.yaml."""
        with self._lock:
            # Refresh env
            load_dotenv(dotenv_path=BASE_DIR / ".env", override=True)
            self.env.camera_ip = os.getenv("CAMERA_IP", "127.0.0.1")
            self.env.safety_code = os.getenv("SAFETY_CODE", "")
            self.env.rtsp_port = int(os.getenv("RTSP_PORT", "554"))
            self.env.auth_enabled = os.getenv("AUTH_ENABLED", "false").lower() in ("true", "1", "yes")
            self.env.auth_username = os.getenv("AUTH_USERNAME", "admin")
            self.env.auth_password = os.getenv("AUTH_PASSWORD", "safetyadmin")
            self.env.telegram_token = os.getenv("TELEGRAM_TOKEN", "")
            self.env.telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
            self.env.telegram_enabled = os.getenv("TELEGRAM_ENABLED", "false").lower() in ("true", "1", "yes")
            self.env.web_host = os.getenv("WEB_HOST", "127.0.0.1")
            self.env.web_port = int(os.getenv("WEB_PORT", "5000"))
            self.env.secret_key = os.getenv("SECRET_KEY", "ppe-safety-monitor-secret-key-2026")

            # Load YAML config
            if self.config_path.exists():
                try:
                    with open(self.config_path, "r", encoding="utf-8") as f:
                        data = yaml.safe_load(f) or {}
                except Exception as e:
                    print(f"[Config] Warning: Failed to read {self.config_path}: {e}")
                    data = {}
            else:
                data = {}

            # Populate fields
            cam_data = data.get("camera", {})
            self.camera.subtype = int(cam_data.get("subtype", 0))
            self.camera.reconnect_initial_delay_sec = float(cam_data.get("reconnect_initial_delay_sec", 1.0))
            self.camera.reconnect_max_delay_sec = float(cam_data.get("reconnect_max_delay_sec", 30.0))
            self.camera.reconnect_backoff_factor = float(cam_data.get("reconnect_backoff_factor", 2.0))
            self.camera.transport = str(cam_data.get("transport", "tcp"))
            self.camera.camera_id = str(cam_data.get("camera_id", "CAM-01"))

            m_data = data.get("model", {})
            self.model.weights_path = str(m_data.get("weights_path", "models/best.pt"))
            self.model.fallback_weights = str(m_data.get("fallback_weights", "yolov8n.pt"))
            self.model.enable_ppe_compliance_check = bool(m_data.get("enable_ppe_compliance_check", True))
            self.model.required_ppe = list(m_data.get("required_ppe", ["helmet", "vest"]))
            self.model.imgsz = int(m_data.get("imgsz", 640))
            self.model.conf = float(m_data.get("conf", 0.45))
            self.model.iou = float(m_data.get("iou", 0.45))
            self.model.frame_skip = max(1, int(m_data.get("frame_skip", 1)))
            self.model.device = m_data.get("device", 0)
            self.model.half = bool(m_data.get("half", True))
            self.model.use_tensorrt = bool(m_data.get("use_tensorrt", False))
            self.model.tensorrt_engine_path = str(m_data.get("tensorrt_engine_path", "models/best.engine"))
            self.model.violation_classes = list(m_data.get("violation_classes", ["no_helmet", "no_vest", "person"]))
            self.model.compliant_classes = list(m_data.get("compliant_classes", ["helmet", "vest"]))

            r_data = data.get("rules", {})
            self.rules.persistence_seconds = float(r_data.get("persistence_seconds", 3.0))
            self.rules.dropout_tolerance_seconds = float(r_data.get("dropout_tolerance_seconds", 0.5))
            self.rules.cooldown_seconds = float(r_data.get("cooldown_seconds", 30.0))
            self.rules.roi_polygons = list(r_data.get("roi_polygons", []))

            a_data = data.get("alerts", {})
            self.alerts.sound_enabled = bool(a_data.get("sound_enabled", True))
            self.alerts.telegram_enabled = bool(a_data.get("telegram_enabled", self.env.telegram_enabled))
            self.alerts.evidence_dir = str(a_data.get("evidence_dir", "evidence"))
            self.alerts.retention_days = int(a_data.get("retention_days", 7))

            s_data = data.get("storage", {})
            self.storage.db_path = str(s_data.get("db_path", "storage/safety_violations.db"))

            w_data = data.get("web", {})
            self.web.mjpeg_quality = int(w_data.get("mjpeg_quality", 75))
            self.web.max_stream_width = int(w_data.get("max_stream_width", 1280))

    def build_rtsp_url(self) -> str:
        """Constructs the full RTSP URL using credentials from .env and subtype from config.

        Default template:
        rtsp://admin:{SAFETY_CODE}@{CAMERA_IP}:{RTSP_PORT}/cam/realmonitor?channel=1&subtype={SUBTYPE}
        """
        with self._lock:
            # If camera_ip is already a full rtsp:// or http:// URL, return it directly
            if self.env.camera_ip.startswith("rtsp://") or self.env.camera_ip.startswith("http://"):
                return self.env.camera_ip
            return (
                f"rtsp://admin:{self.env.safety_code}@{self.env.camera_ip}:{self.env.rtsp_port}"
                f"/cam/realmonitor?channel=1&subtype={self.camera.subtype}"
            )

    def to_dict(self) -> Dict[str, Any]:
        """Convert current configuration to a dictionary suitable for YAML serialization."""
        with self._lock:
            return {
                "camera": {
                    "subtype": self.camera.subtype,
                    "reconnect_initial_delay_sec": self.camera.reconnect_initial_delay_sec,
                    "reconnect_max_delay_sec": self.camera.reconnect_max_delay_sec,
                    "reconnect_backoff_factor": self.camera.reconnect_backoff_factor,
                    "transport": self.camera.transport,
                    "camera_id": self.camera.camera_id,
                },
                "model": {
                    "weights_path": self.model.weights_path,
                    "fallback_weights": self.model.fallback_weights,
                    "imgsz": self.model.imgsz,
                    "conf": self.model.conf,
                    "iou": self.model.iou,
                    "frame_skip": self.model.frame_skip,
                    "device": self.model.device,
                    "half": self.model.half,
                    "use_tensorrt": self.model.use_tensorrt,
                    "tensorrt_engine_path": self.model.tensorrt_engine_path,
                    "violation_classes": self.model.violation_classes,
                    "compliant_classes": self.model.compliant_classes,
                },
                "rules": {
                    "persistence_seconds": self.rules.persistence_seconds,
                    "dropout_tolerance_seconds": self.rules.dropout_tolerance_seconds,
                    "cooldown_seconds": self.rules.cooldown_seconds,
                    "roi_polygons": self.rules.roi_polygons,
                },
                "alerts": {
                    "sound_enabled": self.alerts.sound_enabled,
                    "telegram_enabled": self.alerts.telegram_enabled,
                    "evidence_dir": self.alerts.evidence_dir,
                    "retention_days": self.alerts.retention_days,
                },
                "storage": {
                    "db_path": self.storage.db_path,
                },
                "web": {
                    "mjpeg_quality": self.web.mjpeg_quality,
                    "max_stream_width": self.web.max_stream_width,
                },
            }

    def update_and_save(self, updates: Dict[str, Any]) -> None:
        """Update runtime settings and write back to config.yaml."""
        with self._lock:
            if "model" in updates:
                m = updates["model"]
                if "conf" in m:
                    self.model.conf = float(m["conf"])
                if "iou" in m:
                    self.model.iou = float(m["iou"])
                if "imgsz" in m:
                    self.model.imgsz = int(m["imgsz"])
                if "frame_skip" in m:
                    self.model.frame_skip = max(1, int(m["frame_skip"]))
                if "half" in m:
                    self.model.half = bool(m["half"])
                if "violation_classes" in m and isinstance(m["violation_classes"], list):
                    self.model.violation_classes = [str(x).strip() for x in m["violation_classes"] if str(x).strip()]

            if "rules" in updates:
                r = updates["rules"]
                if "persistence_seconds" in r:
                    self.rules.persistence_seconds = float(r["persistence_seconds"])
                if "dropout_tolerance_seconds" in r:
                    self.rules.dropout_tolerance_seconds = float(r["dropout_tolerance_seconds"])
                if "cooldown_seconds" in r:
                    self.rules.cooldown_seconds = float(r["cooldown_seconds"])
                if "roi_polygons" in r and isinstance(r["roi_polygons"], list):
                    self.rules.roi_polygons = r["roi_polygons"]

            if "alerts" in updates:
                a = updates["alerts"]
                if "sound_enabled" in a:
                    self.alerts.sound_enabled = bool(a["sound_enabled"])
                if "telegram_enabled" in a:
                    self.alerts.telegram_enabled = bool(a["telegram_enabled"])
                if "retention_days" in a:
                    self.alerts.retention_days = int(a["retention_days"])

            if "camera" in updates:
                c = updates["camera"]
                if "subtype" in c:
                    self.camera.subtype = int(c["subtype"])

            if "web" in updates:
                w = updates["web"]
                if "mjpeg_quality" in w:
                    self.web.mjpeg_quality = int(w["mjpeg_quality"])

            # Save back to file
            data = self.to_dict()
            with open(self.config_path, "w", encoding="utf-8") as f:
                yaml.dump(data, f, default_flow_style=False, sort_keys=False)


# Global singleton instance
_GLOBAL_CONFIG: Optional[AppConfig] = None
_GLOBAL_LOCK = threading.Lock()


def get_config() -> AppConfig:
    """Get global configuration singleton."""
    global _GLOBAL_CONFIG
    if _GLOBAL_CONFIG is None:
        with _GLOBAL_LOCK:
            if _GLOBAL_CONFIG is None:
                _GLOBAL_CONFIG = AppConfig()
    return _GLOBAL_CONFIG


def reload_config() -> AppConfig:
    """Force reload of the global configuration."""
    cfg = get_config()
    cfg.load()
    return cfg


def update_config(updates: Dict[str, Any]) -> AppConfig:
    """Apply updates to the global configuration and save to disk."""
    cfg = get_config()
    cfg.update_and_save(updates)
    return cfg

