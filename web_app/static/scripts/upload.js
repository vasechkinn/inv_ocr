let queueController = null;

const fileInput = document.getElementById("file_input");
const uploadBtn = document.getElementById("button_upload");
const uploadType = document.getElementById("upload_document_type");
const fileNameSpan = document.getElementById("file_name");
const previewImg = document.getElementById("preview_image");
const pdfPreview = document.getElementById("pdf_preview");
const previewPlaceholder = document.getElementById("preview_placeholder");
const documentForm = document.getElementById("container_form");
const uploadError = document.getElementById("upload_error");
const queueProgress = document.getElementById("queue_progress");
const carouselControls = document.getElementById("carousel_controls");
const prevBtn = document.getElementById("prev_btn");
const nextBtn = document.getElementById("next_btn");
const skipBtn = document.getElementById("skip_btn");
const previewTools = document.getElementById("preview_tools");
const zoomOutBtn = document.getElementById("zoomOutBtn");
const zoomResetBtn = document.getElementById("zoomResetBtn");
const zoomInBtn = document.getElementById("zoomInBtn");
const rotateBtn = document.getElementById("rotateBtn");

let previewZoom = 1;
let previewRotation = 0;

function updateZoomControls() {
  if (zoomResetBtn) {
    zoomResetBtn.textContent = `${Math.round(previewZoom * 100)}%`;
  }
  if (zoomOutBtn) zoomOutBtn.disabled = previewZoom <= 0.5;
  if (zoomInBtn) zoomInBtn.disabled = previewZoom >= 3;
}

function applyPreviewTransform() {
  if (previewImg) {
    previewImg.style.transform = `scale(${previewZoom}) rotate(${previewRotation}deg)`;
  }
  updateZoomControls();
}

const ALLOWED_FORMATS = [
  "image/png",
  "image/jpeg",
  "image/jpg",
  "image/bmp",
  "image/tiff",
  "image/webp",
  "application/pdf",
];
const ALLOWED_EXTS = [
  ".png",
  ".jpg",
  ".jpeg",
  ".bmp",
  ".tiff",
  ".tif",
  ".webp",
  ".pdf",
];
const MAX_FILE_SIZE = 10 * 1024 * 1024;

function validateFile(file) {
  const archive = isZipFile(file);
  const limit = archive ? MAX_ARCHIVE_SIZE : MAX_FILE_SIZE;
  const lowerName = (file.name || "").toLowerCase();
  const hasValidExt = ALLOWED_EXTS.some((ext) => lowerName.endsWith(ext));
  if (!archive && !ALLOWED_FORMATS.includes(file.type) && !(file.type === "" && hasValidExt)) {
    return {
      valid: false,
      message: "Неподдерживаемый формат",
      detail: `Формат "${file.type || lowerName}" не поддерживается. Используйте PNG, JPG, BMP, TIFF, WEBP, PDF или ZIP.`,
    };
  }
  if (file.size > limit) {
    const sizeMB = (file.size / (1024 * 1024)).toFixed(1);
    return {
      valid: false,
      message: "Файл слишком большой",
      detail: `Размер: ${sizeMB} МБ, максимум: ${limit / (1024 * 1024)} МБ`,
    };
  }
  return { valid: true };
}

function showPreview(target) {
  if (currentPreviewUrl) {
    URL.revokeObjectURL(currentPreviewUrl);
    currentPreviewUrl = null;
  }

  if (previewImg) {
    previewImg.removeAttribute("src");
    previewImg.style.display = "none";
    previewImg.style.transform = "";
  }
  if (previewTools) {
    previewTools.hidden = true;
    previewTools.classList.remove("d-flex");
  }
  previewZoom = 1;
  previewRotation = 0;
  updateZoomControls();
  if (pdfPreview) {
    pdfPreview.style.display = "none";
    pdfPreview.removeAttribute("src");
  }
  if (previewPlaceholder) previewPlaceholder.style.display = "none";
  if (!target) return;

  const file = target.file || (target instanceof File ? target : null);
  const direct = file && !isZipFile(file);
  const jpeg = target.previewUrl?.startsWith("data:image/jpeg;base64,") && target.previewUrl;
  if (jpeg || (direct && file.type.startsWith("image/"))) {
    if (!jpeg) currentPreviewUrl = URL.createObjectURL(file);
    if (previewImg) {
      previewImg.src = jpeg || currentPreviewUrl;
      previewImg.style.display = "block";
    }
    if (previewTools) {
      previewTools.hidden = false;
      previewTools.classList.add("d-flex");
    }
  } else if (direct && file.type === "application/pdf") {
    currentPreviewUrl = URL.createObjectURL(file);
    if (pdfPreview) {
      pdfPreview.src = currentPreviewUrl;
      pdfPreview.style.display = "block";
    }
  } else {
    if (previewPlaceholder) {
      previewPlaceholder.textContent = target.displayName || file?.name || "";
      previewPlaceholder.style.display = "block";
    }
  }
}

