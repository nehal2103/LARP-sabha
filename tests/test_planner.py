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
        {"name": "HeavyLeaf", "pos": 2, "prereqs": ["Root"], "importance": 2, "hours": 3.0, "mastery": 0.0, "skipped": 0},
        {"name": "MinorSideNote", "pos": 3, "prereqs": ["Root"], "importance": 2, "hours": 1.0, "mastery": 0.0, "skipped": 0},
    ]
    sched = planner.compute_schedule(concepts, current_day=0, deadline_day=3, hours_per_day=2.0)
    assert sched["shortfall_hours"] == 4.0
    # Root is not a leaf; HeavyLeaf is 3h (long/heavy); MinorSideNote is minor & short (1h, 10% of plan)
    assert sched["skip_proposal"] == "MinorSideNote"
    assert sched["due_days"]["Core"] >= sched["due_days"]["Root"]


def test_compute_schedule_blocks_skip_for_moderate_or_heavy_topics():
    concepts = [
        {"name": "CoreA", "pos": 0, "prereqs": [], "importance": 5, "hours": 3.0, "mastery": 0.0, "skipped": 0},
        {"name": "ModerateLeaf", "pos": 1, "prereqs": ["CoreA"], "importance": 3, "hours": 1.0, "mastery": 0.0, "skipped": 0},
        {"name": "LongMinorLeaf", "pos": 2, "prereqs": ["CoreA"], "importance": 2, "hours": 3.0, "mastery": 0.0, "skipped": 0},
    ]
    sched = planner.compute_schedule(concepts, current_day=0, deadline_day=2, hours_per_day=2.0)
    assert sched["shortfall_hours"] == 3.0
    assert sched["skip_proposal"] is None
    assert sched["skip_blocked_reason"] is not None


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


def test_check_scheduling_correctness_returns_none_when_unmeasured():
    assert planner.check_scheduling_correctness([])["rate"] is None


def test_compute_schedule_never_proposes_skipping_main_paper_topic():
    concepts = [
        {"name": "Vectors", "pos": 0, "prereqs": [], "importance": 5, "hours": 3.0, "mastery": 0.0, "skipped": 0},
        {"name": "Attention", "pos": 1, "prereqs": ["Vectors"], "importance": 5, "hours": 3.0, "mastery": 0.0, "skipped": 0},
        {"name": "Transformer architecture", "pos": 2, "prereqs": ["Attention"], "importance": 5, "hours": 3.0, "mastery": 0.0, "skipped": 0},
    ]
    sched = planner.compute_schedule(concepts, current_day=0, deadline_day=2, hours_per_day=2.0)
    assert sched["shortfall_hours"] == 5.0
    assert sched["skip_proposal"] is None
    assert sched["skip_blocked_reason"] is not None
    assert "important" in sched["skip_blocked_reason"].lower()
