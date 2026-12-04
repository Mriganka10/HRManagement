/* Shared helpers for every page: API calls, toasts, escaping, dialogs, tables, router, formatters. */
(function () {
  'use strict';

  function esc(value) {
    return String(value === null || value === undefined ? '' : value)
      .replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' }[c]));
  }

  async function api(path, options = {}) {
    const init = { credentials: 'same-origin', ...options };
    if (init.json !== undefined) {
      init.method = init.method || 'POST';
      init.headers = { 'Content-Type': 'application/json', ...(init.headers || {}) };
      init.body = JSON.stringify(init.json);
      delete init.json;
    }
    const response = await fetch(path, init);
    let data = {};
    try { data = await response.json(); } catch (_) { /* empty body */ }
    // 401 from a portal API = the session ended -> back to sign-in. Sign-in APIs themselves
    // (/api/auth/*) answer 401 for a wrong password or "nobody signed in"; those must reach
    // the page as a normal error, or the sign-in form would just reload with no message.
    if (response.status === 401 && !path.startsWith('/api/auth/') && path !== '/api/onboarding/login') { window.location.href = window.HRM_LOGIN || '/login'; throw new Error('Please sign in.'); }
    if (response.status === 403 && /new password/i.test(data.detail || '')) { window.location.href = '/password'; throw new Error(data.detail); }
    if (!response.ok) {
      const detail = Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join(', ') : data.detail;
      throw new Error(detail || `Request failed (${response.status}).`);
    }
    return data;
  }

  function toast(message, kind = '') {
    let host = document.getElementById('toasts');
    if (!host) { host = document.createElement('div'); host.id = 'toasts'; host.setAttribute('aria-live', 'polite'); document.body.appendChild(host); }
    const item = document.createElement('div');
    item.className = `toast ${kind}`;
    item.textContent = message;
    host.appendChild(item);
    setTimeout(() => item.remove(), 4500);
  }

  function busy(button, on, label) {
    if (!button) return;
    if (on) {
      button.dataset.label = button.innerHTML;
      button.disabled = true;
      button.innerHTML = `<span class="spinner" aria-hidden="true"></span>${esc(label || 'Working…')}`;
    } else {
      button.disabled = false;
      if (button.dataset.label) button.innerHTML = button.dataset.label;
    }
  }

  /* Run an async action with a busy button and an error toast. */
  async function act(button, label, fn, okMessage) {
    busy(button, true, label);
    try {
      const result = await fn();
      if (okMessage) toast(okMessage, 'ok');
      return result;
    } catch (error) {
      toast(error.message, 'error');
      return undefined;
    } finally {
      busy(button, false);
    }
  }

  function confetti() {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const host = document.createElement('div');
    host.className = 'confetti';
    const colours = ['#007a7a', '#16803c', '#b25e09', '#7cc7c7', '#0b3b3b'];
    for (let i = 0; i < 90; i += 1) {
      const piece = document.createElement('i');
      piece.style.left = `${Math.random() * 100}%`;
      piece.style.background = colours[i % colours.length];
      piece.style.animationDuration = `${1.8 + Math.random() * 1.6}s`;
      piece.style.animationDelay = `${Math.random() * 0.5}s`;
      host.appendChild(piece);
    }
    document.body.appendChild(host);
    setTimeout(() => host.remove(), 4000);
  }

  function confirmDialog(title, body, okLabel, cancelLabel = 'Cancel') {
    return new Promise((resolve) => {
      const dialog = document.createElement('dialog');
      dialog.innerHTML = `<h3>${esc(title)}</h3><p class="muted">${esc(body)}</p>
        <div class="actions"><button class="btn ghost" value="no">${esc(cancelLabel)}</button><button class="btn" value="yes">${esc(okLabel)}</button></div>`;
      document.body.appendChild(dialog);
      dialog.querySelectorAll('button').forEach((b) => b.addEventListener('click', () => dialog.close(b.value)));
      dialog.addEventListener('close', () => { resolve(dialog.returnValue === 'yes'); dialog.remove(); });
      dialog.showModal();
    });
  }

  /* A form dialog. ``onSubmit(data, form)`` returns truthy to close; throw to show an error. */
  function formDialog(title, bodyHTML, submitLabel, onSubmit, { wide = false } = {}) {
    const dialog = document.createElement('dialog');
    if (wide) dialog.classList.add('wide');
    dialog.innerHTML = `<form class="stack" novalidate><h3>${esc(title)}</h3>${bodyHTML}
      <div class="actions"><button type="button" class="btn ghost" data-close>Cancel</button><button type="submit" class="btn">${esc(submitLabel)}</button></div></form>`;
    document.body.appendChild(dialog);
    const form = dialog.querySelector('form');
    dialog.querySelector('[data-close]').addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => dialog.remove());
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const button = form.querySelector('[type=submit]');
      busy(button, true, 'Saving…');
      try {
        const ok = await onSubmit(formObject(form), form);
        if (ok !== false) dialog.close();
      } catch (error) { toast(error.message, 'error'); } finally { busy(button, false); }
    });
    dialog.showModal();
    const first = form.querySelector('input:not([type=hidden]), select, textarea');
    if (first) first.focus();
    return dialog;
  }

  function formObject(form) {
    const data = {};
    new FormData(form).forEach((value, key) => { if (!(value instanceof File)) data[key] = typeof value === 'string' ? value.trim() : value; });
    form.querySelectorAll('input[type=checkbox][name]').forEach((box) => { data[box.name] = box.checked; });
    return data;
  }

  async function logout() {
    try { await api('/api/auth/logout', { method: 'POST' }); } finally { window.location.href = '/'; }
  }

  function fmt(value, digits = 0) {
    if (value === null || value === undefined || value === '') return '–';
    const n = Number(value);
    return Number.isInteger(n) ? String(n) : n.toFixed(digits || 1);
  }

  // Dates and times follow the interface language (Arabic month names with Latin digits);
  // money keeps Indian digit grouping (₹12,34,567) in every language.
  const LOCALE = (window.HRM_LANG && window.HRM_LANG.locale) || 'en-IN';

  function money(value) {
    if (value === null || value === undefined || value === '') return '–';
    return `₹${Number(value).toLocaleString('en-IN', { maximumFractionDigits: 2, minimumFractionDigits: Number(value) % 1 ? 2 : 0 })}`;
  }

  function date(value, withTime = false) {
    if (!value) return '–';
    const d = new Date(value.length === 10 ? `${value}T00:00:00` : value);
    if (Number.isNaN(d.getTime())) return esc(value);
    const opts = { day: 'numeric', month: 'short', year: 'numeric' };
    if (withTime) Object.assign(opts, { hour: '2-digit', minute: '2-digit' });
    return d.toLocaleString(LOCALE, opts);
  }

  function time(value) {
    if (!value) return '–';
    return new Date(value).toLocaleTimeString(LOCALE, { hour: '2-digit', minute: '2-digit' });
  }

  // Attendance day categories (see services/attendance.py).
  const STATUS_LABELS = { planned_leave: 'Planned Leave', unplanned_leave: 'Unplanned Leave', lwp: 'LWP', on_leave: 'Planned Leave',
    not_recorded: 'Not recorded', not_marked: 'Not marked' };

  function label(value) { return STATUS_LABELS[value] || String(value || '').replace(/_/g, ' '); }

  function pill(status, text) { return `<span class="pill ${esc(status)}">${esc(text || label(status))}</span>`; }

  /* columns: [{label, render(row) -> html, cls}] */
  function table(columns, rows, { empty = 'Nothing here yet.', onClick = null, id = '' } = {}) {
    if (!rows || !rows.length) return `<div class="empty">${esc(empty)}</div>`;
    const tid = id || `t${Math.random().toString(36).slice(2, 8)}`;
    setTimeout(() => {
      if (!onClick) return;
      document.querySelectorAll(`#${tid} tr[data-i]`).forEach((tr) => tr.addEventListener('click', (e) => {
        if (e.target.closest('button, a, input, select')) return;
        onClick(rows[Number(tr.dataset.i)]);
      }));
    });
    return `<div class="table-wrap"><table class="data" id="${tid}"><thead><tr>${columns.map((c) => `<th class="${c.cls || ''}">${esc(c.label)}</th>`).join('')}</tr></thead>
      <tbody>${rows.map((row, i) => `<tr data-i="${i}" class="${onClick ? 'click' : ''}">${columns.map((c) => `<td class="${c.cls || ''}">${c.render(row)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
  }

  function bars(items, { max = 100, colour } = {}) {
    return `<div class="bars">${items.map((it) => {
      const value = Number(it.value) || 0;
      const pct = Math.max(0, Math.min(100, (value / (it.max || max)) * 100));
      const c = colour ? colour(value, it) : 'var(--brand)';
      return `<div class="bar-row"><header><span>${esc(it.label)}</span><span class="num">${esc(it.text !== undefined ? it.text : fmt(value))}</span></header>
        <div class="bar"><i data-w="${pct}%" style="background:${c}"></i></div></div>`;
    }).join('')}</div>`;
  }

  function dial(score, threshold, colour) {
    const r = 92; const c = 2 * Math.PI * r;
    const pct = Math.max(0, Math.min(100, Number(score) || 0));
    const angle = (threshold / 100) * 2 * Math.PI;
    const tx1 = 110 + (r - 14) * Math.cos(angle); const ty1 = 110 + (r - 14) * Math.sin(angle);
    const tx2 = 110 + (r + 14) * Math.cos(angle); const ty2 = 110 + (r + 14) * Math.sin(angle);
    return `<div class="dial" role="img" aria-label="Score ${fmt(score)} out of 100, pass mark ${threshold}">
      <svg viewBox="0 0 220 220"><circle class="ring-bg" cx="110" cy="110" r="${r}"/>
      <circle class="ring" cx="110" cy="110" r="${r}" stroke="${colour}" stroke-dasharray="${c}" stroke-dashoffset="${c}" data-target="${c * (1 - pct / 100)}"/>
      <line class="tick" x1="${tx1}" y1="${ty1}" x2="${tx2}" y2="${ty2}"/></svg>
      <div class="value"><b data-count="${pct}">0</b><span>pass mark ${fmt(threshold)}</span></div></div>`;
  }

  function animateIn(root) {
    requestAnimationFrame(() => requestAnimationFrame(() => {
      root.querySelectorAll('.ring[data-target]').forEach((ring) => { ring.style.strokeDashoffset = ring.dataset.target; });
      root.querySelectorAll('.bar i[data-w]').forEach((bar) => { bar.style.width = bar.dataset.w; });
      root.querySelectorAll('.journey .fill[data-w]').forEach((bar) => { bar.style.width = bar.dataset.w; });
      root.querySelectorAll('[data-count]').forEach((node) => {
        const target = Number(node.dataset.count) || 0;
        const start = performance.now();
        const step = (now) => {
          const t = Math.min(1, (now - start) / 1100);
          node.textContent = Math.round(target * (1 - Math.pow(1 - t, 3)));
          if (t < 1) requestAnimationFrame(step);
        };
        requestAnimationFrame(step);
      });
    }));
  }

  /* Tiny hash router: routes = [{path: '/employees/:id', view: fn(params)}] */
  function router(routes, fallback) {
    async function go() {
      const hash = (window.location.hash || '#/').slice(1) || '/';
      for (const route of routes) {
        const names = [];
        const pattern = new RegExp(`^${route.path.replace(/:[a-z]+/g, (m) => { names.push(m.slice(1)); return '([^/]+)'; })}$`);
        const match = hash.match(pattern);
        if (match) {
          const params = {};
          names.forEach((n, i) => { params[n] = decodeURIComponent(match[i + 1]); });
          await route.view(params, route);
          return;
        }
      }
      if (fallback) window.location.hash = fallback;
    }
    window.addEventListener('hashchange', go);
    go();
    return go;
  }

  const ICONS = {
    home: '<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
    users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.6 3.4-5.5 6.5-5.5s5.7 1.9 6.5 5.5"/><path d="M16 4.6a3.5 3.5 0 0 1 0 6.8M18 14.8c2 .7 3.2 2.4 3.6 5.2"/>',
    funnel: '<path d="M3 4h18l-7 8v6l-4 2v-8z"/>',
    briefcase: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 12h18"/>',
    chart: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    wallet: '<rect x="3" y="6" width="18" height="14" rx="2"/><path d="M16 13h2M3 10h18"/>',
    inbox: '<path d="M3 13l3-8h12l3 8v6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/><path d="M3 13h5l1 3h6l1-3h5"/>',
    book: '<path d="M4 4h6a3 3 0 0 1 3 3v13a2 2 0 0 0-2-2H4zM20 4h-6a3 3 0 0 0-3 3"/><path d="M20 4v14h-7"/>',
    spark: '<path d="M12 3l2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2z"/>',
    star: '<path d="M12 3l2.7 5.6 6.1.8-4.5 4.3 1.1 6.1L12 17l-5.4 2.8 1.1-6.1L3.2 9.4l6.1-.8z"/>',
    shield: '<path d="M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z"/>',
    mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/>',
    user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1-4.5 4.2-7 8-7s7 2.5 8 7"/>',
    doc: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 13h6M9 17h6"/>',
    team: '<circle cx="7" cy="9" r="3"/><circle cx="17" cy="9" r="3"/><path d="M1.5 19c.7-3 2.8-4.5 5.5-4.5s4.8 1.5 5.5 4.5M11.5 19c.7-3 2.8-4.5 5.5-4.5s4.8 1.5 5.5 4.5"/>',
    bell: '<path d="M6 16V11a6 6 0 1 1 12 0v5l2 2H4z"/><path d="M10 20a2 2 0 0 0 4 0"/>',
    growth: '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
    onboard: '<path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4M10 17l5-5-5-5M15 12H3"/>',
    audit: '<path d="M9 5H5v16h14V5h-4"/><rect x="9" y="3" width="6" height="4" rx="1"/><path d="M9 12l2 2 4-4"/>',
    menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
    check: '<path d="M9 11l3 3 8-8"/><path d="M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9"/>',
    award: '<circle cx="12" cy="9" r="6"/><path d="M8.5 14.2L7 22l5-3 5 3-1.5-7.8"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
    chevron: '<path d="M9 6l6 6-6 6"/>',
    down: '<path d="M6 9l6 6 6-6"/>',
    arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
    help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .9-1 1.6v.6M12 17h.01"/>',
    key: '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M17 6l3 3M15 8l2 2"/>',
    timesheet: '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 8h8M8 12h5"/><circle cx="16" cy="16" r="3"/><path d="M16 14.8V16l.8.6"/>',
    megaphone: '<path d="M3 10v4a1 1 0 0 0 1 1h3l6 4V5L7 9H4a1 1 0 0 0-1 1zM17 8a5 5 0 0 1 0 8"/>',
    rupee: '<path d="M7 4h10M7 8h10M14 20L8 13h2a4 4 0 0 0 0-8"/>',
    link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    scale: '<path d="M12 3v18M7 21h10M5 7h14M5 7l-3 7a3 3 0 0 0 6 0zM19 7l-3 7a3 3 0 0 0 6 0z"/>',
    logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
  };
  function icon(name) {
    return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ''}</svg>`;
  }

  /* Portal shell: sidebar navigation + top bar; returns the content element. */
  /* Portal frame used by the employee, HR and admin portals.
     nav: [{ path, label, icon, count }] or [{ label, icon, children: [...] }] for a collapsible menu.
     search(q): optional, returns extra results [{ label, sub, href }] or [{ label, sub, run }]. */
  let navLeaves = [];
  let productName = 'Kairoz Workspace';
  let searchExtra = null;

  function initials(name) {
    const parts = String(name || '?').trim().split(/\s+/);
    return ((parts[0] || '?')[0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
  }

  function navHtml(items) {
    const open = JSON.parse(sessionStorage.getItem('hrm-nav-open') || '[]');
    return items.map((it) => {
      if (!it.children) {
        return `<a class="nav-link" href="#${it.path}" data-path="${it.path}">${icon(it.icon)}<span>${esc(it.label)}</span>${it.count ? `<span class="count">${it.count}</span>` : ''}</a>`;
      }
      const total = it.children.reduce((n, c) => n + (c.count || 0), 0);
      const isOpen = open.includes(it.label);
      return `<div class="nav-parent ${isOpen ? 'open' : ''}" data-label="${esc(it.label)}">
        <button type="button" class="nav-link nav-toggle" aria-expanded="${isOpen}">${icon(it.icon)}<span>${esc(it.label)}</span>${total ? `<span class="count">${total}</span>` : ''}<i class="caret">${icon('chevron')}</i></button>
        <div class="nav-children">${it.children.map((c) => `<a class="nav-link sub" href="#${c.path}" data-path="${c.path}"><span>${esc(c.label)}</span>${c.count ? `<span class="count">${c.count}</span>` : ''}</a>`).join('')}</div></div>`;
    }).join('');
  }

  function shell({ nav, me, subtitle, onNotifications, search, profileHref = '', footerNote = '' }) {
    const flat = nav.flatMap((g) => (g.items ? g.items : [g]));  // older { group, items } format still accepted
    navLeaves = flat.flatMap((it) => (it.children ? it.children.map((c) => ({ ...c, parent: it.label })) : [it]));
    searchExtra = search || null;
    if (me.product) productName = me.product;
    const support = me.support_email || '';
    const today = new Date().toLocaleDateString(document.documentElement.lang === 'ar' ? 'ar' : 'en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
    document.body.innerHTML = `<div class="shell">
      <aside class="sidebar" id="sidebar">
        <a class="brand" href="#/"><img src="/static/img/kairoz-logo-white.png" alt="Kairoz"></a>
        <div class="side-profile"><span class="avatar lg">${esc(initials(me.full_name))}</span>
          <div><small>Welcome,</small><b>${esc(me.full_name)}</b><span>${esc(subtitle)}</span></div></div>
        <nav class="side-nav" aria-label="Main">${navHtml(flat)}</nav>
        <div class="side-foot">
          ${support ? `<a class="nav-link" href="mailto:${esc(support)}">${icon('help')}<span>Help & support</span></a>` : ''}
          <button type="button" class="nav-link" id="logout">${icon('logout')}<span>Sign out</span></button>
        </div>
      </aside>
      <div class="portal-main">
        <header class="portal-top">
          <button class="icon-btn menu-toggle" id="menu" aria-label="Menu">${icon('menu')}</button>
          <div class="search" role="search">${icon('search')}<input id="global-search" type="search" placeholder="Search pages, people, requests…" autocomplete="off" aria-label="Search"><kbd>/</kbd>
            <div class="search-results" id="search-results" hidden></div></div>
          <div class="top-end">
            <span class="today-chip">${icon('calendar')}<span>${esc(today)}</span></span>
            ${window.HRM_LANG ? window.HRM_LANG.picker('portal-lang') : ''}
            <button class="icon-btn" id="bell" aria-label="Notifications">${icon('bell')}</button>
            <div class="user-menu"><button type="button" class="user-chip" id="user-chip" aria-haspopup="true" aria-expanded="false">
                <span class="avatar">${esc(initials(me.full_name))}</span><span class="who"><b>${esc(me.full_name)}</b><small data-no-i18n>${esc(me.user_id || '')}</small></span>${icon('down')}</button>
              <div class="user-pop" id="user-pop" hidden>
                <div class="user-pop-head"><span class="avatar lg">${esc(initials(me.full_name))}</span><div><b>${esc(me.full_name)}</b><small data-no-i18n>${esc(me.user_id || '')}</small><small data-no-i18n>${esc(me.email || '')}</small></div></div>
                ${profileHref ? `<a href="${profileHref}">${icon('user')}My profile</a>` : ''}
                <a href="/password">${icon('key')}Change password</a>
                <button type="button" id="pop-bell">${icon('bell')}Notifications</button>
                ${support ? `<a href="mailto:${esc(support)}">${icon('help')}Help & support</a>` : ''}
                <button type="button" class="danger" id="pop-logout">${icon('logout')}Sign out</button>
              </div></div>
          </div>
        </header>
        <main class="portal-content" tabindex="-1">
          <div class="page-head" id="page-head"><nav class="crumbs" id="crumbs" aria-label="Breadcrumb"></nav><h1 id="page-title"></h1></div>
          <div class="page-body" id="content"></div>
        </main>
        <footer class="portal-foot"><span>© ${new Date().getFullYear()} Kairoz Corporation</span>${footerNote ? `<span>${esc(footerNote)}</span>` : ''}
          ${support ? `<a href="mailto:${esc(support)}">Contact us</a>` : ''}</footer>
      </div></div>
      <div class="scrim hidden" id="scrim"></div><aside class="drawer" id="drawer" aria-hidden="true"></aside>`;
    const $ = (id) => document.getElementById(id);
    $('logout').addEventListener('click', logout);
    $('pop-logout').addEventListener('click', logout);
    $('menu').addEventListener('click', () => $('sidebar').classList.toggle('open'));
    $('bell').addEventListener('click', onNotifications);
    $('pop-bell').addEventListener('click', () => { $('user-pop').hidden = true; onNotifications(); });
    $('scrim').addEventListener('click', closeDrawer);
    document.querySelectorAll('.nav-toggle').forEach((btn) => btn.addEventListener('click', () => {
      const parent = btn.closest('.nav-parent');
      parent.classList.toggle('open');
      btn.setAttribute('aria-expanded', parent.classList.contains('open'));
      const openLabels = [...document.querySelectorAll('.nav-parent.open')].map((x) => x.dataset.label);
      sessionStorage.setItem('hrm-nav-open', JSON.stringify(openLabels));
    }));
    const chip = $('user-chip');
    chip.addEventListener('click', (e) => { e.stopPropagation(); const pop = $('user-pop'); pop.hidden = !pop.hidden; chip.setAttribute('aria-expanded', String(!pop.hidden)); });
    document.addEventListener('click', (e) => {
      if (!e.target.closest('.user-menu')) $('user-pop').hidden = true;
      if (!e.target.closest('.search')) $('search-results').hidden = true;
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { closeDrawer(); $('user-pop').hidden = true; $('search-results').hidden = true; }
      if (e.key === '/' && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { e.preventDefault(); $('global-search').focus(); }
    });
    wireSearch();
    return $('content');
  }

  function wireSearch() {
    const box = document.getElementById('global-search');
    const list = document.getElementById('search-results');
    let timer = null;
    let results = [];
    const render = () => {
      list.innerHTML = results.length
        ? results.map((r, i) => `<a href="${r.href || '#'}" data-i="${i}">${r.icon ? icon(r.icon) : ''}<span><b>${esc(r.label)}</b>${r.sub ? `<small>${esc(r.sub)}</small>` : ''}</span></a>`).join('')
        : '<div class="empty">No matches.</div>';
      list.hidden = false;
      list.querySelectorAll('a').forEach((a) => a.addEventListener('click', (e) => {
        const r = results[Number(a.dataset.i)];
        if (r.run) { e.preventDefault(); r.run(); }
        list.hidden = true; box.value = '';
      }));
    };
    box.addEventListener('input', () => {
      clearTimeout(timer);
      const q = box.value.trim().toLowerCase();
      if (!q) { list.hidden = true; return; }
      timer = setTimeout(async () => {
        results = navLeaves.filter((n) => `${n.label} ${n.parent || ''}`.toLowerCase().includes(q))
          .slice(0, 6).map((n) => ({ label: n.label, sub: n.parent || '', href: `#${n.path}`, icon: n.icon || 'chevron' }));
        render();
        if (searchExtra) {
          try { results = results.concat(await searchExtra(box.value.trim())); render(); } catch (_) { /* keep page matches */ }
        }
      }, 180);
    });
    box.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); list.querySelector('a')?.click(); }
    });
  }

  function setBadge(count) {
    const bell = document.getElementById('bell');
    if (!bell) return;
    bell.querySelector('.badge')?.remove();
    bell.querySelector('.dot')?.remove();
    if (count) bell.insertAdjacentHTML('beforeend', `<span class="badge">${count > 9 ? '9+' : count}</span>`);
  }

  function setPage(title, path) {
    document.getElementById('page-title').textContent = title;
    document.title = `${title} | ${productName}`;
    let crumb = '';
    document.querySelectorAll('.nav-link[data-path]').forEach((a) => {
      const p = a.dataset.path;
      const active = p === '/' ? path === '/' : path === p || path.startsWith(`${p}/`);
      a.setAttribute('aria-current', active ? 'page' : 'false');
      if (active) {
        const parent = a.closest('.nav-parent');
        if (parent) { parent.classList.add('open'); crumb = parent.dataset.label; }
      }
    });
    // Home pages open with their own welcome banner, so the plain title is hidden there.
    document.getElementById('page-head').hidden = path === '/';
    document.getElementById('crumbs').innerHTML = `<a href="#/">Home</a>${crumb ? `<span>${esc(crumb)}</span>` : ''}<span>${esc(title)}</span>`;
    document.getElementById('sidebar').classList.remove('open');
    window.scrollTo(0, 0);
  }

  /* Donut for a share (0–100), e.g. attendance. */
  function donut(percent, label, { size = 120, color = 'var(--brand)' } = {}) {
    const r = 15.915;
    const pct = Math.max(0, Math.min(100, Math.round(percent || 0)));
    return `<div class="donut" style="width:${size}px;height:${size}px"><svg viewBox="0 0 36 36" aria-hidden="true"><circle cx="18" cy="18" r="${r}" fill="none" stroke="var(--line)" stroke-width="3.2"/>
      <circle cx="18" cy="18" r="${r}" fill="none" stroke="${color}" stroke-width="3.2" stroke-linecap="round" stroke-dasharray="${pct} ${100 - pct}" stroke-dashoffset="25"/></svg>
      <div><b>${pct}%</b><span>${esc(label)}</span></div></div>`;
  }

  /* Card with a header (icon, title, optional "View all" link). */
  function card(title, iconName, body, { href = '', link = 'View all', cls = '' } = {}) {
    return `<section class="card ${cls}"><header><h3>${iconName ? `<span class="card-ic">${icon(iconName)}</span>` : ''}${esc(title)}</h3>${href ? `<a href="${href}">${esc(link)} ${icon('arrow')}</a>` : ''}</header>${body}</section>`;
  }

  /* Quick-action tiles: [{ label, sub, icon, href | run }]. */
  function tiles(list) {
    return `<div class="tiles">${list.map((t, i) => `<a class="tile" href="${t.href || '#'}" data-tile="${i}"><span class="tile-ic">${icon(t.icon)}</span><span><small>${esc(t.sub || '')}</small><b>${esc(t.label)}</b></span><i>${icon('arrow')}</i></a>`).join('')}</div>`;
  }
  function wireTiles(root, list) {
    root.querySelectorAll('[data-tile]').forEach((a) => {
      const t = list[Number(a.dataset.tile)];
      if (t.run) a.addEventListener('click', (e) => { e.preventDefault(); t.run(); });
    });
  }

  function openDrawer(html) {
    const drawer = document.getElementById('drawer');
    drawer.innerHTML = html;
    drawer.classList.add('open');
    drawer.setAttribute('aria-hidden', 'false');
    document.getElementById('scrim').classList.remove('hidden');
    const close = drawer.querySelector('[data-close]');
    if (close) { close.addEventListener('click', closeDrawer); close.focus(); }
    animateIn(drawer);
    return drawer;
  }

  function closeDrawer() {
    const drawer = document.getElementById('drawer');
    if (!drawer) return;
    drawer.classList.remove('open');
    drawer.setAttribute('aria-hidden', 'true');
    const scrim = document.getElementById('scrim');
    if (scrim) scrim.classList.add('hidden');
  }

  function options(list, selected, { valueKey = 'value', labelKey = 'label', blank = '' } = {}) {
    const items = list.map((it) => (typeof it === 'object' ? it : { [valueKey]: it, [labelKey]: it }));
    return `${blank ? `<option value="">${esc(blank)}</option>` : ''}${items.map((it) => `<option value="${esc(it[valueKey])}" ${String(it[valueKey]) === String(selected) ? 'selected' : ''}>${esc(it[labelKey])}</option>`).join('')}`;
  }

  /* Org chart: people with manager_id -> nested list. Managers outside the list are treated as top level. */
  function orgTree(people, meId) {
    const byManager = {};
    const ids = new Set(people.map((x) => x.id));
    people.forEach((x) => { const key = x.manager_id && ids.has(x.manager_id) ? x.manager_id : 0; (byManager[key] = byManager[key] || []).push(x); });
    const node = (x) => `<li><div class="org-node ${x.id === meId ? 'me' : ''}"><span class="avatar">${esc((x.full_name || '?').slice(0, 1))}</span><div><b>${esc(x.full_name)}</b><span>${esc(x.designation || '')}${x.department ? ` · ${esc(x.department)}` : ''}</span></div></div>
      ${(byManager[x.id] || []).length ? `<ul>${byManager[x.id].map(node).join('')}</ul>` : ''}</li>`;
    return `<ul class="org-tree">${(byManager[0] || []).map(node).join('')}</ul>`;
  }

  window.HRM = {
    esc, api, toast, busy, act, confetti, confirmDialog, formDialog, formObject, logout, fmt, money, date, time, label, pill,
    table, bars, dial, animateIn, router, icon, shell, setPage, openDrawer, closeDrawer, options, orgTree,
    setBadge, donut, card, tiles, wireTiles, initials,
    STATUS_LABELS, locale: LOCALE, t: (text) => (window.HRM_LANG ? window.HRM_LANG.t(text) : text),
  };
})();