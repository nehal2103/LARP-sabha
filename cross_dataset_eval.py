from difflib import SequenceMatcher
import os
import time
from typing import Dict, List, Tuple
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, f1_score, precision_score, recall_score, roc_auc_score

from pipeline.corrector import CorrectorAgent
from pipeline.detectors import DetectorsAgent
from pipeline.evaluator import _norm_val
from pipeline.models import ColumnProfile, ProposedFix
from pipeline.profiler import BLANK_MARKERS, ProfilerAgent

TRAIN_DATASETS = [
    {"name": "generated", "dir": "datasets/generated", "key_col": "order_id"},
    {"name": "hospital", "dir": "datasets/hospital", "key_col": None},
    {"name": "tax", "dir": "datasets/tax", "key_col": None},
    {"name": "beers", "dir": "datasets/beers", "key_col": None},
    {"name": "flights", "dir": "datasets/flights", "key_col": None},
    {"name": "rayyan", "dir": "datasets/rayyan", "key_col": "id"},
    {"name": "toy", "dir": "datasets/toy", "key_col": "ID"},
]
TEST_DATASET = {"name": "movies_1", "dir": "datasets/movies_1", "key_col": "id"}

FEATURE_COLS = [
    "step",
    "confidence",
    "is_old_blank",
    "is_new_blank",
    "old_len",
    "new_len",
    "len_diff",
    "char_similarity",
    "old_is_numeric",
    "new_is_numeric",
    "is_case_only",
    "is_ws_only",
    "col_null_rate",
    "col_unique_ratio",
    "reason_blank",
    "reason_date",
    "reason_typo",
    "reason_outlier",
    "reason_derive",
    "reason_impute",
]


def _is_num(s: str) -> int:
    if not s:
        return 0
    try:
        float(s)
        return 1
    except ValueError:
        return 0


def _extract_fix_features(
    fixes: List[ProposedFix],
    profiles: Dict[str, ColumnProfile],
    n_rows: int,
) -> Tuple[List[ProposedFix], np.ndarray]:
    kept_fixes: List[ProposedFix] = []
    rows = []
    n_rows = max(n_rows, 1)

    for fix in fixes:
        if fix.column == "__row__" or fix.new_value == "REVIEW_REQUIRED":
            continue
        kept_fixes.append(fix)

        old_s = "" if pd.isna(fix.old_value) else str(fix.old_value)
        new_s = "" if pd.isna(fix.new_value) else str(fix.new_value)
        old_n = _norm_val(fix.old_value)
        new_n = _norm_val(fix.new_value)

        is_old_blank = 1 if old_n == "__NAN__" else 0
        is_new_blank = 1 if new_n == "__NAN__" else 0
        old_len = len(old_s)
        new_len = len(new_s)
        len_diff = new_len - old_len
        sim = 0.0 if (is_old_blank or is_new_blank) else SequenceMatcher(None, old_s.lower(), new_s.lower()).ratio()
        is_case_only = 1 if (old_s and new_s and old_s.lower() == new_s.lower() and old_s != new_s) else 0
        is_ws_only = 1 if (old_s and new_s and old_s.strip() == new_s.strip() and old_s != new_s) else 0

        prof = profiles.get(fix.column)
        null_rate = (prof.null_count / n_rows) if prof else 0.0
        uniq_ratio = (prof.unique_count / max(prof.non_null_count, 1)) if prof else 0.0

        r_low = fix.reason.lower()
        rows.append([
            fix.step,
            fix.confidence,
            is_old_blank,
            is_new_blank,
            old_len,
            new_len,
            len_diff,
            sim,
            _is_num(old_s),
            _is_num(new_s),
            is_case_only,
            is_ws_only,
            null_rate,
            uniq_ratio,
            1 if "blank" in r_low else 0,
            1 if "date" in r_low else 0,
            1 if "typo" in r_low else 0,
            1 if ("outlier" in r_low or "invalid" in r_low) else 0,
            1 if "derive" in r_low else 0,
            1 if "impute" in r_low else 0,
        ])

    return kept_fixes, np.asarray(rows, dtype=np.float32) if rows else np.empty((0, len(FEATURE_COLS)), dtype=np.float32)


def _load_aligned_pair(data_dir: str, key_col: str = None) -> Tuple[pd.DataFrame, pd.DataFrame]:
    dirty_df = pd.read_csv(os.path.join(data_dir, "dirty.csv"), dtype=str, keep_default_na=False)
    clean_df = pd.read_csv(os.path.join(data_dir, "clean.csv"), dtype=str, keep_default_na=False)
    if list(dirty_df.columns) != list(clean_df.columns) and len(dirty_df.columns) == len(clean_df.columns):
        clean_df.columns = dirty_df.columns
    if key_col and key_col in dirty_df.columns and key_col in clean_df.columns and clean_df[key_col].is_unique:
        clean_indexed = clean_df.set_index(key_col)
        dirty_df = dirty_df[dirty_df[key_col].isin(clean_indexed.index)].drop_duplicates(subset=[key_col]).copy()
        dirty_df = dirty_df.reset_index(drop=True)
        clean_df = clean_indexed.loc[dirty_df[key_col].tolist()].reset_index()
    else:
        n = min(len(dirty_df), len(clean_df))
        dirty_df = dirty_df.iloc[:n].reset_index(drop=True)
        clean_df = clean_df.iloc[:n].reset_index(drop=True)
    return dirty_df, clean_df


