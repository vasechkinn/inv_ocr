import logging
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from hashlib import sha256
from threading import BoundedSemaphore, Lock
from typing import Literal, Protocol
from uuid import uuid4

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings, get_settings
from app.domain.documents import DocumentData
from app.domain.extractors import extract_document
from app.domain.models import DocumentType, OcrBox
from app.infrastructure.db.database import SessionLocal
from app.infrastructure.db.repositories import get_ocr_cache, set_ocr_cache

from .archive import (
    SkippedArchiveEntry,
    UnpackedArchive,
    extract_zip_entries,
    make_preview_data_url,
)
from .convert import (
    FileConversionError,
    cleanup_temp_files,
    convert_to_images,
    inspect_upload,
)
from .engine import OcrEngine, OcrUnavailable
from .llm_fallback import apply_fallback
from .preprocess import preprocess_image

logger = logging.getLogger(__name__)
_boxes = TypeAdapter(list[OcrBox])


class Recognizer(Protocol):
    def recognize(self, path: str, page: int) -> list[OcrBox]: ...


@dataclass(slots=True)
class ParsedDocument(DocumentData):
    cached: bool = False


@dataclass(slots=True)
class ArchiveItem:
    filename: str
    result: ParsedDocument | None = None
    preview_url: str | None = None
    error: str | None = None


@dataclass(slots=True)
class ArchiveParseData:
    items: list[ArchiveItem]
    skipped: list[SkippedArchiveEntry]


class OcrPipeline:
    def __init__(
        self, engine: Recognizer | None = None, settings: Settings | None = None
    ) -> None:
        self.settings = settings or get_settings()
        self.engine = engine or OcrEngine(self.settings)

    def _cached(self, digest: str) -> list[OcrBox]:
        try:
            with SessionLocal() as db:
                row = get_ocr_cache(db, digest)
                if row:
                    boxes = _boxes.validate_json(row.ocr_payload_json)
                    if all(
                        0 <= box.page < self.settings.MAX_PDF_PAGES for box in boxes
                    ):
                        return boxes
        except (SQLAlchemyError, ValidationError):
            logger.warning("Unable to read OCR cache")
        return []

    def _recognize(self, content: bytes, filename: str) -> list[OcrBox]:
        paths = convert_to_images(content, filename, self.settings.MAX_PDF_PAGES)
        try:
            boxes = []
            for index, path in enumerate(paths):
                boxes.extend(self.engine.recognize(preprocess_image(path), index))
            if not any(box.text.strip() for box in boxes):
                raise FileConversionError("Текст не распознан")
            return boxes
        finally:
            cleanup_temp_files(paths)

    def parse(
        self,
        content: bytes,
        filename: str,
        document_type: DocumentType | None = None,
    ) -> ParsedDocument:
        inspect_upload(content, filename)
        digest = sha256(content).hexdigest()
        boxes = self._cached(digest)
        cached = bool(boxes)
        if not boxes:
            boxes = self._recognize(content, filename)
        result = apply_fallback(extract_document(boxes, document_type), self.settings)
        if not cached:
            try:
                with SessionLocal.begin() as db:
                    set_ocr_cache(db, digest, _boxes.dump_json(boxes).decode())
            except SQLAlchemyError:
                logger.warning("Unable to write OCR cache")
        return ParsedDocument(result, digest, filename, cached)

    def unpack_archive(self, content: bytes) -> UnpackedArchive:
        return extract_zip_entries(
            content,
            max_files=self.settings.MAX_ARCHIVE_FILES,
            max_file_bytes=self.settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024,
            max_total_bytes=self.settings.MAX_ARCHIVE_UNCOMPRESSED_MB * 1024 * 1024,
        )

    def parse_archive(
        self,
        content: bytes,
        document_type: DocumentType | None = None,
        *,
        include_previews: bool = False,
    ) -> ArchiveParseData:
        archive = self.unpack_archive(content)
        items = []
        for entry in archive.entries:
            item = ArchiveItem(entry.filename)
            try:
                item.result = self.parse(entry.content, entry.filename, document_type)
            except OcrUnavailable:
                raise
            except FileConversionError as exc:
                item.error = str(exc)
            except Exception:
                logger.exception("OCR processing failed for archive entry")
                item.error = "Ошибка OCR"
            else:
                if include_previews:
                    item.preview_url = make_preview_data_url(
                        entry.content, entry.filename
                    )
            items.append(item)
        return ArchiveParseData(items, archive.skipped)


