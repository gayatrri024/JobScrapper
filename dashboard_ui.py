"""
dashboard_ui.py - Upgraded HTML dashboard (Analytics, Recommended Jobs, Referral
Contacts, Application Tracker, Outreach Tracker) + local-only persistence server.
"""

import html
import json
import os
import threading
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_STATUSES = [
    "New",
    "Shortlisted",
    "Applied",
    "Referral requested",
    "Referral received",
    "Interview scheduled",
    "Interview completed",
    "Rejected",
    "On hold",
    "Closed",
]

OUTREACH_STATUSES = [
    "Not contacted",
    "Draft ready",
    "Contacted",
    "Replied",
    "Positive response",
    "Referral received",
    "No response",
    "Not interested",
]

APPLIED_STATUSES = {
    "Applied",
    "Referral requested",
    "Referral received",
    "Interview scheduled",
    "Interview completed",
    "Rejected",
    "On hold",
    "Closed",
}
INTERVIEW_STATUSES = {"Interview scheduled", "Interview completed"}
SENT_OUTREACH_STATUSES = {
    "Contacted",
    "Replied",
    "Positive response",
    "Referral received",
    "No response",
    "Not interested",
}
POSITIVE_OUTREACH_STATUSES = {"Positive response", "Referral received"}

DASHBOARD_CSS = """
body{font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
     margin:0;background:#f4f6f9;color:#1b2230}
main{max-width:1080px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:22px;margin:0 0 4px}.sub{color:#566073;margin:0 0 18px}
.nav{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 18px}
.nav a{padding:6px 12px;border-radius:6px;background:#fff;border:1px solid #d5dce6;
       text-decoration:none;color:#1b2230;font-weight:500;font-size:13px}
.nav a:hover{background:#eef3fb;border-color:#98b6e6}
h2.sec{font-size:18px;margin:28px 0 12px;padding-bottom:6px;border-bottom:2px solid #d5dce6}
h3.subsec{font-size:15px;margin:16px 0 8px;color:#2c374b}
.kpi-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:10px;margin-bottom:18px}
.kpi{background:#fff;border:1px solid #e1e5ec;border-radius:10px;padding:12px 14px}
.kpi .val{font-size:22px;font-weight:700;color:#163d7a}.kpi .lbl{font-size:12px;color:#5a6476;margin-top:2px}
section.card{background:#fff;border:1px solid #e1e5ec;border-radius:10px;padding:16px 18px;margin:0 0 14px}
.card h4{margin:0 0 8px;font-size:16px}.card h4 small{font-weight:400;color:#5a6476;font-size:13px}
.job{border-top:1px solid #edf0f4;padding:12px 0}.job:first-of-type{border-top:0;padding-top:2px}
.title-row{font-weight:600;font-size:15px}
.tag{display:inline-block;border-radius:4px;padding:1px 7px;font-size:12px;margin:2px 0 2px 6px;background:#e6f2ea;color:#1d6a3a}
.tag.warn{background:#fbefdf;color:#86500f}.tag.bad{background:#fdeceb;color:#9b2c25}
.tag.score{background:#e7f0fd;color:#184a99}.tag.rem{background:#efe8fc;color:#5a2ca0}
.meta{color:#495264;font-size:13px;margin-top:4px}
.explain{background:#f8fafc;border-left:3px solid #cbd5e1;padding:6px 10px;margin:6px 0;font-size:13px;color:#334155}
.url{font-size:12px;color:#5a6476;word-break:break-all;margin-top:4px}
a.btn,button.btn{display:inline-block;margin:6px 8px 0 0;padding:5px 11px;border-radius:6px;border:1px solid #c8d0db;
    text-decoration:none;color:#1b2230;font-size:13px;background:#fff;cursor:pointer}
a.btn.apply{background:#1d5dbd;border-color:#1d5dbd;color:#fff}
.people{margin-top:10px;padding-top:8px;border-top:1px dashed #e1e5ec;font-size:13px;color:#5a6476}
.none{color:#5a6476;font-size:14px}.err{color:#a3332b;font-size:14px}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e1e5ec;border-radius:10px;overflow:hidden;font-size:13px}
th,td{padding:8px 10px;border-bottom:1px solid #edf0f4;text-align:left;vertical-align:top}
th{background:#f7f9fc;font-weight:600;color:#344054}
select,input[type=text],input[type=date]{font:12px/1.3 inherit;padding:4px 6px;border:1px solid #cbd5e1;border-radius:5px}
.draft-box{background:#f8fafc;border:1px solid #e2e8f0;border-radius:6px;padding:8px 10px;margin-top:6px;font-size:12px;white-space:pre-wrap}
.banner{background:#eef6ff;border:1px solid #bfdbfe;color:#1e3a8a;padding:10px 14px;border-radius:8px;margin-bottom:16px;font-size:13px}
details{margin-top:6px}summary{cursor:pointer;color:#1d5dbd;font-size:13px;font-weight:500}
"""


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def ensure_job_tracker_entry(state, job):
    """Ensure every discovered vacancy has a persistent Application Tracker entry."""
    apps = state.setdefault("applications", {})
    key = job.get("vacancy_key") or f"{(job.get('source_company') or '').lower()}|{job.get('id')}"
    if key not in apps:
        apps[key] = {
            "job_key": key,
            "job_id": str(job.get("id") or ""),
            "title": job.get("title") or "",
            "company": job.get("source_company") or "",
            "location": job.get("location") or "",
            "url": job.get("url") or "",
            "score": job.get("score") or 0,
            "status": "New",
            "application_date": "",
            "contact": "",
            "follow_up_date": "",
            "notes": "",
            "updated_at": _now_iso(),
        }
    else:
        # Update non-user metadata fields without erasing user status/notes/dates
        apps[key]["title"] = job.get("title") or apps[key].get("title", "")
        apps[key]["score"] = job.get("score") if job.get("score") is not None else apps[key].get("score", 0)
        apps[key]["url"] = job.get("url") or apps[key].get("url", "")
        apps[key]["location"] = job.get("location") or apps[key].get("location", "")
    return apps[key]


