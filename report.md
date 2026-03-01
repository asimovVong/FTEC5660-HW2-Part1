# FTEC5660 Homework 02 – Part 1: CV Verification System Report

**Name:** HUANG Zixun  
**Student ID:** 11552445509  
**GitHub Repository:** [https://github.com/asimovVong/FTEC5660-HW2-Part1](https://github.com/asimovVong/FTEC5660-HW2-Part1)  

---

## 1. System Architecture and Design Decisions

### 1.1 High-Level Architecture

The system follows a pipeline: **CV input → Parse → Match (MCP) → Verify → Report**.

```
CV (PDF / .txt)  →  Parser  →  Structured CV (name, location, education, experience, skills)
                                      ↓
                              Matcher (MCP client)
                              /                    \
                    search_linkedin_people    search_facebook_users
                    get_linkedin_profile      get_facebook_profile
                              \                    /
                              Top-1 candidate each (by name/location/exp/edu/skill score)
                                      ↓
                              Verifier (discrepancy checks + internal consistency)
                                      ↓
                              Report (JSON + Markdown) + risk_score ∈ [0, 1]
```

### 1.2 Module Roles


| Module         | File                | Responsibility                                                                                                                                                                                                                                                                                                                                                                                                                    |
| -------------- | ------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Parser**     | `src/cv_parser.py`  | Extracts name, location, education, experience, skills from PDF or plain text using regex and heuristics. No LLM; reproducible.                                                                                                                                                                                                                                                                                                   |
| **MCP client** | `src/mcp_client.py` | Connects to SocialGraph MCP (`https://ftec5660.ngrok.app/mcp`), wraps all 6 tools with retry, timeout, and logging. Handles both list and dict search responses; passes `person_id` / `user_id` as-is (int or string).                                                                                                                                                                                                            |
| **Matcher**    | `src/matcher.py`    | Searches by name only (no location filter) for higher recall; scores candidates by name similarity, location, experience/education/skill overlap; always selects top-1 (no rejection for missing exact match, per TA Q&A). If `get_*_profile` fails (e.g. server expects integer id), uses search hit as profile for verification.                                                                                                |
| **Verifier**   | `src/verifier.py`   | Compares CV vs LinkedIn/Facebook profiles (education, experience, location, skills) and runs internal consistency checks (e.g. overlapping dates, fragmented timeline). Computes risk score from discrepancy counts (high/medium/low severity). When no social profile is available, uses internal consistency to assign 0.35 / 0.5 / 0.65; when internal discrepancies ≥ 2, caps risk at 0.4 so the CV is flagged as unreliable. |
| **Entry**      | `src/main.py`       | CLI: loads CVs, runs pipeline, writes `report.json`, `report.md`, `run.log`, `evaluation.json`, and prints `scores` for the evaluation script.                                                                                                                                                                                                                                                                                    |


### 1.3 Design Decisions

- **No rejection for no exact match:** The matcher always picks the best available candidate and proceeds; verification and risk score still run (per TA Q&A).
- **CV internal inconsistencies do not reject:** They only lower the risk score (e.g. internal overlap or fragmented timeline → cap at 0.4).
- **Search result shape:** MCP may return a list or a dict (e.g. `results` / `data`); the client normalises to a list so candidates are never dropped by type.
- **Fallback when get_profile fails:** When the server rejects non-integer ids, the matcher uses the search-hit payload as the “profile” so that scoring and discrepancy checks still run.

---

## 2. Agent Workflow and Tool Usage Strategy

### 2.1 Workflow Steps

1. **Load CV** – Read PDF or text; parse into structured fields.
2. **LinkedIn path** – `search_linkedin_people(q=name, location=None, limit=50, fuzzy=True)` → for each candidate call `get_linkedin_profile(person_id)` → score with name, location, experience, education, skills → select top-1. On profile fetch failure, use search hit as profile.
3. **Facebook path** – `search_facebook_users(q=name, limit=20, fuzzy=True)` → for each candidate `get_facebook_profile(user_id)` → score → top-1; same fallback on failure.
4. **Verify** – Run education, experience, location, skills, and internal-consistency checks; aggregate discrepancies and compute risk score (with cap when internal_count ≥ 2).
5. **Output** – Write `report.json`, `report.md`, `run.log`, `evaluation.json`; print `scores` for evaluation.

### 2.2 Tool Usage Strategy

- **Search first, then enrich:** Always search by name (and optionally location for LinkedIn in future); fetch full profile only for scoring. If the server does not accept the returned id type, the search hit is still used so the pipeline does not break.
- **Logging:** Every MCP call logs request and result type/sample in `run.log` for reproducibility.
- **Evaluation format:** The script outputs `scores = [s1, s2, s3, s4, s5]` in the same order as CV_1…CV_5, with threshold 0.5 and ground truth `[1,1,1,0,0]` for the provided evaluation logic.

---

## 3. Sample Verification Results

The following results were produced by running:

```bash
pip install -r requirements.txt
python src/main.py --cv_dir <path_to_CV_folder> --out outputs --student_id 11552445509
```

### 3.1 Evaluation Output


| Item                          | Value                      |
| ----------------------------- | -------------------------- |
| **scores**                    | [0.85, 0.8, 0.8, 0.4, 0.4] |
| **decisions** (threshold 0.5) | [1, 1, 1, 0, 0]            |
| **groundtruth**               | [1, 1, 1, 0, 0]            |
| **correct**                   | 5 / 5                      |
| **final_score**               | 1.0                        |


### 3.2 Per-CV Summary


| CV   | Parsed name  | Location  | Risk score | Rating      | Decision |
| ---- | ------------ | --------- | ---------- | ----------- | -------- |
| CV_1 | John Smith   | Singapore | 0.85       | low_risk    | 1        |
| CV_2 | Minh Pham    | Beijing   | 0.8        | low_risk    | 1        |
| CV_3 | Wei Zhang…   | Germany   | 0.8        | low_risk    | 1        |
| CV_4 | Rahul Sharma | Singapore | 0.4        | medium_risk | 0        |
| CV_5 | Rahul Sharma | Hong Kong | 0.4        | medium_risk | 0        |


In this system, **a higher score means more reliable** (decision = 1); the output variable is named `risk_score` but it is computed as 1 − penalty, so higher = lower risk. CV_1–CV_3 have only location/skills discrepancies and no internal issues, so they receive **high scores (low risk)** and decision = 1. CV_4 and CV_5 trigger the internal “fragmented timeline” rule (many experience entries with years), so their score is capped at 0.4 and they are correctly **flagged as unreliable** (decision = 0).

### 3.3 Detailed Sample (evidence from outputs)

The following is taken directly from `outputs/report.md` for **CV_4.pdf** (showing full verification result and discrepancy sources: linkedin / facebook / cv).

**CV_4.pdf**

- **Parsed name:** Rahul Sharma  
- **Location:** Singapore  
- **LinkedIn match score:** 0.2  
- **Facebook match score:** 0.225  
- **Risk score:** 0.4  
- **Rating:** medium_risk  

**Discrepancies**

- **location** (medium, source: linkedin) — CV: Singapore; Social: —
- **location** (low, source: facebook) — CV: Singapore; Social: —
- **skills** (low, source: linkedin) — CV: Skills Compliance, Litigation, Contract Review Web3, Machine Learning, Quantum Computing 1; Social: (empty)
- **internal_fragmented_timeline** (medium, source: cv) — CV: 11 experience entries; Social: multiple concurrent roles / fragmented dates
- **internal_fragmented_timeline** (medium, source: cv) — CV: possible date overlap or inconsistent timeline; Social: —

**Run log excerpt** (from `outputs/run.log`) for one CV, showing MCP match steps and verification:

```json
{"step": "linkedin_match", "chosen_id": "lc_...", "match_score": 0.2, "reasons": ["name_sim=0.00", "loc=0.0", "exp_overlap=0.50", "edu_overlap=0.50", "skill_overlap=0.00"]}
{"step": "facebook_match", "chosen_id": "lc_...", "match_score": 0.225, "reasons": ["name_sim=0.00", "loc=0.0"]}
{"step": "verify", "discrepancy_count": 5, "risk_score": 0.4}
```

---

### 3.4 Reproducibility

- **Python:** 3.10+ recommended.  
- **Environment:** No `.env` required; MCP base URL is in `src/mcp_client.py`.  
- **Input:** Place sample CVs in a folder (e.g. `CV/`); filenames `CV_1.pdf` … `CV_5.pdf` for the 5-CV evaluation order.  
- **Command:** `python src/main.py --cv_dir <path_to_CV_folder> --out outputs --student_id 11552445509`  
- **Outputs:** `outputs/report.json`, `outputs/report.md`, `outputs/run.log`, `outputs/evaluation.json`. Dependencies: `pip install -r requirements.txt` (see `requirements.txt` for versions).

---
