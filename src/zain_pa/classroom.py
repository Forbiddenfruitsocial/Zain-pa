"""Read-only Google Classroom queries, formatted as plain text for Claude.

Every function takes a googleapiclient Classroom `service` so it can be tested
with a fake.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

DONE_STATES = {"TURNED_IN", "RETURNED"}
STATE_LABELS = {
    "NEW": "not started",
    "CREATED": "started, not turned in",
    "TURNED_IN": "turned in",
    "RETURNED": "returned by teacher",
    "RECLAIMED_BY_STUDENT": "unsubmitted (needs to be turned in again)",
}
WORK_TYPE_LABELS = {
    "ASSIGNMENT": "Assignment",
    "SHORT_ANSWER_QUESTION": "Question (short answer)",
    "MULTIPLE_CHOICE_QUESTION": "Question (multiple choice)",
}


# ---------- helpers ----------

def _paged(request_fn, key: str, **kwargs) -> list[dict]:
    """Collect all pages of a list call."""
    items: list[dict] = []
    token = None
    while True:
        params = dict(kwargs)
        if token:
            params["pageToken"] = token
        resp = request_fn(**params).execute()
        items.extend(resp.get(key, []))
        token = resp.get("nextPageToken")
        if not token:
            return items


def due_datetime(cw: dict) -> datetime | None:
    """Classroom stores due date/time in UTC. Returns an aware datetime or None."""
    d = cw.get("dueDate")
    if not d or not d.get("year"):
        return None
    t = cw.get("dueTime") or {}
    if not t:
        # Date with no time: Classroom shows it as due end of day.
        return datetime(d["year"], d["month"], d["day"], 23, 59, tzinfo=timezone.utc)
    return datetime(
        d["year"], d["month"], d["day"], t.get("hours", 0), t.get("minutes", 0), tzinfo=timezone.utc
    )


def fmt_due(dt: datetime | None, now: datetime) -> str:
    if dt is None:
        return "no due date"
    local = dt.astimezone()
    days = (local.date() - now.astimezone().date()).days
    when = local.strftime("%a %b %-d, %-I:%M %p")
    if days == 0:
        rel = "today"
    elif days == 1:
        rel = "tomorrow"
    elif days == -1:
        rel = "yesterday"
    elif days > 1:
        rel = f"in {days} days"
    else:
        rel = f"{-days} days ago"
    return f"{when} ({rel})"


def status_of(cw: dict, sub: dict | None, now: datetime) -> str:
    state = (sub or {}).get("state", "NEW")
    label = STATE_LABELS.get(state, state.lower())
    due = due_datetime(cw)
    if state not in DONE_STATES and due and due < now:
        label = f"MISSING - {label}"
    elif sub and sub.get("late"):
        label += ", marked late"
    grade = (sub or {}).get("assignedGrade")
    if grade is not None:
        mx = cw.get("maxPoints")
        label += f", grade {grade:g}/{mx:g}" if mx else f", grade {grade:g}"
    return label


def fmt_materials(materials: Iterable[dict]) -> list[str]:
    out = []
    for m in materials or []:
        if "driveFile" in m:
            f = m["driveFile"].get("driveFile", {})
            out.append(f"Drive file: {f.get('title', '(untitled)')} {f.get('alternateLink', '')}".strip())
        elif "youtubeVideo" in m:
            v = m["youtubeVideo"]
            out.append(f"YouTube: {v.get('title', '')} {v.get('alternateLink', '')}".strip())
        elif "link" in m:
            l = m["link"]
            out.append(f"Link: {l.get('title') or l.get('url')} {l.get('url', '')}".strip())
        elif "form" in m:
            f = m["form"]
            out.append(f"Google Form: {f.get('title', '')} {f.get('formUrl', '')}".strip())
    return out


def _courses(service, include_archived: bool = False) -> list[dict]:
    states = ["ACTIVE", "ARCHIVED"] if include_archived else ["ACTIVE"]
    return _paged(service.courses().list, "courses", studentId="me", courseStates=states)


def _coursework(service, course_id: str) -> list[dict]:
    return _paged(
        service.courses().courseWork().list,
        "courseWork",
        courseId=course_id,
        courseWorkStates=["PUBLISHED"],
    )


def _my_submissions(service, course_id: str) -> dict[str, dict]:
    subs = _paged(
        service.courses().courseWork().studentSubmissions().list,
        "studentSubmissions",
        courseId=course_id,
        courseWorkId="-",
        userId="me",
    )
    return {s["courseWorkId"]: s for s in subs}


def _course_name(service, course_id: str) -> str:
    c = service.courses().get(id=course_id).execute()
    return c.get("name", course_id)


# ---------- tool implementations ----------

def list_classes(service, include_archived: bool = False) -> str:
    courses = _courses(service, include_archived)
    if not courses:
        return "No classes found for this account."
    lines = [f"{len(courses)} class(es):"]
    for c in courses:
        extra = " | ".join(x for x in [c.get("section"), c.get("room")] if x)
        arch = " [archived]" if c.get("courseState") == "ARCHIVED" else ""
        lines.append(
            f"- {c['name']}{arch}" + (f" ({extra})" if extra else "")
            + f"\n  course_id: {c['id']}\n  link: {c.get('alternateLink', '')}"
        )
    return "\n".join(lines)


def whats_due(service, days_ahead: int = 7, now: datetime | None = None) -> str:
    """Missing work + work due in the next N days + undated work not yet turned in, across all classes."""
    now = now or datetime.now(timezone.utc)
    horizon = now + timedelta(days=days_ahead)
    missing, upcoming, undated = [], [], []
    for c in _courses(service):
        subs = _my_submissions(service, c["id"])
        for cw in _coursework(service, c["id"]):
            sub = subs.get(cw["id"])
            state = (sub or {}).get("state", "NEW")
            if state in DONE_STATES:
                continue
            due = due_datetime(cw)
            row = (due, c["name"], cw, sub)
            if due is None:
                undated.append(row)
            elif due < now:
                missing.append(row)
            elif due <= horizon:
                upcoming.append(row)

    def render(rows, sort=True):
        if sort:
            rows = sorted(rows, key=lambda r: r[0])
        return [
            f"- [{name}] {cw.get('title')} - due {fmt_due(due, now)} - {status_of(cw, sub, now)}"
            f"\n  course_id: {cw['courseId']}  assignment_id: {cw['id']}  link: {cw.get('alternateLink', '')}"
            for due, name, cw, sub in rows
        ]

    out = [f"Now: {fmt_due(now, now).split(' (')[0]}"]
    out.append(f"\nMISSING / PAST DUE ({len(missing)}):")
    out += render(missing) or ["- nothing missing"]
    out.append(f"\nDUE IN THE NEXT {days_ahead} DAYS ({len(upcoming)}):")
    out += render(upcoming) or ["- nothing due"]
    out.append(f"\nNO DUE DATE, NOT TURNED IN ({len(undated)}):")
    out += render(undated, sort=False) or ["- none"]
    return "\n".join(out)


def list_assignments(service, course_id: str, only_open: bool = False, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    name = _course_name(service, course_id)
    subs = _my_submissions(service, course_id)
    work = _coursework(service, course_id)
    rows = []
    for cw in work:
        sub = subs.get(cw["id"])
        if only_open and (sub or {}).get("state") in DONE_STATES:
            continue
        rows.append((due_datetime(cw), cw, sub))
    far = datetime.max.replace(tzinfo=timezone.utc)
    rows.sort(key=lambda r: r[0] or far, reverse=True)
    if not rows:
        return f"{name}: no {'open ' if only_open else ''}classwork."
    lines = [f"{name}: {len(rows)} item(s), newest due date first"]
    for due, cw, sub in rows:
        lines.append(
            f"- {cw.get('title')} ({WORK_TYPE_LABELS.get(cw.get('workType'), 'Classwork')})"
            f" - due {fmt_due(due, now)} - {status_of(cw, sub, now)}"
            f"\n  assignment_id: {cw['id']}"
        )
    return "\n".join(lines)


def get_assignment(service, course_id: str, assignment_id: str, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    cw = service.courses().courseWork().get(courseId=course_id, id=assignment_id).execute()
    subs = _paged(
        service.courses().courseWork().studentSubmissions().list,
        "studentSubmissions",
        courseId=course_id,
        courseWorkId=assignment_id,
        userId="me",
    )
    sub = subs[0] if subs else None
    lines = [
        f"Title: {cw.get('title')}",
        f"Class: {_course_name(service, course_id)}",
        f"Type: {WORK_TYPE_LABELS.get(cw.get('workType'), 'Classwork')}",
        f"Due: {fmt_due(due_datetime(cw), now)}",
        f"Points: {cw.get('maxPoints', 'ungraded')}",
        f"Zain's status: {status_of(cw, sub, now)}",
        f"Open in Classroom: {cw.get('alternateLink', '')}",
        "",
        "Instructions:",
        cw.get("description") or "(no written instructions - check attachments)",
    ]
    mats = fmt_materials(cw.get("materials", []))
    if mats:
        lines += ["", "Teacher attachments:"] + [f"- {m}" for m in mats]
    mc = cw.get("multipleChoiceQuestion")
    if mc:
        lines += ["", "Choices:"] + [f"- {c}" for c in mc.get("choices", [])]
    if sub:
        att = (sub.get("assignmentSubmission") or {}).get("attachments", [])
        mine = fmt_materials(att)
        if mine:
            lines += ["", "Zain's attached work:"] + [f"- {m}" for m in mine]
        if sub.get("shortAnswerSubmission"):
            lines += ["", f"Zain's answer: {sub['shortAnswerSubmission'].get('answer', '')}"]
        if sub.get("multipleChoiceSubmission"):
            lines += ["", f"Zain's choice: {sub['multipleChoiceSubmission'].get('answer', '')}"]
    return "\n".join(lines)


def list_announcements(service, course_id: str, limit: int = 10) -> str:
    resp = service.courses().announcements().list(
        courseId=course_id, announcementStates=["PUBLISHED"], pageSize=limit, orderBy="updateTime desc"
    ).execute()
    anns = resp.get("announcements", [])
    name = _course_name(service, course_id)
    if not anns:
        return f"{name}: no announcements."
    lines = [f"{name}: latest {len(anns)} announcement(s)"]
    for a in anns:
        when = a.get("updateTime", "")[:10]
        lines.append(f"\n[{when}] {a.get('text', '').strip()}")
        for m in fmt_materials(a.get("materials", [])):
            lines.append(f"  - {m}")
    return "\n".join(lines)


def list_materials(service, course_id: str) -> str:
    mats = _paged(
        service.courses().courseWorkMaterials().list,
        "courseWorkMaterial",
        courseId=course_id,
        courseWorkMaterialStates=["PUBLISHED"],
    )
    topics = {t["topicId"]: t["name"] for t in _paged(service.courses().topics().list, "topic", courseId=course_id)}
    name = _course_name(service, course_id)
    if not mats:
        return f"{name}: no class materials posted."
    lines = [f"{name}: {len(mats)} material post(s)"]
    for m in mats:
        topic = topics.get(m.get("topicId"), "No topic")
        lines.append(f"\n- {m.get('title')} [topic: {topic}]")
        if m.get("description"):
            lines.append(f"  {m['description'].strip()}")
        for x in fmt_materials(m.get("materials", [])):
            lines.append(f"  - {x}")
    return "\n".join(lines)


def class_info(service, course_id: str) -> str:
    c = service.courses().get(id=course_id).execute()
    teachers = _paged(service.courses().teachers().list, "teachers", courseId=course_id)
    topics = _paged(service.courses().topics().list, "topic", courseId=course_id)
    lines = [
        f"Class: {c.get('name')}",
        f"Section: {c.get('section', '-')}",
        f"Room: {c.get('room', '-')}",
        f"Link: {c.get('alternateLink', '')}",
        "Teachers: " + (", ".join(t.get("profile", {}).get("name", {}).get("fullName", "?") for t in teachers) or "-"),
        "Topics (how Classwork is organized): " + (", ".join(t["name"] for t in topics) or "none"),
    ]
    if c.get("descriptionHeading") or c.get("description"):
        lines += ["", c.get("descriptionHeading", ""), c.get("description", "")]
    return "\n".join(l for l in lines if l is not None)


def grades(service, course_id: str, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    name = _course_name(service, course_id)
    subs = _my_submissions(service, course_id)
    work = {cw["id"]: cw for cw in _coursework(service, course_id)}
    rows = []
    earned = possible = 0.0
    for cw_id, sub in subs.items():
        cw = work.get(cw_id)
        if not cw or sub.get("assignedGrade") is None:
            continue
        g, mx = sub["assignedGrade"], cw.get("maxPoints")
        rows.append(f"- {cw.get('title')}: {g:g}" + (f"/{mx:g}" if mx else ""))
        if mx:
            earned += g
            possible += mx
    if not rows:
        return f"{name}: no grades returned yet."
    lines = [f"{name}: {len(rows)} graded item(s)"] + rows
    if possible:
        lines.append(
            f"\nSimple points total: {earned:g}/{possible:g} ({100 * earned / possible:.1f}%). "
            "This ignores any grade categories or weighting the teacher uses, so the real class grade may differ."
        )
    return "\n".join(lines)
