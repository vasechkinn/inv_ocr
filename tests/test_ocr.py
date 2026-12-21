import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Event
from time import monotonic, sleep

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.api.deps import get_ocr_pipeline
from app.core.config import get_settings
from app.domain.extractors import extract_document
from app.domain.models import OcrBox
from app.infrastructure.ocr.convert import (
    FileConversionError,
    cleanup_temp_files,
    convert_to_images,
    inspect_upload,
)
from app.infrastructure.ocr.engine import normalize_output
from app.infrastructure.ocr.llm_fallback import apply_fallback
from app.infrastructure.ocr.pipeline import OcrJobManager, OcrPipeline, QueueFull
from app.main import app

OCR = "/api/v1/ocr"
type Headers = tuple[dict[str, str], dict[str, str]]


def _file(kind: str = "PNG") -> bytes:
    output = BytesIO()
    with Image.new("RGB", (192, 100), "white") as image:
        if kind == "PDF":
            image.save(output, kind, save_all=True, append_images=[image.copy()])
        else:
            image.save(output, kind)
    return output.getvalue()


class FakeEngine:
    def __init__(self) -> None:
        self.paths: list[Path] = []

    def recognize(self, path: str, page: int) -> list[OcrBox]:
        self.paths.append(Path(path))
        with Image.open(path) as image:
            assert image.width >= 1000 and image.mode == "RGB"
        lines = (
            ["УПД № 25 от 01.03.2026", "Продавец: ООО Луч, ИНН 7707083893"]
            if page == 0
            else ["НДС 20%", "Всего к оплате (9) 1 000,00 X 200,00 1 200,00"]
        )
        return normalize_output(
            [{"res": {"rec_texts": lines, "rec_scores": [0.9, 0.8]}}], page
        )


def test_conversion_formats() -> None:
    for kind in ("BMP", "JPEG", "WEBP", "TIFF", "PNG"):
        paths = convert_to_images(_file(kind), f"img.{kind}")
        try:
            assert len(paths) == 1 and Path(paths[0]).read_bytes().startswith(
                b"\x89PNG"
            )
        finally:
            cleanup_temp_files(paths)
    with pytest.raises(FileConversionError):
        inspect_upload(_file(), "wrong.pdf")
    with pytest.raises(FileConversionError):
        convert_to_images(b"%PDF-corrupt", "file.pdf")
    with pytest.raises(FileConversionError):
        convert_to_images(_file("PDF"), "file.pdf", max_pages=1)


def test_normalization() -> None:
    raw = {
        "rec_texts": ["B", "A"],
        "rec_scores": [0.8, 0.9],
        "rec_polys": [
            [[0, 10], [100, 10], [100, 20], [0, 20]],
            [[0, 0], [100, 0], [100, 9], [0, 9]],
        ],
    }
    boxes = normalize_output([raw], 1)
    assert boxes[1].page == 1 and boxes[1].score == 0.9
    assert extract_document(boxes).raw_text == "A\nB"


def test_api_multi_page_cache_and_legacy(client: TestClient, users: Headers) -> None:
    engine = FakeEngine()
    app.dependency_overrides[get_ocr_pipeline] = lambda: OcrPipeline(engine)
    body = _file("PDF")
    files = {"file": ("a.pdf", body)}
    headers = users[0]
    response = client.post(OCR + "/parse", headers=headers, files=files)
    assert response.status_code == 200, response.text
    data = response.json()
    assert (
        data["document_type"] == "upd" and data["auto_detected"] and not data["cached"]
    )
    assert data["file_hash"] == sha256(body).hexdigest()
    assert data["provider_inn"] == "7707083893" and data["summa"] == "1200.00"
    assert data["nds_sum"] == "200.00" and data["field_confidence"]["summa"] == 0.8
    assert len(engine.paths) == 2 and not any(p.exists() for p in engine.paths)
    forced = client.post(
        OCR + "/parse",
        headers=headers,
        files=files,
        data={"document_type": "tax_invoice"},
    ).json()
    assert (
        forced["cached"]
        and not forced["auto_detected"]
        and forced["document_type"] == "tax_invoice"
    )
    assert (
        client.post(
            OCR + "/parse", headers=headers, files={"file": ("a.png", body)}
        ).status_code
        == 400
    )
    legacy = client.post(
        "/upload/", headers=headers, files=files, data={"document_type": "upd"}
    ).json()
    details = legacy["payment_details"]
    assert details["total_sum"] == "1200,00" and details["date"] == "2026-03-01"
    assert legacy["full_text"]["full_text"] == data["raw_text"]
    assert legacy["full_text"]["date"] == "01.03.2026"
    assert len(engine.paths) == 2


