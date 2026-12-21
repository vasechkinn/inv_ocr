const MAX_ARCHIVE_SIZE = 50 * 1024 * 1024;

function isZipFile(file) {
  return file.name.toLowerCase().endsWith(".zip")
    || file.type === "application/zip"
    || file.type === "application/x-zip-compressed";
}

function expandArchive(placeholder, manifest) {
  const index = uploadQueue.indexOf(placeholder);
  if (!manifest.filenames?.length) throw new Error("В архиве нет документов.");

  const archiveName = manifest.archive_name || placeholder.file.name;
  const skipped = manifest.skipped.length;
  const expanded = manifest.filenames.map((name) => ({
    documentType: placeholder.documentType,
    documentLabel: placeholder.documentLabel,
    displayName: `${archiveName} / ${name}`,
    skippedNotice: skipped ? `Пропущено файлов: ${skipped}` : "",
    status: "pending",
    fromArchive: true,
  }));

  uploadQueue.splice(index, 1, ...expanded);
  if (queueIndex > index) queueIndex += expanded.length - 1;
  refreshQueueItem(expanded[0]);
  return expanded;
}

async function* readArchiveEvents(response) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        if (line.trim()) yield JSON.parse(line);
      }
      if (done) break;
    }
    if (buffer.trim()) yield JSON.parse(buffer);
  } finally {
    reader.releaseLock();
  }
}

async function streamArchive(placeholder, signal) {
  const response = await requestOcr(placeholder, signal, "/api/v1/ocr/parse-archive/stream");
  let entries;
  try {
    for await (const event of readArchiveEvents(response)) {
      if (signal.aborted) return;
      if (event.type === "manifest" && !entries) {
        entries = expandArchive(placeholder, event);
        continue;
      }

      const target = entries?.[event.index];
      if (event.type !== "item" || target?.status !== "pending") {
        throw new Error("Некорректный ответ при обработке архива.");
      }
      target.previewUrl = event.preview_url;
      if (event.success && event.result) {
        setDocumentResult(target, event.result, event.result.document_type);
      } else {
        target.status = "error";
        target.error = event.error || "Не удалось распознать документ.";
      }
      refreshQueueItem(target);
    }
    if (!entries || entries.some((entry) => entry.status === "pending")) {
      throw new Error("Обработка архива прервана.");
    }
  } catch (error) {
    if (signal.aborted) return;
    if (!entries) throw error;
    for (const entry of entries) {
      if (entry.status !== "pending") continue;
      entry.status = "error";
      entry.error = "Обработка архива прервана.";
      refreshQueueItem(entry);
    }
  }
}
