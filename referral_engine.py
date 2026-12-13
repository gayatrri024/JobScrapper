"""
referral_engine.py - Public referral contact discovery, verification, priority scoring,
and truthful personalized outreach drafts (never auto-sends or fabricates contacts).
"""

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

GH_API = "https://api.github.com"
GH_UA = "JobAlert-ReferralResearch/1.0"
REFERRAL_CACHE_TTL = 7 * 86400  # 7 days

RECRUITER_MENTION_RES = [
    re.compile(
        r"\b(?:reach\s+out\s+to|contact|recruiter|posted\s+by|hiring\s+manager|talent\s+acquisition)"
        r"[:\s]+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2})",
        re.I,
    ),
    re.compile(
        r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2})\s*[-–—|]\s*"
        r"(?:Technical\s+Recruiter|Talent\s+Acquisition|Lead\s+Recruiter|Hiring\s+Manager)",
        re.I,
    ),
]
EMAIL_RE = re.compile(r"\b([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)\b")
LINKEDIN_IN_RE = re.compile(r"https?://(?:[a-z]+\.)?linkedin\.com/in/[A-Za-z0-9\-_%]+/?", re.I)

PERSONAL_EMAIL_DOMAINS = {
    "gmail.com", "yahoo.com", "yahoo.in", "hotmail.com", "outlook.com",
    "live.com", "icloud.com", "proton.me", "protonmail.com", "aol.com", "rediffmail.com",
}
PLACEHOLDER_EMAILS = {"noreply@", "no-reply@", "donotreply@", "example.com", "users.noreply.github.com"}


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _gh_get(url, timeout=12):
    req = urllib.request.Request(
        url,
        headers={"User-Agent": GH_UA, "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _is_legit_company_email(email, company_name):
    e = (email or "").strip().lower()
    if not e or "@" not in e:
        return False
    if any(bad in e for bad in PLACEHOLDER_EMAILS):
        return False
    domain = e.split("@", 1)[1]
    if domain in PERSONAL_EMAIL_DOMAINS:
        return False
    # Require company token to appear in the domain so we don't pick unrelated third-party emails
    comp_tokens = [t for t in re.findall(r"[a-z0-9]+", (company_name or "").lower()) if len(t) >= 3]
    return any(tok in domain for tok in comp_tokens)


def _extract_job_posting_contacts(company_name, job):
    """Extract explicitly named contacts or official recruiting emails from a verified job description."""
    text = job.get("text_full") or job.get("text") or ""
    if not text:
        return []
    contacts = []
    seen_names = set()
    job_id = str(job.get("id") or "")
    job_url = job.get("url") or ""

    emails = [e for e in EMAIL_RE.findall(text) if _is_legit_company_email(e, company_name)]
    public_email = emails[0] if emails else ""

    for pat in RECRUITER_MENTION_RES:
        for m in pat.finditer(text):
            name = m.group(1).strip()
            bad_words = ("engineer", "developer", "manager", "team", "cloud", "devops", "support", "please", "email")
            if len(name.split()) < 2 or any(w in name.lower().split() for w in bad_words):
                continue
            if name.lower() in seen_names:
                continue
            seen_names.add(name.lower())
            is_hm = "hiring manager" in m.group(0).lower()
            cat = "Hiring Manager" if is_hm else "Direct Recruiter"
            prio = 95 if is_hm else 98
            contacts.append({
                "contact_id": _contact_id(company_name, name, job_url),
                "full_name": name,
                "designation": cat,
                "company": company_name,
                "location": job.get("location") or "Unknown",
                "linkedin_url": "",
                "public_source_url": job_url,
                "public_email": public_email,
                "relevant_job_id": job_id,
                "relevant_job_title": job.get("title") or "",
                "contact_category": cat,
                "reason_for_relevance": f"Named directly in verified {company_name} job posting ({job_id}).",
                "verification_status": "Verified (Job Posting)",
                "last_verified_at": _now_iso(),
                "confidence_level": "High",
                "priority_score": prio,
                "priority_label": "Highest",
            })
    return contacts


def _contact_id(company, name, source_url):
    raw = f"{(company or '').lower()}|{(name or '').lower()}|{(source_url or '').lower()}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _affiliates_with_company(profile_data, company_name):
    """Verify current company affiliation from GitHub company/bio without matching 'ex-<company>'."""
    comp_field = (profile_data.get("company") or "").strip()
    bio_field = (profile_data.get("bio") or "").strip()
    comp_clean = re.sub(r"\b(inc|corp|ltd|llc|technologies|india|chase)\b", "", company_name, flags=re.I).strip()
    tokens = [re.escape(company_name)]
    if comp_clean and len(comp_clean) >= 3:
        tokens.append(re.escape(comp_clean))
    pat = re.compile(r"\b(?:" + "|".join(tokens) + r")\b", re.I)
    ex_pat = re.compile(r"(?:ex|former|previously|past)\s*[-:@/]?\s*(?:" + "|".join(tokens) + r")\b", re.I)

    if pat.search(comp_field) and not ex_pat.search(comp_field):
        return True, f"Current GitHub company field lists '{comp_field}'"
    if pat.search(bio_field) and not ex_pat.search(bio_field):
        # Require @Company or 'at Company' or 'Company' without ex- prefix
        if re.search(r"(?:@|at\s+|working\s+at\s+)" + pat.pattern, bio_field, re.I):
            return True, f"Public GitHub bio indicates current role at {company_name}"
    return False, ""


def _classify_contact_role(designation_text):
    t = (designation_text or "").lower()
    if any(k in t for k in ("technical recruiter", "talent acquisition", "recruiter", "sourcer")):
        return "Technical Recruiter / TA", 92, "High"
    if any(k in t for k in ("hiring manager",)):
        return "Hiring Manager", 95, "Highest"
    if any(k in t for k in ("engineering manager", "em ", "head of", "director", "team lead", "tech lead")):
        return "Engineering Manager / Lead", 84, "High"
    if any(k in t for k in ("devops", "sre", "site reliability", "cloud", "platform", "infrastructure", "kubernetes", "aws")):
        return "DevOps / Cloud / SRE Engineer", 72, "Medium"
    return None, 0, "Low"


def _location_priority_bonus(loc):
    l = (loc or "").lower()
    if "pune" in l:
        return 6, "Pune-based"
    if any(x in l for x in ("india", "bengaluru", "bangalore", "hyderabad", "mumbai", "chennai", "delhi", "noida", "gurgaon", "gurugram")):
        return 3, "India-based"
    return 0, ""


def verify_github_profile_candidate(user_item, company_name, job):
    """Fetch public GitHub profile + social_accounts and verify company, role, location, and LinkedIn."""
    login = user_item.get("login")
    if not login:
        return None
    u = _gh_get(f"{GH_API}/users/{urllib.parse.quote(login)}")
    full_name = (u.get("name") or "").strip()
    if not full_name or len(full_name.split()) < 2:
        return None
    affiliated, aff_reason = _affiliates_with_company(u, company_name)
    if not affiliated:
        return None

    bio = (u.get("bio") or "").strip()
    comp = (u.get("company") or "").strip()
    loc = (u.get("location") or "").strip()
    combined_role = f"{bio} {comp}".strip()
    cat, base_prio, prio_label = _classify_contact_role(combined_role)
    if not cat:
        return None  # Do not pad with unrelated company employees

    loc_bonus, loc_note = _location_priority_bonus(loc)
    if loc and not loc_note:
        return None  # Avoid non-India contacts when location is explicitly outside India

    linkedin_url = ""
    try:
        socials = _gh_get(f"{GH_API}/users/{urllib.parse.quote(login)}/social_accounts")
        for s in socials if isinstance(socials, list) else []:
            su = (s.get("url") or "").strip()
            if "linkedin.com/in/" in su.lower():
                linkedin_url = su
                break
    except Exception:
        pass
    if not linkedin_url:
        for field in (u.get("blog") or "", bio):
            m = LINKEDIN_IN_RE.search(field)
            if m:
                linkedin_url = m.group(0)
                break

    public_email = u.get("email") or ""
    if not _is_legit_company_email(public_email, company_name):
        public_email = ""

    final_prio = min(100, base_prio + loc_bonus + (4 if linkedin_url else 0))
    confidence = "High" if (linkedin_url and loc_note) else "Medium"
    reason_parts = [aff_reason, f"Role matches {cat}"]
    if loc_note:
        reason_parts.append(loc_note)
    if linkedin_url:
        reason_parts.append("Public LinkedIn profile linked")

    return {
        "contact_id": _contact_id(company_name, full_name, u.get("html_url") or ""),
        "full_name": full_name,
        "designation": bio[:110] if bio else cat,
        "company": company_name,
        "location": loc or "Location not listed",
        "linkedin_url": linkedin_url,
        "public_source_url": u.get("html_url") or f"https://github.com/{login}",
        "public_email": public_email,
        "relevant_job_id": str(job.get("id") or ""),
        "relevant_job_title": job.get("title") or "",
        "contact_category": cat,
        "reason_for_relevance": "; ".join(reason_parts) + ".",
        "verification_status": "Verified (Public GitHub Profile)",
        "last_verified_at": _now_iso(),
        "confidence_level": confidence,
        "priority_score": final_prio,
        "priority_label": prio_label,
    }


def _search_github_contacts(company_name, job, max_results=4):
    """Query GitHub public users API for Pune first, then India, matching relevant engineering/hiring roles."""
    contacts, seen_logins = [], set()
    queries = [
        f'"{company_name}" Pune DevOps',
        f'"{company_name}" Pune Cloud OR SRE OR Platform',
        f'"{company_name}" India DevOps OR SRE OR "Engineering Manager"',
    ]
    for q in queries:
        if len(contacts) >= max_results:
            break
        try:
            url = f"{GH_API}/search/users?q={urllib.parse.quote(q)}&per_page=5"
            res = _gh_get(url)
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                break  # Respect GitHub rate limits immediately
            continue
        except Exception:
            continue
        for item in res.get("items") or []:
            login = item.get("login")
            if not login or login in seen_logins:
                continue
            seen_logins.add(login)
            try:
                c = verify_github_profile_candidate(item, company_name, job)
            except urllib.error.HTTPError as e:
                if e.code in (403, 429):
                    return contacts
                continue
            except Exception:
                continue
            if c:
                contacts.append(c)
                if len(contacts) >= max_results:
                    break
    return contacts


def generate_outreach_drafts(contact, job, profile):
    """
    Generate truthful, short, natural unsent outreach drafts strictly matching Gayatri's real profile:
    - Akiyam Solution: DevOps & Infrastructure Engineer Intern (AWS, Terraform, Docker, K8s, GitHub Actions, monitoring)
    - Amazon: Cloud Support Associate (technical troubleshooting, RCA, customer-impact analysis, process improvement)
    """
    first_name = (contact.get("full_name") or "there").split()[0]
    company = contact.get("company") or job.get("source_company") or "your team"
    title = job.get("title") or contact.get("relevant_job_title") or "Cloud / DevOps role"
    job_id = str(job.get("id") or contact.get("relevant_job_id") or "").strip()
    job_ref = f"{title} (ID: {job_id})" if (job_id and len(job_id) <= 28 and "/" not in job_id) else title
    cat = (contact.get("contact_category") or "").lower()

    # Mention Amazon CS Associate troubleshooting/RCA where relevant (e.g. SRE, troubleshooting, Cloud Support, Amazon/ops)
    desc_lower = ((job.get("text_full") or "") + " " + title).lower()
    use_amazon_rca = any(k in desc_lower for k in ("sre", "reliability", "troubleshoot", "incident", "support", "rca", "monitoring"))

    if "recruiter" in cat or "ta" in cat:
        note = (
            f"Hi {first_name}, I saw the {job_ref} opening at {company}. "
            f"I have hands-on AWS, Terraform, Docker, Kubernetes & CI/CD experience from my DevOps internship at Akiyam Solution"
            + (" plus Cloud Support RCA experience at Amazon." if use_amazon_rca else ".")
            + " Would appreciate connecting!"
        )
    else:
        note = (
            f"Hi {first_name}, I'm applying for {job_ref} at {company}. "
            f"I've worked on AWS, Terraform, Kubernetes, Docker & GitHub Actions at Akiyam Solution"
            + (" and technical RCA as a CS Associate at Amazon." if use_amazon_rca else ".")
            + " Would love to connect!"
        )
    if len(note) > 295:
        note = (
            f"Hi {first_name}, I'm interested in {title} at {company}. "
            f"I have AWS, Terraform, Docker, Kubernetes & GitHub Actions internship experience at Akiyam Solution. "
            f"If you're open, I'd be grateful to connect."
        )[:295]

    amazon_line = (
        " In addition, as a Cloud Support Associate at Amazon, I handled technical troubleshooting, "
        "root cause analysis, customer-impact analysis, and process improvements."
        if use_amazon_rca else ""
    )
    followup = (
        f"Hi {first_name}, thank you for connecting.\n\n"
        f"I recently came across the {job_ref} position at {company} and felt my background aligns well. "
        f"During my DevOps & Infrastructure Engineer internship at Akiyam Solution, I worked directly with "
        f"AWS infrastructure, Terraform, Docker, Kubernetes, GitHub Actions CI/CD, deployments, and monitoring.{amazon_line}\n\n"
        f"If you feel my profile fits the team, could you guide me or consider referring me for this opening? "
        f"Job link: {job.get('url') or ''}\n\n"
        f"Thank you for your time,\nGayatri"
    )

    cold_email = None
    if contact.get("public_email"):
        cold_email = {
            "to": contact["public_email"],
            "subject": f"Interest in {job_ref} at {company} — AWS / DevOps Profile",
            "body": followup,
        }

    return {
        "connection_note": note,
        "followup_message": followup,
        "cold_email": cold_email,
    }


def discover_referrals_for_job(company_name, job, profile, state, allow_network=True):
    """
    Initiate referral research ONLY for jobs scoring >= 70.
    Uses cached results unless the job is new/materially changed or cache expired.
    """
    score = job.get("score") or 0
    if score < 70:
        return {"status": "skipped_low_score", "contacts": []}

    job_key = f"{company_name.lower()}|{job.get('id')}"
    ref_cache = state.setdefault("referrals_by_job", {})
    cached = ref_cache.get(job_key)
    if cached and (time.time() - cached.get("checked_at_ts", 0) < REFERRAL_CACHE_TTL):
        return cached

    if not allow_network:
        return cached or {"status": "pending", "contacts": [], "checked_at": _now_iso(), "checked_at_ts": 0}

    contacts = _extract_job_posting_contacts(company_name, job)
    gh_contacts = _search_github_contacts(company_name, job, max_results=4)
    seen_ids = {c["contact_id"] for c in contacts}
    for c in gh_contacts:
        if c["contact_id"] not in seen_ids:
            contacts.append(c)
            seen_ids.add(c["contact_id"])

    contacts.sort(key=lambda c: -c.get("priority_score", 0))
    outreach_store = state.setdefault("outreach", {})
    for c in contacts:
        drafts = generate_outreach_drafts(c, job, profile)
        c["drafts"] = drafts
        cid = c["contact_id"]
        if cid not in outreach_store:
            outreach_store[cid] = {
                "contact_id": cid,
                "full_name": c["full_name"],
                "designation": c["designation"],
                "company": c["company"],
                "location": c["location"],
                "contact_category": c["contact_category"],
                "linkedin_url": c["linkedin_url"],
                "public_source_url": c["public_source_url"],
                "relevant_job_id": c["relevant_job_id"],
                "relevant_job_title": c["relevant_job_title"],
                "priority_score": c["priority_score"],
                "verification_status": c["verification_status"],
                "status": "Draft ready",  # Never mark Contacted automatically
                "updated_at": _now_iso(),
                "notes": "",
            }

    entry = {
        "job_key": job_key,
        "company": company_name,
        "job_id": str(job.get("id") or ""),
        "job_title": job.get("title") or "",
        "status": "found" if contacts else "No verified contact found",
        "contacts": contacts,
        "checked_at": _now_iso(),
        "checked_at_ts": int(time.time()),
    }
    ref_cache[job_key] = entry
    return entry