if (fileInput && fileNameSpan) {
  fileInput.addEventListener("change", function () {
    if (this.files && this.files.length > 1) {
      fileNameSpan.textContent = `Выбрано файлов: ${this.files.length}`;
    } else if (this.files && this.files.length === 1) {
      fileNameSpan.textContent = this.files[0].name;
    } else {
      fileNameSpan.textContent = "Файл не выбран";
    }
  });
}

function renderQueueStatus() {
  const item = uploadQueue[queueIndex];
  const hasPrevious = queueIndex > 0;
  const hasNext = queueIndex + 1 < uploadQueue.length;
  carouselControls?.classList.toggle("active", uploadQueue.length > 1);
  prevBtn?.classList.toggle("carousel-btn-hidden", !hasPrevious);
  nextBtn?.classList.toggle("carousel-btn-hidden", !hasNext);
  skipBtn?.classList.toggle("carousel-btn-hidden", !hasNext);

  const position = uploadQueue.length > 1
    ? `Документ ${queueIndex + 1} из ${uploadQueue.length}`
    : "";
  const done = uploadQueue.filter((entry) => entry.status === "done").length;
  const failed = uploadQueue.filter((entry) => entry.status === "error").length;
  const progress = uploadQueue.length > 1 ? `Распознано ${done} из ${uploadQueue.length}` : "";
  let waiting = "";
  if (item?.status === "pending") waiting = "Ожидает результата распознавания…";
  if (item?.status === "processing") {
    waiting = isZipFile(item.file) ? "Распаковка архива…" : "Распознавание…";
  }
  if (queueProgress) {
    queueProgress.textContent = [
      item?.documentLabel, position, item?.displayName, item?.skippedNotice,
      progress, failed ? `Ошибок: ${failed}` : "", waiting,
    ].filter(Boolean).join(" · ");
  }
}

function renderQueueItem() {
  const item = uploadQueue[queueIndex];
  renderQueueStatus();
  if (editorContainer) editorContainer.style.display = item ? "block" : "none";
  if (documentForm) documentForm.style.display = item?.fields ? "" : "none";
  if (item?.fields) fillForm(item.fields);

  if (uploadError) {
    uploadError.textContent = item?.error || "";
    uploadError.hidden = !item?.error;
  }
}

function moveInQueue(offset) {
  const nextIndex = queueIndex + offset;
  if (nextIndex < 0 || nextIndex >= uploadQueue.length) return;

  const item = uploadQueue[queueIndex];
  if (item.fields) item.fields = collectFormReqs();

  queueIndex = nextIndex;
  showPreview(uploadQueue[queueIndex]);
  renderQueueItem();
}

function clearUploadQueue() {
  queueController?.abort();
  queueController = null;
  uploadQueue = [];
  queueIndex = 0;
  showPreview(null);
  fillForm({});
  renderQueueItem();
}

async function requestOcr({ file, documentType }, signal, url) {
  const validation = validateFile(file);
  if (!validation.valid) {
    throw new Error(`${validation.message}. ${validation.detail}`);
  }

  const token = getAuthToken();
  if (!token) {
    throw new Error("Для распознавания необходимо войти в аккаунт.");
  }

  const formData = new FormData();
  formData.append("file", file);
  formData.append("document_type", documentType);
  if (isZipFile(file)) formData.append("include_previews", "true");
  const response = await fetch(url, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: formData,
    signal,
  });
  if (!response.ok) {
    if (response.status === 401) {
      clearAuthToken();
      updateAuthUI();
      throw new Error("Сессия истекла. Войдите снова.");
    }
    const error = await response.json().catch(() => null);
    throw new Error(formatAuthError(error, "Не удалось распознать документ."));
  }

  return response;
}

