#!/usr/bin/env python3
"""
Job Alert: see the jobs a company posted today that fit you, with the apply
link and LinkedIn searches for people there who could refer you.

Run it with no arguments. The first time, it asks a few questions (about a
minute). After that it shows today's jobs and opens them in your browser.

    Mac / Linux:  python3 job_alert.py
    Windows:      python job_alert.py

Other commands
    search <company> [<company> ...]   one-off search, e.g.  search Akamai --exp fresher
    today [--days N]                   jobs posted in the last N days at your companies
    add <company> [...]                start watching more companies
    add <company> --url <job link>     watch a company that isn't built in
    find <company>                     look a company up (changes nothing)
    remove <company> [...]             stop watching a company
    companies                          list the companies you watch
    setup                              answer the setup questions again
    setup --role 1 --exp fresher --loc india --college "..." --companies "Google, Amazon" --background yes
                                       the same, in one line
    install                            check every 30 min in the background and alert you
    uninstall                          stop the background checks
    run                                check once and alert about new jobs
    watch                              keep checking in this window (instead of install)
    test-notify                        send a test alert

Company names with spaces: use quotes or commas, e.g.  search "Goldman Sachs", Stripe
Needs Python 3.8+ and nothing else.
"""

import argparse
import difflib
import html
import json
import os
import pathlib
import platform
import random
import re
import shutil
import ssl
import string
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import job_intel
import referral_engine
import dashboard_ui

# Optional, for whoever hands this script out: put a link to your own copy of
# companies.json here (for example a GitHub "raw" link). Every copy of the
# script then picks up the companies you add, once a day.
DIRECTORY_URL = "https://raw.githubusercontent.com/perryvegehan/job-alert/main/companies.json"

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("JOB_ALERT_HOME") or os.path.join(os.path.expanduser("~"), ".job-alert")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
STATE_PATH = os.path.join(DATA_DIR, "state.json")
RESULTS_HTML = os.path.join(DATA_DIR, "results.html")
ALERTS_HTML = os.path.join(DATA_DIR, "alerts.html")
LOG_PATH = os.path.join(DATA_DIR, "log.txt")
REMOTE_DIRECTORY = os.path.join(DATA_DIR, "companies.remote.json")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
TIMEOUT = 30
WORKDAY_GAP = 4.0           # seconds between Workday requests; Workday blocks fast clients
WORKDAY_COOLDOWN = 40 * 60  # seconds to pause Workday checks after HTTP 429
HOST_COOLDOWN = 15 * 60     # seconds to pause other hosts after HTTP 429
WORKDAY_MAX_PAGES = 5       # 20 jobs a page, newest first
MAX_DETAIL_FETCHES = 12     # per company per check, to read "X+ years" from descriptions
ALERT_MAX_AGE_DAYS = 1      # for sites we only read the newest jobs of, alert on jobs this fresh

DEFAULT_SKILLS = [
    "AWS", "Terraform", "Kubernetes", "Docker",
    "GitHub Actions", "Linux", "Monitoring", "Cloud Infrastructure",
]

DEFAULT_CONFIG = {
    "profile": {},
    "companies": [],
    "check_every_minutes": 360,
    "notify": {"desktop": True, "ntfy_topic": "", "telegram_bot_token": "", "telegram_chat_id": ""},
}

# --------------------------------------------------------------------------- #
# What students pick from
# --------------------------------------------------------------------------- #
# (menu label, title keywords, short name used in LinkedIn searches)
ROLE_PRESETS = [
    ("Software engineering (SDE, developer, backend, frontend, full stack, mobile)",
     ["software engineer", "software developer", "software development engineer",
      "software dev engineer", "sde", "swe", "developer", "programmer",
      "member of technical staff", "mts", "backend engineer", "back end engineer",
      "frontend engineer", "front end engineer", "full stack", "fullstack",
      "mobile engineer", "android engineer", "ios engineer", "web engineer",
      "application engineer", "applications engineer", "platform engineer"],
     "software engineer"),
    ("Data / ML / AI (data scientist, analyst, data engineer, ML engineer)",
     ["data scientist", "data analyst", "data engineer", "machine learning", "ml engineer",
      "ai engineer", "applied scientist", "research scientist", "analytics engineer",
      "business intelligence", "bi engineer", "deep learning", "nlp", "computer vision",
      "genai", "llm", "ai ml", "ml ops", "mlops"],
     "data scientist"),
    ("DevOps / Cloud / SRE / Security",
     ["devops", "site reliability", "sre", "cloud engineer", "infrastructure engineer",
      "platform engineer", "systems engineer", "network engineer", "security engineer",
      "devsecops", "cloud architect"],
     "devops engineer"),
    ("QA / Testing",
     ["qa", "quality assurance", "quality engineer", "test engineer", "sdet",
      "automation engineer", "tester", "test automation"],
     "qa engineer"),
    ("Product / Business / Analyst",
     ["product manager", "associate product manager", "apm", "business analyst",
      "product analyst", "program manager", "technical program manager"],
     "product manager"),
    ("Hardware / VLSI / Embedded",
     ["vlsi", "asic", "design engineer", "verification engineer", "physical design", "rtl",
      "embedded", "firmware", "hardware engineer", "silicon", "analog", "dft", "fpga"],
     "hardware engineer"),
]

SENIOR = ["senior", "sr", "staff", "principal", "lead", "manager", "director", "head",
          "architect", "vp", "vice president", "chief", "distinguished", "fellow"]
ENTRY = ["intern", "internship", "new grad", "graduate", "fresher", "trainee",
         "apprentice", "entry level", "junior", "jr"]

LEVELS = {
    "intern": {"label": "Internship",
               "need": ["intern", "internship", "trainee", "apprentice", "co op"],
               "skip": [], "max_years": None},
    "fresher": {"label": "Fresher (0-1 year)",
                "skip": SENIOR + ["ii", "iii", "iv", "2", "3", "4", "sde2", "sde3", "swe2",
                                  "swe3", "intern", "internship", "experienced"],
                "max_years": 1},
    "1-3": {"label": "1-3 years",
            "skip": SENIOR + ["iii", "iv", "3", "4", "sde3", "swe3", "intern", "internship"],
            "max_years": 3, "hard_max_years": 4},
    "3-6": {"label": "3-6 years",
            "skip": ["principal", "staff", "director", "vp", "vice president", "chief", "head",
                     "distinguished", "fellow"] + ENTRY,
            "max_years": 6},
    "6+": {"label": "6+ years", "skip": ENTRY + ["associate"], "max_years": None},
    "any": {"label": "Any experience", "skip": [], "max_years": None},
}
LEVEL_ORDER = ["intern", "fresher", "1-3", "3-6", "6+", "any"]

INDIA_PLACES = [
    "india", "ind", "bangalore", "bengaluru", "hyderabad", "pune", "mumbai", "chennai",
    "gurgaon", "gurugram", "noida", "delhi", "new delhi", "ncr", "kolkata", "ahmedabad",
    "kochi", "cochin", "trivandrum", "thiruvananthapuram", "jaipur", "chandigarh",
    "coimbatore", "indore", "mysore", "mysuru", "mangalore", "nagpur", "vadodara",
    "bhubaneswar", "lucknow", "visakhapatnam", "vizag", "goa", "karnataka", "telangana",
    "maharashtra", "tamil nadu", "haryana", "uttar pradesh", "kerala", "gujarat",
    "west bengal", "hyd", "blr",
]
PLACE_ALIASES = {
    "india": INDIA_PLACES,
    "bangalore": ["bangalore", "bengaluru", "blr"], "bengaluru": ["bangalore", "bengaluru", "blr"],
    "gurgaon": ["gurgaon", "gurugram"], "gurugram": ["gurgaon", "gurugram"],
    "mumbai": ["mumbai", "bombay"], "bombay": ["mumbai", "bombay"],
    "chennai": ["chennai", "madras"],
    "delhi": ["delhi", "new delhi", "ncr", "gurgaon", "gurugram", "noida"],
    "ncr": ["delhi", "new delhi", "ncr", "gurgaon", "gurugram", "noida"],
    "hyderabad": ["hyderabad", "hyd"],
    "kochi": ["kochi", "cochin"], "trivandrum": ["trivandrum", "thiruvananthapuram"],
    "remote": ["remote", "work from home", "wfh", "anywhere"],
}


REMOTE_TERMS = ("remote", "work from home", "wfh", "virtual", "telecommute", "home based", "homebased", "anywhere")
SKILL_KEYWORDS = {
    "AWS": ("aws", "amazon web services", "ec2", "eks", "ecs", "s3", "iam", "vpc", "lambda", "cloudformation", "route 53", "route53", "rds"),
    "Terraform": ("terraform", "opentofu", "infrastructure as code", "iac"),
    "Kubernetes": ("kubernetes", "k8s", "helm", "argocd", "argo cd", "kubectl", "eks"),
    "Docker": ("docker", "container", "containers", "containerization", "dockerfile"),
    "GitHub Actions": ("github actions", "github workflow"),
    "Linux": ("linux", "ubuntu", "rhel", "red hat enterprise linux", "centos", "bash", "shell scripting", "unix"),
    "Monitoring": ("monitoring", "observability", "prometheus", "grafana", "datadog", "cloudwatch", "splunk", "elk", "new relic", "dynatrace", "alerting", "pagerduty", "opentelemetry"),
    "Cloud Infrastructure": ("cloud infrastructure", "cloud infra", "cloud engineering", "cloud platform", "infrastructure", "vpc", "networking", "load balancer", "load balancing", "auto scaling", "autoscaling", "ansible"),
}
CICD_ADJACENT = ("ci/cd", "ci cd", "cicd")
# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
class FetchError(Exception):
    pass


def _is_upper_in_india(seg):
    return bool(re.search(r"(?:^|[,\-/|]\s*)IN(?:\s*[,\-/|]|$)", seg or ""))


def is_india_remote(loc):
    """True for India-wide remote labels (e.g. 'India Remote', 'Work From Home India'),
    without matching global remote or non-India remote segments."""
    if not loc:
        return False
    for seg in re.split(r"[|;\n]+", loc):
        has_remote = any(has_phrase(seg, r) for r in REMOTE_TERMS)
        if not has_remote:
            continue
        has_india = any(has_phrase(seg, p) for p in INDIA_PLACES) or _is_upper_in_india(seg)
        if has_india:
            return True
    return False


def now_utc():
    return datetime.now(timezone.utc)


def _norm(s):
    return " " + re.sub(r"[^a-z0-9+#]+", " ", (s or "").lower()).strip() + " "


def _words(s):
    return _norm(s).split()


def has_phrase(text, phrase):
    """Whole-word, in-order match: 'sde' doesn't match 'inside'."""
    p = _norm(phrase)
    return p.strip() != "" and p in _norm(text)


def has_words(text, phrase):
    """Every word of phrase is in text, any order; 'engineer' also matches 'engineering'."""
    tw = set(_words(text))
    pw = _words(phrase)
    return bool(pw) and all(any(v in tw for v in (w, w + "s", w + "es", w + "ing")) for w in pw)


