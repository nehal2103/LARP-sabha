import os
import time
from typing import Optional
import pandas as pd
from sklearn.model_selection import train_test_split

from pipeline.corrector import CorrectorAgent
from pipeline.detectors import DetectorsAgent
from pipeline.evaluator import evaluate_cleaning, evaluate_downstream_model
from pipeline.models import QualityReport
from pipeline.profiler import ProfilerAgent
from pipeline.verifier import VerifierAgent


DATASETS = [
    {"name": "generated", "dir": "datasets/generated", "target_col": "returned", "clean_target_col": "returned", "key_col": "order_id"},
    {"name": "hospital", "dir": "datasets/hospital", "target_col": "emergency_service", "clean_target_col": "EmergencyService", "key_col": None},
    {"name": "tax", "dir": "datasets/tax", "target_col": "has_child", "clean_target_col": "has_child", "key_col": None},
    {"name": "beers", "dir": "datasets/beers", "target_col": None, "clean_target_col": None, "key_col": None},
    {"name": "flights", "dir": "datasets/flights", "target_col": None, "clean_target_col": None, "key_col": None},
    {"name": "movies_1", "dir": "datasets/movies_1", "target_col": None, "clean_target_col": None, "key_col": "id"},
    {"name": "rayyan", "dir": "datasets/rayyan", "target_col": None, "clean_target_col": None, "key_col": "id"},
    {"name": "toy", "dir": "datasets/toy", "target_col": None, "clean_target_col": None, "key_col": "ID"},
]


def run_for_dataset(
    name: str,
    data_dir: str,
    target_col: Optional[str] = None,
    clean_target_col: Optional[str] = None,
    key_col: Optional[str] = None,
    out_dir: str = "outputs",
) -> None:
    dirty_path = os.path.join(data_dir, "dirty.csv")
    clean_path = os.path.join(data_dir, "clean.csv")

    dirty_df = pd.read_csv(dirty_path, dtype=str, keep_default_na=False)
    clean_df = pd.read_csv(clean_path, dtype=str, keep_default_na=False)
    if list(dirty_df.columns) != list(clean_df.columns) and len(dirty_df.columns) == len(clean_df.columns):
        clean_df.columns = dirty_df.columns
        clean_target_col = target_col

    t0 = time.perf_counter()

    # 1. Profiler
    profiler = ProfilerAgent()
    profiles = profiler.profile(dirty_df)

    # 2. Detectors
    detectors = DetectorsAgent()
    issues = detectors.detect(dirty_df, profiles, target_col=target_col)

    # Split train indices so imputation in Step 6 learns from training split only
    train_idx, _ = train_test_split(dirty_df.index, test_size=0.25, random_state=42)

    # 3. Corrector
    corrector = CorrectorAgent()
    _, proposed_fixes = corrector.propose_fixes(
        dirty_df, profiles, issues, train_indices=train_idx, target_col=target_col
    )

    # 4. Verifier
    verifier = VerifierAgent(confidence_threshold=0.85)
    corrected_df, change_log, human_review, scores_before, scores_after = verifier.verify_and_apply(
        dirty_df, proposed_fixes, profiles
    )

    elapsed = round(time.perf_counter() - t0, 3)

    report = QualityReport(
        dataset_name=name,
        rows_before=len(dirty_df),
        rows_after=len(corrected_df),
        cols=len(dirty_df.columns),
        avg_quality_before=round(float(scores_before.mean()), 4),
        avg_quality_after=round(float(scores_after.mean()), 4),
        issues_detected=len(issues),
        fixes_proposed=len(proposed_fixes),
        fixes_auto_applied=sum(1 for c in change_log if c.status == "auto_applied"),
        fixes_human_review=len(human_review),
        fixes_rejected=sum(1 for c in change_log if c.status == "rejected"),
        processing_time_sec=elapsed,
        change_log=change_log,
        human_review_queue=human_review,
    )

    # Save outputs
    ds_out = os.path.join(out_dir, name)
    os.makedirs(ds_out, exist_ok=True)
    corrected_df.to_csv(os.path.join(ds_out, "corrected.csv"), index=False)
    pd.DataFrame([vars(c) for c in change_log]).to_csv(os.path.join(ds_out, "change_log.csv"), index=False)
    if human_review:
        pd.DataFrame([vars(c) for c in human_review]).to_csv(os.path.join(ds_out, "human_review.csv"), index=False)

    # Evaluate cleaning
    eval_metrics = evaluate_cleaning(dirty_df, clean_df, corrected_df, issues, key_col=key_col)

    print(f"\n=== Dataset: {name} ===")
    print(f"Rows: {report.rows_before} -> {report.rows_after} | Cols: {report.cols} | Time: {report.processing_time_sec}s")
    print(f"Avg Record Quality: {report.avg_quality_before} -> {report.avg_quality_after}")
    print(f"Issues Detected: {report.issues_detected} | Fixes Proposed: {report.fixes_proposed} "
          f"(Auto-applied: {report.fixes_auto_applied}, Human Review: {report.fixes_human_review})")
    print(f"Detection P/R/F1: {eval_metrics['precision']} / {eval_metrics['recall']} / {eval_metrics['f1_score']}")
    print(f"Correction Accuracy: {eval_metrics['correction_accuracy']} | Valid Values Wrongly Changed: {eval_metrics['valid_values_wrongly_changed']} ({eval_metrics['wrong_change_rate']})")

    if target_col and target_col in dirty_df.columns:
        ml_metrics = evaluate_downstream_model(dirty_df, corrected_df, clean_df, target_col=target_col, clean_target_col=clean_target_col)
        if ml_metrics:
            print(f"Downstream Model ({target_col}) on Clean Test Set:")
            print(f"  Trained on Dirty:     Accuracy={ml_metrics['dirty_accuracy']}, F1={ml_metrics['dirty_f1']}")
            print(f"  Trained on Corrected: Accuracy={ml_metrics['corrected_accuracy']}, F1={ml_metrics['corrected_f1']}")


if __name__ == "__main__":
    for ds in DATASETS:
        run_for_dataset(
            ds["name"],
            ds["dir"],
            target_col=ds["target_col"],
            clean_target_col=ds.get("clean_target_col"),
            key_col=ds["key_col"],
        )
