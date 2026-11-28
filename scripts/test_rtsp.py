"""RTSP Connectivity and Stream Diagnostic Script.

Connects to the RTSP camera stream (or custom URL), measures:
1. Time to First Frame (TTFF)
2. Stream resolution (width x height)
3. Input stream FPS across 30 sample frames
4. Codec and transport statistics
"""

import argparse
import os
import sys
import time
from pathlib import Path
import cv2

# Fix Windows console UTF-8 encoding
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from config.settings import get_config


def run_rtsp_test(source_url: str, transport: str = "tcp", max_frames: int = 30):
    print("=" * 65)
    print(" RTSP STREAM DIAGNOSTIC & TIME-TO-FIRST-FRAME (TTFF)")
    print("=" * 65)

    # Mask credentials for display
    display_url = source_url
    if "@" in display_url and "://" in display_url:
        protocol, rest = display_url.split("://", 1)
        creds, host_path = rest.split("@", 1)
        display_url = f"{protocol}://***:***@{host_path}"

    print(f"Target URL:  {display_url}")
    print(f"Transport:   {transport}")
    print("Connecting to stream...")

    # Configure FFMPEG options for low-latency RTSP over TCP
    if source_url.startswith("rtsp://") or source_url.startswith("rtsps://"):
        os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
            f"rtsp_transport;{transport}|stimeout;5000000|max_delay;500000"
        )

    t_start = time.time()
    cap = cv2.VideoCapture(source_url, cv2.CAP_FFMPEG if "://" in source_url else cv2.CAP_ANY)

    if not cap.isOpened():
        print("❌ FAILED: Unable to open video capture source.")
        print("   Please check that the camera IP, port 554, and safety code in .env are correct,")
        print("   and that the camera is connected to the same network.")
        return False

    # Attempt to read the very first frame
    ret, frame = cap.read()
    ttff_ms = (time.time() - t_start) * 1000.0

    if not ret or frame is None:
        print("❌ FAILED: Connection opened but could not read first frame.")
        cap.release()
        return False

    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    nominal_fps = cap.get(cv2.CAP_PROP_FPS)

    print(f"✅ FIRST FRAME RECEIVED!")
    print(f"  Time to First Frame (TTFF): {ttff_ms:.1f} ms")
    print(f"  Resolution:                 {width} x {height}")
    print(f"  Nominal FPS:                {nominal_fps:.1f}")

    # Measure FPS across consecutive frames
    print(f"\nSampling next {max_frames} frames to measure real FPS...")
    frame_times = []
    for _ in range(max_frames):
        t0 = time.time()
        ret, frame = cap.read()
        if not ret:
            break
        frame_times.append(time.time() - t0)

    cap.release()

    if frame_times:
        avg_dt = sum(frame_times) / len(frame_times)
        actual_fps = 1.0 / avg_dt if avg_dt > 0 else 0.0
        print(f"✅ Sampled {len(frame_times)} frames.")
        print(f"  Average Frame Read Latency: {avg_dt * 1000.0:.2f} ms")
        print(f"  Effective Ingest FPS:       {actual_fps:.1f} FPS")
        print("=" * 65)
        print("RESULT: Stream is HEALTHY and READY for ingestion.")
        print("=" * 65)
        return True
    else:
        print("⚠️ Could not read subsequent frames.")
        return False


def main():
    parser = argparse.ArgumentParser(description="Test RTSP stream connectivity and TTFF.")
    parser.add_argument("--url", type=str, default=None, help="Custom RTSP URL (overrides .env)")
    parser.add_argument("--transport", type=str, default="tcp", choices=["tcp", "udp"], help="RTSP transport")
    args = parser.parse_args()

    cfg = get_config()
    target_url = args.url or cfg.build_rtsp_url()
    run_rtsp_test(target_url, transport=args.transport)


if __name__ == "__main__":
    main()
