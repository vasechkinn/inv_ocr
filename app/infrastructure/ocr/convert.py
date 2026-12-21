import logging
from collections.abc import Iterable
from contextlib import closing
from io import BytesIO
from math import ceil
from pathlib import Path
from tempfile import NamedTemporaryFile

import pypdfium2 as pdfium
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 50_000_000
_SIGNATURES = {
    b"%PDF-": ("pdf",),
    b"\x89PNG\r\n\x1a\n": ("png",),
    b"\xff\xd8\xff": ("jpg", "jpeg"),
    b"BM": ("bmp",),
    b"II*\x00": ("tif", "tiff"),
    b"MM\x00*": ("tif", "tiff"),
}


class FileConversionError(ValueError):
    pass


def inspect_upload(content: bytes, filename: str) -> str:
    allowed = next(
        (exts for magic, exts in _SIGNATURES.items() if content.startswith(magic)), ()
    )
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        allowed = ("webp",)
    if not allowed or Path(filename).suffix.lower()[1:] not in allowed:
        raise FileConversionError(
            "Формат файла не поддерживается или не соответствует расширению"
        )
    return allowed[0]


def cleanup_temp_files(paths: Iterable[str]) -> None:
    for path in paths:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            logging.getLogger(__name__).exception("Failed to remove OCR temporary file")


def _save(image: Image.Image, paths: list[str]) -> None:
    with NamedTemporaryFile(suffix=".png", delete=False) as target:
        paths.append(target.name)
        image.save(target, format="PNG")


def _check_size(width: int, height: int) -> None:
    if min(width, height) <= 0 or width * height > 50_000_000:
        raise FileConversionError("Недопустимый размер изображения")


def _render_pdf(content: bytes, paths: list[str], max_pages: int) -> None:
    with pdfium.PdfDocument(content) as pdf:
        if not 1 <= len(pdf) <= max_pages:
            raise FileConversionError(
                f"Допустимое число страниц PDF от 1 до {max_pages}"
            )
        for index in range(len(pdf)):
            with closing(pdf[index]) as page:
                scale = 2.5
                width, height = page.get_size()
                _check_size(ceil(width * scale), ceil(height * scale))
                with (
                    closing(page.render(scale=scale)) as bitmap,
                    bitmap.to_pil() as image,
                ):
                    _save(image, paths)


def convert_to_images(content: bytes, filename: str, max_pages: int = 5) -> list[str]:
    kind = inspect_upload(content, filename)
    paths: list[str] = []
    try:
        if kind == "pdf":
            _render_pdf(content, paths, max_pages)
        else:
            with Image.open(BytesIO(content)) as image:
                _check_size(*image.size)
                with (
                    ImageOps.exif_transpose(image) as oriented,
                    oriented.convert("RGB") as rgb,
                ):
                    _save(rgb, paths)
        return paths
    except Exception as exc:
        cleanup_temp_files(paths)
        if isinstance(exc, FileConversionError):
            raise
        if isinstance(
            exc,
            (
                ValueError,
                OSError,
                pdfium.PdfiumError,
                Image.DecompressionBombError,
                SyntaxError,
                OverflowError,
            ),
        ):
            raise FileConversionError("Некорректный PDF или изображение") from exc
        raise
