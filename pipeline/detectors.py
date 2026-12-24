import re
from typing import Dict, List, Optional
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import cross_val_predict
from sklearn.preprocessing import OrdinalEncoder

from pipeline.models import ColumnProfile, DetectedIssue
from pipeline.profiler import BLANK_MARKERS, EMAIL_RE

try:
    from cleanlab.filter import find_label_issues
    HAS_CLEANLAB = True
except ImportError:
    HAS_CLEANLAB = False


class DetectorsAgent:
    """Finds missing values, duplicates, format problems, outliers, invalid values, derived mismatches, and label noise."""

    def detect(
        self,
        df: pd.DataFrame,
        profiles: Dict[str, ColumnProfile],
        target_col: Optional[str] = None,
    ) -> List[DetectedIssue]:
        issues: List[DetectedIssue] = []

        # 1. Missing values & blank markers
        for col in df.columns:
            series = df[col]
            str_vals = series.astype(str).str.strip()
            is_na = series.isna()
            is_marker = (~is_na) & str_vals.str.lower().isin(BLANK_MARKERS)

            for idx in df.index[is_na]:
                issues.append(DetectedIssue(idx, col, "missing", None, "Missing (NaN) value"))
            for idx in df.index[is_marker]:
                issues.append(DetectedIssue(idx, col, "blank_marker", df.at[idx, col], f"Non-standard blank marker '{df.at[idx, col]}'"))

        # 2. Duplicates (exact row duplicates + key column duplicates)
        dup_mask = df.duplicated(keep="first")
        key_cols = [c for c, p in profiles.items() if p.is_key_candidate]
        if key_cols:
            for kc in key_cols:
                k_dup = df.duplicated(subset=[kc], keep="first") & df[kc].notna()
                dup_mask = dup_mask | k_dup

        for idx in df.index[dup_mask]:
            issues.append(DetectedIssue(idx, "__row__", "duplicate", None, "Duplicate record"))

        # 3. Format problems (whitespace, email, date)
        for col, prof in profiles.items():
            series = df[col]
            valid_mask = series.notna() & (~series.astype(str).str.strip().str.lower().isin(BLANK_MARKERS))
            if prof.inferred_type == "email":
                bad_email = valid_mask & (~series.astype(str).str.strip().str.match(EMAIL_RE))
                for idx in df.index[bad_email]:
                    issues.append(DetectedIssue(idx, col, "format", df.at[idx, col], "Invalid email format"))
            elif prof.inferred_type == "date":
                iso_re = re.compile(r"^\d{4}-\d{2}-\d{2}$")
                bad_date = valid_mask & (~series.astype(str).str.strip().str.match(iso_re))
                for idx in df.index[bad_date]:
                    issues.append(DetectedIssue(idx, col, "format", df.at[idx, col], "Non-ISO date format"))

        # 4. Outliers & invalid numeric values
        for col, prof in profiles.items():
            if prof.inferred_type != "numeric" or prof.q1 is None or prof.q3 is None:
                continue
            nums = pd.to_numeric(df[col], errors="coerce")
            iqr = prof.q3 - prof.q1
            lower = prof.q1 - 3.0 * iqr if iqr > 0 else prof.min_val
            upper = prof.q3 + 3.0 * iqr if iqr > 0 else prof.max_val

            # Domain-specific non-negative check for prices, quantities, ages, days
            if any(k in col.lower() for k in ("price", "amount", "quantity", "age", "days", "rating")):
                neg_mask = nums.notna() & (nums < 0)
                for idx in df.index[neg_mask]:
                    issues.append(DetectedIssue(idx, col, "invalid", df.at[idx, col], f"Negative value in {col}"))

            if iqr > 0:
                out_mask = nums.notna() & ((nums < lower) | (nums > upper))
                for idx in df.index[out_mask]:
                    issues.append(DetectedIssue(idx, col, "outlier", df.at[idx, col], f"Outlier outside [{lower:.1f}, {upper:.1f}]"))

        # 5. Derived field mismatches (e.g. total_amount != unit_price * quantity)
        if {"unit_price", "quantity", "total_amount"}.issubset(df.columns):
            up = pd.to_numeric(df["unit_price"], errors="coerce")
            qty = pd.to_numeric(df["quantity"], errors="coerce")
            tot = pd.to_numeric(df["total_amount"], errors="coerce")
            both_valid = up.notna() & qty.notna() & tot.notna() & (up > 0) & (qty > 0)
            mismatch = both_valid & ((up * qty - tot).abs() > 1e-2)
            for idx in df.index[mismatch]:
                issues.append(DetectedIssue(idx, "total_amount", "derived_mismatch", df.at[idx, "total_amount"], f"Expected {up.at[idx] * qty.at[idx]}"))

        # 6. Suspicious labels using Cleanlab
        if target_col and target_col in df.columns and HAS_CLEANLAB:
            issues.extend(self._detect_label_issues(df, target_col))

        return issues

    def _detect_label_issues(self, df: pd.DataFrame, target_col: str) -> List[DetectedIssue]:
        issues: List[DetectedIssue] = []
        y_raw = df[target_col].astype(str).str.strip().str.lower()
        valid_y = ~y_raw.isin(BLANK_MARKERS)
        if valid_y.sum() < 30:
            return issues

        sub = df.loc[valid_y].copy()
        y_vals = y_raw.loc[valid_y]
        classes = sorted(y_vals.unique())
        if len(classes) < 2:
            return issues

        y_int = y_vals.map({c: i for i, c in enumerate(classes)}).values
        feature_cols = [c for c in sub.columns if c != target_col and "id" not in c.lower() and "name" not in c.lower() and "email" not in c.lower()]
        X = sub[feature_cols].copy()

        for c in X.columns:
            X[c] = X[c].astype(str).fillna("MISSING")

        enc = OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1)
        X_enc = enc.fit_transform(X)

        clf = RandomForestClassifier(n_estimators=50, random_state=42, n_jobs=-1)
        pred_probs = cross_val_predict(clf, X_enc, y_int, cv=3, method="predict_proba")

        label_issue_indices = find_label_issues(
            labels=y_int,
            pred_probs=pred_probs,
            return_indices_ranked_by="self_confidence",
        )
        # Flag top suspicious labels (cap at 5% to avoid over-flagging)
        max_flag = max(1, int(0.05 * len(sub)))
        for pos in label_issue_indices[:max_flag]:
            orig_idx = sub.index[pos]
            issues.append(
                DetectedIssue(
                    orig_idx,
                    target_col,
                    "label_noise",
                    df.at[orig_idx, target_col],
                    "Suspicious label flagged by Cleanlab",
                    detector="Cleanlab",
                )
            )
        return issues
