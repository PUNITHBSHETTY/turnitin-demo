(() => {
  "use strict";

  const MAX_BYTES = 10 * 1024 * 1024; // 10 MB

  const heroCta = document.getElementById("hero-upload-cta");
  const workspaceSection = document.getElementById("workspace");
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("file-input");
  const browseBtn = document.getElementById("browse-btn");
  const uploadStatusPill = document.getElementById("upload-status-pill");

  const fileInfoBar = document.getElementById("file-info-bar");
  const fileNameText = document.getElementById("file-name-text");
  const fileMetaText = document.getElementById("file-meta-text");
  const removeFileBtn = document.getElementById("remove-file-btn");

  const progressWrap = document.getElementById("progress-bar-wrap");
  const progressLabel = document.getElementById("progress-label");
  const progressFill = document.getElementById("progress-fill");

  const errorAlert = document.getElementById("error-alert");
  const errorMessage = document.getElementById("error-message");

  const controlsSection = document.getElementById("controls-section");
  const percentageDisplay = document.getElementById("percentage-display");
  const percentageSlider = document.getElementById("percentage-slider");
  const percentageNumber = document.getElementById("percentage-number");
  const decBtn = document.getElementById("dec-btn");
  const incBtn = document.getElementById("inc-btn");
  const generateBtn = document.getElementById("generate-btn");

  const resultSection = document.getElementById("result-section");
  const resultSummary = document.getElementById("result-summary");
  const downloadLink = document.getElementById("download-link");
  const resetBtn = document.getElementById("reset-btn");

  let currentFile = null;
  let currentBlobUrl = null;
  let isBusy = false;

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function showError(message) {
    errorMessage.textContent = message;
    errorAlert.classList.remove("hidden");
    uploadStatusPill.textContent = "Action needed";
    uploadStatusPill.classList.remove("is-verified");
    uploadStatusPill.classList.add("is-error");
  }

  function clearError() {
    errorMessage.textContent = "";
    errorAlert.classList.add("hidden");
  }

  function setProgress(visible, label = "Processing…", percent = 45) {
    if (!visible) {
      progressWrap.classList.add("hidden");
      progressFill.style.width = "0%";
      return;
    }
    progressLabel.textContent = label;
    progressFill.style.width = `${percent}%`;
    progressWrap.classList.remove("hidden");
  }

  function revokeDownloadUrl() {
    if (currentBlobUrl) {
      URL.revokeObjectURL(currentBlobUrl);
      currentBlobUrl = null;
    }
  }

  function resetWorkspace() {
    currentFile = null;
    fileInput.value = "";
    revokeDownloadUrl();
    clearError();
    setProgress(false);

    dropzone.classList.remove("hidden");
    fileInfoBar.classList.add("hidden");
    controlsSection.classList.add("hidden");
    resultSection.classList.add("hidden");

    uploadStatusPill.textContent = "Ready";
    uploadStatusPill.classList.remove("is-verified", "is-error");
  }

  function clampPercentage(raw) {
    const num = Number.parseInt(raw, 10);
    if (Number.isNaN(num)) return 0;
    return Math.min(19, Math.max(0, num));
  }

  function updatePercentageUI(val) {
    const clamped = clampPercentage(val);
    percentageDisplay.textContent = String(clamped);
    percentageSlider.value = String(clamped);
    percentageNumber.value = String(clamped);
    // Clear stale generated result if user changes percentage after generating
    if (!resultSection.classList.contains("hidden")) {
      resultSection.classList.add("hidden");
      revokeDownloadUrl();
    }
  }

  function extractDownloadFilename(response, fallbackName) {
    const disposition = response.headers.get("Content-Disposition") || "";
    const utfMatch = disposition.match(/filename\*=UTF-8''([^;]+)/i);
    if (utfMatch && utfMatch[1]) {
      try {
        return decodeURIComponent(utfMatch[1]);
      } catch {
        // Fallback below
      }
    }
    const asciiMatch = disposition.match(/filename="?([^"]+)"?/i);
    if (asciiMatch && asciiMatch[1]) {
      return asciiMatch[1];
    }
    return fallbackName;
  }

  async function inspectSelectedFile(file) {
    if (isBusy) return;

    clearError();
    resultSection.classList.add("hidden");
    controlsSection.classList.add("hidden");
    revokeDownloadUrl();

    if (!file) return;

    const isPdfName = file.name.toLowerCase().endsWith(".pdf");
    const isPdfMime = !file.type || file.type === "application/pdf";
    if (!isPdfName && !isPdfMime) {
      showError("Unsupported file type. Please upload a PDF document (.pdf).");
      return;
    }

    if (file.size === 0) {
      showError("The selected file is empty.");
      return;
    }

    if (file.size > MAX_BYTES) {
      showError("File exceeds the 10 MB maximum size limit.");
      return;
    }

    currentFile = file;
    fileNameText.textContent = file.name;
    fileMetaText.textContent = `${formatBytes(file.size)} · Inspecting report…`;
    fileInfoBar.classList.remove("hidden");
    dropzone.classList.add("hidden");

    isBusy = true;
    uploadStatusPill.textContent = "Inspecting";
    uploadStatusPill.classList.remove("is-verified", "is-error");
    setProgress(true, "Validating PDF and locating AI percentage indicator…", 55);

    try {
      const formData = new FormData();
      formData.append("file", file);

      const response = await fetch("/api/inspect", {
        method: "POST",
        body: formData,
      });

      const data = await response.json().catch(() => ({}));

      if (!response.ok || !data.valid) {
        throw new Error(
          data.error || "Could not identify a valid Turnitin asterisk indicator in this PDF."
        );
      }

      setProgress(true, "Report verified", 100);
      setTimeout(() => setProgress(false), 200);

      const pageWord = data.page_count === 1 ? "page" : "pages";
      fileMetaText.textContent = `${formatBytes(file.size)} · ${data.page_count} ${pageWord} · Detected "${data.detected_indicator}" on page ${data.detected_page}`;

      uploadStatusPill.textContent = "Report verified";
      uploadStatusPill.classList.remove("is-error");
      uploadStatusPill.classList.add("is-verified");

      controlsSection.classList.remove("hidden");
    } catch (err) {
      setProgress(false);
      currentFile = null;
      dropzone.classList.remove("hidden");
      fileInfoBar.classList.add("hidden");
      showError(err.message || "Unable to read the uploaded PDF.");
    } finally {
      isBusy = false;
    }
  }

  async function generateDemoPdf() {
    if (!currentFile || isBusy) return;

    clearError();
    const pct = clampPercentage(percentageSlider.value);

    isBusy = true;
    generateBtn.disabled = true;
    generateBtn.textContent = "Generating PDF…";
    setProgress(true, `Applying simulated ${pct}% indicator and simulation label…`, 68);

    try {
      const formData = new FormData();
      formData.append("file", currentFile);
      formData.append("percentage", String(pct));

      const response = await fetch("/api/generate", {
        method: "POST",
        body: formData,
      });

      if (!response.ok) {
        const errPayload = await response.json().catch(() => ({}));
        throw new Error(errPayload.error || "Failed to generate demonstration PDF.");
      }

      const blob = await response.blob();
      revokeDownloadUrl();
      currentBlobUrl = URL.createObjectURL(blob);

      const base = currentFile.name.replace(/\.pdf$/i, "");
      const fallbackName = `${base}_simulated_${pct}pct_demo.pdf`;
      const downloadName = extractDownloadFilename(response, fallbackName);

      downloadLink.href = currentBlobUrl;
      downloadLink.setAttribute("download", downloadName);
      resultSummary.textContent = `Simulated percentage (${pct}%) inserted with preserved document layout and an embedded "SIMULATED RESULT — NOT AN AUTHENTIC TURNITIN SCORE" label.`;

      setProgress(true, "Complete", 100);
      setTimeout(() => setProgress(false), 200);

      resultSection.classList.remove("hidden");
      resultSection.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) {
      setProgress(false);
      showError(err.message || "An error occurred while generating the PDF.");
    } finally {
      isBusy = false;
      generateBtn.disabled = false;
      generateBtn.textContent = "Generate Demonstration PDF";
    }
  }

  // Event listeners
  heroCta.addEventListener("click", () => {
    workspaceSection.scrollIntoView({ behavior: "smooth", block: "start" });
    if (!currentFile) {
      setTimeout(() => fileInput.click(), 220);
    }
  });

  browseBtn.addEventListener("click", (event) => {
    event.stopPropagation();
    fileInput.click();
  });

  dropzone.addEventListener("click", () => {
    fileInput.click();
  });

  dropzone.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      fileInput.click();
    }
  });

  dropzone.addEventListener("dragover", (event) => {
    event.preventDefault();
    dropzone.classList.add("is-dragover");
  });

  dropzone.addEventListener("dragleave", () => {
    dropzone.classList.remove("is-dragover");
  });

  dropzone.addEventListener("drop", (event) => {
    event.preventDefault();
    dropzone.classList.remove("is-dragover");
    const files = event.dataTransfer && event.dataTransfer.files;
    if (files && files.length > 0) {
      inspectSelectedFile(files[0]);
    }
  });

  fileInput.addEventListener("change", () => {
    if (fileInput.files && fileInput.files.length > 0) {
      inspectSelectedFile(fileInput.files[0]);
    }
  });

  removeFileBtn.addEventListener("click", () => {
    resetWorkspace();
  });

  resetBtn.addEventListener("click", () => {
    resetWorkspace();
    workspaceSection.scrollIntoView({ behavior: "smooth", block: "start" });
  });

  percentageSlider.addEventListener("input", (event) => {
    updatePercentageUI(event.target.value);
  });

  percentageNumber.addEventListener("input", (event) => {
    if (event.target.value === "") return;
    updatePercentageUI(event.target.value);
  });

  percentageNumber.addEventListener("blur", (event) => {
    updatePercentageUI(event.target.value);
  });

  decBtn.addEventListener("click", () => {
    updatePercentageUI(clampPercentage(percentageSlider.value) - 1);
  });

  incBtn.addEventListener("click", () => {
    updatePercentageUI(clampPercentage(percentageSlider.value) + 1);
  });

  generateBtn.addEventListener("click", generateDemoPdf);

  window.addEventListener("beforeunload", revokeDownloadUrl);
})();