def html_to_text(s):
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s or "")
    s = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</div>|</h\d>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"[ \t\r\f\v]+", " ", html.unescape(s)).strip()


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def parse_iso(s):
    """ISO-8601 to an aware UTC datetime. Works on Python 3.8 (no 'Z' support there)."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?)?"
                 r"\s*(Z|[+-]\d{2}:?\d{2})?", s or "")
    if not m:
        return None
    y, mo, d, hh, mi, ss, tz = m.groups()
    dt = datetime(int(y), int(mo), int(d), int(hh or 0), int(mi or 0), int(ss or 0))
    if tz and tz != "Z":
        t = tz[1:].replace(":", "")
        off = timedelta(hours=int(t[:2]), minutes=int(t[2:]))
        dt = dt.replace(tzinfo=timezone(off if tz[0] == "+" else -off))
    else:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15}
EXP_CONTEXT_RE = re.compile(r"experience|\bexp\b|working|industry|professional|background|hands[- ]?on", re.I)
RANGE_YEARS_RE = re.compile(
    r"(?<![\d.$])(\d{1,2})\s*(?:\+|plus)?\s*(?:-|–|—|to)\s*(\d{1,2})\s*(?:\+|plus)?\s*(?:years?|yrs?)\b",
    re.I,
)
YEARS_RE = re.compile(
    r"(?<![\d.$])(\d{1,2})\s*(?:\+|plus)?\s*(?:(?:-|–|—|to)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b",
    re.I,
)
VAGUE_EXP_RE = re.compile(
    r"\b(?:relevant|proven|prior|hands[- ]?on|several|multiple|solid|extensive|strong)\s+(?:years?\s+of\s+)?experience\b"
    r"|\bexperienced\b",
    re.I,
)


def _normalize_num_words(text):
    return re.sub(r"\b(%s)\b" % "|".join(NUM_WORDS),
                  lambda m: str(NUM_WORDS[m.group(1).lower()]), text, flags=re.I)


def min_years(text):
    """Smallest 'N years of experience' a description asks for, or None."""
    if not text:
        return None
    t = _normalize_num_words(text)
    found = []
    for m in YEARS_RE.finditer(t):
        n = int(m.group(1))
        around = t[max(0, m.start() - 40): m.end() + 80]
        if n <= 20 and EXP_CONTEXT_RE.search(around):
            found.append(n)
    return min(found) if found else None


def extract_experience(title, text, has_description=True, max_years_target=3):
    """Extract structured experience info and flag missing/unclear requirements."""
    combined = f"{title or ''}\n{text or ''}".strip()
    t = _normalize_num_words(combined)
    ranges, singles = [], []
    for m in RANGE_YEARS_RE.finditer(t):
        lo, hi = int(m.group(1)), int(m.group(2))
        around = t[max(0, m.start() - 40): m.end() + 80]
        if lo <= 20 and hi <= 25 and lo <= hi and EXP_CONTEXT_RE.search(around):
            ranges.append((lo, hi, f"{lo}-{hi} years"))
    for m in YEARS_RE.finditer(t):
        n = int(m.group(1))
        around = t[max(0, m.start() - 40): m.end() + 80]
        if n <= 20 and EXP_CONTEXT_RE.search(around):
            plus = "+" if ("+" in m.group(0) or "plus" in m.group(0).lower()) else ""
            singles.append((n, f"{n}{plus} years"))

    min_y = min([r[0] for r in ranges] + [s[0] for s in singles], default=None)
    if not has_description and min_y is None:
        return {"min_years": None, "exp_text": "Description unavailable",
                "exp_status": "unclear", "needs_manual_review": True}
    if not ranges and not singles:
        if VAGUE_EXP_RE.search(combined):
            return {"min_years": None, "exp_text": "Unclear (no year count stated)",
                    "exp_status": "unclear", "needs_manual_review": True}
        return {"min_years": None, "exp_text": "Not specified",
                "exp_status": "missing", "needs_manual_review": True}

    distinct_mins = {r[0] for r in ranges} | {s[0] for s in singles}
    straddles_target = (
        max_years_target is not None
        and any(lo <= max_years_target < hi for lo, hi, _ in ranges)
    )
    conflicting = (
        max_years_target is not None
        and len(distinct_mins) > 1
        and min_y <= max_years_target < max(distinct_mins)
    )
    if ranges:
        # Prefer the range with the smallest lower bound
        lo, hi, label = min(ranges, key=lambda r: (r[0], r[1]))
    else:
        _, label = min(singles, key=lambda s: s[0])

    if straddles_target or conflicting:
        note = f"{label} (unclear/mixed upper bound)"
        return {"min_years": min_y, "exp_text": note,
                "exp_status": "unclear", "needs_manual_review": True}
    return {"min_years": min_y, "exp_text": label,
            "exp_status": "clear", "needs_manual_review": False}


def score_job(title, text, profile, has_description=True):
    """Score relevance (0-100) from target skills and role-title alignment."""
    haystack = f"{title or ''}\n{text or ''}"
    skills = profile.get("skills") or DEFAULT_SKILLS
    matched = []
    skill_pts = 0
    for skill in skills:
        syns = SKILL_KEYWORDS.get(skill) or (skill.lower(),)
        if any(has_phrase(haystack, syn) for syn in syns):
            matched.append(skill)
            skill_pts += 10
        elif skill.lower() == "github actions" and any(has_phrase(haystack, c) for c in CICD_ADJACENT):
            matched.append("CI/CD (near GitHub Actions)")
            skill_pts += 6
    skill_cap = max(1, len(skills)) * 10
    scaled_skill_pts = round(80 * min(skill_pts, skill_cap) / skill_cap)

    roles = profile.get("roles") or []
    if any(has_phrase(title, r) for r in roles):
        role_pts = 20
    elif any(has_words(title, r) for r in roles):
        role_pts = 14
    else:
        role_pts = 0
    total = min(100, scaled_skill_pts + role_pts)
    return {
        "score": total,
        "matched_skills": matched,
        "score_basis": "title + description" if has_description else "title only",
    }


def canonical_url(url):
    """Normalize URL by dropping tracking query parameters and trailing slash."""
    if not url:
        return ""
    u = urllib.parse.urlsplit(url.strip())
    drop_keys = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "ref", "src", "source"}
    qs = [(k, v) for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True)
          if k.lower() not in drop_keys]
    path = u.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit((u.scheme.lower(), u.netloc.lower(), path, urllib.parse.urlencode(qs), ""))


def vacancy_fingerprint(company_name, title, location):
    """Canonical vacancy key based on company, normalized title, and location."""
    return f"{norm_name(company_name)}|{' '.join(_words(title))}|{' '.join(_words(location))}"


def format_posted_date(posted=None, age_days=None, posted_raw=None):
    """Human-readable original posting date string without fabricating precision."""
    if posted is not None:
        return posted.strftime("%Y-%m-%d")
    if posted_raw:
        raw = str(posted_raw).strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}", raw):
            return raw[:10]
        if "+" in raw and age_days is not None:
            approx = (now_utc().date() - timedelta(days=age_days)).strftime("%Y-%m-%d")
            return f"{raw} (<= {approx})"
        if age_days is not None:
            approx = (now_utc().date() - timedelta(days=age_days)).strftime("%Y-%m-%d")
            return f"{approx} ({raw})"
        return raw
    if age_days is not None:
        return (now_utc().date() - timedelta(days=age_days)).strftime("%Y-%m-%d")
    return "Not shown by source"


def mkjob(jid, title, location, url, posted=None, age_days=None, text=None, posted_raw=None):
    if posted is not None:
        age_h, precision = max(0.0, (now_utc() - posted).total_seconds() / 3600), "time"
    elif age_days is not None:
        age_h, precision = max(0, age_days) * 24.0, "day"
    else:
        age_h, precision = None, "time"
    return {
        "id": str(jid),
        "title": (title or "").strip(),
        "location": (location or "").strip(),
        "url": url or "",
        "age_h": age_h,
        "precision": precision,
        "text": text,
        "posted_date": format_posted_date(posted=posted, age_days=age_days, posted_raw=posted_raw),
        "posted_raw": posted_raw or "",
    }


def age_label(j):
    h = j.get("age_h")
    if h is None:
        return "date not shown"
    if j.get("precision") == "day" or h >= 24:
        d = int(round(h / 24)) if j.get("precision") == "day" else int(h // 24)
        return "today" if d == 0 else "yesterday" if d == 1 else f"{d} days ago"
    if h < 1:
        return "just now" if h * 60 < 5 else f"{int(h * 60)} min ago"
    return f"{int(h)} hour{'s' if int(h) != 1 else ''} ago"


def log(msg):
    line = f"[{datetime.now():%Y-%m-%d %H:%M}] {msg}"
    if sys.stdout is not None and sys.stdout.isatty():
        print(line)
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 300000:
            with open(LOG_PATH, encoding="utf-8", errors="replace") as f:
                tail = f.read()[-100000:]
            with open(LOG_PATH, "w", encoding="utf-8") as f:
                f.write(tail)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def interactive():
    return sys.stdin is not None and sys.stdin.isatty()


def ask(prompt, default=""):
    try:
        ans = input(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    except EOFError:
        ans = ""
    return ans or default


def ask_yes(prompt, default=True):
    ans = ask(f"{prompt} ({'Y/n' if default else 'y/N'})").lower()
    return default if not ans else ans.startswith("y")


# --------------------------------------------------------------------------- #
# HTTP (standard library only; falls back to the system's curl if Python's
# own certificates are missing, which happens with python.org installs on Mac)
# --------------------------------------------------------------------------- #
_state = {"curl": False, "last_workday": 0.0, "workday_blocked": False, "rate_limits": None}


def bind_rate_limits(state):
    _state["rate_limits"] = state.setdefault("rate_limits", {})


def _rate_limit_key(url, workday):
    return "workday" if workday else urllib.parse.urlparse(url).netloc.lower()


def _cooldown_message(key, until_ts):
    until_str = datetime.fromtimestamp(until_ts).strftime("%I:%M %p").lstrip("0")
    label = "Workday" if key == "workday" else key
    return f"{label} asked us to slow down; cooling down until {until_str} (not retrying early)"


def _record_cooldown(key, base_seconds):
    if _state["rate_limits"] is not None:
        prev = _state["rate_limits"].get(key) or {}
        hits = int(prev.get("hits", 0)) + 1
        secs = min(base_seconds * (2 ** min(hits - 1, 3)), 4 * 3600)
        _state["rate_limits"][key] = {"until": int(time.time() + secs), "hits": hits}


def _via_urllib(url, method, data, headers):
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


def _via_curl(url, method, data, headers):
    cmd = ["curl", "-sS", "-L", "--max-time", str(TIMEOUT), "-X", method, "-w", "\n%{http_code}"]
    for k, v in headers.items():
        cmd += ["-H", f"{k}: {v}"]
    if data is not None:
        cmd += ["--data-binary", "@-"]
    cmd.append(url)
    p = subprocess.run(cmd, input=data, capture_output=True, timeout=TIMEOUT + 15, **_no_window())
    if p.returncode != 0:
        raise OSError(p.stderr.decode("utf-8", "replace").strip() or f"curl exit {p.returncode}")
    body, _, code = p.stdout.rpartition(b"\n")
    return int(code or 0), body


def _is_cert_error(e):
    reason = getattr(e, "reason", e)
    return isinstance(reason, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(e)


def http(url, method="GET", body=None, want="json", workday=False):
    host = urllib.parse.urlparse(url).netloc
    rkey = _rate_limit_key(url, workday)
    if workday and _state["workday_blocked"]:
        raise FetchError("Workday asked us to slow down; trying again after cooldown")
    if _state["rate_limits"] is not None:
        cd = _state["rate_limits"].get(rkey)
        if cd and cd.get("until", 0) > time.time():
            if workday:
                _state["workday_blocked"] = True
            raise FetchError(_cooldown_message(rkey, cd["until"]))
    data = json.dumps(body).encode() if body is not None else None
    headers = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9",
               "Accept": "application/json" if want == "json" else "text/html,*/*"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    err = None
    for attempt in range(3):
        if workday:
            wait = _state["last_workday"] + WORKDAY_GAP - time.time()
            if wait > 0:
                time.sleep(wait)
            _state["last_workday"] = time.time()
        try:
            fn = _via_curl if _state["curl"] else _via_urllib
            code, raw = fn(url, method, data, headers)
        except Exception as e:
            if not _state["curl"] and _is_cert_error(e) and shutil.which("curl"):
                _state["curl"] = True
                continue
            if _is_cert_error(e):
                raise FetchError("Python can't check secure connections on this computer. On a Mac, "
                                 "open Applications > Python 3.x and double-click "
                                 "'Install Certificates.command', then try again.")
            err = e
            time.sleep(2 * (attempt + 1))
            continue
        if code == 200:
            if _state["rate_limits"] is not None and rkey in _state["rate_limits"]:
                _state["rate_limits"].pop(rkey, None)
            text = raw.decode("utf-8", "replace")
            if want != "json":
                return text
            try:
                return json.loads(text)
            except ValueError:
                raise FetchError(f"{host} sent back a page instead of job data (it may be blocking scripts)")
        if code == 429:
            cooldown = WORKDAY_COOLDOWN if workday else HOST_COOLDOWN
            _record_cooldown(rkey, cooldown)
            if workday:
                _state["workday_blocked"] = True
            raise FetchError(_cooldown_message(rkey, time.time() + cooldown))
        if code in (400, 401, 403, 404, 405, 410, 422):
            raise FetchError(f"HTTP {code} from {host}")
        err = FetchError(f"HTTP {code} from {host}")
        time.sleep(2 * (attempt + 1))
    raise FetchError(f"couldn't reach {host}: {err}")


def _no_window():
    if platform.system() == "Windows":
        return {"creationflags": 0x08000000}  # CREATE_NO_WINDOW
    return {}


# --------------------------------------------------------------------------- #
# Career sites. detect_source() turns a careers link into a source dict;
# FETCHERS[ats](src, ctx) returns a list of jobs (see mkjob);
# DETAILS[ats](src, job) returns (description text, full location or "").
# --------------------------------------------------------------------------- #
LOCALE_RE = re.compile(r"^[a-z]{2}(-[A-Za-z]{2})?$")


def detect_source(url):
    url = (url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    u = urllib.parse.urlparse(url)
    host = (u.netloc or "").lower().split(":")[0]
    parts = [p for p in u.path.split("/") if p]
    query = urllib.parse.parse_qs(u.query)

    if host.endswith(".myworkdayjobs.com") or host.endswith(".myworkdaysite.com"):
        locale = parts[0] if parts and LOCALE_RE.match(parts[0]) else ""
        if locale:
            parts = parts[1:]
        if host.endswith(".myworkdaysite.com"):
            if len(parts) < 3 or parts[0] != "recruiting":
                raise ValueError("Workday link should look like https://wd1.myworkdaysite.com/recruiting/<company>/<site>")
            tenant, site = parts[1], parts[2]
            web = f"https://{host}/{locale + '/' if locale else ''}recruiting/{tenant}/{site}"
        else:
            if not parts:
                raise ValueError("Workday link is missing the site name, e.g. "
                                 "https://company.wd1.myworkdayjobs.com/en-US/External")
            tenant, site = host.split(".")[0], parts[0]
            web = f"https://{host}/{locale + '/' if locale else ''}{site}"
        return {"ats": "workday", "key": f"workday:{tenant}/{site}", "label": "Workday",
                "api": f"https://{host}/wday/cxs/{tenant}/{site}", "web": web}

    if host.endswith("greenhouse.io"):
        slug = (query.get("for") or [None])[0] or (parts[0] if parts and parts[0] != "embed" else None)
        if slug:
            api = "boards-api.eu.greenhouse.io" if ".eu." in host else "boards-api.greenhouse.io"
            return {"ats": "greenhouse", "key": f"greenhouse:{slug.lower()}", "label": "Greenhouse",
                    "slug": slug, "api": api}
    if host in ("jobs.lever.co", "jobs.eu.lever.co") and parts:
        api = "api.eu.lever.co" if ".eu." in host else "api.lever.co"
        return {"ats": "lever", "key": f"lever:{parts[0].lower()}", "label": "Lever",
                "slug": parts[0], "api": api}
    if host == "jobs.ashbyhq.com" and parts:
        return {"ats": "ashby", "key": f"ashby:{parts[0].lower()}", "label": "Ashby", "slug": parts[0]}
    if host in ("jobs.smartrecruiters.com", "careers.smartrecruiters.com") and parts:
        return {"ats": "smartrecruiters", "key": f"smartrecruiters:{parts[0].lower()}",
                "label": "SmartRecruiters", "slug": parts[0]}
    if host.endswith("oraclecloud.com") and "sites" in parts and parts.index("sites") + 1 < len(parts):
        site = parts[parts.index("sites") + 1]
        return {"ats": "oracle", "key": f"oracle:{host.split('.')[0]}/{site}", "label": "Oracle",
                "host": host, "site": site}
    if host.endswith("amazon.jobs"):
        return {"ats": "amazon", "key": "amazon", "label": "amazon.jobs"}
    if host == "careers.google.com" or (host.endswith("google.com") and "careers" in u.path):
        return {"ats": "google", "key": "google", "label": "Google Careers"}

    raise ValueError("This careers site isn't supported. Links that work contain myworkdayjobs.com, "
                     "greenhouse.io, lever.co, ashbyhq.com, smartrecruiters.com, oraclecloud.com, "
                     "amazon.jobs or google.com/about/careers.")


def workday_days(s):
    s = (s or "").lower()
    if "today" in s:
        return 0
    if "yesterday" in s:
        return 1
    m = re.search(r"(\d+)\+?\s*day", s)
    return int(m.group(1)) if m else None


def _workday_location_filter(data, places, india_remote=False):
    """Pick the Workday location facet (countries, cities...) that matches the
    student's places (plus India-remote leaves when enabled). {} if none fits."""
    groups = []

    def matches_leaf(desc):
        return strict_place_match(desc, places) or (india_remote and is_india_remote(desc))

    def walk(f):
        leaves = [v for v in f.get("values") or [] if v.get("id") and "values" not in v]
        param = f.get("facetParameter") or ""
        if leaves and re.search(r"loc|country|site|region|city", param, re.I):
            ids = [v["id"] for v in leaves if matches_leaf(v.get("descriptor"))]
            total = sum(v.get("count") or 0 for v in leaves if v["id"] in ids)
            if ids:
                groups.append((total, -len(ids), param, ids))
        for v in f.get("values") or []:
            if "values" in v:
                walk(v)

    for f in data.get("facets") or []:
        walk(f)
    if not groups:
        return {}
    _, _, param, ids = max(groups)
    return {param: ids}