function parseSingleDocument(data) {
  const { payment_details: details, full_text: result, document_type: detectedType } = data;
  return {
    detectedType,
    fields: {
      date: details.date,
      summa: details.total_sum,
      nds_percent: details.nds_percent,
      nds_sum: details.nds_sum,
      provider_name: details.provider_name,
      provider_inn: details.provider_inn,
      provider_account: details.provider_account,
      buyer_name: details.buyer_name,
      buyer_inn: details.buyer_inn,
      buyer_fio: result?.buyer_fio,
    },
  };
}

const DOC_TYPE_LABELS = {
  invoice: "Счёт",
  tax_invoice: "Счёт-фактура",
  upd: "УПД",
};

function pickNextPendingItem() {
  for (let offset = 0; offset < uploadQueue.length; offset++) {
    const item = uploadQueue[(queueIndex + offset) % uploadQueue.length];
    if (item.status === "pending" && !item.fromArchive) return item;
  }
  return null;
}

function setDocumentResult(item, fields, detectedType) {
  item.status = "done";
  item.fields = fields;
  if (item.documentType === "auto" && detectedType) {
    item.documentType = detectedType;
    item.documentLabel = DOC_TYPE_LABELS[detectedType] || item.documentLabel;
  }
}

function refreshQueueItem(item) {
  if (uploadQueue[queueIndex] !== item) {
    renderQueueStatus();
    return;
  }
  if (item.fromArchive) showPreview(item);
  renderQueueItem();
}

async function processUploadQueue(signal) {
  while (!signal.aborted) {
    const item = pickNextPendingItem();
    if (!item) return;
    item.status = "processing";
    renderQueueStatus();
    try {
      if (isZipFile(item.file)) {
        await streamArchive(item, signal);
        continue;
      }
      const response = await requestOcr(item, signal, "/upload/");
      const data = await response.json();
      if (signal.aborted) return;
      const parsed = parseSingleDocument(data);
      setDocumentResult(item, parsed.fields, parsed.detectedType);
    } catch (error) {
      if (signal.aborted) return;
      item.status = "error";
      item.error = error.message || "Не удалось распознать документ.";
    }
    refreshQueueItem(item);
  }
}

prevBtn?.addEventListener("click", () => moveInQueue(-1));
nextBtn?.addEventListener("click", () => moveInQueue(1));
skipBtn?.addEventListener("click", () => moveInQueue(1));
zoomOutBtn?.addEventListener("click", () => {
  previewZoom = Math.max(0.5, Number((previewZoom - 0.25).toFixed(2)));
  applyPreviewTransform();
});
zoomInBtn?.addEventListener("click", () => {
  previewZoom = Math.min(3, Number((previewZoom + 0.25).toFixed(2)));
  applyPreviewTransform();
});
zoomResetBtn?.addEventListener("click", () => {
  previewZoom = 1;
  previewRotation = 0;
  applyPreviewTransform();
});
rotateBtn?.addEventListener("click", () => {
  previewRotation = (previewRotation + 90) % 360;
  applyPreviewTransform();
});

if (uploadBtn && fileInput && uploadType) {
  uploadBtn.addEventListener("click", () => {
    if (!uploadType.reportValidity()) return;

    if (!getAuthToken()) {
      alert("Для распознавания необходимо войти в аккаунт");
      showLoginForm();
      openAuthModal();
      return;
    }

    if (!fileInput.files.length) {
      alert("Для обработки необходимо загрузить изображение, PDF или ZIP-архив");
      return;
    }

    queueController?.abort();
    queueController = new AbortController();
    const documentType = uploadType.value;
    const documentLabel = uploadType.selectedOptions[0].label;
    uploadQueue = Array.from(fileInput.files, (file) => ({
      file, documentType, documentLabel, displayName: file.name, status: "pending",
    }));
    queueIndex = 0;
    showPreview(uploadQueue[0].file);
    renderQueueItem();
    editorContainer?.scrollIntoView({ behavior: "smooth" });
    void processUploadQueue(queueController.signal);
  });
}
