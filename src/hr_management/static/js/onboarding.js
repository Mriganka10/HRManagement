/* Onboarding portal for new joiners (temporary KZO… user ID): sign-in, then
   1. check the profile prefilled from the resume and press OK,
   2. upload each document (a tile turns green when it is accepted),
   3. fill the KYC form. */
(function () {
  'use strict';
  const { esc, api, toast, busy, act, confetti, date } = window.HRM;
  const $ = (id) => document.getElementById(id);

  // ------------------------------------------------------------------ sign-in page
  const loginForm = $('onb-login-form');
  if (loginForm) {
    $('user_id').focus();
    loginForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      window.HRM.clearErrors(loginForm);
      const userId = $('user_id').value.trim();
      const password = $('password').value;
      if (!userId) { window.HRM.fieldError($('user_id'), 'Enter your onboarding user ID.'); return; }
      if (!password) { window.HRM.fieldError($('password'), 'Enter your password.'); return; }
      busy($('login-btn'), true, 'Signing in…');
      try {
        const data = await api('/api/onboarding/login', { json: { user_id: userId, password } });
        window.location.href = data.redirect;
      } catch (error) {
        toast(error.message, 'error');
        $('password').value = '';
        $('password').focus();
      } finally { busy($('login-btn'), false); }
    });
    return;
  }

  // ------------------------------------------------------------------ portal
  const main = $('main');
  let state = null;
  let showing = null; // the step on screen (a finished step can be reopened)
  const STEPS = [['profile', 'Profile'], ['documents', 'Documents'], ['kyc', 'KYC form'], ['done', 'Done']];
  const order = (step) => STEPS.findIndex(([key]) => key === step);
  const sizeText = (kb) => (kb >= 1024 ? `${kb / 1024} MB` : `${kb} KB`);
  const bytes = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

  $('logout-btn').addEventListener('click', async () => {
    try { await api('/api/onboarding/logout', { method: 'POST' }); } finally { window.location.href = '/onboarding/login'; }
  });

  async function load() {
    state = await api('/api/onboarding/me');
    $('me-email').textContent = `${state.case.login_id} · ${state.case.email}`;
    showing = state.step;
    render();
  }

  function stepper() {
    const current = order(state.step);
    return `<ol class="onb-steps">${STEPS.map(([key, text], i) => {
      const cls = i < current ? 'finished' : i === current ? 'current' : '';
      const open = i <= current && key !== 'done' && !(key === 'profile' && state.kyc_submitted_at);
      return `<li class="${cls} ${key === showing ? 'showing' : ''}">${open ? `<button type="button" data-step="${key}">` : '<span>'}
        <i>${i < current ? '✓' : i + 1}</i>${esc(text)}${open ? '</button>' : '</span>'}</li>`;
    }).join('')}</ol>`;
  }

  function render() {
    const c = state.case;
    const head = `<div class="onb-head"><div><p class="eyebrow">Onboarding · ${esc(c.role_title)}</p><h1>Welcome, ${esc(c.full_name.split(' ')[0])}</h1></div>
      <span class="pill info">${esc(c.status_label)}</span></div>${stepper()}`;
    const body = { profile: profileView, documents: documentsView, kyc: kycView, done: doneView }[showing] || doneView;
    main.innerHTML = head + body();
    main.querySelectorAll('[data-step]').forEach((b) => b.addEventListener('click', () => { showing = b.dataset.step; render(); }));
    ({ profile: bindProfile, documents: bindDocuments, kyc: bindKyc }[showing] || (() => {}))();
  }

  // ---- step 1: profile -------------------------------------------------------------------
  const eduRow = (e = {}) => `<div class="repeat-row edu"><label class="field">Degree / class<input class="input" data-k="degree" value="${esc(e.degree || '')}"></label>
    <label class="field">Institution / board<input class="input" data-k="institution" value="${esc(e.institution || '')}"></label>
    <label class="field">Year<input class="input" data-k="year" value="${esc(e.year || '')}"></label>
    <label class="field">Score<input class="input" data-k="score" value="${esc(e.score || '')}"></label>
    <button type="button" class="btn ghost small" data-remove>Remove</button></div>`;
  const expRow = (e = {}) => `<div class="repeat-row exp"><label class="field">Title<input class="input" data-k="title" value="${esc(e.title || '')}"></label>
    <label class="field">Company<input class="input" data-k="company" value="${esc(e.company || '')}"></label>
    <label class="field">Period<input class="input" data-k="period" value="${esc(e.period || '')}"></label>
    <button type="button" class="btn ghost small" data-remove>Remove</button>
    <input type="hidden" data-k="highlights" value="${esc(JSON.stringify(e.highlights || []))}"></div>`;

  function profileView() {
    const p = state.profile;
    const done = Boolean(state.profile_confirmed_at);
    return `<form class="panel stack" id="profile-form" novalidate>
      <div><h2 style="margin:0">Check your profile</h2><p class="muted" style="margin:.3rem 0 0">We created this from your resume. Correct anything that is wrong, add what is missing, then press <b>OK</b>.</p></div>
      <section class="onb-section stack"><h3>Name and contact</h3>
        <div class="two"><label class="field">Name<input class="input" name="first_name" required value="${esc(p.first_name || '')}" autocomplete="given-name"></label>
          <label class="field">Surname<input class="input" name="last_name" required value="${esc(p.last_name || '')}" autocomplete="family-name"></label></div>
        <div class="two"><label class="field">Email<input class="input" value="${esc(state.case.email)}" readonly></label>
          <label class="field">Phone<input class="input" name="phone" type="tel" required value="${esc(p.phone || '')}" autocomplete="tel"></label></div></section>
      <section class="onb-section stack"><div class="spread"><h3>Education details</h3><button type="button" class="btn ghost small" data-add="edu">Add education</button></div>
        <div id="edu-rows">${(p.education || []).map(eduRow).join('') || eduRow()}</div></section>
      <section class="onb-section stack"><h3>Skills</h3>
        <label class="field">Skills (comma separated)<textarea class="input" name="skills" rows="2">${esc((p.skills || []).join(', '))}</textarea></label></section>
      <section class="onb-section stack"><div class="spread"><h3>Experience</h3><button type="button" class="btn ghost small" data-add="exp">Add experience</button></div>
        <div id="exp-rows">${(p.experience || []).map(expRow).join('') || '<p class="faint" data-none>No work experience? Leave this empty.</p>'}</div></section>
      <section class="onb-section stack"><h3>Certifications</h3>
        <label class="field">One per line<textarea class="input" name="certifications" rows="3">${esc((p.certifications || []).join('\n'))}</textarea></label></section>
      <div class="row"><button type="button" class="btn ghost" id="profile-save">Save</button>
        <button type="submit" class="btn mint" id="profile-ok">${done ? 'Save and continue' : 'OK – my details are correct'}</button></div>
    </form>`;
  }

  function bindProfile() {
    const form = $('profile-form');
    form.querySelectorAll('[data-add]').forEach((b) => b.addEventListener('click', () => {
      const host = $(`${b.dataset.add}-rows`);
      const none = host.querySelector('[data-none]'); if (none) none.remove();
      host.insertAdjacentHTML('beforeend', b.dataset.add === 'edu' ? eduRow() : expRow());
    }));
    form.addEventListener('click', (e) => { const r = e.target.closest('[data-remove]'); if (r) r.closest('.repeat-row').remove(); });
    const collect = () => {
      const data = window.HRM.formObject(form);
      data.skills = (data.skills || '').split(',').map((x) => x.trim()).filter(Boolean);
      data.certifications = (data.certifications || '').split('\n').map((x) => x.trim()).filter(Boolean);
      const rows = (sel) => Array.from(form.querySelectorAll(sel)).map((row) => {
        const item = {};
        row.querySelectorAll('[data-k]').forEach((i) => { item[i.dataset.k] = i.dataset.k === 'highlights' ? JSON.parse(i.value || '[]') : i.value.trim(); });
        return item;
      });
      data.education = rows('.repeat-row.edu');
      data.experience = rows('.repeat-row.exp');
      return data;
    };
    $('profile-save').addEventListener('click', async (e) => {
      const r = await act(e.currentTarget, 'Saving…', () => api('/api/onboarding/profile', { method: 'PUT', json: { profile: collect(), confirm: false } }), 'Saved.');
      if (r) { state = r; }
    });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const r = await act($('profile-ok'), 'Saving…', () => api('/api/onboarding/profile', { method: 'PUT', json: { profile: collect(), confirm: true } }));
      if (r) { state = r; showing = state.step === 'profile' ? 'documents' : state.step; toast('Profile confirmed.', 'ok'); render(); window.scrollTo(0, 0); }
    });
  }

  // ---- step 2: documents -----------------------------------------------------------------
  function documentsView() {
    const docs = state.documents;
    const needed = docs.filter((d) => d.required);
    const ready = needed.filter((d) => d.status === 'uploaded' || d.status === 'verified').length;
    const rejected = docs.filter((d) => d.status === 'rejected');
    const locked = state.kyc_submitted_at && state.case.status !== 'reupload';
    const tile = (d) => {
      const accept = d.formats.map((f) => (f === 'jpg' ? '.jpg,.jpeg' : `.${f}`)).join(',');
      const ok = d.status === 'uploaded' || d.status === 'verified';
      const canUpload = !locked && d.status !== 'verified' && !(state.documents_submitted_at && state.case.status !== 'reupload' && d.status !== 'missing');
      return `<div class="doc-tile ${ok ? 'ok' : ''} ${d.status === 'rejected' ? 'bad' : ''}" data-doc="${d.key}">
        <div class="doc-top"><b>${esc(d.label)}</b>${d.required ? '' : '<span class="chip">Optional</span>'}<span class="doc-mark" aria-hidden="true">${ok ? '✓' : d.status === 'rejected' ? '!' : ''}</span></div>
        <div class="doc-rule">${d.formats.map((f) => f.toUpperCase()).join(' or ')} · up to ${sizeText(d.max_kb)}</div>
        <p class="faint small">${esc(d.hint)}</p>
        ${ok ? `<div class="doc-file"><a href="/api/onboarding/documents/${d.key}" target="_blank" rel="noopener">${esc(d.file_name)}</a> · ${bytes(d.size_bytes)}${d.status === 'verified' ? ' · <b>Verified by HR</b>' : ''}</div>` : ''}
        ${d.status === 'rejected' ? `<div class="doc-note"><b>HR asked for this again:</b> ${esc(d.note)}</div>` : ''}
        ${canUpload ? `<label class="btn ${ok ? 'ghost' : ''} small doc-btn"><input type="file" accept="${accept}" hidden data-file="${d.key}">${ok ? 'Replace' : d.status === 'rejected' ? 'Upload again' : 'Upload'}</label>` : ''}
      </div>`;
    };
    return `<div class="panel stack">
      <div class="spread"><div><h2 style="margin:0">Upload your documents</h2><p class="muted" style="margin:.3rem 0 0">Each document has a fixed format and size. A tile turns green when the file is accepted. HR verifies every document.</p></div>
        <div class="doc-count"><b>${ready}</b> of ${needed.length} uploaded</div></div>
      <div class="meter"><span style="width:${needed.length ? Math.round((ready / needed.length) * 100) : 0}%"></span></div>
      ${rejected.length ? `<div class="stage-band rejected"><div><h3>Please upload ${rejected.length === 1 ? 'this document' : 'these documents'} again</h3><p>${rejected.map((d) => esc(d.label)).join(', ')}. The reason is on the red tile.</p></div></div>` : ''}
      <div class="doc-grid">${docs.map(tile).join('')}</div>
      ${locked ? '' : `<div class="row"><button class="btn mint" id="docs-submit" ${ready === needed.length ? '' : 'disabled'}>${state.case.status === 'reupload' ? 'Send to HR' : 'Submit documents'}</button>
        <span class="faint">${ready === needed.length ? 'All required documents are in.' : 'Upload every required document to continue.'}</span></div>`}
    </div>`;
  }

  function bindDocuments() {
    main.querySelectorAll('[data-file]').forEach((input) => input.addEventListener('change', async () => {
      const file = input.files[0];
      if (!file) return;
      const d = state.documents.find((x) => x.key === input.dataset.file);
      const ext = (file.name.split('.').pop() || '').toLowerCase().replace('jpeg', 'jpg');
      if (!d.formats.includes(ext)) { toast(`${d.label} must be a ${d.formats.map((f) => f.toUpperCase()).join(' or ')} file.`, 'error'); input.value = ''; return; }
      if (file.size > d.max_kb * 1024) { toast(`${d.label} must be ${sizeText(d.max_kb)} or smaller. This file is ${bytes(file.size)}.`, 'error'); input.value = ''; return; }
      const tile = input.closest('.doc-tile');
      tile.classList.add('busy');
      const body = new FormData();
      body.append('file', file);
      try {
        state = await api(`/api/onboarding/documents/${d.key}`, { method: 'POST', body });
        toast(`${d.label} uploaded.`, 'ok');
        render();
      } catch (error) { toast(error.message, 'error'); tile.classList.remove('busy'); input.value = ''; }
    }));
    const submit = $('docs-submit');
    if (submit) submit.addEventListener('click', async () => {
      const r = await act(submit, 'Submitting…', () => api('/api/onboarding/documents/submit', { method: 'POST' }));
      if (r) { state = r; showing = state.step; toast(state.step === 'kyc' ? 'Documents submitted. One last form.' : 'Sent to HR.', 'ok'); render(); window.scrollTo(0, 0); }
    });
  }

  // ---- step 3: KYC -----------------------------------------------------------------------
  function kycView() {
    const k = state.kyc || {};
    const req = new Set(state.kyc_required);
    const f = (key, attrs = '', type = 'text') => `<label class="field">${esc(state.kyc_fields[key])}${req.has(key) ? '' : ' <span class="faint">(optional)</span>'}
      <input class="input" name="${key}" type="${type}" value="${esc(k[key] || '')}" ${req.has(key) ? 'required' : ''} ${attrs}></label>`;
    const sel = (key, list) => `<label class="field">${esc(state.kyc_fields[key])}${req.has(key) ? '' : ' <span class="faint">(optional)</span>'}<select class="input" name="${key}">
      ${['', ...list].map((v) => `<option value="${esc(v)}" ${k[key] === v ? 'selected' : ''}>${esc(v || 'Select')}</option>`).join('')}</select></label>`;
    return `<form class="panel stack" id="kyc-form" novalidate>
      <div><h2 style="margin:0">KYC form</h2><p class="muted" style="margin:.3rem 0 0">Personal and professional information for your employee record, payroll and background verification.</p></div>
      <section class="onb-section stack"><h3>Personal information</h3>
        <div class="three">${f('date_of_birth', '', 'date')}${sel('gender', ['Female', 'Male', 'Non-binary', 'Prefer not to say'])}${sel('blood_group', ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-'])}</div>
        <div class="three">${sel('marital_status', ['Single', 'Married', 'Divorced', 'Widowed'])}${f('father_name')}${f('nationality', 'placeholder="Indian"')}</div></section>
      <section class="onb-section stack"><h3>Address</h3>
        <label class="field">${esc(state.kyc_fields.current_address)}<textarea class="input" name="current_address" rows="2" required>${esc(k.current_address || '')}</textarea></label>
        <label class="check"><input type="checkbox" id="same-address"> Permanent address is the same</label>
        <label class="field">${esc(state.kyc_fields.permanent_address)}<textarea class="input" name="permanent_address" rows="2" required>${esc(k.permanent_address || '')}</textarea></label>
        <div class="three">${f('pin_code', 'inputmode="numeric" maxlength="6"')}</div></section>
      <section class="onb-section stack"><h3>Emergency contact</h3>
        <div class="three">${f('emergency_contact_name')}${f('emergency_contact_relation')}${f('emergency_contact_phone', '', 'tel')}</div></section>
      <section class="onb-section stack"><h3>Identity and bank</h3><p class="faint" style="margin:0">Only the last 4 digits of your Aadhaar number are stored. Bank details are used for salary payments.</p>
        <div class="two">${f('aadhaar_number', 'inputmode="numeric" maxlength="14" placeholder="1234 5678 9012" autocomplete="off"')}${f('pan_number', 'placeholder="ABCDE1234F" autocapitalize="characters"')}</div>
        <div class="two">${f('bank_name')}${f('bank_account_name')}</div>
        <div class="two">${f('bank_account_number', 'inputmode="numeric"')}${f('bank_ifsc', 'placeholder="HDFC0001234" autocapitalize="characters"')}</div></section>
      <section class="onb-section stack"><h3>Professional information</h3>
        <div class="three">${f('total_experience_years', 'inputmode="decimal" min="0" step="0.5"', 'number')}${f('last_employer')}${f('last_designation')}</div>
        <div class="three">${f('notice_period_days', 'min="0"', 'number')}${f('uan_number', 'inputmode="numeric"')}${f('linkedin', 'placeholder="linkedin.com/in/…"')}</div></section>
      <section class="onb-section stack">
        <label class="check"><input type="checkbox" name="declaration"> I declare that the information and documents I have given are true and complete. I understand they will be used for background verification.</label>
        <div class="row"><button type="submit" class="btn mint" id="kyc-submit">Submit and complete onboarding</button></div></section>
    </form>`;
  }

  function bindKyc() {
    const form = $('kyc-form');
    $('same-address').addEventListener('change', (e) => {
      if (e.target.checked) form.permanent_address.value = form.current_address.value;
    });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const data = window.HRM.formObject(form);
      const missing = state.kyc_required.filter((key) => !data[key]);
      form.querySelectorAll('.input').forEach((i) => i.classList.toggle('invalid', missing.includes(i.name)));
      if (missing.length) { toast(`Fill in: ${missing.map((m) => state.kyc_fields[m]).join(', ')}.`, 'error'); form.querySelector('.input.invalid').focus(); return; }
      if (!data.declaration) { toast('Please confirm the declaration.', 'error'); return; }
      const r = await act($('kyc-submit'), 'Submitting…', () => api('/api/onboarding/kyc', { json: { kyc: data } }));
      if (r) { state = r; showing = state.step; confetti(); render(); window.scrollTo(0, 0); }
    });
  }

  // ---- done ------------------------------------------------------------------------------
  function doneView() {
    const s = state.case.status;
    const text = {
      submitted: ['Onboarding complete', 'Thank you. HR is now verifying your documents. You will hear from us by email.'],
      bgv: ['Background verification in progress', 'Your documents are verified and your profile has gone for background verification.'],
      bgv_cleared: ['Verification cleared', 'HR is creating your employee account. Your employee user ID and password will arrive by email.'],
    }[s] || ['Onboarding complete', 'HR will contact you by email.'];
    return `<div class="panel stack onb-done"><div class="done-mark" aria-hidden="true">✓</div><h2>${esc(text[0])}</h2><p class="muted">${esc(text[1])}</p>
      <p class="faint">Submitted ${date(state.kyc_submitted_at)}. You can sign in here any time to see the status.</p></div>`;
  }

  load().catch((error) => { main.innerHTML = `<div class="empty">${esc(error.message)}</div>`; });
}());