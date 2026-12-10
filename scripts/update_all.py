#!/usr/bin/env python3
"""
One-command update pipeline for the Annual Health Record Dashboard.

Usage:
  python3 scripts/update_all.py             # Sync PDFs from Drive -> parse -> analyze -> build HTML
  python3 scripts/update_all.py --no-sync   # Parse local data/pdfs/*.pdf -> analyze -> build HTML
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent


def run_step(cmd: list[str]) -> None:
    print(f"==> Running: {' '.join(cmd)}")
    subprocess.run(cmd, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync, parse, analyze, and rebuild the health dashboard.")
    parser.add_argument("--no-sync", action="store_true", help="Skip Google Drive sync and use local data/pdfs/*.pdf.")
    parser.add_argument("--out", type=str, default=None, help="Optional custom output HTML path.")
    args = parser.parse_args()

    parse_cmd = [sys.executable, str(SCRIPTS_DIR / "parse_mychart_pdfs.py")]
    if args.no_sync:
        parse_cmd.append("--no-sync")
    run_step(parse_cmd)

    run_step([sys.executable, str(SCRIPTS_DIR / "analyze_health.py")])

    build_cmd = [sys.executable, str(SCRIPTS_DIR / "build_dashboard.py")]
    if args.out:
        build_cmd.extend(["--out", args.out])
    run_step(build_cmd)

    print("All steps completed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
