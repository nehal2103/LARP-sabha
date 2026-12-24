import json
import os
from typing import Any, Dict, List, Optional
import pandas as pd

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

try:
    from google import genai
    HAS_GENAI = True
except ImportError:
    HAS_GENAI = False

from pipeline.models import ChangeLogEntry


class GeminiVerifier:
    """2nd-line LLM verifier using Gemini for ambiguous/low-confidence fixes."""

    def __init__(self, model: str = "gemini-3.5-flash-lite", max_items: int = 60, batch_size: int = 15):
        self.model = model
        self.max_items = max_items
        self.batch_size = batch_size
        self.api_key = os.getenv("GEMINI_API_KEY")
        self.enabled = bool(HAS_GENAI and self.api_key)
        self._client = genai.Client(api_key=self.api_key) if self.enabled else None
        self.last_error: Optional[str] = None

    def review_ambiguous_fixes(
        self,
        raw_df: pd.DataFrame,
        review_queue: List[ChangeLogEntry],
    ) -> Dict[int, Dict[str, Any]]:
        """Reviews a batch of ambiguous ChangeLogEntry items and returns decisions keyed by queue index."""
        self.last_error = None
        if not self.enabled or not review_queue:
            return {}

        decisions: Dict[int, Dict[str, Any]] = {}
        items_to_check = review_queue[: self.max_items]

        for start in range(0, len(items_to_check), self.batch_size):
            batch = items_to_check[start : start + self.batch_size]
            payload = []
            for offset, entry in enumerate(batch):
                idx = start + offset
                row_ctx = {}
                if entry.row_idx in raw_df.index:
                    row = raw_df.loc[entry.row_idx]
                    # Keep compact row context (up to 8 columns)
                    for c in list(raw_df.columns)[:8]:
                        row_ctx[c] = "" if pd.isna(row[c]) else str(row[c])
                payload.append({
                    "id": idx,
                    "column": entry.column,
                    "old_value": "" if pd.isna(entry.old_value) else str(entry.old_value),
                    "proposed_new_value": "" if pd.isna(entry.new_value) else str(entry.new_value),
                    "reason": entry.reason,
                    "current_confidence": entry.confidence,
                    "row_context": row_ctx,
                })

            prompt = (
                "You are a 2nd-line data quality verifier. Review these ambiguous proposed fixes for a tabular dataset.\n"
                "For each item, decide whether to:\n"
                "- 'accept' (the proposed fix is clearly accurate and safe)\n"
                "- 'reject' (the original value should be kept, or the fix would corrupt valid data)\n"
                "- 'escalate' (still genuinely ambiguous; send to human review)\n\n"
                "Respond ONLY with a valid JSON array of objects with keys: "
                "id (int), decision (string), confidence (float 0..1), reason (short string).\n\n"
                f"Items:\n{json.dumps(payload, ensure_ascii=False)}"
            )

            try:
                resp = self._client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config={"response_mime_type": "application/json"},
                )
                text = (resp.text or "").strip()
                if text.startswith("```"):
                    text = text.strip("`").lstrip("json").strip()
                parsed = json.loads(text)
                if isinstance(parsed, list):
                    for item in parsed:
                        if isinstance(item, dict) and "id" in item and "decision" in item:
                            decisions[int(item["id"])] = item
            except Exception as e:
                err_str = str(e)
                print(f"[GeminiVerifier] Batch {start} skipped due to error: {err_str}")
                if "503" in err_str or "UNAVAILABLE" in err_str.upper():
                    self.last_error = "Gemini AI is temporarily unavailable (503 UNAVAILABLE). Unreviewed items remain in the Human Review queue—please try again later or review them manually."
                elif not self.last_error:
                    self.last_error = f"Gemini AI encountered an error: {err_str[:200]}"

        return decisions
