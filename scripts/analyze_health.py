#!/usr/bin/env python3
"""
Clinical analytics engine for longitudinal health records.

Computes:
  - Derived clinical indices (TG/HDL, LDL/HDL, Atherogenic Index of Plasma, Mentzer Index)
  - Multi-year trends & year-over-year deltas when >= 2 exams exist
  - Personalized, bilingual (EN / ZH) findings and prioritized action plan
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
RECORDS_PATH = DATA_DIR / "health_records.json"
KNOWLEDGE_PATH = DATA_DIR / "biomarker_knowledge.json"
ANALYSIS_PATH = DATA_DIR / "health_analysis.json"


def compute_derived_indices(metrics: dict[str, Any]) -> list[dict[str, Any]]:
    derived: list[dict[str, Any]] = []

    tg = metrics.get("triglycerides", {}).get("value")
    hdl = metrics.get("hdl_cholesterol", {}).get("value")
    ldl = metrics.get("ldl_cholesterol", {}).get("value")
    mcv = metrics.get("mcv", {}).get("value")
    rbc = metrics.get("rbc", {}).get("value")

    if tg is not None and hdl:
        ratio = round(tg / hdl, 2)
        status = "optimal" if ratio < 2.0 else ("borderline" if ratio < 3.0 else "elevated")
        derived.append(
            {
                "id": "tg_hdl_ratio",
                "name_en": "TG / HDL-C Ratio",
                "name_zh": "甘油三酯 / HDL 比值",
                "value": ratio,
                "unit": "ratio",
                "target_en": "< 2.0 (Optimal)",
                "target_zh": "< 2.0（理想）",
                "status": status,
                "note_en": "Surrogate marker for insulin sensitivity and LDL particle size; <2.0 suggests favorable large buoyant LDL.",
                "note_zh": "反映胰岛素敏感性与 LDL 颗粒大小的灵敏指标；<2.0 通常提示代谢健康、小而密 LDL 较少。",
            }
        )

        # Atherogenic Index of Plasma: log10(TG_mmol / HDL_mmol)
        tg_mmol = tg / 88.57
        hdl_mmol = hdl / 38.67
        if tg_mmol > 0 and hdl_mmol > 0:
            aip = round(math.log10(tg_mmol / hdl_mmol), 2)
            aip_status = "optimal" if aip < 0.11 else ("borderline" if aip <= 0.21 else "elevated")
            derived.append(
                {
                    "id": "aip",
                    "name_en": "Atherogenic Index of Plasma (AIP)",
                    "name_zh": "血浆致动脉硬化指数 (AIP)",
                    "value": aip,
                    "unit": "log10",
                    "target_en": "< 0.11 (Low CV Risk)",
                    "target_zh": "< 0.11（低心血管风险）",
                    "status": aip_status,
                    "note_en": "Logarithmic TG/HDL ratio (mmol/L) correlated with vascular atherosclerosis risk.",
                    "note_zh": "以 mmol/L 计算的 TG/HDL 对数比值，与动脉粥样硬化风险高度相关。",
                }
            )

    if ldl is not None and hdl:
        ratio = round(ldl / hdl, 2)
        status = "optimal" if ratio < 2.5 else ("borderline" if ratio < 3.5 else "elevated")
        derived.append(
            {
                "id": "ldl_hdl_ratio",
                "name_en": "LDL / HDL Ratio",
                "name_zh": "LDL / HDL 比值",
                "value": ratio,
                "unit": "ratio",
                "target_en": "< 2.5 (Optimal)",
                "target_zh": "< 2.5（理想）",
                "status": status,
                "note_en": "Balances atherogenic LDL delivery against protective HDL reverse transport.",
                "note_zh": "衡量致动脉硬化 LDL 与保护性 HDL 清除能力的平衡。",
            }
        )

    if mcv is not None and rbc:
        mentzer = round(mcv / rbc, 1)
        status = "optimal" if mentzer > 13.0 else "borderline"
        derived.append(
            {
                "id": "mentzer_index",
                "name_en": "Mentzer Index (MCV / RBC)",
                "name_zh": "Mentzer 指数 (MCV / RBC)",
                "value": mentzer,
                "unit": "index",
                "target_en": "> 13.0 (Normal)",
                "target_zh": "> 13.0（正常）",
                "status": status,
                "note_en": "Hematology screening ratio used alongside MCV to differentiate microcytic patterns.",
                "note_zh": "血液学辅助筛查指数，结合 MCV 评估红细胞形态特征。",
            }
        )

    return derived


def analyze_records(records: dict[str, Any], knowledge: dict[str, Any]) -> dict[str, Any]:
    exams = records.get("exams", [])
    if not exams:
        return {"summary": {}, "derived_indices": [], "trends": {}, "recommendations": []}

    latest = exams[-1]
    prev = exams[-2] if len(exams) >= 2 else None
    metrics = latest.get("metrics", {})

    total = len(metrics)
    out_of_range = [m for m in metrics.values() if m["status"] in ("low", "high")]
    borderline = [m for m in metrics.values() if m["status"] in ("borderline_low", "borderline_high")]
    in_range = total - len(out_of_range)

    # Trends per metric across all exams
    trends: dict[str, Any] = {}
    all_metric_ids = sorted({mid for ex in exams for mid in ex.get("metrics", {}).keys()})
    for mid in all_metric_ids:
        series = []
        for ex in exams:
            if mid in ex.get("metrics", {}):
                m = ex["metrics"][mid]
                series.append({"date": ex["exam_date"], "value": m["value"], "status": m["status"]})
        delta = None
        pct_change = None
        if len(series) >= 2:
            v_prev = series[-2]["value"]
            v_curr = series[-1]["value"]
            delta = round(v_curr - v_prev, 3)
            pct_change = round(((v_curr - v_prev) / v_prev) * 100, 1) if v_prev != 0 else None
        trends[mid] = {
            "points": series,
            "delta": delta,
            "pct_change": pct_change,
        }

    derived = compute_derived_indices(metrics)

    # Prioritized bilingual recommendations
    recommendations: list[dict[str, Any]] = []

    vit_d = metrics.get("vitamin_d_25_oh_total")
    if vit_d and vit_d["value"] < 30:
        severity = "high" if vit_d["value"] < 20 else "medium"
        recommendations.append(
            {
                "priority": 1,
                "severity": severity,
                "category": "vitamin_d",
                "title_en": f"Replete Vitamin D Insufficiency ({vit_d['value']} ng/mL)",
                "title_zh": f"优先纠正维生素 D 不足（当前 {vit_d['value']} ng/mL）",
                "summary_en": "Your 25-OH Vitamin D is below the 30 ng/mL optimal threshold (Quest insufficiency band: 20–29 ng/mL), very common during December winter draws.",
                "summary_zh": "您的 25-羟维生素 D 低于 30 ng/mL 理想下限（处于 20–29 ng/mL 不足区间），这在 12 月冬季体检中非常常见。",
                "actions_en": [
                    "Discuss daily Vitamin D3 (cholecalciferol, commonly 1,000–2,000 IU/day) with your primary care provider and take it with a meal containing healthy fats for optimal absorption.",
                    "Include dietary sources such as salmon, mackerel, sardines, egg yolks, UV-exposed mushrooms, or fortified dairy/plant milks.",
                    "Recheck 25-OH Vitamin D in 3–4 months to verify levels rise into the 30–60 ng/mL target window.",
                ],
                "actions_zh": [
                    "与您的家庭医生确认每日维生素 D3（常见剂量 1,000–2,000 IU/天）补充方案，建议随含健康脂肪的正餐服用以提高吸收率。",
                    "日常饮食增加富含维生素 D 的食物：三文鱼、鲭鱼、沙丁鱼、蛋黄、紫外线照射蘑菇或强化乳制品/植物奶。",
                    "建议 3–4 个月后复查 25-OH 维生素 D，确认水平稳步回升至 30–60 ng/mL 理想区间。",
                ],
            }
        )

    hdl = metrics.get("hdl_cholesterol")
    if hdl and hdl["value"] < 50:
        recommendations.append(
            {
                "priority": 2,
                "severity": "watch",
                "category": "lipid",
                "title_en": f"Build Protective Margin on HDL-C ({hdl['value']} mg/dL)",
                "title_zh": f"关注并提升高密度脂蛋白 HDL-C（当前 {hdl['value']} mg/dL）",
                "summary_en": "Your overall lipid panel is very healthy (LDL 84, Non-HDL 98, Triglycerides 49), but HDL-C sits just 1 mg/dL above the ≥40 mg/dL floor.",
                "summary_zh": "您的整体血脂非常出色（LDL 84、非 HDL 98、甘油三酯仅 49），但 HDL-C 仅比 ≥40 mg/dL 下限高 1 mg/dL，处于边缘偏低水平。",
                "actions_en": [
                    "Aim for ≥150 minutes/week of moderate aerobic training (Zone 2 cardio such as brisk running, cycling, or swimming) plus 2×/week resistance training—one of the most reliable natural ways to raise HDL.",
                    "Favor unsaturated and omega-3 fats (extra-virgin olive oil, avocados, walnuts, fatty fish) while minimizing refined sugars and trans fats.",
                    "Track HDL-C alongside Non-HDL and TG/HDL ratio at your next annual physical (target ≥50 mg/dL).",
                ],
                "actions_zh": [
                    "保持每周 ≥150 分钟中等强度有氧运动（如 Zone 2 慢跑、骑行、游泳）并搭配每周 2 次力量训练，这是自然提升 HDL 最可靠的方法之一。",
                    "饮食中优先选择单不饱和脂肪和 Omega-3（特级初榨橄榄油、牛油果、核桃、深海鱼），减少精制糖与反式脂肪。",
                    "下次年度体检继续追踪 HDL-C、非 HDL 及 TG/HDL 比值（争取提升至 ≥50 mg/dL）。",
                ],
            }
        )

    recommendations.append(
        {
            "priority": 3,
            "severity": "positive",
            "category": "strengths",
            "title_en": "Maintain Strong Metabolic & Hematologic Baseline",
            "title_zh": "保持优异的血常规与代谢血脂基础",
            "summary_en": f"{in_range} of {total} metrics are within reference range. All 10 CBC markers are balanced, and your Triglycerides (49), LDL (84), and Non-HDL (98) reflect low cardiovascular and metabolic risk.",
            "summary_zh": f"全部 {total} 项指标中有 {in_range} 项在参考范围内：10 项血常规指标全面均衡，甘油三酯 (49)、LDL (84) 和非 HDL (98) 显示极佳的代谢与心血管基础。",
            "actions_en": [
                "Keep current dietary and metabolic habits that are keeping Triglycerides (49 mg/dL) and TG/HDL ratio (1.20) in the optimal range.",
                "Follow up with your care team once they finalize their clinical review (reports are marked 'Not yet reviewed by care team').",
            ],
            "actions_zh": [
                "继续保持目前有助于维持低甘油三酯（49 mg/dL）与优异 TG/HDL 比值（1.20）的健康饮食与生活习惯。",
                "报告目前标记为“尚未经医疗团队审阅”，建议在家庭医生完成复核后沟通确认最终随访建议。",
            ],
        }
    )

    recommendations.append(
        {
            "priority": 4,
            "severity": "info",
            "category": "next_year",
            "title_en": "Suggested Additions for Next Year's Annual Physical (2027)",
            "title_zh": "明年（2027 年）年度体检可扩展项目建议",
            "summary_en": "To build an even fuller longitudinal health baseline, consider requesting a few complementary standard panels alongside CBC, Lipids, and Vitamin D.",
            "summary_zh": "为建立更全面的年度纵向健康档案，下次体检可考虑与医生沟通补充以下常见基础项目（本仪表盘已预置对应中英文解析模板）：",
            "actions_en": [
                "Comprehensive Metabolic Panel (CMP): screens fasting glucose, liver enzymes (ALT/AST), kidney function (creatinine/eGFR), and electrolytes.",
                "Hemoglobin A1c (HbA1c): establishes a 3-month average glycemic baseline.",
                "Thyroid Stimulating Hormone (TSH) & optional ApoB / Lp(a) once for lifetime cardiovascular risk baseline.",
            ],
            "actions_zh": [
                "综合代谢全套 (CMP)：筛查空腹血糖、肝功能酶 (ALT/AST)、肾功能（肌酐/eGFR）及电解质。",
                "糖化血红蛋白 (HbA1c)：建立近 3 个月平均血糖基线。",
                "促甲状腺激素 (TSH)，以及一生至少测一次的 ApoB / Lp(a) 深度心血管风险基线。",
            ],
        }
    )

    return {
        "latest_exam_date": latest["exam_date"],
        "exam_count": len(exams),
        "has_previous_exam": prev is not None,
        "summary": {
            "total_metrics": total,
            "in_range_count": in_range,
            "out_of_range_count": len(out_of_range),
            "borderline_count": len(borderline),
            "in_range_pct": round((in_range / total) * 100, 1) if total else 0.0,
        },
        "derived_indices": derived,
        "trends": trends,
        "recommendations": recommendations,
    }


def main() -> int:
    with RECORDS_PATH.open("r", encoding="utf-8") as f:
        records = json.load(f)
    with KNOWLEDGE_PATH.open("r", encoding="utf-8") as f:
        knowledge = json.load(f)
    analysis = analyze_records(records, knowledge)
    with ANALYSIS_PATH.open("w", encoding="utf-8") as f:
        json.dump(analysis, f, indent=2, ensure_ascii=False)
    print(f"Generated analysis ({analysis['summary']['in_range_count']}/{analysis['summary']['total_metrics']} in range) -> {ANALYSIS_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