class QueueFull(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class OcrJob:
    job_id: str
    user_id: int
    status: Literal["queued", "running", "completed", "failed"] = "queued"
    result: ParsedDocument | None = None
    error: str | None = None


class OcrJobManager:
    """Общая ограниченная очередь для синхронного OCR, прогрева и фоновых задач."""

    def __init__(self, max_jobs: int = 100, max_pending: int = 8) -> None:
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ocr")
        self._jobs: dict[str, OcrJob] = {}
        self._lock = Lock()
        self._slots = BoundedSemaphore(max_pending)
        self._capacity = max_jobs

    def _reserve(self, job: OcrJob) -> None:
        with self._lock:
            if len(self._jobs) >= self._capacity:
                oldest = next(
                    (
                        j.job_id
                        for j in self._jobs.values()
                        if j.status in ("completed", "failed")
                    ),
                    None,
                )
                if oldest is None:
                    raise QueueFull
                del self._jobs[oldest]
            self._jobs[job.job_id] = job

    def _set(self, job: OcrJob) -> None:
        with self._lock:
            self._jobs[job.job_id] = job

    def _schedule[T](
        self, run: Callable[[], T], job: OcrJob | None = None
    ) -> Future[T]:
        if not self._slots.acquire(blocking=False):
            raise QueueFull
        try:
            if job:
                self._reserve(job)
            future = self.executor.submit(run)
        except Exception:
            self._slots.release()
            if job:
                with self._lock:
                    self._jobs.pop(job.job_id, None)
            raise
        future.add_done_callback(lambda _: self._slots.release())
        return future

    def _enqueue(
        self,
        pipeline: OcrPipeline,
        content: bytes,
        filename: str,
        kind: DocumentType | None,
        job: OcrJob | None,
    ) -> Future[ParsedDocument]:
        def run() -> ParsedDocument:
            if job:
                self._set(replace(job, status="running"))
            try:
                result = pipeline.parse(content, filename, kind)
            except Exception as exc:
                if job:
                    error = (
                        str(exc)
                        if isinstance(exc, (FileConversionError, OcrUnavailable))
                        else "Ошибка OCR"
                    )
                    self._set(replace(job, status="failed", error=error))
                if not isinstance(exc, (FileConversionError, OcrUnavailable)):
                    logger.exception("OCR processing failed")
                raise
            if job:
                self._set(replace(job, status="completed", result=result))
            return result

        return self._schedule(run, job)

    def preview(self, content: bytes, filename: str) -> Future[str | None]:
        # PDFium должен работать в том же потоке, что и конвертация PDF.
        return self._schedule(lambda: make_preview_data_url(content, filename))

    def parse_archive(
        self,
        pipeline: OcrPipeline,
        content: bytes,
        document_type: DocumentType | None = None,
        *,
        include_previews: bool = False,
    ) -> Future[ArchiveParseData]:
        return self._schedule(
            lambda: pipeline.parse_archive(
                content, document_type, include_previews=include_previews
            )
        )

    def parse(
        self,
        pipeline: OcrPipeline,
        content: bytes,
        filename: str,
        kind: DocumentType | None,
    ) -> Future[ParsedDocument]:
        return self._enqueue(pipeline, content, filename, kind, None)

    def submit(
        self,
        user_id: int,
        pipeline: OcrPipeline,
        content: bytes,
        filename: str,
        kind: DocumentType | None = None,
    ) -> OcrJob:
        job = OcrJob(uuid4().hex, user_id)
        self._enqueue(pipeline, content, filename, kind, job)
        return job

    def get(self, job_id: str, user_id: int) -> OcrJob | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job if job and job.user_id == user_id else None

    def shutdown(self) -> None:
        self.executor.shutdown(wait=True, cancel_futures=True)
