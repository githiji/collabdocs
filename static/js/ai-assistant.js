(() => {
    const panel = document.getElementById("ai-assistant");
    if (!panel) {
        return;
    }

    const loading = document.getElementById("ai-loading");
    const resultPanel = document.getElementById("ai-result-panel");
    const responseElement = document.getElementById("ai-response");
    const errorElement = document.getElementById("ai-error");
    const insertButton = document.getElementById("ai-insert-suggestion");
    const csrfInput = document.querySelector("#ai-csrf-form input[name='csrfmiddlewaretoken']");
    const buttons = panel.querySelectorAll("button");
    let suggestion = "";
    let selectionAtRequest = null;

    function showResult(value, isSuggestion) {
        suggestion = isSuggestion ? value : "";
        responseElement.textContent = typeof value === "string"
            ? value
            : JSON.stringify(value, null, 2);
        resultPanel.classList.remove("hidden");
        errorElement.classList.add("hidden");
        if (insertButton) {
            insertButton.classList.toggle("hidden", !suggestion);
        }
    }

    async function sendRequest(url, payload, resultKey) {
        loading.classList.remove("hidden");
        resultPanel.classList.add("hidden");
        errorElement.classList.add("hidden");
        buttons.forEach((button) => { button.disabled = true; });

        try {
            const response = await fetch(url, {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrfInput ? csrfInput.value : "",
                },
                body: JSON.stringify(payload),
            });
            let body;
            try {
                body = await response.json();
            } catch (_error) {
                throw new Error("The assistant returned an unreadable response.");
            }
            if (!response.ok || !body.ok) {
                throw new Error(body.error || "The assistant request failed.");
            }
            const isSuggestion = resultKey === "suggestion";
            showResult(resultKey ? body.data[resultKey] : body.data, isSuggestion);
        } catch (error) {
            errorElement.textContent = error.message || "The assistant request failed.";
            errorElement.classList.remove("hidden");
        } finally {
            loading.classList.add("hidden");
            buttons.forEach((button) => { button.disabled = false; });
        }
    }

    panel.querySelectorAll("[data-ai-action]").forEach((button) => {
        button.addEventListener("click", () => {
            const action = button.dataset.aiAction;
            const resultKey = action === "summarize" ? "summary" : "extraction";
            sendRequest(panel.dataset[`${action}Url`], {}, resultKey);
        });
    });

    document.getElementById("ai-question-form").addEventListener("submit", (event) => {
        event.preventDefault();
        sendRequest(panel.dataset.askUrl, {
            question: document.getElementById("ai-question").value,
        }, "answer");
    });

    document.getElementById("ai-calculation-form").addEventListener("submit", (event) => {
        event.preventDefault();
        sendRequest(panel.dataset.calculateUrl, {
            expression: document.getElementById("ai-expression").value,
        }, null);
    });

    const improveForm = document.getElementById("ai-improve-form");
    if (improveForm) {
        document.getElementById("ai-use-selection").addEventListener("click", () => {
            const quill = window.collabDocsQuill;
            const selection = quill && quill.getSelection();
            if (selection && selection.length > 0) {
                document.getElementById("ai-passage").value = quill.getText(
                    selection.index,
                    selection.length,
                );
            }
        });

        improveForm.addEventListener("submit", (event) => {
            event.preventDefault();
            const quill = window.collabDocsQuill;
            const selection = quill && quill.getSelection();
            const text = document.getElementById("ai-passage").value;
            selectionAtRequest = selection && selection.length > 0
                && quill.getText(selection.index, selection.length) === text
                ? {
                    index: selection.index,
                    length: selection.length,
                    text,
                    contents: JSON.stringify(quill.getContents()),
                }
                : null;
            sendRequest(panel.dataset.improveUrl, {
                text,
                style: document.getElementById("ai-writing-style").value,
            }, "suggestion");
        });
    }

    document.getElementById("ai-copy-response").addEventListener("click", async () => {
        try {
            await navigator.clipboard.writeText(responseElement.textContent);
        } catch (_error) {
            errorElement.textContent = "Could not copy the response. Select and copy it manually.";
            errorElement.classList.remove("hidden");
        }
    });

    if (insertButton) {
        insertButton.addEventListener("click", () => {
            const quill = window.collabDocsQuill;
            if (!quill || !suggestion) {
                return;
            }

            if (
                selectionAtRequest
                && JSON.stringify(quill.getContents()) === selectionAtRequest.contents
                && quill.getText(
                    selectionAtRequest.index,
                    selectionAtRequest.length,
                ) === selectionAtRequest.text
            ) {
                quill.deleteText(
                    selectionAtRequest.index,
                    selectionAtRequest.length,
                    "user",
                );
                quill.insertText(selectionAtRequest.index, suggestion, "user");
                quill.setSelection(
                    selectionAtRequest.index + suggestion.length,
                    0,
                    "silent",
                );
            } else {
                const selection = quill.getSelection();
                const index = selection ? selection.index : Math.max(0, quill.getLength() - 1);
                quill.insertText(index, suggestion, "user");
                quill.setSelection(index + suggestion.length, 0, "silent");
            }
            insertButton.classList.add("hidden");
        });
    }
})();
