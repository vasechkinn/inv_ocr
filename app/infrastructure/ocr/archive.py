import base64
import logging
import struct
import zipfile
import zlib
from contextlib import closing
from dataclasses import dataclass
from io import BytesIO

import pypdfium2 as pdfium
from PIL import Image, ImageOps

from .convert import FileConversionError, _check_size, inspect_upload

_ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
_INVALID_ZIP = "Некорректный ZIP-архив"


class ArchiveTooLargeError(FileConversionError):
    pass


@dataclass(slots=True)
class ArchiveEntry:
    filename: str
    content: bytes


@dataclass(slots=True)
class SkippedArchiveEntry:
    filename: str
    reason: str


@dataclass(slots=True)
class UnpackedArchive:
    entries: list[ArchiveEntry]
    skipped: list[SkippedArchiveEntry]


def _decode_name(info: zipfile.ZipInfo) -> str:
    if not info.flag_bits & 0x800:
        for encoding in ("cp866", "cp1251"):
            try:
                return info.filename.encode("cp437").decode(encoding)
            except UnicodeError:
                continue
    return info.filename


def _display_name(info: zipfile.ZipInfo) -> str | None:
    name = _decode_name(info).replace("\\", "/")
    parts = []
    for segment in name.split("/"):
        segment = "".join(c for c in segment if c.isprintable()).strip()
        if segment in ("", ".", "..") or segment.endswith(":"):
            continue
        parts.append(segment)
    if not parts or "__MACOSX" in parts or parts[-1].startswith("."):
        return None
    if parts[-1].lower() == "thumbs.db":
        return None
    # Сохраняем расширение файла, даже если путь каталогов длиннее 255 символов.
    path = "/".join(parts)
    return path if len(path) <= 255 else parts[-1][-255:]


def _skip_reason(data: bytes, name: str) -> str | None:
    if not data:
        return "Файл пустой"
    if name.lower().endswith(".zip") or data.startswith(_ZIP_MAGIC):
        return "Вложенные ZIP-архивы не поддерживаются"
    try:
        inspect_upload(data, name)
    except FileConversionError as exc:
        return str(exc)
    return None


def _read_entry(
    zf: zipfile.ZipFile, info: zipfile.ZipInfo, file_limit: int, remaining: int
) -> tuple[bytes | None, int]:
    """Учитывает все прочитанные байты в общем лимите архива."""
    buffer = BytesIO()
    size = 0
    with zf.open(info) as source:
        while True:
            chunk = source.read(min(65536, min(file_limit, remaining) - size + 1))
            if not chunk:
                return buffer.getvalue(), size
            size += len(chunk)
            if size > remaining:
                raise ArchiveTooLargeError(
                    "Превышен допустимый размер распакованного архива"
                )
            if size > file_limit:
                return None, size
            buffer.write(chunk)


def extract_zip_entries(
    content: bytes, *, max_files: int, max_file_bytes: int, max_total_bytes: int
) -> UnpackedArchive:
    if not content.startswith(_ZIP_MAGIC):
        raise FileConversionError(_INVALID_ZIP)
    entries: list[ArchiveEntry] = []
    skipped: list[SkippedArchiveEntry] = []
    total = 0
    try:
        with zipfile.ZipFile(BytesIO(content)) as zf:
            for info in zf.infolist():
                if info.flag_bits & 1:
                    raise FileConversionError("Архив защищён паролем")
                if info.is_dir():
                    continue
                name = _display_name(info)
                if not name:
                    continue
                # ZipExtFile не ограничивает вывод декодера для BZIP2/LZMA.
                if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    skipped.append(
                        SkippedArchiveEntry(name, "Неподдерживаемый метод сжатия")
                    )
                    continue
                data, size = _read_entry(
                    zf, info, max_file_bytes, max_total_bytes - total
                )
                total += size
                if data is None:
                    skipped.append(
                        SkippedArchiveEntry(name, "Файл превышает максимальный размер")
                    )
                    continue
                if reason := _skip_reason(data, name):
                    skipped.append(SkippedArchiveEntry(name, reason))
                    continue
                if len(entries) >= max_files:
                    raise FileConversionError(
                        f"В архиве слишком много поддерживаемых файлов (максимум {max_files})"
                    )
                entries.append(ArchiveEntry(name, data))
    except FileConversionError:
        raise
    except (
        zipfile.BadZipFile,
        ValueError,
        EOFError,
        NotImplementedError,
        OverflowError,
        zlib.error,
        struct.error,
    ) as exc:
        raise FileConversionError(_INVALID_ZIP) from exc
    if not entries:
        raise FileConversionError(
            "В архиве не найдено поддерживаемых файлов (PNG, JPG, BMP, TIFF, WEBP, PDF)"
        )
    return UnpackedArchive(entries, skipped)


def _jpeg_url(image: Image.Image, max_dim: int) -> str:
    image.thumbnail((max_dim, max_dim))
    output = BytesIO()
    with image.convert("RGB") as rgb:
        rgb.save(output, format="JPEG", quality=75)
    return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode(
        "ascii"
    )


def make_preview_data_url(
    content: bytes, filename: str, max_dim: int = 1200
) -> str | None:
    try:
        if inspect_upload(content, filename) == "pdf":
            with pdfium.PdfDocument(content) as pdf, closing(pdf[0]) as page:
                scale = min(2.5, max_dim / max(page.get_size()))
                with (
                    closing(page.render(scale=scale)) as bitmap,
                    bitmap.to_pil() as image,
                ):
                    return _jpeg_url(image, max_dim)
        with Image.open(BytesIO(content)) as image:
            _check_size(*image.size)
            with ImageOps.exif_transpose(image) as oriented:
                return _jpeg_url(oriented, max_dim)
    except Exception:
        logging.getLogger(__name__).debug(
            "Unable to generate OCR preview", exc_info=True
        )
        return None
