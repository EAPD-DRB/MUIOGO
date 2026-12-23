// Dependency-free form validation with the validationSuccess event used by MUIOGO controllers.
export class FormValidator {
    constructor(formSelector, rules) {
        this.form = document.querySelector(formSelector);
        this.rules = rules;
        this.formSelector = formSelector;
        this.bind();
    }

    static attach(formSelector, rules) {
        const form = document.querySelector(formSelector);
        if (form && form._osyValidator) form._osyValidator.destroy();
        const validator = new FormValidator(formSelector, rules);
        if (form) form._osyValidator = validator;
        return validator;
    }

    bind() {
        this.abort = new AbortController();
        if (!this.form) return;
        this.rules.forEach(rule => {
            const input = this.form.querySelector(rule.input) || document.querySelector(rule.input);
            if (!input) return;
            (rule.action || 'change').split(/\s+/).forEach(action => {
                input.addEventListener(action, () => this.validateInput(rule.input), {signal: this.abort.signal});
            });
        });
    }

    destroy() {
        this.abort.abort();
        if (this.form) {
            this.form.querySelectorAll('.osy-validator-error-label').forEach(label => label.remove());
            this.form.querySelectorAll('[aria-invalid="true"]').forEach(input => {
                input.removeAttribute('aria-invalid');
                input.classList.remove('osy-validator-invalid');
            });
        }
    }

    rulesFor(selector) {
        return this.rules.filter(rule => rule.input === selector);
    }

    passes(rule, input) {
        if (rule.rule === 'required') {
            if (input.type === 'checkbox' || input.type === 'radio') {
                const name = input.name;
                return name ? [...this.form.querySelectorAll(`[name="${CSS.escape(name)}"]`)].some(item => item.checked) : input.checked;
            }
            return String(input.value == null ? '' : input.value).trim() !== '';
        }
        return typeof rule.rule === 'function' ? Boolean(rule.rule($(input), true)) : true;
    }

    clear(selector, input) {
        const key = selector.replace(/[^a-zA-Z0-9_-]/g, '-');
        this.form.querySelectorAll(`.osy-validator-error-label[data-for="${key}"]`).forEach(label => label.remove());
        input.removeAttribute('aria-invalid');
        input.removeAttribute('aria-describedby');
        input.classList.remove('osy-validator-invalid');
    }

    show(selector, input, message) {
        const key = selector.replace(/[^a-zA-Z0-9_-]/g, '-');
        const label = document.createElement('span');
        label.className = 'osy-validator-error-label';
        label.dataset.for = key;
        label.id = `osy-validator-${key}`;
        label.setAttribute('role', 'alert');
        label.textContent = message;
        input.insertAdjacentElement('afterend', label);
        input.classList.add('osy-validator-invalid');
        input.setAttribute('aria-invalid', 'true');
        input.setAttribute('aria-describedby', label.id);
    }

    validateInput(selector) {
        if (!this.form) return false;
        const input = this.form.querySelector(selector) || document.querySelector(selector);
        if (!input) return true;
        this.clear(selector, input);
        const failed = this.rulesFor(selector).find(rule => !this.passes(rule, input));
        if (failed) this.show(selector, input, failed.message);
        return !failed;
    }

    validate() {
        if (!this.form) return false;
        const selectors = [...new Set(this.rules.map(rule => rule.input))];
        const valid = selectors.map(selector => this.validateInput(selector));
        if (valid.every(Boolean)) {
            $(this.form).trigger('validationSuccess');
            return true;
        }
        const first = this.form.querySelector('.osy-validator-invalid');
        if (first) first.focus();
        return false;
    }
}
