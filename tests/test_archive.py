import base64
import json
from hashlib import sha256
from io import BytesIO
from threading import current_thread
from zipfile import ZIP_BZIP2, ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.api.deps import get_job_manager, get_ocr_pipeline
from app.core.config import get_settings
from app.domain.models import OcrBox
from app.infrastructure.ocr.archive import (
    ArchiveTooLargeError,
    UnpackedArchive,
    extract_zip_entries,
    make_preview_data_url,
)
from app.infrastructure.ocr.convert import FileConversionError
from app.infrastructure.ocr.engine import OcrUnavailable, normalize_output
from app.infrastructure.ocr.pipeline import OcrJobManager, OcrPipeline
from app.main import app

URL = "/api/v1/ocr/parse-archive"
STREAM_URL = f"{URL}/stream"
type Headers = tuple[dict[str, str], dict[str, str]]


def _document(pdf: bool = False) -> bytes:
    stream = BytesIO()
    with Image.new("RGB", (192, 100), "white") as image:
        if pdf:
            image.save(stream, "PDF", save_all=True, append_images=[image.copy()])
        else:
            image.save(stream, "PNG")
    return stream.getvalue()


PNG = _document()
PDF = _document(pdf=True)


def _zip(files: dict[str, bytes], method: int = ZIP_DEFLATED) -> bytes:
    stream = BytesIO()
    with ZipFile(stream, "w", compression=method) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return stream.getvalue()


def _extract(
    data: bytes, *, count: int = 30, per_file: int = 100_000, total: int = 200_000
) -> UnpackedArchive:
    return extract_zip_entries(
        data, max_files=count, max_file_bytes=per_file, max_total_bytes=total
    )


def test_subdirectories_metadata_and_skips() -> None:
    data = _zip(
        {
            "folder/": b"",
            "folder/счёт.png": PNG,
            "документы/2.pdf": PDF,
            "__MACOSX/1.png": PNG,
            "folder/.DS_Store": b"junk",
            "Thumbs.db": b"junk",
            "folder/.hidden.png": PNG,
            "notes.txt": b"memo",
            "child.zip": _zip({"hidden.png": PNG}),
            "empty.png": b"",
            "fake.pdf": PNG,
        }
    )
    result = _extract(data, count=2)
    assert [(e.filename, e.content) for e in result.entries] == [
        ("folder/счёт.png", PNG),
        ("документы/2.pdf", PDF),
    ]
    skipped = {item.filename: item.reason for item in result.skipped}
    assert set(skipped) == {"notes.txt", "child.zip", "empty.png", "fake.pdf"}
    assert "Вложенные" in skipped["child.zip"] and "пустой" in skipped["empty.png"]


def test_cp866_and_safe_display_paths() -> None:
    data = _zip(
        {
            "name.png": PNG,
            "../../evil.png": PNG,
            r"C:\..\folder\.\one.png": PNG,
            "/" + "a" * 300 + ".png": PNG,
        }
    )
    data = data.replace(b"name.png", "счёт.png".encode("cp866"))
    names = [entry.filename for entry in _extract(data).entries]
    assert names[:3] == ["счёт.png", "evil.png", "folder/one.png"]
    assert len(names[3]) == 255 and names[3].endswith(".png")


def test_encrypted_rejected() -> None:
    data = bytearray(_zip({"private.png": PNG}))
    data[6] |= 1
    data[data.index(b"PK\x01\x02") + 8] |= 1
    with pytest.raises(FileConversionError, match="Архив защищён паролем"):
        _extract(bytes(data))


@pytest.mark.parametrize("data", [b"not a zip", b"PK\x03\x04broken"])
def test_invalid_zip(data: bytes) -> None:
    with pytest.raises(FileConversionError, match="Некорректный ZIP-архив"):
        _extract(data)


def test_crc_failure_and_unsupported_compression() -> None:
    damaged = _zip({"doc.png": PNG}, ZIP_STORED).replace(PNG, bytes(len(PNG)))
    with pytest.raises(FileConversionError, match="Некорректный ZIP-архив"):
        _extract(damaged)
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("a.png", PNG, compress_type=ZIP_BZIP2)
        archive.writestr("b.png", PNG)
    result = _extract(stream.getvalue())
    assert [entry.filename for entry in result.entries] == ["b.png"]
    assert result.skipped[0].reason == "Неподдерживаемый метод сжатия"


