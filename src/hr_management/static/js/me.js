/* Employee portal: home (quick actions, today, leave, tasks, announcements, profile nudges), Ask Kairoz
   assistant, attendance, leave, payslips, helpdesk, documents, policies, announcements, org view, growth,
   team and profile. */
(function () {
  'use strict';
  const H = window.HRM;
  const { esc, api, toast, act, fmt, money, date, time, pill, table, bars, animateIn, formDialog, confirmDialog, options, openDrawer, closeDrawer, label } = H;
  const STATUS_LABELS = H.STATUS_LABELS;
  let me = null;
  let content = null;
  const chatHistory = [];
  let pendingQuestion = '';  // typed in the home "Ask Kairoz" bar, sent when the assistant opens

  async function boot() {
    try { me = await api('/api/auth/me'); } catch (_) { window.location.href = '/login'; return; }
    const nav = [
      { path: '/', label: 'Dashboard', icon: 'home' },
      { label: 'My profile', icon: 'user', children: [{ path: '/profile', label: 'View profile' }, { path: '/org', label: 'Org view' }, { path: '/growth', label: 'Growth' }] },
      { label: 'Time', icon: 'clock', children: [{ path: '/attendance', label: 'Attendance' }, { path: '/timesheet', label: 'Timesheet' }] },
      { path: '/leave', label: 'Leave', icon: 'calendar' },
      { path: '/payslips', label: 'Payslips', icon: 'rupee' },
      { label: 'Requests', icon: 'inbox', children: [{ path: '/requests', label: 'Helpdesk' }, { path: '/documents', label: 'Documents' }] },
      { label: 'Policies & news', icon: 'book', children: [{ path: '/policies', label: 'Policies' }, { path: '/announcements', label: 'Announcements' }] },
      { path: '/assistant', label: 'Ask Kairoz', icon: 'spark' },
    ];
    if (me.is_manager) nav.splice(1, 0, { path: '/team', label: 'My team', icon: 'team' });
    if (me.is_hr) nav.push({ path: '/hr-portal', label: 'HR portal', icon: 'shield' });
    const askKairoz = (q) => [{ label: `Ask Kairoz: ${q}`, sub: 'Answer from the HR assistant', icon: 'spark',
      run: () => { pendingQuestion = q; if (window.location.hash === '#/assistant') assistant(); else window.location.hash = '#/assistant'; } }];
    content = H.shell({ nav, me, subtitle: me.employee ? me.employee.designation : me.user_id, onNotifications: showNotifications,
      search: askKairoz, profileHref: '#/profile' });
    refreshBell();
    H.router([
      { path: '/', view: home }, { path: '/assistant', view: assistant }, { path: '/leave', view: leave },
      { path: '/attendance', view: attendance }, { path: '/payslips', view: payslips }, { path: '/requests', view: requests },
      { path: '/requests/:id', view: requestDetail }, { path: '/profile', view: profile }, { path: '/documents', view: documents },
      { path: '/growth', view: growth }, { path: '/policies', view: policies }, { path: '/team', view: team },
      { path: '/announcements', view: announcements }, { path: '/org', view: orgView }, { path: '/timesheet', view: timesheet },
      { path: '/hr-portal', view: () => { window.location.href = '/hr'; } },
    ], '#/');
  }

  async function refreshBell() {
    try {
      const n = await api('/api/me/notifications');
      H.setBadge(n.unread);
    } catch (_) { /* ignore */ }
  }

  async function showNotifications() {
    const n = await api('/api/me/notifications');
    openDrawer(`<div class="drawer-head"><h2>Notifications</h2><button class="btn ghost small" data-close>Close</button></div>
      <div class="drawer-body"><ul class="notice-list">${n.notifications.map((x) => `<li class="${x.is_read ? '' : 'unread'}"><b>${esc(x.title)}</b>
        <div class="muted">${esc(x.body)}</div><div class="spread"><span class="faint">${date(x.created_at, true)}</span>${x.link ? `<a href="${esc(x.link)}" data-go>Open</a>` : ''}</div></li>`).join('') || '<li class="empty">No notifications yet.</li>'}</ul></div>`);
    document.querySelectorAll('[data-go]').forEach((a) => a.addEventListener('click', () => closeDrawer()));
    await api('/api/me/notifications/read', { method: 'POST' });
    refreshBell();
  }

  const view = (title, path, html) => { H.setPage(title, path); content.innerHTML = html; animateIn(content); };
  const loading = (title, path) => view(title, path, '<div class="empty">Loading…</div>');

  // ---------------------------------------------------------------- home
  const LEAVE_COLOURS = ['#007a7a', '#4aa3a3', '#8cc7c6', '#0b3b3b', '#b25e09', '#6b7680'];
  const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  const TS_LABELS = { new: 'Not started', draft: 'Draft', submitted: 'Submitted', approved: 'Approved', rejected: 'Sent back' };
  const tsPill = (st) => pill(st === 'new' || st === 'draft' ? 'pending' : st, TS_LABELS[st] || st);

  async function home() {
    loading('Dashboard', '/');
    const d = await api('/api/me/home');
    const p = d.profile;
    const m = d.month;
    const worked = m.present + m.late + (m.half_day || 0);
    const recorded = worked + m.planned_leave + m.unplanned_leave + m.lwp;
    const paid = d.balances.filter((b) => b.paid);
    const available = paid.reduce((n, b) => n + Number(b.available || 0), 0);
    const ts = d.timesheet;
    const maxHours = Math.max(8, ...ts.per_day);
    const tasks = [
      ...(d.team_pending ? [{ text: `${d.team_pending} team leave request(s) to approve`, href: '#/team', cta: 'Review' }] : []),
      ...(d.team_timesheets ? [{ text: `${d.team_timesheets} team timesheet(s) to approve`, href: '#/team', cta: 'Review' }] : []),
      ...(ts.status === 'new' || ts.status === 'draft' || ts.status === 'rejected' ? [{ text: ts.status === 'rejected' ? 'Your timesheet was sent back' : 'Fill this week\'s timesheet', href: '#/timesheet', cta: 'Open' }] : []),
      ...(d.policies_to_acknowledge.length ? [{ text: `${d.policies_to_acknowledge.length} policies to acknowledge`, href: '#/policies', cta: 'View' }] : []),
      ...(d.completion.percent < 100 ? [{ text: `Profile ${d.completion.percent}% complete`, href: '#/profile', cta: 'Complete' }] : []),
    ];
    const quick = [
      { label: 'Apply leave', sub: 'Leave', icon: 'calendar', href: '#/leave' },
      { label: 'Fill timesheet', sub: 'Time', icon: 'timesheet', href: '#/timesheet' },
      { label: 'Raise a request', sub: 'Helpdesk', icon: 'inbox', run: () => newRequest('ticket') },
      { label: 'View payslip', sub: 'Pay', icon: 'rupee', href: '#/payslips' },
    ];
    const hour = new Date().getHours();
    view('Dashboard', '/', `
      <section class="hero">
        <div><small id="today-date"></small><h2>${hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening'}, <span>${esc(p.full_name.split(' ')[0])}</span></h2>
          <p>${esc(p.designation)}${p.department ? ` · ${esc(p.department)}` : ''}</p></div>
        <div class="hero-side"><div><div class="time" id="clock">--:--</div><small id="check-state"></small></div><div id="check-actions"></div></div>
      </section>
      ${H.tiles(quick)}
      <div class="cards">
        ${H.card('Attendance overview', 'clock', `<div class="split">${H.donut(recorded ? (100 * worked) / recorded : 0, 'Present')}
          <ul class="stat-list"><li>${H.icon('check')}Present days<b>${worked}</b></li><li>${H.icon('clock')}Late<b>${m.late}</b></li>
          <li>${H.icon('calendar')}Planned leave<b>${m.planned_leave}</b></li><li>${H.icon('user')}Unplanned leave<b>${m.unplanned_leave + m.lwp}</b></li></ul></div>`, { href: '#/attendance', link: 'View details' })}
        ${H.card('Leave balance', 'calendar', `<div class="split"><div class="big-figure"><b>${fmt(available)}</b><span>Days available</span><a class="btn small" href="#/leave" style="margin-top:10px">Apply leave</a></div>
          <ul class="stat-list">${paid.slice(0, 5).map((b, i) => `<li><i style="background:${LEAVE_COLOURS[i % LEAVE_COLOURS.length]}"></i>${esc(b.name)}<b>${fmt(b.available)}</b></li>`).join('')}</ul></div>`, { href: '#/leave' })}
        ${H.card('Recent announcements', 'megaphone', d.announcements.length ? `<ul class="feed">${d.announcements.slice(0, 3).map((a) => `<li><span class="feed-ic">${H.icon(a.pinned ? 'star' : 'megaphone')}</span><div><b>${esc(a.title)}</b><small>${date(a.created_at)}</small></div></li>`).join('')}</ul>` : '<div class="empty">No announcements.</div>', { href: '#/announcements' })}
      </div>
      <div class="cards">
        ${H.card('Your requests', 'inbox', d.recent_requests.length ? `<ul class="feed">${d.recent_requests.map((r) => `<li><span class="feed-ic">${H.icon('doc')}</span><div><a href="#/requests/${r.id}"><b>${esc(r.subject)}</b></a><small>${esc(r.kind_label)} · ${date(r.created_at)}</small></div><span class="end">${pill(r.status)}</span></li>`).join('')}</ul>` : '<div class="empty">No requests yet.</div>', { href: '#/requests' })}
        ${H.card('Timesheet this week', 'timesheet', `<div class="spread"><div class="big-figure"><b>${fmt(ts.total_hours)}</b><span>hours logged</span></div>${tsPill(ts.status)}</div>
          <div class="week-bars">${ts.per_day.map((h, i) => `<div><i class="${h ? '' : 'zero'}" style="height:${Math.round((70 * h) / maxHours)}px"></i><b>${h ? fmt(h) : ''}</b><small>${DAY_NAMES[i]}</small></div>`).join('')}</div>`, { href: '#/timesheet', link: 'View' })}
        ${H.card('Quick links', 'link', `<div class="links-grid">
          <a href="#/policies">${H.icon('book')}Company policies</a><a href="#/documents">${H.icon('doc')}My documents</a>
          <a href="#/org">${H.icon('users')}Org view</a><a href="#/assistant">${H.icon('spark')}Ask Kairoz</a></div>`)}
      </div>
      <div class="cards two">
        ${H.card('To do', 'check', tasks.length ? `<ul class="feed">${tasks.map((t) => `<li><span class="feed-ic">${H.icon('chevron')}</span><div><b>${esc(t.text)}</b></div><a class="btn ghost small end" href="${t.href}">${esc(t.cta)}</a></li>`).join('')}</ul>
          ${d.completion.percent < 100 ? `<div class="progress" title="Profile completion"><i style="width:${d.completion.percent}%"></i></div><small class="faint">Missing: ${d.completion.missing.map((x) => esc(x.label)).join(', ')}</small>` : ''}` : '<div class="empty">Nothing waiting.</div>')}
        ${H.card('Coming up', 'calendar', `<ul class="feed">
          ${d.latest_payslip ? `<li><span class="feed-ic">${H.icon('rupee')}</span><div><b>Payslip ${esc(d.latest_payslip.period)}</b><small>${money(d.latest_payslip.net_pay)} net</small></div><a class="end" href="#/payslips">View</a></li>` : ''}
          ${d.holidays.map((h) => `<li><span class="feed-ic">${H.icon('star')}</span><div><b>${esc(h.name)}</b><small>Holiday</small></div><span class="end faint">${date(h.holiday_date)}</span></li>`).join('')}
          ${p.status === 'probation' && p.probation_end ? `<li><span class="feed-ic">${H.icon('award')}</span><div><b>Probation ends</b></div><span class="end faint">${date(p.probation_end)}</span></li>` : ''}</ul>`)}
      </div>`);
    clockWidget(d.today, d.is_working_day);
    H.wireTiles(content, quick);
  }

  let clockTimer = null;
  function clockWidget(today, workingDay) {
    clearInterval(clockTimer);
    const tick = () => {
      const now = new Date();
      const node = document.getElementById('clock');
      if (!node) { clearInterval(clockTimer); return; }
      node.textContent = now.toLocaleTimeString(H.locale, { hour: '2-digit', minute: '2-digit' });
      document.getElementById('today-date').textContent = now.toLocaleDateString(H.locale, { weekday: 'long', day: 'numeric', month: 'long' });
    };
    tick();
    clockTimer = setInterval(tick, 15000);
    const state = document.getElementById('check-state');
    const actions = document.getElementById('check-actions');
    if (!state || !actions) return;
    if (!workingDay) { state.innerHTML = 'No check-in needed today'; return; }
    if (today && today.status === 'on_leave') { state.innerHTML = 'You are on planned leave today.'; return; }
    if (!today || !today.check_in) {
      state.innerHTML = 'Not checked in yet';
      actions.innerHTML = '<button class="btn mint" id="check-in">Check in</button>';
      document.getElementById('check-in').addEventListener('click', () => checkInDialog((t) => clockWidget(t, true)));
    } else if (!today.check_out) {
      state.innerHTML = `Checked in at <b>${time(today.check_in)}</b> ${today.status === 'late' ? pill('late') : ''}${checkInHow(today)}`;
      actions.innerHTML = '<button class="btn ghost" id="check-out">Check out</button>';
      document.getElementById('check-out').addEventListener('click', async (e) => {
        const r = await act(e.currentTarget, 'Checking out…', () => api('/api/me/attendance/check-out', { method: 'POST' }));
        if (r) { toast(`Checked out at ${time(r.today.check_out)}.`, 'ok'); clockWidget(r.today, true); }
      });
    } else {
      state.innerHTML = `Done for today: <b>${time(today.check_in)}</b> – <b>${time(today.check_out)}</b>${checkInHow(today)}`;
    }
  }

  // ---------------------------------------------------------------- check-in: camera or fingerprint
  // Location is read once, at the moment of check-in (no tracking). If the device cannot give it,
  // the employee types where they are working from.
  const METHOD_LABELS = { face: 'Face', biometric: 'Fingerprint', web: 'One click', correction: 'Correction' };
  function checkInHow(t) {
    const how = METHOD_LABELS[t.check_in_method];
    const where = t.check_in_lat !== null && t.check_in_lat !== undefined ? 'location captured' : t.check_in_place ? `<span data-no-i18n>${esc(t.check_in_place)}</span>` : '';
    return how ? `<div class="faint small" style="margin-top:4px">${esc(how)} check-in${where ? ` · <span>${where}</span>` : ''}</div>` : '';
  }

  const b64u = {
    toBuf: (s) => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/') + '==='.slice((s.length + 3) % 4)), (c) => c.charCodeAt(0)).buffer,
    from: (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, ''),
  };
  function credentialJSON(cred) {
    if (typeof cred.toJSON === 'function') { try { return cred.toJSON(); } catch (_) { /* fall back below */ } }
    const r = cred.response;
    const out = { id: cred.id, rawId: b64u.from(cred.rawId), type: cred.type, clientExtensionResults: cred.getClientExtensionResults ? cred.getClientExtensionResults() : {},
      authenticatorAttachment: cred.authenticatorAttachment || undefined, response: { clientDataJSON: b64u.from(r.clientDataJSON) } };
    if (r.attestationObject) {
      out.response.attestationObject = b64u.from(r.attestationObject);
      if (r.getTransports) out.response.transports = r.getTransports();
    } else {
      out.response.authenticatorData = b64u.from(r.authenticatorData);
      out.response.signature = b64u.from(r.signature);
      out.response.userHandle = r.userHandle ? b64u.from(r.userHandle) : null;
    }
    return out;
  }
  const deviceLabel = () => {
    const ua = navigator.userAgent;
    if (/iPhone/.test(ua)) return 'iPhone';
    if (/iPad/.test(ua)) return 'iPad';
    if (/Android/.test(ua)) return 'Android phone';
    if (/Windows/.test(ua)) return 'Windows PC';
    if (/Mac OS X/.test(ua)) return 'Mac';
    if (/Linux/.test(ua)) return 'Linux PC';
    return 'This device';
  };
  const webauthnError = (error) => (error && error.name === 'NotAllowedError' ? 'Fingerprint was cancelled or not recognised. Please try again.'
    : error && error.name === 'InvalidStateError' ? 'This device is already set up.'
      : error && error.name === 'SecurityError' ? 'Fingerprint check-in needs the portal opened by its name (https, or http://localhost).' : (error && error.message) || 'Fingerprint did not work. Please try again.');

  async function checkInDialog(onDone) {
    let opts;
    try { opts = await api('/api/me/check-in/options'); } catch (error) { toast(error.message, 'error'); return; }
    const methods = opts.methods;
    let tab = methods.includes('face') ? 'face' : methods[0];
    let stream = null;
    let location = null;          // {latitude, longitude, accuracy}
    let locState = 'asking';      // asking | ok | none
    const enrolShots = [];
    const dialog = document.createElement('dialog');
    dialog.className = 'wide checkin-dialog';
    document.body.appendChild(dialog);
    const stopCamera = () => { if (stream) { stream.getTracks().forEach((t) => t.stop()); stream = null; } };
    dialog.addEventListener('close', () => { stopCamera(); dialog.remove(); });

    // One location reading, now.
    const readLocation = () => new Promise((resolve) => {
      if (!navigator.geolocation) { resolve(null); return; }
      navigator.geolocation.getCurrentPosition(
        (pos) => resolve({ latitude: pos.coords.latitude, longitude: pos.coords.longitude, accuracy: Math.round(pos.coords.accuracy) }),
        () => resolve(null), { enableHighAccuracy: true, timeout: 12000, maximumAge: 0 });
    });
    readLocation().then((loc) => { location = loc; locState = loc ? 'ok' : 'none'; paintLocation(); });
    const place = () => (dialog.querySelector('#ci-place') || {}).value || '';
    const locationPayload = () => (location ? { ...location, place: place().trim() } : { place: place().trim() });
    const locationReady = () => {
      if (locState === 'ok' || !opts.location_required) return true;
      if (locState === 'asking') { toast('Getting your location… one moment.', 'info'); return false; }
      if (place().trim().length < 3) { toast('Type where you are working from (for example: Home – Salt Lake, Kolkata).', 'error'); dialog.querySelector('#ci-place').focus(); return false; }
      return true;
    };
    function paintLocation() {
      const box = dialog.querySelector('#ci-location');
      if (!box) return;
      const keep = place();
      box.innerHTML = locState === 'asking' ? '<span class="spinner dark"></span> Getting your location…'
        : locState === 'ok' ? `<b>Location captured</b> <span class="faint">(± ${esc(String(location.accuracy))} m) – only for this check-in, not tracked.</span>`
          : `<label class="field">Your location could not be read. Where are you working from?${opts.location_required ? '' : ' <span class="faint">(optional)</span>'}
              <input class="input" id="ci-place" maxlength="200" placeholder="e.g. Home – Salt Lake, Kolkata" value="${esc(keep)}"></label>
             <span class="faint small">To share it automatically, allow location for this site in your browser and try again.</span>`;
      box.className = `ci-location ${locState}`;
    }

    async function startCamera() {
      const video = dialog.querySelector('video');
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { toast('This browser cannot use the camera.', 'error'); return false; }
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user', width: { ideal: 640 }, height: { ideal: 480 } }, audio: false });
      } catch (error) {
        toast(error && error.name === 'NotAllowedError' ? 'Camera permission was refused. Allow the camera for this site and try again.'
          : error && error.name === 'NotFoundError' ? 'No camera was found on this device.' : 'The camera could not be started.', 'error');
        return false;
      }
      video.srcObject = stream;
      await video.play().catch(() => {});
      await new Promise((ok) => { if (video.videoWidth) ok(); else video.addEventListener('loadedmetadata', ok, { once: true }); });
      dialog.querySelector('.cam').classList.add('live');
      return true;
    }
    const snap = () => new Promise((resolve) => {
      const video = dialog.querySelector('video');
      const canvas = document.createElement('canvas');
      canvas.width = video.videoWidth; canvas.height = video.videoHeight;
      canvas.getContext('2d').drawImage(video, 0, 0);
      canvas.toBlob((blob) => resolve(blob), 'image/jpeg', 0.9);
    });
    const say = (text) => { const n = dialog.querySelector('#cam-say'); if (n) { n.textContent = text; n.hidden = !text; } };
    const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
    const done = (t) => {
      toast(`Checked in at ${time(t.check_in)}${t.status === 'late' ? ' (late)' : ''}.`, 'ok');
      dialog.close();
      onDone(t);
    };

    function faceBody() {
      const f = opts.face;
      if (!f.available) return `<div class="empty">${esc(f.reason || 'Face check-in is not available.')}</div>`;
      const prof = f.profile;
      const cam = `<div class="cam"><video playsinline muted></video><div class="cam-guide" aria-hidden="true"></div><div class="cam-say" id="cam-say" hidden></div>
        <div class="cam-off">Camera is off</div></div>`;
      if (prof.status === 'pending') return '<div class="stage-band active"><div><h3>Waiting for HR approval</h3><p>HR is checking your face check-in photos. Until then, check in with your fingerprint.</p></div></div>';
      if (prof.status === 'none' || prof.status === 'rejected') {
        return `${prof.status === 'rejected' ? `<div class="stage-band rejected"><div><h3>Please set it up again</h3><p>${esc(prof.note || 'HR did not accept the photos.')}</p></div></div>` : ''}
          <p class="muted" style="margin:0">Set up face check-in once: take <b>${f.photos} photos</b> of your face. HR approves them, then you check in by looking at the camera.</p>
          ${cam}<div class="shots" id="enrol-shots">${Array.from({ length: f.photos }, (_, i) => `<span class="shot-slot">${i + 1}</span>`).join('')}</div>
          <div class="row"><button class="btn ghost" id="cam-start">Start camera</button><button class="btn" id="enrol-take" disabled>Take photo 1 of ${f.photos}</button>
          <button class="btn mint" id="enrol-send" disabled>Send to HR</button></div>`;
      }
      return `<p class="muted" style="margin:0">Look at the camera. ${opts.liveness ? 'When asked, turn your head slightly to one side.' : ''}</p>${cam}
        <div class="row"><button class="btn ghost" id="cam-start">Start camera</button><button class="btn mint" id="face-go" disabled>Check in with my face</button></div>`;
    }

    function fingerBody() {
      const b = opts.biometric;
      if (!b.available) return '<div class="empty">Fingerprint check-in is not available on this server.</div>';
      if (!window.PublicKeyCredential) return '<div class="empty">This browser does not support fingerprint sign-in. Use Chrome, Edge or Safari, or check in with the camera.</div>';
      const list = b.devices.length ? `<ul class="device-list">${b.devices.map((d) => `<li><b>${esc(d.label)}</b> <span class="faint small">added ${date(d.created_at)}${d.last_used_at ? `, last used ${date(d.last_used_at)}` : ''}</span>
        <button class="btn ghost small" data-remove-device="${d.id}">Remove</button></li>`).join('')}</ul>` : '<p class="faint">No device set up yet.</p>';
      return `<p class="muted" style="margin:0">Use the fingerprint sensor of your phone or laptop (Android, iPhone, Windows Hello, Touch ID). Your fingerprint stays on your device; the portal only gets a signed confirmation.</p>
        <div id="finger-support" class="faint small"></div>
        <h4 style="margin:4px 0 0">Your devices</h4>${list}
        <div class="row"><button class="btn ghost" id="finger-add">Set up fingerprint on this device</button>
          <button class="btn mint" id="finger-go" ${b.devices.length ? '' : 'disabled'}>Check in with fingerprint</button></div>`;
    }

    function paint() {
      stopCamera();
      enrolShots.length = 0;
      const tabs = methods.length > 1 ? `<div class="tabs" role="tablist">${methods.map((m) => `<button role="tab" data-ci-tab="${m}" aria-selected="${m === tab}">${m === 'face' ? 'Camera' : m === 'biometric' ? 'Fingerprint' : 'One click'}</button>`).join('')}</div>` : '';
      const body = tab === 'face' ? faceBody() : tab === 'biometric' ? fingerBody()
        : '<p class="muted">Check in with one click.</p><div class="row"><button class="btn mint" id="button-go">Check in</button></div>';
      dialog.innerHTML = `<div class="stack"><div class="spread"><h3 style="margin:0">Check in</h3><button class="btn ghost small" data-close-ci>Close</button></div>
        ${tabs}<div id="ci-location"></div><div class="stack ci-body">${body}</div></div>`;
      paintLocation();
      dialog.querySelector('[data-close-ci]').addEventListener('click', () => dialog.close());
      dialog.querySelectorAll('[data-ci-tab]').forEach((b) => b.addEventListener('click', () => { tab = b.dataset.ciTab; paint(); }));
      bind();
    }

    function bind() {
      const $ = (id) => dialog.querySelector(`#${id}`);
      if ($('cam-start')) $('cam-start').addEventListener('click', async (e) => {
        const button = e.currentTarget;
        button.disabled = true;
        if (await startCamera()) { ['enrol-take', 'face-go'].forEach((id) => { if ($(id)) $(id).disabled = false; }); } else button.disabled = false;
      });
      if ($('enrol-take')) $('enrol-take').addEventListener('click', async (e) => {
        const button = e.currentTarget;
        const blob = await snap();
        enrolShots.push(blob);
        const slot = dialog.querySelectorAll('.shot-slot')[enrolShots.length - 1];
        slot.innerHTML = `<img alt="" src="${URL.createObjectURL(blob)}">`;
        slot.classList.add('taken');
        const total = opts.face.photos;
        if (enrolShots.length >= total) { button.disabled = true; button.textContent = 'All photos taken'; $('enrol-send').disabled = false; } else {
          button.textContent = `Take photo ${enrolShots.length + 1} of ${total}`;
          say(enrolShots.length === 1 ? 'Good. Tilt your head very slightly for the next one.' : 'One more.');
        }
      });
      if ($('enrol-send')) $('enrol-send').addEventListener('click', async (e) => {
        const body = new FormData();
        enrolShots.slice(0, 3).forEach((b, i) => body.append(`photo${i + 1}`, b, `photo${i + 1}.jpg`));
        const r = await act(e.currentTarget, 'Sending…', () => api('/api/me/face/enroll', { method: 'POST', body }));
        if (r) {
          opts.face.profile = r.profile;
          toast(r.profile.status === 'approved' ? 'Face check-in is ready.' : 'Sent to HR. You can use face check-in once HR approves it.', 'ok');
          paint();
        } else {
          enrolShots.length = 0; paint();
        }
      });
      if ($('face-go')) $('face-go').addEventListener('click', async (e) => {
        if (!locationReady()) return;
        const button = e.currentTarget;
        button.disabled = true;
        try {
          say('Look straight at the camera…');
          await wait(700);
          const straight = await snap();
          let turned = null;
          if (opts.liveness) {
            say('Now turn your head slightly to one side');
            await wait(1800);
            turned = await snap();
          }
          say('Checking…');
          const body = new FormData();
          body.append('straight', straight, 'straight.jpg');
          if (turned) body.append('turned', turned, 'turned.jpg');
          Object.entries(locationPayload()).forEach(([k, v]) => body.append(k, v === null || v === undefined ? '' : String(v)));
          const r = await api('/api/me/check-in/face', { method: 'POST', body });
          done(r.today);
        } catch (error) { say(''); toast(error.message, 'error'); button.disabled = false; }
      });
      if ($('finger-support') && window.PublicKeyCredential && PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable) {
        PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable().then((ok) => {
          if (!ok) $('finger-support').textContent = 'This device does not report a fingerprint sensor (or Windows Hello is not set up). Use a phone or laptop that has one, or the camera.';
        }).catch(() => {});
      }
      if ($('finger-add')) $('finger-add').addEventListener('click', async (e) => {
        const button = e.currentTarget;
        button.disabled = true;
        try {
          const { publicKey } = await api('/api/me/biometric/register/options', { method: 'POST' });
          publicKey.challenge = b64u.toBuf(publicKey.challenge);
          publicKey.user.id = b64u.toBuf(publicKey.user.id);
          publicKey.excludeCredentials = (publicKey.excludeCredentials || []).map((c) => ({ ...c, id: b64u.toBuf(c.id) }));
          let cred;
          try { cred = await navigator.credentials.create({ publicKey }); } catch (error) { throw new Error(webauthnError(error)); }
          const r = await api('/api/me/biometric/register', { json: { credential: credentialJSON(cred), label: deviceLabel() } });
          opts.biometric.devices = r.devices;
          toast('Fingerprint check-in is set up on this device.', 'ok');
          paint();
        } catch (error) { toast(error.message, 'error'); button.disabled = false; }
      });
      dialog.querySelectorAll('[data-remove-device]').forEach((b) => b.addEventListener('click', async () => {
        const r = await act(b, 'Removing…', () => api(`/api/me/biometric/${b.dataset.removeDevice}`, { method: 'DELETE' }));
        if (r) { opts.biometric.devices = r.devices; paint(); }
      }));
      if ($('finger-go')) $('finger-go').addEventListener('click', async (e) => {
        if (!locationReady()) return;
        const button = e.currentTarget;
        button.disabled = true;
        try {
          const { publicKey } = await api('/api/me/check-in/biometric/options', { method: 'POST' });
          publicKey.challenge = b64u.toBuf(publicKey.challenge);
          publicKey.allowCredentials = (publicKey.allowCredentials || []).map((c) => ({ ...c, id: b64u.toBuf(c.id) }));
          let cred;
          try { cred = await navigator.credentials.get({ publicKey }); } catch (error) { throw new Error(webauthnError(error)); }
          const r = await api('/api/me/check-in/biometric', { json: { credential: credentialJSON(cred), location: locationPayload() } });
          done(r.today);
        } catch (error) { toast(error.message, 'error'); button.disabled = false; }
      });
      if ($('button-go')) $('button-go').addEventListener('click', async (e) => {
        if (!locationReady()) return;
        const r = await act(e.currentTarget, 'Checking in…', () => api('/api/me/attendance/check-in', { json: { location: locationPayload() } }));
        if (r) done(r.today);
      });
    }

    paint();
    dialog.showModal();
  }

  // ---------------------------------------------------------------- assistant
  function assistant() {
    view('Ask Kairoz', '/assistant', `
      <div class="chat"><div class="chat-log" id="log" aria-live="polite"></div>
        <form class="chat-input" id="chat-form"><input class="input" id="msg" placeholder="Ask about leave, payslips, policies, or ask me to raise a request…" autocomplete="off" maxlength="1000">
          <button class="btn" type="submit">Send</button></form></div>`);
    const log = document.getElementById('log');
    if (!chatHistory.length) {
      pushBot({ reply: `Hi ${me.full_name.split(' ')[0]}. Ask about leave, payslips, requests or policies. I ask before changing anything.`,
        suggestions: ['How many leaves do I have left?', 'Apply casual leave next Monday', 'Explain my last payslip', 'What is the reimbursement policy?', 'I need an employment certificate'] });
    } else chatHistory.forEach((m) => renderMsg(m));
    function renderMsg(m) {
      const node = document.createElement('div');
      node.className = `msg ${m.role}`;
      if (m.role === 'user') { node.textContent = m.text; log.appendChild(node); log.scrollTop = log.scrollHeight; return node; }
      const r = m.data;
      node.innerHTML = `<div>${esc(r.reply)}</div>${(r.cards || []).map((c) => {
        if (c.type === 'table') return `<table class="data"><thead><tr>${c.columns.map((x) => `<th>${esc(x)}</th>`).join('')}</tr></thead><tbody>${c.rows.map((row) => `<tr>${row.map((v) => `<td>${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
        if (c.type === 'list') return `<ul>${c.items.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`;
        if (c.type === 'link') return `<p style="margin:.5rem 0 0"><a href="${esc(c.href)}" target="_blank" rel="noopener">${esc(c.label)}</a></p>`;
        return '';
      }).join('')}${r.action && !m.done ? `<div class="action-card"><button class="btn small" data-confirm>${esc(r.action.label)}</button><button class="btn ghost small" data-cancel>Not now</button></div>` : ''}
      ${(r.suggestions || []).length ? `<div class="suggestions" style="margin-top:10px">${r.suggestions.map((s) => `<button type="button">${esc(s)}</button>`).join('')}</div>` : ''}`;
      node.querySelectorAll('.suggestions button').forEach((b) => b.addEventListener('click', () => send(b.textContent)));
      const ok = node.querySelector('[data-confirm]');
      if (ok) {
        ok.addEventListener('click', async () => {
          if (r.action.form) { newRequest(r.action.form, r.action.args || {}); return; }  // e.g. a claim needs its PDF bill
          const res = await act(ok, 'Working…', () => api('/api/me/assistant/confirm', { json: { action: r.action } }));
          m.done = true;
          node.querySelector('.action-card').remove();
          if (res) { pushBot({ reply: res.reply }); refreshBell(); }
        });
        node.querySelector('[data-cancel]').addEventListener('click', () => { m.done = true; node.querySelector('.action-card').remove(); pushBot({ reply: 'Okay, I have not changed anything.' }); });
      }
      log.appendChild(node);
      log.scrollTop = log.scrollHeight;
      return node;
    }
    function pushBot(data) { const m = { role: 'bot', data, text: data.reply }; chatHistory.push(m); renderMsg(m); }
    async function send(text) {
      text = (text || '').trim();
      if (!text) return;
      const m = { role: 'user', text };
      chatHistory.push(m);
      renderMsg(m);
      const typing = document.createElement('div');
      typing.className = 'msg bot typing';
      typing.innerHTML = '<i></i><i></i><i></i>';
      log.appendChild(typing);
      log.scrollTop = log.scrollHeight;
      try {
        const data = await api('/api/me/assistant', { json: { message: text, history: chatHistory.slice(-10).map((x) => ({ role: x.role, text: x.text })) } });
        typing.remove();
        pushBot(data);
      } catch (error) { typing.remove(); pushBot({ reply: error.message }); }
    }
    document.getElementById('chat-form').addEventListener('submit', (e) => { e.preventDefault(); const input = document.getElementById('msg'); send(input.value); input.value = ''; });
    document.getElementById('msg').focus();
    if (pendingQuestion) { const q = pendingQuestion; pendingQuestion = ''; send(q); }
  }

  // ---------------------------------------------------------------- leave
  async function leave() {
    loading('Leave', '/leave');
    const d = await api('/api/me/leave');
    view('Leave', '/leave', `
      <div class="balance-grid">${d.balances.map((b) => `<div class="balance"><span class="faint">${esc(b.name)}</span><b class="num">${fmt(b.available)}</b>
        <span class="faint">of ${fmt(b.entitled)}${b.pending ? `, ${fmt(b.pending)} pending` : ''}</span>
        <div class="meter"><i style="width:${b.entitled ? Math.max(0, Math.min(100, (b.available / b.entitled) * 100)) : 0}%"></i></div></div>`).join('')}</div>
      <div class="grid-2">
        <form class="panel stack" id="leave-form" novalidate><h3>Apply for leave</h3>
          <label class="field">Leave type<select class="input" name="leave_type">${d.types.map((t) => `<option value="${esc(t.code)}">${esc(t.name)}</option>`).join('')}</select></label>
          <p class="faint" id="type-desc" style="margin:-6px 0 0"></p>
          <div class="two"><label class="field">From<input class="input" type="date" name="start_date" required></label><label class="field">To<input class="input" type="date" name="end_date"></label></div>
          <label class="check"><input type="checkbox" name="half_day"> Half day</label>
          <label class="field">Reason<textarea class="input" name="reason" rows="2" maxlength="500"></textarea></label>
          <div id="eligibility"></div>
          <div class="row"><button class="btn" type="submit" id="apply-btn" disabled>Apply</button><span class="faint">Goes to ${esc(me.employee ? 'your reporting manager' : 'HR')} for approval.</span></div></form>
        <div class="panel"><h3>Holidays</h3>${table([{ label: 'Date', render: (h) => date(h.holiday_date) }, { label: 'Holiday', render: (h) => esc(h.name) }],
          d.holidays.filter((h) => h.holiday_date >= new Date().toISOString().slice(0, 10)).slice(0, 8), { empty: 'No holidays published.' })}</div></div>
      <div class="panel"><h3>My requests</h3>${table([
        { label: 'Type', render: (r) => esc(r.leave_name) }, { label: 'Dates', render: (r) => `${date(r.start_date)}${r.end_date !== r.start_date ? ` – ${date(r.end_date)}` : ''}` },
        { label: 'Days', cls: 'n', render: (r) => fmt(r.days) }, { label: 'Approver', render: (r) => esc(r.approver_name || 'HR') },
        { label: 'Status', render: (r) => pill(r.status) + (r.decision_note ? `<div class="faint">${esc(r.decision_note)}</div>` : '') },
        { label: '', render: (r) => (['pending', 'approved'].includes(r.status) && r.start_date > new Date().toISOString().slice(0, 10) ? `<button class="btn ghost small" data-cancel="${r.id}">Cancel</button>` : '') },
      ], d.requests, { empty: 'You have not applied for leave yet.' })}</div>`);
    const form = document.getElementById('leave-form');
    const desc = () => { const t = d.types.find((x) => x.code === form.leave_type.value); document.getElementById('type-desc').textContent = t ? t.description : ''; };
    desc();
    let lastCheck = null;
    const check = async () => {
      const data = H.formObject(form);
      if (!data.start_date) { document.getElementById('eligibility').innerHTML = ''; document.getElementById('apply-btn').disabled = true; return; }
      try {
        lastCheck = await api('/api/me/leave/check', { json: data });
        document.getElementById('eligibility').innerHTML = lastCheck.eligible
          ? `<div class="eligibility ok">${fmt(lastCheck.days)} working day(s). You will have ${fmt(lastCheck.balance.available - lastCheck.days)} left.</div>`
          : `<div class="eligibility no"><b>Not eligible yet</b><ul>${lastCheck.problems.map((p) => `<li>${esc(p)}</li>`).join('')}</ul></div>`;
        document.getElementById('apply-btn').disabled = !lastCheck.eligible;
      } catch (error) { toast(error.message, 'error'); }
    };
    form.addEventListener('change', (e) => { if (e.target.name === 'leave_type') desc(); if (e.target.name === 'start_date' && !form.end_date.value) form.end_date.value = form.start_date.value; check(); });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const r = await act(document.getElementById('apply-btn'), 'Applying…', () => api('/api/me/leave', { json: H.formObject(form) }), 'Leave request sent for approval.');
      if (r) leave();
    });
    content.querySelectorAll('[data-cancel]').forEach((b) => b.addEventListener('click', async () => {
      if (!(await confirmDialog('Cancel this leave?', 'Your manager will see it as cancelled.', 'Cancel leave', 'Keep it'))) return;
      const r = await act(b, 'Cancelling…', () => api(`/api/me/leave/${b.dataset.cancel}/cancel`, { method: 'POST' }), 'Leave cancelled.');
      if (r) leave();
    }));
  }

  // ---------------------------------------------------------------- attendance
  let calMonth = null;
  async function attendance() {
    loading('Attendance', '/attendance');
    const now = new Date();
    calMonth = calMonth || { year: now.getFullYear(), month: now.getMonth() + 1 };
    const d = await api(`/api/me/attendance?year=${calMonth.year}&month=${calMonth.month}`);
    const first = new Date(calMonth.year, calMonth.month - 1, 1);
    const pad = (first.getDay() + 6) % 7;
    const todayIso = new Date().toISOString().slice(0, 10);
    const s = d.summary;
    view('Attendance', '/attendance', `
      <div class="kpis">${[['Present', s.present], ['Late', s.late], ['Half day', s.half_day], ['Planned Leave', s.planned_leave], ['Unplanned Leave', s.unplanned_leave], ['LWP', s.lwp], ['Holidays', s.holiday]].map(([k, v]) => `<div class="kpi"><b>${v}</b><span>${k}</span></div>`).join('')}</div>
      <p class="faint" style="margin:-4px 0 14px">Unplanned Leave is a working day with no check-in and no approved leave: it is taken from Casual Leave, then Earned Leave. With no balance left it becomes LWP (leave without pay) and is deducted from salary. Missed a check-in? Request a correction.</p>
      <div class="panel"><div class="spread"><div class="row"><button class="btn ghost small" id="prev">Previous</button>
          <h3>${first.toLocaleDateString(H.locale, { month: 'long', year: 'numeric' })}</h3><button class="btn ghost small" id="next">Next</button></div>
        <button class="btn ghost small" id="correct">Request a correction</button></div>
        <div class="calendar" style="margin-top:14px">${['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((x) => `<div class="dow">${x}</div>`).join('')}
          ${'<div></div>'.repeat(pad)}${d.days.map((x) => `<div class="day ${x.status} ${x.date === todayIso ? 'today' : ''}" title="${esc(STATUS_LABELS[x.status] || label(x.status))}${x.holiday ? `: ${esc(x.holiday)}` : ''}${x.note && ['unplanned_leave', 'lwp', 'planned_leave'].includes(x.status) ? ` – ${esc(x.note)}` : ''}">
            <b>${Number(x.date.slice(8))}</b><small>${x.check_in ? `${time(x.check_in)}${x.check_out ? `–${time(x.check_out)}` : ''}` : x.holiday ? esc(x.holiday) : ['weekend', 'upcoming', 'not_joined', 'not_recorded'].includes(x.status) ? '' : esc(STATUS_LABELS[x.status] || label(x.status))}</small></div>`).join('')}</div></div>`);
    document.getElementById('prev').addEventListener('click', () => { calMonth.month -= 1; if (calMonth.month < 1) { calMonth.month = 12; calMonth.year -= 1; } attendance(); });
    document.getElementById('next').addEventListener('click', () => { calMonth.month += 1; if (calMonth.month > 12) { calMonth.month = 1; calMonth.year += 1; } attendance(); });
    document.getElementById('correct').addEventListener('click', () => newRequest('attendance_correction'));
  }

  // ---------------------------------------------------------------- payslips
  async function payslips() {
    loading('Payslips', '/payslips');
    const d = await api('/api/me/payslips');
    const st = d.structure;
    view('Payslips', '/payslips', `
      ${st ? `<div class="panel"><h3>Salary structure</h3><p class="muted">Annual CTC <b>${money(st.annual_ctc)}</b>, effective ${date(st.effective_from)}</p>
        <div class="kpis">${[['Basic', st.components.basic], ['HRA', st.components.hra], ['Special allowance', st.components.special_allowance], ['Employer PF', st.components.employer_pf]].map(([k, v]) => `<div class="kpi"><b class="num" style="font-size:1.35rem">${money(v)}</b><span>${k} / month</span></div>`).join('')}</div></div>` : ''}
      <div class="panel"><h3>Payslips</h3>${d.payslips.length ? d.payslips.map((p) => `<details class="policy" style="margin-top:10px"><summary><span>${new Date(`${p.period}-01`).toLocaleDateString(H.locale, { month: 'long', year: 'numeric' })}</span>
          <span class="row"><b class="num">${money(p.net_pay)}</b><a href="/api/me/payslips/${p.id}/view" target="_blank" rel="noopener">Open</a></span></summary>
          <div><div class="grid-2"><div><h4>Earnings</h4>${Object.entries(p.earnings).map(([k, v]) => `<div class="spread"><span>${esc(k)}</span><span class="num">${money(v)}</span></div>`).join('')}</div>
            <div><h4>Deductions</h4>${Object.entries(p.deductions).map(([k, v]) => `<div class="spread"><span>${esc(k)}</span><span class="num">${money(v)}</span></div>`).join('') || '<span class="faint">None</span>'}</div></div>
            <h4 style="margin-top:12px">Explained</h4><ul>${p.explanation.map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div></details>`).join('') : '<div class="empty">No payslips yet.</div>'}</div>`);
  }

  // ---------------------------------------------------------------- requests
  let requestMeta = null;
  async function requests() {
    loading('Helpdesk', '/requests');
    const d = await api('/api/me/requests');
    requestMeta = d;
    view('Helpdesk', '/requests', `
      <div class="row">${Object.entries(d.kinds).map(([k, v]) => `<button class="btn ${k === 'ticket' ? '' : 'ghost'} small" data-new="${k}">${esc(v)}</button>`).join('')}</div>
      <div class="panel">${table([
        { label: 'Ref', render: (r) => `<b>${esc(r.ref)}</b>` }, { label: 'Desk', render: (r) => esc(r.desk || '') }, { label: 'Type', render: (r) => esc(r.kind_label) },
        { label: 'Subject', render: (r) => esc(r.subject) }, { label: 'Amount', cls: 'n', render: (r) => (r.amount ? money(r.amount) : '') },
        { label: 'Status', render: (r) => pill(r.status) }, { label: 'Updated', render: (r) => date(r.updated_at) },
      ], d.requests, { empty: 'No requests yet.', onClick: (r) => { window.location.hash = `#/requests/${r.id}`; } })}</div>`);
    content.querySelectorAll('[data-new]').forEach((b) => b.addEventListener('click', () => newRequest(b.dataset.new)));
  }

  // "IT: Laptop & hardware" -> grouped under the IT desk.
  function ticketOptions(list, selected) {
    const groups = {};
    (list || []).forEach((value) => { const [desk, topic] = value.includes(':') ? value.split(/:\s*/, 2) : ['HR', value]; (groups[desk] = groups[desk] || []).push([value, topic]); });
    return Object.entries(groups).map(([desk, items]) => `<optgroup label="${esc(H.t(desk))}">${items.map(([v, t]) => `<option value="${esc(v)}" ${v === selected ? 'selected' : ''}>${esc(t)}</option>`).join('')}</optgroup>`).join('');
  }

  async function newRequest(kind, prefill = {}) {
    const meta = requestMeta || (await api('/api/me/requests'));
    requestMeta = meta;
    const kinds = {
      ticket: `<label class="field">Desk and topic<select class="input" name="category">${ticketOptions(meta.ticket_categories, prefill.category)}</select></label>
        <label class="field">Subject<input class="input" name="subject" required maxlength="200"></label><label class="field">Details<textarea class="input" name="description" rows="4"></textarea></label>`,
      reimbursement: `<div class="two"><label class="field">Category<select class="input" name="category">${options(meta.reimbursement_categories, prefill.category)}</select></label>
        <label class="field">Amount (₹)<input class="input" name="amount" type="number" min="1" step="0.01" required value="${esc(prefill.amount || '')}"></label></div>
        <label class="field">Description<textarea class="input" name="description" rows="3">${esc(prefill.description || '')}</textarea></label>
        <label class="bill-drop" id="bill-drop"><input name="attachment" type="file" accept="application/pdf,.pdf" required>
          <span class="bill-icon" aria-hidden="true">PDF</span><span><b id="bill-name">Attach the bill</b><span class="hint">Required. PDF only, up to 5 MB. No bill, no request.</span></span></label>`,
      document: `<label class="field">Document<select class="input" name="category">${options(meta.document_types)}</select></label><label class="field">Purpose<textarea class="input" name="description" rows="2"></textarea></label>`,
      attendance_correction: `<div class="three"><label class="field">Date<input class="input" type="date" name="work_date" required max="${new Date().toISOString().slice(0, 10)}"></label>
        <label class="field">Check-in<input class="input" type="time" name="check_in_time" required value="09:30"></label><label class="field">Check-out<input class="input" type="time" name="check_out_time" value="18:30"></label></div>
        <label class="field">Reason<textarea class="input" name="description" rows="2"></textarea></label>`,
      exit: `<p class="muted">Your resignation goes to HR, who confirm your last working day. Notice period: 60 days (15 during probation).</p>
        <label class="field">Proposed last working day<input class="input" type="date" name="last_working_day" required></label><label class="field">Reason (optional)<textarea class="input" name="description" rows="3"></textarea></label>`,
    };
    const dialog = formDialog(meta.kinds[kind], `<input type="hidden" name="kind" value="${kind}">${kinds[kind]}`, kind === 'exit' ? 'Submit resignation' : 'Submit', async (_, form) => {
      if (kind === 'reimbursement') {
        const bill = form.querySelector('input[name=attachment]').files[0];
        if (!bill) throw new Error('Attach the bill as a PDF. Reimbursement requests need a bill.');
        if (!/\.pdf$/i.test(bill.name) || (bill.type && bill.type !== 'application/pdf')) throw new Error('The bill must be a PDF file. Other formats are not accepted.');
        if (bill.size > 5 * 1024 * 1024) throw new Error('Attachments must be 5 MB or smaller.');
      }
      const r = await api('/api/me/requests', { method: 'POST', body: new FormData(form) });
      toast(`${r.request.ref} sent to the ${r.request.desk || 'HR'} desk.`, 'ok');
      if (window.location.hash.startsWith('#/requests')) requests();
      return true;
    });
    const drop = dialog.querySelector('#bill-drop');
    if (drop) {
      drop.querySelector('input').addEventListener('change', (e) => {
        const file = e.target.files[0];
        const ok = file && /\.pdf$/i.test(file.name) && (!file.type || file.type === 'application/pdf') && file.size <= 5 * 1024 * 1024;
        drop.classList.toggle('done', Boolean(ok));
        drop.classList.toggle('bad', Boolean(file && !ok));
        dialog.querySelector('#bill-name').textContent = file ? `${file.name} (${Math.max(1, Math.round(file.size / 1024))} KB)` : 'Attach the bill';
        if (file && !ok) toast('The bill must be a PDF file. Other formats are not accepted.', 'error');
      });
    }
  }

  async function requestDetail({ id }) {
    loading('Helpdesk', '/requests');
    const { request: r } = await api(`/api/me/requests/${id}`);
    view(`${r.ref}`, '/requests', `<div class="panel stack"><div class="spread"><div><h2>${esc(r.subject)}</h2><p class="muted" style="margin:.3rem 0 0">${esc(r.kind_label)} – raised ${date(r.created_at, true)}</p></div>${pill(r.status)}</div>
      ${r.description ? `<p style="white-space:pre-wrap">${esc(r.description)}</p>` : ''}
      <dl class="kv"><dt>Desk</dt><dd>${esc(r.desk || '')}</dd>${r.category ? `<dt>Category</dt><dd>${esc(r.category)}</dd>` : ''}${r.amount ? `<dt>Amount</dt><dd>${money(r.amount)}</dd>` : ''}
        ${r.attachment_key ? `<dt>${r.kind === 'reimbursement' ? 'Bill' : 'Attachment'}</dt><dd><a href="/api/me/requests/${r.id}/attachment" target="_blank" rel="noopener">Open (PDF)</a></dd>` : ''}
        ${Object.entries(r.payload || {}).map(([k, v]) => `<dt>${esc(label(k))}</dt><dd>${esc(v)}</dd>`).join('')}${r.resolution ? `<dt>HR response</dt><dd>${esc(r.resolution)}</dd>` : ''}</dl>
      <h3>Conversation</h3><div class="transcript">${r.comments.map((c) => `<article><b>${esc(c.author)}</b> <span class="faint">${date(c.created_at, true)}</span><p>${esc(c.body)}</p></article>`).join('') || '<span class="faint">No messages yet.</span>'}</div>
      ${['open', 'in_progress'].includes(r.status) ? `<form class="row" id="comment-form"><input class="input" name="body" placeholder="Add a message for HR" style="flex:1" maxlength="2000"><button class="btn">Send</button></form>` : ''}
      <div class="row"><a class="btn ghost" href="#/requests">Back to helpdesk</a>${r.status === 'open' ? '<button class="btn ghost" id="cancel-req">Cancel request</button>' : ''}</div></div>`);
    const form = document.getElementById('comment-form');
    if (form) form.addEventListener('submit', async (e) => { e.preventDefault(); const r2 = await act(form.querySelector('button'), 'Sending…', () => api(`/api/me/requests/${id}/comments`, { json: H.formObject(form) })); if (r2) requestDetail({ id }); });
    const c = document.getElementById('cancel-req');
    if (c) c.addEventListener('click', async () => { if (await confirmDialog('Cancel this request?', 'HR will no longer act on it.', 'Cancel request', 'Keep it')) { const r2 = await act(c, 'Cancelling…', () => api(`/api/me/requests/${id}/cancel`, { method: 'POST' })); if (r2) requestDetail({ id }); } });
  }

  // ---------------------------------------------------------------- profile, documents, policies, growth
  async function profile(_, __, reveal = false) {
    loading('Profile', '/profile');
    const { profile: p } = await api(`/api/me/profile${reveal ? '?reveal=true' : ''}`);
    const list = (items, fn) => (items || []).map(fn).join('') || '<span class="faint">None</span>';
    view('Profile', '/profile', `<div class="grid-2">
      <div class="panel stack"><div class="spread"><h3>Employment</h3>${pill(p.status)}</div><dl class="kv">
        <dt>Employee ID</dt><dd>${esc(p.employee_code)}</dd><dt>User ID</dt><dd>${esc(p.user_id)}</dd><dt>Designation</dt><dd>${esc(p.designation)}</dd>
        <dt>Department</dt><dd>${esc(p.department || '–')}</dd><dt>Reporting manager</dt><dd>${esc(p.manager_name || 'HR')}</dd><dt>Joined</dt><dd>${date(p.date_of_joining)}</dd>
        <dt>Employment type</dt><dd>${esc(p.employment_type)}</dd><dt>Location</dt><dd>${esc(p.work_location || '–')}</dd>
        ${p.status === 'probation' ? `<dt>Probation ends</dt><dd>${date(p.probation_end)}</dd>` : ''}</dl>
        <h3>Bank and tax</h3><dl class="kv"><dt>PAN</dt><dd>${esc(p.pan_number || '–')}</dd><dt>Bank account</dt><dd>${esc(p.bank_account_number || '–')}</dd><dt>IFSC</dt><dd>${esc(p.bank_ifsc || '–')}</dd></dl>
        ${reveal ? '' : '<button class="btn ghost small" id="reveal" style="justify-self:start">Show full details</button>'}<p class="faint" style="margin:0">To change bank or tax details, raise a Finance & Payroll ticket.</p></div>
      <form class="panel stack" id="self-form"><h3>Personal details you can edit</h3>
        <div class="two"><label class="field">Phone<input class="input" name="phone" value="${esc(p.phone)}"></label><label class="field">Blood group<input class="input" name="blood_group" value="${esc(p.blood_group)}"></label></div>
        <label class="field">Address<input class="input" name="address" value="${esc(p.address)}"></label>
        <div class="two"><label class="field">Emergency contact<input class="input" name="emergency_contact_name" value="${esc(p.emergency_contact_name)}"></label><label class="field">Emergency phone<input class="input" name="emergency_contact_phone" value="${esc(p.emergency_contact_phone)}"></label></div>
        <label class="field">LinkedIn<input class="input" name="linkedin" value="${esc(p.linkedin)}"></label>
        <label class="field">Skills <span class="hint">comma separated</span><textarea class="input" name="skills" rows="3">${esc((p.skills || []).join(', '))}</textarea></label>
        <button class="btn" style="justify-self:start">Save changes</button></form></div>
      <div class="grid-2"><div class="panel"><h3>Education</h3><ul class="notice-list">${list(p.education, (e) => `<li><b>${esc(e.degree)}</b><div class="muted">${esc(e.institution)} ${esc(e.year)} ${esc(e.score)}</div></li>`)}</ul></div>
        <div class="panel"><h3>Experience before Kairoz</h3><ul class="notice-list">${list(p.experience, (e) => `<li><b>${esc(e.title)}</b><div class="muted">${esc(e.company)} ${esc(e.period)}</div></li>`)}</ul></div></div>`);
    const r = document.getElementById('reveal');
    if (r) r.addEventListener('click', () => profile(null, null, true));
    const form = document.getElementById('self-form');
    form.addEventListener('submit', async (e) => { e.preventDefault(); const res = await act(form.querySelector('button'), 'Saving…', () => api('/api/me/profile', { method: 'PUT', json: H.formObject(form) }), 'Profile updated.'); if (res) profile(); });
  }

  async function documents() {
    loading('Documents', '/documents');
    const d = await api('/api/me/documents');
    view('Documents', '/documents', `<div class="panel"><div class="spread"><h3>My documents</h3><button class="btn small" id="req-doc">Request a document</button></div>
      ${table([{ label: 'Document', render: (x) => `<b>${esc(x.title)}</b>` }, { label: 'Issued', render: (x) => date(x.created_at) },
        { label: '', render: (x) => `<a href="/api/me/documents/${x.id}" target="_blank" rel="noopener">Open</a>` }], d.documents, { empty: 'No documents yet.' })}</div>`);
    document.getElementById('req-doc').addEventListener('click', () => newRequest('document'));
  }

  async function policies() {
    loading('Policies', '/policies');
    const d = await api('/api/me/policies');
    const todo = d.policies.filter((p) => !p.acknowledged).length;
    view('Policies', '/policies', `${todo ? `<div class="banner warn"><div><b>${todo} polic${todo === 1 ? 'y' : 'ies'} to acknowledge</b><p>Open each one, read it and press I have read this.</p></div></div>` : ''}
      <div class="stack">${d.policies.map((p) => `<details class="policy"><summary><span>${esc(p.title)}</span><span class="row">${p.acknowledged ? pill('ok', 'Acknowledged') : pill('pending', 'To read')}<span class="faint">${esc(p.category)} · updated ${date(p.updated_at)}</span></span></summary>
        <div>${esc(p.body)}${p.acknowledged ? '' : `<p style="margin-top:12px"><button class="btn small" data-ack="${p.id}">I have read this</button></p>`}</div></details>`).join('')}</div>
      <p class="faint"><a href="#/assistant">Ask Kairoz</a> about anything the policies do not answer.</p>`);
    content.querySelectorAll('[data-ack]').forEach((b) => b.addEventListener('click', async () => {
      const r = await act(b, 'Saving…', () => api(`/api/me/policies/${b.dataset.ack}/acknowledge`, { method: 'POST' }), 'Thanks. Acknowledged.');
      if (r) policies();
    }));
  }

  async function announcements() {
    loading('Announcements', '/announcements');
    const d = await api('/api/me/announcements');
    view('Announcements', '/announcements', `<div class="stack">${d.announcements.map((a) => `<div class="panel"><div class="spread"><h3>${esc(a.title)}</h3><span class="row">${a.pinned ? pill('info', 'Pinned') : ''}<span class="faint">${esc(a.category)} · ${date(a.created_at)}</span></span></div>
      ${a.body ? `<p style="white-space:pre-line;margin:.6rem 0 0">${esc(a.body)}</p>` : ''}<p class="faint" style="margin:.6rem 0 0">${esc(a.posted_by)}</p></div>`).join('') || '<div class="empty">No announcements.</div>'}</div>`);
  }


  async function orgView() {
    loading('Org view', '/org');
    const d = await api('/api/me/org');
    view('Org view', '/org', `<div class="panel">${H.orgTree(d.people, d.me)}</div>`);
  }

  async function growth() {
    loading('Growth', '/growth');
    const d = await api('/api/me/growth');
    const g = d.skill_gap;
    view('Growth', '/growth', `<div class="grid-2">
      <div class="panel stack"><h3>Skills for your role${g.role ? ` (${esc(g.role)})` : ''}</h3>
        ${g.role ? `${bars([{ label: 'Role skill coverage', value: g.coverage, text: `${g.coverage}%` }])}
          <div><b>You have</b><div class="chips">${(g.matched || []).map((s) => `<span class="chip hit">${esc(s)}</span>`).join('') || '<span class="faint">None yet</span>'}</div></div>
          <div><b>To build</b><div class="chips">${(g.missing || []).map((s) => `<span class="chip miss">${esc(s)}</span>`).join('') || '<span class="faint">You cover every skill for your role.</span>'}</div></div>
          ${g.recommendations.length ? `<ul>${g.recommendations.map((r) => `<li><b>${esc(r.skill)}</b>: ${esc(r.suggestion)}</li>`).join('')}</ul>` : ''}` : '<p class="muted">Your role has no skill profile yet. Add your skills on your profile.</p>'}</div>
      <div class="panel stack"><h3>Internal opportunities</h3>${d.internal_roles.length ? d.internal_roles.map((r) => `<div class="spread"><div><b>${esc(r.title)}</b><div class="faint">${esc(r.department)} – missing: ${esc(r.missing.join(', ') || 'none')}</div></div>${pill(r.coverage >= 70 ? 'ok' : 'wait', `${r.coverage}% match`)}</div>`).join('') : '<p class="muted">No open roles match your skills closely yet.</p>'}
        <p class="faint" style="margin:0">Interested in a move? Raise an HR ticket so HR can discuss it with you and your manager.</p></div></div>
      <div class="panel"><h3>Performance check-ins</h3>${table([{ label: 'Period', render: (r) => esc(r.period_label) }, { label: 'Rating', render: (r) => `<b>${fmt(r.rating)}</b> / 5` },
        { label: 'Notes', render: (r) => esc(r.notes) }, { label: 'Date', render: (r) => date(r.created_at) }], d.reviews, { empty: 'Your 3-month check-in will appear here.' })}</div>`);
  }

  // ---------------------------------------------------------------- team (managers)
  async function team() {
    loading('My team', '/team');
    const d = await api('/api/me/team');
    view('My team', '/team', `
      <div class="panel"><h3>Leave waiting for you</h3>${table([
        { label: 'Employee', render: (r) => `<b>${esc(r.employee_name)}</b>` }, { label: 'Type', render: (r) => esc(r.leave_name) },
        { label: 'Dates', render: (r) => `${date(r.start_date)}${r.end_date !== r.start_date ? ` – ${date(r.end_date)}` : ''}` }, { label: 'Days', cls: 'n', render: (r) => fmt(r.days) },
        { label: 'Reason', render: (r) => esc(r.reason) },
        { label: '', render: (r) => `<div class="row"><button class="btn mint small" data-approve="${r.id}">Approve</button><button class="btn ghost small" data-reject="${r.id}">Reject</button></div>` },
      ], d.pending, { empty: 'No leave requests waiting.' })}</div>
      <div class="panel"><h3>Timesheets waiting for you</h3>${table([
        { label: 'Employee', render: (t) => `<b>${esc(t.full_name)}</b><div class="faint">${esc(t.employee_code)}</div>` }, { label: 'Week of', render: (t) => date(t.week_start) },
        { label: 'Hours', cls: 'n', render: (t) => fmt(t.total_hours) },
        { label: 'Work', render: (t) => (t.entries || []).map((e) => `${esc(e.project)}: ${fmt(e.hours.reduce((a, b) => a + b, 0))} h`).join('<br>') },
        { label: '', render: (t) => `<div class="row"><button class="btn mint small" data-ts-ok="${t.id}">Approve</button><button class="btn ghost small" data-ts-back="${t.id}">Send back</button></div>` },
      ], d.timesheets || [], { empty: 'No timesheets waiting.' })}</div>
      <div class="panel"><h3>Direct reports</h3>${table([
        { label: 'Name', render: (r) => `<b>${esc(r.full_name)}</b><div class="faint">${esc(r.employee_code)}</div>` }, { label: 'Designation', render: (r) => esc(r.designation) },
        { label: 'Today', render: (r) => pill(r.today) }, { label: 'Joined', render: (r) => date(r.date_of_joining) },
        { label: 'Latest review', render: (r) => (r.reviews[0] ? `${fmt(r.reviews[0].rating)}/5 (${esc(r.reviews[0].period_label)})` : '–') },
        { label: '', render: (r) => `<button class="btn ghost small" data-review="${r.id}" data-name="${esc(r.full_name)}">Add review</button>` },
      ], d.reports)}
        ${d.due_reviews.length ? `<p class="faint" style="margin-top:12px">Check-ins due: ${d.due_reviews.map((x) => `${esc(x.full_name)} (${esc(x.period_label)}, ${date(x.due_on)})`).join('; ')}</p>` : ''}</div>`);
    const decide = (id, approve, b) => formDialog(approve ? 'Approve leave' : 'Reject leave', '<label class="field">Note (optional)<textarea class="input" name="note" rows="2"></textarea></label>',
      approve ? 'Approve' : 'Reject', async (data) => { await api(`/api/me/team/leave/${id}/decision`, { json: { approve, note: data.note } }); toast(approve ? 'Approved.' : 'Rejected.', 'ok'); team(); return true; });
    content.querySelectorAll('[data-approve]').forEach((b) => b.addEventListener('click', () => decide(b.dataset.approve, true, b)));
    content.querySelectorAll('[data-reject]').forEach((b) => b.addEventListener('click', () => decide(b.dataset.reject, false, b)));
    content.querySelectorAll('[data-review]').forEach((b) => b.addEventListener('click', () => reviewDialog(b.dataset.review, b.dataset.name, `/api/me/team/${b.dataset.review}/reviews`, team)));
    content.querySelectorAll('[data-ts-ok]').forEach((b) => b.addEventListener('click', async () => { const r = await act(b, 'Approving…', () => api(`/api/me/team/timesheets/${b.dataset.tsOk}/decision`, { json: { approve: true } }), 'Timesheet approved.'); if (r) team(); }));
    content.querySelectorAll('[data-ts-back]').forEach((b) => b.addEventListener('click', () => formDialog('Send timesheet back', '<label class="field">What needs to change?<textarea class="input" name="comment" rows="3" required></textarea></label>', 'Send back', async (data) => {
      await api(`/api/me/team/timesheets/${b.dataset.tsBack}/decision`, { json: { approve: false, comment: data.comment } }); toast('Sent back.', 'ok'); team(); return true;
    })));
  }

  // ---------------------------------------------------------------- timesheet
  let tsWeek = '';
  const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const shiftWeek = (iso, days) => { const d = new Date(`${iso}T00:00:00`); d.setDate(d.getDate() + days); return isoDay(d); };

  async function timesheet() {
    loading('Timesheet', '/timesheet');
    const d = await api(`/api/me/timesheets${tsWeek ? `?week=${tsWeek}` : ''}`);
    tsWeek = d.week_start;
    const t = d.timesheet;
    const locked = t.status === 'submitted' || t.status === 'approved';
    const rows = (t.entries && t.entries.length ? t.entries : [{ project: '', task: '', hours: [0, 0, 0, 0, 0, 0, 0] }]);
    const days = d.days.map((iso) => new Date(`${iso}T00:00:00`));
    const fmtDay = (x) => x.toLocaleDateString(H.locale, { day: 'numeric', month: 'short' });
    const rowHtml = (r) => `<tr>
      <td><input class="input" name="project" list="ts-projects" value="${esc(r.project)}" placeholder="Project" ${locked ? 'disabled' : ''}></td>
      <td><input class="input" name="task" value="${esc(r.task)}" placeholder="What you worked on" ${locked ? 'disabled' : ''}></td>
      ${r.hours.map((h, i) => `<td class="h ${i > 4 ? 'weekend' : ''}"><input class="input" type="number" min="0" max="24" step="0.5" name="h${i}" value="${h || ''}" ${locked ? 'disabled' : ''}></td>`).join('')}
      <td class="n row-total"></td><td>${locked ? '' : `<button type="button" class="btn link small" data-remove aria-label="Remove row">✕</button>`}</td></tr>`;
    view('Timesheet', '/timesheet', `
      <div class="panel stack">
        <div class="ts-head">
          <div class="week-nav"><button class="icon-btn" id="ts-prev" aria-label="Previous week">${H.icon('chevron').replace('<svg', '<svg style="transform:scaleX(-1)"')}</button>
            <b>${fmtDay(days[0])} – ${fmtDay(days[6])} ${days[6].getFullYear()}</b>
            <button class="icon-btn" id="ts-next" aria-label="Next week">${H.icon('chevron')}</button><button class="btn ghost small" id="ts-today">This week</button></div>
          <div class="row">${tsPill(t.status)}<b><span id="ts-total">0</span> h</b></div>
        </div>
        ${t.status === 'rejected' ? `<div class="banner bad"><div><b>Sent back by ${esc(t.decided_by || 'your manager')}</b><p>${esc(t.comment)}</p></div></div>` : ''}
        ${t.status === 'approved' ? `<div class="banner"><div><b>Approved by ${esc(t.decided_by || '')}</b>${t.comment ? `<p>${esc(t.comment)}</p>` : ''}</div></div>` : ''}
        <div class="ts-wrap"><table class="ts-table" id="ts-table"><thead><tr><th style="min-width:150px">Project</th><th style="min-width:200px">Task</th>
          ${days.map((x, i) => `<th class="${i > 4 ? 'weekend' : ''}">${DAY_NAMES[i]}<small>${x.getDate()}</small></th>`).join('')}<th>Total</th><th></th></tr></thead>
          <tbody>${rows.map(rowHtml).join('')}</tbody>
          <tfoot><tr><td colspan="2">Total</td>${days.map((_, i) => `<td class="${i > 4 ? 'weekend' : ''}" data-day="${i}">0</td>`).join('')}<td id="ts-grand">0</td><td></td></tr>
            <tr class="att"><td colspan="2">Attendance hours (check-in to check-out)</td>${d.attendance_hours.map((h) => `<td>${h == null ? '–' : fmt(h)}</td>`).join('')}<td></td><td></td></tr></tfoot></table></div>
        <datalist id="ts-projects">${d.projects.map((x) => `<option value="${esc(x)}">`).join('')}</datalist>
        ${locked ? '' : `<div class="spread"><button class="btn ghost" id="ts-add">Add row</button><div class="row"><button class="btn ghost" id="ts-save">Save draft</button><button class="btn" id="ts-submit">Submit for approval</button></div></div>`}
      </div>
      <div class="panel"><h3>Recent weeks</h3>${table([{ label: 'Week of', render: (h) => date(h.week_start) }, { label: 'Hours', cls: 'n', render: (h) => fmt(h.total_hours) },
        { label: 'Status', render: (h) => tsPill(h.status) }, { label: 'Note', render: (h) => esc(h.comment || '') },
        { label: '', render: (h) => `<a href="#/timesheet" data-week="${h.week_start}">Open</a>` }], d.history, { empty: 'No timesheets yet.' })}</div>`);
    const tbody = content.querySelector('#ts-table tbody');
    const collect = () => [...tbody.querySelectorAll('tr')].map((tr) => ({
      project: tr.querySelector('[name=project]').value.trim(), task: tr.querySelector('[name=task]').value.trim(),
      hours: [0, 1, 2, 3, 4, 5, 6].map((i) => Number(tr.querySelector(`[name=h${i}]`).value || 0)) }));
    const totals = () => {
      const entries = collect();
      let grand = 0;
      tbody.querySelectorAll('tr').forEach((tr, i) => { const sum = entries[i].hours.reduce((a, b) => a + b, 0); tr.querySelector('.row-total').textContent = fmt(sum); grand += sum; });
      content.querySelectorAll('[data-day]').forEach((td) => { const i = Number(td.dataset.day); td.textContent = fmt(entries.reduce((a, r) => a + r.hours[i], 0)); });
      content.querySelector('#ts-grand').textContent = fmt(grand);
      content.querySelector('#ts-total').textContent = fmt(grand);
    };
    const wireRow = (tr) => tr.querySelector('[data-remove]')?.addEventListener('click', () => { if (tbody.rows.length > 1) tr.remove(); else tr.querySelectorAll('input').forEach((x) => { x.value = ''; }); totals(); });
    tbody.querySelectorAll('tr').forEach(wireRow);
    tbody.addEventListener('input', totals);
    totals();
    document.getElementById('ts-prev').addEventListener('click', () => { tsWeek = shiftWeek(tsWeek, -7); timesheet(); });
    document.getElementById('ts-next').addEventListener('click', () => { tsWeek = shiftWeek(tsWeek, 7); timesheet(); });
    document.getElementById('ts-today').addEventListener('click', () => { tsWeek = ''; timesheet(); });
    content.querySelectorAll('[data-week]').forEach((a) => a.addEventListener('click', (e) => { e.preventDefault(); tsWeek = a.dataset.week; timesheet(); }));
    if (locked) return;
    document.getElementById('ts-add').addEventListener('click', () => { tbody.insertAdjacentHTML('beforeend', rowHtml({ project: '', task: '', hours: [0, 0, 0, 0, 0, 0, 0] })); wireRow(tbody.lastElementChild); tbody.lastElementChild.querySelector('input').focus(); });
    const save = async (btn, submit) => {
      if (submit && !(await confirmDialog('Submit timesheet?', 'It goes to your manager for approval. You cannot edit it unless it is sent back.', 'Submit'))) return;
      const r = await act(btn, 'Saving…', () => api(`/api/me/timesheets/${tsWeek}`, { method: 'PUT', json: { entries: collect(), submit } }), submit ? 'Timesheet submitted.' : 'Draft saved.');
      if (r) timesheet();
    };
    document.getElementById('ts-save').addEventListener('click', (e) => save(e.currentTarget, false));
    document.getElementById('ts-submit').addEventListener('click', (e) => save(e.currentTarget, true));
  }

  function reviewDialog(id, name, url, after) {
    const comps = ['Domain knowledge', 'Technical understanding', 'Problem solving', 'Communication', 'Ownership'];
    formDialog(`Performance review – ${name}`, `<div class="two"><label class="field">Period<select class="input" name="period">${options([{ value: '3m', label: '3-month check-in' }, { value: '6m', label: '6-month check-in' }, { value: '12m', label: '12-month review' }, { value: 'annual', label: 'Annual review' }])}</select></label>
      <label class="field">Overall rating (1–5)<input class="input" name="rating" type="number" min="1" max="5" step="0.5" value="3.5" required></label></div>
      <div class="three">${comps.map((c) => `<label class="field">${c}<input class="input" name="c_${c}" type="number" min="1" max="5" step="0.5"></label>`).join('')}</div>
      <label class="field">Notes<textarea class="input" name="notes" rows="3"></textarea></label>`, 'Save review', async (data) => {
      const competencies = {};
      comps.forEach((c) => { if (data[`c_${c}`]) competencies[c] = Number(data[`c_${c}`]); });
      await api(url, { json: { period: data.period, rating: Number(data.rating), competencies, notes: data.notes } });
      toast('Review saved.', 'ok');
      after();
      return true;
    }, { wide: true });
  }
  window.HRM_reviewDialog = reviewDialog;

  boot();
})();