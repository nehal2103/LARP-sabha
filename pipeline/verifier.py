from typing import Dict, List, Optional, Tuple
import numpy as np
import pandas as pd

from pipeline.llm_verifier import GeminiVerifier
from pipeline.models import ChangeLogEntry, ColumnProfile, ProposedFix
from pipeline.profiler import BLANK_MARKERS


class VerifierAgent:
    """Rechecks proposed fixes, enforces safety rules, logs changes, and scores record quality."""

    def __init__(self, confidence_threshold: float = 0.85, use_llm: bool = True):
        self.confidence_threshold = confidence_threshold
        self.llm_verifier = GeminiVerifier() if use_llm else None
        self.last_llm_error: Optional[str] = None

    def verify_and_apply(
        self,
        raw_df: pd.DataFrame,
        proposed_fixes: List[ProposedFix],
        profiles: Dict[str, ColumnProfile],
    ) -> Tuple[pd.DataFrame, List[ChangeLogEntry], List[ChangeLogEntry], pd.Series, pd.Series]:
        # Safety rule: Raw data is never overwritten
        cleaned_df = raw_df.astype(object).copy()
        change_log: List[ChangeLogEntry] = []
        human_review_queue: List[ChangeLogEntry] = []

        scores_before = self.score_records(raw_df, profiles)

        # Sort fixes by cleaning order step (1..7)
        ordered_fixes = sorted(proposed_fixes, key=lambda f: f.step)
        rows_to_drop = set()

        for fix in ordered_fixes:
            if fix.confidence < self.confidence_threshold:
                entry = ChangeLogEntry(
                    row_idx=fix.row_idx,
                    column=fix.column,
                    old_value=fix.old_value,
                    new_value=fix.new_value,
                    reason=fix.reason,
                    agent=fix.agent,
                    confidence=fix.confidence,
                    status="human_review",
                    step=fix.step,
                )
                change_log.append(entry)
                human_review_queue.append(entry)
                continue

            if fix.column == "__row__" and fix.new_value == "DROP":
                rows_to_drop.add(fix.row_idx)
                change_log.append(
                    ChangeLogEntry(fix.row_idx, "__row__", fix.old_value, "DROP", fix.reason, fix.agent, fix.confidence, "auto_applied", fix.step)
                )
                continue

            if fix.row_idx in cleaned_df.index and fix.column in cleaned_df.columns:
                cleaned_df.at[fix.row_idx, fix.column] = fix.new_value
                change_log.append(
                    ChangeLogEntry(fix.row_idx, fix.column, fix.old_value, fix.new_value, fix.reason, fix.agent, fix.confidence, "auto_applied", fix.step)
                )

        if rows_to_drop:
            cleaned_df = cleaned_df.drop(index=[r for r in rows_to_drop if r in cleaned_df.index])

        # 2nd-line verification using Gemini LLM for ambiguous fixes
        self.last_llm_error = None
        if self.llm_verifier and self.llm_verifier.enabled and human_review_queue:
            decisions = self.llm_verifier.review_ambiguous_fixes(raw_df, human_review_queue)
            self.last_llm_error = self.llm_verifier.last_error
            remaining_queue: List[ChangeLogEntry] = []
            for q_idx, entry in enumerate(human_review_queue):
                dec = decisions.get(q_idx)
                if not dec:
                    remaining_queue.append(entry)
                    continue
                action = str(dec.get("decision", "escalate")).lower()
                llm_conf = float(dec.get("confidence", entry.confidence))
                llm_reason = f"{entry.reason} | Gemini: {dec.get('reason', action)}"
                if action == "accept" and llm_conf >= self.confidence_threshold:
                    if entry.row_idx in cleaned_df.index and entry.column in cleaned_df.columns and entry.new_value != "REVIEW_REQUIRED":
                        cleaned_df.at[entry.row_idx, entry.column] = entry.new_value
                        entry.status = "auto_applied"
                        entry.agent = f"{entry.agent}+GeminiVerifier"
                        entry.confidence = round(llm_conf, 3)
                        entry.reason = llm_reason
                    else:
                        remaining_queue.append(entry)
                elif action == "reject":
                    entry.status = "rejected"
                    entry.agent = f"{entry.agent}+GeminiVerifier"
                    entry.confidence = round(llm_conf, 3)
                    entry.reason = llm_reason
                else:
                    entry.reason = llm_reason
                    remaining_queue.append(entry)
            human_review_queue = remaining_queue

        scores_after = self.score_records(cleaned_df, profiles)
        return cleaned_df, change_log, human_review_queue, scores_before, scores_after

    def score_records(self, df: pd.DataFrame, profiles: Dict[str, ColumnProfile]) -> pd.Series:
        """Assigns a quality score in [0.0, 1.0] to each record based on completeness and validity."""
        if len(df) == 0:
            return pd.Series(dtype=float)

        n_cols = len(df.columns)
        valid_counts = pd.Series(0, index=df.index, dtype=float)

        for col in df.columns:
            s = df[col]
            is_valid = s.notna() & (~s.astype(str).str.strip().str.lower().isin(BLANK_MARKERS))
            valid_counts += is_valid.astype(float)

        return (valid_counts / max(n_cols, 1)).round(4)
