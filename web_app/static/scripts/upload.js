let queueController = null;

const fileInput = document.getElementById("file_input");
const uploadBtn = document.getElementById("button_upload");
const uploadType = document.getElementById("upload_document_type");
const uploadTypeNotice = document.getElementById("upload_type_notice");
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

const ALLOWED_FORMATS = [
  "image/png",
  "image/jpeg",
  "image/jpg",
  "image/bmp",
  "image/tiff",
  "image/webp",
  "application/pdf",
];
const MAX_FILE_SIZE = 10 * 1024 * 1024;

function validateFile(file) {
  if (!ALLOWED_FORMATS.includes(file.type)) {
    return {
      valid: false,
      message: "Неподдерживаемый формат",
      detail: `Формат "${file.type}" не поддерживается. Используйте PNG, JPG, BMP, TIFF, WEBP или PDF.`,
    };
  }
  if (file.size > MAX_FILE_SIZE) {
    const sizeMB = (file.size / (1024 * 1024)).toFixed(1);
    return {
      valid: false,
      message: "Файл слишком большой",
      detail: `Размер: ${sizeMB} МБ, максимум: 10 МБ`,
    };
  }
  return { valid: true };
}

function showPreview(file) {
  if (currentPreviewUrl) {
    URL.revokeObjectURL(currentPreviewUrl);
    currentPreviewUrl = null;
  }

  if (previewImg) previewImg.style.display = "none";
  if (pdfPreview) pdfPreview.style.display = "none";
  if (previewPlaceholder) previewPlaceholder.style.display = "none";
  if (!file) return;

  if (file.type.startsWith("image/")) {
    currentPreviewUrl = URL.createObjectURL(file);
    if (previewImg) {
      previewImg.src = currentPreviewUrl;
      previewImg.style.display = "block";
    }
  } else if (file.type === "application/pdf") {
    currentPreviewUrl = URL.createObjectURL(file);
    if (pdfPreview) {
      pdfPreview.src = currentPreviewUrl;
      pdfPreview.style.display = "block";
    }
  } else {
    if (previewPlaceholder) {
      previewPlaceholder.textContent = file.name;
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

function renderQueueItem() {
  const item = uploadQueue[queueIndex];
  const hasPrevious = queueIndex > 0;
  const hasNext = queueIndex + 1 < uploadQueue.length;
  carouselControls?.classList.toggle("active", uploadQueue.length > 1);
  prevBtn?.classList.toggle("carousel-btn-hidden", !hasPrevious);
  nextBtn?.classList.toggle("carousel-btn-hidden", !hasNext);
  skipBtn?.classList.toggle("carousel-btn-hidden", !hasNext);

  if (editorContainer) editorContainer.style.display = item ? "block" : "none";
  if (documentForm) documentForm.style.display = item?.fields ? "" : "none";
  if (item?.fields) fillForm(item.fields);

  const position = uploadQueue.length > 1
    ? `Документ ${queueIndex + 1} из ${uploadQueue.length}`
    : "";
  const waiting = item && !item.fields && !item.error
    ? "Ожидает результата распознавания…"
    : "";
  if (queueProgress) {
    queueProgress.textContent = [item?.documentLabel, position, waiting].filter(Boolean).join(" · ");
  }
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
  showPreview(uploadQueue[queueIndex].file);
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

async function recognizeDocument({ file, documentType }, signal) {
  const validation = validateFile(file);
  if (!validation.valid) {
    throw new Error(`${validation.message}. ${validation.detail}`);
  }

  const formData = new FormData();
  formData.append("file", file);
  formData.append("document_type", documentType);
  const response = await fetch("/upload/", { method: "POST", body: formData, signal });
  if (!response.ok) {
    if (response.status < 500 || response.status === 501) {
      const error = await response.json().catch(() => null);
      if (typeof error?.detail === "string") throw new Error(error.detail);
    }
    throw new Error("Не удалось распознать документ.");
  }

  const { payment_details: details, full_text: result } = await response.json();
  return {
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
  };
}

async function processUploadQueue(items, signal) {
  for (const item of items) {
    try {
      item.fields = await recognizeDocument(item, signal);
    } catch (error) {
      item.error = error.message || "Не удалось распознать документ.";
    }
    if (signal.aborted) return;

    if (uploadQueue[queueIndex] === item) renderQueueItem();
  }
}

prevBtn?.addEventListener("click", () => moveInQueue(-1));
nextBtn?.addEventListener("click", () => moveInQueue(1));
skipBtn?.addEventListener("click", () => moveInQueue(1));

if (uploadBtn && fileInput && uploadType) {
  function updateUploadAvailability() {
    const unavailable = uploadType.value === "tax_invoice";
    uploadBtn.disabled = unavailable;
    uploadTypeNotice.hidden = !unavailable;
  }

  uploadType.addEventListener("change", updateUploadAvailability);
  updateUploadAvailability();

  uploadBtn.addEventListener("click", () => {
    if (!uploadType.reportValidity() || uploadType.value === "tax_invoice") return;

    if (!fileInput.files.length) {
      alert("Для обработки необходимо загрузить изображение или PDF");
      return;
    }

    queueController?.abort();
    queueController = new AbortController();
    const documentType = uploadType.value;
    const documentLabel = uploadType.selectedOptions[0].label;
    uploadQueue = Array.from(fileInput.files, (file) => ({ file, documentType, documentLabel }));
    queueIndex = 0;
    showPreview(uploadQueue[0].file);
    renderQueueItem();
    editorContainer?.scrollIntoView({ behavior: "smooth" });
    void processUploadQueue(uploadQueue, queueController.signal);
  });
}
