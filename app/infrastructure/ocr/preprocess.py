import logging
from pathlib import Path

from PIL import Image, ImageOps

from .convert import FileConversionError


def _deskew(image: Image.Image) -> Image.Image:
    try:
        import cv2
        import numpy as np
    except ImportError:
        return image

    try:
        with image.copy() as preview:
            preview.thumbnail((1500, 1500))
            mask = cv2.threshold(
                np.asarray(preview), 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU
            )[1]
            points = cv2.findNonZero(mask)
            if points is None or len(points) < 20:
                return image
            angle = cv2.minAreaRect(points)[-1]
            angle = (angle + 45) % 90 - 45
            if 0.3 < abs(angle) < 8:
                return image.rotate(
                    angle, resample=Image.Resampling.BICUBIC, fillcolor=255
                )
    except cv2.error:
        logging.getLogger(__name__).warning("OpenCV deskew skipped")
    return image


def preprocess_image(path: str) -> str:
    """Перезаписывает временный PNG на месте для общей очистки на всех этапах."""
    with Image.open(path) as source, ImageOps.exif_transpose(source) as oriented:
        gray = ImageOps.grayscale(oriented)
    if gray.width < 1000:
        height = max(1, round(gray.height * 1000 / gray.width))
        if height > 50000:
            raise FileConversionError("Недопустимые пропорции изображения")
        gray = gray.resize((1000, height), Image.Resampling.LANCZOS)
    with (
        ImageOps.autocontrast(gray, cutoff=1) as normalized,
        _deskew(normalized) as straight,
    ):
        straight.convert("RGB").save(Path(path), "PNG")
    return path
