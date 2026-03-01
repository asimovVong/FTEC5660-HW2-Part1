# FTEC5660 Homework 02 – Part 1: CV Verification System

**Student ID:** 11552445509

## Overview

This project implements an agentic CV verification system that:
- Connects to the SocialGraph MCP server (Facebook/LinkedIn tools)
- Extracts structured information from CV files (PDF or text)
- Searches and matches the most similar LinkedIn/Facebook profile (no rejection for no exact match)
- Detects discrepancies between CV claims and social media data
- Generates a verification report (JSON + Markdown) and risk scores for evaluation

## Submission (per homework PDF)

- **report.pdf** (max 5 pages): export from `report.md` (system architecture, design decisions, agent workflow, tool usage strategy, sample verification results)
- **Python implementation**: `src/*.py`
- **Public GitHub repository**: https://github.com/asimovVong/FTEC5660-HW2-Part1

## Requirements

- Python 3.10+
- Dependencies: `pip install -r requirements.txt`

## Project Structure

```
part1_cv_verification/
├── README.md
├── requirements.txt
├── src/
│   ├── main.py       # CLI entry
│   ├── mcp_client.py  # MCP tool wrapper (SocialGraph)
│   ├── cv_parser.py   # CV text/PDF → structured fields
│   ├── matcher.py     # Candidate search & scoring (LinkedIn/Facebook)
│   └── verifier.py    # Discrepancy checks & risk score
├── outputs/          # Run logs, report.json, report.md, evaluation.json
└── report/           # For report.pdf assets
```

## How to Run

From the **project root** (parent of `src/`):

```bash
# Install
pip install -r requirements.txt

# Process all CVs in a directory (e.g. CV_1.pdf … CV_5.pdf)
python src/main.py --cv_dir ../CV --out outputs --student_id 11552445509

# Or specify CV files explicitly
python src/main.py --cv ../CV/CV_1.pdf ../CV/CV_2.pdf --out outputs
```

Outputs in `outputs/`:
- **report.json** – full structured report for all CVs
- **report.md** – human-readable verification report
- **run.log** – tool calls and step log
- **evaluation.json** – `scores` list and evaluation result (threshold 0.5, groundtruth `[1,1,1,0,0]`)

The script prints the **scores** list for the evaluation code:

```python
scores = [s1, s2, s3, s4, s5]  # one float in [0,1] per CV, same order as CV_1..CV_5
```

## Design Notes

- **No rejection for missing exact match**: the matcher always selects the best available candidate and proceeds to verification.
- **CV internal inconsistencies**: treated as ground truth for MCP verification; inconsistencies only lower the risk score (per TA Q&A).
- **Risk score**: in `[0, 1]`; higher = more reliable. Used as the evaluation score (threshold 0.5).

---

## Before You Submit

1. **report.pdf**: Export `report.md` to PDF (max 5 pages), then add and commit: `git add report.pdf && git commit -m "Add report.pdf"`.
2. **report.md**: Fill in your name at the top; add a screenshot or paste of 1–2 sample CV results in Section 3.3 if desired.
3. **Push to GitHub**: `git remote add origin https://github.com/asimovVong/FTEC5660-HW2-Part1.git` (if not already), then `git push -u origin main`.
