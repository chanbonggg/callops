const form = document.querySelector('form[action="/questions"]');
let edited = false;
form.addEventListener('input', () => { edited = true; });

function refreshStatus() {
    if (edited) return;
    if (form.matches(':focus-within')) {
        window.setTimeout(refreshStatus, 3000);
        return;
    }
    window.location.reload();
}

window.setTimeout(refreshStatus, 3000);