def fetch_workday(src, ctx):
    out, seen = [], set()
    places = [p for p in ctx.get("places") or [] if " ".join(_words(p)) != "remote"]
    use_filter = bool(places) and len(places) == len(ctx.get("places") or [])
    india_remote = bool(ctx.get("india_remote"))
    cache = ctx.get("cache", {}).setdefault("workday_filters", {})
    sig = ",".join(sorted(" ".join(_words(p)) for p in places)) + ("|in_remote" if india_remote else "")
    cached = cache.get(src["key"])
    facets = cached["facets"] if (use_filter and cached and cached.get("sig") == sig
                                  and time.time() - cached.get("t", 0) < 7 * 86400) else None

    def get(offset, applied):
        return http(src["api"] + "/jobs", "POST",
                    {"appliedFacets": applied, "limit": 20, "offset": offset, "searchText": ""},
                    workday=True)

    try:
        first = get(0, facets or {})
    except FetchError as e:
        if not facets or "HTTP 4" not in str(e):
            raise
        facets, first = None, get(0, {})   # saved filter went stale
    if use_filter and facets is None:
        facets = _workday_location_filter(first, places, india_remote=india_remote)
        cache[src["key"]] = {"sig": sig, "facets": facets, "t": int(time.time())}
        if facets:
            first = get(0, facets)
    for page in range(WORKDAY_MAX_PAGES):
        data = first if page == 0 else get(page * 20, facets or {})
        posts = data.get("jobPostings") or []
        ages = []
        for p in posts:
            path = p.get("externalPath") or ""
            if not path or path in seen:
                continue
            seen.add(path)
            posted_raw = p.get("postedOn") or ""
            days = workday_days(posted_raw)
            ages.append(99 if days is None else days)
            out.append(mkjob(path, p.get("title"), p.get("locationsText"), src["web"] + path,
                             age_days=days, posted_raw=posted_raw))
        # Most companies list newest first: then stop once a page reaches older jobs
        # than we need. A few sort differently; for those, read up to the page limit.
        # (one out-of-order job is allowed: some sites pin an old "featured" job on top)
        newest_first = sum(1 for a, b in zip(ages, ages[1:]) if b < a - 1) <= 1
        if len(posts) < 20 or (ages and newest_first and max(ages) > ctx["days"]):
            break
    return out


def detail_workday(src, job):
    d = http(src["api"] + job["id"], workday=True)
    info = d.get("jobPostingInfo") or {}
    locs = [info.get("location") or ""] + list(info.get("additionalLocations") or [])
    return html_to_text(info.get("jobDescription")), " | ".join(l for l in locs if l)


def fetch_greenhouse(src, ctx):
    data = http(f"https://{src['api']}/v1/boards/{src['slug']}/jobs")
    return [mkjob(j["id"], j.get("title"), (j.get("location") or {}).get("name"),
                  j.get("absolute_url"),
                  posted=parse_iso(j.get("first_published") or j.get("updated_at")),
                  posted_raw=j.get("first_published") or j.get("updated_at"))
            for j in data.get("jobs") or []]


def detail_greenhouse(src, job):
    d = http(f"https://{src['api']}/v1/boards/{src['slug']}/jobs/{job['id']}")
    return html_to_text(html.unescape(d.get("content") or "")), ""


def fetch_lever(src, ctx):
    data = http(f"https://{src['api']}/v0/postings/{src['slug']}?mode=json")
    out = []
    for j in data if isinstance(data, list) else []:
        cats = j.get("categories") or {}
        locs = cats.get("allLocations") or [cats.get("location") or ""]
        text = " ".join([j.get("descriptionPlain") or "", j.get("additionalPlain") or ""] +
                        [f"{l.get('text', '')} {html_to_text(l.get('content'))}" for l in j.get("lists") or []])
        created = j.get("createdAt")
        out.append(mkjob(j["id"], j.get("text"), ", ".join(l for l in locs if l), j.get("hostedUrl"),
                         posted=datetime.fromtimestamp(created / 1000, timezone.utc) if created else None,
                         text=text))
    return out


def fetch_ashby(src, ctx):
    data = http(f"https://api.ashbyhq.com/posting-api/job-board/{src['slug']}")
    out = []
    for j in data.get("jobs") or []:
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [s.get("location") or "" for s in j.get("secondaryLocations") or []]
        if j.get("isRemote"):
            locs.append("Remote")
        out.append(mkjob(j["id"], j.get("title"), ", ".join(l for l in locs if l), j.get("jobUrl"),
                         posted=parse_iso(j.get("publishedAt")), text=j.get("descriptionPlain") or "",
                         posted_raw=j.get("publishedAt")))
    return out


def fetch_smartrecruiters(src, ctx):
    out, offset = [], 0
    while offset < 1000:
        data = http(f"https://api.smartrecruiters.com/v1/companies/{src['slug']}/postings"
                    f"?limit=100&offset={offset}")
        content = data.get("content") or []
        for j in content:
            loc = j.get("location") or {}
            where = ", ".join(x for x in (loc.get("city"), loc.get("region"), loc.get("country")) if x)
            if loc.get("remote"):
                where = (where + ", Remote").strip(", ")
            out.append(mkjob(j["id"], j.get("name"), where,
                             f"https://jobs.smartrecruiters.com/{src['slug']}/{j['id']}",
                             posted=parse_iso(j.get("releasedDate")),
                             posted_raw=j.get("releasedDate")))
        offset += 100
        if len(content) < 100:
            break
    return out


def detail_smartrecruiters(src, job):
    d = http(f"https://api.smartrecruiters.com/v1/companies/{src['slug']}/postings/{job['id']}")
    sections = ((d.get("jobAd") or {}).get("sections") or {})
    return " ".join(html_to_text((sections.get(k) or {}).get("text"))
                    for k in ("jobDescription", "qualifications", "additionalInformation")), ""


def fetch_amazon(src, ctx):
    out, seen = [], set()
    today = now_utc().date()
    for page in range(3):
        params = {"base_query": "", "sort": "recent", "result_limit": 100, "offset": page * 100}
        if ctx.get("country") == "IND":
            params["country"] = "IND"
        data = http("https://www.amazon.jobs/en/search.json?" + urllib.parse.urlencode(params))
        jobs = data.get("jobs") or []
        ages = []
        for j in jobs:
            jid = str(j.get("id_icims") or j.get("id"))
            if jid in seen:
                continue
            seen.add(jid)
            try:
                posted = datetime.strptime(re.sub(r"\s+", " ", j.get("posted_date") or ""), "%B %d, %Y").date()
                days = (today - posted).days
            except ValueError:
                days = None
            ages.append(99 if days is None else days)
            out.append(mkjob(jid, j.get("title"), j.get("normalized_location") or j.get("location"),
                             "https://www.amazon.jobs" + (j.get("job_path") or ""),
                             posted=datetime.combine(posted, datetime.min.time(), tzinfo=timezone.utc) if days is not None else None,
                             age_days=days,
                             text=html_to_text(j.get("basic_qualifications")),
                             posted_raw=j.get("posted_date")))
        if len(jobs) < 100 or (ages and min(ages) > ctx["days"]):
            break
    return out


def fetch_oracle(src, ctx):
    """Oracle Recruiting Cloud (JPMorgan, Oracle, Texas Instruments...). Newest first."""
    out, seen = [], set()
    today = now_utc().date()
    base = (f"https://{src['host']}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
            f"?onlyData=true&expand=requisitionList.secondaryLocations&finder=findReqs;"
            f"siteNumber={src['site']},sortBy=POSTING_DATES_DESC,limit=100,offset=")
    for page in range(5):
        items = http(base + str(page * 100)).get("items") or [{}]
        reqs = items[0].get("requisitionList") or []
        ages = []
        for j in reqs:
            jid = str(j.get("Id"))
            if jid in seen:
                continue
            seen.add(jid)
            try:
                days = (today - datetime.strptime((j.get("PostedDate") or "")[:10], "%Y-%m-%d").date()).days
            except ValueError:
                days = None
            ages.append(99 if days is None else days)
            locs = [j.get("PrimaryLocation") or ""] + [s.get("Name") or "" for s in j.get("secondaryLocations") or []]
            out.append(mkjob(jid, j.get("Title"), " | ".join(dict.fromkeys(l for l in locs if l)),
                             f"https://{src['host']}/hcmUI/CandidateExperience/en/sites/{src['site']}/job/{jid}",
                             age_days=days,
                             text=f"{j.get('ExternalQualificationsStr') or ''} {j.get('ShortDescriptionStr') or ''}",
                             posted_raw=(j.get("PostedDate") or "")[:10]))
        if len(reqs) < 100 or (ages and max(ages) > ctx["days"]):
            break
    return out


def _at(row, *idx):
    for i in idx:
        if not isinstance(row, list) or i >= len(row):
            return None
        row = row[i]
    return row


def fetch_google(src, ctx):
    out, seen = [], set()
    for page in range(1, 4):
        params = {"sort_by": "date", "page": page}
        if ctx.get("country") == "IND":
            params["location"] = "India"
        page_html = http("https://www.google.com/about/careers/applications/jobs/results?"
                         + urllib.parse.urlencode(params), want="text")
        m = re.search(r"AF_initDataCallback\(\{key: 'ds:1'.*?data:(.*?), sideChannel: \{\}\}\);</script>",
                      page_html, re.S)
        try:
            rows = json.loads(m.group(1))[0] or []
        except (AttributeError, ValueError, IndexError, TypeError):
            raise FetchError("Google changed its careers page; this script needs an update")
        ages = []
        for r in rows:
            jid, title = _at(r, 0), _at(r, 1)
            if not jid or jid in seen:
                continue
            seen.add(jid)
            ts = _at(r, 13, 0) or _at(r, 12, 0)
            posted = datetime.fromtimestamp(ts, timezone.utc) if isinstance(ts, (int, float)) else None
            locs = [l[0] for l in (_at(r, 9) or []) if isinstance(l, list) and l and l[0]]
            quals = " ".join(x for x in (_at(r, 4, 1), _at(r, 19, 1)) if isinstance(x, str))
            job = mkjob(jid, title, " | ".join(locs),
                        f"https://www.google.com/about/careers/applications/jobs/results/{jid}-{slugify(title)}",
                        posted=posted, text=html_to_text(quals))
            out.append(job)
            ages.append(99 if job["age_h"] is None else job["age_h"] / 24)
        if len(rows) < 20 or (ages and max(ages) > ctx["days"]):
            break
    return out


