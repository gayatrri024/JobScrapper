"""
job_intel.py - Profile targeting, salary/shift/experience parsing, application page
verification, and transparent 100-point job relevance scoring.
"""

import re
import time
from datetime import datetime, timezone

TARGET_POSITIONS = [
    "DevOps Engineer",
    "AWS Cloud Engineer",
    "Cloud Engineer",
    "Cloud Infrastructure Engineer",
    "Infrastructure Engineer",
    "Platform Engineer",
    "Site Reliability Engineer",
    "SRE",
    "Cloud Administrator",
    "Junior DevOps Engineer",
]

DEFAULT_EXCLUDED_COMPANIES = ["Vodafone", "Accenture"]

EXTRA_EXCLUDED_TITLE_TERMS = [
    "graduate trainee",
    "management trainee",
    "campus hire",
    "campus recruit",
    "university graduate",
    "freshers",
    "fresher",
]

# Skill groups aligned to Part 1 profile (distinguishing core vs specific tools)
INTEL_SKILLS = {
    "AWS Infrastructure": {
        "terms": ("aws", "amazon web services", "cloud administration", "aws cloud"),
        "weight": 5.0,
    },
    "IAM / VPC / EC2 / Security": {
        "terms": ("iam", "vpc", "ec2", "security group", "subnet", "route53", "route 53", "networking", "cloud security"),
        "weight": 4.0,
    },
    "Terraform / OpenTofu": {
        "terms": ("terraform", "opentofu", "infrastructure as code", "iac"),
        "weight": 4.5,
    },
    "Docker": {
        "terms": ("docker", "container", "containers", "containerization", "dockerfile"),
        "weight": 3.5,
    },
    "Kubernetes / EKS": {
        "terms": ("kubernetes", "k8s", "eks", "kubectl"),
        "weight": 4.5,
    },
    "Helm / Kustomize": {
        "terms": ("helm", "kustomize", "argocd", "argo cd"),
        "weight": 2.5,
    },
    "GitHub Actions / CI/CD": {
        "terms": ("github actions", "github workflow", "ci/cd", "ci cd", "cicd", "jenkins", "gitlab ci"),
        "weight": 3.5,
    },
    "Prometheus / Grafana": {
        "terms": ("prometheus", "grafana", "alertmanager"),
        "weight": 2.5,
    },
    "CloudWatch / Monitoring": {
        "terms": ("cloudwatch", "monitoring", "observability", "datadog", "splunk", "elk", "new relic", "pagerduty"),
        "weight": 2.5,
    },
    "Troubleshooting & RCA": {
        "terms": ("troubleshooting", "root cause analysis", "rca", "incident", "debugging", "on-call", "outage"),
        "weight": 1.5,
    },
    "Infrastructure Automation": {
        "terms": ("automation", "infrastructure automation", "deployment", "ansible", "linux", "bash", "python", "shell"),
        "weight": 1.0,
    },
}

INFRA_CONTEXT_TERMS = (
    "aws", "cloud", "terraform", "opentofu", "kubernetes", "k8s", "eks", "docker",
    "devops", "sre", "site reliability", "ci/cd", "github actions", "linux",
    "prometheus", "grafana", "cloudwatch", "helm", "kustomize", "infrastructure",
    "vpc", "iam", "ec2", "deployment", "monitoring",
)

REQUIRED_HDR_RE = re.compile(
    r"(?:basic\s+qualifications|minimum\s+qualifications|required\s+(?:skills|qualifications|experience)|"
    r"what\s+you\s+bring|requirements|must\s+have|(?:^|\n)\s*required\s*:)",
    re.I,
)
PREFERRED_HDR_RE = re.compile(
    r"(?:preferred\s+(?:skills|qualifications|experience)|nice\s+to\s+have|"
    r"desired\s+(?:skills|qualifications)|bonus\s+(?:points|skills)|good\s+to\s+have|"
    r"(?:^|\n)\s*(?:preferred|desired|bonus)\s*:)",
    re.I,
)

LPA_RANGE_RE = re.compile(
    r"(?:₹|rs\.?|inr)?\s*(\d{1,3}(?:\.\d{1,2})?)\s*(?:-|–|—|to)\s*(\d{1,3}(?:\.\d{1,2})?)\s*(?:lpa|lakh(?:s)?(?:\s*per\s*annum)?)\b",
    re.I,
)
LPA_SINGLE_RE = re.compile(
    r"(?:₹|rs\.?|inr)?\s*(\d{1,3}(?:\.\d{1,2})?)\s*\+?\s*(?:lpa|lakh(?:s)?\s*(?:per\s*annum|/yr|p\.a\.?))\b",
    re.I,
)
INR_ANNUAL_RE = re.compile(
    r"(?:₹|rs\.?|inr)\s*(\d{1,2}),(\d{2}),(\d{3})\b",
    re.I,
)

