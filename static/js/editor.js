(() => {
    const AUTOSAVE_DELAY_MS = 800;

    const editorShell = document.getElementById("editor-shell");
    const editorContainer = document.getElementById("quill-editor");
    const statusBadge = document.getElementById("save-status");
    const saveButton = document.getElementById("save-button");
    const initialContentScript = document.getElementById("document-initial-content");
    const isReadOnly = editorShell && editorShell.dataset.readOnly === "true";

    if (!editorShell || !editorContainer || typeof Quill === "undefined") {
        return;
    }

    const saveUrl = editorShell.dataset.saveUrl;

    const toolbarOptions = [
        [{ header: [1, 2, 3, false] }, { size: ["small", false, "large", "huge"] }],
        ["bold", "italic", "underline"],
        [{ list: "ordered" }, { list: "bullet" }, { align: [] }],
        ["blockquote", "link"],
        ["clean"],
    ];

    const quill = new Quill(editorContainer, {
        theme: "snow",
        placeholder: "Start writing your document...",
        readOnly: isReadOnly,
        modules: {
            toolbar: isReadOnly ? false : toolbarOptions,
        },
    });
    window.collabDocsQuill = quill;

    // Restore saved Quill Delta JSON via Quill's Delta API (never raw HTML).
    if (initialContentScript) {
        try {
            const initialData = JSON.parse(initialContentScript.textContent || "{}");
            if (initialData && typeof initialData === "object" && Array.isArray(initialData.ops)) {
                quill.setContents(initialData, "silent");
            }
        } catch (err) {
            console.error("Failed to parse initial document content:", err);
        }
    }

    if (isReadOnly) {
        return;
    }

    function getCsrfToken() {
        const tokenInput = editorShell.querySelector("input[name='csrfmiddlewaretoken']");
        if (tokenInput && tokenInput.value) {
            return tokenInput.value;
        }
        const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : "";
    }

    function setStatus(label, variant) {
        if (!statusBadge) {
            return;
        }
        statusBadge.textContent = label;
        statusBadge.className = "inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium";
        if (variant === "saving") {
            statusBadge.classList.add("bg-amber-100", "text-amber-800");
        } else if (variant === "saved") {
            statusBadge.classList.add("bg-emerald-100", "text-emerald-800");
        } else if (variant === "error") {
            statusBadge.classList.add("bg-red-100", "text-red-800");
        } else {
            statusBadge.classList.add("bg-slate-100", "text-slate-700");
        }
    }

    let currentRevision = 0;
    let savedRevision = 0;
    let debounceTimer = null;
    let isSaving = false;
    let saveQueued = false;

    async function flushSave() {
        if (!saveUrl) {
            return;
        }
        if (isSaving) {
            saveQueued = true;
            return;
        }

        isSaving = true;
        saveQueued = false;
        const requestRevision = currentRevision;
        const deltaPayload = quill.getContents();

        setStatus("Saving...", "saving");
        if (saveButton) {
            saveButton.disabled = true;
        }

        try {
            const response = await fetch(saveUrl, {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": getCsrfToken(),
                },
                body: JSON.stringify({ content: deltaPayload }),
            });

            if (!response.ok || response.redirected) {
                throw new Error(`Save request failed with status ${response.status}`);
            }

            const result = await response.json();
            if (!result || result.status !== "saved") {
                throw new Error("Unexpected save response");
            }

            savedRevision = Math.max(savedRevision, requestRevision);
            // Only show "Saved" if no newer user edits arrived while the request was in flight.
            if (currentRevision === savedRevision && !saveQueued) {
                setStatus("Saved", "saved");
            }
        } catch (err) {
            console.error("Document autosave error:", err);
            setStatus("Save failed", "error");
        } finally {
            isSaving = false;
            if (saveButton) {
                saveButton.disabled = false;
            }
            if (saveQueued) {
                // Flush the latest snapshot sequentially so older saves never overwrite newer edits.
                saveQueued = false;
                flushSave();
            }
        }
    }

    function scheduleAutosave() {
        if (debounceTimer !== null) {
            window.clearTimeout(debounceTimer);
        }
        debounceTimer = window.setTimeout(() => {
            debounceTimer = null;
            flushSave();
        }, AUTOSAVE_DELAY_MS);
    }

    quill.on("text-change", (_delta, _oldDelta, source) => {
        if (source !== "user") {
            return;
        }
        currentRevision += 1;
        if (!isSaving) {
            setStatus("Unsaved changes", "idle");
        }
        scheduleAutosave();
    });

    if (saveButton) {
        saveButton.addEventListener("click", () => {
            if (debounceTimer !== null) {
                window.clearTimeout(debounceTimer);
                debounceTimer = null;
            }
            flushSave();
        });
    }

    document.addEventListener("keydown", (event) => {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
            event.preventDefault();
            if (debounceTimer !== null) {
                window.clearTimeout(debounceTimer);
                debounceTimer = null;
            }
            flushSave();
        }
    });

    window.addEventListener("beforeunload", (event) => {
        if (isSaving || debounceTimer !== null || currentRevision > savedRevision) {
            event.preventDefault();
            event.returnValue = "";
        }
    });
})();