FETCHERS = {"workday": fetch_workday, "greenhouse": fetch_greenhouse, "lever": fetch_lever,
            "ashby": fetch_ashby, "smartrecruiters": fetch_smartrecruiters,
            "oracle": fetch_oracle, "amazon": fetch_amazon, "google": fetch_google}
DETAILS = {"workday": detail_workday, "greenhouse": detail_greenhouse,
           "smartrecruiters": detail_smartrecruiters}
# Sites where we read every open job (so any job we haven't seen is new).
FULL_BOARD = {"greenhouse", "lever", "ashby", "smartrecruiters"}


# --------------------------------------------------------------------------- #
# Matching a job to the student
# --------------------------------------------------------------------------- #
def expand_place(p):
    key = " ".join(_words(p))
    return PLACE_ALIASES.get(key, [key])


def is_multi_location(loc):
    return bool(re.match(r"^\s*\d+\s+locations?\s*$", loc or "", re.I))


def strict_place_match(loc, wanted):
    n = _norm(loc)
    return bool(loc) and any(_norm(v) in n for w in wanted for v in expand_place(w))


def india_remote_enabled(profile):
    if isinstance(profile, dict):
        if "india_remote" in profile:
            return bool(profile["india_remote"])
        return country_hint(profile) == "IND"
    return False


def location_bucket(loc, wanted_or_profile):
    """Classify a job location into 'primary' (e.g. Pune/Maharashtra), 'india_remote',
    'unknown' (pending detail fetch), or None (excluded)."""
    profile = wanted_or_profile if isinstance(wanted_or_profile, dict) else {"locations": wanted_or_profile}
    wanted = profile.get("locations") or []
    if not loc or is_multi_location(loc):
        return "unknown"
    if wanted and strict_place_match(loc, wanted):
        return "primary"
    if india_remote_enabled(profile) and is_india_remote(loc):
        return "india_remote"
    if not wanted:
        return "primary"
    return None


def loc_ok(loc, wanted_or_profile):
    return location_bucket(loc, wanted_or_profile) is not None


def title_ok(title, profile):
    if job_intel.is_excluded_title(title):
        return False
    roles = profile.get("roles") or []
    matched = [r for r in roles if has_words(title, r)]
    if roles and not matched:
        return False
    level = LEVELS.get(profile.get("level") or "any", LEVELS["any"])
    if level.get("need") and not any(has_phrase(title, n) for n in level["need"]):
        return False
    # A word that's part of the role itself isn't a reason to skip it:
    # "manager" in "Product Manager", "staff" in "Member of Technical Staff".
    role_words = {w for r in matched for w in _words(r)}
    for x in level.get("skip", []):
        if set(_words(x)) <= role_words:
            continue
        if has_phrase(title, x):
            return False
    return True


def years_ok(job, profile):
    lvl = LEVELS.get(profile.get("level") or "any", LEVELS["any"])
    mx = lvl.get("hard_max_years") if lvl.get("hard_max_years") is not None else lvl.get("max_years")
    y = job.get("min_years")
    return mx is None or y is None or y <= mx


def country_hint(profile):
    locs = profile.get("locations") or []
    if locs and all(any(_norm(v) in _norm(" ".join(INDIA_PLACES)) for v in expand_place(l))
                    for l in locs if " ".join(_words(l)) not in ("remote",)):
        return "IND"
    return None


def _apply_job_analysis(j, title, text, profile, has_description):
    mx = LEVELS.get(profile.get("level") or "any", LEVELS["any"]).get("max_years")
    exp = extract_experience(title, text, has_description=has_description, max_years_target=mx)
    j.update(exp)
    j["has_description"] = has_description
    j["text_full"] = text or ""
    j["bucket"] = location_bucket(j.get("location"), profile) or "primary"
    intel = job_intel.evaluate_job(j, profile, has_description=has_description)
    j.update(intel)


def _persist_retained_job(state, company_name, src, j):
    vkey = f"{norm_name(company_name)}|{j['id']}"
    j["vacancy_key"] = vkey
    j["source_company"] = company_name
    j["ats"] = src.get("label") or src.get("ats") or ""
    retained = {
        "vacancy_key": vkey,
        "id": j["id"],
        "title": j["title"],
        "source_company": company_name,
        "ats": j["ats"],
        "location": j.get("location") or "",
        "url": j.get("url") or "",
        "canonical_url": canonical_url(j.get("url") or ""),
        "posted_date": j.get("posted_date") or "",
        "last_verified_at": j.get("last_verified_at") or "",
        "active_status": j.get("active_status") or "Verification required",
        "verification_status": j.get("verification_status") or "Verification required",
        "min_years": j.get("min_years"),
        "exp_text": j.get("exp_text") or "Not specified",
        "exp_status": j.get("exp_status") or "missing",
        "needs_manual_review": bool(j.get("needs_manual_review")),
        "exp_flagged": bool(j.get("exp_flagged")),
        "score": j.get("score", 0),
        "match_category": j.get("match_category") or "",
        "match_explanation": j.get("match_explanation") or "",
        "required_skills_found": list(j.get("required_skills_found") or []),
        "preferred_skills_found": list(j.get("preferred_skills_found") or []),
        "missing_skills": list(j.get("missing_skills") or []),
        "salary_text": j.get("salary_text") or "Unknown",
        "shift_text": j.get("shift_text") or "Not verified",
        "shift_flagged": bool(j.get("shift_flagged")),
        "bucket": j.get("bucket") or "primary",
        "snippet": (j.get("text_full") or "")[:500],
        "updated_at": int(time.time()),
    }
    state["jobs"][vkey] = retained
    dashboard_ui.ensure_job_tracker_entry(state, retained)


def enrich(src, jobs, profile, state, company_name="", allow_referral_network=True):
    """Verify original application pages, extract experience/salary/shift/scoring,
    retain job history, and run referral discovery for >= 70 matches."""
    fetches = 0
    for j in jobs:
        ckey = f"{src['key']}|{j['id']}"
        cached = state["details"].get(ckey)
        if cached and cached.get("v") == 3 and (time.time() - cached.get("t", 0) < 6 * 3600):
            if cached.get("loc"):
                j["location"] = cached["loc"]
            j["active_status"] = cached.get("active_status") or "Active"
            j["verification_status"] = cached.get("verification_status") or "Verified"
            j["last_verified_at"] = cached.get("last_verified_at") or ""
            _apply_job_analysis(j, j["title"], cached.get("text") or "", profile, has_description=bool(cached.get("has_description", True)))
        elif j.get("text") is not None:
            # Verify original application URL before recommending (respecting Workday/ATS limits)
            limit = 5 if src["ats"] == "workday" else MAX_DETAIL_FETCHES
            if fetches < limit:
                active_st, ver_st, ver_at, extra_txt, extra_locs = job_intel.verify_application_page(
                    src, j, http_fn=http, detail_fn=DETAILS.get(src["ats"])
                )
                fetches += 1
            else:
                active_st, ver_st, ver_at, extra_txt, extra_locs = (
                    "Verification required", "Verification required (batch cap)",
                    datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "", ""
                )
            full_text = (j.get("text") or "") + ("\n" + extra_txt if extra_txt else "")
            if extra_locs:
                j["location"] = extra_locs
            j["active_status"] = active_st
            j["verification_status"] = ver_st
            j["last_verified_at"] = ver_at
            _apply_job_analysis(j, j["title"], full_text, profile, has_description=bool(full_text.strip()))
            j["text"] = None
            state["details"][ckey] = {
                "v": 3, "loc": j["location"], "text": full_text[:8000],
                "active_status": active_st, "verification_status": ver_st, "last_verified_at": ver_at,
                "has_description": bool(full_text.strip()), "t": int(time.time()),
            }
        else:
            limit = 5 if src["ats"] == "workday" else MAX_DETAIL_FETCHES
            if src["ats"] in DETAILS and fetches < limit:
                active_st, ver_st, ver_at, text, locs = job_intel.verify_application_page(
                    src, j, http_fn=http, detail_fn=DETAILS[src["ats"]]
                )
                fetches += 1
            else:
                active_st, ver_st, ver_at, text, locs = (
                    "Verification required", "Verification required (detail fetch skipped)",
                    datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "", ""
                )
            if locs:
                j["location"] = locs
            has_desc = bool((text or "").strip())
            j["active_status"] = active_st
            j["verification_status"] = ver_st
            j["last_verified_at"] = ver_at
            _apply_job_analysis(j, j["title"], text or "", profile, has_description=has_desc)
            if active_st != "Verification required" or has_desc:
                state["details"][ckey] = {
                    "v": 3, "loc": j["location"], "text": (text or "")[:8000],
                    "active_status": active_st, "verification_status": ver_st, "last_verified_at": ver_at,
                    "has_description": has_desc, "t": int(time.time()),
                }

        _persist_retained_job(state, company_name or src["key"], src, j)
        if (j.get("score") or 0) >= 70 and j.get("active_status") != "Closed / Expired":
            referral_engine.discover_referrals_for_job(
                company_name or src["key"], j, profile, state, allow_network=allow_referral_network
            )
        j["text_full"] = None


def company_urls(c):
    return list(c.get("urls") or ([c["url"]] if c.get("url") else []))


def is_duplicate_job(state, src_key, company_name, job):
    seen_ids = state["seen"].get(src_key) or {}
    if job["id"] in seen_ids:
        return True
    curl = canonical_url(job.get("url"))
    if curl and curl in state["seen_urls"]:
        return True
    fp = vacancy_fingerprint(company_name, job.get("title"), job.get("location"))
    if fp and not is_multi_location(job.get("location")) and fp in state["seen_vacancies"]:
        return True
    return False


def dedupe_jobs(company_name, jobs):
    """Deduplicate vacancies within a check by canonical URL and (company, title, location)."""
    by_key = {}
    for j in jobs:
        curl = canonical_url(j.get("url")) or j["id"]
        fp = vacancy_fingerprint(company_name, j.get("title"), j.get("location"))
        key = fp if not is_multi_location(j.get("location")) else curl
        prev = by_key.get(key)
        if prev is None or (j.get("score", 0), -(j.get("age_h") or 1e9)) > (prev.get("score", 0), -(prev.get("age_h") or 1e9)):
            by_key[key] = j
    out, seen_urls = [], set()
    for j in by_key.values():
        curl = canonical_url(j.get("url"))
        if curl and curl in seen_urls:
            continue
        if curl:
            seen_urls.add(curl)
        out.append(j)
    return out


def check_source(src, company_name, profile, days, state, only_new, allow_referral_network=True):
    ctx = {
        "days": days,
        "country": country_hint(profile),
        "places": profile.get("locations") or [],
        "india_remote": india_remote_enabled(profile),
        "cache": state,
    }
    try:
        raw = FETCHERS[src["ats"]](src, ctx)
    except Exception as e:
        state.setdefault("source_status", {})[src["key"]] = {
            "status": "fetch_error", "error": str(e), "checked_at": int(time.time()),
        }
        raise
    seen = state["seen"].get(src["key"])
    first = seen is None

    def recent(j, max_days):
        if j["age_h"] is not None:
            return j["age_h"] <= max_days * 24
        # The site doesn't show a date: use when we first saw the job (not on our first look).
        t = None if first else seen.get(j["id"])
        return not first and (t is None or time.time() - t <= max_days * 86400)

    if only_new:
        pool = [] if first else [j for j in raw if not is_duplicate_job(state, src["key"], company_name, j)]
        if src["ats"] not in FULL_BOARD:
            pool = [j for j in pool if recent(j, ALERT_MAX_AGE_DAYS)]
    else:
        pool = [j for j in raw if recent(j, days)]
    cand = [j for j in pool if title_ok(j["title"], profile) and loc_ok(j["location"], profile)]
    enrich(src, cand, profile, state, company_name=company_name, allow_referral_network=allow_referral_network)
    final = [
        j for j in cand
        if years_ok(j, profile) and loc_ok(j["location"], profile) and j.get("active_status") != "Closed / Expired"
    ]
    if only_new and not first:
        final = [j for j in final if not is_duplicate_job(state, src["key"], company_name, j)]
    for j in final:
        j["source_company"] = company_name
    state.setdefault("source_status", {})[src["key"]] = {
        "status": "ok" if final else "no_matches",
        "raw_count": len(raw),
        "matched_count": len(final),
        "checked_at": int(time.time()),
    }
    mark_seen(state, src["key"], raw + final, company_name=company_name)
    return final, first


def check_company(company, profile, days, state, only_new=False, allow_referral_network=True):
    """Checks every job site of a company. Returns (site names, matching jobs,
    whether this was the first look at all of them)."""
    labels, jobs, firsts, errors = [], [], [], []
    for url in company_urls(company):
        try:
            src = detect_source(url)
            found, first = check_source(
                src, company["name"], profile, days, state, only_new,
                allow_referral_network=allow_referral_network,
            )
        except (FetchError, ValueError) as e:
            errors.append(e)
            continue
        labels.append(src["label"])
        firsts.append(first)
        jobs.extend(found)
    if errors and not labels:
        raise errors[0]
    deduped = dedupe_jobs(company["name"], jobs)
    final = sorted(deduped, key=lambda j: (-j.get("score", 0), j["age_h"] if j["age_h"] is not None else 1e9))
    return " + ".join(dict.fromkeys(labels)), final, all(firsts)