def _label_fixes(fixes: List[ProposedFix], clean_df: pd.DataFrame) -> np.ndarray:
    labels = []
    for fix in fixes:
        if fix.row_idx in clean_df.index and fix.column in clean_df.columns:
            c_val = _norm_val(clean_df.at[fix.row_idx, fix.column])
            new_val = _norm_val(fix.new_value)
            labels.append(1 if new_val == c_val else 0)
        else:
            labels.append(0)
    return np.asarray(labels, dtype=np.int32)


def _process_dataset(ds: Dict[str, str]):
    t0 = time.perf_counter()
    dirty_df, clean_df = _load_aligned_pair(ds["dir"], ds.get("key_col"))
    profiler = ProfilerAgent()
    profiles = profiler.profile(dirty_df)
    detectors = DetectorsAgent()
    issues = detectors.detect(dirty_df, profiles, target_col=None)
    corrector = CorrectorAgent()
    _, proposed_fixes = corrector.propose_fixes(dirty_df, profiles, issues)
    fixes, X = _extract_fix_features(proposed_fixes, profiles, len(dirty_df))
    y = _label_fixes(fixes, clean_df)
    elapsed = round(time.perf_counter() - t0, 2)
    print(f"  [{ds['name']}] rows={len(dirty_df)} | candidate_fixes={len(fixes)} | pos={int(y.sum())} neg={int(len(y) - y.sum())} | {elapsed}s")
    return dirty_df, clean_df, fixes, X, y


def main():
    print("=== Step 1: Collect Training Fix Examples from All 7 Non-Movies Datasets ===")
    X_parts, y_parts = [], []
    for ds in TRAIN_DATASETS:
        _, _, _, X_ds, y_ds = _process_dataset(ds)
        if len(y_ds) > 0:
            X_parts.append(X_ds)
            y_parts.append(y_ds)

    X_train = np.vstack(X_parts)
    y_train = np.concatenate(y_parts)
    print(f"\nTotal Training Fixes (7 datasets): {len(y_train)} (correct={int(y_train.sum())}, wrong={int(len(y_train) - y_train.sum())})")

    clf = RandomForestClassifier(
        n_estimators=200,
        max_depth=12,
        class_weight="balanced",
        random_state=42,
        n_jobs=-1,
    )
    t_fit = time.perf_counter()
    clf.fit(X_train, y_train)
    print(f"Meta-model trained in {round(time.perf_counter() - t_fit, 2)}s")

    print("\n=== Step 2: Held-Out Test ONLY on movies_1 ===")
    m_dirty, m_clean, m_fixes, X_test, y_test = _process_dataset(TEST_DATASET)

    if len(y_test) == 0:
        print("No candidate fixes generated on movies_1.")
        return

    probs = clf.predict_proba(X_test)[:, 1]
    preds = (probs >= 0.5).astype(int)

    acc = accuracy_score(y_test, preds)
    prec = precision_score(y_test, preds, zero_division=0)
    rec = recall_score(y_test, preds, zero_division=0)
    f1 = f1_score(y_test, preds, zero_division=0)
    auc = roc_auc_score(y_test, probs) if len(np.unique(y_test)) > 1 else 0.0

    print("\n--- Cross-Dataset Meta-Verifier Metrics on Held-Out movies_1 ---")
    print(f"Fix Verification Accuracy:  {acc:.4f}")
    print(f"Fix Verification Precision: {prec:.4f}")
    print(f"Fix Verification Recall:    {rec:.4f}")
    print(f"Fix Verification F1-Score:  {f1:.4f}")
    print(f"Fix Verification ROC-AUC:   {auc:.4f}")

    # Baseline: apply fixes with rule confidence >= 0.85 vs ML meta-verifier (prob >= 0.5)
    for label, apply_mask in [
        ("Rule Baseline (conf >= 0.85)", np.array([f.confidence >= 0.85 for f in m_fixes])),
        ("7-Dataset ML Verifier (p >= 0.50)", preds == 1),
    ]:
        applied = int(apply_mask.sum())
        applied_correct = int(((apply_mask) & (y_test == 1)).sum())
        applied_wrong = int(((apply_mask) & (y_test == 0)).sum())
        print(f"  {label}: applied={applied} | correct={applied_correct} | wrong={applied_wrong}")

    # Save held-out movies_1 output
    out_dir = "outputs/movies_1_cross_eval"
    os.makedirs(out_dir, exist_ok=True)
    corrected_df = m_dirty.astype(object).copy()
    log_rows = []
    for fix, prob, pred, truth in zip(m_fixes, probs, preds, y_test):
        status = "auto_applied" if pred == 1 else "rejected_by_ml"
        if pred == 1 and fix.row_idx in corrected_df.index and fix.column in corrected_df.columns:
            corrected_df.at[fix.row_idx, fix.column] = fix.new_value
        log_rows.append({
            "row_idx": fix.row_idx,
            "column": fix.column,
            "old_value": fix.old_value,
            "new_value": fix.new_value,
            "reason": fix.reason,
            "rule_confidence": fix.confidence,
            "ml_prob_correct": round(float(prob), 4),
            "status": status,
            "ground_truth_correct": int(truth),
        })
    corrected_df.to_csv(os.path.join(out_dir, "corrected.csv"), index=False)
    pd.DataFrame(log_rows).to_csv(os.path.join(out_dir, "ml_verification_log.csv"), index=False)
    print(f"\nSaved held-out movies_1 results to {out_dir}/")


if __name__ == "__main__":
    main()
