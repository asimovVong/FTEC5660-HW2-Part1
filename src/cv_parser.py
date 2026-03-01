# -*- coding: utf-8 -*-
"""
CV parser: extract structured fields from CV text (or PDF).
Output schema matches homework guide for downstream matcher/verifier.
"""
import re
import logging
from pathlib import Path
from typing import Any, Optional
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class EducationEntry:
    school: str
    degree: str
    field: str = ""
    start: str = ""
    end: str = ""


@dataclass
class ExperienceEntry:
    company: str
    title: str
    start: str = ""
    end: str = ""
    desc: str = ""


@dataclass
class ParsedCV:
    name: str = ""
    location: str = ""
    education: list = field(default_factory=list)  # list of EducationEntry
    experience: list = field(default_factory=list)  # list of ExperienceEntry
    skills: list = field(default_factory=list)     # list of str
    raw_text: str = ""

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "location": self.location,
            "education": [
                {"school": e.school, "degree": e.degree, "field": e.field, "start": e.start, "end": e.end}
                for e in self.education
            ],
            "experience": [
                {"company": e.company, "title": e.title, "start": e.start, "end": e.end, "desc": e.desc}
                for e in self.experience
            ],
            "skills": list(self.skills),
        }


def _extract_text_from_pdf(pdf_path: str) -> str:
    """Extract text from PDF using pypdf."""
    from pypdf import PdfReader
    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(pdf_path)
    reader = PdfReader(str(path))
    parts = []
    for page in reader.pages:
        t = page.extract_text()
        if t:
            parts.append(t)
    return "\n".join(parts)


def _normalize_whitespace(s: str) -> str:
    return " ".join(s.split()).strip() if s else ""


