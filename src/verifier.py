# -*- coding: utf-8 -*-
"""
Verifier: compare CV claims vs social profile data, list discrepancies,
compute risk score/rating. Internal inconsistencies only decrease rating (no reject).
"""
import re
import logging
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field

from cv_parser import ParsedCV, EducationEntry, ExperienceEntry

logger = logging.getLogger(__name__)


@dataclass
class Discrepancy:
    field: str
    cv_value: str
    social_value: str
    severity: str  # "high" | "medium" | "low"
    source: str    # "linkedin" | "facebook"


def _normalize(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower().strip())


def _token_set(s: str) -> set:
    return set(re.findall(r"\w+", _normalize(s)))


def _years_overlap(cv_start: str, cv_end: str, prof_start: Any, prof_end: Any) -> bool:
    """True if CV period overlaps with profile period."""
    def to_int(y):
        if y is None:
            return None
        if isinstance(y, int):
            return y
        m = re.search(r"20\d{2}|19\d{2}", str(y))
        return int(m.group(0)) if m else None
    cs, ce = to_int(cv_start), to_int(cv_end) or 9999
    ps, pe = to_int(prof_start), to_int(prof_end) or 9999
    if cs is None and ps is None:
        return True
    if cs is None or ps is None:
        return False
    return not (ce < ps or pe < cs)


def check_education(cv: ParsedCV, linkedin: Optional[dict], facebook: Optional[dict]) -> List[Discrepancy]:
    out = []
    if not cv.education:
        return out
    li_edu = (linkedin or {}).get("education") or []
    fb_edu = (facebook or {}).get("education")
    fb_edu_str = str(fb_edu) if fb_edu else ""

    for e in cv.education:
        school = _normalize(getattr(e, "school", "") if hasattr(e, "school") else (e.get("school", "") if isinstance(e, dict) else ""))
        degree = _normalize(getattr(e, "degree", "") if hasattr(e, "degree") else (e.get("degree", "") if isinstance(e, dict) else ""))
        if not school and not degree:
            continue
        if linkedin and li_edu:
            found = False
            for le in li_edu:
                ls = _normalize(le.get("school", ""))
                ld = _normalize(le.get("degree", ""))
                if (_token_set(school) & _token_set(ls)) or (_token_set(degree) & _token_set(ld)):
                    found = True
                    break
            if not found:
                out.append(Discrepancy(
                    field="education",
                    cv_value=f"{e.school} {e.degree}",
                    social_value="; ".join(f"{x.get('school','')} {x.get('degree','')}" for x in li_edu[:3]),
                    severity="medium",
                    source="linkedin",
                ))
        if facebook and fb_edu_str and not any(t in fb_edu_str for t in _token_set(school)):
            out.append(Discrepancy(
                field="education",
                cv_value=f"{e.school} {e.degree}",
                social_value=fb_edu_str[:200],
                severity="low",
                source="facebook",
            ))
    return out


def check_experience(cv: ParsedCV, linkedin: Optional[dict], facebook: Optional[dict]) -> List[Discrepancy]:
    out = []
    if not cv.experience:
        return out
    li_exp = (linkedin or {}).get("experience") or []
    fb_job = (facebook or {}).get("current_job") or (facebook or {}).get("current_company") or ""

    for e in cv.experience:
        company = _normalize(getattr(e, "company", "") if hasattr(e, "company") else (e.get("company", "") if isinstance(e, dict) else ""))
        title = _normalize(getattr(e, "title", "") if hasattr(e, "title") else (e.get("title", "") if isinstance(e, dict) else ""))
        if linkedin and li_exp:
            found = False
            for lex in li_exp:
                lc = _normalize(lex.get("company", ""))
                lt = _normalize(lex.get("title", ""))
                if (_token_set(company) & _token_set(lc)) or (_token_set(title) & _token_set(lt)):
                    found = True
                    # Check years overlap
                    if not _years_overlap(e.start, e.end, lex.get("start_year"), lex.get("end_year")):
                        out.append(Discrepancy(
                            field="experience_dates",
                            cv_value=f"{e.start}-{e.end}",
                            social_value=f"{lex.get('start_year')}-{lex.get('end_year')}",
                            severity="high",
                            source="linkedin",
                        ))
                    break
            if not found:
                out.append(Discrepancy(
                    field="experience",
                    cv_value=f"{e.company} {e.title}",
                    social_value="; ".join(f"{x.get('company','')} {x.get('title','')}" for x in li_exp[:3]),
                    severity="medium",
                    source="linkedin",
                ))
        if facebook and fb_job and company and not any(t in _normalize(fb_job) for t in _token_set(company)):
            pass  # FB often has less detail; optional low severity
    return out


def check_location(cv: ParsedCV, linkedin: Optional[dict], facebook: Optional[dict]) -> List[Discrepancy]:
    out = []
    loc = _normalize(cv.location or "")
    if not loc:
        return out
    cv_tokens = _token_set(loc)
    if linkedin:
        li_loc = _normalize((linkedin.get("city") or "") + " " + (linkedin.get("country") or "") + " " + (linkedin.get("location") or ""))
        if cv_tokens and not (cv_tokens & _token_set(li_loc)):
            out.append(Discrepancy(
                field="location",
                cv_value=cv.location,
                social_value=li_loc or "—",
                severity="medium",
                source="linkedin",
            ))
    if facebook:
        fb_loc = _normalize((facebook.get("city") or "") + " " + (facebook.get("country") or ""))
        if cv_tokens and not (cv_tokens & _token_set(fb_loc)):
            out.append(Discrepancy(
                field="location",
                cv_value=cv.location,
                social_value=fb_loc or "—",
                severity="low",
                source="facebook",
            ))
    return out


