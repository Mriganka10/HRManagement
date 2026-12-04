/* Admin portal: payroll, legal & compliance (statutory calendar, registers, legal documents,
   policy acknowledgements), staff accounts, email log and audit log. */
(function () {
  'use strict';
  const H = window.HRM;
  const { esc, api, toast, act, fmt, money, date, pill, table, formDialog, confirmDialog, options, openDrawer, closeDrawer, label } = H;
  let me = null;
  let content = null;

  const ROLE_NAMES = { admin: 'Admin', hr_admin: 'HR administrator', hr: 'HR', employee: 'Employee' };
  const STATE_NAMES = { overdue: 'Overdue', due_soon: 'Due this week', upcoming: 'Upcoming', filed: 'Filed', not_applicable: 'Not applicable' };
  const EXPIRY_NAMES = { expired: 'Expired', expiring: 'Expiring soon', valid: 'Valid', no_expiry: 'No expiry' };

  async function boot() {
    try { me = await api('/api/auth/me'); } catch (_) { window.location.href = '/login'; return; }
    let dash = null;
    try { dash = await api('/api/admin/dashboard'); } catch (_) { /* counts optional */ }
    const c = (dash && dash.compliance) || {};
    const due = (c.overdue || []).length + (c.due_soon || []).length;
    const nav = [
      { path: '/', label: 'Dashboard', icon: 'home' },
      { label: 'Payroll', icon: 'rupee', children: [{ path: '/payroll', label: 'Run payroll' }, { path: '/salaries', label: 'Salary structures' }] },
      { label: 'Legal & Compliance', icon: 'scale', children: [
        { path: '/compliance', label: 'Statutory calendar', count: due }, { path: '/registers', label: 'Registers' },
        { path: '/legal', label: 'Legal documents', count: (c.expiring || []).length }, { path: '/acknowledgements', label: 'Policy acknowledgements' }] },
      { label: 'Accounts & logs', icon: 'shield', children: [
        { path: '/accounts', label: 'Staff accounts' }, { path: '/emails', label: 'Email log', count: dash ? dash.emails_failed.length : 0 }, { path: '/audit', label: 'Audit log' }] },
    ];
    content = H.shell({ nav, me, subtitle: 'Administrator', onNotifications: showNotifications });
    refreshBell();
    H.router([
      { path: '/', view: dashboard }, { path: '/payroll', view: payroll }, { path: '/salaries', view: salaries }, { path: '/salaries/:id', view: salary },
      { path: '/compliance', view: compliance }, { path: '/registers', view: registers }, { path: '/legal', view: legal },
      { path: '/acknowledgements', view: acknowledgements }, { path: '/accounts', view: accounts }, { path: '/emails', view: emails }, { path: '/audit', view: audit },
    ], '#/');
  }

  async function refreshBell() {
    try {
      const n = await api('/api/admin/notifications');
      H.setBadge(n.unread);
    } catch (_) { /* ignore */ }
  }

  async function showNotifications() {
    const n = await api('/api/admin/notifications');
    openDrawer(`<div class="drawer-head"><h2>Notifications</h2><button class="btn ghost small" data-close>Close</button></div>
      <div class="drawer-body"><ul class="notice-list">${n.notifications.map((x) => `<li class="${x.is_read ? '' : 'unread'}"><b>${esc(x.title)}</b><div class="muted">${esc(x.body)}</div>
        <span class="faint">${date(x.created_at, true)}</span></li>`).join('') || '<li class="empty">No notifications.</li>'}</ul></div>`);
    await api('/api/admin/notifications/read', { method: 'POST' });
    refreshBell();
  }

  const view = (title, path, html) => { H.setPage(title, path); content.innerHTML = html; H.animateIn(content); };
  const loading = (title, path) => view(title, path, '<div class="empty">Loading…</div>');
  const lastMonth = () => { const d = new Date(); d.setDate(0); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`; };

  // ---------------------------------------------------------------- dashboard
  async function dashboard() {
    loading('Dashboard', '/');
    const d = await api('/api/admin/dashboard');
    const c = d.compliance;
    const pay = d.payroll;
    const quick = [
      { label: 'Run payroll', sub: 'Payroll', icon: 'rupee', href: '#/payroll' },
      { label: 'Statutory calendar', sub: 'Compliance', icon: 'calendar', href: '#/compliance' },
      { label: 'Legal documents', sub: 'Compliance', icon: 'scale', href: '#/legal' },
      { label: 'Staff accounts', sub: 'Accounts', icon: 'users', href: '#/accounts' },
    ];
    const filedPct = (() => { const all = [...c.overdue, ...c.due_soon, ...c.next]; return all.length ? 100 * (1 - c.overdue.length / all.length) : 100; })();
    view('Dashboard', '/', `
      <section class="hero"><div><small>${new Date().toLocaleDateString(H.locale, { weekday: 'long', day: 'numeric', month: 'long' })}</small>
        <h2>Welcome back, <span>${esc(me.full_name.split(' ')[0])}</span></h2><p>${c.overdue.length ? `${c.overdue.length} statutory item(s) overdue.` : 'No statutory items overdue.'}</p></div>
        <div class="hero-side"><div><div class="time">${pay.period ? esc(pay.period) : '–'}</div><small>last payroll run</small></div><a class="btn ghost small" href="#/payroll">Payroll</a></div></section>
      ${H.tiles(quick)}
      ${c.overdue.length ? `<div class="banner bad"><div><b>${c.overdue.length} statutory item(s) overdue</b>${c.overdue.slice(0, 3).map((i) => `<p>${esc(i.title)}</p>`).join('')}</div><a class="btn small" href="#/compliance">View</a></div>` : ''}
      ${d.emails_failed.length ? `<div class="banner warn"><div><b>${d.emails_failed.length} email(s) failed in the last 7 days</b><p>${esc(d.emails_failed[0].recipient)}: ${esc(d.emails_failed[0].error)}</p></div><a class="btn small" href="#/emails">Email log</a></div>` : ''}
      <div class="cards">
        ${H.card('Compliance', 'scale', `<div class="split">${H.donut(filedPct, 'On track')}<ul class="stat-list"><li><i style="background:var(--coral)"></i>Overdue<b>${c.overdue.length}</b></li>
          <li><i style="background:#b25e09"></i>Due this week<b>${c.due_soon.length}</b></li><li><i style="background:#8cc7c6"></i>Documents to renew<b>${c.expiring.length}</b></li></ul></div>`, { href: '#/compliance' })}
        ${H.card('Payroll', 'rupee', `<div class="big-figure"><b>${pay.payslips}</b><span>${pay.period ? `payslips for ${esc(pay.period)} · ${money(pay.net)} net` : 'No payroll run yet'}</span></div>
          ${pay.without_salary.length ? `<p class="faint" style="margin:0">${pay.without_salary.length} employee(s) without a salary structure</p>` : ''}`, { href: '#/payroll', link: 'View' })}
        ${H.card('Email delivery', 'mail', `<div class="big-figure"><b>${d.emails_failed.length}</b><span>failed in the last 7 days · via ${esc(d.email_backend)}</span></div>`, { href: '#/emails', link: 'Email log' })}
      </div>
      <div class="grid-2">
        <div class="panel"><div class="spread"><h3>Next statutory dues</h3><a href="#/compliance">All</a></div>
          ${c.has_calendar ? table([{ label: 'Item', render: (i) => esc(i.title) }, { label: 'Due', render: (i) => date(i.due_date) }, { label: '', render: (i) => pill(i.state, STATE_NAMES[i.state]) }],
            [...c.overdue, ...c.next].slice(0, 6), { empty: 'Nothing due.' }) : '<div class="empty">No calendar yet. <a href="#/compliance">Create it</a>.</div>'}</div>
        <div class="panel"><div class="spread"><h3>Documents to renew</h3><a href="#/legal">All</a></div>
          ${table([{ label: 'Document', render: (x) => `<b>${esc(x.title)}</b><div class="faint">${esc(x.kind)}${x.party ? ` · ${esc(x.party)}` : ''}</div>` },
            { label: 'Expires', render: (x) => date(x.expires_on) }, { label: '', render: (x) => pill(x.expiry_state, EXPIRY_NAMES[x.expiry_state]) }], c.expiring, { empty: 'Nothing to renew.' })}</div>
      </div>
      ${d.locked_accounts.length ? `<div class="panel"><h3>Locked accounts</h3>${table([{ label: 'User', render: (a) => `<b>${esc(a.user_id)}</b> ${esc(a.full_name)}` }, { label: 'Locked until', render: (a) => date(a.locked_until, true) }], d.locked_accounts)}</div>` : ''}`);
  }

  // ---------------------------------------------------------------- payroll
  let payPeriod = '';
  async function payroll() {
    loading('Run payroll', '/payroll');
    const d = await api(`/api/admin/payroll${payPeriod ? `?period=${payPeriod}` : ''}`);
    view('Run payroll', '/payroll', `<div class="panel"><div class="spread"><h3>Generate payslips</h3>
        <form class="row" id="run-form"><input class="input" type="month" name="period" value="${lastMonth()}" style="width:auto"><button class="btn">Generate</button></form></div></div>
      <div class="panel"><div class="spread"><h3>Payslips${d.period ? ` · ${esc(d.period)}` : ''}</h3>${d.periods.length ? `<select class="input" id="pay-period" style="width:auto">${options(d.periods, d.period)}</select>` : ''}</div>
        ${d.payslips.length ? `<div class="kpis" style="margin:12px 0"><div class="kpi"><b class="num">${money(d.totals.gross)}</b><span>Gross</span></div><div class="kpi"><b class="num">${money(d.totals.total_deductions)}</b><span>Deductions</span></div><div class="kpi"><b class="num">${money(d.totals.net_pay)}</b><span>Net payout</span></div></div>` : ''}
        ${table([{ label: 'Employee', render: (p) => `<b>${esc(p.full_name)}</b><div class="faint">${esc(p.employee_code)}</div>` }, { label: 'Paid days', cls: 'n', render: (p) => `${fmt(p.paid_days)} / ${fmt(p.working_days)}` },
          { label: 'LOP', cls: 'n', render: (p) => fmt(p.lop_days) }, { label: 'Gross', cls: 'n', render: (p) => money(p.gross) }, { label: 'Deductions', cls: 'n', render: (p) => money(p.total_deductions) },
          { label: 'Net', cls: 'n', render: (p) => `<b>${money(p.net_pay)}</b>` }, { label: '', render: (p) => `<a href="/api/admin/payslips/${p.id}/view" target="_blank" rel="noopener">Open</a>` }], d.payslips, { empty: 'No payslips generated yet.' })}</div>`);
    document.getElementById('run-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const period = e.target.period.value;
      if (!(await confirmDialog(`Run payroll for ${period}?`, 'Existing payslips for this month are recalculated. Employees are notified of new payslips.', 'Generate'))) return;
      const r = await act(e.target.querySelector('button'), 'Generating…', () => api('/api/admin/payroll/run', { json: { period } }));
      if (!r) return;
      toast(`${r.generated} payslip(s) generated${r.skipped.length ? `, ${r.skipped.length} skipped` : ''}.`, 'ok');
      if (r.skipped.length) toast(r.skipped.map((s) => `${s.employee}: ${s.reason}`).join(' '), 'error');
      payPeriod = period; payroll();
    });
    document.getElementById('pay-period')?.addEventListener('change', (e) => { payPeriod = e.target.value; payroll(); });
  }

  async function salaries() {
    loading('Salary structures', '/salaries');
    const d = await api('/api/admin/payroll');
    view('Salary structures', '/salaries', `<div class="panel">${table([
      { label: 'Employee', render: (s) => `<b>${esc(s.full_name)}</b><div class="faint">${esc(s.employee_code)} · ${esc(s.department || '')}</div>` }, { label: 'Designation', render: (s) => esc(s.designation) },
      { label: 'Annual CTC', cls: 'n', render: (s) => (s.annual_ctc ? money(s.annual_ctc) : pill('wait', 'not set')) }, { label: 'Monthly TDS', cls: 'n', render: (s) => money(s.monthly_tds) },
      { label: 'Since', render: (s) => date(s.effective_from) }], d.structures, { empty: 'No employees.', onClick: (s) => { window.location.hash = `#/salaries/${s.id}`; } })}</div>`);
  }

  async function salary({ id }) {
    loading('Salary structures', '/salaries');
    const d = await api(`/api/admin/employees/${id}/salary`);
    const e = d.employee;
    view(e.full_name, '/salaries', `<div class="spread"><div><h2>${esc(e.full_name)}</h2><p class="muted" style="margin:.3rem 0 0">${esc(e.employee_code)} · ${esc(e.designation)}${e.department ? `, ${esc(e.department)}` : ''}</p></div><a class="btn ghost" href="#/salaries">Back</a></div>
      <div class="grid-2"><form class="panel stack" id="salary-form"><h3>Salary</h3>
          ${d.salary ? `<p class="muted">Current CTC <b>${money(d.salary.annual_ctc)}</b> from ${date(d.salary.effective_from)} · monthly TDS ${money(d.salary.monthly_tds)}</p>` : '<p class="muted">No salary structure yet.</p>'}
          <div class="three"><label class="field">Annual CTC (₹)<input class="input" name="annual_ctc" type="number" min="1" step="1" value="${d.salary ? d.salary.annual_ctc : ''}" required></label>
            <label class="field">Monthly TDS (₹)<input class="input" name="monthly_tds" type="number" min="0" step="1" value="${d.salary ? d.salary.monthly_tds : 0}"></label>
            <label class="field">Effective from<input class="input" name="effective_from" type="date" value="${new Date().toISOString().slice(0, 10)}"></label></div>
          <button class="btn" style="justify-self:start">Save salary</button>
          ${d.history.length > 1 ? `<h4>History</h4>${table([{ label: 'From', render: (h) => date(h.effective_from) }, { label: 'CTC', cls: 'n', render: (h) => money(h.annual_ctc) }, { label: 'TDS', cls: 'n', render: (h) => money(h.monthly_tds) }, { label: 'By', render: (h) => esc(h.created_by) }], d.history)}` : ''}</form>
        <div class="panel"><h3>Payslips</h3>${table([{ label: 'Month', render: (p) => esc(p.period) }, { label: 'Gross', cls: 'n', render: (p) => money(p.gross) }, { label: 'Net', cls: 'n', render: (p) => `<b>${money(p.net_pay)}</b>` },
          { label: '', render: (p) => `<a href="/api/admin/payslips/${p.id}/view" target="_blank" rel="noopener">Open</a>` }], d.payslips, { empty: 'No payslips yet.' })}</div></div>`);
    const form = document.getElementById('salary-form');
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const r = await act(form.querySelector('button.btn'), 'Saving…', () => api(`/api/admin/employees/${id}/salary`, { json: H.formObject(form) }), 'Salary saved.');
      if (r) salary({ id });
    });
  }

  // ---------------------------------------------------------------- legal & compliance
  let compFilter = { status: '' };
  async function compliance() {
    loading('Statutory calendar', '/compliance');
    const d = await api(`/api/admin/compliance${compFilter.status ? `?status=${compFilter.status}` : ''}`);
    const fyLabel = `FY ${d.financial_year}-${String(d.financial_year + 1).slice(2)}`;
    view('Statutory calendar', '/compliance', `<div class="spread"><div class="toolbar"><b>${esc(fyLabel)}</b>
        <select class="input" id="comp-status">${options([{ value: '', label: 'All items' }, { value: 'pending', label: 'Pending' }, { value: 'filed', label: 'Filed' }, { value: 'not_applicable', label: 'Not applicable' }], compFilter.status)}</select></div>
        <div class="row"><button class="btn ghost" id="comp-add">Add item</button><button class="btn" id="comp-gen">Create ${esc(fyLabel)} calendar</button></div></div>
      <div class="panel">${table([
        { label: 'Item', render: (i) => `<b>${esc(i.title)}</b><div class="faint">${esc(i.category)}${i.notes ? ` · ${esc(i.notes)}` : ''}</div>` },
        { label: 'Due', render: (i) => date(i.due_date) }, { label: 'Status', render: (i) => pill(i.state, STATE_NAMES[i.state]) },
        { label: 'Filed', render: (i) => (i.status === 'filed' ? `${date(i.filed_on)}${i.reference ? `<div class="faint">Ref ${esc(i.reference)}</div>` : ''}` : '') },
        { label: '', render: (i) => `<div class="row">${i.status !== 'filed' ? `<button class="btn small" data-file="${i.id}">Mark filed</button>` : `<button class="btn ghost small" data-reopen="${i.id}">Reopen</button>`}<button class="btn ghost small" data-edit="${i.id}">Edit</button></div>` }],
        d.items, { empty: 'No items yet. Create the calendar for this financial year.' })}</div>
      <p class="faint">Due dates are the standard central dates. Professional Tax dates vary by state and ESI applies only if the company is covered: edit or mark those items as not applicable.</p>`);
    document.getElementById('comp-status').addEventListener('change', (e) => { compFilter.status = e.target.value; compliance(); });
    document.getElementById('comp-gen').addEventListener('click', async (e) => {
      const r = await act(e.currentTarget, 'Creating…', () => api('/api/admin/compliance/generate', { json: {} }));
      if (r) { toast(r.added ? `${r.added} item(s) added.` : 'The calendar is already complete.', 'ok'); compliance(); }
    });
    document.getElementById('comp-add').addEventListener('click', () => formDialog('Add compliance item', `<label class="field">Title<input class="input" name="title" required></label>
      <div class="two"><label class="field">Category<select class="input" name="category">${options(d.categories, 'Other')}</select></label><label class="field">Due date<input class="input" type="date" name="due_date" required></label></div>
      <label class="field">Notes <span class="hint">optional</span><input class="input" name="notes"></label>`, 'Add', async (data) => { await api('/api/admin/compliance', { json: data }); toast('Item added.', 'ok'); compliance(); return true; }));
    content.querySelectorAll('[data-file]').forEach((b) => b.addEventListener('click', () => formDialog('Mark as filed', `<div class="two"><label class="field">Filed on<input class="input" type="date" name="filed_on" value="${new Date().toISOString().slice(0, 10)}"></label>
      <label class="field">Reference / challan no.<input class="input" name="reference"></label></div>`, 'Save', async (data) => {
      await api(`/api/admin/compliance/${b.dataset.file}`, { method: 'PATCH', json: { status: 'filed', ...data } }); toast('Marked as filed.', 'ok'); compliance(); return true;
    })));
    content.querySelectorAll('[data-reopen]').forEach((b) => b.addEventListener('click', async () => { await act(b, 'Saving…', () => api(`/api/admin/compliance/${b.dataset.reopen}`, { method: 'PATCH', json: { status: 'pending' } })); compliance(); }));
    content.querySelectorAll('[data-edit]').forEach((b) => b.addEventListener('click', () => {
      const i = d.items.find((x) => String(x.id) === b.dataset.edit);
      const dlg = formDialog(`Edit · ${i.title}`, `<div class="two"><label class="field">Due date<input class="input" type="date" name="due_date" value="${esc(i.due_date)}"></label>
        <label class="field">Status<select class="input" name="status">${options([{ value: 'pending', label: 'Pending' }, { value: 'filed', label: 'Filed' }, { value: 'not_applicable', label: 'Not applicable' }], i.status)}</select></label></div>
        <label class="field">Notes<input class="input" name="notes" value="${esc(i.notes || '')}"></label>
        <button type="button" class="btn ghost small" id="comp-del" style="justify-self:start">Delete item</button>`, 'Save', async (data) => {
        await api(`/api/admin/compliance/${i.id}`, { method: 'PATCH', json: data }); toast('Saved.', 'ok'); compliance(); return true;
      });
      dlg.querySelector('#comp-del').addEventListener('click', async () => { if (await confirmDialog('Delete this item?', i.title, 'Delete')) { await api(`/api/admin/compliance/${i.id}`, { method: 'DELETE' }); dlg.close(); compliance(); } });
    }));
  }

  async function registers() {
    loading('Registers', '/registers');
    const d = await api('/api/admin/compliance');
    const period = d.periods[0] || lastMonth();
    view('Registers', '/registers', `<div class="panel stack"><div class="spread"><h3>Statutory registers</h3>
        <label class="row">Month ${d.periods.length ? `<select class="input" id="reg-period" style="width:auto">${options(d.periods, period)}</select>` : '<span class="faint">no payroll run yet</span>'}</label></div>
      ${table([{ label: 'Register', render: ([, name]) => `<b>${esc(name)}</b>` },
        { label: '', render: ([kind]) => (d.periods.length ? `<a class="btn ghost small" data-reg="${kind}" href="#">Download CSV</a>` : '') }], Object.entries(d.registers))}</div>`);
    content.querySelectorAll('[data-reg]').forEach((a) => a.addEventListener('click', (e) => {
      e.preventDefault();
      const month = document.getElementById('reg-period').value;
      window.location.href = `/api/admin/registers/${a.dataset.reg}?period=${encodeURIComponent(month)}`;
    }));
  }

  async function legal() {
    loading('Legal documents', '/legal');
    const d = await api('/api/admin/legal-documents');
    view('Legal documents', '/legal', `<div class="spread"><span></span><button class="btn" id="doc-add">Add document</button></div>
      <div class="panel">${table([
        { label: 'Document', render: (x) => `<b>${esc(x.title)}</b><div class="faint">${esc(x.kind)}${x.party ? ` · ${esc(x.party)}` : ''}</div>` },
        { label: 'Issued', render: (x) => date(x.issued_on) }, { label: 'Expires', render: (x) => date(x.expires_on) },
        { label: 'Status', render: (x) => pill(x.expiry_state, EXPIRY_NAMES[x.expiry_state]) },
        { label: '', render: (x) => `<div class="row">${x.storage_key ? `<a class="btn ghost small" href="/api/admin/legal-documents/${x.id}/file" target="_blank" rel="noopener">Open</a>` : ''}<button class="btn ghost small" data-edit="${x.id}">Edit</button></div>` }],
        d.documents, { empty: 'No documents yet. Add contracts, NDAs, licences and certificates with their expiry dates.' })}</div>`);
    const dialog = (x) => {
      const dlg = formDialog(x ? `Edit · ${x.title}` : 'Add document', `<label class="field">Title<input class="input" name="title" required value="${esc(x ? x.title : '')}"></label>
        <div class="two"><label class="field">Type<select class="input" name="kind">${options(d.kinds, x ? x.kind : 'Contract')}</select></label><label class="field">Other party <span class="hint">optional</span><input class="input" name="party" value="${esc(x ? x.party : '')}"></label></div>
        <div class="two"><label class="field">Issued on<input class="input" type="date" name="issued_on" value="${esc(x && x.issued_on ? x.issued_on : '')}"></label><label class="field">Expires on <span class="hint">leave empty if it does not expire</span><input class="input" type="date" name="expires_on" value="${esc(x && x.expires_on ? x.expires_on : '')}"></label></div>
        <label class="field">File <span class="hint">PDF, Word, PNG or JPG up to 15 MB${x && x.file_name ? ` · current: ${esc(x.file_name)}` : ''}</span><input class="input" type="file" name="file" accept=".pdf,.docx,.png,.jpg,.jpeg"></label>
        <label class="field">Notes<input class="input" name="notes" value="${esc(x ? x.notes : '')}"></label>
        ${x ? '<button type="button" class="btn ghost small" id="doc-del" style="justify-self:start">Delete document</button>' : ''}`, 'Save', async (_data, form) => {
        const body = new FormData(form);
        const r = await fetch(x ? `/api/admin/legal-documents/${x.id}` : '/api/admin/legal-documents', { method: 'POST', body, credentials: 'same-origin' });
        const out = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(out.detail || 'Could not save the document.');
        toast('Document saved.', 'ok'); legal(); return true;
      }, { wide: true });
      dlg.querySelector('#doc-del')?.addEventListener('click', async () => { if (await confirmDialog('Delete this document?', x.title, 'Delete')) { await api(`/api/admin/legal-documents/${x.id}`, { method: 'DELETE' }); dlg.close(); legal(); } });
    };
    document.getElementById('doc-add').addEventListener('click', () => dialog(null));
    content.querySelectorAll('[data-edit]').forEach((b) => b.addEventListener('click', () => dialog(d.documents.find((x) => String(x.id) === b.dataset.edit))));
  }

  async function acknowledgements() {
    loading('Policy acknowledgements', '/acknowledgements');
    const d = await api('/api/admin/policies/acknowledgements');
    view('Policy acknowledgements', '/acknowledgements', `<div class="panel">${table([
      { label: 'Policy', render: (p) => `<b>${esc(p.title)}</b><div class="faint">${esc(p.category)} · updated ${date(p.updated_at)}</div>` },
      { label: 'Acknowledged', cls: 'n', render: (p) => `${p.acknowledged} / ${p.employees}` },
      { label: '', render: (p) => { const pct = p.employees ? Math.round((100 * p.acknowledged) / p.employees) : 0; return `<div class="progress" style="min-width:120px"><i style="width:${pct}%"></i></div>`; } }],
      d.policies, { empty: 'No policies.' })}</div>`);
  }

  // ---------------------------------------------------------------- accounts & logs
  async function accounts() {
    loading('Staff accounts', '/accounts');
    const d = await api('/api/admin/accounts');
    let roleFilter = sessionStorage.getItem('acc-role') || 'staff';
    const draw = () => {
      const rows = d.accounts.filter((a) => (roleFilter === 'all' ? true : roleFilter === 'staff' ? a.role !== 'employee' : a.role === 'employee'));
      view('Staff accounts', '/accounts', `<div class="spread"><div class="filter-chips">${[['staff', 'HR & Admin'], ['employee', 'Employees'], ['all', 'All']].map(([k, v]) => `<button type="button" data-role="${k}" aria-pressed="${roleFilter === k}">${v}</button>`).join('')}</div>
          <button class="btn" id="new-staff">Add staff account</button></div>
        <div class="panel">${table([{ label: 'User ID', render: (a) => `<b>${esc(a.user_id)}</b>` }, { label: 'Name', render: (a) => `${esc(a.full_name)}<div class="faint">${esc(a.email)}</div>` },
          { label: 'Role', render: (a) => esc(ROLE_NAMES[a.role] || a.role) },
          { label: 'Status', render: (a) => (a.is_active ? (a.must_change_password ? pill('wait', 'temporary password') : pill('active')) : pill('exited', 'deactivated')) + (a.locked_until && new Date(a.locked_until) > new Date() ? ` ${pill('no', 'locked')}` : '') },
          { label: 'Last sign-in', render: (a) => date(a.last_login_at, true) },
          { label: '', render: (a) => (a.id === me.id ? '<span class="faint">you</span>' : `<div class="row"><button class="btn ghost small" data-reset="${a.id}">Reset password</button><button class="btn ghost small" data-toggle="${a.id}" data-active="${a.is_active}">${a.is_active ? 'Deactivate' : 'Reactivate'}</button></div>`) }], rows)}</div>`);
      content.querySelectorAll('[data-role]').forEach((b) => b.addEventListener('click', () => { roleFilter = b.dataset.role; sessionStorage.setItem('acc-role', roleFilter); draw(); }));
      document.getElementById('new-staff').addEventListener('click', () => formDialog('Add staff account', `<div class="two"><label class="field">Full name<input class="input" name="full_name" required></label><label class="field">Work email<input class="input" type="email" name="email" required></label></div>
        <label class="field">Role<select class="input" name="role">${options([{ value: 'hr', label: 'HR (KZH…)' }, { value: 'hr_admin', label: 'HR administrator (KZH…)' }, { value: 'admin', label: 'Admin (KZA…)' }])}</select></label>`, 'Create and email', async (data) => {
        const r = await api('/api/admin/accounts', { json: data });
        toast(r.message, r.email && r.email.sent ? 'ok' : 'error'); accounts(); return true;
      }));
      content.querySelectorAll('[data-reset]').forEach((b) => b.addEventListener('click', async () => {
        if (!(await confirmDialog('Reset password?', 'A temporary password is emailed and all their sessions are signed out.', 'Reset'))) return;
        const r = await act(b, 'Resetting…', () => api(`/api/admin/accounts/${b.dataset.reset}/reset-password`, { method: 'POST' }));
        if (r) toast(r.message, r.ok ? 'ok' : 'error');
      }));
      content.querySelectorAll('[data-toggle]').forEach((b) => b.addEventListener('click', async () => { const r = await act(b, 'Saving…', () => api(`/api/admin/accounts/${b.dataset.toggle}/active`, { json: { active: b.dataset.active !== '1' } }), 'Account updated.'); if (r) accounts(); }));
    };
    draw();
  }

  let emailStatus = '';
  async function emails() {
    loading('Email log', '/emails');
    const d = await api(`/api/admin/emails${emailStatus ? `?status=${emailStatus}` : ''}`);
    view('Email log', '/emails', `<div class="panel stack"><div class="spread"><div><h3>Delivery check</h3><p class="faint" style="margin:.2rem 0 0">Sending as ${esc(d.sender)} via ${esc(d.backend)}</p></div>
        <form class="row" id="test-form"><input class="input" type="email" name="to" placeholder="name@company.com" style="width:260px" required><button class="btn">Send test email</button></form></div>
        <div id="test-result"></div></div>
      <div class="filter-chips">${[['', 'All'], ['failed', 'Failed'], ['sent', 'Sent']].map(([k, v]) => `<button type="button" data-status="${k}" aria-pressed="${emailStatus === k}">${v}</button>`).join('')}</div>
      <div class="panel">${table([{ label: 'Sent', render: (e) => date(e.created_at, true) }, { label: 'To', render: (e) => esc(e.recipient) }, { label: 'Email', render: (e) => `${esc(e.subject)}<div class="faint">${esc(label(e.kind))}</div>` },
        { label: 'Via', render: (e) => esc(e.backend) }, { label: 'Status', render: (e) => pill(e.status === 'sent' ? 'sent' : 'failed', e.status) + (e.error ? `<div class="faint">${esc(e.error)}</div>` : '') }], d.emails, { empty: 'No emails.' })}</div>`);
    content.querySelectorAll('[data-status]').forEach((b) => b.addEventListener('click', () => { emailStatus = b.dataset.status; emails(); }));
    const form = document.getElementById('test-form');
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const r = await act(form.querySelector('button'), 'Sending…', () => api('/api/admin/emails/test', { json: { to: form.to.value } }));
      if (!r) return;
      document.getElementById('test-result').innerHTML = r.sent
        ? `<div class="banner"><div><b>Sent to ${esc(r.to)}</b><p>The mail server accepted it. If it does not arrive, check the recipient's spam or quarantine folder, and that the sending domain has SPF and DKIM records.</p></div></div>`
        : `<div class="banner bad"><div><b>Not sent to ${esc(r.to)}</b><p>${esc(r.error)}</p></div></div>`;
    });
  }

  async function audit() {
    loading('Audit log', '/audit');
    const q = sessionStorage.getItem('audit-q') || '';
    const d = await api(`/api/admin/audit${q ? `?q=${encodeURIComponent(q)}` : ''}`);
    view('Audit log', '/audit', `<div class="toolbar"><input class="input" type="search" id="audit-q" placeholder="Search user ID, action or record" value="${esc(q)}"></div>
      <div class="panel">${table([{ label: 'When', render: (e) => date(e.created_at, true) }, { label: 'Actor', render: (e) => esc(e.actor) },
      { label: 'Action', render: (e) => esc(label(e.action)) }, { label: 'Record', render: (e) => `${esc(e.entity)} ${esc(e.entity_id)}` }, { label: 'Detail', render: (e) => `<span class="faint">${esc(JSON.stringify(e.detail || {})).slice(0, 140)}</span>` }], d.events)}</div>`);
    let timer;
    const box = document.getElementById('audit-q');
    if (q) { box.focus(); box.setSelectionRange(q.length, q.length); }
    box.addEventListener('input', (e) => { clearTimeout(timer); timer = setTimeout(() => { sessionStorage.setItem('audit-q', e.target.value.trim()); audit(); }, 400); });
  }

  // Close any open drawer when navigating.
  window.addEventListener('hashchange', () => closeDrawer());
  boot();
})();
