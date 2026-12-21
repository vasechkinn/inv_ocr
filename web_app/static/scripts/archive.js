const MAX_ARCHIVE_SIZE = 50 * 1024 * 1024;

function isZipFile(file) {
  return file.name.toLowerCase().endsWith(".zip")
    || file.type === "application/zip"
    || file.type === "application/x-zip-compressed";
}

function expandArchive(placeholder, data) {
  const index = uploadQueue.indexOf(placeholder);
  if (index < 0) return;
  if (!data.items?.length) throw new Error("В архиве нет документов.");

  const archiveName = data.archive_name || placeholder.file.name;
  const skippedNotice = data.skipped.length ? `Пропущено файлов: ${data.skipped.length}` : "";
  const expanded = data.items.map((item) => {
    const result = item.success ? item.result : null;
    const documentType = placeholder.documentType === "auto" && result
      ? result.document_type
      : placeholder.documentType;
    return {
      documentType,
      documentLabel: DOC_TYPE_LABELS[documentType] || placeholder.documentLabel,
      fields: result,
      rawText: result?.raw_text || "",
      previewUrl: item.preview_url,
      displayName: `${archiveName} / ${item.filename}`,
      error: result ? "" : item.error || "Не удалось распознать документ.",
      skippedNotice,
    };
  });

  uploadQueue.splice(index, 1, ...expanded);
  if (queueIndex > index) queueIndex += expanded.length - 1;
  if (queueIndex === index) {
    showPreview(expanded[0]);
    renderQueueItem();
  } else {
    // Не сбрасываем правки и масштаб, если открыт другой документ.
    renderQueueStatus();
  }
}
