const processingPanel = document.getElementById('processing');
const processingResults = document.getElementById('processing-results');
const processingUrl = new URL(processingPanel.dataset.processingUrl, window.location.origin);

async function refreshCallProcessing() {
    if (!document.hidden) {
        const error = processingPanel.querySelector('[data-processing-error]');
        try {
            processingUrl.searchParams.set('processing_state', processingPanel.dataset.processingState);
            const response = await fetch(processingUrl, { cache: 'no-store' });
            error.hidden = response.ok && !response.redirected;
            if (response.redirected || [401, 403, 404].includes(response.status)) return;
            if (response.status === 200) {
                const page = new DOMParser().parseFromString(await response.text(), 'text/html');
                const next = page.getElementById(processingPanel.id);
                const results = page.getElementById(processingResults.id);
                if (!next || !results) return;

                processingPanel.replaceChildren(...next.childNodes);
                processingPanel.dataset.processingState = next.dataset.processingState;
                if (processingResults.innerHTML !== results.innerHTML) {
                    processingResults.replaceChildren(...results.childNodes);
                }
                if (!next.hasAttribute('data-processing-pending')) {
                    processingPanel.removeAttribute('data-processing-pending');
                    return;
                }
            }
        } catch {
            error.hidden = false;
        }
    }
    window.setTimeout(refreshCallProcessing, 3000);
}

window.setTimeout(refreshCallProcessing, 3000);
