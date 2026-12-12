"""Entry point."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from src.main import run

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--mock", action="store_true")
    args = ap.parse_args()
    run(args.config, dry_run=args.dry_run, mock=args.mock)