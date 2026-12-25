"""Tests for cycle removal, topological ordering, scheduling, and correctness checks."""

from backend import planner


def test_build_graph_removes_cycles_and_self_loops():
    raw = [
        {"name": "A", "prereqs": ["C", "A", "unknown"], "importance": 5, "hours": 2},
        {"name": "B", "prereqs": ["a"], "importance": 4, "hours": 2},
        {"name": "C", "prereqs": ["B"], "importance": 3, "hours": 1},
    ]
    ordered, removed = planner.build_graph(raw)
    assert len(ordered) == 3
    assert len(removed) >= 1
    # Verify resulting graph is a valid DAG in topological order
    seen = set()
    for c in ordered:
        assert set(c["prereqs"]) <= seen
        seen.add(c["name"])


def test_build_graph_prioritizes_higher_importance():
    raw = [
        {"name": "Low", "prereqs": [], "importance": 1, "hours": 1},
        {"name": "High", "prereqs": [], "importance": 5, "hours": 2},
        {"name": "Mid", "prereqs": [], "importance": 3, "hours": 1},
    ]
    ordered, removed = planner.build_graph(raw)
    assert removed == []
    assert [c["name"] for c in ordered] == ["High", "Mid", "Low"]


def test_compute_schedule_detects_shortfall_and_proposes_lowest_leaf():
    concepts = [
        {"name": "Root", "pos": 0, "prereqs": [], "importance": 1, "hours": 3.0, "mastery": 0.0, "skipped": 0},
        {"name": "Core", "pos": 1, "prereqs": ["Root"], "importance": 5, "hours": 3.0, "mastery": 0.0, "skipped": 0},
        {"name": "Bonus", "pos": 2, "prereqs": ["Root"], "importance": 2, "hours": 2.0, "mastery": 0.0, "skipped": 0},
    ]
    sched = planner.compute_schedule(concepts, current_day=0, deadline_day=3, hours_per_day=2.0)
    assert sched["shortfall_hours"] == 2.0
    # Root has lowest importance (1) but is NOT a leaf because Core and Bonus depend on it.
    assert sched["skip_proposal"] == "Bonus"
    assert sched["due_days"]["Core"] >= sched["due_days"]["Root"]


def test_check_scheduling_correctness_catches_violation():
    tasks = [
        {"id": 1, "status": "pending", "deps": []},
        {"id": 2, "status": "done", "deps": [1]},
        {"id": 3, "status": "done", "deps": []},
    ]
    res = planner.check_scheduling_correctness(tasks)
    assert res["checked"] == 2
    assert len(res["violations"]) == 1
    assert res["violations"][0]["task_id"] == 2
    assert res["rate"] == 0.5
