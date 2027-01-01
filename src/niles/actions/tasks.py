# SPDX-License-Identifier: AGPL-3.0-only
"""Vikunja task management actions."""

import logging
from datetime import datetime

import httpx

logger = logging.getLogger(__name__)


def parse_priority(value: object) -> int:
    """Accept 0 to 4, also as text. Anything else is refused instead of being dropped."""
    if value in (None, ""):
        return 0
    text = "" if isinstance(value, bool) else str(value).strip()
    if text not in ("0", "1", "2", "3", "4"):
        raise ValueError("Priorität ungültig. Erlaubt: 0 keine, 1 niedrig, 2 mittel, 3 hoch, 4 dringend.")
    return int(text)


def parse_due_date(value: object) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        return datetime.fromisoformat(value)  # type: ignore[arg-type]  # other types raise TypeError
    except (TypeError, ValueError) as exc:
        raise ValueError("Fälligkeit ungültig. Erwartet: ISO-Datum, z. B. 2026-02-24T14:00.") from exc


class TasksAction:
    """Interface to Vikunja REST API for task management."""

    def __init__(
        self,
        api_url: str,
        api_token: str,
        client: httpx.AsyncClient | None = None,
    ):
        self.api_url = api_url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {api_token}"}
        self._default_project_id: int | None = None
        # TasksAction is created per-request with user-specific credentials,
        # so a fallback client is acceptable here (short-lived, not leaked).
        self._client = client or httpx.AsyncClient(timeout=10)

    async def _get_default_project_id(self) -> int | None:
        """Get the first available project ID (cached)."""
        if self._default_project_id is not None:
            return self._default_project_id
        resp = await self._client.get(
            f"{self.api_url}/projects",
            headers=self.headers,
            timeout=10,
        )
        resp.raise_for_status()
        projects = resp.json()
        if projects:
            self._default_project_id = projects[0]["id"]
            return self._default_project_id
        return None

    async def find_project_by_name(self, name: str) -> int | None:
        """Find a project ID by name (case-insensitive)."""
        resp = await self._client.get(
            f"{self.api_url}/projects",
            headers=self.headers,
            timeout=10,
        )
        resp.raise_for_status()
        for project in resp.json():
            if project["title"].lower() == name.lower():
                return project["id"]
        return None

    async def list_tasks(
        self,
        project: str = "",
        include_done: bool = False,
        *,
        include_project_id: bool = False,
    ) -> list[dict]:
        """List tasks, optionally filtered by project."""
        # Vikunja API: GET /api/v1/tasks
        # Note: limited to 50 tasks (no pagination). Users with more
        # tasks should use the Vikunja Web-UI for the full list.
        params: dict[str, str | int] = {
            "sort_by": "due_date",
            "order_by": "asc",
            "per_page": 50,
        }
        if not include_done:
            params["filter"] = "done = false"

        resp = await self._client.get(
            f"{self.api_url}/tasks",
            headers=self.headers,
            params=params,
            timeout=10,
        )
        resp.raise_for_status()
        tasks = resp.json()

        # Filter by project name if specified
        if project:
            project_id = await self.find_project_by_name(project)
            if project_id:
                tasks = [t for t in tasks if t.get("project_id") == project_id]
            else:
                return []

        # Simplify output for LLM context
        result = []
        for t in tasks:
            task = {
                "id": t["id"],
                "title": t["title"],
                "done": t.get("done", False),
            }
            if include_project_id:
                task["project_id"] = t.get("project_id")
            if t.get("due_date") and t["due_date"] != "0001-01-01T00:00:00Z":
                task["due_date"] = t["due_date"]
            if t.get("priority", 0) > 0:
                priorities = {1: "niedrig", 2: "mittel", 3: "hoch", 4: "dringend"}
                task["priority"] = priorities.get(t["priority"], str(t["priority"]))
            if t.get("description"):
                task["description"] = t["description"][:200]
            result.append(task)

        return result

    async def create_task(
        self,
        title: str,
        description: str = "",
        due_date: str = "",
        priority: int = 0,
        project: str = "",
    ) -> dict:
        """Create a new task in Vikunja."""
        try:
            priority, due = parse_priority(priority), parse_due_date(due_date)
        except ValueError as exc:
            return {"error": str(exc)}

        # Resolve project
        project_id = None
        if project:
            project_id = await self.find_project_by_name(project)
            if not project_id:
                return {"error": f"Projekt '{project}' nicht gefunden"}
        if not project_id:
            project_id = await self._get_default_project_id()
            if not project_id:
                return {"error": "Kein Projekt verfügbar"}

        payload: dict = {"title": title}
        if description:
            payload["description"] = description
        if due:
            # Vikunja expects a full ISO datetime.
            payload["due_date"] = due.strftime("%Y-%m-%dT%H:%M:%SZ")
        if priority:
            payload["priority"] = priority

        try:
            resp = await self._client.put(
                f"{self.api_url}/projects/{project_id}/tasks",
                headers=self.headers,
                json=payload,
                timeout=10,
            )
        except httpx.TransportError:
            return {"uncertain": True}
        if resp.status_code >= 500 or resp.status_code == 408:
            return {"uncertain": True}
        if resp.status_code >= 400:
            logger.error("Vikunja create_task: HTTP %s", resp.status_code)
            return {"error": f"Aufgabe konnte nicht erstellt werden (HTTP {resp.status_code})"}
        try:
            task = resp.json()
            task_id = task.get("id") if isinstance(task, dict) else None
            if not 200 <= resp.status_code < 300 or type(task_id) is not int or task_id <= 0:
                return {"uncertain": True}
            # A successful write response alone does not confirm persistence.
            check = await self._client.get(f"{self.api_url}/tasks/{task_id}", headers=self.headers, timeout=10)
            if check.status_code != 200:
                return {"uncertain": True}
            saved = check.json()
        except httpx.TransportError, ValueError:
            return {"uncertain": True}
        expected = {"id": task_id, "title": title, "project_id": project_id}
        if not isinstance(saved, dict) or any(saved.get(key) != value for key, value in expected.items()):
            return {"uncertain": True}
        return {"created": True, **expected}

    async def find_task(self, title: str) -> dict:
        """Find an open task by title without completing it.

        Returns the task identity, project and title on success, or an error dict with
        optional "matches" list when multiple tasks match.
        """
        tasks = await self.list_tasks(include_done=False, include_project_id=True)
        title_lower = title.lower()
        matches = [t for t in tasks if title_lower in t["title"].lower()]
        if not matches:
            return {"error": f"Keine offene Aufgabe gefunden: '{title}'"}
        if len(matches) > 1:
            return {
                "error": "Mehrere Aufgaben gefunden. Welche meinst du?",
                "matches": [m["title"] for m in matches[:5]],
            }
        return {key: matches[0].get(key) for key in ("id", "project_id", "title")}

    async def complete_task(self, title: str, *, expected_id: int | None = None, project_id: int | None = None) -> dict:
        """Resolve the title and revalidate the confirmed target immediately before writing."""
        found = await self.find_task(title)
        if "error" in found:
            return found
        if expected_id is not None or project_id is not None:
            expected = {"id": expected_id, "project_id": project_id, "title": title}
            if not expected_id or not project_id or found != expected or await self.find_task(title) != expected:
                return {"error": "Aufgabe geändert. Bitte erneut auswählen."}
        task_id = found["id"]
        resp = await self._client.post(
            f"{self.api_url}/tasks/{task_id}",
            headers=self.headers,
            json={"done": True},
            timeout=10,
        )
        resp.raise_for_status()

        return {"completed": True, "title": found["title"]}