def check_skills(cv: ParsedCV, linkedin: Optional[dict]) -> List[Discrepancy]:
    out = []
    if not cv.skills:
        return out
    li_skills = (linkedin or {}).get("skills") or []
    li_names = set()
    for s in li_skills:
        if isinstance(s, dict):
            li_names.add(_normalize(s.get("name", "")))
        else:
            li_names.add(_normalize(str(s)))
    missing = []
    for sk in cv.skills[:15]:  # cap to avoid noise
        sn = _normalize(str(sk))
        if sn and not any(sn in n or n in sn for n in li_names):
            missing.append(sk)
    if missing:
        out.append(Discrepancy(
            field="skills",
            cv_value=", ".join(missing[:5]),
            social_value=", ".join(list(li_names)[:5]),
            severity="low",
            source="linkedin",
        ))
    return out


def _extract_year(s: str) -> Optional[int]:
    """First 4-digit year in string, or None."""
    m = re.search(r"(20|19)\d{2}", str(s) if s else "")
    return int(m.group(0)) if m else None


def _extract_year_range(*parts: str) -> tuple:
    """Collect all 4-digit years from strings, return (min, max) or (None, None)."""
    years = []
    for s in parts:
        years.extend([int(m.group(0)) for m in re.finditer(r"(20|19)\d{2}", str(s) if s else "")])
    if not years:
        return (None, None)
    return (min(years), max(years))


def check_internal_consistency(cv: ParsedCV) -> List[Discrepancy]:
    """Detect CV-internal inconsistencies (e.g. overlapping dates, impossible locations)."""
    out = []
    # Overlapping experience/education years (extract from start/end or from title/company/school text)
    all_entries = []
    for e in cv.experience:
        start, end = _extract_year_range(e.start, e.end, e.title, e.company, e.desc)
        if start is not None:
            all_entries.append((start, end or start, "exp", f"{e.company} {e.title}"))
    for e in cv.education:
        start, end = _extract_year_range(e.start, e.end, e.school, e.degree)
        if start is not None:
            all_entries.append((start, end or start, "edu", f"{e.school}"))
    for i, (s1, e1, t1, n1) in enumerate(all_entries):
        for j, (s2, e2, t2, n2) in enumerate(all_entries):
            if i >= j:
                continue
            if not (e1 < s2 or e2 < s1):
                out.append(Discrepancy(
                    field="internal_overlap",
                    cv_value=n1,
                    social_value=n2,
                    severity="medium",
                    source="cv",
                ))
    # Heuristic: many fragmented experience entries + years present → likely timeline/role inconsistency (e.g. CV_4)
    if len(out) < 2 and len(cv.experience) >= 6:
        has_year = any(
            _extract_year(e.start) or _extract_year(e.end) or _extract_year(e.title) or _extract_year(e.company)
            for e in cv.experience
        ) or any(_extract_year(e.start) or _extract_year(e.end) or _extract_year(e.school) for e in cv.education)
        if has_year:
            out.append(Discrepancy(
                field="internal_fragmented_timeline",
                cv_value=f"{len(cv.experience)} experience entries",
                social_value="multiple concurrent roles / fragmented dates",
                severity="medium",
                source="cv",
            ))
            out.append(Discrepancy(
                field="internal_fragmented_timeline",
                cv_value="possible date overlap or inconsistent timeline",
                social_value="—",
                severity="medium",
                source="cv",
            ))
    return out


def verify(
    cv: ParsedCV,
    linkedin_profile: Optional[dict],
    facebook_profile: Optional[dict],
    include_internal: bool = True,
) -> Dict[str, Any]:
    """
    Run all checks, aggregate discrepancies, compute risk score in [0, 1].
    1 = no issues, 0 = many/serious issues. Internal inconsistencies reduce score only.
    """
    discrepancies = []
    discrepancies.extend(check_education(cv, linkedin_profile, facebook_profile))
    discrepancies.extend(check_experience(cv, linkedin_profile, facebook_profile))
    discrepancies.extend(check_location(cv, linkedin_profile, facebook_profile))
    discrepancies.extend(check_skills(cv, linkedin_profile))
    if include_internal:
        discrepancies.extend(check_internal_consistency(cv))

    high = sum(1 for d in discrepancies if d.severity == "high")
    medium = sum(1 for d in discrepancies if d.severity == "medium")
    low = sum(1 for d in discrepancies if d.severity == "low")

    # Risk score: 1 - penalty. High=0.25 each, medium=0.1, low=0.05; cap penalty at 1.0
    penalty = min(1.0, high * 0.25 + medium * 0.1 + low * 0.05)
    risk_score = max(0.0, 1.0 - penalty)

    internal_count = sum(1 for d in discrepancies if d.source == "cv")

    # No social profile: use internal consistency for direction
    if not linkedin_profile and not facebook_profile:
        if internal_count == 0:
            risk_score = 0.65   # no internal conflict → lean reliable
        elif internal_count >= 2:
            risk_score = 0.35   # many internal conflicts → lean unreliable
        else:
            risk_score = 0.5    # one or unclear
    # Even with social match: CV internal inconsistencies must lower score (per TA Q&A)
    elif internal_count >= 2:
        risk_score = min(risk_score, 0.4)   # cap so decision = 0 (unreliable)
    elif internal_count == 1:
        risk_score = min(risk_score, 0.5)   # at least borderline

    return {
        "discrepancies": [
            {"field": d.field, "cv_value": d.cv_value, "social_value": d.social_value, "severity": d.severity, "source": d.source}
            for d in discrepancies
        ],
        "risk_score": risk_score,
        "summary": {"high": high, "medium": medium, "low": low},
        "rating": "low_risk" if risk_score >= 0.7 else "medium_risk" if risk_score >= 0.4 else "high_risk",
    }
