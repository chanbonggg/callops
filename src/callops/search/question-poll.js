const panel = document.getElementById('question-result-panel');

async function refreshStatus() {
    try {
        const response = await fetch(window.location.href, { cache: 'no-store' });
        if (response.redirected || [401, 403, 404].includes(response.status)) return;
        if (response.ok) {
            const page = new DOMParser().parseFromString(await response.text(), 'text/html');
            const next = page.getElementById(panel.id);
            if (!next) return;
            if (next.dataset.questionState !== panel.dataset.questionState) {
                panel.replaceChildren(...next.childNodes);
                panel.dataset.questionState = next.dataset.questionState;
            }
            if (!next.hasAttribute('data-question-pending')) {
                panel.removeAttribute('data-question-pending');
                return;
            }
        }
    } catch {
        // Keep the current status visible during a temporary connection failure.
    }
    window.setTimeout(refreshStatus, 3000);
}

window.setTimeout(refreshStatus, 3000);