# --------------------------------------------------------------------------- #
# LinkedIn: links the student opens while signed in (we don't scrape LinkedIn)
# --------------------------------------------------------------------------- #
def people_links(company, profile):
    q = lambda s: "https://www.linkedin.com/search/results/people/?keywords=" + urllib.parse.quote(s)
    role = profile.get("role_label") or "software engineer"
    region = "India" if country_hint(profile) == "IND" else ((profile.get("locations") or [""])[0])
    links = []
    if profile.get("college"):
        links.append((f"Alumni from {profile['college']}", q(f"{company} {profile['college']}")))
    nice = " ".join(w.upper() if len(w) <= 3 and w not in ("and", "of") else w.capitalize() for w in role.split())
    links.append((f"{nice}s at {company}", q(f"{company} {role} {region}".strip())))
    links.append((f"Recruiters at {company}", q(f"{company} recruiter {region}".strip())))
    return links


# --------------------------------------------------------------------------- #
# Finding a company's job board from its name
# --------------------------------------------------------------------------- #
SUFFIXES = r"\b(inc|incorporated|ltd|limited|llc|llp|pvt|private|corp|corporation|co|company|plc|the|india)\b"


def norm_name(s):
    s = (s or "").lower().replace("&", "and")
    short = re.sub(r"[^a-z0-9]", "", re.sub(SUFFIXES, " ", s))
    return short or re.sub(r"[^a-z0-9]", "", s)


def _refresh_remote_directory():
    if not DIRECTORY_URL:
        return
    try:
        if os.path.exists(REMOTE_DIRECTORY) and time.time() - os.path.getmtime(REMOTE_DIRECTORY) < 86400:
            return
        data = http(DIRECTORY_URL)
        if isinstance(data, dict) and data.get("companies"):
            save_json(REMOTE_DIRECTORY, data)
    except Exception:
        pass


def load_directory():
    _refresh_remote_directory()
    entries = {}
    for path in (os.path.join(HERE, "companies.json"), REMOTE_DIRECTORY):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        for e in data.get("companies") or []:
            if e.get("name"):
                entries[norm_name(e["name"])] = e
    index = {}
    for e in entries.values():
        for n in [e["name"]] + list(e.get("aliases") or []):
            index.setdefault(norm_name(n), e)
    return index


def slug_variants(name):
    words = re.findall(r"[a-z0-9]+", re.sub(SUFFIXES, " ", name.lower().replace("&", "and"))) \
        or re.findall(r"[a-z0-9]+", name.lower())
    out = ["".join(words), "-".join(words)]
    return [s for s in dict.fromkeys(out) if s]


def _probe(ats, slug):
    """Light check: does this board exist, how many jobs, a few examples."""
    try:
        if ats == "greenhouse":
            jobs = http(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs").get("jobs") or []
            sample = [(j.get("title"), (j.get("location") or {}).get("name")) for j in jobs[:3]]
            count, url = len(jobs), f"https://job-boards.greenhouse.io/{slug}"
        elif ats == "lever":
            jobs = http(f"https://api.lever.co/v0/postings/{slug}?mode=json")
            jobs = jobs if isinstance(jobs, list) else []
            sample = [(j.get("text"), (j.get("categories") or {}).get("location")) for j in jobs[:3]]
            count, url = len(jobs), f"https://jobs.lever.co/{slug}"
        elif ats == "ashby":
            jobs = http(f"https://api.ashbyhq.com/posting-api/job-board/{slug}").get("jobs") or []
            sample = [(j.get("title"), j.get("location")) for j in jobs[:3]]
            count, url = len(jobs), f"https://jobs.ashbyhq.com/{slug}"
        else:
            d = http(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=3")
            sample = [(j.get("name"), (j.get("location") or {}).get("city")) for j in d.get("content") or []]
            count, url = d.get("totalFound") or 0, f"https://jobs.smartrecruiters.com/{slug}"
    except FetchError:
        return None
    return {"ats": ats, "url": url, "count": count, "sample": sample} if count else None


def guess_boards(name):
    tasks = [(ats, s) for s in slug_variants(name) for ats in ("greenhouse", "lever", "ashby", "smartrecruiters")]
    with ThreadPoolExecutor(8) as ex:
        hits = [h for h in ex.map(lambda t: _probe(*t), tasks) if h]
    uniq = {h["url"].lower(): h for h in hits}
    return sorted(uniq.values(), key=lambda h: -h["count"])


def resolve_company(name, directory, ask_user=True):
    """Company name -> {"name", "url" (None if we can't read its jobs), "careers"?}."""
    key = norm_name(name)
    entry = directory.get(key)
    if not entry and ask_user:
        close = difflib.get_close_matches(key, list(directory), n=1, cutoff=0.82)
        if close and ask_yes(f"  Did you mean {directory[close[0]]['name']}?", True):
            entry = directory[close[0]]
    if entry:
        c = {"name": entry["name"], "url": entry.get("url"), "careers": entry.get("careers", "")}
        if entry.get("urls"):
            c["urls"] = list(entry["urls"])
        return c
    if not ask_user:
        return None

    print(f"  {name} isn't in the built-in list. Looking for its job board...")
    for hit in guess_boards(name)[:2]:
        print(f"  Found a board on {hit['ats'].title()} with {hit['count']} open jobs, for example:")
        for t, l in hit["sample"]:
            print(f"     - {t}" + (f" ({l})" if l else ""))
        if ask_yes(f"  Is this {name}?", True):
            return {"name": name, "url": hit["url"]}

    print(f"\n  Couldn't find {name} automatically. Open {name}'s careers page, click any job,")
    print("  then click Apply. Copy the link from your browser's address bar and paste it here.")
    link = ask("  Job link (or press Enter to skip)")
    if "." not in link or " " in link.strip():
        print(f"  Skipped. You'll still get LinkedIn links for {name}.")
        return {"name": name, "url": None, "careers": ""}
    try:
        detect_source(link)
        return {"name": name, "url": link}
    except ValueError:
        print(f"  That careers site isn't one this script can read, so it can't check {name}'s jobs.")
        print(f"  You'll still get LinkedIn links for {name}.")
        return {"name": name, "url": None, "careers": link}


# --------------------------------------------------------------------------- #
# Config / state
# --------------------------------------------------------------------------- #
def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def load_config():
    cfg = load_json(CONFIG_PATH, None) or json.loads(json.dumps(DEFAULT_CONFIG))
    for k, v in DEFAULT_CONFIG.items():
        cfg.setdefault(k, json.loads(json.dumps(v)))
    prof = cfg.setdefault("profile", {})
    prof.setdefault("exclude_companies", list(job_intel.DEFAULT_EXCLUDED_COMPANIES))
    cfg["companies"] = [
        c for c in (cfg.get("companies") or [])
        if not job_intel.is_excluded_company(c.get("name"), prof)
    ]
    return cfg


def load_state():
    st = load_json(STATE_PATH, {})
    st.setdefault("seen", {})
    st.setdefault("seen_urls", {})
    st.setdefault("seen_vacancies", {})
    st.setdefault("details", {})
    st.setdefault("alerts", [])
    st.setdefault("rate_limits", {})
    st.setdefault("jobs", {})
    st.setdefault("applications", {})
    st.setdefault("outreach", {})
    st.setdefault("referrals_by_job", {})
    st.setdefault("source_status", {})
    now = int(time.time())
    for a in st["alerts"]:
        j = a.get("job") or {}
        curl = canonical_url(j.get("url"))
        if curl:
            st["seen_urls"].setdefault(curl, now)
        fp = vacancy_fingerprint(a.get("company") or "", j.get("title"), j.get("location"))
        if fp and not is_multi_location(j.get("location")):
            st["seen_vacancies"].setdefault(fp, now)
    bind_rate_limits(st)
    return st


def mark_seen(state, key, jobs, company_name=""):
    now = int(time.time())
    seen = state["seen"].setdefault(key, {})
    for j in jobs:
        seen.setdefault(j["id"], now)
        curl = canonical_url(j.get("url"))
        if curl:
            state["seen_urls"].setdefault(curl, now)
        if company_name and not is_multi_location(j.get("location")):
            fp = vacancy_fingerprint(company_name, j.get("title"), j.get("location"))
            if fp:
                state["seen_vacancies"].setdefault(fp, now)


def _prune_ts_map(mapping, cutoff, cap=15000):
    if len(mapping) > cap or any(t < cutoff for t in mapping.values()):
        keep = sorted(((t, k) for k, t in mapping.items() if t >= cutoff), reverse=True)[:cap]
        return {k: t for t, k in keep}
    return mapping


def save_state(state):
    cutoff = time.time() - 120 * 86400
    for key, ids in state["seen"].items():
        state["seen"][key] = _prune_ts_map(ids, cutoff, cap=6000)
    state["seen_urls"] = _prune_ts_map(state.get("seen_urls") or {}, cutoff)
    state["seen_vacancies"] = _prune_ts_map(state.get("seen_vacancies") or {}, cutoff)
    now = time.time()
    state["rate_limits"] = {k: v for k, v in (state.get("rate_limits") or {}).items() if v.get("until", 0) > now}
    det_cut = time.time() - 60 * 86400
    state["details"] = {k: v for k, v in state["details"].items() if v.get("t", 0) >= det_cut}
    state["alerts"] = state["alerts"][-300:]
    save_json(STATE_PATH, state)


def split_names(items):
    joined = " ".join(items)
    names = joined.split(",") if "," in joined else items
    return [n.strip() for n in names if n.strip()]


# --------------------------------------------------------------------------- #
# Notifications
# --------------------------------------------------------------------------- #
def notify_desktop(title, msg):
    system = platform.system()
    try:
        if system == "Darwin":
            esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.run(["osascript", "-e", f'display notification "{esc(msg)}" with title '
                                               f'"{esc(title)}" sound name "Glass"'],
                           check=False, timeout=10, capture_output=True)
        elif system == "Windows":
            esc = lambda s: s.replace("'", "''")
            ps = ("Add-Type -AssemblyName System.Windows.Forms;"
                  "$n=New-Object System.Windows.Forms.NotifyIcon;"
                  "$n.Icon=[System.Drawing.SystemIcons]::Information;"
                  f"$n.BalloonTipTitle='{esc(title)}';$n.BalloonTipText='{esc(msg)}';"
                  "$n.Visible=$true;$n.ShowBalloonTip(10000);Start-Sleep -Seconds 8;$n.Dispose()")
            subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                           check=False, timeout=30, capture_output=True, **_no_window())
        else:
            subprocess.run(["notify-send", title, msg], check=False, timeout=10, capture_output=True)
    except Exception as e:
        log(f"(desktop notification failed: {e})")


def _ascii(s):
    return s.encode("ascii", "ignore").decode()


def notify_ntfy(topic, title, msg, url, actions=()):
    headers = {"Title": _ascii(title), "Click": url, "Tags": "briefcase", "User-Agent": UA}
    if actions:
        headers["Actions"] = "; ".join(f"view, {_ascii(label)[:40]}, {link}" for label, link in actions[:2])
    req = urllib.request.Request(f"https://ntfy.sh/{urllib.parse.quote(topic)}",
                                 data=msg.encode("utf-8"), headers=headers, method="POST")
    urllib.request.urlopen(req, timeout=TIMEOUT).read()


def notify_telegram(token, chat_id, text):
    body = urllib.parse.urlencode({"chat_id": chat_id, "text": text,
                                   "disable_web_page_preview": "true"}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage",
                           data=body, timeout=TIMEOUT).read()


def send_alerts(cfg, company, jobs, people):
    n = cfg.get("notify") or {}
    if n.get("desktop", True):
        first = jobs[0]
        more = f" (+{len(jobs) - 1} more)" if len(jobs) > 1 else ""
        notify_desktop(f"New job at {company}", f"{first['title']}{more}. Open alerts.html for links.")
    for j in jobs[:5]:
        msg = f"{j['title']}\n{j['location']}".strip()
        if n.get("ntfy_topic"):
            try:
                notify_ntfy(n["ntfy_topic"], f"New job at {company}", msg, j["url"], people[:2])
            except Exception as e:
                log(f"(ntfy failed: {e})")
        if n.get("telegram_bot_token") and n.get("telegram_chat_id"):
            try:
                ppl = "\n".join(f"{label}: {link}" for label, link in people)
                notify_telegram(n["telegram_bot_token"], n["telegram_chat_id"],
                                f"New job at {company}\n{msg}\nApply: {j['url']}\n\n{ppl}")
            except Exception as e:
                log(f"(telegram failed: {e})")


# --------------------------------------------------------------------------- #
# Output: terminal + an HTML page with clickable links
# --------------------------------------------------------------------------- #
CSS = """
body{font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
     margin:0;background:#f5f6f8;color:#1c2330}
main{max-width:920px;margin:0 auto;padding:28px 16px 64px}
h1{font-size:22px;margin:0 0 4px}.sub{color:#5a6374;margin:0 0 18px}
h2.group{font-size:18px;margin:24px 0 10px;padding-bottom:6px;border-bottom:2px solid #d7dde6}
section{background:#fff;border:1px solid #e1e5ea;border-radius:10px;padding:16px 18px;margin:0 0 14px}
h2{font-size:17px;margin:0 0 8px}h2 small{font-weight:400;color:#5a6374;font-size:13px}
.job{border-top:1px solid #edf0f3;padding:12px 0}.job:first-of-type{border-top:0;padding-top:2px}
.t{font-weight:600}.meta{color:#495264;font-size:13px;margin-top:3px}.url{font-size:12px;color:#5a6374;word-break:break-all;margin-top:2px}
.tag{display:inline-block;border-radius:4px;padding:1px 7px;font-size:12px;margin-left:6px;background:#e6f2ea;color:#1d6a3a}
.tag.y{background:#fbefdf;color:#86500f}.tag.s{background:#e7f0fd;color:#184a99}.tag.r{background:#efe8fc;color:#5a2ca0}
a.b{display:inline-block;margin:6px 8px 0 0;padding:4px 11px;border-radius:6px;border:1px solid #c8d0db;
    text-decoration:none;color:#1c2330;font-size:13px}
a.b.apply{background:#1d5dbd;border-color:#1d5dbd;color:#fff}
.people{margin-top:10px;padding-top:8px;border-top:1px dashed #e1e5ea;font-size:13px;color:#5a6374}
.none{color:#5a6374;font-size:14px}.err{color:#a3332b;font-size:14px}
details{margin-top:8px}summary{cursor:pointer;color:#5a6374}
"""


def _job_html(j, profile, company_name=""):
    e = html.escape
    src_company = j.get("source_company") or company_name
    score = j.get("score")
    basis = j.get("score_basis") or "title"
    tags = f'<span class="tag">{e(age_label(j))}</span>'
    if score is not None:
        tags += f'<span class="tag s">Score: {score}/100 ({e(basis)})</span>'
    if j.get("bucket") == "india_remote":
        tags += '<span class="tag r">India-Remote</span>'
    exp_text = j.get("exp_text") or (f'{j["min_years"]}+ years' if j.get("min_years") is not None else "Not specified")
    if j.get("needs_manual_review"):
        tags += f'<span class="tag y">Manual review: {e(exp_text)}</span>'
    else:
        cls = "tag" if years_ok(j, profile) else "tag y"
        tags += f'<span class="{cls}">Exp: {e(exp_text)}</span>'
    posted = j.get("posted_date") or age_label(j)
    skills = ", ".join(j.get("matched_skills") or []) or "None matched yet"
    return (
        f'<div class="job"><div class="t">{e(j["title"])}{tags}</div>'
        f'<div class="meta"><strong>Company:</strong> {e(src_company)} &middot; '
        f'<strong>Location:</strong> {e(j["location"] or "Location not shown")} &middot; '
        f'<strong>Posted:</strong> {e(posted)}</div>'
        f'<div class="meta"><strong>Experience:</strong> {e(exp_text)}'
        f'{" (Flagged for manual review)" if j.get("needs_manual_review") else ""} &middot; '
        f'<strong>Matched skills:</strong> {e(skills)}</div>'
        f'<div class="url"><strong>Direct URL:</strong> <a href="{e(j["url"])}" target="_blank" rel="noopener">{e(j["url"])}</a></div>'
        f'<a class="b apply" href="{e(j["url"])}" target="_blank" rel="noopener">Apply</a></div>'
    )


def _people_html(people):
    e = html.escape
    links = "".join(f'<a class="b" href="{e(u)}" target="_blank" rel="noopener">{e(l)}</a>' for l, u in people)
    return f'<div class="people">Ask for a referral (opens LinkedIn):<br>{links}</div>'


def _render_bucket_section(parts, heading, blocks, bucket, profile):
    e = html.escape
    matched_blocks = []
    for b in blocks:
        jobs = [j for j in b["jobs"] if (j.get("bucket") or "primary") == bucket]
        if jobs:
            matched_blocks.append((b, jobs))
    total = sum(len(jobs) for _, jobs in matched_blocks)
    parts.append(f"<h2 class='group'>{e(heading)} <small>({total} job(s))</small></h2>")
    if not matched_blocks:
        parts.append("<section><div class='none'>No matching jobs in this section for this period.</div></section>")
        return
    for b, jobs in matched_blocks:
        parts.append(f"<section><h2>{e(b['name'])} <small>{len(jobs)} job(s) &middot; {e(b.get('label', ''))}</small></h2>")
        parts += [_job_html(j, profile, b["name"]) for j in jobs]
        parts.append(_people_html(b["people"]) + "</section>")


def write_results_html(path, heading, subtitle, blocks, profile, split_sections=True, state=None):
    st = state if state is not None else load_state()
    dashboard_ui.write_dashboard_file(path, st, profile, heading, subtitle, blocks=blocks)


def write_alerts_html(state, profile):
    by_company = []
    for a in reversed(state["alerts"]):
        job = dict(a["job"])
        job.setdefault("source_company", a["company"])
        by_company.append({"name": f"{a['company']} - {a['when']}", "label": "",
                           "jobs": [job], "people": [tuple(p) for p in a["people"]]})
    dashboard_ui.write_dashboard_file(
        ALERTS_HTML, state, profile, "New job alerts",
        "Newest first. Click Apply as early as you can.",
        blocks=by_company or [{"name": "No alerts yet", "jobs": [], "people": []}],
    )


def _pid_alive(pid):
    try:
        pid = int(pid)
        if pid <= 0:
            return False
        if platform.system() == "Windows":
            r = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                capture_output=True, text=True, timeout=5, **_no_window(),
            )
            return str(pid) in (r.stdout or "")
        os.kill(pid, 0)
        return True
    except Exception:
        return False


