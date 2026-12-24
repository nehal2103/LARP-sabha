from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ColumnProfile:
    name: str
    inferred_type: str  # numeric, categorical, date, email, id, boolean, text
    null_count: int
    non_null_count: int
    unique_count: int
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    q1: Optional[float] = None
    q3: Optional[float] = None
    mean: Optional[float] = None
    std: Optional[float] = None
    top_values: Dict[Any, int] = field(default_factory=dict)
    dominant_pattern: Optional[str] = None
    is_key_candidate: bool = False


@dataclass
class DetectedIssue:
    row_idx: int
    column: str
    issue_type: str  # missing, blank_marker, duplicate, format, typo, outlier, invalid, derived_mismatch, label_noise
    current_value: Any
    details: str
    detector: str = "Detectors"


@dataclass
class ProposedFix:
    row_idx: int
    column: str
    old_value: Any
    new_value: Any
    reason: str
    agent: str
    confidence: float
    step: int  # 1..7 cleaning order


@dataclass
class ChangeLogEntry:
    row_idx: int
    column: str
    old_value: Any
    new_value: Any
    reason: str
    agent: str
    confidence: float
    status: str  # auto_applied, human_review, rejected
    step: int


@dataclass
class QualityReport:
    dataset_name: str
    rows_before: int
    rows_after: int
    cols: int
    avg_quality_before: float
    avg_quality_after: float
    issues_detected: int
    fixes_proposed: int
    fixes_auto_applied: int
    fixes_human_review: int
    fixes_rejected: int
    processing_time_sec: float
    change_log: List[ChangeLogEntry] = field(default_factory=list)
    human_review_queue: List[ChangeLogEntry] = field(default_factory=list)