def test_supported_count() -> None:
    with pytest.raises(FileConversionError, match="не найдено поддерживаемых"):
        _extract(_zip({"a.txt": b"only text"}))
    with pytest.raises(FileConversionError, match="максимум 1"):
        _extract(_zip({"a.png": PNG, "b.png": PNG}), count=1)


def test_stream_limits_and_skipped_bytes() -> None:
    data = _zip({"big.png": PNG + bytes(1_000_000), "ok.png": PNG})
    with pytest.raises(ArchiveTooLargeError, match="распакованного архива"):
        _extract(data, total=70_000)
    budget = 2 * len(PNG) + 1
    result = _extract(data, per_file=len(PNG), total=budget)
    assert [entry.filename for entry in result.entries] == ["ok.png"]
    assert result.skipped[0].reason == "Файл превышает максимальный размер"
    with pytest.raises(ArchiveTooLargeError):
        _extract(data, per_file=len(PNG), total=budget - 1)
    with pytest.raises(ArchiveTooLargeError):
        _extract(_zip({"1.png": PNG, "2.png": PNG}), total=2 * len(PNG) - 1)


def test_preview_size_and_corrupt_input() -> None:
    assert make_preview_data_url(PNG[:10], "broken.png") is None
    for data, name in [(PNG, "a.png"), (PDF, "a.pdf")]:
        url = make_preview_data_url(data, name, max_dim=64)
        assert url
        with Image.open(BytesIO(base64.b64decode(url.split(",")[1]))) as image:
            assert max(image.size) <= 64 and image.mode == "RGB"


def test_preview_applies_exif_orientation() -> None:
    stream = BytesIO()
    with Image.new("RGB", (20, 10)) as image:
        exif = image.getexif()
        exif[274] = 6
        image.save(stream, "JPEG", exif=exif)
    url = make_preview_data_url(stream.getvalue(), "photo.jpg")
    assert url
    with Image.open(BytesIO(base64.b64decode(url.split(",")[1]))) as preview:
        assert preview.size == (10, 20)


class Engine:
    def __init__(self) -> None:
        self.pages: list[int] = []

    def recognize(self, path: str, page: int) -> list[OcrBox]:
        assert current_thread().name.startswith("ocr")
        self.pages.append(page)
        text = "Счёт № 1 от 01.03.2026" if page == 0 else "УПД № 25"
        return normalize_output([{"rec_texts": [text]}], page)


@pytest.mark.parametrize("url", [URL, STREAM_URL])
def test_auth_and_rate_limit(client: TestClient, users: Headers, url: str) -> None:
    files = {"file": ("docs.zip", _zip({"one.png": PNG}))}
    get_settings().RATE_LIMIT_ENABLED = True
    get_settings().RATE_LIMIT_OCR_PER_MIN = 1
    app.dependency_overrides[get_ocr_pipeline] = lambda: OcrPipeline(Engine())
    assert client.post(url, files=files).status_code == 401
    assert client.post(url, headers=users[0], files=files).status_code == 200
    limited = client.post(url, headers=users[0], files=files)
    assert limited.status_code == 429 and "Retry-After" in limited.headers


