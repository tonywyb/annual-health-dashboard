# Annual Health Record Dashboard · 年度体检健康仪表盘

A maintainable, bilingual (**EN / 中文 / Side-by-Side**) personal annual physical dashboard with visual reference-range gauges, longitudinal trend analytics, and in-browser extensibility.

> **Privacy Note**: Personal identifiers (full name, DOB, MRN, and provider names) are redacted from the published repository and `index.html`, raw lab PDFs are excluded via `.gitignore`, and `robots.txt` + `noindex` meta tags are enabled.

## Live Site

Deployed via GitHub Pages: **https://tonywyb.github.io/annual-health-dashboard/**

## Project Structure

```text
annual-health-dashboard/
├── index.html                      # Self-contained GitHub Pages dashboard (built from src + data)
├── robots.txt                      # Blocks search engine indexing
├── data/
│   ├── biomarker_knowledge.json    # Bilingual EN/ZH definitions, roles, low/high effects & optimal ranges
│   ├── health_records.json         # PII-redacted longitudinal lab dataset
│   └── health_analysis.json        # Computed derived indices, trends & recommendations
├── scripts/
│   ├── parse_mychart_pdfs.py       # Parses MyChart PDFs via PyMuPDF (PII-redacted by default)
│   ├── analyze_health.py           # Computes TG/HDL, LDL/HDL, AIP, Mentzer index, deltas & insights
│   ├── build_dashboard.py          # Compiles data + knowledge + template into standalone index.html
│   └── update_all.py               # One-command pipeline: parse -> analyze -> build
└── src/
    └── dashboard_template.html     # Responsive bilingual dashboard template (Light/Dark + EN/中文)
```

## How to Extend Next Year (2027 & Beyond) · 明年如何无缝扩展

### Option A — Automated Local / Google Drive Pipeline
1. Place new MyChart PDFs locally in `data/pdfs/` (ignored by git) **or** set `HEALTH_DRIVE_FOLDER_ID` to sync from Google Drive.
2. Run:
   ```bash
   python3 scripts/update_all.py --no-sync
   # Or with Drive sync:
   # HEALTH_DRIVE_FOLDER_ID=<your_folder_id> python3 scripts/update_all.py
   ```
3. Commit and push the rebuilt `index.html` and `data/*.json` to `main` — GitHub Pages updates automatically.

### Option B — Directly Inside the Live Dashboard (Zero Code)
Open the **Import / Extend (导入与扩展)** tab on the live site to upload JSON/CSV, paste MyChart report text, or use the guided form (including pre-configured **Fasting Glucose**, **HbA1c**, and **TSH** fields). Browser entries stay local in `localStorage` and can be exported as JSON/CSV anytime.