def parse_cv_text(text: str) -> ParsedCV:
    """
    Parse CV plain text into structured fields (regex + heuristics).
    Reproducible, no LLM required.
    """
    text = text or ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    full = " ".join(lines)
    cv = ParsedCV(raw_text=text)

    # Name: first line, only the name part (stop at "Design", "Professional", "Engineer", or "|")
    for i, ln in enumerate(lines[:5]):
        if 2 <= len(ln) <= 60 and re.match(r"^[A-Za-z\s\-\.\'\,]+$", ln) and not re.search(r"\d{4}", ln):
            cv.name = _normalize_whitespace(ln)
            break
    if not cv.name and lines:
        first = lines[0][:80]
        for stop in (" Design ", " Professional ", " Engineer ", " | ", "  "):
            if stop in first:
                first = first.split(stop)[0]
        cv.name = _normalize_whitespace(first)
    # Keep name to likely "First Last" only (avoid merging with city)
    if cv.name and len(cv.name) > 40:
        cv.name = _normalize_whitespace(cv.name.split("|")[0].split(",")[0]) or cv.name

    # Location: short city/country only (avoid passing full headline)
    location_patterns = [
        r"(?:Location|Address|Based in|From)\s*[:\-]?\s*([A-Za-z\s,\-]{2,60}(?:Hong Kong|Singapore|Japan|USA|UK|Philippines|China|Germany|Kowloon)[A-Za-z\s,\-]*)",
        r"\b(Hong Kong|Singapore|Japan|USA|UK|Philippines|China|Germany|Munich|Beijing|Kowloon)(?:\s*[\/\|]\s*([A-Za-z\s]+))?",
    ]
    for pat in location_patterns:
        m = re.search(pat, text, re.IGNORECASE | re.MULTILINE)
        if m:
            loc = _normalize_whitespace(m.group(1))
            if 2 <= len(loc) <= 80 and loc != cv.name:
                cv.location = loc
                break
    if not cv.location and re.search(r"(?:Hong Kong|Singapore|Japan|Beijing|Munich)", text, re.I):
        m = re.search(r"([A-Za-z]+(?:,\s*[A-Za-z]+)?\s*(?:\|\s*)?(?:Hong Kong|Singapore|Japan|Beijing|Munich)[^\n]{0,30})", text)
        if m:
            cv.location = _normalize_whitespace(m.group(1))[:80]

    # Education: look for section header then degree/school/year
    edu_section = _extract_section(text, ["Education", "Academic", "Qualifications"])
    if edu_section:
        # Degree patterns: BSc, MSc, MBA, PhD, Bachelor, Master, etc.
        degree_pat = r"(?:(BSc|MSc|MBA|PhD|Bachelor|Master|B\.?A\.?|M\.?A\.?|B\.?S\.?|M\.?S\.?|LLB|JD)[^\n]*?(?:in|,)\s*([^\n,]+(?:University|Institute|School|College)[^\n]*))"
        for m in re.finditer(degree_pat, edu_section, re.IGNORECASE):
            degree = _normalize_whitespace(m.group(1))
            school = _normalize_whitespace(m.group(2))
            if school and school not in [e.school for e in cv.education]:
                years = re.findall(r"\b(19|20)\d{2}\b", m.group(0))
                start = years[0] if years else ""
                end = years[-1] if years else ""
                cv.education.append(EducationEntry(school=school, degree=degree, start=start, end=end))
        # Fallback: lines that contain "University" or "College"
        if not cv.education:
            for m in re.finditer(r"([^\n]*(?:University|Institute|College|School)[^\n]{0,80})", edu_section):
                line = _normalize_whitespace(m.group(1))
                if line and len(line) > 5:
                    deg = "Degree"
                    if re.search(r"\b(?:BSc|MSc|PhD|MBA|Bachelor|Master)\b", line, re.I):
                        deg = re.search(r"\b(BSc|MSc|PhD|MBA|Bachelor|Master)\b", line, re.I).group(1)
                    cv.education.append(EducationEntry(school=line, degree=deg))

    # Experience: section then company/title/dates
    exp_section = _extract_section(text, ["Experience", "Work", "Employment", "Career"])
    if exp_section:
        # Pattern: title at company, dates
        block_pat = r"([^\n]+?)\s*[-–—]\s*([^\n]+?)(?:\s*[\(\[]?(20\d{2}|19\d{2})\s*[-–—]\s*(?:Present|20\d{2}|19\d{2})?[\)\]]?)?"
        for m in re.finditer(block_pat, exp_section):
            g1, g2 = _normalize_whitespace(m.group(1)), _normalize_whitespace(m.group(2))
            if len(g1) < 100 and len(g2) < 100:
                # Often "Title at Company" or "Company - Title"
                if " at " in g1:
                    title, company = g1.split(" at ", 1)
                    title, company = title.strip(), company.strip()
                elif " at " in g2:
                    title, company = g2.split(" at ", 1)
                    company, title = g1, title.strip()
                else:
                    title, company = g1, g2
                years = re.findall(r"\b(19|20)\d{2}\b", m.group(0))
                start = years[0] if years else ""
                end = years[-1] if years else ""
                if company or title:
                    cv.experience.append(ExperienceEntry(company=company or "—", title=title or "—", start=start, end=end))
        if not cv.experience:
            for line in exp_section.split("\n"):
                line = _normalize_whitespace(line)
                if re.search(r"(?:Engineer|Manager|Consultant|Analyst|Developer)", line, re.I) and len(line) < 150:
                    cv.experience.append(ExperienceEntry(company="", title=line, desc=""))

    # Skills: section or bullet list
    skill_section = _extract_section(text, ["Skills", "Technical", "Expertise"])
    if skill_section:
        # Comma or bullet separated
        for part in re.split(r"[,•\-\*\|]", skill_section):
            s = _normalize_whitespace(part)
            if 2 <= len(s) <= 60 and s not in cv.skills:
                cv.skills.append(s)
    # Also grab obvious tech terms from full text
    tech = re.findall(r"\b(Python|Java|JavaScript|R|SQL|C\+\+|Machine Learning|TensorFlow|PyTorch|AWS|Excel|Tableau)\b", text, re.I)
    for t in tech:
        if t not in cv.skills:
            cv.skills.append(t)

    return cv


def _extract_section(text: str, headers: list) -> str:
    """Return text after first matching section header until next major section."""
    text_lower = text.lower()
    start = -1
    for h in headers:
        idx = text_lower.find(h.lower())
        if idx != -1 and (start == -1 or idx < start):
            start = idx
    if start == -1:
        return ""
    # End at next common section or 2000 chars
    end_markers = ["\n\neducation", "\n\n experience", "\n\nskills", "\n\nreferences", "\n\ncontact", "\n\nsummary", "\n\nobjective"]
    rest = text[start:start + 2500]
    end = len(rest)
    for m in end_markers:
        i = rest.lower().find(m)
        if i != -1 and i < end:
            end = i
    return rest[:end]


def load_cv(path: str) -> ParsedCV:
    """Load CV from file (PDF or .txt). Returns ParsedCV."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(str(path))
    if path.suffix.lower() == ".pdf":
        text = _extract_text_from_pdf(str(path))
    else:
        text = path.read_text(encoding="utf-8", errors="replace")
    return parse_cv_text(text)
