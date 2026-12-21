from dataclasses import dataclass
from statistics import fmean

from ..models import OcrBox


@dataclass(slots=True)
class _Region:
    box: OcrBox
    left: float
    top: float
    right: float
    bottom: float

    @classmethod
    def from_box(cls, box: OcrBox) -> "_Region":
        if isinstance(box.bbox, tuple):
            return cls(box, *box.bbox)
        xs, ys = zip(*box.bbox, strict=True)
        return cls(box, min(xs), min(ys), max(xs), max(ys))

    @property
    def height(self) -> float:
        return max(self.bottom - self.top, 1)

    def same_row(self, other: "_Region") -> bool:
        overlap = min(self.bottom, other.bottom) - max(self.top, other.top)
        return self.box.page == other.box.page and overlap >= 0.4 * min(
            self.height, other.height
        )


def _line(row: list[_Region]) -> tuple[str, float]:
    row.sort(key=lambda rect: rect.left)
    parts = []
    for i, rect in enumerate(row):
        if i:
            prev = row[i - 1]
            gap = rect.left - prev.right
            height = min(rect.height, prev.height)
            parts.append("\t" if gap > height * 2 else "  " if gap > height else " ")
        parts.append(rect.box.text.strip())
    return "".join(parts), fmean(rect.box.score for rect in row)


def reconstruct_layout(boxes: list[OcrBox]) -> tuple[str, list[tuple[str, float]]]:
    regions = [_Region.from_box(box) for box in boxes if box.text.strip() and box.bbox]
    regions.sort(key=lambda r: (r.box.page, (r.top + r.bottom) / 2, r.left))
    lines = []
    row: list[_Region] = []
    for rect in regions:
        if row and not row[0].same_row(rect):
            lines.append(_line(row))
            row = []
        row.append(rect)
    if row:
        lines.append(_line(row))
    return "\n".join(line for line, _ in lines), lines


def boxes_from_plain_text(text: str) -> list[OcrBox]:
    return [
        OcrBox(line, (0, i * 20, len(line) * 8, i * 20 + 14), page=page)
        for page, section in enumerate(text.split("\f"))
        for i, line in enumerate(section.splitlines())
        if line.strip()
    ]
