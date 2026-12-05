"""MCP server for Zain's PA: read-only Google Classroom tools + PA persona.

`build_server()` makes the server. Local mode (stdio) reads the Google token
from disk; web mode (see web.py) passes an auth provider and a service factory
that uses the signed-in user's Google token.
"""

from __future__ import annotations

import functools
from typing import Any, Callable

from google.auth.exceptions import RefreshError
from googleapiclient.errors import HttpError
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import classroom as cr
from .auth import NotLoggedIn, classroom_service
from .guide import PERSONA, how_to

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=True)


def _local_service_factory() -> Callable[[], Any]:
    cache: dict[str, Any] = {}

    def factory():
        if "svc" not in cache:
            cache["svc"] = classroom_service()
        return cache["svc"]

    return factory


def _safe(fn):
    """Return clear text errors to Claude instead of stack traces."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except NotLoggedIn as e:
            return f"ERROR: {e}"
        except RefreshError:
            return "ERROR: Google sign-in expired. Sign in again (web: disconnect and reconnect the PA in Claude's connector settings; local: run `zain-pa login`)."
        except HttpError as e:
            status = getattr(e.resp, "status", "?")
            hint = {
                403: "Google refused access. The school admin may not allow this app, or the Classroom API is not enabled in the Google Cloud project.",
                404: "Not found. Check the course_id / assignment_id (use list_classes or whats_due to get them).",
                401: "Sign-in problem. Sign in to Google again.",
            }.get(status, "")
            return f"ERROR: Google Classroom API returned {status}. {hint}\nDetails: {getattr(e, 'reason', e)}"

    return wrapper


def build_server(service_factory: Callable[[], Any] | None = None, **server_kwargs) -> MCPServer:
    svc = service_factory or _local_service_factory()
    mcp = MCPServer(
        name="zain-pa",
        title="Zain's PA",
        instructions=PERSONA,
        version="0.2.0",
        **server_kwargs,
    )

    @mcp.tool(annotations=READ_ONLY)
    @_safe
    def whats_due(days_ahead: int = 7) -> str:
        """Zain's to-do across ALL classes: missing/past-due work, work due in the next `days_ahead` days, and undated work not yet turned in. Start here for "what do I have to do?"."""
        return cr.whats_due(svc(), days_ahead=max(1, min(days_ahead, 60)))

    @mcp.tool(annotations=READ_ONLY)
    @_safe
    def list_classes(include_archived: bool = False) -> str:
        """List Zain's Google Classroom classes with their course_id and link."""
        return cr.list_classes(svc(), include_archived)

    @mcp.tool(annotations=READ_ONLY)
    @_safe
    def class_info(course_id: str) -> str:
        """Details for one class: teachers, section, room, and the topics Classwork is organized by."""
        return cr.class_info(svc(), course_id)

    @mcp.tool(annotations=READ_ONLY)
    @_safe
    def list_assignments(course_id: str, only_open: bool = False) -> str:
        """All classwork in one class with due date and Zain's status (not started / turned in / missing / grade). Set only_open=true to hide finished work."""
        return cr.list_assignments(svc(), course_id, only_open)

    @mcp.tool(annotations=READ_ONLY)
    @_safe
    def get_assignment(course_id: str, assignment_id: str) -> str:
        """Full details of one assignment: instructions, teacher attachments, points, due date, Zain's status and what he has attached so far."""
        return cr.get_assignment(svc(), course_id, assignment_id)

    @mcp.tool(annotations=READ_ONLY)
    @_safe
    def list_announcements(course_id: str, limit: int = 10) -> str:
        """Latest announcements from the class Stream."""
        return cr.list_announcements(svc(), course_id, max(1, min(limit, 50)))

    @mcp.tool(annotations=READ_ONLY)
    @_safe
    def list_materials(course_id: str) -> str:
        """Class materials (notes, slides, videos, links) posted on the Classwork tab, grouped by topic."""
        return cr.list_materials(svc(), course_id)

    @mcp.tool(annotations=READ_ONLY)
    @_safe
    def grades(course_id: str) -> str:
        """Grades the teacher has returned in one class, plus a simple points total."""
        return cr.grades(svc(), course_id)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def classroom_how_to(topic: str = "") -> str:
        """Step-by-step instructions for using a Google Classroom feature. Topics: turn_in, unsubmit, attach_files, private_comment, class_comment, todo, calendar, grades, find_materials, missing_work, notifications, join_class, meet. Call with no topic to list them."""
        return how_to(topic)

    @mcp.prompt(title="Hey PA")
    def hey_pa() -> str:
        """Start a session with Zain's PA."""
        return PERSONA + "\nBegin by greeting Zain as his PA and checking what's due with whats_due."

    @mcp.prompt(title="Plan my week")
    def plan_my_week() -> str:
        """Build a simple study plan for the next 7 days."""
        return (
            "Use whats_due with days_ahead=7. Then make Zain a simple day-by-day plan: missing work first, "
            "then the soonest due. Break each item into small steps of 25 minutes or less. Keep it short."
        )

    return mcp


def run() -> None:
    build_server().run("stdio")