NIGHT_SHIFT_RE = re.compile(
    r"\b(?:permanent\s+night\s+shift|night\s+shift|graveyard\s+shift|us\s+shift|est\s+shift|pst\s+shift)\b",
    re.I,
)
ROTATIONAL_SHIFT_RE = re.compile(
    r"\b(?:rotational\s+shift|rotating\s+shifts?|24\s*[x×/]\s*7\s+shift|24\s*[x×/]\s*7\s+rotational)\b",
    re.I,
)
DAY_SHIFT_RE = re.compile(
    r"\b(?:day\s+shift|ist\s+shift|general\s+shift|india\s+business\s+hours|mon(?:day)?\s*(?:-|to|–)\s*fri(?:day)?)\b",
    re.I,
)

CLOSED_TEXT_RE = re.compile(
    r"(?:no\s+longer\s+accepting\s+applications|this\s+job\s+(?:is\s+no\s+longer\s+available|has\s+expired)|"
    r"position\s+has\s+been\s+filled|requisition\s+(?:is\s+)?closed|job\s+posting\s+not\s+found|"
    r"the\s+page\s+you\s+requested\s+cannot\s+be\s+found)",
    re.I,
)


def _norm(s):
    return " " + re.sub(r"[^a-z0-9+#]+", " ", (s or "").lower()).strip() + " "


def _has_phrase(text, phrase):
    p = _norm(phrase)
    return p.strip() != "" and p in _norm(text)


def _has_words(text, phrase):
    tw = set(_norm(text).split())
    pw = _norm(phrase).split()
    return bool(pw) and all(any(v in tw for v in (w, w + "s", w + "es", w + "ing")) for w in pw)


def is_excluded_company(company_name, profile):
    excluded = [x.lower().strip() for x in (profile.get("exclude_companies") or DEFAULT_EXCLUDED_COMPANIES)]
    cname = (company_name or "").lower().strip()
    return any(ex and (ex == cname or ex in cname) for ex in excluded)


def is_excluded_title(title):
    return any(_has_phrase(title, term) for term in EXTRA_EXCLUDED_TITLE_TERMS)


def split_req_pref_sections(text):
    """Best-effort split of job description into required vs preferred sections."""
    if not text:
        return "", ""
    pref_m = PREFERRED_HDR_RE.search(text)
    if not pref_m:
        return text, ""
    req_part = text[:pref_m.start()]
    pref_part = text[pref_m.start():]
    # If another required header follows preferred, split back
    later_req = REQUIRED_HDR_RE.search(pref_part[20:])
    if later_req:
        cut = 20 + later_req.start()
        req_part += "\n" + pref_part[cut:]
        pref_part = pref_part[:cut]
    return req_part, pref_part


def parse_salary_lpa(text, min_lpa=12.0):
    """Extract Indian LPA salary if explicitly stated; never invent or reject unknown."""
    if not text:
        return {"salary_text": "Unknown", "salary_status": "unknown", "min_lpa": None, "max_lpa": None}
    m = LPA_RANGE_RE.search(text)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        if 1 <= lo <= hi <= 200:
            status = "meets" if hi >= min_lpa else "below"
            return {"salary_text": f"₹{lo:g}–{hi:g} LPA", "salary_status": status, "min_lpa": lo, "max_lpa": hi}
    m = LPA_SINGLE_RE.search(text)
    if m:
        val = float(m.group(1))
        if 1 <= val <= 200:
            status = "meets" if val >= min_lpa else "below"
            return {"salary_text": f"₹{val:g} LPA", "salary_status": status, "min_lpa": val, "max_lpa": val}
    m = INR_ANNUAL_RE.search(text)
    if m:
        rupees = int(m.group(1) + m.group(2) + m.group(3))
        lpa = round(rupees / 100000.0, 2)
        if 1 <= lpa <= 200:
            status = "meets" if lpa >= min_lpa else "below"
            return {"salary_text": f"₹{lpa:g} LPA", "salary_status": status, "min_lpa": lpa, "max_lpa": lpa}
    return {"salary_text": "Unknown", "salary_status": "unknown", "min_lpa": None, "max_lpa": None}


