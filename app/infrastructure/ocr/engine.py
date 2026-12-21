import os
from collections.abc import Iterable, Mapping
from importlib.util import find_spec
from math import isfinite
from typing import Protocol

from app.core.config import Settings, get_settings
from app.domain.models import OcrBox


class OcrUnavailable(RuntimeError):
    pass


class Predictor(Protocol):
    def predict(self, path: str) -> Iterable[object]: ...


def _array(value: object) -> list[object]:
    # Paddle может возвращать numpy-массивы, где bool() неоднозначен.
    if hasattr(value, "tolist"):
        value = value.tolist()
    return list(value) if isinstance(value, (tuple, list)) else []


def _bbox(
    raw: object, i: int, text: str
) -> list[list[float]] | tuple[float, float, float, float]:
    coords = _array(raw)
    if len(coords) == 4 and all(isinstance(n, (int, float)) for n in coords):
        return (
            float(str(coords[0])),
            float(str(coords[1])),
            float(str(coords[2])),
            float(str(coords[3])),
        )
    polygon = []
    for point in coords:
        xy = _array(point)
        if len(xy) == 2:
            polygon.append([float(str(xy[0])), float(str(xy[1]))])
    return polygon if len(polygon) >= 3 else (0, i * 20, len(text) * 8, i * 20 + 14)


def normalize_output(output: Iterable[object], page: int = 0) -> list[OcrBox]:
    boxes: list[OcrBox] = []
    for item in output:
        data = item if isinstance(item, Mapping) else getattr(item, "json", {})
        data = data.get("res", data)
        texts = _array(data.get("rec_texts"))
        scores = _array(data.get("rec_scores"))
        coords = (
            _array(data.get("rec_polys"))
            or _array(data.get("rec_boxes"))
            or _array(data.get("dt_polys"))
        )
        for i, raw in enumerate(texts):
            if not isinstance(raw, str) or not raw.strip():
                continue
            bbox = _bbox(coords[i] if i < len(coords) else None, len(boxes), raw)
            score = float(str(scores[i])) if i < len(scores) else 1.0
            boxes.append(
                OcrBox(
                    raw.strip(),
                    bbox,
                    min(1.0, max(0.0, score)) if isfinite(score) else 0,
                    page,
                )
            )
    return boxes


class OcrEngine:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._model: Predictor | None = None
        self._failed = False

    @property
    def status(self) -> str:
        if self._model is not None:
            return "ready"
        if self._failed or find_spec("paddleocr") is None:
            return "unavailable"
        return "lazy"

    def warmup(self) -> Predictor:
        if self._model is None:
            os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "1")
            os.environ["PADDLEX_HOME"] = self.settings.PADDLEX_HOME
            os.environ["FLAGS_use_mkldnn"] = "0"
            try:
                from paddleocr import PaddleOCR

                model: Predictor = PaddleOCR(
                    lang="ru",
                    device=self.settings.OCR_DEVICE,
                    enable_mkldnn=False,
                    use_doc_orientation_classify=True,
                    use_doc_unwarping=False,
                    use_textline_orientation=False,
                )
            except Exception as exc:
                self._failed = True
                raise OcrUnavailable("Сервис OCR недоступен") from exc
            self._model = model
        return self._model

    def recognize(self, path: str, page: int) -> list[OcrBox]:
        return normalize_output(self.warmup().predict(path), page)
