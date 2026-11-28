"""TensorRT Export Utility for YOLOv8 Safety Model.

Exports YOLOv8 weights (.pt) to an optimized TensorRT engine (.engine)
utilizing FP16 precision on NVIDIA RTX 3060.
"""

import argparse
import sys
from pathlib import Path
from ultralytics import YOLO

# Fix Windows console UTF-8 encoding
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from config.settings import get_config


def export_to_tensorrt(weights_path: str, imgsz: int = 640, half: bool = True, device: int = 0) -> str:
    print("=" * 65)
    print(" TENSORRT ENGINE EXPORT")
    print("=" * 65)
    print(f"Source Weights: {weights_path}")
    print(f"Target Imgsz:   {imgsz}")
    print(f"FP16 Precision: {half}")
    print(f"Device:         CUDA:{device}")

    model_file = Path(weights_path)
    if not model_file.exists():
        fallback = get_config().model.fallback_weights
        print(f"⚠️ Warning: '{weights_path}' not found. Falling back to '{fallback}'.")
        model_file = Path(fallback)

    try:
        model = YOLO(str(model_file))
        print("Starting TensorRT export (this may take several minutes on first build)...")
        engine_path = model.export(
            format="engine",
            imgsz=imgsz,
            half=half,
            device=device,
            workspace=4,  # 4 GB VRAM limit for RTX 3060
            verbose=True,
        )
        print(f"✅ TensorRT Engine exported successfully to: {engine_path}")
        print("\nTo enable TensorRT in config.yaml, set:")
        print("  model:")
        print("    use_tensorrt: true")
        print(f"    tensorrt_engine_path: '{engine_path}'")
        return str(engine_path)
    except Exception as e:
        print(f"❌ TensorRT export error: {e}")
        print("\n💡 Note: TensorRT export requires NVIDIA TensorRT and CUDA toolkits.")
        print("   If TensorRT is not yet installed in your environment, you can install it via:")
        print("   pip install tensorrt")
        return ""


def main():
    parser = argparse.ArgumentParser(description="Export YOLOv8 model to TensorRT engine.")
    parser.add_argument("--weights", type=str, default="models/best.pt", help="Path to .pt weights")
    parser.add_argument("--imgsz", type=int, default=640, help="Image size")
    parser.add_argument("--device", type=int, default=0, help="CUDA device index")
    args = parser.parse_args()

    export_to_tensorrt(weights_path=args.weights, imgsz=args.imgsz, device=args.device)


if __name__ == "__main__":
    main()