def parse_shift_preference(text):
    """Detect day/Mon-Fri vs permanent night/rotational shifts; mark unavailable as 'Not verified'."""
    if not text:
        return {"shift_text": "Not verified", "shift_status": "unverified", "shift_flagged": False}
    has_night = bool(NIGHT_SHIFT_RE.search(text))
    has_rot = bool(ROTATIONAL_SHIFT_RE.search(text))
    has_day = bool(DAY_SHIFT_RE.search(text))
    if has_night or has_rot:
        kind = "Permanent night shift" if has_night else "Rotational / 24x7 shift"
        if has_night and has_rot:
            kind = "Night / rotational shift"
        return {"shift_text": f"{kind} (Flagged)", "shift_status": "avoid", "shift_flagged": True}
    if has_day:
        return {"shift_text": "Day shift / Mon-Fri", "shift_status": "preferred", "shift_flagged": False}
    return {"shift_text": "Not verified", "shift_status": "unverified", "shift_flagged": False}


def evaluate_job(job, profile, has_description=True):
    """Compute transparent 100-point score with required vs preferred skills and clear reasoning."""
    title = job.get("title") or ""
    text = job.get("text_full") or job.get("text") or ""
    req_text, pref_text = split_req_pref_sections(text)
    req_hay = f"{title}\n{req_text}"
    pref_hay = pref_text

    # 1. Technical Skill Match (35 points)
    req_matched, pref_matched, missing = [], [], []
    skill_pts = 0.0
    max_weight = sum(cfg["weight"] for cfg in INTEL_SKILLS.values())
    for label, cfg in INTEL_SKILLS.items():
        terms = cfg["terms"]
        in_req = any(_has_phrase(req_hay, t) for t in terms)
        in_pref = any(_has_phrase(pref_hay, t) for t in terms)
        if in_req:
            req_matched.append(label)
            skill_pts += cfg["weight"]
        elif in_pref:
            pref_matched.append(label)
            skill_pts += cfg["weight"] * 0.65
        else:
            missing.append(label)
    tech_score = round(35.0 * min(skill_pts, max_weight) / max_weight)

    # 2. Experience Compatibility (20 points)
    min_y = job.get("min_years")
    exp_status = job.get("exp_status") or "missing"
    exp_flagged = False
    if min_y is not None and min_y > 3:
        exp_score = 0
        exp_flagged = True
        exp_reason = f"Requires {min_y}+ years (>3 yrs target)"
    elif min_y is not None and 1 <= min_y <= 3:
        exp_score = 20 if exp_status == "clear" else 14
        exp_flagged = (exp_status != "clear")
        exp_reason = f"Matches 1-3 yrs ({job.get('exp_text')})"
    elif min_y == 0:
        exp_score = 16 if exp_status == "clear" else 12
        exp_flagged = (exp_status != "clear")
        exp_reason = f"Entry/0-3 yrs ({job.get('exp_text')})"
    else:
        exp_score = 10
        exp_flagged = True
        exp_reason = f"Experience {job.get('exp_text') or 'not specified'} (manual review)"

    # 3. Location Compatibility (15 points)
    bucket = job.get("bucket") or "primary"
    if bucket == "primary":
        loc_score = 15
        loc_reason = "Pune / Maharashtra match"
    elif bucket == "india_remote":
        loc_score = 12
        loc_reason = "India-wide remote match"
    else:
        loc_score = 0
        loc_reason = "Location outside Pune / India-Remote"

    # 4. Role Relevance (15 points) - do not award full points merely for title keyword
    roles = profile.get("roles") or TARGET_POSITIONS
    exact_title = any(_has_phrase(title, r) for r in roles)
    words_title = any(_has_words(title, r) for r in roles)
    infra_hits = sum(1 for t in INFRA_CONTEXT_TERMS if _has_phrase(text, t))
    if not has_description:
        role_score = 6 if (exact_title or words_title) else 0
        role_reason = "Title matched, but description unavailable to verify actual role duties"
    elif exact_title and infra_hits >= 3:
        role_score = 15
        role_reason = f"Role title + {infra_hits} cloud/infra duties verified in description"
    elif (exact_title or words_title) and infra_hits >= 1:
        role_score = 10
        role_reason = f"Role matched with {infra_hits} cloud/infra indicator(s) in description"
    elif exact_title or words_title:
        role_score = 4
        role_reason = "Title matches, but description lacks cloud/DevOps/infra duties"
    else:
        role_score = 0
        role_reason = "Role outside target DevOps/Cloud/SRE positions"

    # 5. Compensation Compatibility (10 points) - never reject unknown
    min_lpa = float(profile.get("min_salary_lpa") or 12.0)
    sal = parse_salary_lpa(f"{title}\n{text}", min_lpa=min_lpa)
    if sal["salary_status"] == "meets":
        sal_score = 10
        sal_reason = f"{sal['salary_text']} meets >= ₹{min_lpa:g} LPA"
    elif sal["salary_status"] == "below":
        sal_score = 2
        sal_reason = f"{sal['salary_text']} below ₹{min_lpa:g} LPA target"
    else:
        sal_score = 6
        sal_reason = "Salary unknown (not penalized)"

    # 6. Work Schedule Compatibility (5 points) - never reject unknown
    sh = parse_shift_preference(f"{title}\n{text}")
    if sh["shift_status"] == "preferred":
        shift_score = 5
        shift_reason = sh["shift_text"]
    elif sh["shift_status"] == "avoid":
        shift_score = 0
        shift_reason = sh["shift_text"]
    else:
        shift_score = 3
        shift_reason = "Shift not verified (not penalized)"

    total = max(0, min(100, tech_score + exp_score + loc_score + role_score + sal_score + shift_score))
    if total >= 85:
        category = "Excellent match"
    elif total >= 70:
        category = "Strong match"
    elif total >= 55:
        category = "Review manually"
    else:
        category = "Low priority"

    breakdown = {
        "skills": tech_score,
        "experience": exp_score,
        "location": loc_score,
        "role": role_score,
        "salary": sal_score,
        "shift": shift_score,
    }
    explanation = (
        f"{category} ({total}/100): Skills {tech_score}/35, Exp {exp_score}/20 ({exp_reason}), "
        f"Loc {loc_score}/15 ({loc_reason}), Role {role_score}/15 ({role_reason}), "
        f"Salary {sal_score}/10 ({sal_reason}), Shift {shift_score}/5 ({shift_reason})."
    )

    return {
        "score": total,
        "match_category": category,
        "score_breakdown": breakdown,
        "match_explanation": explanation,
        "required_skills_found": req_matched,
        "preferred_skills_found": pref_matched,
        "matched_skills": req_matched + [f"{s} (preferred)" for s in pref_matched],
        "missing_skills": missing,
        "salary_text": sal["salary_text"],
        "salary_status": sal["salary_status"],
        "shift_text": sh["shift_text"],
        "shift_status": sh["shift_status"],
        "shift_flagged": sh["shift_flagged"],
        "exp_flagged": exp_flagged,
        "score_basis": "title + description" if has_description else "title only",
    }


