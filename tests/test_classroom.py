"""Tests against a fake Classroom service (no Google account needed)."""

from datetime import datetime, timezone

from zain_pa import classroom as cr
from zain_pa.guide import how_to

NOW = datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc)

DATA = {
    "courses": [{"id": "c1", "name": "Math 7", "section": "P2", "alternateLink": "https://cls/c1", "courseState": "ACTIVE"}],
    "courseWork": {
        "c1": [
            {"id": "w1", "courseId": "c1", "title": "Fractions WS", "workType": "ASSIGNMENT", "maxPoints": 10,
             "dueDate": {"year": 2026, "month": 12, "day": 3}, "dueTime": {"hours": 23, "minutes": 59},
             "description": "Do odd problems.", "materials": [{"driveFile": {"driveFile": {"title": "WS.pdf", "alternateLink": "https://d/ws"}}}]},
            {"id": "w2", "courseId": "c1", "title": "Quiz prep", "workType": "ASSIGNMENT", "maxPoints": 20,
             "dueDate": {"year": 2026, "month": 12, "day": 7}, "dueTime": {"hours": 4}},
            {"id": "w3", "courseId": "c1", "title": "Reading log", "workType": "ASSIGNMENT"},
            {"id": "w4", "courseId": "c1", "title": "Done thing", "workType": "ASSIGNMENT", "maxPoints": 5,
             "dueDate": {"year": 2026, "month": 12, "day": 1}},
            {"id": "w5", "courseId": "c1", "title": "Far future", "workType": "ASSIGNMENT",
             "dueDate": {"year": 2027, "month": 1, "day": 30}},
        ]
    },
    "studentSubmissions": {
        "c1": [
            {"courseWorkId": "w1", "state": "CREATED"},
            {"courseWorkId": "w4", "state": "RETURNED", "assignedGrade": 4, "late": True},
        ]
    },
}


class Req:
    def __init__(self, resp):
        self.resp = resp

    def execute(self):
        return self.resp


class Node:
    """Mimics googleapiclient's chained resource objects."""

    def __init__(self, path=()):
        self.path = path

    def __getattr__(self, name):
        return lambda: Node(self.path + (name,))

    def list(self, **kw):
        leaf = self.path[-1]
        cid = kw.get("courseId")
        if leaf == "courses":
            return Req({"courses": DATA["courses"]})
        if leaf == "courseWork":
            return Req({"courseWork": DATA["courseWork"][cid]})
        if leaf == "studentSubmissions":
            subs = DATA["studentSubmissions"][cid]
            if kw["courseWorkId"] != "-":
                subs = [s for s in subs if s["courseWorkId"] == kw["courseWorkId"]]
            return Req({"studentSubmissions": subs})
        return Req({})

    def get(self, **kw):
        if self.path[-1] == "courses":
            return Req(next(c for c in DATA["courses"] if c["id"] == kw["id"]))
        return Req(next(w for w in DATA["courseWork"][kw["courseId"]] if w["id"] == kw["id"]))


svc = Node()


def test_whats_due_buckets():
    out = cr.whats_due(svc, days_ahead=7, now=NOW)
    missing, rest = out.split("DUE IN THE NEXT")
    upcoming, undated = rest.split("NO DUE DATE")
    assert "Fractions WS" in missing and "MISSING" in missing
    assert "Quiz prep" in upcoming
    assert "Reading log" in undated
    assert "Done thing" not in out  # returned work is hidden
    assert "Far future" not in out  # outside the window


def test_assignment_detail():
    out = cr.get_assignment(svc, "c1", "w1", now=NOW)
    assert "Do odd problems." in out
    assert "WS.pdf https://d/ws" in out
    assert "MISSING - started, not turned in" in out


def test_grades_total():
    out = cr.grades(svc, "c1", now=NOW)
    assert "Done thing: 4/5" in out
    assert "80.0%" in out


def test_list_assignments_open_only():
    out = cr.list_assignments(svc, "c1", only_open=True, now=NOW)
    assert "Done thing" not in out and "Fractions WS" in out


def test_how_to():
    assert "Turn in" in how_to("turn in")
    assert "Available topics" in how_to("nonsense")