class RunLock:
    """Prevent overlapping job scans across scheduled runs and manual refreshes."""

    def __init__(self, path=None):
        self.path = path or os.path.join(DATA_DIR, "run.lock")
        self.acquired = False

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        if os.path.exists(self.path):
            info = load_json(self.path, {})
            pid = info.get("pid")
            started = info.get("started", 0)
            if pid and (time.time() - started < 1800) and _pid_alive(pid):
                return self
        save_json(self.path, {"pid": os.getpid(), "started": int(time.time())})
        self.acquired = True
        return self

    def __exit__(self, *args):
        if self.acquired and os.path.exists(self.path):
            try:
                os.remove(self.path)
            except OSError:
                pass


def build_blocks_from_state(state, profile, companies=None):
    """Build dashboard company blocks from retained state without making network calls."""
    retained = list((state.get("jobs") or {}).values())
    by_comp = {}
    for j in retained:
        if j.get("active_status") == "Closed / Expired":
            continue
        by_comp.setdefault(norm_name(j.get("source_company") or ""), []).append(j)
    blocks = []
    seen_c = set()
    for c in (companies or []):
        cname = c["name"]
        seen_c.add(norm_name(cname))
        jobs = sorted(by_comp.get(norm_name(cname), []), key=lambda x: (-x.get("score", 0), x.get("posted_date", "")))
        b = {"name": cname, "jobs": jobs, "people": people_links(cname, profile)}
        urls = company_urls(c)
        if not urls:
            b.update(unsupported=True, careers=c.get("careers", ""))
        else:
            src_info = {}
            for u in urls:
                try:
                    src_key = detect_source(u)["key"]
                    src_info = (state.get("source_status") or {}).get(src_key) or {}
                    if src_info:
                        break
                except ValueError:
                    pass
            if src_info.get("status") == "fetch_error" and not jobs:
                b["error"] = src_info.get("error") or "Source check error"
            b["label"] = jobs[0].get("ats", "") if jobs else ""
        blocks.append(b)
    for k, jobs in by_comp.items():
        if k not in seen_c and jobs:
            cname = jobs[0].get("source_company") or k
            blocks.append({"name": cname, "jobs": jobs, "label": jobs[0].get("ats", ""), "people": people_links(cname, profile)})
    return blocks


def print_block(b, show_empty, bucket=None):
    jobs = [j for j in b["jobs"] if bucket is None or (j.get("bucket") or "primary") == bucket]
    if not jobs and not show_empty:
        return
    print(f"\n== {b['name']} ==  " + (f"{len(jobs)} job(s)" if jobs else
                                      ("could not check" if b.get("error") else
                                       "can't read this careers site" if b.get("unsupported") else
                                       "no matching jobs")))
    if b.get("error"):
        print(f"   {b['error']}")
    if (b.get("unsupported") or b.get("error")) and b.get("careers"):
        print(f"   Careers page: {b['careers']}")
    for j in jobs:
        exp = j.get("exp_text") or (f"{j['min_years']}+ yrs" if j.get("min_years") is not None else "Not specified")
        review = " [MANUAL REVIEW]" if j.get("needs_manual_review") else ""
        score = f"Score: {j['score']}/100" if j.get("score") is not None else ""
        posted = j.get("posted_date") or age_label(j)
        skills = ", ".join(j.get("matched_skills") or []) or "none"
        print(f" * {j['title']}  [{score}]")
        print(f"   Company: {j.get('source_company') or b['name']}  |  Location: {j['location'] or 'Location not shown'}")
        print(f"   Posted: {posted}  |  Experience: {exp}{review}  |  Skills: {skills}")
        print(f"   Apply: {j['url']}")
    print("   Ask for a referral (LinkedIn):")
    for label, url in b["people"]:
        print(f"     {label}: {url}")


def open_file(path):
    try:
        webbrowser.open(pathlib.Path(path).resolve().as_uri())
    except Exception:
        pass


def run_checks(companies, profile, days, state, progress=True, allow_referral_network=True):
    blocks = []
    for c in companies:
        if job_intel.is_excluded_company(c.get("name"), profile):
            continue
        b = {"name": c["name"], "jobs": [], "people": people_links(c["name"], profile)}
        urls = company_urls(c)
        if not urls:
            b.update(unsupported=True, careers=c.get("careers", ""))
            blocks.append(b)
            continue
        if progress:
            print(f"Checking {c['name']}...", end="", flush=True)
        try:
            label, jobs, _ = check_company(
                c, profile, days, state, allow_referral_network=allow_referral_network
            )
            b.update(jobs=jobs, label=label)
            if progress:
                print(f" {len(jobs)} matching job(s)")
        except (FetchError, ValueError) as e:
            b.update(error=str(e), careers=c.get("careers") or urls[0])
            if progress:
                print(" couldn't check")
        blocks.append(b)
    return blocks


def describe_profile(profile, days):
    level = LEVELS.get(profile.get("level") or "any", LEVELS["any"])["label"]
    where = ", ".join(profile.get("locations") or []) or "anywhere"
    if india_remote_enabled(profile):
        where += " + India-wide Remote"
    period = "the last 24 hours" if days == 1 else f"the last {days} days"
    return f"{profile.get('role_label', 'Jobs').title()} roles, {level.lower()}, in {where}, posted in {period}."


def _print_grouped_results(blocks, profile, show_empty=False):
    locs_label = ", ".join(profile.get("locations") or []) or "Primary Location"
    print(f"\n=== {locs_label} Jobs ===")
    any_primary = False
    for b in blocks:
        if any((j.get("bucket") or "primary") == "primary" for j in b["jobs"]):
            any_primary = True
        print_block(b, show_empty=False, bucket="primary")
    if not any_primary:
        print("  (none)")
    if india_remote_enabled(profile):
        print("\n=== India-Wide Remote Jobs ===")
        any_remote = False
        for b in blocks:
            if any(j.get("bucket") == "india_remote" for j in b["jobs"]):
                any_remote = True
            print_block(b, show_empty=False, bucket="india_remote")
        if not any_remote:
            print("  (none)")
    if show_empty:
        for b in blocks:
            if not b["jobs"]:
                print_block(b, show_empty=True)


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
def cmd_today(args, cfg):
    if not cfg["companies"]:
        print("You're not watching any companies yet. Add some with:  add Google, Amazon, Stripe")
        return
    with RunLock() as lock:
        if not lock.acquired:
            print("Another Job Alert scan is already running. Try again in a moment.")
            return
        state = load_state()
        days = max(1, getattr(args, "days", 1) or 1)
        blocks = run_checks(cfg["companies"], cfg["profile"], days, state)
        save_state(state)
    total = sum(len(b["jobs"]) for b in blocks)
    _print_grouped_results(blocks, cfg["profile"], show_empty=False)
    print(f"\n{total} matching job(s). {describe_profile(cfg['profile'], days)}")
    if total == 0:
        print("Nothing new yet. Try  today --days 7  to see the past week.")
    write_results_html(RESULTS_HTML, "Job Intelligence & Referral Dashboard", describe_profile(cfg["profile"], days), blocks, cfg["profile"], state=state)
    print(f"Clickable version: {RESULTS_HTML}")
    if not getattr(args, "no_open", False):
        open_file(RESULTS_HTML)


