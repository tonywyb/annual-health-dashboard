#!/usr/bin/env python3
"""
Parse MyChart (My Premise Health / Quest Diagnostics) lab PDFs into a clean,
chronological, multi-year JSON dataset (`data/health_records.json`).

Supports:
  1. Syncing all PDFs from the Google Drive "Health Record" folder (default), OR
  2. Parsing any local PDFs placed in `data/pdfs/` (`--no-sync`).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pymupdf

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
PDF_DIR = DATA_DIR / "pdfs"
KNOWLEDGE_PATH = DATA_DIR / "biomarker_knowledge.json"
RECORDS_PATH = DATA_DIR / "health_records.json"

DEFAULT_DRIVE_FOLDER_ID = os.environ.get("HEALTH_DRIVE_FOLDER_ID", "")


def load_knowledge() -> dict[str, Any]:
    with KNOWLEDGE_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def build_alias_lookup(knowledge: dict[str, Any]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for metric_id, info in knowledge["metrics"].items():
        lookup[normalize_label(metric_id)] = metric_id
        lookup[normalize_label(info["name_en"])] = metric_id
        for alias in info.get("aliases", []):
            lookup[normalize_label(alias)] = metric_id
    return lookup


def normalize_label(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def sync_drive_pdfs(folder_id: str, dest_dir: Path) -> list[Path]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    cmd = ["gdrive", "readonly", "ls", folder_id, "--max", "200", "--json"]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    items = json.loads(proc.stdout)
    downloaded: list[Path] = []
    for item in items:
        if item.get("mimeType") != "application/pdf":
            continue
        name = item["name"]
        file_id = item["id"]
        out_path = dest_dir / name
        subprocess.run(
            ["gdrive", "readonly", "download", file_id, "--out", str(out_path)],
            capture_output=True,
            text=True,
            check=True,
        )
        downloaded.append(out_path)
    return sorted(downloaded)


def parse_date_str(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = re.sub(r"\s+", " ", raw.strip())
    for fmt in (
        "%b %d, %Y %I:%M %p",
        "%B %d, %Y %I:%M %p",
        "%b %d, %Y",
        "%B %d, %Y",
        "%Y-%m-%d",
        "%m/%d/%Y",
    ):
        try:
            return datetime.strptime(cleaned, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def parse_range_spec(spec: str) -> tuple[float | None, float | None, str]:
    """Parse reference range strings like '30 - 100 ng/mL', '<200 mg/dL', '> OR = 40 mg/dL', '<5.0 (calc)'."""
    s = spec.strip()

    # Range: low - high [unit]
    m = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*[-–]\s*([0-9]+(?:\.[0-9]+)?)\s*(.*)$", s)
    if m:
        return float(m.group(1)), float(m.group(2)), m.group(3).strip()

    # Upper bound: < or <=
    m = re.match(r"^(?:<=|<|≤|<\s*OR\s*=)\s*([0-9]+(?:\.[0-9]+)?)\s*(.*)$", s, re.IGNORECASE)
    if m:
        return None, float(m.group(1)), m.group(2).strip()

    # Lower bound: > or >= or > OR =
    m = re.match(r"^(?:>=|>|≥|>\s*OR\s*=)\s*([0-9]+(?:\.[0-9]+)?)\s*(.*)$", s, re.IGNORECASE)
    if m:
        return float(m.group(1)), None, m.group(2).strip()

    return None, None, ""


def clean_unit(unit: str, fallback: str = "") -> str:
    u = unit.replace("(calc)", "").strip()
    return u if u else fallback


def is_number(token: str) -> bool:
    return bool(re.match(r"^[+-]?\d+(?:\.\d+)?$", token.strip()))


def compute_status(
    value: float,
    ref_low: float | None,
    ref_high: float | None,
    explicit_flag: str | None = None,
    direction: str = "range",
) -> str:
    if explicit_flag:
        fl = explicit_flag.strip().lower()
        if fl in ("low", "l"):
            return "low"
        if fl in ("high", "h"):
            return "high"

    if ref_low is not None and value < ref_low:
        return "low"
    if ref_high is not None and value >= ref_high and direction == "lower_better":
        return "high"
    if ref_high is not None and value > ref_high:
        return "high"

    # Borderline watch detection: within 5% of threshold (or within 2 units on HDL floor)
    if ref_low is not None and ref_high is None:
        if value - ref_low <= max(2.0, ref_low * 0.05):
            return "borderline_low"
    elif ref_low is None and ref_high is not None:
        if ref_high - value <= max(1.0, ref_high * 0.05):
            return "borderline_high"
    return "normal"


def extract_pdf_lines(pdf_path: Path) -> list[str]:
    doc = pymupdf.open(pdf_path)
    lines: list[str] = []
    for page in doc:
        page_text = page.get_text("text")
        for raw_line in page_text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            # Filter MyChart Chrome print headers/footers
            if line.startswith("https://www.mypremisehealth.com/"):
                continue
            if line == "My Premise Health - Test Details":
                continue
            if re.match(r"^\d{1,2}/\d{1,2}/\d{2,4},\s+\d{1,2}:\d{2}\s+[AP]M$", line):
                continue
            if re.match(r"^\d+/\d+$", line):
                continue
            if line.startswith("MyChart® licensed from Epic"):
                continue
            lines.append(line)
    return lines


def parse_single_pdf(
    pdf_path: Path,
    knowledge: dict[str, Any],
    alias_lookup: dict[str, str],
) -> dict[str, Any]:
    lines = extract_pdf_lines(pdf_path)
    full_text = "\n".join(lines)

    # Metadata
    meta: dict[str, Any] = {
        "source_file": pdf_path.name,
        "panel_title": None,
        "patient_name": None,
        "dob": None,
        "pcp": None,
        "ordering_provider": None,
        "collection_date": None,
        "collection_datetime_raw": None,
        "result_date": None,
        "result_status": None,
        "resulting_lab": None,
        "care_team_reviewed": True,
    }

    for i, line in enumerate(lines):
        if line.startswith("Name:") and "DOB:" in line:
            m_name = re.search(r"Name:\s*([^|]+)", line)
            m_dob = re.search(r"DOB:\s*([^|]+)", line)
            m_pcp = re.search(r"PCP:\s*([^|]+)", line)
            if m_name:
                meta["patient_name"] = m_name.group(1).strip()
            if m_dob:
                meta["dob"] = parse_date_str(m_dob.group(1).strip()) or m_dob.group(1).strip()
            if m_pcp:
                meta["pcp"] = m_pcp.group(1).strip()
            if i + 1 < len(lines) and not lines[i + 1].startswith("Collected on"):
                meta["panel_title"] = lines[i + 1]
        elif line.startswith("Collected on "):
            raw = line.replace("Collected on ", "", 1).strip()
            meta["collection_datetime_raw"] = raw
            meta["collection_date"] = parse_date_str(raw)
        elif line.startswith("Collection date:"):
            raw = line.split(":", 1)[1].strip()
            meta["collection_datetime_raw"] = raw
            meta["collection_date"] = parse_date_str(raw)
        elif line.startswith("Result date:"):
            meta["result_date"] = parse_date_str(line.split(":", 1)[1].strip())
        elif line.startswith("Ordering provider:"):
            meta["ordering_provider"] = line.split(":", 1)[1].strip()
        elif line.startswith("Result status:"):
            meta["result_status"] = line.split(":", 1)[1].strip()
        elif line == "Resulting lab:" and i + 1 < len(lines):
            meta["resulting_lab"] = lines[i + 1].strip()
        elif "Not yet reviewed by care team" in line:
            meta["care_team_reviewed"] = False

    # Fallback collection date from filename (e.g. *_2026_12_08.pdf)
    if not meta["collection_date"]:
        m_fn = re.search(r"(\d{4})[_-](\d{2})[_-](\d{2})", pdf_path.name)
        if m_fn:
            meta["collection_date"] = f"{m_fn.group(1)}-{m_fn.group(2)}-{m_fn.group(3)}"

    # Identify metric start indices in `lines`.
    # A metric card begins at a non-numeric title line that is either:
    #   (a) immediately followed by "Normal range:", "Normal value:", or "Reference range:", OR
    #   (b) immediately followed by a unit subline (e.g. "mg/dL (calc)") and then a range line.
    metric_starts: list[tuple[int, str]] = []
    skip_titles = {
        "results",
        "new",
        "value",
        "see note 1",
        "note 1",
        "not yet reviewed by care team.",
        "quest",
    }
    if meta["panel_title"]:
        skip_titles.add(meta["panel_title"].lower())
    if meta["resulting_lab"]:
        skip_titles.add(meta["resulting_lab"].lower())

    range_prefixes = ("Normal range:", "Normal value:", "Reference range:")

    for idx, line in enumerate(lines):
        low_line = line.lower()
        if low_line in skip_titles or is_number(line):
            continue
        if idx > 0 and lines[idx - 1] == "Resulting lab:":
            continue
        if any(
            line.startswith(prefix)
            for prefix in (
                "Name:",
                "Collected on",
                "Ordering provider:",
                "Collection date:",
                "Specimens:",
                "Result date:",
                "Result status:",
                "Resulting lab:",
                "Normal range:",
                "Normal value:",
                "Reference range:",
            )
        ):
            continue
        # Skip pure unit sublines like "mg/dL (calc)"
        if re.match(r"^(?:mg/dL|g/dL|ng/mL|fL|pg|%|mIU/L|Thousand/uL|Million/uL)(?:\s*\(calc\))?$", line, re.IGNORECASE):
            continue

        next1 = lines[idx + 1] if idx + 1 < len(lines) else ""
        next2 = lines[idx + 2] if idx + 2 < len(lines) else ""
        is_unit_subline = bool(
            re.match(r"^(?:mg/dL|g/dL|ng/mL|fL|pg|%|mIU/L|Thousand/uL|Million/uL)(?:\s*\(calc\))?$", next1, re.IGNORECASE)
        )
        if next1.startswith(range_prefixes) or (is_unit_subline and next2.startswith(range_prefixes)):
            metric_starts.append((idx, line))

    metrics: list[dict[str, Any]] = []
    for pos, (start_idx, raw_name) in enumerate(metric_starts):
        end_idx = metric_starts[pos + 1][0] if pos + 1 < len(metric_starts) else len(lines)
        block = lines[start_idx:end_idx]

        metric_id = alias_lookup.get(normalize_label(raw_name), slugify(raw_name))
        kb = knowledge["metrics"].get(metric_id, {})

        ref_low = kb.get("ref_low")
        ref_high = kb.get("ref_high")
        unit = kb.get("unit", "")
        ref_text = ""

        # Extract reference range & unit from block
        for b_idx, bline in enumerate(block[1:], 1):
            if bline.startswith(("Normal range:", "Normal value:", "Reference range:")):
                ref_text = bline.split(":", 1)[1].strip()
                p_low, p_high, p_unit = parse_range_spec(ref_text)
                if p_low is not None or p_high is not None:
                    ref_low, ref_high = p_low, p_high
                if p_unit:
                    unit = clean_unit(p_unit, unit)
                # Handle LDL Calculated case where unit line precedes Reference range
                elif b_idx > 1 and ("mg/dL" in block[b_idx - 1] or "/" in block[b_idx - 1]):
                    unit = clean_unit(block[b_idx - 1], unit)
                break

        # Extract measured value and optional explicit flag
        value: float | None = None
        explicit_flag: str | None = None

        # Pattern A: Explicit "Value" label followed by number (Lipid panel style)
        for b_idx, bline in enumerate(block):
            if bline == "Value" and b_idx + 1 < len(block) and is_number(block[b_idx + 1]):
                value = float(block[b_idx + 1])
                if b_idx + 2 < len(block) and block[b_idx + 2].lower() in ("low", "high"):
                    explicit_flag = block[b_idx + 2]
                break

        # Pattern B: Visual range bar block (CBC / Vitamin D style)
        # Numeric lines at end of block typically look like: [low, low, high, high, ACTUAL_VALUE, optional Low/High]
        if value is None:
            numeric_entries: list[tuple[int, float]] = []
            for b_idx, bline in enumerate(block):
                if is_number(bline):
                    numeric_entries.append((b_idx, float(bline)))
            if numeric_entries:
                # Filter out duplicated tick pairs (e.g. 3.8, 3.8, 10.8, 10.8) and pick the last standalone value
                last_b_idx, last_val = numeric_entries[-1]
                value = last_val
                if last_b_idx + 1 < len(block) and block[last_b_idx + 1].lower() in ("low", "high"):
                    explicit_flag = block[last_b_idx + 1]

        if value is None:
            print(f"WARNING: Could not parse value for '{raw_name}' in {pdf_path.name}", file=sys.stderr)
            continue

        direction = kb.get("direction", "range")
        status = compute_status(value, ref_low, ref_high, explicit_flag, direction)

        # Panel assignment
        panel_id = kb.get("panel")
        if not panel_id:
            pt = (meta["panel_title"] or pdf_path.stem).lower()
            if "lipid" in pt:
                panel_id = "lipid"
            elif "vitamin d" in pt:
                panel_id = "vitamin_d"
            elif "cbc" in pt or "blood count" in pt:
                panel_id = "cbc"
            else:
                panel_id = "other"

        metrics.append(
            {
                "id": metric_id,
                "raw_name": raw_name,
                "panel": panel_id,
                "value": value,
                "unit": unit,
                "ref_low": ref_low,
                "ref_high": ref_high,
                "ref_text": ref_text,
                "flag": explicit_flag,
                "status": status,
                "source_file": pdf_path.name,
            }
        )

    return {"meta": meta, "metrics": metrics}


def build_health_records(
    pdf_paths: list[Path],
    knowledge: dict[str, Any],
    redact_pii: bool = True,
) -> dict[str, Any]:
    alias_lookup = build_alias_lookup(knowledge)
    exams_by_date: dict[str, dict[str, Any]] = {}
    patient_info: dict[str, Any] = {}

    for pdf_path in sorted(pdf_paths):
        parsed = parse_single_pdf(pdf_path, knowledge, alias_lookup)
        meta = parsed["meta"]
        exam_date = meta["collection_date"] or "unknown"

        if not redact_pii and meta.get("patient_name") and not patient_info.get("name"):
            patient_info = {
                "name": meta["patient_name"],
                "dob": meta["dob"],
                "pcp": meta["pcp"],
            }

        if exam_date not in exams_by_date:
            exams_by_date[exam_date] = {
                "exam_date": exam_date,
                "exam_label": f"Annual Physical ({exam_date})",
                "exam_label_zh": f"年度体检 ({exam_date})",
                "result_date": meta.get("result_date"),
                "lab": meta.get("resulting_lab"),
                "ordering_provider": None if redact_pii else meta.get("ordering_provider"),
                "pcp": None if redact_pii else meta.get("pcp"),
                "care_team_reviewed": meta.get("care_team_reviewed", True),
                "source_files": [],
                "metrics": {},
            }

        exam = exams_by_date[exam_date]
        if meta["source_file"] not in exam["source_files"]:
            exam["source_files"].append(meta["source_file"])
        if not meta.get("care_team_reviewed", True):
            exam["care_team_reviewed"] = False

        for m in parsed["metrics"]:
            exam["metrics"][m["id"]] = m

    if redact_pii:
        patient_info = {"profile": "Personal Health Profile (PII Redacted)", "pii_redacted": True}

    exams = [exams_by_date[d] for d in sorted(exams_by_date.keys())]
    return {
        "schema_version": "1.0",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "pii_redacted": redact_pii,
        "patient": patient_info,
        "exams": exams,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Parse MyChart health record PDFs into JSON.")
    parser.add_argument("--no-sync", action="store_true", help="Skip Google Drive sync and parse local data/pdfs/*.pdf.")
    parser.add_argument("--folder-id", default=DEFAULT_DRIVE_FOLDER_ID, help="Google Drive folder ID (or set HEALTH_DRIVE_FOLDER_ID).")
    parser.add_argument("--pdf-dir", type=Path, default=PDF_DIR, help="Local directory containing PDFs.")
    parser.add_argument("--out", type=Path, default=RECORDS_PATH, help="Output JSON path.")
    parser.add_argument("--include-pii", action="store_true", help="Include patient name, DOB, and provider names (off by default for public safety).")
    args = parser.parse_args()

    knowledge = load_knowledge()
    if args.no_sync:
        pdf_paths = sorted(args.pdf_dir.glob("*.pdf"))
    else:
        if not args.folder_id:
            print("ERROR: Set HEALTH_DRIVE_FOLDER_ID or pass --folder-id (or use --no-sync).", file=sys.stderr)
            return 1
        pdf_paths = sync_drive_pdfs(args.folder_id, args.pdf_dir)

    if not pdf_paths:
        print(f"ERROR: No PDFs found in {args.pdf_dir}", file=sys.stderr)
        return 1

    records = build_health_records(pdf_paths, knowledge, redact_pii=not args.include_pii)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as f:
        json.dump(records, f, indent=2, ensure_ascii=False)

    total_metrics = sum(len(e["metrics"]) for e in records["exams"])
    print(f"Parsed {len(pdf_paths)} PDFs -> {len(records['exams'])} exam(s), {total_metrics} metrics (pii_redacted={not args.include_pii}) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
