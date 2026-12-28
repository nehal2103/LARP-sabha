"""Plain-code prerequisite graph builder, cycle remover, and schedule planner."""

from __future__ import annotations

import heapq
from typing import Any

from backend.config import MEMORY_CHECK_GAPS, PASS_THRESHOLD

MAX_SKIP_IMPORTANCE = 2   # Only genuinely minor optional topics (1-2/5) may be proposed to skip
MAX_SKIP_HOURS = 2.0      # Never propose skipping a long/time-intensive topic
MAX_SKIP_TIME_SHARE = 0.25  # Never propose skipping >= 25% of the active study plan


def build_graph(raw_concepts: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    """Normalize concepts, remove prerequisite cycles, and return topological order.

    Returns:
        (ordered_concepts, removed_edges) where each removed edge is (prereq, concept).
    """
    by_key: dict[str, dict[str, Any]] = {}
    order_keys: list[str] = []
    for idx, raw in enumerate(raw_concepts):
        name = raw["name"].strip()
        key = name.lower()
        if not name or key in by_key:
            continue
        by_key[key] = {
            "name": name,
            "key": key,
            "orig_pos": idx,
            "raw_prereqs": list(raw.get("prereqs", [])),
            "importance": max(1, min(5, int(raw.get("importance", 3)))),
            "hours": round(max(0.5, min(8.0, float(raw.get("hours", 2.0)))), 2),
        }
        order_keys.append(key)

    # Resolve prerequisites case-insensitively and drop unknown / self references
    prereqs_map: dict[str, list[str]] = {}
    for key in order_keys:
        seen: set[str] = set()
        resolved: list[str] = []
        for p in by_key[key]["raw_prereqs"]:
            pk = p.strip().lower()
            if pk in by_key and pk != key and pk not in seen:
                seen.add(pk)
                resolved.append(pk)
        prereqs_map[key] = resolved

    # Detect and break cycles via DFS (0=unvisited, 1=visiting, 2=done)
    # Edges go prereq -> concept; visiting from concept toward prereqs also finds exact cycles.
    state: dict[str, int] = {k: 0 for k in order_keys}
    removed_edges: list[tuple[str, str]] = []

    def dfs(node: str) -> None:
        state[node] = 1
        kept: list[str] = []
        for prereq in prereqs_map[node]:
            if state[prereq] == 1:
                removed_edges.append((by_key[prereq]["name"], by_key[node]["name"]))
                continue
            if state[prereq] == 0:
                dfs(prereq)
            kept.append(prereq)
        prereqs_map[node] = kept
        state[node] = 2

    for key in order_keys:
        if state[key] == 0:
            dfs(key)

    # Kahn's topological sort prioritized by higher importance, then original position
    dependents: dict[str, list[str]] = {k: [] for k in order_keys}
    indeg: dict[str, int] = {k: len(prereqs_map[k]) for k in order_keys}
    for node, plist in prereqs_map.items():
        for p in plist:
            dependents[p].append(node)

    heap: list[tuple[int, int, str]] = [
        (-by_key[k]["importance"], by_key[k]["orig_pos"], k) for k in order_keys if indeg[k] == 0
    ]
    heapq.heapify(heap)

    ordered: list[dict[str, Any]] = []
    while heap:
        _, _, key = heapq.heappop(heap)
        item = by_key[key]
        ordered.append(
            {
                "name": item["name"],
                "prereqs": [by_key[p]["name"] for p in prereqs_map[key]],
                "importance": item["importance"],
                "hours": item["hours"],
            }
        )
        for dep in dependents[key]:
            indeg[dep] -= 1
            if indeg[dep] == 0:
                heapq.heappush(heap, (-by_key[dep]["importance"], by_key[dep]["orig_pos"], dep))

    return ordered, removed_edges


def remaining_hours(concept: dict[str, Any]) -> float:
    """Study time still planned for a concept, after days already marked complete."""
    return round(max(0.0, float(concept["hours"]) - float(concept.get("studied_hours") or 0.0)), 2)


def _to_study(concepts: list[dict[str, Any]], pass_threshold: float) -> list[dict[str, Any]]:
    return [
        c
        for c in concepts
        if not c["skipped"] and c["mastery"] < pass_threshold and remaining_hours(c) > 0
    ]


def plan_today(
    concepts: list[dict[str, Any]],
    current_day: int,
    hours_per_day: float,
    pass_threshold: float = PASS_THRESHOLD,
) -> list[dict[str, Any]]:
    """List today's work as [{"name", "hours"}]: everything due, plus a start on what comes next."""
    budget = float(hours_per_day)
    today: list[dict[str, Any]] = []
    for c in _to_study(concepts, pass_threshold):
        left = remaining_hours(c)
        is_due = c["due_day"] is not None and int(c["due_day"]) <= current_day
        hours = left if is_due else round(min(left, max(budget, 0.0)), 2)
        if hours > 0:
            today.append({"name": c["name"], "hours": hours})
            budget -= hours
    return today


def memory_check_day(concept: dict[str, Any], deadline_day: int) -> int | None:
    """Day a mastered concept should be checked again, or None if no check is needed.

    The last useful day is the one before the deadline. Worked out from the last pass each time,
    so it always follows the current deadline.
    """
    passed_day = concept["passed_day"]
    if concept["skipped"] or passed_day is None or concept["mastery"] < PASS_THRESHOLD:
        return None
    last = int(deadline_day) - 1
    if last <= int(passed_day):
        return None
    gap = MEMORY_CHECK_GAPS[min(int(concept["passes"]), len(MEMORY_CHECK_GAPS)) - 1]
    return min(int(passed_day) + gap, last)


def plan_sessions(
    concepts: list[dict[str, Any]],
    current_day: int,
    deadline_day: int,
    hours_per_day: float,
    pass_threshold: float = PASS_THRESHOLD,
) -> tuple[list[dict[str, Any]], float]:
    """Lay the remaining study out as [{"day", "name", "hours"}], never exceeding the daily hours.

    Also returns the hours that do not fit before the deadline.
    """
    sessions: list[dict[str, Any]] = []
    day, free = int(current_day), float(hours_per_day)
    unplaced = 0.0
    for c in _to_study(concepts, pass_threshold):
        left = remaining_hours(c)
        while left > 0 and day < deadline_day:
            hours = round(min(left, free), 2)
            if hours > 0:
                sessions.append({"day": day, "name": c["name"], "hours": hours})
            left = round(left - hours, 2)
            free = round(free - hours, 2)
            if free <= 0:
                day, free = day + 1, float(hours_per_day)
        unplaced += left
    return sessions, round(unplaced, 2)


def compute_schedule(
    concepts: list[dict[str, Any]],
    current_day: int,
    deadline_day: int,
    hours_per_day: float,
    pass_threshold: float = PASS_THRESHOLD,
) -> dict[str, Any]:
    """Assign due days respecting dependencies, importance, and available hours.

    Core concepts (importance >= 4 or tied for highest importance) are never
    proposed for skipping — the paper's main topic must stay in the plan even
    when it is a leaf node with no dependents.

    Returns:
        {
          "due_days": {concept_name: due_day},
          "shortfall_hours": float,
          "total_remaining_hours": float,
          "capacity_hours": float,
          "skip_proposal": concept_name | None,
          "skip_blocked_reason": str | None,
        }
    """
    hpd = max(0.25, float(hours_per_day))
    remaining_days = max(0, int(deadline_day) - int(current_day))
    capacity = round(remaining_days * hpd, 2)
    last_study_day = max(current_day, deadline_day - 1)

    active = [c for c in concepts if not c["skipped"]]
    todo = _to_study(active, pass_threshold)

    # Ensure concepts are processed in prerequisite order
    todo_by_name = {c["name"]: c for c in todo}
    due_days: dict[str, int] = {}
    used_hours = 0.0

    for c in todo:
        used_hours += remaining_hours(c)
        # Day index based on cumulative study hours
        raw_due = current_day + int(max(used_hours - 1e-6, 0.0) // hpd)
        # Never schedule before any unfinished prerequisite
        for p in c["prereqs"]:
            if p in todo_by_name and p in due_days:
                raw_due = max(raw_due, due_days[p])
        due_days[c["name"]] = min(raw_due, last_study_day)

    shortfall = round(max(0.0, used_hours - capacity), 2)
    skip_proposal: str | None = None
    skip_blocked_reason: str | None = None
    if shortfall > 0:
        needed_by_others = {p for c in active for p in c["prereqs"]}
        leaves = [c for c in todo if c["name"] not in needed_by_others]
        max_imp = max((int(c["importance"]) for c in active), default=5)
        total_active_hours = sum(float(c["hours"]) for c in active) or 1.0
        # Only genuinely minor, quick optional leaves may ever be suggested for skipping:
        # never core/moderate topics (importance >= 3) and never long/heavy topics.
        skippable = [
            c
            for c in leaves
            if int(c["importance"]) <= MAX_SKIP_IMPORTANCE
            and int(c["importance"]) < max_imp
            and float(c["hours"]) <= MAX_SKIP_HOURS
            and (float(c["hours"]) / total_active_hours) < MAX_SKIP_TIME_SHARE
        ]
        if skippable:
            # Prefer lowest importance and smallest optional detour (never longest!)
            candidate = min(
                skippable, key=lambda c: (int(c["importance"]), float(c["hours"]), -int(c["pos"]))
            )
            skip_proposal = candidate["name"]
        elif leaves:
            skip_blocked_reason = (
                "No minor optional topic can be safely skipped without dropping an important or "
                "substantial part of the paper (importance ≥ 3, > 2h, or ≥ 25% of study time). "
                "Extend the deadline or increase daily study hours instead."
            )
        elif todo:
            skip_blocked_reason = (
                "No leaf concept is available to skip without breaking prerequisite dependencies. "
                "Extend the deadline or increase daily study hours instead."
            )

    return {
        "due_days": due_days,
        "shortfall_hours": shortfall,
        "total_remaining_hours": round(used_hours, 2),
        "capacity_hours": capacity,
        "skip_proposal": skip_proposal,
        "skip_blocked_reason": skip_blocked_reason,
    }


def check_scheduling_correctness(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """Verify completed/running tasks respected their prerequisite task dependencies."""
    by_id = {t["id"]: t for t in tasks}
    checked = 0
    violations: list[dict[str, Any]] = []
    for t in tasks:
        if t["status"] not in ("done", "running"):
            continue
        checked += 1
        for dep_id in t.get("deps", []):
            dep = by_id.get(dep_id)
            if dep is None:
                violations.append({"task_id": t["id"], "dep_id": dep_id, "reason": "missing dependency"})
            elif dep["status"] not in ("done", "skipped"):
                violations.append(
                    {
                        "task_id": t["id"],
                        "dep_id": dep_id,
                        "reason": f"dependency status is {dep['status']}",
                    }
                )
    rate = None if checked == 0 else round((checked - len({v["task_id"] for v in violations})) / checked, 3)
    return {"checked": checked, "violations": violations, "rate": rate}
