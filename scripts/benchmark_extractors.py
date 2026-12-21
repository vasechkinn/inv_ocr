"""Оценка качества извлечения реквизитов на размеченном датасете."""

import argparse
import json
import sys
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, NotRequired, TypedDict

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from app.domain.extractors import extract_document
from app.domain.models import DocumentType, OcrBox

if TYPE_CHECKING:
    from app.infrastructure.ocr.engine import OcrEngine

FIELDS = (
    "document_number",
    "date",
    "summa",
    "nds_percent",
    "nds_sum",
    "provider_inn",
    "provider_kpp",
    "provider_account",
    "provider_name",
    "buyer_inn",
    "buyer_name",
)


class Fixture(TypedDict):
    path: str
    document_type: str
    ocr_text: NotRequired[str | None]
    expected: dict[str, str | int | Decimal | None]


@dataclass
class Score:
    labeled: int = 0
    predicted: int = 0
    matched: int = 0

    def record(self, expected: str | int | Decimal, actual: object) -> bool:
        self.labeled += 1
        self.predicted += actual is not None
        if isinstance(actual, Decimal):
            match = actual == Decimal(expected)
        else:
            match = actual is not None and str(actual) == str(expected)
        self.matched += match
        return match


def print_scores(scores: dict[str, Score]) -> None:
    print(f"{'Field':<20} {'Precision':>10} {'Recall':>10} {'Exact match':>12}")
    for field, score in scores.items():
        precision = f"{score.matched / score.predicted:.1%}" if score.predicted else "-"
        recall = f"{score.matched / score.labeled:.1%}" if score.labeled else "-"
        exact = f"{score.matched}/{score.labeled}"
        print(f"{field:<20} {precision:>10} {recall:>10} {exact:>12}")


def recognize(path: Path, engine: "OcrEngine") -> list[OcrBox]:
    from PIL import Image

    from app.infrastructure.ocr.convert import cleanup_temp_files, convert_to_images
    from app.infrastructure.ocr.preprocess import preprocess_image

    content = path.read_bytes()
    name = path.name
    # В датасете есть GIF и JPEG с расширением .webp; приводим их только для бенчмарка.
    if content.startswith(b"GIF8"):
        output = BytesIO()
        with Image.open(BytesIO(content)) as image:
            image.convert("RGB").save(output, "PNG")
        content, name = output.getvalue(), "fixture.png"
    elif content.startswith(b"\xff\xd8\xff"):
        name = "fixture.jpg"

    pages = convert_to_images(content, name, engine.settings.MAX_PDF_PAGES)
    try:
        boxes = []
        for index, page in enumerate(pages):
            boxes.extend(engine.recognize(preprocess_image(page), index))
        return boxes
    finally:
        cleanup_temp_files(pages)


def benchmark(fixtures: list[Fixture], engine: "OcrEngine | None") -> int:
    scores = {field: Score() for field in FIELDS}
    skipped = errors = 0
    for fixture in fixtures:
        path = ROOT / fixture["path"]
        kind = DocumentType(fixture["document_type"])
        if engine is None:
            text = fixture.get("ocr_text")
            if not text or not text.strip():
                skipped += 1
                continue
            result = extract_document(text, kind)
        else:
            try:
                boxes = recognize(path, engine)
            except (OSError, ValueError, RuntimeError) as exc:
                print(f"{path}: {exc}", file=sys.stderr)
                errors += 1
                boxes = []
            result = extract_document(boxes, kind)

        for field, expected in fixture["expected"].items():
            if field not in scores:
                raise ValueError(f"Unknown field: {field}")
            if expected is None:
                continue
            actual = getattr(result, field)
            if not scores[field].record(expected, actual):
                print(
                    f"{fixture['path']} {field}: expected {expected}, got {actual}",
                    file=sys.stderr,
                )

    print(
        f"Evaluated {len(fixtures) - skipped}/{len(fixtures)}, skipped {skipped}, errors {errors}"
    )
    print_scores(scores)
    mismatch = any(s.matched != s.labeled for s in scores.values())
    return int(bool(errors) or mismatch)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ground-truth", type=Path, default=ROOT / "dataset/ground_truth.json"
    )
    parser.add_argument(
        "--from-text",
        action="store_true",
        help="Use transcribed entries and skip live OCR",
    )
    args = parser.parse_args(argv)
    try:
        fixtures: list[Fixture] = json.loads(
            args.ground_truth.read_text(encoding="utf-8"), parse_float=Decimal
        )
        engine = None
        if not args.from_text:
            from app.core.config import Settings
            from app.infrastructure.ocr.engine import OcrEngine, OcrUnavailable

            # Для офлайн-прогона не нужны ключ JWT и кеш OCR.
            engine = OcrEngine(Settings(TESTING=True))
            if engine.status == "unavailable":
                parser.error(
                    "Live OCR requires PaddleOCR. Use --from-text for fixtures."
                )
            try:
                engine.warmup()
            except OcrUnavailable as exc:
                parser.error(f"Cannot initialize PaddleOCR: {exc.__cause__}")
        return benchmark(fixtures, engine)
    except (OSError, ValueError, KeyError, InvalidOperation) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
