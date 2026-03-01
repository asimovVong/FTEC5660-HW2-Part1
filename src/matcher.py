# -*- coding: utf-8 -*-
"""
Candidate matcher: search LinkedIn/Facebook, score candidates, select top-1.
Never reject for no exact match; always pick the most similar profile.
"""
import re
import logging
from typing import List, Tuple, Any, Optional

from cv_parser import ParsedCV
import mcp_client

logger = logging.getLogger(__name__)

# Weights for scoring (sum to 1.0)
W_NAME = 0.35
W_LOC = 0.20
W_EXP = 0.25
W_EDU = 0.15
W_SKILL = 0.05


def _normalize(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower().strip())


def _token_set(s: str) -> set:
    return set(re.findall(r"\w+", _normalize(s)))


def _name_similarity(cv_name: str, profile_name: str) -> float:
    """Jaccard-like name similarity; allow fuzzy (e.g. display vs legal name)."""
    if not cv_name or not profile_name:
        return 0.0
    a = _token_set(cv_name)
    b = _token_set(profile_name)
    if not a:
        return 0.0
    inter = len(a & b)
    return inter / len(a) if a else 0.0


def _location_match(cv_location: str, profile_location: str) -> float:
    """0 or 1 if any location token overlaps (city/country)."""
    if not cv_location or not profile_location:
        return 0.0
    a = _token_set(cv_location)
    b = _token_set(profile_location)
    return 1.0 if (a & b) else 0.0


def _overlap_ratio(cv_items: list, profile_items: list, get_text: callable) -> float:
    """Ratio of CV items that have some overlap with profile items."""
    if not cv_items:
        return 1.0
    cv_texts = set()
    for x in cv_items:
        t = get_text(x)
        if isinstance(t, str):
            cv_texts.add(_normalize(t))
        else:
            cv_texts.add(_normalize(str(t)))
    profile_text = _normalize(" ".join(get_text(x) for x in profile_items))
    hit = 0
    for c in cv_texts:
        tokens = _token_set(c)
        if tokens and any(t in profile_text for t in tokens):
            hit += 1
    return hit / len(cv_texts) if cv_texts else 1.0


async def _search_linkedin(cv: ParsedCV, limit: int = 50) -> list:
    """Search LinkedIn by name only (no location filter) to maximize recall; rerank uses location/edu/exp."""
    name = cv.name or "Unknown"
    try:
        candidates = await mcp_client.search_linkedin_people(
            q=name,
            location=None,  # do not filter by location; score/rerank later
            limit=limit,
            fuzzy=True,
        )
    except Exception as e:
        logger.warning("LinkedIn search failed: %s", e)
        return []
    return candidates if isinstance(candidates, list) else []


async def _search_facebook(cv: ParsedCV, limit: int = 20) -> list:
    """Search Facebook by name."""
    name = cv.name or "Unknown"
    try:
        candidates = await mcp_client.search_facebook_users(q=name, limit=limit, fuzzy=True)
    except Exception as e:
        logger.warning("Facebook search failed: %s", e)
        return []
    return candidates if isinstance(candidates, list) else []