def test_job_poll_and_invalid_uploads(client: TestClient, users: Headers) -> None:
    headers, other = users
    engine = FakeEngine()
    app.dependency_overrides[get_ocr_pipeline] = lambda: OcrPipeline(engine)
    files = {"file": ("ok.png", _file())}
    assert client.post(OCR + "/jobs", files=files).status_code == 401
    assert client.post(OCR + "/parse", files=files).status_code == 401
    submitted = client.post(OCR + "/jobs", headers=headers, files=files)
    assert submitted.status_code == 202
    url = OCR + "/jobs/" + submitted.json()["job_id"]
    assert client.get(url, headers=other).status_code == 404
    assert client.get(url).status_code == 401
    deadline = monotonic() + 4
    while monotonic() < deadline:
        job = client.get(url, headers=headers).json()
        if job["status"] == "completed":
            assert job["result"]["document_number"] == "25"
            break
        sleep(0.01)
    else:
        pytest.fail("job did not complete")
    assert (
        client.post(
            OCR + "/parse",
            headers=headers,
            files=files,
            data={"document_type": "unknown"},
        ).status_code
        == 422
    )
    get_settings().MAX_UPLOAD_SIZE_MB = 1
    for body, code in (
        (b"", 400),
        (b"invalid", 400),
        (b"a" * 1048577, 413),
        (b"a" * 1200000, 413),
    ):
        assert (
            client.post(
                OCR + "/jobs", headers=headers, files={"file": ("a.png", body)}
            ).status_code
            == code
        )
    get_settings().RATE_LIMIT_ENABLED = True
    get_settings().RATE_LIMIT_OCR_PER_MIN = 1
    assert client.post("/upload/", headers=headers, files=files).status_code == 200
    assert client.post(OCR + "/parse", headers=headers, files=files).status_code == 429


def test_cleanup_after_failure_and_bounded_jobs(client: TestClient) -> None:
    gate = Event()

    class BrokenEngine(FakeEngine):
        def recognize(self, path: str, page: int) -> list[OcrBox]:
            self.paths.append(Path(path))
            gate.wait(timeout=2)
            raise RuntimeError("internal detail")

    engine = BrokenEngine()
    pipeline = OcrPipeline(engine)
    jobs = OcrJobManager(max_jobs=1, max_pending=1)
    try:
        job = jobs.submit(1, pipeline, _file(), "bad.png")
        with pytest.raises(QueueFull):
            jobs.submit(1, pipeline, _file(), "next.png")
    finally:
        gate.set()
        jobs.shutdown()
    failed = jobs.get(job.job_id, 1)
    assert failed and failed.status == "failed" and failed.error == "Ошибка OCR"
    assert engine.paths and not any(p.exists() for p in engine.paths)


def test_llm_fallback(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    result = extract_document(
        "Счет № 15 от 01.02.2026\nПоставщик: ООО Мир ИНН 7707083897"
    )
    calls = []

    def post(url: str, **kwargs: object) -> httpx.Response:
        calls.append(url)
        body = kwargs["json"]
        assert isinstance(body, dict)
        fmt = body["response_format"]
        assert fmt["type"] == "json_schema"
        fields = dict.fromkeys(fmt["json_schema"]["schema"]["required"])
        fields.update(
            {
                "provider_inn": "7707083893",
                "summa": "1200.19",
                "document_number": "malformed",
            }
        )
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "choices": [{"message": {"content": json.dumps(fields)}}],
            },
        )

    monkeypatch.setattr(httpx, "post", post)
    assert apply_fallback(result, settings) == result and not calls
    settings.LLM_API_KEY = "testing"
    corrected = apply_fallback(result, settings)
    assert str(corrected.summa) == "1200.19" and corrected.provider_inn == "7707083893"
    assert corrected.document_number == "15"
    assert apply_fallback(corrected, settings) == corrected and len(calls) == 1