def update_application(state, job_key, status=None, application_date=None, contact=None, follow_up_date=None, notes=None):
    apps = state.setdefault("applications", {})
    if job_key not in apps:
        return False
    entry = apps[job_key]
    if status is not None and status in APP_STATUSES:
        entry["status"] = status
        if status == "Applied" and not entry.get("application_date") and application_date is None:
            entry["application_date"] = datetime.now().strftime("%Y-%m-%d")
    if application_date is not None:
        entry["application_date"] = application_date.strip()
    if contact is not None:
        entry["contact"] = contact.strip()
    if follow_up_date is not None:
        entry["follow_up_date"] = follow_up_date.strip()
    if notes is not None:
        entry["notes"] = notes.strip()
    entry["updated_at"] = _now_iso()
    return True


def update_outreach(state, contact_id, status=None, notes=None):
    outreach = state.setdefault("outreach", {})
    if contact_id not in outreach:
        return False
    entry = outreach[contact_id]
    if status is not None and status in OUTREACH_STATUSES:
        entry["status"] = status
    if notes is not None:
        entry["notes"] = notes.strip()
    entry["updated_at"] = _now_iso()
    return True


def compute_analytics(state):
    """Compute honest analytics (never counting drafts as sent or unverified contacts as verified)."""
    jobs = list((state.get("jobs") or {}).values())
    apps = list((state.get("applications") or {}).values())
    outreach = list((state.get("outreach") or {}).values())

    # Count verified contacts across referrals_by_job
    verified_contacts = {}
    for entry in (state.get("referrals_by_job") or {}).values():
        for c in entry.get("contacts") or []:
            if "verified" in (c.get("verification_status") or "").lower():
                verified_contacts[c["contact_id"]] = c

    total_vacancies = len(jobs)
    active_verified = sum(1 for j in jobs if j.get("verification_status") == "Verified" and j.get("active_status") == "Active")
    excellent_strong = sum(1 for j in jobs if (j.get("score") or 0) >= 70 and j.get("active_status") != "Closed / Expired")
    applied_count = sum(1 for a in apps if a.get("status") in APPLIED_STATUSES)
    verified_ref_count = len(verified_contacts)
    sent_count = sum(1 for o in outreach if o.get("status") in SENT_OUTREACH_STATUSES)
    positive_count = sum(1 for o in outreach if o.get("status") in POSITIVE_OUTREACH_STATUSES)
    referrals_received = sum(1 for o in outreach if o.get("status") == "Referral received") or sum(
        1 for a in apps if a.get("status") == "Referral received"
    )
    interviews = sum(1 for a in apps if a.get("status") in INTERVIEW_STATUSES)
    conv_rate = round((interviews / applied_count) * 100.0, 1) if applied_count > 0 else 0.0

    return {
        "total_vacancies": total_vacancies,
        "active_verified": active_verified,
        "excellent_strong": excellent_strong,
        "jobs_applied": applied_count,
        "verified_contacts": verified_ref_count,
        "outreach_sent": sent_count,
        "positive_responses": positive_count,
        "referrals_received": referrals_received,
        "interviews": interviews,
        "conversion_rate": conv_rate,
    }


