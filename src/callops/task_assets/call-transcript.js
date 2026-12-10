customElements.define('call-transcript', class extends HTMLElement {
    constructor() {
        super();
        this.addEventListener('click', (event) => {
            const button = event.target.closest('[data-speaker-choice]');
            if (!button) return;
            const speaker = button.dataset.speakerChoice;
            this.showSpeakerChoice(speaker);
            try {
                if (speaker) localStorage.setItem(this.storageKey, speaker);
                else localStorage.removeItem(this.storageKey);
            } catch {
                // The choice still applies on this page when storage is disabled.
            }
        });
    }

    connectedCallback() {
        const picker = this.querySelector('[data-speaker-picker]');
        if (!picker) return;
        // A new transcript can assign A/B in a different order.
        this.storageKey = `callops:transcript-speaker:${this.dataset.artifact}`;
        let speaker = '';
        try {
            const saved = localStorage.getItem(this.storageKey);
            if (saved === 'A' || saved === 'B') speaker = saved;
        } catch {
            // The controls remain usable without persistent storage.
        }
        this.showSpeakerChoice(speaker);
        picker.hidden = false;
    }

    showSpeakerChoice(selected) {
        this.dataset.selfSpeaker = selected;
        for (const label of this.querySelectorAll('[data-speaker-label]')) {
            const speaker = label.dataset.speakerLabel;
            label.textContent = selected
                ? `${speaker === selected ? '본인' : '상대방'} (${speaker})`
                : `화자 ${speaker}`;
        }
        for (const button of this.querySelectorAll('[data-speaker-choice]')) {
            button.setAttribute('aria-pressed', String(button.dataset.speakerChoice === selected));
        }
    }
});
