# -*- coding: utf-8 -*-
"""
FTEC5660 HW2 Part 1 - CV Verification System.
CLI: process CV files, run MCP search & verification, output report and evaluation scores.
"""
import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path
from datetime import datetime

# Add src dir for imports when run as script
_SRC_DIR = Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from cv_parser import load_cv, ParsedCV
from matcher import match_linkedin, match_facebook
from verifier import verify

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def _sort_cv_files(paths: list) -> list:
    """Sort by CV number: CV_1.pdf, CV_2.pdf, ..."""
    def key(p):
        name = Path(p).stem
        digits = "".join(filter(str.isdigit, name))
        return int(digits) if digits else 999
    return sorted(paths, key=key)


async def process_one_cv(
    cv_path: str,
    out_dir: Path,
    run_log: list,
) -> dict:
    """Load CV, match LinkedIn/FB, verify, return report entry and score."""
    cv_path = Path(cv_path)
    run_log.append({"step": "load_cv", "file": str(cv_path), "timestamp": datetime.now().isoformat()})

    try:
        cv = load_cv(str(cv_path))
    except Exception as e:
        logger.exception("Load CV failed: %s", cv_path)
        run_log.append({"step": "load_cv", "error": str(e)})
        return {"file": cv_path.name, "error": str(e), "risk_score": 0.5, "report": {}}

    run_log.append({"step": "parsed", "name": cv.name, "location": cv.location})

    li_hit, li_profile, li_score, li_reasons = await match_linkedin(cv)
    run_log.append({
        "step": "linkedin_match",
        "chosen_id": li_hit.get("id") if li_hit else None,
        "match_score": li_score,
        "reasons": li_reasons,
    })

    fb_hit, fb_profile, fb_score, fb_reasons = await match_facebook(cv)
    run_log.append({
        "step": "facebook_match",
        "chosen_id": fb_hit.get("id") if fb_hit else None,
        "match_score": fb_score,
        "reasons": fb_reasons,
    })

    result = verify(cv, li_profile, fb_profile, include_internal=True)
    run_log.append({"step": "verify", "discrepancy_count": len(result["discrepancies"]), "risk_score": result["risk_score"]})

    report_entry = {
        "file": cv_path.name,
        "parsed_cv": cv.to_dict(),
        "linkedin": {
            "chosen_id": li_hit.get("id") if li_hit else None,
            "name": li_profile.get("name") if li_profile else None,
            "match_score": li_score,
            "match_reasons": li_reasons,
        } if li_hit else None,
        "facebook": {
            "chosen_id": fb_hit.get("id") if fb_hit else None,
            "display_name": fb_profile.get("display_name") if fb_profile else None,
            "match_score": fb_score,
            "match_reasons": fb_reasons,
        } if fb_hit else None,
        "discrepancies": result["discrepancies"],
        "risk_score": result["risk_score"],
        "rating": result["rating"],
        "summary": result["summary"],
    }
    return report_entry


def write_report_md(reports: list, out_path: Path, student_id: str = ""):
    """Write human-readable markdown report."""
    lines = [
        "# CV Verification Report",
        "",
        f"**Student ID:** {student_id}",
        f"**Generated:** {datetime.now().isoformat()}",
        "",
        "---",
        "",
    ]
    for r in reports:
        if r.get("error"):
            lines.extend([f"## {r['file']}", "", f"Error: {r['error']}", ""])
            continue
        li = r.get("linkedin") or {}
        fb = r.get("facebook") or {}
        pv = r.get("parsed_cv") or {}
        lines.extend([
            f"## {r['file']}",
            "",
            f"- **Parsed name:** {pv.get('name', '—')}",
            f"- **Location:** {pv.get('location', '—')}",
            f"- **LinkedIn match score:** {li.get('match_score', '—')}",
            f"- **Facebook match score:** {fb.get('match_score', '—')}",
            f"- **Risk score:** {r.get('risk_score', '—')}",
            f"- **Rating:** {r.get('rating', '—')}",
            "",
            "### Discrepancies",
            "",
        ])
        for d in r.get("discrepancies", []):
            lines.append(f"- **{d['field']}** ({d['severity']}, source: {d['source']})")
            lines.append(f"  - CV: {d['cv_value']}")
            lines.append(f"  - Social: {d['social_value']}")
            lines.append("")
        lines.append("---")
        lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")


def run_evaluation(scores: list, groundtruth: list = None, threshold: float = 0.5) -> dict:
    """Same as notebook: evaluate(scores, groundtruth, threshold)."""
    if groundtruth is None:
        groundtruth = [1, 1, 1, 0, 0]
    assert len(scores) == 5 and len(groundtruth) == 5
    decisions = [1 if s > threshold else 0 for s in scores]
    correct = sum(1 for p, gt in zip(decisions, groundtruth) if p == gt)
    return {
        "decisions": decisions,
        "correct": correct,
        "total": len(scores),
        "final_score": correct / len(scores),
    }


async def main_async(args):
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    run_log = []

    cv_paths = []
    if args.cv:
        cv_paths.extend(args.cv)
    if args.cv_dir:
        cv_dir = Path(args.cv_dir)
        cv_paths.extend(cv_dir.glob("*.pdf"))
        cv_paths.extend(cv_dir.glob("*.txt"))
    cv_paths = _sort_cv_files([str(p) for p in cv_paths])

    if not cv_paths:
        logger.error("No CV files given. Use --cv path1 path2 or --cv_dir dir")
        return 1

    reports = []
    for p in cv_paths:
        rep = await process_one_cv(p, out_dir, run_log)
        reports.append(rep)

    # Scores for evaluation: one per CV, same order as CV_1..CV_5
    scores = [r.get("risk_score", 0.5) for r in reports]
    # If we have exactly 5 CVs, pad or truncate to 5 for evaluation
    while len(scores) < 5:
        scores.append(0.5)
    scores = scores[:5]

    # Write outputs
    (out_dir / "report.json").write_text(json.dumps({"reports": reports, "scores": scores}, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report_md(reports, out_dir / "report.md", student_id=args.student_id or "")
    (out_dir / "run.log").write_text(json.dumps(run_log, indent=2, ensure_ascii=False), encoding="utf-8")

    # Evaluation block (same as notebook)
    groundtruth = [1, 1, 1, 0, 0]
    eval_result = run_evaluation(scores, groundtruth, threshold=0.5)
    (out_dir / "evaluation.json").write_text(json.dumps({"scores": scores, "evaluation": eval_result}, indent=2), encoding="utf-8")

    print("Scores (for evaluation code):")
    print("scores =", scores)
    print("Evaluation (groundtruth = [1,1,1,0,0]):", eval_result)
    return 0


def main():
    parser = argparse.ArgumentParser(description="FTEC5660 HW2 Part 1 - CV Verification")
    parser.add_argument("--cv", nargs="+", help="CV file path(s) (PDF or .txt)")
    parser.add_argument("--cv_dir", help="Directory containing CV_1.pdf, CV_2.pdf, ...")
    parser.add_argument("--out", default="outputs", help="Output directory (default: outputs)")
    parser.add_argument("--student_id", default="11552445509", help="Student ID for report")
    args = parser.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    sys.exit(main())