def _status_badge_class(status):
    s = (status or "").lower()
    if s in ("verified", "active", "excellent match", "strong match", "day shift / mon-fri"):
        return "tag"
    if "closed" in s or "expired" in s or "avoid" in s or "night" in s or "rotational" in s:
        return "tag bad"
    return "tag warn"


def _job_card_html(j, state, company_name, is_live_server=False):
    e = html.escape
    vkey = j.get("vacancy_key") or f"{company_name.lower()}|{j.get('id')}"
    app = ensure_job_tracker_entry(state, j)
    score = j.get("score", 0)
    cat = j.get("match_category") or "Review manually"
    score_cls = "tag" if score >= 70 else ("tag warn" if score >= 55 else "tag bad")
    ver = j.get("verification_status") or "Verification required"
    ver_cls = "tag" if ver == "Verified" else ("tag bad" if "Closed" in ver else "tag warn")
    exp_text = j.get("exp_text") or "Not specified"
    exp_cls = "tag warn" if j.get("needs_manual_review") or j.get("exp_flagged") else "tag"
    shift_text = j.get("shift_text") or "Not verified"
    shift_cls = "tag bad" if j.get("shift_flagged") else ("tag" if shift_text.startswith("Day") else "tag warn")
    missing = ", ".join(j.get("missing_skills") or []) or "None"
    req_skills = ", ".join(j.get("required_skills_found") or []) or "None explicit"
    pref_skills = ", ".join(j.get("preferred_skills_found") or []) or "None explicit"
    posted = j.get("posted_date") or "Not shown by source"
    checked = j.get("last_verified_at") or "Not checked"
    salary = j.get("salary_text") or "Unknown"

    tags = (
        f'<span class="{score_cls}">Score: {score}/100 &middot; {e(cat)}</span>'
        f'<span class="{ver_cls}">{e(ver)}</span>'
        f'<span class="{exp_cls}">Exp: {e(exp_text)}</span>'
        f'<span class="{shift_cls}">Shift: {e(shift_text)}</span>'
    )
    if j.get("bucket") == "india_remote":
        tags += '<span class="tag rem">India-Remote</span>'

    opts = "".join(
        f'<option value="{e(st)}"{" selected" if app.get("status") == st else ""}>{e(st)}</option>'
        for st in APP_STATUSES
    )
    tracker_ctrl = (
        f'<div class="meta" style="margin-top:8px"><strong>Tracker status:</strong> '
        f'<select class="app-status" data-key="{e(vkey)}" onchange="saveApp(\'{e(vkey)}\', this)">{opts}</select> '
        f'<span class="save-msg" id="msg-{e(vkey)}"></span></div>'
    )

    return (
        f'<div class="job">'
        f'<div class="title-row">{e(j.get("title") or "")}{tags}</div>'
        f'<div class="meta"><strong>Company:</strong> {e(j.get("source_company") or company_name)} &middot; '
        f'<strong>Location:</strong> {e(j.get("location") or "Location not shown")} &middot; '
        f'<strong>Salary:</strong> {e(salary)}</div>'
        f'<div class="meta"><strong>Date posted:</strong> {e(posted)} &middot; '
        f'<strong>Last checked:</strong> {e(checked)} &middot; '
        f'<strong>Active status:</strong> {e(j.get("active_status") or "Unknown")}</div>'
        f'<div class="explain"><strong>Match explanation:</strong> {e(j.get("match_explanation") or "")}<br>'
        f'<strong>Matched required:</strong> {e(req_skills)} &middot; '
        f'<strong>Preferred:</strong> {e(pref_skills)} &middot; '
        f'<strong>Missing skills:</strong> {e(missing)}</div>'
        f'<div class="url"><strong>Original URL:</strong> '
        f'<a href="{e(j.get("url") or "")}" target="_blank" rel="noopener">{e(j.get("url") or "")}</a></div>'
        f'<a class="btn apply" href="{e(j.get("url") or "")}" target="_blank" rel="noopener">Apply</a>'
        f'{tracker_ctrl}'
        f'</div>'
    )


