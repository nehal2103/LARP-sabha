# Multi-Agent Data Quality Management — Model Accuracy & Evaluation Results

## Pipeline Overview

Implemented from `PS06 Multi-Agent Data Quality Management.pdf`:
- **Profiler (`pipeline/profiler.py`)**: Infers column types, ranges/quartiles, blank markers, and key candidates.
- **Detectors (`pipeline/detectors.py`)**: Detects missing values, blank markers, duplicates, format errors, outliers/invalid values, derived-field mismatches, and suspicious labels via Cleanlab.
- **Corrector (`pipeline/corrector.py`)**: Proposes fixes with confidence scores following the 7-step cleaning order (formats/blanks → typos → duplicates → invalid/outliers → derived fields → train-only imputation → label review).
- **Verifier (`pipeline/verifier.py`) + 2nd-line LLM Verifier (`pipeline/llm_verifier.py`)**: Never overwrites raw data, logs every change, auto-applies high-confidence fixes (`>= 0.85`), sends ambiguous items (`confidence < 0.85`) to `gemini-3.5-flash-lite` (`response_mime_type="application/json"`) for `accept` / `reject` / `escalate`, routes remaining items to `human_review`, and assigns per-record quality scores.

## Downstream Model Accuracy (Dirty vs. Corrected on Clean 25% Test Set)

Evaluated using `RandomForestClassifier(n_estimators=100, random_state=42)` on the **full** datasets (no row caps):

| Dataset | Rows | Target Column | Dirty Accuracy | Corrected Accuracy | Dirty F1 | Corrected F1 |
|---|---|---|---|---|---|---|
| `generated` | 2,060 | `returned` | `0.9060` (90.60%) | **`0.9440` (94.40%)** | `0.8554` | **`0.9162`** |
| `hospital` | 1,000 | `emergency_service` | `1.0000` (100.00%) | `1.0000` (100.00%) | `1.0000` | `1.0000` |
| `tax` | 200,000 | `has_child` | `0.9620` (96.20%) | `0.9600` (96.00%) | `0.9615` | `0.9596` |

## Data Cleaning & Error Detection Metrics (All 8 Datasets, with GeminiVerifier)

| Dataset | Rows (Before → After) | Time | Avg Quality (Before → After) | Auto-applied / Human Review | Detection P / R / F1 | Correction Accuracy | Valid Values Wrongly Changed |
|---|---|---|---|---|---|---|---|
| `generated` | 2060 → 2030 | 28.521s | 0.9548 → 0.9835 | 3151 / 366 | 0.9401 / 0.8830 / 0.9107 | 0.3608 | 55 (0.0020) |
| `hospital` | 1000 → 1000 | 28.338s | 1.0000 → 1.0000 | 844 / 28 | 0.1769 / 0.0452 / 0.0720 | 0.2495 | 621 (0.0319) |
| `tax` | 200000 → 200000 | 161.905s | 0.9999 → 1.0000 | 25966 / 476 | 0.0164 / 0.0674 / 0.0264 | 0.0000 | 14261 (0.0048) |
| `beers` | 2410 → 2410 | 17.709s | 0.9548 → 0.9941 | 3660 / 111 | 0.1059 / 0.0378 / 0.0558 | 0.0664 | 2040 (0.0881) |
| `flights` | 2376 → 2376 | 19.506s | 0.8610 → 0.8610 | 5626 / 2267 | 1.0000 / 0.4699 / 0.6394 | 0.0260 | 2164 (0.1848) |
| `movies_1` | 7390 → 7390 | 24.568s | 0.9778 → 0.9798 | 7741 / 355 | 0.0000 / 0.0000 / 0.0000 | 0.0000 | 4915 (0.0447) |
| `rayyan` | 1000 → 1000 | 11.873s | 0.8469 → 0.8576 | 2261 / 402 | 0.0430 / 0.0791 / 0.0557 | 0.0000 | 188 (0.0208) |
| `toy` | 6 → 6 | 4.969s | 0.8889 → 0.8889 | 2 / 0 | 0.5000 / 0.3333 / 0.4000 | 0.0000 | 0 (0.0000) |

## Human Review Reduction from `GeminiVerifier`

| Dataset | Human Review (Before → After Gemini) | Resolved |
|---|---|---|
| `generated` | 411 → 366 | -45 |
| `hospital` | 50 → 28 | -22 |
| `tax` | 495 → 476 | -19 |
| `beers` | 156 → 111 | -45 |
| `flights` | 2312 → 2267 | -45 |
| `movies_1` | 400 → 355 | -45 |
| `rayyan` | 445 → 402 | -43 |
| `toy` | 2 → 0 | -2 |

## Safety Tightening Results (Option 1 — Lowered Confidence on Date / Typo / Median Imputation)

After tightening fuzzy typo matching (`cutoff=0.88`, `confidence=0.75`), date re-formatting (`format="mixed", dayfirst=True`, `confidence=0.80`), and numeric median imputation (`confidence=0.72`), plus bumping `GeminiVerifier` `max_items=60`:

| Dataset | Valid Values Wrongly Changed (Before → After) | Reduction | Correction Accuracy (Before → After) |
|---|---|---|---|
| `generated` | `55 (0.0020)` → **`0 (0.0000)`** | **-100%** | `0.3608` → `0.2749` (Downstream `returned`: `0.9300`, F1 `0.8955`) |
| `beers` | `2,040 (0.0881)` → **`0 (0.0000)`** | **-100%** | `0.0664` → `0.0024` |
| `flights` | `2,164 (0.1848)` → **`26 (0.0022)`** | **-98.8%** | `0.0260` → `0.0000` |

## Cross-Dataset Evaluation (Train on All 7 Non-Movies Subfolders → Test ONLY on `movies_1`)

Script: `cross_dataset_eval.py` (no row caps, zero `movies_1` leakage during training):
- **Training set (7 subfolders: `generated`, `hospital`, `tax`, `beers`, `flights`, `rayyan`, `toy`):** `40,595` candidate fixes (`4,088` correct, `36,507` wrong), trained in `1.28s` (`RandomForestClassifier`).
- **Held-out test set (`movies_1` only):** `7,200` aligned rows, `3,265` candidate fixes (`2,647` correct, `618` wrong).

| Metric | Value on Held-Out `movies_1` |
|---|---|
| Fix Verification Accuracy | `0.7979` (79.79%) |
| Fix Verification Precision | `0.8717` (87.17%) |
| Fix Verification Recall | `0.8802` (88.02%) |
| Fix Verification F1-Score | `0.8759` |
| Fix Verification ROC-AUC | `0.8613` |

**Applied Fixes Comparison on Held-Out `movies_1`:**
- **Tightened Rule Baseline (`conf >= 0.85`):** `2,647` applied → **`2,647` correct, `0` wrong**
- **7-Dataset ML Verifier (`p >= 0.50`):** `2,673` applied → `2,330` correct, `343` wrong

Saved to `outputs/movies_1_cross_eval/` (`corrected.csv`, `ml_verification_log.csv`).

## Outputs

Generated under `outputs/<dataset>/`:
- `corrected.csv` — Cleaned dataset (raw CSVs in `datasets/` are untouched)
- `change_log.csv` — Full audit log of every proposed/applied change
- `human_review.csv` — Remaining low-confidence fixes and Cleanlab-flagged labels for review
