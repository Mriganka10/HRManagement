/* Shared helpers for the sign-in pages:
   - fieldError(): shows a message in red directly under the field it belongs to and outlines the
     field in red (toasts are kept for server errors only);
   - a show/hide (eye) button on password fields: <span class="pw-field"><input type="password">
     <button type="button" class="pw-toggle">…</button></span>. */
(function () {
  'use strict';
  const H = window.HRM = window.HRM || {};

  // A field, or a group of fields such as the 6 code boxes (an element with an id that holds inputs).
  const inputsOf = (target) => (target.matches('input, select, textarea') ? [target] : Array.from(target.querySelectorAll('input')));

  function errorNode(target) {
    const id = `${target.id || target.name}-error`;
    let node = document.getElementById(id);
    if (!node) {
      node = document.createElement('span');
      node.id = id;
      node.className = 'field-error';
      node.setAttribute('role', 'alert');
      node.hidden = true;
      (target.closest('.pw-field') || target).insertAdjacentElement('afterend', node);
    }
    return node;
  }

  function fieldError(target, message) {
    const node = errorNode(target);
    node.textContent = message;
    node.hidden = false;
    const inputs = inputsOf(target);
    inputs.forEach((input) => {
      input.classList.add('invalid');
      input.setAttribute('aria-invalid', 'true');
      input.setAttribute('aria-describedby', node.id);
      input.dataset.errorFor = node.id;
    });
    (inputs.find((i) => !i.value) || inputs[0]).focus();
  }

  function clearFieldError(input) {
    const id = input.dataset.errorFor;
    const scope = id ? document.querySelectorAll(`[data-error-for="${id}"]`) : [input];
    scope.forEach((i) => { i.classList.remove('invalid'); i.removeAttribute('aria-invalid'); i.removeAttribute('aria-describedby'); delete i.dataset.errorFor; });
    const node = id && document.getElementById(id);
    if (node) { node.hidden = true; node.textContent = ''; }
  }

  function clearErrors(root) {
    (root || document).querySelectorAll('.input.invalid').forEach(clearFieldError);
  }

  // An error disappears as soon as the person starts correcting that field.
  document.addEventListener('input', (event) => {
    const t = event.target;
    if (t && t.classList && t.classList.contains('invalid')) clearFieldError(t);
  });

  // Show / hide password.
  document.addEventListener('click', (event) => {
    const button = event.target.closest('.pw-toggle');
    if (!button) return;
    event.preventDefault();
    const input = button.parentElement.querySelector('input');
    const show = input.type === 'password';
    input.type = show ? 'text' : 'password';
    button.setAttribute('aria-pressed', String(show));
    const end = input.value.length;
    input.focus();
    try { input.setSelectionRange(end, end); } catch (_) { /* some input types do not support it */ }
  });

  // Never leave a password visible (or let the browser remember it as plain text) after submitting.
  document.addEventListener('submit', (event) => {
    event.target.querySelectorAll('.pw-field input').forEach((input) => { input.type = 'password'; });
    event.target.querySelectorAll('.pw-toggle').forEach((b) => b.setAttribute('aria-pressed', 'false'));
  }, true);

  Object.assign(H, { fieldError, clearFieldError, clearErrors });
}());