def _people_html(people):
    e = html.escape
    links = "".join(f'<a class="btn" href="{e(u)}" target="_blank" rel="noopener">{e(l)}</a>' for l, u in people)
    return f'<div class="people">Manual LinkedIn Search (opens while signed in):<br>{links}</div>'


def _render_jobs_bucket(parts, title, blocks, bucket, state, is_live_server):
    e = html.escape
    matched = []
    for b in blocks:
        jobs = [j for j in b["jobs"] if (j.get("bucket") or "primary") == bucket]
        if jobs:
            matched.append((b, jobs))
    count = sum(len(js) for _, js in matched)
    parts.append(f"<h3 class='subsec'>{e(title)} ({count} job(s))</h3>")
    if not matched:
        parts.append("<section class='card'><div class='none'>No matching vacancies in this section.</div></section>")
        return
    for b, jobs in matched:
        parts.append(f"<section class='card'><h4>{e(b['name'])} <small>{len(jobs)} job(s) &middot; {e(b.get('label', ''))}</small></h4>")
        parts += [_job_card_html(j, state, b["name"], is_live_server) for j in jobs]
        parts.append(_people_html(b["people"]) + "</section>")


def render_dashboard_html(state, profile, heading, subtitle, blocks=None, is_live_server=False):
    e = html.escape
    blocks = blocks or []
    analytics = compute_analytics(state)
    locs_label = ", ".join(profile.get("locations") or ["Pune", "Maharashtra"])

    parts = [
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{e(heading)}</title><style>{DASHBOARD_CSS}</style></head><body><main>"
        f"<h1>{e(heading)}</h1><p class='sub'>{e(subtitle)}</p>"
        "<div class='nav'>"
        "<a href='#analytics'>Analytics</a>"
        "<a href='#recommended'>Recommended Jobs</a>"
        "<a href='#referrals'>Referral Contacts</a>"
        "<a href='#app-tracker'>Application Tracker</a>"
        "<a href='#outreach-tracker'>Outreach Tracker</a>"
        "<a href='#status'>Company Status</a>"
        "</div>"
    ]
    if is_live_server:
        parts.append(
            "<div class='banner'><strong>Live Local Dashboard Mode:</strong> Tracker updates save directly to "
            "<code>state.json</code>. <button class='btn' onclick='refreshJobs()'>Refresh Jobs Now</button> "
            "<span id='refresh-msg'></span></div>"
        )
    else:
        parts.append(
            "<div class='banner'><strong>Static Report Mode:</strong> Edits here save in browser storage. "
            "To persist Application &amp; Outreach status directly to <code>state.json</code>, run "
            "<code>python job_alert.py serve</code> or use CLI <code>track</code> / <code>outreach</code> commands.</div>"
        )

    # E. Analytics
    parts.append("<h2 class='sec' id='analytics'>E. Analytics</h2><div class='kpi-grid'>")
    kpis = [
        ("Total Vacancies Discovered", analytics["total_vacancies"]),
        ("Active Verified Vacancies", analytics["active_verified"]),
        ("Excellent & Strong (>=70)", analytics["excellent_strong"]),
        ("Jobs Applied To", analytics["jobs_applied"]),
        ("Verified Referral Contacts", analytics["verified_contacts"]),
        ("Outreach Messages Sent", analytics["outreach_sent"]),
        ("Positive Responses", analytics["positive_responses"]),
        ("Referrals Received", analytics["referrals_received"]),
        ("Interview Invitations", analytics["interviews"]),
        ("App -> Interview Rate", f"{analytics['conversion_rate']}%"),
    ]
    for lbl, val in kpis:
        parts.append(f"<div class='kpi'><div class='val'>{e(str(val))}</div><div class='lbl'>{e(lbl)}</div></div>")
    parts.append("</div>")

    # A. Recommended Jobs
    parts.append("<h2 class='sec' id='recommended'>A. Recommended Jobs</h2>")
    _render_jobs_bucket(parts, f"{locs_label} Jobs", blocks, "primary", state, is_live_server)
    _render_jobs_bucket(parts, "India-Wide Remote Jobs", blocks, "india_remote", state, is_live_server)

    # B. Referral Contacts (for jobs >= 70)
    parts.append("<h2 class='sec' id='referrals'>B. Referral Contacts (Jobs Scoring &ge; 70)</h2>")
    ref_entries = [
        r for r in (state.get("referrals_by_job") or {}).values()
        if r.get("status") != "skipped_low_score"
    ]
    if not ref_entries:
        parts.append("<section class='card'><div class='none'>No vacancies scored &ge; 70 yet for automated referral research.</div></section>")
    else:
        outreach_map = state.get("outreach") or {}
        for r in ref_entries:
            contacts = r.get("contacts") or []
            parts.append(
                f"<section class='card'><h4>{e(r.get('company', ''))} &mdash; {e(r.get('job_title', ''))} "
                f"<small>(Job ID: {e(r.get('job_id', ''))} &middot; Checked: {e(r.get('checked_at', ''))})</small></h4>"
            )
            if not contacts:
                parts.append("<div class='none'><strong>No verified contact found.</strong> Use the manual LinkedIn search buttons on the vacancy card while signed in.</div>")
            for c in contacts:
                cid = c["contact_id"]
                ost = (outreach_map.get(cid) or {}).get("status", "Draft ready")
                drafts = c.get("drafts") or {}
                li_link = (
                    f'<a class="btn" href="{e(c["linkedin_url"])}" target="_blank" rel="noopener">LinkedIn Profile</a>'
                    if c.get("linkedin_url") else '<span class="tag warn">No public LinkedIn URL</span>'
                )
                src_link = f'<a class="btn" href="{e(c.get("public_source_url") or "")}" target="_blank" rel="noopener">Public Source</a>'
                email_html = ""
                if drafts.get("cold_email"):
                    ce = drafts["cold_email"]
                    email_html = (
                        f"<details><summary>Cold Email Draft (to {e(ce['to'])})</summary>"
                        f"<div class='draft-box'>Subject: {e(ce['subject'])}\n\n{e(ce['body'])}</div></details>"
                    )
                o_opts = "".join(
                    f'<option value="{e(st)}"{" selected" if ost == st else ""}>{e(st)}</option>'
                    for st in OUTREACH_STATUSES
                )
                parts.append(
                    f"<div class='job'>"
                    f"<div class='title-row'>{e(c['full_name'])} "
                    f"<span class='tag score'>Priority: {c.get('priority_score', 0)}/100 ({e(c.get('priority_label', ''))})</span>"
                    f"<span class='tag'>{e(c.get('verification_status', ''))}</span>"
                    f"<span class='tag'>{e(c.get('confidence_level', ''))} confidence</span></div>"
                    f"<div class='meta'><strong>Designation:</strong> {e(c.get('designation', ''))} &middot; "
                    f"<strong>Category:</strong> {e(c.get('contact_category', ''))} &middot; "
                    f"<strong>Location:</strong> {e(c.get('location', ''))}</div>"
                    f"<div class='meta'><strong>Relevance:</strong> {e(c.get('reason_for_relevance', ''))}</div>"
                    f"<div style='margin-top:4px'>{li_link}{src_link} "
                    f"Outreach: <select onchange=\"saveOutreach('{e(cid)}', this)\">{o_opts}</select> "
                    f"<span class='save-msg' id='omsg-{e(cid)}'></span></div>"
                    f"<details><summary>Outreach Drafts (Unsent &mdash; copy to send manually)</summary>"
                    f"<div class='draft-box'><strong>1. LinkedIn Connection Note:</strong>\n{e(drafts.get('connection_note', ''))}</div>"
                    f"<div class='draft-box'><strong>2. LinkedIn Follow-up Message:</strong>\n{e(drafts.get('followup_message', ''))}</div>"
                    f"{email_html}</details>"
                    f"</div>"
                )
            parts.append("</section>")

    # C. Application Tracker
    parts.append("<h2 class='sec' id='app-tracker'>C. Application Tracker</h2>")
    apps = sorted((state.get("applications") or {}).values(), key=lambda x: (-x.get("score", 0), x.get("updated_at", "")))
    if not apps:
        parts.append("<section class='card'><div class='none'>No vacancies tracked yet.</div></section>")
    else:
        parts.append(
            "<table><thead><tr><th>Vacancy</th><th>Company</th><th>Score</th><th>Status</th>"
            "<th>App Date</th><th>Contact</th><th>Follow-up</th><th>Notes</th></tr></thead><tbody>"
        )
        for a in apps:
            k = a["job_key"]
            opts = "".join(
                f'<option value="{e(st)}"{" selected" if a.get("status") == st else ""}>{e(st)}</option>'
                for st in APP_STATUSES
            )
            parts.append(
                f"<tr><td><a href='{e(a.get('url', ''))}' target='_blank' rel='noopener'>{e(a.get('title', ''))}</a></td>"
                f"<td>{e(a.get('company', ''))}</td><td>{a.get('score', 0)}</td>"
                f"<td><select id='app-st-{e(k)}' onchange=\"saveAppFull('{e(k)}')\">{opts}</select></td>"
                f"<td><input type='date' id='app-dt-{e(k)}' value='{e(a.get('application_date', ''))}' onchange=\"saveAppFull('{e(k)}')\"></td>"
                f"<td><input type='text' id='app-ct-{e(k)}' value='{e(a.get('contact', ''))}' placeholder='Contact name' onchange=\"saveAppFull('{e(k)}')\"></td>"
                f"<td><input type='date' id='app-fu-{e(k)}' value='{e(a.get('follow_up_date', ''))}' onchange=\"saveAppFull('{e(k)}')\"></td>"
                f"<td><input type='text' id='app-nt-{e(k)}' value='{e(a.get('notes', ''))}' placeholder='Notes' onchange=\"saveAppFull('{e(k)}')\"></td></tr>"
            )
        parts.append("</tbody></table>")

    # D. Outreach Tracker
    parts.append("<h2 class='sec' id='outreach-tracker'>D. Outreach Tracker</h2>")
    outs = sorted((state.get("outreach") or {}).values(), key=lambda x: -x.get("priority_score", 0))
    if not outs:
        parts.append("<section class='card'><div class='none'>No outreach contacts logged yet.</div></section>")
    else:
        parts.append(
            "<table><thead><tr><th>Contact</th><th>Company</th><th>Category</th><th>Related Vacancy</th>"
            "<th>Verification</th><th>Outreach Status</th><th>Notes</th></tr></thead><tbody>"
        )
        for o in outs:
            cid = o["contact_id"]
            opts = "".join(
                f'<option value="{e(st)}"{" selected" if o.get("status") == st else ""}>{e(st)}</option>'
                for st in OUTREACH_STATUSES
            )
            parts.append(
                f"<tr><td>{e(o.get('full_name', ''))}</td><td>{e(o.get('company', ''))}</td>"
                f"<td>{e(o.get('contact_category', ''))}</td><td>{e(o.get('relevant_job_title', ''))}</td>"
                f"<td>{e(o.get('verification_status', ''))}</td>"
                f"<td><select id='out-st-{e(cid)}' onchange=\"saveOutFull('{e(cid)}')\">{opts}</select></td>"
                f"<td><input type='text' id='out-nt-{e(cid)}' value='{e(o.get('notes', ''))}' placeholder='Notes' onchange=\"saveOutFull('{e(cid)}')\"></td></tr>"
            )
        parts.append("</tbody></table>")

    # Company Status / Errors / Unsupported
    without = [b for b in blocks if not b["jobs"]]
    if without:
        parts.append("<h2 class='sec' id='status'>Monitored Companies Status</h2>")
        for b in without:
            parts.append(f"<section class='card'><h4>{e(b['name'])} <small>{e(b.get('label', ''))}</small></h4>")
            link = (
                f" <a href='{e(b['careers'])}' target='_blank' rel='noopener'>Open careers page</a>"
                if b.get("careers") else ""
            )
            if b.get("error"):
                parts.append(f"<div class='err'>Source fetch error (distinct from 0 vacancies): {e(b['error'])}.{link}</div>")
            elif b.get("unsupported"):
                parts.append(f"<div class='none'>Careers site not directly readable.{link}</div>")
            else:
                parts.append("<div class='none'>Checked successfully &mdash; 0 matching vacancies in this period.</div>")
            parts.append(_people_html(b["people"]) + "</section>")

    # Lightweight JS for live server persistence + localStorage fallback
    is_live_js = "true" if is_live_server else "false"
    parts.append(f"""
<script>
const IS_LIVE = {is_live_js};
async function postJson(url, payload) {{
  if (!IS_LIVE) {{
    localStorage.setItem('ja:' + JSON.stringify(payload.key || payload.contact_id), JSON.stringify(payload));
    return {{ok: true, local: true}};
  }}
  const r = await fetch(url, {{method: 'POST', headers: {{'Content-Type': 'application/json'}}, body: JSON.stringify(payload)}});
  return await r.json();
}}
async function saveApp(key, sel) {{
  const res = await postJson('/api/track', {{key, status: sel.value}});
  const el = document.getElementById('msg-' + key);
  if (el) el.textContent = res.local ? '(saved in browser; use serve/CLI to write state.json)' : '(saved)';
  const rowSel = document.getElementById('app-st-' + key);
  if (rowSel) rowSel.value = sel.value;
}}
async function saveAppFull(key) {{
  await postJson('/api/track', {{
    key,
    status: document.getElementById('app-st-' + key)?.value,
    application_date: document.getElementById('app-dt-' + key)?.value,
    contact: document.getElementById('app-ct-' + key)?.value,
    follow_up_date: document.getElementById('app-fu-' + key)?.value,
    notes: document.getElementById('app-nt-' + key)?.value,
  }});
}}
async function saveOutreach(cid, sel) {{
  const res = await postJson('/api/outreach', {{contact_id: cid, status: sel.value}});
  const el = document.getElementById('omsg-' + cid);
  if (el) el.textContent = res.local ? '(saved in browser)' : '(saved)';
  const rowSel = document.getElementById('out-st-' + cid);
  if (rowSel) rowSel.value = sel.value;
}}
async function saveOutFull(cid) {{
  await postJson('/api/outreach', {{
    contact_id: cid,
    status: document.getElementById('out-st-' + cid)?.value,
    notes: document.getElementById('out-nt-' + cid)?.value,
  }});
}}
async function refreshJobs() {{
  const msg = document.getElementById('refresh-msg');
  if (msg) msg.textContent = 'Refreshing...';
  const r = await fetch('/api/refresh', {{method: 'POST'}});
  const d = await r.json();
  if (d.ok) location.reload();
  else if (msg) msg.textContent = d.error || 'Refresh failed';
}}
</script></main></body></html>""")
    return "".join(parts)


