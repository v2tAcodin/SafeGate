"""Sample Video Generator for Testing and Benchmarking.

Creates a 10-second synthetic video (1280x720 @ 25 FPS) featuring animated worker
figures moving through a monitored zone, creating realistic frames for testing
the capture pipeline, inference, persistence timer, and alerts without needing
a physical camera.
"""

import sys
from pathlib import Path
import cv2
import numpy as np

# Fix Windows console UTF-8 encoding
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def generate_synthetic_ppe_video(output_path: str = "sample_ppe.mp4", duration_sec: int = 10, fps: int = 25):
    width, height = 1280, 720
    total_frames = duration_sec * fps
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(out_file), fourcc, fps, (width, height))

    print(f"Generating synthetic workplace video: {output_path} ({total_frames} frames @ {fps} FPS)...")

    for i in range(total_frames):
        # Industrial workshop background
        frame = np.full((height, width, 3), (35, 40, 48), dtype=np.uint8)

        # Floor grid and safety zone lines
        cv2.rectangle(frame, (0, 480), (width, height), (50, 55, 65), -1)
        for x in range(0, width, 80):
            cv2.line(frame, (x, 480), (x - 120, height), (70, 75, 88), 1)

        # Safety hazard zone markings (yellow and black stripes)
        for x in range(200, 1000, 50):
            cv2.line(frame, (x, 470), (x + 30, 480), (0, 215, 255), 4)

        # Facility signage
        cv2.putText(frame, "ZONE A: HARD HAT & HIGH-VIS VEST REQUIRED", (250, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 220, 255), 2)
        cv2.putText(frame, f"TIMESTAMP: 2026-11-04 15:30:{i//fps:02d}.{int((i%fps)*(1000/fps)):03d}", (50, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (180, 180, 180), 1)

        # Worker 1: Moving across the monitored zone (simulated human figure)
        # Progresses from x=150 to x=900
        progress = i / float(total_frames)
        w1_x = int(180 + progress * 750)
        w1_y = 380

        # Draw Worker figure
        # Head
        cv2.circle(frame, (w1_x, w1_y), 24, (200, 180, 160), -1)
        # Torso
        cv2.rectangle(frame, (w1_x - 30, w1_y + 24), (w1_x + 30, w1_y + 110), (40, 120, 220), -1)
        # Legs
        leg_offset = int(np.sin(i * 0.4) * 15)
        cv2.line(frame, (w1_x - 15, w1_y + 110), (w1_x - 15 + leg_offset, w1_y + 180), (30, 30, 30), 12)
        cv2.line(frame, (w1_x + 15, w1_y + 110), (w1_x + 15 - leg_offset, w1_y + 180), (30, 30, 30), 12)
        # Arms
        cv2.line(frame, (w1_x - 30, w1_y + 35), (w1_x - 45 - leg_offset, w1_y + 85), (200, 180, 160), 8)
        cv2.line(frame, (w1_x + 30, w1_y + 35), (w1_x + 45 + leg_offset, w1_y + 85), (200, 180, 160), 8)

        # Worker 2: Standing in danger area
        w2_x, w2_y = 950, 360
        cv2.circle(frame, (w2_x, w2_y), 22, (210, 190, 170), -1)
        # High-vis vest (bright orange/yellow)
        cv2.rectangle(frame, (w2_x - 28, w2_y + 22), (w2_x + 28, w2_y + 105), (0, 215, 255), -1)
        cv2.rectangle(frame, (w2_x - 15, w2_y + 35), (w2_x + 15, w2_y + 85), (220, 220, 220), 2)
        # Hard hat helmet (yellow)
        cv2.ellipse(frame, (w2_x, w2_y - 10), (26, 16), 0, 180, 360, (0, 230, 255), -1)
        # Legs
        cv2.line(frame, (w2_x - 14, w2_y + 105), (w2_x - 14, w2_y + 175), (50, 50, 60), 10)
        cv2.line(frame, (w2_x + 14, w2_y + 105), (w2_x + 14, w2_y + 175), (50, 50, 60), 10)

        writer.write(frame)

    writer.release()
    print(f"✅ Successfully created sample video: {out_file.resolve()} ({out_file.stat().st_size / 1024:.1f} KB)")
    return str(out_file)


if __name__ == "__main__":
    generate_synthetic_ppe_video()