def verify_application_page(src, job, http_fn, detail_fn=None):
    """
    Verify original application URL / ATS record before recommending a vacancy.
    Returns (active_status, verification_status, verified_at_iso, extra_text, extra_locs).
    Never guesses active if verification fails.
    """
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    ats = src.get("ats")
    url = job.get("url") or ""

    # 1. If ATS has a direct JSON detail endpoint, verify it first (Workday, Greenhouse, SmartRecruiters)
    if detail_fn is not None:
        try:
            text, locs = detail_fn(src, job)
            if CLOSED_TEXT_RE.search(text or ""):
                return "Closed / Expired", "Closed / Expired", now_iso, text, locs
            return "Active", "Verified", now_iso, text, locs
        except Exception as e:
            msg = str(e)
            if "HTTP 404" in msg or "HTTP 410" in msg:
                return "Closed / Expired", "Closed / Expired", now_iso, "", ""
            return "Verification required", f"Verification required ({msg})", now_iso, "", ""

    # 2. Otherwise verify the original application URL directly (Amazon, Oracle, Lever, Ashby, Google)
    if not url:
        return "Verification required", "Verification required (no URL)", now_iso, "", ""
    try:
        body = http_fn(url, method="GET", want="text")
        if CLOSED_TEXT_RE.search(body or ""):
            return "Closed / Expired", "Closed / Expired", now_iso, "", ""
        return "Active", "Verified", now_iso, "", ""
    except Exception as e:
        msg = str(e)
        if "HTTP 404" in msg or "HTTP 410" in msg:
            return "Closed / Expired", "Closed / Expired", now_iso, "", ""
        return "Verification required", f"Verification required ({msg})", now_iso, "", ""
