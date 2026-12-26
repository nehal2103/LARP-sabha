import io
import json
import os
from typing import Any, List, Optional, Tuple
from urllib.parse import urlparse

import numpy as np
import pandas as pd
from PIL import Image

from pipeline.models import ChangeLogEntry

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif")
DEFAULT_SEARCH_DIRS = (".", "human", "images", "uploads", "datasets")

try:
    import torch
    import torchvision.models as models
    HAS_TORCH = True
except ImportError:
    HAS_TORCH = False

try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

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


def _is_image_ref(val: Any) -> bool:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return False
    s = str(val).strip().lower()
    if not s:
        return False
    path = urlparse(s).path if s.startswith(("http://", "https://")) else s
    return path.endswith(IMAGE_EXTS)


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
    """Checks image columns via expected-object detection or centroid similarity."""

    def __init__(self, threshold: float = 0.60, expected_object: Optional[str] = None):
        self.threshold = threshold
        self.expected_object = (expected_object or "").strip() or None
        self._feat_model = None
        self._cls_model = None
        self._transform = None
        self._categories: List[str] = []
        self.backend = "PIL-histogram-fallback"

        if HAS_TORCH:
            try:
                weights = models.MobileNet_V2_Weights.DEFAULT
                cls_model = models.mobilenet_v2(weights=weights)
                cls_model.eval()
                self._cls_model = cls_model
                self._categories = list(weights.meta.get("categories", []))

                feat_model = models.mobilenet_v2(weights=weights)
                feat_model.classifier = torch.nn.Identity()
                feat_model.eval()
                self._feat_model = feat_model

                self._transform = weights.transforms()
                self.backend = "MobileNetV2-pretrained"
            except Exception:
                self._feat_model = None
                self._cls_model = None

        api_key = os.getenv("GEMINI_API_KEY")
        self._gemini = genai.Client(api_key=api_key) if (HAS_GENAI and api_key) else None

    def _embed(self, img: Image.Image) -> np.ndarray:
        if self._feat_model is not None and self._transform is not None:
            with torch.no_grad():
                tensor = self._transform(img).unsqueeze(0)
                vec = self._feat_model(tensor).squeeze(0).numpy()
        else:
            resized = img.resize((64, 64))
            arr = np.asarray(resized, dtype=np.float32) / 255.0
            hist_r, _ = np.histogram(arr[:, :, 0], bins=16, range=(0, 1))
            hist_g, _ = np.histogram(arr[:, :, 1], bins=16, range=(0, 1))
            hist_b, _ = np.histogram(arr[:, :, 2], bins=16, range=(0, 1))
            vec = np.concatenate([hist_r, hist_g, hist_b]).astype(np.float32)

        norm = np.linalg.norm(vec)
        return vec / norm if norm > 0 else vec

    def _check_expected_object(self, img: Image.Image, target: str) -> Tuple[bool, float, str]:
        """Checks if img contains `target` using MobileNetV2 ImageNet classes or Gemini Vision fallback."""
        target_low = target.lower()

        # 1. Try MobileNetV2 ImageNet category match (e.g. 'tiger', 'dog', 'car')
        if self._cls_model is not None and self._transform is not None and self._categories:
            match_ids = [i for i, cat in enumerate(self._categories) if target_low in cat.lower()]
            if match_ids:
                with torch.no_grad():
                    tensor = self._transform(img).unsqueeze(0)
                    logits = self._cls_model(tensor)
                    probs = torch.softmax(logits, dim=1).squeeze(0)
                    score = float(probs[match_ids].sum().item())
                    top_idx = int(torch.argmax(probs).item())
                    top_label = self._categories[top_idx]
                return score >= self.threshold, score, f"top='{top_label}', '{target}'={score:.3f}"

        # 2. Fallback to Gemini Vision for custom object names not in ImageNet (e.g. 'human', 'rider')
        if self._gemini is not None:
            try:
                buf = io.BytesIO()
                img.save(buf, format="JPEG")
                buf.seek(0)
                resp = self._gemini.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=[
                        f"Does this image contain '{target}'? Respond ONLY with JSON: {{\"match\": true/false, \"confidence\": 0.0-1.0, \"detected\": \"short label\"}}",
                        Image.open(buf),
                    ],
                    config={"response_mime_type": "application/json"},
                )
                data = json.loads((resp.text or "{}").strip())
                conf = float(data.get("confidence", 0.0))
                is_match = bool(data.get("match", False)) and conf >= self.threshold
                detected = data.get("detected", "unknown")
                return is_match, conf, f"detected='{detected}', conf={conf:.3f} (Gemini)"
            except Exception as e:
                return False, 0.0, f"Gemini vision error: {e}"

        return False, 0.0, f"Class '{target}' not in ImageNet and Gemini unavailable"

    def check_dataframe(
        self,
        df: pd.DataFrame,
        excel_bytes: Optional[bytes] = None,
    ) -> List[ChangeLogEntry]:
        """Finds image columns (or embedded Excel images) and flags mismatches for Human Review."""
        flagged: List[ChangeLogEntry] = []

        # 1. If an Excel workbook with embedded images was uploaded, check those directly
        if excel_bytes is not None:
            embedded_imgs = self._extract_excel_images(excel_bytes)
            if embedded_imgs:
                return self._evaluate_images(embedded_imgs, column="Image")

        # 2. Otherwise scan dataframe columns for image paths/URLs
        for col in df.columns:
            refs: List[Tuple[Any, str]] = []
            for idx in df.index:
                val = df.at[idx, col]
                if _is_image_ref(val):
                    refs.append((idx, str(val).strip()))

            if len(refs) < 2 and not self.expected_object:
                continue
            if len(refs) == 0:
                continue

            loaded: List[Tuple[Any, str, Image.Image]] = []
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
                loaded.append((idx, ref, img))

            if loaded:
                flagged.extend(self._evaluate_images(loaded, column=col))

        return flagged

    def _evaluate_images(
        self,
        items: List[Tuple[Any, str, Image.Image]],
        column: str,
    ) -> List[ChangeLogEntry]:
        flagged: List[ChangeLogEntry] = []

        if self.expected_object:
            for idx, ref, img in items:
                ok, score, detail = self._check_expected_object(img, self.expected_object)
                if not ok:
                    flagged.append(
                        ChangeLogEntry(
                            row_idx=idx,
                            column=column,
                            old_value=ref,
                            new_value="REVIEW_REQUIRED",
                            reason=f"Expected '{self.expected_object}' not matched ({detail}, threshold {self.threshold:.2f})",
                            agent="ImageChecker",
                            confidence=round(max(0.0, min(1.0, score)), 3),
                            status="human_review",
                            step=4,
                        )
                    )
            return flagged

        if len(items) < 2:
            return flagged

        embeddings = [(idx, ref, self._embed(img)) for idx, ref, img in items]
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

    def _extract_excel_images(self, excel_bytes: bytes) -> List[Tuple[Any, str, Image.Image]]:
        extracted: List[Tuple[Any, str, Image.Image]] = []
        try:
            from openpyxl import load_workbook
            wb = load_workbook(io.BytesIO(excel_bytes), data_only=True)
            ws = wb.active
            for img in getattr(ws, "_images", []):
                try:
                    anchor_row = img.anchor._from.row - 1
                    if anchor_row < 0:
                        continue
                    pil_img = Image.open(io.BytesIO(img._data())).convert("RGB")
                    ref_label = f"row_{anchor_row}"
                    if "Filename" in [c.value for c in ws[1]]:
                        fn_val = ws.cell(anchor_row + 2, 2).value
                        if fn_val:
                            ref_label = str(fn_val)
                    extracted.append((anchor_row, ref_label, pil_img))
                except Exception:
                    continue
        except Exception:
            return []
        return extracted
