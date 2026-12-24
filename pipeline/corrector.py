from difflib import get_close_matches
from typing import Dict, List, Optional, Tuple
import numpy as np
import pandas as pd

from pipeline.models import ColumnProfile, DetectedIssue, ProposedFix
from pipeline.profiler import BLANK_MARKERS


class CorrectorAgent:
    """Proposes fixes with confidence scores following the 7-step cleaning order."""

    def propose_fixes(
        self,
        df: pd.DataFrame,
        profiles: Dict[str, ColumnProfile],
        issues: List[DetectedIssue],
        train_indices: Optional[pd.Index] = None,
        target_col: Optional[str] = None,
    ) -> Tuple[pd.DataFrame, List[ProposedFix]]:
        work = df.astype(object).copy()
        fixes: List[ProposedFix] = []

        # Step 1: Standardise formats and blank markers
        for col, prof in profiles.items():
            for idx in work.index:
                val = work.at[idx, col]
                if pd.isna(val):
                    continue
                s = str(val).strip()
                if s.lower() in BLANK_MARKERS:
                    fixes.append(ProposedFix(idx, col, val, np.nan, "Standardise blank marker to NaN", "Corrector", 0.99, 1))
                    work.at[idx, col] = np.nan
                elif s != str(val):
                    fixes.append(ProposedFix(idx, col, val, s, "Trim whitespace", "Corrector", 0.98, 1))
                    work.at[idx, col] = s
                elif prof.inferred_type == "boolean":
                    low = s.lower()
                    if low in {"yes", "no"} and s != low:
                        fixes.append(ProposedFix(idx, col, val, low, "Standardise boolean casing", "Corrector", 0.97, 1))
                        work.at[idx, col] = low
                elif prof.inferred_type == "date":
                    parsed = pd.to_datetime(s, errors="coerce", format="mixed", dayfirst=True)
                    if pd.notna(parsed):
                        iso = parsed.strftime("%Y-%m-%d")
                        if iso != s:
                            fixes.append(ProposedFix(idx, col, val, iso, "Standardise date to YYYY-MM-DD", "Corrector", 0.80, 1))

        # Step 2: Fix typos in categorical columns using frequent valid values
        for col, prof in profiles.items():
            if prof.inferred_type != "categorical" or col == target_col:
                continue
            valid_cats = [k for k, v in prof.top_values.items() if v >= 3 and str(k).lower() not in BLANK_MARKERS]
            if not valid_cats:
                continue
            valid_set = set(valid_cats)
            for idx in work.index:
                val = work.at[idx, col]
                if pd.isna(val):
                    continue
                s = str(val)
                if s not in valid_set:
                    matches = get_close_matches(s, valid_cats, n=1, cutoff=0.88)
                    if matches:
                        fixes.append(ProposedFix(idx, col, val, matches[0], f"Typo fix '{s}' -> '{matches[0]}'", "Corrector", 0.75, 2))

        # Step 3: Remove duplicates
        dup_indices = [iss.row_idx for iss in issues if iss.issue_type == "duplicate"]
        for idx in sorted(set(dup_indices)):
            if idx in work.index:
                fixes.append(ProposedFix(idx, "__row__", "duplicate", "DROP", "Remove duplicate row", "Corrector", 0.99, 3))
        if dup_indices:
            work = work.drop(index=[i for i in set(dup_indices) if i in work.index])

        # Step 4: Handle invalid values and outliers (set to NaN for derivation/imputation)
        for iss in issues:
            if iss.issue_type in ("invalid", "outlier") and iss.row_idx in work.index:
                col = iss.column
                cur = work.at[iss.row_idx, col]
                if pd.notna(cur):
                    fixes.append(ProposedFix(iss.row_idx, col, cur, np.nan, f"Clear {iss.issue_type}: {iss.details}", "Corrector", 0.92, 4))
                    work.at[iss.row_idx, col] = np.nan

        # Step 5: Derive values from related fields
        work, derived_fixes = self._derive_fields(work)
        fixes.extend(derived_fixes)

        # Step 6: Impute or flag what remains (learn from training split only)
        train_df = work.loc[work.index.isin(train_indices)] if train_indices is not None else work
        for col, prof in profiles.items():
            if col == target_col or prof.is_key_candidate:
                continue
            missing_idx = work.index[work[col].isna()]
            if len(missing_idx) == 0:
                continue

            if prof.inferred_type == "numeric":
                nums = pd.to_numeric(train_df[col], errors="coerce").dropna()
                if len(nums) > 0:
                    fill_val = round(float(nums.median()), 2)
                    if float(fill_val).is_integer():
                        fill_val = int(fill_val)
                    for idx in missing_idx:
                        fixes.append(ProposedFix(idx, col, np.nan, fill_val, "Impute numeric median from train split", "Corrector", 0.72, 6))
            elif prof.inferred_type in ("categorical", "boolean"):
                modes = train_df[col].dropna().mode()
                if len(modes) > 0:
                    fill_val = modes.iloc[0]
                    for idx in missing_idx:
                        fixes.append(ProposedFix(idx, col, np.nan, fill_val, "Impute categorical mode from train split", "Corrector", 0.78, 6))

        # Step 7: Send suspicious labels for review (low confidence -> human review)
        for iss in issues:
            if iss.issue_type == "label_noise" and iss.row_idx in work.index:
                fixes.append(
                    ProposedFix(
                        iss.row_idx,
                        iss.column,
                        iss.current_value,
                        "REVIEW_REQUIRED",
                        iss.details,
                        "Corrector(Cleanlab)",
                        0.55,
                        7,
                    )
                )

        return work, fixes

    def _derive_fields(self, df: pd.DataFrame) -> Tuple[pd.DataFrame, List[ProposedFix]]:
        fixes: List[ProposedFix] = []
        work = df.copy()

        # Arithmetic derivation: total_amount = unit_price * quantity
        if {"unit_price", "quantity", "total_amount"}.issubset(work.columns):
            up = pd.to_numeric(work["unit_price"], errors="coerce")
            qty = pd.to_numeric(work["quantity"], errors="coerce")
            tot = pd.to_numeric(work["total_amount"], errors="coerce")

            for idx in work.index:
                u, q, t = up.at[idx], qty.at[idx], tot.at[idx]
                if pd.notna(u) and pd.notna(q) and u > 0 and q > 0:
                    expected = u * q
                    if pd.isna(t) or abs(t - expected) > 1e-2:
                        val = int(expected) if float(expected).is_integer() else round(float(expected), 2)
                        fixes.append(ProposedFix(idx, "total_amount", work.at[idx, "total_amount"], val, "Derive total_amount = unit_price * quantity", "Corrector", 0.98, 5))
                        work.at[idx, "total_amount"] = val
                elif pd.notna(t) and pd.notna(q) and q > 0 and pd.isna(u):
                    derived_u = t / q
                    val = int(derived_u) if float(derived_u).is_integer() else round(float(derived_u), 2)
                    fixes.append(ProposedFix(idx, "unit_price", work.at[idx, "unit_price"], val, "Derive unit_price = total_amount / quantity", "Corrector", 0.94, 5))
                    work.at[idx, "unit_price"] = val

        # Functional dependency derivation (e.g. city -> state, city -> pincode, product -> category)
        fd_pairs = [("city", "state"), ("city", "pincode"), ("product", "category"), ("product", "unit_price")]
        for src, dst in fd_pairs:
            if src in work.columns and dst in work.columns:
                valid = work[[src, dst]].dropna()
                if len(valid) == 0:
                    continue
                mapping = valid.groupby(src)[dst].agg(lambda s: s.mode().iloc[0] if len(s.mode()) > 0 else np.nan).dropna().to_dict()
                missing_dst = work.index[work[src].notna() & work[dst].isna()]
                for idx in missing_dst:
                    src_val = work.at[idx, src]
                    if src_val in mapping:
                        fixes.append(ProposedFix(idx, dst, np.nan, mapping[src_val], f"Derive {dst} from {src}", "Corrector", 0.93, 5))
                        work.at[idx, dst] = mapping[src_val]

        return work, fixes
