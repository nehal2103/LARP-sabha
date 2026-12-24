import re
from typing import Dict, List
import numpy as np
import pandas as pd

from pipeline.models import ColumnProfile

BLANK_MARKERS = {"", "n/a", "na", "null", "none", "nan", "?", "-", "--", "unknown"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DATE_RE = re.compile(r"^\d{4}[-/]\d{2}[-/]\d{2}$|^\d{2}[-/]\d{2}[-/]\d{4}$")


class ProfilerAgent:
    """Infers column types, ranges, formats, blank markers, and key candidates."""

    def profile(self, df: pd.DataFrame) -> Dict[str, ColumnProfile]:
        profiles: Dict[str, ColumnProfile] = {}
        n_rows = len(df)

        for col in df.columns:
            series = df[col]
            str_vals = series.astype(str).str.strip()
            is_blank = series.isna() | str_vals.str.lower().isin(BLANK_MARKERS)
            non_blank = series[~is_blank]
            non_blank_str = str_vals[~is_blank]

            null_count = int(is_blank.sum())
            non_null_count = int((~is_blank).sum())
            unique_count = int(non_blank_str.nunique())

            inferred_type = self._infer_type(col, non_blank_str)

            profile = ColumnProfile(
                name=col,
                inferred_type=inferred_type,
                null_count=null_count,
                non_null_count=non_null_count,
                unique_count=unique_count,
                is_key_candidate=(unique_count == non_null_count and non_null_count > 0 and "id" in col.lower()),
            )

            if inferred_type == "numeric" and non_null_count > 0:
                nums = pd.to_numeric(non_blank_str, errors="coerce").dropna()
                if len(nums) > 0:
                    profile.min_val = float(nums.min())
                    profile.max_val = float(nums.max())
                    profile.q1 = float(nums.quantile(0.25))
                    profile.q3 = float(nums.quantile(0.75))
                    profile.mean = float(nums.mean())
                    profile.std = float(nums.std()) if len(nums) > 1 else 0.0

            if non_null_count > 0:
                vc = non_blank_str.value_counts().head(20).to_dict()
                profile.top_values = vc

            profiles[col] = profile

        return profiles

    def _infer_type(self, col_name: str, non_blank_str: pd.Series) -> str:
        if len(non_blank_str) == 0:
            return "text"

        sample = non_blank_str.head(200)
        low_vals = set(sample.str.lower().unique())
        if low_vals.issubset({"yes", "no", "true", "false", "0", "1"}):
            return "boolean"

        if sample.str.match(EMAIL_RE).mean() > 0.7:
            return "email"

        if sample.str.match(DATE_RE).mean() > 0.7 or "date" in col_name.lower():
            return "date"

        nums = pd.to_numeric(sample, errors="coerce")
        if nums.notna().mean() > 0.8:
            return "numeric"

        if "id" in col_name.lower() and sample.nunique() / len(sample) > 0.8:
            return "id"

        if non_blank_str.nunique() / max(len(non_blank_str), 1) < 0.3 or non_blank_str.nunique() <= 50:
            return "categorical"

        return "text"