def cmd_search(args, cfg):
    profile = dict(cfg.get("profile") or {})
    if args.role:
        profile["roles"] = [r.strip() for r in args.role.split(",") if r.strip()]
        profile["role_label"] = profile["roles"][0]
    if args.exp:
        profile["level"] = parse_level(args.exp) or profile.get("level", "any")
    if args.loc:
        profile["locations"] = parse_locations(args.loc)
    profile.setdefault("locations", ["india"])
    profile.setdefault("roles", ROLE_PRESETS[0][1])
    profile.setdefault("role_label", ROLE_PRESETS[0][2])
    profile.setdefault("level", "any")
    directory = load_directory()
    companies = []
    for name in split_names(args.company):
        if job_intel.is_excluded_company(name, profile):
            print(f"{name}: excluded by profile settings.")
            continue
        known = next((c for c in cfg["companies"] if norm_name(c["name"]) == norm_name(name)), None)
        c = known or resolve_company(name, directory, ask_user=interactive())
        if c is None:
            print(f"{name}: not in the built-in list. Run this in a terminal to set it up.")
            continue
        companies.append(c)
    if not companies:
        return
    state = load_state()
    days = max(1, args.days)
    blocks = run_checks(companies, profile, days, state)
    save_state(state)
    _print_grouped_results(blocks, profile, show_empty=True)
    print(f"\n{describe_profile(profile, days)}")
    if not any(b["jobs"] for b in blocks):
        print("Nothing in that period. Try  --days 7  to see the past week.")
    write_results_html(RESULTS_HTML, "Search results", describe_profile(profile, days), blocks, profile, state=state)
    print(f"Clickable version: {RESULTS_HTML}")
    if not args.no_open:
        open_file(RESULTS_HTML)
    new = [c for c in companies if norm_name(c["name"]) not in {norm_name(x["name"]) for x in cfg["companies"]}]
    if new and cfg.get("profile") and interactive():
        names = ", ".join(c["name"] for c in new)
        if ask_yes(f"\nWatch {names} for new jobs from now on?", True):
            cfg["companies"] += new
            save_json(CONFIG_PATH, cfg)
            print("Added.")


def cmd_run(args, cfg):
    if not cfg["companies"]:
        log("No companies to check. Run setup first.")
        return
    with RunLock() as lock:
        if not lock.acquired:
            log("Skipping scheduled scan: previous scan is still running.")
            return
        state = load_state()
        profile = cfg["profile"]
        found = 0
        for c in cfg["companies"]:
            if job_intel.is_excluded_company(c.get("name"), profile) or not company_urls(c):
                continue
            try:
                _, new, first = check_company(c, profile, ALERT_MAX_AGE_DAYS, state, only_new=True, allow_referral_network=True)
            except (FetchError, ValueError) as e:
                log(f"{c['name']}: couldn't check ({e})")
                save_state(state)
                continue
            if first:
                log(f"{c['name']}: started watching. You'll be alerted about jobs posted from now on.")
                save_state(state)
                continue
            log(f"{c['name']}: {len(new)} new matching job(s)")
            if new:
                people = people_links(c["name"], profile)
                when = datetime.now().strftime("%d %b, %I:%M %p")
                for j in new:
                    log(f"  NEW [{j.get('score', 0)}/100] {j['title']} | {j['location']} | {j['url']}")
                    state["alerts"].append({"company": c["name"], "when": when, "job": j, "people": people})
                write_alerts_html(state, profile)
                send_alerts(cfg, c["name"], new, people)
                found += len(new)
            save_state(state)
        blocks = build_blocks_from_state(state, profile, cfg["companies"])
        write_results_html(
            RESULTS_HTML, "Job Intelligence & Referral Dashboard",
            f"Last background check: {datetime.now().strftime('%Y-%m-%d %H:%M')}.",
            blocks, profile, state=state,
        )
        save_state(state)
        return found


def cmd_dashboard(args, cfg):
    state = load_state()
    blocks = build_blocks_from_state(state, cfg["profile"], cfg["companies"])
    write_results_html(
        RESULTS_HTML, "Job Intelligence & Referral Dashboard",
        "Generated from retained local job & referral state.",
        blocks, cfg["profile"], state=state,
    )
    print(f"Dashboard updated: {RESULTS_HTML}")
    if not getattr(args, "no_open", False):
        open_file(RESULTS_HTML)


def cmd_serve(args, cfg):
    port = int(getattr(args, "port", 8765) or 8765)

    def _refresh():
        c = load_config()
        st = load_state()
        with RunLock() as lock:
            if not lock.acquired:
                raise RuntimeError("Another scan is already running")
            run_checks(c["companies"], c["profile"], 7, st, progress=False)
            save_state(st)

    dashboard_ui.serve_dashboard(
        port,
        load_state_fn=load_state,
        save_state_fn=save_state,
        load_config_fn=load_config,
        build_blocks_fn=lambda st, prof: build_blocks_from_state(st, prof, load_config().get("companies")),
        refresh_fn=_refresh,
    )


def cmd_track(args, cfg):
    state = load_state()
    ok = dashboard_ui.update_application(
        state,
        args.job_key,
        status=args.status,
        application_date=args.date,
        contact=args.contact,
        follow_up_date=args.followup,
        notes=args.notes,
    )
    if not ok:
        print(f"Unknown job_key '{args.job_key}'. Known keys:")
        for k in list((state.get("applications") or {}).keys())[:10]:
            print(f"  {k}")
        return
    save_state(state)
    blocks = build_blocks_from_state(state, cfg["profile"], cfg["companies"])
    write_results_html(
        RESULTS_HTML, "Job Intelligence & Referral Dashboard",
        "Updated Application Tracker.", blocks, cfg["profile"], state=state,
    )
    print(f"Updated application '{args.job_key}' -> {state['applications'][args.job_key]}")


def cmd_outreach(args, cfg):
    state = load_state()
    ok = dashboard_ui.update_outreach(
        state,
        args.contact_id,
        status=args.status,
        notes=args.notes,
    )
    if not ok:
        print(f"Unknown contact_id '{args.contact_id}'. Known contacts:")
        for k in list((state.get("outreach") or {}).keys())[:10]:
            print(f"  {k}")
        return
    save_state(state)
    blocks = build_blocks_from_state(state, cfg["profile"], cfg["companies"])
    write_results_html(
        RESULTS_HTML, "Job Intelligence & Referral Dashboard",
        "Updated Outreach Tracker.", blocks, cfg["profile"], state=state,
    )
    print(f"Updated outreach '{args.contact_id}' -> {state['outreach'][args.contact_id]}")


def cmd_watch(args, cfg):
    mins = max(10, int(cfg.get("check_every_minutes", 30)))
    print(f"Checking every {mins} minutes. Keep this window open (Ctrl+C to stop).")
    while True:
        cmd_run(args, load_config())
        time.sleep(mins * 60)


def parse_level(s):
    s = (s or "").strip().lower()
    if s.isdigit() and 1 <= int(s) <= len(LEVEL_ORDER):
        return LEVEL_ORDER[int(s) - 1]
    aliases = {"internship": "intern", "fresh": "fresher", "0": "fresher", "0-1": "fresher",
               "new grad": "fresher", "1": "1-3", "2": "1-3", "3": "3-6", "6": "6+", "senior": "6+"}
    return s if s in LEVELS else aliases.get(s)


def parse_locations(s):
    locs = [l.strip() for l in (s or "").split(",") if l.strip()]
    return [] if any(l.lower() in ("any", "anywhere", "all", "worldwide") for l in locs) else locs


def parse_roles(ans):
    picks = [x.strip() for x in ans.split(",") if x.strip()]
    if picks and all(x.isdigit() and 1 <= int(x) <= len(ROLE_PRESETS) for x in picks):
        roles, label = [], ROLE_PRESETS[int(picks[0]) - 1][2]
        for x in picks:
            roles += ROLE_PRESETS[int(x) - 1][1]
        return list(dict.fromkeys(roles)), label
    return picks, (picks[0] if picks else "software engineer")


def add_companies(names, cfg):
    directory = load_directory()
    have = {norm_name(c["name"]) for c in cfg["companies"]}
    for name in names:
        if job_intel.is_excluded_company(name, cfg.get("profile") or {}):
            print(f"  {name}: excluded by profile settings")
            continue
        if norm_name(name) in have:
            print(f"  {name}: already watching")
            continue
        c = resolve_company(name, directory, ask_user=interactive())
        if not c:
            print(f"  {name}: not in the built-in list. Run  find \"{name}\"  to look for its job board.")
            continue
        cfg["companies"].append(c)
        have.add(norm_name(c["name"]))
        status = (f"OK ({detect_source(company_urls(c)[0])['label']})" if company_urls(c)
                  else "LinkedIn links only (its careers site isn't supported)")
        print(f"  {c['name']}: {status}")
    save_json(CONFIG_PATH, cfg)


def cmd_add(args, cfg):
    if not args.url:
        add_companies(split_names(args.company), cfg)
        return
    # One company with a link the student gave (any job page from its careers site).
    name = " ".join(args.company).strip(" ,")
    try:
        src = detect_source(args.url)
        c = {"name": name, "url": args.url.strip()}
    except ValueError as e:
        print(f"  {e}")
        print(f"  Saved {name} with LinkedIn links only; the script can't read that careers site.")
        c = {"name": name, "url": None, "careers": args.url.strip()}
        src = None
    if src:
        try:
            jobs = FETCHERS[src["ats"]](src, {"days": 1, "country": country_hint(cfg.get("profile") or {}),
                                             "places": (cfg.get("profile") or {}).get("locations") or []})
            print(f"  {name}: OK ({src['label']}), the link works ({len(jobs)} jobs read).")
        except FetchError as e:
            print(f"  {name}: saved, but checking the link failed right now ({e}).")
    cfg["companies"] = [x for x in cfg["companies"] if norm_name(x["name"]) != norm_name(name)] + [c]
    save_json(CONFIG_PATH, cfg)


def cmd_find(args, cfg):
    """Look a company up without changing anything; prints what to run next."""
    directory = load_directory()
    for name in split_names(args.company):
        e = directory.get(norm_name(name))
        if e:
            if company_urls(e):
                print(f"{name}: built in as {e['name']} ({detect_source(company_urls(e)[0])['label']}). "
                      f"Add it with:  add \"{e['name']}\"")
            else:
                print(f"{name}: built in as {e['name']}, but its careers site can't be read "
                      f"({e.get('careers') or 'no link'}). Adding it still gives LinkedIn links:  add \"{e['name']}\"")
            continue
        close = difflib.get_close_matches(norm_name(name), list(directory), n=3, cutoff=0.75)
        if close:
            print(f"{name}: not built in. Did you mean: {', '.join(directory[c]['name'] for c in close)}?")
        hits = guess_boards(name)
        if not hits:
            print(f"{name}: no job board found automatically. Get one job link from {name}'s careers "
                  f"site (click a job, then Apply), then run:  add \"{name}\" --url \"<link>\"")
        for h in hits[:3]:
            print(f"{name}: possible match on {h['ats'].title()} with {h['count']} open jobs, for example:")
            for t, l in h["sample"]:
                print(f"    - {t}" + (f" ({l})" if l else ""))
            print(f"  It may be a different company with the same name. If it's right:  "
                  f"add \"{name}\" --url {h['url']}")


def cmd_remove(args, cfg):
    gone = {norm_name(n) for n in split_names(args.company)}
    before = len(cfg["companies"])
    cfg["companies"] = [c for c in cfg["companies"] if norm_name(c["name"]) not in gone]
    save_json(CONFIG_PATH, cfg)
    print(f"Removed {before - len(cfg['companies'])} compan{'y' if before - len(cfg['companies']) == 1 else 'ies'}.")


def cmd_companies(args, cfg):
    if not cfg["companies"]:
        print("No companies yet. Add some with:  add Google, Amazon, Stripe")
    for c in cfg["companies"]:
        how = detect_source(company_urls(c)[0])["label"] if company_urls(c) else "LinkedIn links only"
        print(f"  {c['name']:30} {how}")


SETUP_FLAGS = ("role", "exp", "loc", "college", "companies", "background")


def setup_from_flags(args, cfg):
    """Setup in one line (for scripts and AI assistants), e.g.
    setup --role 1 --exp fresher --loc india --college "NIT Trichy" --companies "Google, Amazon" --background yes"""
    p = dict(cfg.get("profile") or {})
    if args.role:
        p["roles"], p["role_label"] = parse_roles(args.role)
    if args.exp:
        level = parse_level(args.exp)
        if not level:
            print(f"Unknown --exp '{args.exp}'. Use one of: {', '.join(LEVEL_ORDER)}")
            return False
        p["level"] = level
    if args.loc is not None:
        p["locations"] = parse_locations(args.loc)
    if args.college is not None:
        p["college"] = args.college.strip()
    p.setdefault("roles", ROLE_PRESETS[0][1])
    p.setdefault("role_label", ROLE_PRESETS[0][2])
    p.setdefault("level", "fresher")
    p.setdefault("locations", ["india"])
    p.setdefault("college", "")
    p.setdefault("india_remote", country_hint(p) == "IND")
    p.setdefault("skills", list(DEFAULT_SKILLS))
    cfg["profile"] = p
    save_json(CONFIG_PATH, cfg)
    level = LEVELS.get(p["level"], LEVELS["any"])["label"]
    print(f"Saved: {p['role_label']} roles, {level}, in {', '.join(p['locations']) or 'anywhere'}"
          + (f", college {p['college']}." if p["college"] else "."))
    if args.companies:
        add_companies(split_names([args.companies]), cfg)
    if args.background == "yes":
        if cfg["companies"]:
            cmd_install(args, cfg)
        else:
            print("Background checks not set up: add companies first.")
    return True