def _score_linkedin_candidate(cv: ParsedCV, c: dict) -> Tuple[float, list]:
    """Score one LinkedIn candidate; return (score, reason list)."""
    reasons = []
    name_score = _name_similarity(cv.name, c.get("name") or "")
    reasons.append(f"name_sim={name_score:.2f}")
    loc_score = _location_match(cv.location, c.get("location") or "")
    reasons.append(f"loc={loc_score:.1f}")

    exp_overlap = 0.0
    if cv.experience and isinstance(c.get("experience"), list):
        exp_overlap = _overlap_ratio(
            cv.experience,
            c["experience"],
            lambda x: getattr(x, "company", x.get("company", "")) + " " + getattr(x, "title", x.get("title", "")),
        )
    elif cv.experience:
        exp_overlap = 0.5  # profile has no experience list
    reasons.append(f"exp_overlap={exp_overlap:.2f}")

    edu_overlap = 0.0
    if cv.education and isinstance(c.get("education"), list):
        edu_overlap = _overlap_ratio(
            cv.education,
            c["education"],
            lambda x: getattr(x, "school", x.get("school", "")) + " " + getattr(x, "degree", x.get("degree", "")),
        )
    elif cv.education:
        edu_overlap = 0.5
    reasons.append(f"edu_overlap={edu_overlap:.2f}")

    skill_overlap = 0.0
    if cv.skills and isinstance(c.get("skills"), list):
        profile_skill_str = " ".join(
            s.get("name", s) if isinstance(s, dict) else str(s) for s in c["skills"]
        )
        skill_overlap = _overlap_ratio(
            [{"s": s} for s in cv.skills],
            [{"s": profile_skill_str}],
            lambda x: x.get("s", ""),
        )
    reasons.append(f"skill_overlap={skill_overlap:.2f}")

    score = (
        W_NAME * name_score
        + W_LOC * loc_score
        + W_EXP * exp_overlap
        + W_EDU * edu_overlap
        + W_SKILL * skill_overlap
    )
    return score, reasons


def _score_facebook_candidate(cv: ParsedCV, c: dict) -> Tuple[float, list]:
    """Score one Facebook candidate (less structure than LinkedIn)."""
    reasons = []
    name_score = _name_similarity(cv.name, c.get("display_name") or c.get("original_name") or "")
    reasons.append(f"name_sim={name_score:.2f}")
    loc_score = _location_match(cv.location, (c.get("city") or "") + " " + (c.get("country") or ""))
    reasons.append(f"loc={loc_score:.1f}")
    # No experience/education in search result; use 0.5 as neutral
    score = W_NAME * name_score + W_LOC * loc_score + (W_EXP + W_EDU + W_SKILL) * 0.5
    return score, reasons


async def match_linkedin(cv: ParsedCV, limit: int = 50) -> Tuple[Optional[dict], Optional[dict], float, list]:
    """
    Search LinkedIn, fetch profiles for candidates, score them, return top-1 profile and full profile dict.
    Returns: (search_hit, full_profile, score, reason_list).
    Never returns None for profile: picks best candidate even if low score.
    """
    candidates = await _search_linkedin(cv, limit=limit)
    if not candidates:
        logger.warning("No LinkedIn candidates for %s; cannot reject (pick none)", cv.name)
        return None, None, 0.0, ["no_candidates"]

    scored = []
    for c in candidates:
        pid = c.get("id")
        if pid is None:
            continue
        # Pass id as-is (int or str); do not skip non-integer IDs
        try:
            full = await mcp_client.get_linkedin_profile(pid)
        except Exception as e:
            logger.warning("get_linkedin_profile(%s) failed: %s, using search hit", pid, e)
            full = c
        score, reasons = _score_linkedin_candidate(cv, full)
        scored.append((score, c, full, reasons))

    if not scored:
        return None, None, 0.0, ["no_valid_candidates"]

    scored.sort(key=lambda x: -x[0])
    best = scored[0]
    return best[1], best[2], best[0], best[3]


async def match_facebook(cv: ParsedCV, limit: int = 20) -> Tuple[Optional[dict], Optional[dict], float, list]:
    """Same as match_linkedin but for Facebook. Always pick top-1. Pass user_id as-is (int or str)."""
    candidates = await _search_facebook(cv, limit=limit)
    if not candidates:
        return None, None, 0.0, ["no_candidates"]

    scored = []
    for c in candidates:
        uid = c.get("id")
        if uid is None:
            continue
        # Pass id as-is; do not skip non-integer IDs (e.g. lc_xxx)
        try:
            full = await mcp_client.get_facebook_profile(uid)
        except Exception as e:
            logger.warning("get_facebook_profile(%s) failed: %s, using search hit", uid, e)
            full = c
        score, reasons = _score_facebook_candidate(cv, full)
        scored.append((score, c, full, reasons))

    if not scored:
        return None, None, 0.0, ["no_valid_candidates"]

    scored.sort(key=lambda x: -x[0])
    best = scored[0]
    return best[1], best[2], best[0], best[3]
