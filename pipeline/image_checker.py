import io
import os
from typing import Any, List, Optional, Tuple
from urllib.parse import urlparse

import numpy as np
import pandas as pd
from PIL import Image

from pipeline.models import ChangeLogEntry

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif")

try:
    import torch
    import torchvision.models as models
    import torchvision.transforms as T
    HAS_TORCH = True
except ImportError:
    HAS_TORCH = False

try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False


def _is_image_ref(val: Any) -> bool:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return False
    s = str(val).strip().lower()
    if not s:
        return False
    path = urlparse(s).path if s.startswith(("http://", "https://")) else s
    return path.endswith(IMAGE_EXTS)


DEFAULT_SEARCH_DIRS = (".", "human", "images", "uploads", "datasets")


def _load_image(ref: str, search_dirs: Tuple[str, ...] = DEFAULT_SEARCH_DIRS) -> Optional[Image.Image]:
    try:
        if ref.startswith(("http://", "https://")):
            if not HAS_REQUESTS:
                return None
            resp = requests.get(ref, timeout=8)
            resp.raise_for_status()
            return Image.open(io.BytesIO(resp.content)).convert("RGB")
        if os.path.exists(ref):
            return Image.open(ref).convert("RGB")
        base = os.path.basename(ref)
        for d in search_dirs:
            if not os.path.isdir(d):
                continue
            cand = os.path.join(d, ref)
            if os.path.isfile(cand):
                return Image.open(cand).convert("RGB")
            cand_base = os.path.join(d, base)
            if os.path.isfile(cand_base):
                return Image.open(cand_base).convert("RGB")
    except Exception:
        return None
    return None


class ImageConsistencyChecker:
    """Checks image columns using a pretrained CNN (MobileNetV2) or PIL histogram fallback."""

    def __init__(self, threshold: float = 0.75):
        self.threshold = threshold
        self._model = None
        self._transform = None
        self.backend = "PIL-histogram-fallback"

        if HAS_TORCH:
            try:
                weights = models.MobileNet_V2_Weights.DEFAULT
                base = models.mobilenet_v2(weights=weights)
                base.classifier = torch.nn.Identity()
                base.eval()
                self._model = base
                self._transform = weights.transforms()
                self.backend = "MobileNetV2-pretrained"
            except Exception:
                self._model = None

    def _embed(self, img: Image.Image) -> np.ndarray:
        if self._model is not None and self._transform is not None:
            with torch.no_grad():
                tensor = self._transform(img).unsqueeze(0)
                vec = self._model(tensor).squeeze(0).numpy()
        else:
            resized = img.resize((64, 64))
            arr = np.asarray(resized, dtype=np.float32) / 255.0
            hist_r, _ = np.histogram(arr[:, :, 0], bins=16, range=(0, 1))
            hist_g, _ = np.histogram(arr[:, :, 1], bins=16, range=(0, 1))
            hist_b, _ = np.histogram(arr[:, :, 2], bins=16, range=(0, 1))
            vec = np.concatenate([hist_r, hist_g, hist_b]).astype(np.float32)

        norm = np.linalg.norm(vec)
        return vec / norm if norm > 0 else vec

    def check_dataframe(
        self,
        df: pd.DataFrame,
        excel_bytes: Optional[bytes] = None,
    ) -> List[ChangeLogEntry]:
        """Finds image columns (or embedded Excel images) and flags images below the similarity threshold."""
        flagged: List[ChangeLogEntry] = []

        # 1. If an Excel workbook with embedded images was uploaded, check those directly
        if excel_bytes is not None:
            embedded = self._extract_excel_images(excel_bytes)
            if len(embedded) >= 2:
                return self._score_embeddings(embedded, column="Image", df=df)

        for col in df.columns:
            refs: List[Tuple[Any, str]] = []
            for idx in df.index:
                val = df.at[idx, col]
                if _is_image_ref(val):
                    refs.append((idx, str(val).strip()))

            if len(refs) < 2:
                continue

            embeddings: List[Tuple[Any, str, np.ndarray]] = []
            for idx, ref in refs:
                img = _load_image(ref)
                if img is None:
                    flagged.append(
                        ChangeLogEntry(
                            row_idx=idx,
                            column=col,
                            old_value=ref,
                            new_value="REVIEW_REQUIRED",
                            reason=f"Image unreadable or missing ({self.backend})",
                            agent="ImageChecker",
                            confidence=0.40,
                            status="human_review",
                            step=4,
                        )
                    )
                    continue
                embeddings.append((idx, ref, self._embed(img)))

            if len(embeddings) < 2:
                continue

            flagged.extend(self._score_embeddings(embeddings, column=col, df=df))

        return flagged

    def _extract_excel_images(self, excel_bytes: bytes) -> List[Tuple[Any, str, np.ndarray]]:
        embeddings: List[Tuple[Any, str, np.ndarray]] = []
        try:
            from openpyxl import load_workbook
            wb = load_workbook(io.BytesIO(excel_bytes), data_only=True)
            ws = wb.active
            for img in getattr(ws, "_images", []):
                try:
                    # openpyxl anchor row is 0-indexed; row 0 is header, row 1 -> df index 0
                    anchor_row = img.anchor._from.row - 1
                    if anchor_row < 0:
                        continue
                    pil_img = Image.open(io.BytesIO(img._data())).convert("RGB")
                    ref_label = f"row_{anchor_row}"
                    if "Filename" in [c.value for c in ws[1]]:
                        fn_val = ws.cell(anchor_row + 2, 2).value
                        if fn_val:
                            ref_label = str(fn_val)
                    embeddings.append((anchor_row, ref_label, self._embed(pil_img)))
                except Exception:
                    continue
        except Exception:
            return []
        return embeddings

    def _score_embeddings(
        self,
        embeddings: List[Tuple[Any, str, np.ndarray]],
        column: str,
        df: pd.DataFrame,
    ) -> List[ChangeLogEntry]:
        flagged: List[ChangeLogEntry] = []
        mat = np.stack([e[2] for e in embeddings], axis=0)
        centroid = mat.mean(axis=0)
        c_norm = np.linalg.norm(centroid)
        if c_norm > 0:
            centroid = centroid / c_norm

        for idx, ref, vec in embeddings:
            sim = float(np.dot(vec, centroid))
            if sim < self.threshold:
                flagged.append(
                    ChangeLogEntry(
                        row_idx=idx,
                        column=column,
                        old_value=ref,
                        new_value="REVIEW_REQUIRED",
                        reason=f"Image object mismatch: similarity {sim:.3f} < {self.threshold:.2f} ({self.backend})",
                        agent="ImageChecker",
                        confidence=round(max(0.0, min(1.0, sim)), 3),
                        status="human_review",
                        step=4,
                    )
                )
        return flagged