def write_dashboard_file(path, state, profile, heading, subtitle, blocks=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    html_text = render_dashboard_html(state, profile, heading, subtitle, blocks=blocks, is_live_server=False)
    with open(path, "w", encoding="utf-8") as f:
        f.write(html_text)


def serve_dashboard(port, load_state_fn, save_state_fn, load_config_fn, build_blocks_fn, refresh_fn):
    """Run local-only HTTP dashboard server (127.0.0.1) for live tracker persistence."""
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, code, obj):
            body = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path not in ("/", "/index.html"):
                self.send_error(404)
                return
            with lock:
                state = load_state_fn()
                cfg = load_config_fn()
                blocks = build_blocks_fn(state, cfg["profile"])
                page = render_dashboard_html(
                    state, cfg["profile"], "Job Intelligence & Referral Dashboard",
                    "Live local persistence enabled (127.0.0.1).", blocks=blocks, is_live_server=True,
                ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length) if length else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
            except ValueError:
                self._send_json(400, {"ok": False, "error": "Invalid JSON"})
                return
            if self.path == "/api/track":
                with lock:
                    state = load_state_fn()
                    ok = update_application(
                        state,
                        data.get("key", ""),
                        status=data.get("status"),
                        application_date=data.get("application_date"),
                        contact=data.get("contact"),
                        follow_up_date=data.get("follow_up_date"),
                        notes=data.get("notes"),
                    )
                    if ok:
                        save_state_fn(state)
                self._send_json(200 if ok else 404, {"ok": ok})
            elif self.path == "/api/outreach":
                with lock:
                    state = load_state_fn()
                    ok = update_outreach(
                        state,
                        data.get("contact_id", ""),
                        status=data.get("status"),
                        notes=data.get("notes"),
                    )
                    if ok:
                        save_state_fn(state)
                self._send_json(200 if ok else 404, {"ok": ok})
            elif self.path == "/api/refresh":
                with lock:
                    try:
                        refresh_fn()
                        self._send_json(200, {"ok": True})
                    except Exception as e:
                        self._send_json(500, {"ok": False, "error": str(e)})
            else:
                self._send_json(404, {"ok": False, "error": "Unknown endpoint"})

        def log_message(self, fmt, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"Serving Job Intelligence Dashboard at {url} (Ctrl+C to stop)")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard server stopped.")
    finally:
        server.server_close()

