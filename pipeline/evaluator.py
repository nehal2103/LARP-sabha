from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import OrdinalEncoder

from pipeline.models import DetectedIssue
from pipeline.profiler import BLANK_MARKERS


def _norm_val(v) -> str:
    if pd.isna(v):
        return "__NAN__"
    s = str(v).strip()
    if s.lower() in BLANK_MARKERS:
        return "__NAN__"
    try:
        f = float(s)
        if f.is_integer():
            return str(int(f))
        return f"{f:.4f}"
    except ValueError:
        return s


def evaluate_cleaning(
    dirty_df: pd.DataFrame,
    clean_df: pd.DataFrame,
    corrected_df: pd.DataFrame,
    issues: List[DetectedIssue],
    key_col: Optional[str] = None,
) -> Dict[str, float]:
    """Evaluates error detection P/R/F1, correction accuracy, and valid values wrongly changed."""
    # Align rows by key_col if available and unique in clean_df, else by positional index up to min len
    if key_col and key_col in dirty_df.columns and key_col in clean_df.columns and clean_df[key_col].is_unique:
        clean_indexed = clean_df.set_index(key_col)
        dirty_common = dirty_df[dirty_df[key_col].isin(clean_indexed.index)].drop_duplicates(subset=[key_col])
        corr_common = corrected_df[corrected_df[key_col].isin(clean_indexed.index)].drop_duplicates(subset=[key_col])

        common_keys = dirty_common[key_col].tolist()
        dirty_aligned = dirty_common.set_index(key_col).loc[common_keys]
        clean_aligned = clean_indexed.loc[common_keys]
        corr_aligned = corr_common.set_index(key_col).reindex(common_keys)

        # Map original row_idx -> key
        idx_to_key = dirty_common[key_col].to_dict()
        detected_cells: Set[Tuple[str, str]] = set()
        for iss in issues:
            if iss.column != "__row__" and iss.row_idx in idx_to_key:
                detected_cells.add((str(idx_to_key[iss.row_idx]), iss.column))
        row_ids = [str(k) for k in common_keys]
        dirty_aligned.index = row_ids
        clean_aligned.index = row_ids
        corr_aligned.index = row_ids
    else:
        n = min(len(dirty_df), len(clean_df))
        dirty_aligned = dirty_df.iloc[:n].copy()
        clean_aligned = clean_df.iloc[:n].copy()
        corr_aligned = corrected_df.reindex(dirty_aligned.index)
        detected_cells = {(str(iss.row_idx), iss.column) for iss in issues if iss.column != "__row__"}

    common_cols = [c for c in clean_aligned.columns if c in dirty_aligned.columns]
    actual_dirty_cells: Set[Tuple[str, str]] = set()
    corrected_right = 0
    valid_wrongly_changed = 0
    total_clean_cells = 0

    for r_id in dirty_aligned.index:
        for col in common_cols:
            d_val = _norm_val(dirty_aligned.at[r_id, col])
            c_val = _norm_val(clean_aligned.at[r_id, col])
            f_val = _norm_val(corr_aligned.at[r_id, col]) if r_id in corr_aligned.index else "__NAN__"

            if d_val != c_val:
                actual_dirty_cells.add((str(r_id), col))
                if f_val == c_val:
                    corrected_right += 1
            else:
                total_clean_cells += 1
                if f_val != c_val:
                    valid_wrongly_changed += 1

    tp = len(detected_cells & actual_dirty_cells)
    fp = len(detected_cells - actual_dirty_cells)
    fn = len(actual_dirty_cells - detected_cells)

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
    corr_acc = corrected_right / len(actual_dirty_cells) if len(actual_dirty_cells) > 0 else 1.0
    wrong_change_rate = valid_wrongly_changed / total_clean_cells if total_clean_cells > 0 else 0.0

    return {
        "actual_dirty_cells": len(actual_dirty_cells),
        "detected_cells": len(detected_cells),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1_score": round(f1, 4),
        "correction_accuracy": round(corr_acc, 4),
        "valid_values_wrongly_changed": valid_wrongly_changed,
        "wrong_change_rate": round(wrong_change_rate, 4),
    }


def evaluate_downstream_model(
    dirty_df: pd.DataFrame,
    corrected_df: pd.DataFrame,
    clean_df: pd.DataFrame,
    target_col: str = "returned",
    clean_target_col: Optional[str] = None,
) -> Dict[str, float]:
    """Trains RandomForest on dirty vs corrected data and evaluates on a clean test set."""
    c_target = clean_target_col or target_col
    # Map clean column names to dirty column names where they match case-insensitively or by position
    common_cols = [c for c in dirty_df.columns if c in clean_df.columns and c != target_col]
    drop_cols = [c for c in common_cols if "id" in c.lower() or "name" in c.lower() or "email" in c.lower() or "phone" in c.lower()]
    feature_cols = [c for c in common_cols if c not in drop_cols]

    if not feature_cols:
        return {}

    y_clean_all = clean_df[c_target].astype(str).str.strip().str.lower()
    valid_clean = ~y_clean_all.isin(BLANK_MARKERS)
    clean_valid = clean_df.loc[valid_clean].copy()
    clean_valid[target_col] = y_clean_all.loc[valid_clean]

    # Filter out rare classes (<2 samples) so stratify works
    vc = clean_valid[target_col].value_counts()
    keep_classes = vc[vc >= 2].index
    clean_valid = clean_valid[clean_valid[target_col].isin(keep_classes)]
    if len(clean_valid) < 20 or clean_valid[target_col].nunique() < 2:
        return {}

    # Clean test set (25% of clean_df)
    _, clean_test = train_test_split(clean_valid, test_size=0.25, random_state=42, stratify=clean_valid[target_col])

    classes = sorted(clean_valid[target_col].unique())
    label_map = {c: i for i, c in enumerate(classes)}

    def _prep_xy(df: pd.DataFrame):
        sub = df.dropna(subset=[target_col]).copy()
        y_str = sub[target_col].astype(str).str.strip().str.lower()
        y = y_str.map(label_map)
        valid = y.notna()
        sub = sub.loc[valid]
        y = y.loc[valid].astype(int).values
        X = sub[feature_cols].copy()
        for c in X.columns:
            X[c] = X[c].astype(str).fillna("MISSING")
        return X, y

    X_test, y_test = _prep_xy(clean_test)
    if len(y_test) == 0:
        return {}

    results = {}
    for name, train_df in [("dirty", dirty_df), ("corrected", corrected_df)]:
        X_train, y_train = _prep_xy(train_df)
        if len(y_train) == 0:
            continue
        enc = OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1)
        X_tr_enc = enc.fit_transform(X_train)
        X_te_enc = enc.transform(X_test)

        clf = RandomForestClassifier(n_estimators=100, random_state=42, n_jobs=-1)
        clf.fit(X_tr_enc, y_train)
        preds = clf.predict(X_te_enc)
        avg = "binary" if len(classes) == 2 else "weighted"
        results[f"{name}_accuracy"] = round(float(accuracy_score(y_test, preds)), 4)
        results[f"{name}_f1"] = round(float(f1_score(y_test, preds, average=avg, zero_division=0)), 4)

    return results
