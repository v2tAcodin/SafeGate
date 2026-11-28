"""Environment, Hardware, Model, and Network Diagnostics Script.

Verifies:
1. Python version (3.10+ requirement)
2. PyTorch installation, CUDA availability, GPU name (NVIDIA RTX 3060), and VRAM
3. Model weight loading (models/best.pt or yolov8n.pt fallback) and class names
4. Network reachability to the configured Imou camera RTSP IP and port
"""

import os
import socket
import sys
import time
from pathlib import Path

# Fix Windows console UTF-8 encoding
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# Add project root to sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from config.settings import get_config


def check_python_environment():
    print("=" * 65)
    print(" 1. PYTHON ENVIRONMENT CHECK")
    print("=" * 65)
    ver = sys.version_info
    print(f"Python Version: {ver.major}.{ver.minor}.{ver.micro}")
    if ver.major < 3 or (ver.major == 3 and ver.minor < 10):
        print("❌ ERROR: Python 3.10 or higher is required.")
        return False
    print("✅ Python version satisfies requirement (>= 3.10).")
    return True


def check_cuda_and_pytorch():
    print("\n" + "=" * 65)
    print(" 2. PYTORCH & NVIDIA CUDA HARDWARE ACCELERATION")
    print("=" * 65)
    try:
        import torch
        print(f"PyTorch Version: {torch.__version__}")
        cuda_avail = torch.cuda.is_available()
        print(f"CUDA Available:  {cuda_avail}")

        if not cuda_avail:
            print("⚠️ WARNING: CUDA is NOT available to PyTorch! Falling back to CPU mode.")
            return False

        device_count = torch.cuda.device_count()
        print(f"CUDA Device Count: {device_count}")
        for i in range(device_count):
            dev_name = torch.cuda.get_device_name(i)
            vram_gb = torch.cuda.get_device_properties(i).total_memory / (1024**3)
            print(f"  Device [{i}]: {dev_name} ({vram_gb:.2f} GB VRAM)")

        # Run quick tensor test
        t0 = time.time()
        x = torch.randn((1000, 1000), device="cuda:0", dtype=torch.float16)
        y = torch.matmul(x, x)
        torch.cuda.synchronize()
        dt = (time.time() - t0) * 1000.0
        print(f"✅ CUDA FP16 matmul test passed in {dt:.2f} ms on {torch.cuda.get_device_name(0)}.")
        return True
    except Exception as e:
        print(f"❌ ERROR initializing PyTorch/CUDA: {e}")
        return False


def check_model_loading():
    print("\n" + "=" * 65)
    print(" 3. MODEL WEIGHTS & CLASS MAPPING")
    print("=" * 65)
    try:
        from ultralytics import YOLO
        cfg = get_config()
        weights_path = Path(cfg.model.weights_path)
        fallback_path = Path(cfg.model.fallback_weights)

        if weights_path.exists():
            print(f"Found primary model weights: {weights_path}")
            target = str(weights_path)
        else:
            print(f"⚠️ Primary weights '{weights_path}' missing. Falling back to '{fallback_path}'.")
            target = str(fallback_path)

        model = YOLO(target)
        names = model.names
        print(f"Successfully loaded model from: {target}")
        print(f"Discovered {len(names)} total classes from model.names:")
        for idx, name in names.items():
            print(f"  [{idx}]: {name}")

        cfg_violations = {c.lower() for c in cfg.model.violation_classes}
        matched_violations = [n for n in names.values() if n.lower() in cfg_violations]
        print(f"\nConfigured Violation Classes: {cfg.model.violation_classes}")
        print(f"Active Matched Violations:     {matched_violations}")
        if not matched_violations:
            print("⚠️ NOTE: None of the configured violation classes matched model.names.")
            print("   (Ensure config.yaml has classes matching your trained model, e.g. person, no_helmet, etc.)")
        else:
            print(f"✅ Matched {len(matched_violations)} violation classes.")
        return True
    except Exception as e:
        print(f"❌ ERROR loading model: {e}")
        return False


def check_camera_reachability():
    print("\n" + "=" * 65)
    print(" 4. CAMERA RTSP CONNECTIVITY CHECK")
    print("=" * 65)
    cfg = get_config()
    ip = cfg.env.camera_ip
    port = cfg.env.rtsp_port
    rtsp_url = cfg.build_rtsp_url()

    print(f"Camera IP:   {ip}")
    print(f"RTSP Port:   {port}")
    # Mask credentials for display
    masked_url = rtsp_url.replace(cfg.env.safety_code, "********") if cfg.env.safety_code else rtsp_url
    print(f"RTSP Target: {masked_url}")

    # Test TCP socket connection to camera IP and RTSP port
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(2.5)
    try:
        t0 = time.time()
        result = sock.connect_ex((ip, port))
        latency_ms = (time.time() - t0) * 1000.0
        if result == 0:
            print(f"✅ Camera port {port} is OPEN and reachable at {ip} ({latency_ms:.1f}ms).")
            return True
        else:
            print(f"ℹ️ Camera host {ip}:{port} is currently unreachable (error code {result}).")
            print("   (Normal if you are currently developing locally without the camera connected).")
            print("   You can run the system using a video file or webcam: --source sample.mp4 or --source 0")
            return False
    except Exception as e:
        print(f"ℹ️ Socket check note: {e}")
        return False
    finally:
        sock.close()


def main():
    print("\n🔍 WORKPLACE SAFETY MONITORING SYSTEM - PRE-FLIGHT CHECK\n")
    p1 = check_python_environment()
    p2 = check_cuda_and_pytorch()
    p3 = check_model_loading()
    p4 = check_camera_reachability()

    print("\n" + "=" * 65)
    print(" SUMMARY")
    print("=" * 65)
    print(f"  Python 3.10+   : {'PASS' if p1 else 'FAIL'}")
    print(f"  CUDA GPU       : {'PASS (RTX 3060 CUDA)' if p2 else 'FALLBACK (CPU)'}")
    print(f"  YOLO Model     : {'PASS' if p3 else 'FAIL'}")
    print(f"  Camera RTSP    : {'REACHABLE' if p4 else 'OFFLINE (Use video source for testing)'}")
    print("=" * 65 + "\n")


if __name__ == "__main__":
    main()
