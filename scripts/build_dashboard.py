#!/usr/bin/env python3
"""
Build the self-contained interactive HTML health dashboard from:
  - data/health_records.json
  - data/biomarker_knowledge.json
  - src/dashboard_template.html
Outputs:
  - dist/health_dashboard.html
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
TEMPLATE_PATH = ROOT_DIR / "src" / "dashboard_template.html"
DEFAULT_OUT = ROOT_DIR / "index.html"


def safe_inline_json(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def build_dashboard(out_path: Path = DEFAULT_OUT) -> Path:
    records = json.loads((DATA_DIR / "health_records.json").read_text(encoding="utf-8"))
    knowledge = json.loads((DATA_DIR / "biomarker_knowledge.json").read_text(encoding="utf-8"))
    template = TEMPLATE_PATH.read_text(encoding="utf-8")

    html = (
        template.replace("__HEALTH_RECORDS_JSON__", safe_inline_json(records))
        .replace("__BIOMARKER_KNOWLEDGE_JSON__", safe_inline_json(knowledge))
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    print(f"Built standalone dashboard ({len(html):,} bytes) -> {out_path}")
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build standalone interactive health dashboard HTML.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output HTML file path.")
    args = parser.parse_args()
    build_dashboard(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
