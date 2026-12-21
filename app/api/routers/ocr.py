import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.api.deps import CurrentUser, Jobs, Pipeline, ocr_limit
from app.api.schemas.ocr import ArchiveParseResponse, JobResponse, OcrResponse
from app.core.config import get_settings
from app.domain.models import DocumentType
from app.infrastructure.ocr.archive import ArchiveTooLargeError
from app.infrastructure.ocr.convert import FileConversionError, inspect_upload
from app.infrastructure.ocr.engine import OcrUnavailable
from app.infrastructure.ocr.pipeline import QueueFull

router = APIRouter(prefix="/api/v1/ocr", tags=["ocr"])
DocumentForm = Annotated[Literal["auto", "invoice", "tax_invoice", "upd"], Form()]


@dataclass(slots=True)
class Upload:
    content: bytes
    filename: str
    kind: DocumentType | None


async def _read_file(file: UploadFile, document_type: str, limit_mb: int) -> Upload:
    limit = limit_mb * 1024 * 1024
    filename = (file.filename or "").replace("\\", "/").split("/")[-1]
    if len(filename) > 255:
        raise HTTPException(400, "Слишком длинное имя файла")
    data = bytearray()
    try:
        if file.size is not None and file.size > limit:
            raise HTTPException(413, "Файл слишком большой")
        while chunk := await file.read(min(65536, limit + 1 - len(data))):
            if len(data) + len(chunk) > limit:
                raise HTTPException(413, "Файл слишком большой")
            data.extend(chunk)
    finally:
        await file.close()
    if not data:
        raise HTTPException(400, "Файл пустой")
    return Upload(
        bytes(data),
        filename,
        None if document_type == "auto" else DocumentType(document_type),
    )


async def read_upload(
    user: CurrentUser,
    file: Annotated[UploadFile, File()],
    document_type: DocumentForm = "auto",
    _: None = Depends(ocr_limit),
) -> Upload:
    upload = await _read_file(file, document_type, get_settings().MAX_UPLOAD_SIZE_MB)
    try:
        inspect_upload(upload.content, upload.filename)
    except FileConversionError as exc:
        raise HTTPException(400, str(exc)) from exc
    return upload


UploadData = Annotated[Upload, Depends(read_upload)]


@contextmanager
def _ocr_errors() -> Iterator[None]:
    try:
        yield
    except ArchiveTooLargeError as exc:
        raise HTTPException(413, str(exc)) from exc
    except FileConversionError as exc:
        raise HTTPException(400, str(exc)) from exc
    except OcrUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except QueueFull:
        raise HTTPException(429, "Очередь OCR заполнена") from None


@router.post("/parse")
async def parse(upload: UploadData, pipeline: Pipeline, jobs: Jobs) -> OcrResponse:
    with _ocr_errors():
        future = jobs.parse(pipeline, upload.content, upload.filename, upload.kind)
        return OcrResponse.from_parse(await asyncio.wrap_future(future))


@router.post("/parse-archive")
async def parse_archive(
    user: CurrentUser,
    pipeline: Pipeline,
    jobs: Jobs,
    file: Annotated[UploadFile, File()],
    document_type: DocumentForm = "auto",
    include_previews: Annotated[bool, Form()] = False,
    _: None = Depends(ocr_limit),
) -> ArchiveParseResponse:
    upload = await _read_file(file, document_type, get_settings().MAX_ARCHIVE_SIZE_MB)
    with _ocr_errors():
        future = jobs.parse_archive(
            pipeline, upload.content, upload.kind, include_previews=include_previews
        )
        data = await asyncio.wrap_future(future)
    return ArchiveParseResponse.from_parse(upload.filename, data)


@router.post("/jobs", status_code=202)
def submit(
    upload: UploadData, pipeline: Pipeline, jobs: Jobs, user: CurrentUser
) -> JobResponse:
    try:
        return JobResponse.from_job(
            jobs.submit(user.id, pipeline, upload.content, upload.filename, upload.kind)
        )
    except QueueFull:
        raise HTTPException(429, "Очередь OCR заполнена") from None


@router.get("/jobs/{job_id}")
def poll(job_id: str, user: CurrentUser, jobs: Jobs) -> JobResponse:
    job = jobs.get(job_id, user.id)
    if job is None:
        raise HTTPException(404, "Задание не найдено")
    return JobResponse.from_job(job)