def cmd_setup(args, cfg):
    if any(getattr(args, k, None) is not None for k in SETUP_FLAGS):
        if setup_from_flags(args, cfg) and cfg["companies"]:
            print("\nHere's what was posted recently:\n")
            args.days = 1
            args.no_open = getattr(args, "no_open", False)
            cmd_today(args, cfg)
        return
    p = cfg.get("profile") or {}
    print("\nJob Alert setup. Press Enter to accept the answer in [brackets].\n")
    print("1) What kind of role do you want?")
    for i, (label, _, _) in enumerate(ROLE_PRESETS, 1):
        print(f"   {i}. {label}")
    roles, label = parse_roles(ask("   Pick numbers (e.g. 1 or 1,2) or type your own keywords", "1"))
    print("\n2) How much work experience do you have?")
    for i, key in enumerate(LEVEL_ORDER, 1):
        print(f"   {i}. {LEVELS[key]['label']}")
    default_level = str(LEVEL_ORDER.index(p["level"]) + 1) if p.get("level") in LEVEL_ORDER else "2"
    level = None
    while not level:
        level = parse_level(ask("   Pick a number", default_level))
    print("\n3) Where? Type cities separated by commas, e.g. bangalore, hyderabad, remote.")
    print("   'india' means anywhere in India.")
    locs = ask("   Locations", ", ".join(p.get("locations") or ["india"]))
    locations = parse_locations(locs)
    print("\n4) Your college name, to find alumni who work there (optional).")
    college = ask("   College", p.get("college", ""))
    cfg["profile"] = {"roles": roles, "role_label": label, "level": level,
                      "locations": locations, "college": college}
    save_json(CONFIG_PATH, cfg)

    print("\n5) Which companies? Separate with commas, e.g. Google, Amazon, NVIDIA, Stripe")
    have = ", ".join(c["name"] for c in cfg["companies"])
    if have:
        print(f"   You already watch: {have}")
    names = ask("   Companies to add")
    if names:
        add_companies(split_names([names]), cfg)

    n = cfg["notify"]
    if not n.get("ntfy_topic") and ask_yes("\n6) Also get alerts on your phone? (uses the free ntfy app)", False):
        n["ntfy_topic"] = "jobs-" + "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(12))
        save_json(CONFIG_PATH, cfg)
        print("   Install 'ntfy' from the App Store or Play Store, tap +, and subscribe to:")
        print(f"      {n['ntfy_topic']}")
        input("   Press Enter once you've subscribed, and I'll send a test alert...")
        try:
            notify_ntfy(n["ntfy_topic"], "Job Alert is set up", "You'll get new jobs here.", "https://ntfy.sh")
        except Exception as e:
            print(f"   (couldn't send the test: {e})")

    if cfg["companies"] and ask_yes("\n7) Check every 30 minutes in the background and alert you about new jobs?", True):
        cmd_install(args, cfg)

    print("\nAll set. Here's what was posted recently:\n")
    args.days = getattr(args, "days", 1) or 1
    args.no_open = getattr(args, "no_open", False)
    cmd_today(args, cfg)
    print("\nNext time, just run the script again to see today's jobs.")


# --------------------------------------------------------------------------- #
# Background checks (launchd on Mac, Task Scheduler on Windows, cron on Linux).
# The script is copied to the data folder so it keeps working if the
# downloaded folder is moved, and so macOS lets the background job read it.
# --------------------------------------------------------------------------- #
PLIST = os.path.expanduser("~/Library/LaunchAgents/com.jobalert.check.plist")
TASK = "JobAlert"


def cmd_install(args, cfg):
    app = os.path.join(DATA_DIR, "app")
    os.makedirs(app, exist_ok=True)
    script = os.path.join(app, "job_alert.py")
    if os.path.abspath(__file__) != script:
        for fname in ("job_alert.py", "job_intel.py", "referral_engine.py", "dashboard_ui.py", "companies.json"):
            src_f = os.path.join(HERE, fname)
            if os.path.exists(src_f):
                shutil.copy2(src_f, os.path.join(app, fname))
    mins = max(10, int(cfg.get("check_every_minutes", 360)))
    system = platform.system()
    # A stable path (e.g. /opt/homebrew/bin/python3) survives Python upgrades better.
    py = sys.executable if system == "Windows" else (shutil.which("python3") or sys.executable)
    if system == "Darwin":
        plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.jobalert.check</string>
  <key>ProgramArguments</key><array>
    <string>{html.escape(py)}</string><string>{html.escape(script)}</string><string>run</string>
  </array>
  <key>StartInterval</key><integer>{mins * 60}</integer>
  <key>RunAtLoad</key><false/>
  <key>WorkingDirectory</key><string>{html.escape(app)}</string>
  <key>StandardOutPath</key><string>{html.escape(os.path.join(DATA_DIR, 'background.txt'))}</string>
  <key>StandardErrorPath</key><string>{html.escape(os.path.join(DATA_DIR, 'background.txt'))}</string>
</dict></plist>
"""
        os.makedirs(os.path.dirname(PLIST), exist_ok=True)
        subprocess.run(["launchctl", "unload", PLIST], capture_output=True)
        with open(PLIST, "w", encoding="utf-8") as f:
            f.write(plist)
        r = subprocess.run(["launchctl", "load", "-w", PLIST], capture_output=True, text=True)
        ok = r.returncode == 0
    elif system == "Windows":
        pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
        exe = pyw if os.path.exists(pyw) else py
        if mins >= 120:
            # Schedule every 6 hours during daytime in Asia/Kolkata: 09:00, 15:00, 21:00
            cmd = [
                "schtasks", "/Create", "/F", "/SC", "DAILY", "/ST", "09:00",
                "/RI", str(mins), "/DU", "0013:00", "/TN", TASK,
                "/TR", f'"{exe}" "{script}" run',
            ]
        else:
            cmd = ["schtasks", "/Create", "/F", "/SC", "MINUTE", "/MO", str(min(59, mins)), "/TN", TASK,
                   "/TR", f'"{exe}" "{script}" run']
        r = subprocess.run(cmd, capture_output=True, text=True)
        ok = r.returncode == 0
        if ok:
            ps_fix = (
                f"$t=Get-ScheduledTask -TaskName '{TASK}';"
                "$t.Settings.DisallowStartIfOnBatteries=$false;"
                "$t.Settings.StopIfGoingOnBatteries=$false;"
                "$t.Settings.StartWhenAvailable=$true;"
                f"$act=New-ScheduledTaskAction -Execute $t.Actions[0].Execute -Argument $t.Actions[0].Arguments -WorkingDirectory '{app.replace(chr(39), chr(39)*2)}';"
                "Set-ScheduledTask -TaskName $t.TaskName -Action $act -Settings $t.Settings | Out-Null"
            )
            subprocess.run(["powershell", "-NoProfile", "-Command", ps_fix],
                           capture_output=True, text=True, **_no_window())
    else:
        hrs = max(1, mins // 60)
        line = (f"0 9,15,21 * * * \"{py}\" \"{script}\" run >> \"{os.path.join(DATA_DIR, 'background.txt')}\" 2>&1 # job-alert"
                if mins >= 360 else
                f"*/{min(59, mins)} * * * * \"{py}\" \"{script}\" run >> \"{os.path.join(DATA_DIR, 'background.txt')}\" 2>&1 # job-alert")
        cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        lines = [l for l in (cur.stdout if cur.returncode == 0 else "").splitlines() if "# job-alert" not in l]
        r = subprocess.run(["crontab", "-"], input="\n".join(lines + [line]) + "\n", capture_output=True, text=True)
        ok = r.returncode == 0
    if ok:
        if mins >= 360:
            print("   Done. Your computer will check every 6 hours during daytime (09:00, 15:00, 21:00), and alert you for new jobs.")
        else:
            print(f"   Done. Your computer will check every {mins} minutes while it's on, and pop up an alert for new jobs.")
        print(f"   Every alert is also saved in {ALERTS_HTML}")
    else:
        print(f"   Couldn't set up background checks ({(r.stderr or '').strip()}).")
        print("   Instead, keep a window open running:  python3 job_alert.py watch")


def cmd_uninstall(args, cfg):
    system = platform.system()
    if system == "Darwin":
        subprocess.run(["launchctl", "unload", PLIST], capture_output=True)
        if os.path.exists(PLIST):
            os.remove(PLIST)
    elif system == "Windows":
        subprocess.run(["schtasks", "/Delete", "/F", "/TN", TASK], capture_output=True)
    else:
        cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        if cur.returncode == 0:
            lines = [l for l in cur.stdout.splitlines() if "# job-alert" not in l]
            subprocess.run(["crontab", "-"], input="\n".join(lines) + "\n", capture_output=True, text=True)
    print("Background checks stopped.")


def cmd_test_notify(args, cfg):
    job = mkjob("test", "Software Engineer (test alert)", "Bengaluru", "https://example.com", age_days=0)
    send_alerts(cfg, "Test Company", [job], people_links("Test Company", cfg.get("profile") or {}))
    print("Sent. If nothing popped up: on a Mac, allow notifications for 'Script Editor' in "
          "System Settings > Notifications; on Windows, check that Focus / Do Not Disturb is off.")


def main():
    if sys.stdout is not None:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="See jobs posted today, with apply and referral links.")
    sub = parser.add_subparsers(dest="cmd")
    s = sub.add_parser("search", help="one-off search, e.g. search Akamai --exp fresher")
    s.add_argument("company", nargs="+")
    s.add_argument("--role", help="keywords, comma separated (default: your setup, or software engineer)")
    s.add_argument("--exp", help="intern, fresher, 1-3, 3-6, 6+ or any")
    s.add_argument("--loc", help="cities, comma separated (default india = anywhere in India; 'anywhere' = no filter)")
    for p in (s, sub.add_parser("today", help="jobs posted recently at the companies you watch"),
              sub.add_parser("refresh", help="manually refresh jobs and regenerate the dashboard")):
        p.add_argument("--days", type=int, default=1, help="how many days back to look (default 1)")
        p.add_argument("--no-open", action="store_true", help="don't open the results in the browser")
    dsh = sub.add_parser("dashboard", help="regenerate dashboard from retained state without scraping")
    dsh.add_argument("--no-open", action="store_true", help="don't open the results in the browser")
    srv = sub.add_parser("serve", help="run local dashboard server with live tracker persistence")
    srv.add_argument("--port", type=int, default=8765, help="local port (default 8765)")
    tr = sub.add_parser("track", help="update application status in state.json")
    tr.add_argument("job_key")
    tr.add_argument("--status", choices=dashboard_ui.APP_STATUSES)
    tr.add_argument("--date", help="application date (YYYY-MM-DD)")
    tr.add_argument("--contact", help="referral contact name")
    tr.add_argument("--followup", help="follow-up date (YYYY-MM-DD)")
    tr.add_argument("--notes", help="application notes")
    ot = sub.add_parser("outreach", help="update outreach status in state.json")
    ot.add_argument("contact_id")
    ot.add_argument("--status", choices=dashboard_ui.OUTREACH_STATUSES)
    ot.add_argument("--notes", help="outreach notes")
    st = sub.add_parser("setup", help="answer the setup questions, or give the answers as options")
    st.add_argument("--role", help="menu numbers (e.g. 1 or 1,2) or your own keywords, comma separated")
    st.add_argument("--exp", help="intern, fresher, 1-3, 3-6, 6+ or any")
    st.add_argument("--loc", help="cities, comma separated (india = anywhere in India; 'anywhere' = no filter)")
    st.add_argument("--college", help="for LinkedIn alumni searches")
    st.add_argument("--companies", help="comma separated, e.g. \"Google, Amazon, NVIDIA\"")
    st.add_argument("--background", choices=["yes", "no"], help="check every 30 min and pop up alerts")
    st.add_argument("--no-open", action="store_true", help="don't open the results in the browser")
    a = sub.add_parser("add", help="start watching companies")
    a.add_argument("company", nargs="+")
    a.add_argument("--url", help="a job link from the company's careers site (for one company)")
    sub.add_parser("find", help="look a company up without changing anything").add_argument("company", nargs="+")
    sub.add_parser("remove").add_argument("company", nargs="+")
    for name in ("companies", "install", "uninstall", "run", "watch", "test-notify"):
        sub.add_parser(name)
    args = parser.parse_args()
    cfg = load_config()

    cmd = args.cmd
    if cmd is None:
        cmd = "today" if cfg.get("profile") and cfg.get("companies") else "setup"
        args.days, args.no_open = 1, False
    if cmd in ("today", "run", "watch") and not cfg.get("profile"):
        if not interactive():
            log("Not set up yet. Run the script in a terminal first.")
            return
        cmd = "setup"
        args.days, args.no_open = 1, False
    commands = {"search": cmd_search, "today": cmd_today, "refresh": cmd_today,
                "dashboard": cmd_dashboard, "serve": cmd_serve,
                "track": cmd_track, "outreach": cmd_outreach,
                "add": cmd_add, "find": cmd_find, "remove": cmd_remove,
                "companies": cmd_companies, "setup": cmd_setup, "install": cmd_install,
                "uninstall": cmd_uninstall, "run": cmd_run, "watch": cmd_watch,
                "test-notify": cmd_test_notify}
    try:
        commands[cmd](args, cfg)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
