"""RTSP and Video Stream Capture Module.

Runs an asynchronous acquisition thread keeping ONLY the latest frame to prevent
latency build-up. Features exponential backoff reconnection, status tracking,
and source flexibility (RTSP, video file with loop, or webcam).
"""

import logging
import os
import threading
import time
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Union
import cv2
import numpy as np

logger = logging.getLogger("ppe.capture")


class StreamStatus(str, Enum):
    ONLINE = "Online"
    OFFLINE = "Offline"
    RECONNECTING = "Reconnecting"


class RTSPStreamCapture:
    """Dedicated video capture thread maintaining only the single most recent frame.

    Eliminates internal buffer latency for real-time safety monitoring.
    """

    def __init__(
        self,
        source: Union[str, int],
        loop: bool = True,
        initial_delay: float = 1.0,
        max_delay: float = 30.0,
        backoff_factor: float = 2.0,
        transport: str = "tcp",
    ):
        """Initialize the stream capture object.

        Args:
            source: RTSP URL, local video file path, or webcam device index (e.g. 0).
            loop: Whether to loop local video files upon reaching EOF.
            initial_delay: Initial reconnect sleep in seconds.
            max_delay: Max reconnect backoff sleep in seconds.
            backoff_factor: Multiplier for reconnect backoff.
            transport: RTSP transport protocol, typically 'tcp' or 'udp'.
        """
        self.raw_source = source
        self.loop = loop
        self.initial_delay = initial_delay
        self.max_delay = max_delay
        self.backoff_factor = backoff_factor
        self.transport = transport

        # Determine parsed source (webcam index vs URL/path)
        self.parsed_source: Union[int, str]
        self.is_file: bool = False

        if isinstance(source, int):
            self.parsed_source = source
            self.source_str = f"webcam_{source}"
        else:
            s = str(source).strip()
            if s.isdigit():
                self.parsed_source = int(s)
                self.source_str = f"webcam_{s}"
            else:
                self.parsed_source = s
                self.source_str = s
                # Check if this is a local video file
                if not (s.startswith("rtsp://") or s.startswith("http://") or s.startswith("https://")):
                    self.is_file = Path(s).exists()

        # Threading and synchronization
        self._lock = threading.Lock()
        self._running = False
        self._thread: Optional[threading.Thread] = None

        # Frame storage
        self._latest_frame: Optional[np.ndarray] = None
        self._latest_frame_time: float = 0.0
        self._frame_count: int = 0
        self._fps: float = 0.0

        # Status tracking
        self._status: StreamStatus = StreamStatus.OFFLINE
        self._reconnect_attempts: int = 0
        self._resolution: Tuple[int, int] = (0, 0)
        self._source_fps: float = 30.0

    @property
    def status(self) -> StreamStatus:
        with self._lock:
            return self._status

    @property
    def last_frame_time(self) -> float:
        with self._lock:
            return self._latest_frame_time

    @property
    def resolution(self) -> Tuple[int, int]:
        with self._lock:
            return self._resolution

    def start(self) -> "RTSPStreamCapture":
        """Start the background frame ingestion thread."""
        with self._lock:
            if self._running:
                return self
            self._running = True
            self._thread = threading.Thread(target=self._capture_loop, name="RTSPCaptureThread", daemon=True)
            self._thread.start()
            logger.info("Stream capture thread started for source: %s", self.source_str)
        return self

    def stop(self) -> None:
        """Stop capture thread and release hardware resources gracefully."""
        with self._lock:
            self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        with self._lock:
            self._status = StreamStatus.OFFLINE
        logger.info("Stream capture stopped for source: %s", self.source_str)

    def get_latest_frame(self) -> Tuple[Optional[np.ndarray], float]:
        """Retrieve the latest captured frame and its acquisition timestamp.

        Returns:
            Tuple of (frame as np.ndarray or None, capture_timestamp as float).
        """
        with self._lock:
            if self._latest_frame is None:
                return None, 0.0
            return self._latest_frame.copy(), self._latest_frame_time

    def get_status(self) -> Dict[str, Any]:
        """Return diagnostic dictionary of stream health."""
        with self._lock:
            now = time.time()
            time_since_last = round(now - self._latest_frame_time, 2) if self._latest_frame_time > 0 else None
            return {
                "status": self._status.value,
                "source": self.source_str,
                "fps": round(self._fps, 1),
                "resolution": f"{self._resolution[0]}x{self._resolution[1]}" if self._resolution[0] > 0 else "N/A",
                "last_frame_age_sec": time_since_last,
                "frame_count": self._frame_count,
                "reconnect_attempts": self._reconnect_attempts,
            }

    def _open_capture(self) -> Optional[cv2.VideoCapture]:
        """Create and configure OpenCV VideoCapture instance."""
        # Configure FFMPEG options for low-latency RTSP over TCP
        if isinstance(self.parsed_source, str) and (
            self.parsed_source.startswith("rtsp://") or self.parsed_source.startswith("rtsps://")
        ):
            # Tell FFMPEG to use TCP to prevent packet fragmentation/dropping
            os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
                f"rtsp_transport;{self.transport}|stimeout;5000000|max_delay;500000"
            )

        cap = cv2.VideoCapture(self.parsed_source, cv2.CAP_FFMPEG if isinstance(self.parsed_source, str) else cv2.CAP_ANY)

        if not cap.isOpened():
            return None

        # Request single-frame buffer to avoid latency
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        if fps <= 0 or np.isnan(fps):
            fps = 25.0

        with self._lock:
            self._resolution = (width, height)
            self._source_fps = fps

        return cap

    def _capture_loop(self) -> None:
        """Continuously grab frames with reconnection backoff."""
        delay = self.initial_delay
        fps_timer = time.time()
        fps_counter = 0

        while self._running:
            with self._lock:
                self._status = (
                    StreamStatus.RECONNECTING if self._reconnect_attempts > 0 else StreamStatus.OFFLINE
                )

            logger.info("Connecting to video source '%s'...", self.source_str)
            cap = self._open_capture()

            if cap is None or not cap.isOpened():
                self._reconnect_attempts += 1
                with self._lock:
                    self._status = StreamStatus.RECONNECTING
                logger.warning(
                    "Failed to open video source '%s'. Retrying in %.1fs (attempt %d)...",
                    self.source_str,
                    delay,
                    self._reconnect_attempts,
                )
                time.sleep(delay)
                delay = min(delay * self.backoff_factor, self.max_delay)
                continue

            # Successfully connected
            logger.info("Successfully connected to '%s' (%dx%d @ %.1f FPS)", self.source_str, self._resolution[0], self._resolution[1], self._source_fps)
            with self._lock:
                self._status = StreamStatus.ONLINE
                self._reconnect_attempts = 0
            delay = self.initial_delay

            frame_interval = 1.0 / self._source_fps if self.is_file else 0.0

            while self._running:
                loop_start = time.time()
                ret, frame = cap.read()

                if not ret or frame is None:
                    if self.is_file and self.loop:
                        # Rewind local video file to beginning
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        logger.debug("Looping video file '%s'...", self.source_str)
                        continue
                    else:
                        logger.warning("Stream ended or frame read failed for '%s'.", self.source_str)
                        break

                now = time.time()
                with self._lock:
                    self._latest_frame = frame
                    self._latest_frame_time = now
                    self._frame_count += 1
                    fps_counter += 1

                # Calculate measured input FPS
                if now - fps_timer >= 1.0:
                    with self._lock:
                        self._fps = fps_counter / (now - fps_timer)
                    fps_counter = 0
                    fps_timer = now

                # If reading a local file, throttle to native playback rate
                if self.is_file and frame_interval > 0:
                    elapsed = time.time() - loop_start
                    sleep_time = frame_interval - elapsed
                    if sleep_time > 0.001:
                        time.sleep(sleep_time)

            cap.release()
            if self._running:
                self._reconnect_attempts += 1
                logger.warning(
                    "Connection lost for '%s'. Reconnecting in %.1fs...",
                    self.source_str,
                    delay,
                )
                time.sleep(delay)
                delay = min(delay * self.backoff_factor, self.max_delay)

        with self._lock:
            self._status = StreamStatus.OFFLINE

