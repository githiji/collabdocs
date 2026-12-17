document.addEventListener("click", (event) => {
    const closeBtn = event.target.closest("[data-dismiss-alert]");
    if (closeBtn) {
        const alert = closeBtn.closest("[data-alert]");
        if (alert) {
            alert.remove();
        }
    }
});

document.addEventListener("submit", (event) => {
    const form = event.target.closest("form[data-confirm]");
    if (form) {
        const message = form.getAttribute("data-confirm");
        if (message && !window.confirm(message)) {
            event.preventDefault();
        }
    }
});