@pytest.mark.parametrize("url", [URL, STREAM_URL])
def test_upload_limits_and_validation(
    client: TestClient, users: Headers, url: str
) -> None:
    def post(data: bytes) -> int:
        response = client.post(
            url, headers=users[0], files={"file": ("upload.zip", data)}
        )
        if response.status_code != 200:
            assert response.json()["detail"]
        return response.status_code

    settings = get_settings()
    settings.MAX_ARCHIVE_SIZE_MB = 1
    assert post(b"") == post(b"not zip") == 400
    assert post(b"PK\x03\x04broken") == post(_zip({})) == 400
    assert post(bytes(1024 * 1024 + 1)) == 413
    assert post(bytes(1024 * 1024 + 65537)) == 413
    settings.MAX_ARCHIVE_UNCOMPRESSED_MB = 1
    assert post(_zip({"a.png": PNG + bytes(1024 * 1024)})) == 413

    settings.MAX_ARCHIVE_SIZE_MB = 2
    settings.MAX_UPLOAD_SIZE_MB = 1
    settings.MAX_ARCHIVE_UNCOMPRESSED_MB = 2
    app.dependency_overrides[get_ocr_pipeline] = lambda: OcrPipeline(Engine())
    data = _zip({"oversize.png": PNG + bytes(1_200_000), "ok.png": PNG}, ZIP_STORED)
    assert post(data) == 200
    for route in ["/api/v1/ocr/parse", "/api/v1/ocr/jobs", "/upload/"]:
        response = client.post(route, headers=users[0], files={"file": ("a.png", data)})
        assert response.status_code == 413


