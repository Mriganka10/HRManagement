/* Staff sign-in (user ID + password), "Forgot password?" with an emailed code, and the
   first-sign-in password change. Missing or invalid input is shown in red under the field;
   toasts are only used for answers from the server. */
(function () {
  'use strict';
  const { api, toast, busy, fieldError, clearErrors } = window.HRM;
  const $ = (id) => document.getElementById(id);
  const passwordRules = (value, repeat) => ({ len: value.length >= 10, mix: /[a-z]/i.test(value) && /\d/.test(value), match: Boolean(value) && value === repeat });
  // The ID format is only explained when someone types an ID in the wrong format.
  const ID_FORMAT = /^KZ[EHA]\d{4,}$/;
  const FORMAT_HELP = 'User IDs look like KZE1001 (employees), KZH1001 (HR) or KZA1001 (admin).';
  const showRules = (list, rules) => list.querySelectorAll('li').forEach((li) => li.classList.toggle('ok', Boolean(rules[li.dataset.r])));

  const loginForm = $('login-form');
  if (loginForm) {
    const params = new URLSearchParams(window.location.search);
    const as = params.get('as');
    // One sign-in for everyone; ?as= only changes the wording, icons and example ID.
    if (as === 'hr' || as === 'staff') {
      $('form-title').textContent = 'HR & Admin login';
      $('user_id').placeholder = 'e.g. KZH1001'; $('reset_user_id').placeholder = 'e.g. KZH1001';
      ['intro-title', 'intro', 'features', 'switch'].forEach((k) => { $(`${k}-employee`).hidden = true; $(`${k}-staff`).hidden = false; });
    }

    const views = ['view-login', 'view-forgot', 'view-reset'];
    const show = (name, focusId) => {
      views.forEach((v) => { $(v).hidden = v !== name; });
      clearErrors(document);
      if (focusId) $(focusId).focus();
    };
    $('user_id').focus();

    // Someone is already signed in on this browser (e.g. HR testing an employee login):
    // say so, offer a way back, and let the form sign in as the other user (the new
    // sign-in replaces the old session cookie).
    api('/api/auth/me').then((me) => {
      if (me.kind !== 'staff') return;
      $('signed-in-who').textContent = `${me.full_name} (${me.user_id})`;
      $('signed-in-go').href = me.home || (me.must_change_password ? '/password' : (me.is_hr ? '/hr' : '/me'));
      $('signed-in').hidden = false;
    }).catch(() => {});

    // ---- sign in
    loginForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      clearErrors(loginForm);
      const userId = $('user_id').value.trim().toUpperCase();
      const password = $('password').value;
      if (!userId) { fieldError($('user_id'), 'Enter your user ID.'); return; }
      if (!ID_FORMAT.test(userId)) { fieldError($('user_id'), FORMAT_HELP); return; }
      if (!password) { fieldError($('password'), 'Enter your password.'); return; }
      busy($('login-btn'), true, 'Signing in…');
      try {
        const data = await api('/api/auth/login', { json: { user_id: userId, password, remember: $('remember') ? $('remember').checked : true } });
        window.location.href = data.redirect;
      } catch (error) {
        toast(error.message, 'error');
        $('password').value = '';
        $('password').focus();
        busy($('login-btn'), false);
      }
    });

    // ---- forgot password: ask for a code
    let resetUser = '';
    $('forgot-link').addEventListener('click', () => {
      $('reset_user_id').value = $('user_id').value.trim().toUpperCase();
      show('view-forgot', 'reset_user_id');
    });
    document.querySelectorAll('[data-back]').forEach((b) => b.addEventListener('click', () => show('view-login', 'user_id')));

    const requestCode = async (button) => {
      busy(button, true, 'Sending code…');
      try {
        const data = await api('/api/auth/password-reset/request', { json: { user_id: resetUser } });
        $('reset-who').textContent = data.user_id;
        $('reset-ttl').textContent = data.ttl_minutes;
        $('reset-dev').hidden = !data.dev_otp;
        if (data.dev_otp) $('reset-dev').textContent = `Development mode: your code is ${data.dev_otp} (also printed in the server terminal).`;
        return true;
      } catch (error) {
        toast(error.message, 'error');
        return false;
      } finally { busy(button, false); }
    };

    $('forgot-form').addEventListener('submit', async (event) => {
      event.preventDefault();
      clearErrors($('forgot-form'));
      resetUser = $('reset_user_id').value.trim().toUpperCase();
      if (!resetUser) { fieldError($('reset_user_id'), 'Enter your user ID.'); return; }
      if (!ID_FORMAT.test(resetUser)) { fieldError($('reset_user_id'), FORMAT_HELP); return; }
      if (await requestCode($('forgot-btn'))) {
        ['reset_code', 'reset_new', 'reset_repeat'].forEach((id) => { $(id).value = ''; });
        showRules($('reset-rules'), passwordRules('', ''));
        show('view-reset', 'reset_code');
      }
    });

    $('resend-btn').addEventListener('click', async (event) => {
      if (await requestCode(event.currentTarget)) toast('A new code is on its way. Earlier codes no longer work.', 'ok');
    });

    // ---- forgot password: code + new password
    const checkNew = () => showRules($('reset-rules'), passwordRules($('reset_new').value, $('reset_repeat').value));
    ['reset_new', 'reset_repeat'].forEach((id) => $(id).addEventListener('input', checkNew));
    $('reset_code').addEventListener('input', () => { $('reset_code').value = $('reset_code').value.replace(/\D/g, '').slice(0, 6); });

    $('reset-form').addEventListener('submit', async (event) => {
      event.preventDefault();
      clearErrors($('reset-form'));
      const code = $('reset_code').value.trim();
      const fresh = $('reset_new').value;
      const rules = passwordRules(fresh, $('reset_repeat').value);
      if (!/^\d{6}$/.test(code)) { fieldError($('reset_code'), 'Enter the 6-digit code from your email.'); return; }
      if (!rules.len) { fieldError($('reset_new'), 'Use at least 10 characters.'); return; }
      if (!rules.mix) { fieldError($('reset_new'), 'Use both letters and numbers.'); return; }
      if (!rules.match) { fieldError($('reset_repeat'), 'The two passwords do not match.'); return; }
      busy($('reset-btn'), true, 'Saving…');
      try {
        const data = await api('/api/auth/password-reset/confirm', { json: { user_id: resetUser, code, new_password: fresh } });
        show('view-login', 'password');
        $('user_id').value = data.user_id;
        $('password').value = '';
        $('reset-done').hidden = false;
      } catch (error) {
        toast(error.message, 'error');
      } finally { busy($('reset-btn'), false); }
    });
  }

  // ---- first sign-in: choose your own password
  const pwForm = $('pw-form');
  if (pwForm) {
    api('/api/auth/me').then((me) => { $('who').textContent = `${me.full_name} (${me.user_id})`; }).catch(() => {});
    const check = () => {
      const rules = passwordRules($('new').value, $('repeat').value);
      showRules($('rules'), rules);
      return rules;
    };
    ['new', 'repeat'].forEach((id) => $(id).addEventListener('input', check));
    $('pw-logout').addEventListener('click', window.HRM.logout);
    pwForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      clearErrors(pwForm);
      const rules = check();
      if (!$('current').value) { fieldError($('current'), 'Enter the temporary password from your email.'); return; }
      if (!rules.len) { fieldError($('new'), 'Use at least 10 characters.'); return; }
      if (!rules.mix) { fieldError($('new'), 'Use both letters and numbers.'); return; }
      if (!rules.match) { fieldError($('repeat'), 'The two passwords do not match.'); return; }
      busy($('pw-btn'), true, 'Saving…');
      try {
        const data = await api('/api/auth/change-password', { json: { current_password: $('current').value, new_password: $('new').value } });
        toast('Password saved.', 'ok');
        window.location.href = data.redirect;
      } catch (error) { toast(error.message, 'error'); busy($('pw-btn'), false); }
    });
  }
})();