def test_mixed_archive_previews_auto_and_cache(
    client: TestClient, users: Headers
) -> None:
    engine = Engine()
    app.dependency_overrides[get_ocr_pipeline] = lambda: OcrPipeline(engine)
    archive = _zip(
        {
            "a.png": PNG,
            "bad.png": PNG[:10],
            "sub/b.pdf": PDF,
            "notes.txt": b"notes",
        }
    )
    files = {"file": ("docs.zip", archive)}
    response = client.post(
        URL,
        headers=users[0],
        files=files,
        data={"document_type": "auto", "include_previews": "true"},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["archive_name"] == "docs.zip" and data["total_files"] == 4
    assert data["processed"] == 2 and data["failed"] == 1
    assert [s["filename"] for s in data["skipped"]] == ["notes.txt"]
    first, bad, last = data["items"]
    assert not bad["success"] and bad["error"] and bad["result"] is None
    assert engine.pages == [0, 0, 1]
    for item, body, kind in [(first, PNG, "invoice"), (last, PDF, "upd")]:
        assert item["success"] and item["error"] is None
        result = item["result"]
        assert result["document_type"] == kind and result["auto_detected"]
        assert not result["cached"] and result["file_hash"] == sha256(body).hexdigest()
        assert result["original_filename"] == item["filename"]
        prefix, encoded = item["preview_url"].split(",")
        assert prefix == "data:image/jpeg;base64"
        with Image.open(BytesIO(base64.b64decode(encoded, validate=True))) as image:
            assert image.format == "JPEG"
            image.load()

    repeat = client.post(
        URL, headers=users[0], files=files, data={"document_type": "tax_invoice"}
    ).json()
    assert repeat["processed"] == 2 and engine.pages == [0, 0, 1]
    for item in repeat["items"]:
        assert item["preview_url"] is None
        if item["success"]:
            assert item["result"]["cached"]
            assert item["result"]["document_type"] == "tax_invoice"
            assert not item["result"]["auto_detected"]


def test_per_file_errors_and_service_errors(client: TestClient, users: Headers) -> None:
    class FailingEngine:
        def recognize(self, path: str, page: int) -> list[OcrBox]:
            raise RuntimeError("sensitive engine details")

    class MissingEngine:
        def recognize(self, path: str, page: int) -> list[OcrBox]:
            raise OcrUnavailable("Сервис OCR недоступен")

    get_settings().MAX_PDF_PAGES = 1
    files = {"file": ("docs.zip", _zip({"two.pdf": PDF, "one.png": PNG}))}
    app.dependency_overrides[get_ocr_pipeline] = lambda: OcrPipeline(FailingEngine())
    response = client.post(URL, headers=users[0], files=files)
    assert response.status_code == 200 and response.json()["failed"] == 2
    pdf, image = response.json()["items"]
    assert "число страниц" in pdf["error"] and image["error"] == "Ошибка OCR"
    assert "sensitive" not in response.text
    response = client.post(STREAM_URL, headers=users[0], files=files)
    assert "sensitive" not in response.text
    assert json.loads(response.text.splitlines()[-1])["error"] == "Ошибка OCR"
    app.dependency_overrides[get_ocr_pipeline] = lambda: OcrPipeline(MissingEngine())
    assert client.post(URL, headers=users[0], files=files).status_code == 503
    response = client.post(STREAM_URL, headers=users[0], files=files)
    assert (
        json.loads(response.text.splitlines()[-1])["error"] == "Сервис OCR недоступен"
    )
    jobs = OcrJobManager(max_pending=0)
    try:
        app.dependency_overrides[get_job_manager] = lambda: jobs
        assert client.post(URL, headers=users[0], files=files).status_code == 429
        response = client.post(STREAM_URL, headers=users[0], files=files)
        assert (
            json.loads(response.text.splitlines()[-1])["error"]
            == "Очередь OCR заполнена"
        )
    finally:
        jobs.shutdown()


def test_cache_shared_with_single_upload_and_no_text(
    client: TestClient, users: Headers
) -> None:
    class EmptyEngine:
        def recognize(self, path: str, page: int) -> list[OcrBox]:
            return []

    app.dependency_overrides[get_ocr_pipeline] = lambda: OcrPipeline(Engine())
    single = client.post(
        "/api/v1/ocr/parse", headers=users[0], files={"file": ("original.png", PNG)}
    )
    assert single.status_code == 200 and not single.json()["cached"]
    app.dependency_overrides[get_ocr_pipeline] = lambda: OcrPipeline(EmptyEngine())
    archive = _zip({"blank.pdf": PDF, "renamed.png": PNG})
    response = client.post(URL, headers=users[0], files={"file": ("docs.zip", archive)})
    assert response.status_code == 200
    blank, cached = response.json()["items"]
    assert not blank["success"] and blank["error"] == "Текст не распознан"
    assert cached["result"]["cached"]
    assert cached["result"]["original_filename"] == "renamed.png"


def test_stream_mixed_archive_previews_and_cache(
    client: TestClient, users: Headers
) -> None:
    engine = Engine()
    app.dependency_overrides[get_ocr_pipeline] = lambda: OcrPipeline(engine)
    archive = _zip(
        {"счёт.png": PNG, "bad.png": PNG[:10], "sub/b.pdf": PDF, "notes.txt": b"notes"}
    )
    files = {"file": ("docs.zip", archive)}
    response = client.post(
        STREAM_URL,
        headers=users[0],
        files=files,
        data={"document_type": "auto", "include_previews": "true"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/x-ndjson"
    assert response.headers["x-accel-buffering"] == "no"
    assert response.content.endswith(b"\n")
    manifest, first, bad, last = map(json.loads, response.content.splitlines())
    assert manifest["type"] == "manifest" and manifest["archive_name"] == "docs.zip"
    assert manifest["filenames"] == ["счёт.png", "bad.png", "sub/b.pdf"]
    (skipped,) = manifest["skipped"]
    assert skipped["filename"] == "notes.txt" and skipped["reason"]
    for index, item in enumerate([first, bad, last]):
        assert item["type"] == "item" and item["index"] == index
        assert item["filename"] == manifest["filenames"][index]
    assert not bad["success"] and bad["error"] and bad["result"] is None
    for item, body, kind in [(first, PNG, "invoice"), (last, PDF, "upd")]:
        assert item["success"] and item["error"] is None
        result = item["result"]
        assert result["document_type"] == kind and result["auto_detected"]
        assert not result["cached"] and result["file_hash"] == sha256(body).hexdigest()
        prefix, encoded = item["preview_url"].split(",")
        assert prefix == "data:image/jpeg;base64"
        with Image.open(BytesIO(base64.b64decode(encoded, validate=True))) as image:
            assert image.format == "JPEG"
            image.load()
    assert engine.pages == [0, 0, 1]
    repeat = client.post(STREAM_URL, headers=users[0], files=files)
    _, first, bad, last = map(json.loads, repeat.content.splitlines())
    assert first["result"]["cached"] and last["result"]["cached"]
    assert first["preview_url"] is last["preview_url"] is None
    assert engine.pages == [0, 0, 1]


def test_no_raw_ocr_controls(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "toggleRawOcrBtn" not in response.text
    assert "raw_ocr_box" not in response.text
