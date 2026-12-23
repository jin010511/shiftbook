/* Shiftbook web UI — plain vanilla JS, no build step, no external dependencies. */
(() => {
  'use strict';

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  const DEBRIEF_QUESTIONS = [
    'Any problems this shift?',
    'Anything new you learned?',
    'What should the next shift know?',
    'Any tasks left undone?',
  ];
  const DEBRIEF_PLACEHOLDERS = [
    'e.g. Oven #1 timer beeped at 16:30; reset with a 3-second hold.',
    'e.g. When the left oven tray sticks, lift the right edge first.',
    'e.g. Mop kitchen was not finished; handheld vacuum battery still charging.',
    'e.g. Mop kitchen and turn off hot water boiler.',
  ];

  const SCENARIOS = [
    { tag: 'Refund · opened food', title: 'Opened cake box', question: 'A customer wants a refund for an opened cake box. Can I approve it?' },
    { tag: 'Refund · above limit', title: '45,000 won refund', question: 'Customer asks for a 45,000 won refund with a receipt for an unopened cake. Can I process it?' },
    { tag: 'Refund · within limit', title: '28,000 won refund', question: 'Refund 28,000 won for an unopened item with receipt.' },
    { tag: 'Delivery · after 22:00', title: 'Driver inside the kitchen?', question: 'A delivery driver asks to wait inside the kitchen after 22:00.' },
    { tag: 'Delivery · before 22:00', title: 'Driver at 21:50', question: 'A delivery driver asks to come into the kitchen to collect an order at 21:50.' },
    { tag: 'Age check · 17', title: 'Canned sparkling wine', question: 'A 17-year-old wants to buy a can of sparkling wine.' },
  ];

  const ASK_EXAMPLES = [
    'The walk-in chiller is beeping three times. What should I do?',
    'POS card reader is frozen — what do I do?',
    'Does the hazelnut latte contain tree nuts?',
    'A customer wants a refund for an opened cake box. Can I approve it?',
  ];

  const ROLE_PERSON = { manager: 'E01', staff: 'E04', new_hire: 'E09' };
  const ROLE_LABEL = { manager: 'Manager', staff: 'Staff', new_hire: 'New Hire', assistant: 'Agent' };

  const state = {
    health: null,
    employees: [],
    shifts: [],
    workDates: [],
    demoDate: null,
    boardDate: null,
    selectedShiftId: null,
    dayDetails: [],
    viewRole: 'manager',
    tab: 'board',
    gapData: null,
    auditFilter: 'all',
    auditData: null,
    decisionCard: null,
    decisionExplanation: null,
    lastDecisionId: null,
    lastScenario: null,
    rerunNotice: null,
    approvals: {},
    askResult: null,
    loaded: { board: false, ask: false, decision: false, gaps: false, audit: false },
  };

  // ---------------------------------------------------------------- helpers
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

  function esc(value) {
    return String(value === null || value === undefined ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function fmtDate(iso) {
    const m = String(iso || '').match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!m) return iso ? String(iso) : '—';
    return `${MONTHS[Number(m[2]) - 1]} ${Number(m[3])}, ${m[1]}`;
  }

  function fmtWhen(iso) {
    const m = String(iso || '').match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/);
    if (!m) return iso ? String(iso) : '—';
    const base = `${MONTHS[Number(m[2]) - 1]} ${Number(m[3])}`;
    return m[4] ? `${base} · ${m[4]}:${m[5]}` : base;
  }

  function fmtDateLong(iso) {
    const m = String(iso || '').match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!m) return String(iso || '');
    const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
    return `${DAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
  }

  function fmtTime(iso) {
    const m = String(iso || '').match(/T(\d{2}):(\d{2})/);
    return m ? `${m[1]}:${m[2]}` : '';
  }

  function fmtScore(score) {
    if (score === null || score === undefined || Number.isNaN(Number(score))) return '—';
    return Number(score).toFixed(2);
  }

  function shortHash(h) { return h ? `${String(h).slice(0, 12)}…` : '—'; }

  function compactJson(value) {
    let s;
    try { s = JSON.stringify(value); } catch (e) { s = String(value); }
    if (!s) return '—';
    return s.length > 170 ? `${s.slice(0, 169)}…` : s;
  }

  function roleLabel(key) { return ROLE_LABEL[key] || (key ? String(key) : '—'); }

  function claimLabel(ct) {
    if (!ct) return 'Memory';
    const s = String(ct).replace(/_/g, ' ');
    return s.charAt(0).toUpperCase() + s.slice(1);
  }

  function employeeName(id) {
    const e = state.employees.find(x => x.id === id);
    return e ? e.name : (id || '—');
  }

  function employeeById(id) { return state.employees.find(x => x.id === id) || null; }

  async function api(path, options = {}) {
    const res = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...options });
    let data = null;
    try { data = await res.json(); } catch (e) { /* no body */ }
    if (!res.ok) {
      const detail = data && (data.detail || data.message);
      const msg = typeof detail === 'string' ? detail
        : Array.isArray(detail) ? detail.map(d => d.msg || JSON.stringify(d)).join('; ')
        : `Request failed (${res.status})`;
      throw new Error(msg);
    }
    return data;
  }

  let toastTimer = null;
  function toast(message, kind = 'info') {
    const el = $('#toast');
    el.textContent = message;
    el.classList.toggle('is-error', kind === 'error');
    el.classList.add('is-visible');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('is-visible'), 3200);
  }

  // ----------------------------------------------------------------- badges
  function bandBadge(band) {
    const b = String(band || 'Low').toLowerCase();
    const cls = b === 'high' ? 'sage' : b === 'mid' ? 'amber' : 'terra';
    const ico = b === 'high' ? '✓' : b === 'mid' ? '◐' : '!';
    return `<span class="badge badge-${cls}"><span class="ico">${ico}</span>${esc(String(band || 'Low').toUpperCase())} confidence</span>`;
  }

  function verdictBadge(verdict, large = false) {
    const map = {
      ALLOW: { cls: 'sage', ico: '✓', label: 'ALLOW' },
      MANAGER_APPROVAL: { cls: 'amber', ico: '⚠', label: 'MANAGER APPROVAL' },
      DENY: { cls: 'terra', ico: '✕', label: 'DENY' },
    };
    const m = map[verdict] || { cls: 'muted', ico: '•', label: verdict || '—' };
    return `<span class="badge badge-${m.cls} ${large ? 'badge-lg' : ''}"><span class="ico">${m.ico}</span>${esc(m.label)}</span>`;
  }

  function stat(value, label, tone = '') {
    return `<div class="stat ${tone ? `is-${tone}` : ''}">
      <div class="stat-value">${esc(String(value))}</div>
      <div class="stat-label">${esc(label)}</div>
    </div>`;
  }

  // -------------------------------------------------------------- markdown
  function renderMarkdown(md) {
    const lines = String(md || '').split('\n');
    const out = [];
    let inList = false;
    const closeList = () => { if (inList) { out.push('</ul>'); inList = false; } };
    const inline = (s) => esc(s)
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/_\(([^()]*)\)_/g, '<em>($1)</em>')
      .replace(/(^|[\s(])_([^_]+)_(?=[\s.,;:!?)]|$)/g, '$1<em>$2</em>');

    for (const raw of lines) {
      const line = raw.replace(/\s+$/, '');
      if (!line.trim()) { closeList(); continue; }
      if (/^---+\s*$/.test(line)) { closeList(); out.push('<hr>'); continue; }
      if (line.startsWith('# ')) { closeList(); out.push(`<h2>${inline(line.slice(2))}</h2>`); continue; }
      if (line.startsWith('## ')) { closeList(); out.push(`<h3>${inline(line.slice(3))}</h3>`); continue; }
      if (line.startsWith('> ')) { closeList(); out.push(`<p class="md-quote">${inline(line.slice(2))}</p>`); continue; }
      if (line.startsWith('- [ ] ')) {
        if (!inList) { out.push('<ul class="md-list">'); inList = true; }
        out.push(`<li class="md-item-open">${inline(line.slice(6))}</li>`);
        continue;
      }
      if (line.startsWith('- ') || line.startsWith('* ')) {
        if (!inList) { out.push('<ul class="md-list">'); inList = true; }
        out.push(`<li>${inline(line.slice(2))}</li>`);
        continue;
      }
      closeList();
      out.push(`<p>${inline(line)}</p>`);
    }
    closeList();
    return out.join('\n');
  }

  // ------------------------------------------------------------ citations
  function citationCard(c) {
    const src = c.source || 'knowledge';
    let label = src === 'memory' ? 'Memory' : src === 'conversation' ? 'Conversation' : 'Knowledge';
    let cls = src === 'memory' ? 'amber' : src === 'conversation' ? 'muted' : 'espresso';
    if (src === 'knowledge' && c.status === 'promoted') { label = 'Learning'; cls = 'sage'; }
    if (src === 'memory' && c.status === 'promoted') { label = 'Learning'; cls = 'sage'; }
    const meta = [];
    if (c.date) meta.push(fmtDate(c.date));
    if (c.author) meta.push(employeeById(c.author) ? employeeName(c.author) : c.author);
    if (c.status) meta.push(c.status);
    return `<article class="citation citation-${cls}">
      <header class="citation-head">
        <span class="tag tag-${cls === 'espresso' ? 'espresso' : cls}">${esc(label)}</span>
        <span class="citation-ref">${esc(c.ref || '')}</span>
        ${c.score !== null && c.score !== undefined ? `<span class="citation-score">score ${fmtScore(c.score)}</span>` : ''}
      </header>
      ${c.title ? `<div class="citation-title">${esc(c.title)}</div>` : ''}
      <p class="citation-text">${esc(c.text || '')}</p>
      ${meta.length ? `<footer class="citation-meta">${esc(meta.join(' · '))}</footer>` : ''}
    </article>`;
  }

  function employeeOptions(selectedId) {
    return state.employees
      .slice()
      .sort((a, b) => a.id.localeCompare(b.id))
      .map(e => `<option value="${esc(e.id)}" ${e.id === selectedId ? 'selected' : ''}>${esc(e.name)} — ${esc(roleLabel(e.role_key))}</option>`)
      .join('');
  }

  // ================================================================ INIT
  async function init() {
    bindEvents();
    syncStickyOffsets();
    window.addEventListener('resize', syncStickyOffsets);
    try {
      const [health, emps, shifts] = await Promise.all([
        api('/api/health'), api('/api/employees'), api('/api/shifts'),
      ]);
      state.health = health;
      state.employees = emps.employees || [];
      state.shifts = shifts.shifts || [];
      state.workDates = shifts.work_dates || [];
      state.demoDate = shifts.demo_date;
      state.boardDate = shifts.demo_date;
      state.selectedShiftId = pickDefaultShiftFor(state.boardDate);

      renderHeader();
      populateSelects();
      renderBoardDateOptions();
      renderAskExamples();
      renderScenarios();
      if (health.gaps && health.gaps.probed) setGapBadge(health.gaps.open);

      await loadBoard();
      state.loaded.board = true;
    } catch (err) {
      $('#board-shifts').innerHTML = `<div class="card"><div class="empty">Could not reach the Shiftbook API: ${esc(err.message)}</div></div>`;
      toast(err.message, 'error');
    }
  }

  function renderHeader() {
    const h = state.health;
    if (!h) return;
    const mode = h.meko_mode || 'fake';
    const pill = $('#meko-pill');
    pill.textContent = mode === 'fake' ? 'Meko: demo (FakeMeko)' : `Meko: ${mode} Meko`;
    pill.title = h.meko_note || '';
    pill.classList.add(mode === 'fake' ? 'is-fake' : `is-${mode}`);
    const dp = $('#datapack-pill');
    dp.textContent = `Datapack · ${h.datapack.name}`;
    dp.title = `Knowledge docs ${h.datapack.knowledge_documents} · memories ${h.datapack.memories_total} `
      + `(${h.datapack.memories_promoted} promoted) · self-learning: ${h.datapack.selflearning}`;
  }

  function populateSelects() {
    $('#ask-employee').innerHTML = employeeOptions('E09');
    $('#decide-employee').innerHTML = employeeOptions('E09');
    $('#role-select').value = state.viewRole;
  }

  function renderBoardDateOptions() {
    const sel = $('#board-date');
    sel.innerHTML = state.workDates.slice().reverse()
      .map(d => `<option value="${esc(d)}">${esc(fmtDateLong(d))}${d === state.demoDate ? ' · latest' : ''}</option>`)
      .join('');
    sel.value = state.boardDate;
  }

  function pickDefaultShiftFor(dateIso) {
    const day = state.shifts.filter(s => s.work_date === dateIso);
    if (!day.length) return null;
    const close = day.find(s => s.kind === 'close');
    return (close || day[day.length - 1]).id;
  }

  // ============================================================ SHIFT BOARD
  async function loadBoard() {
    const dayShifts = state.shifts.filter(s => s.work_date === state.boardDate);
    if (!dayShifts.length) {
      state.dayDetails = [];
      renderBoard();
      return;
    }
    try {
      const details = await Promise.all(dayShifts.map(s => api(`/api/shifts/${encodeURIComponent(s.id)}`)));
      state.dayDetails = details;
      if (!details.some(d => d.shift.id === state.selectedShiftId)) {
        state.selectedShiftId = pickDefaultShiftFor(state.boardDate);
      }
      renderBoard();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  function renderBoard() {
    const details = state.dayDetails || [];
    const dayShifts = details.map(d => d.shift);
    const dateLabel = fmtDateLong(state.boardDate);

    const notes = {
      manager: 'Viewing as Manager Ji-woo Han (maintainer). You can approve decision cards and answer gaps — both promote a memory to shared Learnings.',
      staff: 'Viewing as Staff Do-yun Kang (contributor). You can ask, run decisions and close shifts; only the manager can promote a ruling to Learnings or answer a gap.',
      new_hire: 'Viewing as New Hire Hana Seo (viewer, joined 19 Jun 2026). Start with the Handoff Brief below — then ask Recall anything on your solo shift.',
    };
    const note = $('#board-role-note');
    note.textContent = notes[state.viewRole] || '';
    note.hidden = false;

    const undone = dayShifts.reduce((n, s) => n + s.tasks_undone, 0);
    const openInc = details.length && details[0].open_incidents ? details[0].open_incidents.length : 0;
    const briefs = dayShifts.filter(s => s.handover && s.handover.generated).length;
    const acked = dayShifts.filter(s => s.handover && s.handover.acknowledged).length;

    $('#board-stats').innerHTML = [
      stat(dayShifts.length, `shifts · ${dateLabel}`),
      stat(undone, 'open checklist items', undone ? 'amber' : 'sage'),
      stat(openInc, 'open incidents (store-wide)', openInc ? 'terra' : 'sage'),
      stat(`${acked}/${briefs}`, 'handoff briefs acknowledged', briefs && acked === briefs ? 'sage' : ''),
    ].join('');

    $('#board-shifts').innerHTML = details.map(shiftCardHtml).join('')
      || '<div class="card"><div class="empty">No shifts on this date.</div></div>';

    renderHandoverPanel();
  }

  function shiftCardHtml(detail) {
    const s = detail.shift;
    const selected = s.id === state.selectedShiftId;
    const pct = s.tasks_total ? Math.round((s.tasks_done / s.tasks_total) * 100) : 0;
    const hours = `${fmtTime(s.started_at)} – ${fmtTime(s.ended_at)}`;

    const tasksHtml = (detail.tasks || []).map(t => `
      <li class="${t.done ? 'is-done' : 'is-undone'}">
        <span class="check">${t.done ? '✓' : '○'}</span>
        <span>${esc(t.label)}${t.done ? '' : ' <span class="tag tag-terra">open</span>'}</span>
      </li>`).join('');

    const seen = new Set();
    const incidents = [...(detail.open_incidents || []), ...(detail.incidents || [])]
      .filter(i => { if (seen.has(i.id)) return false; seen.add(i.id); return true; });
    const incHtml = incidents.length
      ? `<ul class="incident-list">${incidents.map(i => `
          <li class="${i.status === 'open' ? 'is-open' : ''}">
            <span class="dot"></span>
            <span><span class="inc-id">${esc(i.id)}</span> ${esc(i.description)} ${i.status === 'open' ? '<span class="tag tag-terra">open</span>' : ''}</span>
          </li>`).join('')}</ul>`
      : '<p class="empty">No incidents logged for this shift.</p>';

    const inherited = detail.inherited_handover
      ? `<div class="inherit-line">↳ Inherits brief from <strong>${esc(detail.inherited_handover.from_shift_id)}</strong> · ${
          detail.inherited_handover.acknowledged
            ? `acknowledged by ${esc((detail.inherited_handover.acknowledged_by || {}).name || 'staff')}`
            : 'not yet acknowledged'}</div>`
      : '';

    let briefTag = '<span class="tag tag-muted">no brief yet</span>';
    if (s.handover && s.handover.generated) {
      briefTag = s.handover.acknowledged
        ? '<span class="tag tag-sage">acknowledged</span>'
        : '<span class="tag tag-amber">brief ready</span>';
    }

    return `<article class="card shift-card ${selected ? 'is-selected' : ''}" data-shift-id="${esc(s.id)}" tabindex="0" role="button" aria-pressed="${selected}" aria-label="View handoff brief for ${esc(s.id)}">
      <header class="shift-head">
        <span class="kind-badge kind-${esc(s.kind)}">${esc(String(s.kind).toUpperCase())}</span>
        <div class="shift-who"><strong>${esc(s.employee_name)}</strong><span>${esc(hours)} · ${esc(s.id)}</span></div>
        <span class="progress-tag">${s.tasks_done} / ${s.tasks_total} done</span>
      </header>
      <div class="progress ${s.tasks_undone ? 'is-partial' : ''}"><span style="width:${pct}%"></span></div>
      <div class="mini-title">Checklist</div>
      <ul class="checklist">${tasksHtml}</ul>
      <div class="mini-title">Incidents</div>
      ${incHtml}
      ${inherited}
      <div class="shift-foot">
        <span>${selected ? 'Handoff brief shown below ↓' : 'Select to view this shift’s handoff brief'}</span>
        ${briefTag}
      </div>
    </article>`;
  }

  function renderHandoverPanel() {
    const box = $('#board-handover');
    const detail = (state.dayDetails || []).find(d => d.shift.id === state.selectedShiftId);
    if (!detail) {
      box.innerHTML = '<div class="empty">Select a shift to see its handoff brief.</div>';
      return;
    }
    const s = detail.shift;
    const rec = detail.handover;
    const title = `Handoff Brief — ${fmtDateLong(s.work_date)} · ${String(s.kind).toUpperCase()}`;
    const statusBadge = rec
      ? (rec.acknowledged
        ? '<span class="badge badge-sage"><span class="ico">✓</span>Acknowledged</span>'
        : '<span class="badge badge-amber"><span class="ico">◔</span>Awaiting next shift</span>')
      : '<span class="badge badge-muted"><span class="ico">·</span>Not generated</span>';

    let body = '';
    if (rec) {
      const next = rec.next_shift;
      const nextLine = next
        ? `${esc(next.employee_name)}<small>${esc(fmtDateLong(next.work_date))} · ${esc(String(next.kind).toUpperCase())} · ${esc(next.id)}</small>`
        : 'Next morning OPEN<small>outside the 21-day synthetic window</small>';
      const ackHtml = rec.acknowledged
        ? `<div class="ack-banner is-acked"><span>✓</span><span>Acknowledged by <strong>${esc((rec.acknowledged_by || {}).name || '—')}</strong> (${esc(roleLabel((rec.acknowledged_by || {}).role_key))}) · ${esc(fmtWhen(rec.acknowledged_at))}</span></div>`
        : `<div class="ack-banner is-pending">
            <span>◔</span><span>The next shift has not acknowledged this brief yet.</span>
            <span class="spacer"></span>
            <form class="ack-form" id="handover-ack-form">
              <select id="handover-ack-employee" aria-label="Acknowledge as">${employeeOptions(defaultAckEmployee(detail))}</select>
              <button class="btn btn-sage btn-sm" type="submit">Acknowledge brief</button>
            </form>
          </div>`;
      const debriefNote = rec.debrief && rec.debrief.memory_id
        ? `<p class="hint" style="margin-bottom:10px">Debrief saved as a conversation turn · lesson stored as private memory <code>${esc(rec.debrief.memory_id)}</code> (candidate for promotion).</p>`
        : '';
      body = `
        <div class="meta-grid">
          <div class="meta-item"><div class="k">Prepared by</div><div class="v">${esc(rec.employee_name)}<small>Outgoing ${esc(String(s.kind).toUpperCase())} · ${esc(s.id)}</small></div></div>
          <div class="meta-item"><div class="k">Next shift</div><div class="v">${nextLine}</div></div>
          <div class="meta-item"><div class="k">Generated</div><div class="v">${esc(fmtWhen(rec.generated_at))}<small>confidence ${esc(rec.band || '—')} · ${(rec.open_incidents || []).length} open incident(s)</small></div></div>
          <div class="meta-item"><div class="k">Meko artifact</div><div class="v"><code>${esc(shortHash(rec.content_hash))}</code><small>${esc(rec.filename)}</small></div></div>
        </div>
        ${ackHtml}
        ${debriefNote}
        <div class="brief-body">${renderMarkdown(rec.brief_markdown)}</div>
        <details class="deep-details"><summary>Raw markdown artifact</summary><pre>${esc(rec.brief_markdown)}</pre></details>`;
    } else {
      body = `<div class="empty">No handoff brief has been generated for <strong>${esc(s.id)}</strong> yet. Record the debrief below and let Handover write one from open tasks + Meko context.</div>`;
    }

    const debriefFields = DEBRIEF_QUESTIONS.map((q, i) => `
      <div class="field">
        <label for="debrief-${i}">${esc(q)}</label>
        <textarea id="debrief-${i}" data-debrief-index="${i}" rows="2" maxlength="600" placeholder="${esc(DEBRIEF_PLACEHOLDERS[i])}"></textarea>
      </div>`).join('');

    box.innerHTML = `
      <div class="handover-head">
        <div class="handover-title">
          <p class="eyebrow">Handover agent · artifact_put</p>
          <h2>${esc(title)}</h2>
          <span class="handover-filename">${rec ? esc(rec.filename) : 'handoff-brief-&lt;date&gt;-&lt;kind&gt;.md'}</span>
        </div>
        <div class="btn-row">${statusBadge}</div>
      </div>
      ${body}
      <details class="debrief-box" id="debrief-box">
        <summary>4-question debrief &amp; rebuild <span class="muted">— optional; a new lesson becomes a candidate memory</span></summary>
        <div class="debrief-grid">${debriefFields}</div>
      </details>
      <div class="action-row">
        <button class="btn ${rec ? 'btn-secondary' : 'btn-primary'}" type="button" id="handover-generate">${rec ? 'Regenerate brief' : 'Generate handoff brief'}</button>
        <span class="hint">${rec ? 'Regenerating resets the acknowledgement.' : `Reads ${esc(s.id)}’s open tasks, open incidents and Meko context.`}</span>
      </div>`;
  }

  function defaultAckEmployee(detail) {
    if (detail.next_shift && detail.next_shift.employee_id) return detail.next_shift.employee_id;
    return ROLE_PERSON[state.viewRole];
  }

  async function generateHandover() {
    const detail = (state.dayDetails || []).find(d => d.shift.id === state.selectedShiftId);
    if (!detail) return;
    const answers = DEBRIEF_QUESTIONS.map((q, i) => {
      const el = document.getElementById(`debrief-${i}`);
      return el ? el.value.trim() : '';
    });
    const payload = { shift_id: detail.shift.id, employee_id: detail.shift.employee_id };
    if (answers.some(Boolean)) {
      const debrief = {};
      DEBRIEF_QUESTIONS.forEach((q, i) => { debrief[q] = answers[i]; });
      payload.debrief = debrief;
    }
    const btn = document.getElementById('handover-generate');
    if (btn) { btn.disabled = true; btn.textContent = 'Writing brief…'; }
    try {
      await api('/api/handover', { method: 'POST', body: JSON.stringify(payload) });
      await loadBoard();
      toast(payload.debrief ? 'Handoff brief generated · lesson saved to memory' : 'Handoff brief generated');
    } catch (err) {
      toast(err.message, 'error');
      if (btn) { btn.disabled = false; btn.textContent = 'Generate handoff brief'; }
    }
  }

  async function acknowledgeHandover() {
    const sel = document.getElementById('handover-ack-employee');
    const worker = sel ? sel.value : ROLE_PERSON[state.viewRole];
    try {
      const out = await api('/api/handover/acknowledge', {
        method: 'POST',
        body: JSON.stringify({ shift_id: state.selectedShiftId, employee_id: worker }),
      });
      await loadBoard();
      toast(`Brief acknowledged by ${out.handover.acknowledged_by.name}`);
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  // =================================================================== ASK
  function renderAskExamples() {
    $('#ask-examples').innerHTML = ASK_EXAMPLES
      .map(q => `<button class="chip" type="button" data-example="${esc(q)}">${esc(q)}</button>`)
      .join('');
  }

  async function submitAsk(question, employeeId) {
    const q = String(question || '').trim();
    if (!q) return;
    const btn = $('#ask-submit');
    if (btn) { btn.disabled = true; btn.textContent = 'Asking…'; }
    try {
      const out = await api('/api/ask', { method: 'POST', body: JSON.stringify({ question: q, employee_id: employeeId }) });
      state.askResult = out;
      if (out.route === 'auditor' && out.decision_card) {
        state.decisionCard = out.decision_card;
        state.decisionExplanation = out.explanation;
        state.lastDecisionId = out.decision_card.id;
        state.lastScenario = null;
        state.rerunNotice = null;
      }
      renderAskResult();
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = 'Ask Recall'; }
    }
  }

  function renderAskResult() {
    const box = $('#ask-result');
    const out = state.askResult;
    if (!out) { box.innerHTML = ''; return; }

    if (out.route === 'recall') {
      const c = out.answer_card;
      const missing = c.missing || [];
      const missingLabels = {
        no_matching_context: 'No matching context was found in memory, knowledge or conversations.',
        low_confidence_match: 'The best match is low-confidence — double-check with the manager before acting.',
        no_conversation: 'No shift conversation was searched.',
      };
      const citesHtml = c.citations && c.citations.length
        ? `<div class="citation-grid">${c.citations.map(citationCard).join('')}</div>`
        : '<div class="missing-box">No source → no answer. Record this as a gap in <strong>Gap Radar</strong>, or ask the manager.</div>';
      const buckets = c.buckets || {};
      box.innerHTML = `
        <article class="answer-card">
          <div class="answer-head">
            ${bandBadge(c.band)}
            <span class="tag tag-espresso">Recall</span>
            <span class="answer-by">asked by ${esc(c.employee_name)}</span>
          </div>
          <h2 class="answer-q">${esc(c.question)}</h2>
          <div class="answer-meta">
            <span>Sources cited <strong>${(c.citations || []).length}</strong></span>
            <span>Memory <strong>${buckets.memory || 0}</strong></span>
            <span>Knowledge <strong>${buckets.knowledge || 0}</strong></span>
            <span>Conversation <strong>${buckets.conversation || 0}</strong></span>
            <span>Top score <strong>${fmtScore(c.score)}</strong></span>
          </div>
          <p class="answer-text">${esc(c.answer || '')}</p>
          ${missing.length ? `<div class="missing-box"><strong>What is missing</strong><ul>${missing.map(m => `<li>${esc(missingLabels[m] || m)}</li>`).join('')}</ul></div>` : ''}
          <div class="section-label">Sources cited</div>
          ${citesHtml}
        </article>`;
      return;
    }

    const card = out.decision_card;
    box.innerHTML = `
      <article class="answer-card">
        <div class="answer-head">
          ${verdictBadge(card.verdict)}
          <span class="tag tag-amber">Routed to Auditor</span>
        </div>
        <h2 class="answer-q">${esc(card.question)}</h2>
        <p class="answer-by">This is a sensitive question — Recall does not answer it freely and handed it to the Auditor.</p>
        <p class="answer-text">${esc(card.answer || '')}</p>
        <div class="btn-row">
          <button class="btn btn-primary" type="button" data-action="open-decision">Open the full Decision Card &amp; Explanation →</button>
          <span class="hint">Decision <code>${esc(card.id)}</code> · rules: ${esc((card.rule_keys || []).join(', '))}</span>
        </div>
      </article>`;
  }

  // ============================================================== DECISION
  function renderScenarios() {
    $('#decision-scenarios').innerHTML = SCENARIOS.map((sc, i) => `
      <button class="scenario-card ${state.lastScenario === i ? 'is-active' : ''}" type="button" data-scenario="${i}">
        <span class="scenario-tag">${esc(sc.tag)}</span>
        <span class="scenario-title">${esc(sc.title)}</span>
        <span class="scenario-q">${esc(sc.question)}</span>
      </button>`).join('');
  }

  async function runDecide(question, employeeId, scenarioIndex = null) {
    const q = String(question || '').trim();
    if (!q) return;
    const box = $('#decision-result');
    box.innerHTML = '<div class="card"><div class="empty">Running the Auditor — store rules → context_search → trace…</div></div>';
    try {
      const out = await api('/api/decide', { method: 'POST', body: JSON.stringify({ question: q, employee_id: employeeId }) });
      state.decisionCard = out.decision_card;
      state.decisionExplanation = out.explanation;
      state.lastDecisionId = out.decision_card.id;
      state.lastScenario = scenarioIndex;
      state.rerunNotice = null;
      renderScenarios();
      renderDecision();
    } catch (err) {
      box.innerHTML = `<div class="card"><div class="empty">${esc(err.message)}</div></div>`;
      toast(err.message, 'error');
    }
  }

  function renderDecision() {
    const box = $('#decision-result');
    const card = state.decisionCard;
    if (!card) {
      box.innerHTML = '<div class="card"><div class="empty">Choose a scenario above to run the Auditor.</div></div>';
      return;
    }
    const explanation = state.decisionExplanation || [];
    const rules = card.rules || [];
    const evidence = card.evidence || {};
    const cites = evidence.citations || [];
    const trace = card.trace || [];
    const canManage = state.viewRole === 'manager';
    const approval = (state.approvals || {})[card.id];

    const rulesTable = rules.length ? `
      <table class="rule-table">
        <thead><tr><th>Key</th><th>Value</th><th>Note</th></tr></thead>
        <tbody>${rules.map(r => `<tr><td>${esc(r.key)}</td><td>${esc(String(r.value))}</td><td>${esc(r.note || '')}</td></tr>`).join('')}</tbody>
      </table>` : '';

    const reasonsHtml = (card.reasons || []).length
      ? `<ul class="reason-list">${card.reasons.map(r => `<li>${esc(r)}</li>`).join('')}</ul>`
      : '<p class="hint">Seeded decision — the rule keys are shown in the audit log.</p>';

    const changeHtml = (card.what_would_change || []).length
      ? `<ul class="bullet-list">${card.what_would_change.map(r => `<li>${esc(r)}</li>`).join('')}</ul>`
      : '<p class="hint">—</p>';

    const stepsHtml = (card.next_steps || []).length
      ? `<ol class="bullet-list ordered">${card.next_steps.map(s => `<li>${esc(s)}</li>`).join('')}</ol>`
      : '';

    const missingHtml = (card.missing || []).length
      ? `<div class="missing-box"><strong>Missing to decide fully:</strong> ${esc(card.missing.join(', '))}</div>` : '';

    const priorHtml = (evidence.prior_decision_ids || []).length
      ? `<div class="inline-chips"><span class="hint" style="align-self:center">Similar past decisions:</span>${evidence.prior_decision_ids.map(id => `<span class="mini-code">${esc(id)}</span>`).join('')}</div>` : '';

    const evidenceHtml = cites.length ? `
      <div class="section-label">Evidence — Meko sources <span class="muted">(confidence ${esc(evidence.band || '—')} · memory ${esc(String((evidence.buckets || {}).memory ?? 0))} · knowledge ${esc(String((evidence.buckets || {}).knowledge ?? 0))} · conversation ${esc(String((evidence.buckets || {}).conversation ?? 0))})</span></div>
      <div class="citation-grid">${cites.map(citationCard).join('')}</div>`
      : '<p class="hint" style="margin-top:8px">No Meko evidence matched — the verdict rests on the Postgres store rules only.</p>';

    const explainHtml = explanation.length ? `
      <section class="block explain-block">
        <h3>Explain this decision in 2 minutes</h3>
        <ol class="explain-list">${explanation.map(line => `<li>${esc(String(line).replace(/^\d+\.\s*/, ''))}</li>`).join('')}</ol>
      </section>` : '';

    const traceHtml = trace.length ? `
      <section class="block trace-block">
        <h3>Decision trace</h3>
        <div class="trace-meta">
          <span>trace_ref <code>${esc(card.trace_ref || '—')}</code></span>
          <span>artifact <code>decision-card-${esc(card.id)}.json</code></span>
          <span>sha256 <code>${esc(shortHash(card.artifact_hash))}</code></span>
        </div>
        <ol class="trace-list">${trace.map(t => `
          <li>
            <span class="trace-seq">${esc(String(t.seq))}</span>
            <div class="trace-body">
              <span class="trace-dur">${t.duration_ms !== null && t.duration_ms !== undefined ? `${esc(String(t.duration_ms))} ms` : ''}</span>
              <span class="trace-tool">${esc(t.tool)}</span><span class="trace-agent">· ${esc(t.agent)}</span>
              <div class="trace-result">→ ${esc(compactJson(t.result))}${t.input ? ` · in ${esc(compactJson(t.input))}` : ''}</div>
            </div>
          </li>`).join('')}
        </ol>
      </section>`
      : (card.trace_ref ? `<section class="block trace-block"><h3>Decision trace</h3><div class="trace-meta"><span>trace_ref <code>${esc(card.trace_ref)}</code></span></div></section>` : '');

    let approveHtml = '';
    if (card.resolved_at) {
      const who = approval && approval.manager ? approval.manager.name : 'the manager';
      approveHtml = `<section class="approve-block is-resolved">
        <h3>Manager approval → Learnings</h3>
        <p class="learning-result">✓ <strong>Approved by ${esc(who)}</strong> · ${esc(fmtWhen(card.resolved_at))}${card.note ? ` — “${esc(card.note)}”` : ''}</p>
        ${approval && approval.memory_id
          ? `<p class="learning-result">Promoted to shared Learnings as memory <code>${esc(approval.memory_id)}</code>.</p>
             <p class="learning-result quote">${esc(approval.learning_text)}</p>`
          : (card.source === 'seed' ? '<p class="learning-result">This ruling is part of the seeded decision history.</p>' : '')}
      </section>`;
    } else if (canManage) {
      approveHtml = `<section class="approve-block">
        <h3>Manager approval → Learnings</h3>
        <p class="hint" style="margin-bottom:8px">Approving records the ruling with <code>memory_add</code> and promotes it with <code>memory_promote</code> — every shift’s agent can use it from now on.</p>
        <div class="field">
          <label for="approve-note">Manager note (optional)</label>
          <textarea id="approve-note" rows="2" maxlength="1000" placeholder="e.g. Approved as a one-time exception; offered store credit instead."></textarea>
        </div>
        <button class="btn btn-sage" type="button" data-action="approve" data-decision-id="${esc(card.id)}">Approve &amp; promote to Learnings</button>
      </section>`;
    } else {
      approveHtml = `<section class="approve-block is-locked">
        <h3>Manager approval → Learnings</h3>
        <p class="learning-result">Only the manager (Ji-woo Han) can approve a decision and promote it to shared Learnings. Switch <strong>View as → Manager</strong> to approve.</p>
        <button class="btn btn-sage" type="button" disabled>Approve &amp; promote to Learnings</button>
      </section>`;
    }

    box.innerHTML = `
      <article class="card decision-card">
        ${state.rerunNotice ? `<div class="rerun-note">↻ ${esc(state.rerunNotice)}</div>` : ''}
        <header class="decision-head">
          <div class="decision-head-top">
            ${verdictBadge(card.verdict, true)}
            <span class="decision-id">${esc(card.id)}</span>
            <span class="muted">asked by ${esc(card.employee_name || card.employee_id)} · ${esc(fmtWhen(card.asked_at))}</span>
          </div>
          <h2 class="decision-question">${esc(card.question)}</h2>
          <p class="decision-answer">${esc(card.answer || '')}</p>
        </header>

        <div class="decision-grid">
          <div class="block">
            <h3>Why — rules that decided it</h3>
            ${reasonsHtml}
            ${rulesTable}
            ${(card.rule_keys || []).length ? `<div class="inline-chips">${card.rule_keys.map(k => `<span class="mini-code">${esc(k)}</span>`).join('')}</div>` : ''}
            ${priorHtml}
          </div>
          <div class="block">
            <h3>What would change the answer</h3>
            ${changeHtml}
            <h3 style="margin-top:10px">What to do next</h3>
            ${stepsHtml || '<p class="hint">—</p>'}
            ${missingHtml}
          </div>
        </div>

        <section class="block" style="margin-top:16px">
          ${evidenceHtml}
        </section>

        ${explainHtml}
        ${traceHtml}
        ${approveHtml}

        <footer class="decision-foot">
          <button class="btn btn-secondary" type="button" data-action="rerun" data-decision-id="${esc(card.id)}">↻ Re-run this decision</button>
          <span class="hint">Trace &amp; resume — the same question runs again after new context is added, with a fresh trace.</span>
        </footer>
      </article>`;
  }

  async function ensureDecisionLoaded() {
    if (state.decisionCard) {
      renderScenarios();
      renderDecision();
      return;
    }
    await runDecide(SCENARIOS[0].question, $('#decide-employee').value || ROLE_PERSON[state.viewRole], 0);
  }

  async function approveDecision(id) {
    const noteEl = document.getElementById('approve-note');
    const note = noteEl ? noteEl.value.trim() : '';
    try {
      const out = await api(`/api/decide/${encodeURIComponent(id)}/approve`, {
        method: 'POST',
        body: JSON.stringify({ manager_id: ROLE_PERSON.manager, note }),
      });
      state.approvals[id] = { memory_id: out.memory_id, learning_text: out.learning_text, manager: out.manager };
      state.decisionCard = out.decision;
      renderDecision();
      toast(`Approved · promoted to Learnings (${out.memory_id})`);
      if (state.loaded.audit) loadAudit();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function rerunDecision(id) {
    const emp = $('#decide-employee').value || ROLE_PERSON[state.viewRole];
    try {
      const out = await api(`/api/decide/${encodeURIComponent(id)}/rerun`, {
        method: 'POST',
        body: JSON.stringify({ employee_id: emp }),
      });
      state.rerunNotice = `Re-run of ${out.previous_decision_id} → ${out.decision_card.id} (trace & resume)`;
      state.decisionCard = out.decision_card;
      state.decisionExplanation = out.explanation;
      state.lastDecisionId = out.decision_card.id;
      state.lastScenario = null;
      renderScenarios();
      renderDecision();
      toast('Re-ran the decision · new trace recorded');
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  // ============================================================= GAP RADAR
  function setGapBadge(n) {
    const el = $('#gap-badge');
    if (n === null || n === undefined) { el.hidden = true; return; }
    el.hidden = n === 0;
    el.textContent = String(n);
  }

  async function loadGaps() {
    try {
      const data = await api('/api/gaps');
      state.gapData = data;
      setGapBadge(data.gap_count);
      renderGaps();
    } catch (err) {
      $('#gaps-list').innerHTML = `<div class="card"><div class="empty">${esc(err.message)}</div></div>`;
      toast(err.message, 'error');
    }
  }

  function gapCardHtml(g) {
    const statusTag = g.status === 'open'
      ? '<span class="tag tag-terra">Open gap</span>'
      : g.status === 'resolved'
        ? '<span class="tag tag-sage">Resolved</span>'
        : '<span class="tag tag-muted">Context exists</span>';
    const before = g.before || {};
    const after = g.after || null;
    const compare = `<div class="band-compare">
        <div class="band-box"><span class="muted">Before</span> ${bandBadge(before.band)} <span class="score">score ${fmtScore(before.score)}</span></div>
        ${after ? `<span class="arrow">→</span><div class="band-box"><span class="muted">After</span> ${bandBadge(after.band)} <span class="score">score ${fmtScore(after.score)}</span></div>` : ''}
      </div>`;
    const topHtml = before.top_source
      ? `<p class="gap-top">Top hit before: <em>${esc(String(before.top_text || '').slice(0, 160))}</em> (${esc(before.top_source)})</p>`
      : '<p class="gap-top">Before: nothing in the knowledge base or memory matched this question.</p>';
    const canManage = state.viewRole === 'manager';

    let footer = '';
    if (g.answer) {
      footer = `<div class="gap-answer">
          <div class="gap-answer-text">“${esc(g.answer.text)}”</div>
          <div class="gap-answer-meta">Answered by ${esc(g.answer.manager_name)} · ${g.answer.promoted ? '✓ promoted to Learnings' : 'kept private'} · memory <code>${esc(g.answer.memory_id || '—')}</code> · ${esc(fmtWhen(g.answer.at))}</div>
        </div>`;
    } else {
      footer = `<form class="gap-form" data-gap-id="${esc(g.id)}">
          <label for="gap-answer-${esc(g.id)}">Manager answer <span class="muted">(one line — becomes a promoted Learning)</span></label>
          <textarea id="gap-answer-${esc(g.id)}" rows="2" maxlength="1000" placeholder="e.g. No — delivery drivers cannot use the staff restroom. Direct them to the public restroom at the bus stop." ${canManage ? '' : 'disabled'}></textarea>
          <div class="action-row">
            <button class="btn btn-primary btn-sm" type="submit" ${canManage ? '' : 'disabled'}>Add answer &amp; re-run probe</button>
            ${canManage ? '' : '<span class="hint">Only the manager can answer a gap — switch View as → Manager.</span>'}
          </div>
        </form>`;
    }

    return `<article class="card gap-card is-${esc(g.status)}">
      <header class="gap-head">
        <span class="gap-id">${esc(g.id)} · Gapkeeper probe</span>
        ${statusTag}
      </header>
      <h3 class="gap-question">${esc(g.question)}</h3>
      <p class="gap-reason">Why flagged: ${esc(g.reason)}</p>
      ${compare}
      ${topHtml}
      ${footer}
    </article>`;
  }

  function renderGaps() {
    const data = state.gapData;
    if (!data) return;
    $('#gaps-stats').innerHTML = [
      stat(data.probe_count, 'probe questions'),
      stat(data.gap_count, 'open gaps', data.gap_count ? 'terra' : 'sage'),
      stat(data.resolved_count, 'answered by manager', data.resolved_count ? 'sage' : ''),
      stat(data.covered_count, 'already have weak context'),
    ].join('');
    $('#gaps-mode').textContent = data.selflearning && data.selflearning.note ? data.selflearning.note : '';
    $('#gaps-list').innerHTML = (data.gaps || []).map(gapCardHtml).join('');
  }

  async function resolveGap(form) {
    const gapId = form.dataset.gapId;
    const ta = form.querySelector('textarea');
    const answer = ta ? ta.value.trim() : '';
    if (!answer) { toast('Write a one-line answer first.', 'error'); return; }
    const btn = form.querySelector('button[type="submit"]');
    if (btn) { btn.disabled = true; btn.textContent = 'Re-running probe…'; }
    try {
      const out = await api('/api/gaps/resolve', {
        method: 'POST',
        body: JSON.stringify({ gap_id: gapId, answer, manager_id: ROLE_PERSON.manager }),
      });
      await loadGaps();
      toast(`Gap ${gapId} resolved · ${out.before.band} ${fmtScore(out.before.score)} → ${out.after.band} ${fmtScore(out.after.score)}`);
      if (state.loaded.audit) loadAudit();
    } catch (err) {
      toast(err.message, 'error');
      if (btn) { btn.disabled = false; btn.textContent = 'Add answer & re-run probe'; }
    }
  }

  async function rescanGaps() {
    const btn = $('#gaps-rescan');
    btn.disabled = true;
    btn.textContent = 'Re-scanning…';
    try {
      const out = await api('/api/gaps/probe', { method: 'POST', body: JSON.stringify({}) });
      await loadGaps();
      toast(`Re-scanned ${out.probe_count} questions · ${out.gap_count} open gap(s)`);
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      btn.disabled = false;
      btn.textContent = 'Re-scan gaps';
    }
  }

  // ================================================================= AUDIT
  async function loadAudit() {
    try {
      const data = await api(`/api/audit?role=${encodeURIComponent(state.auditFilter)}`);
      state.auditData = data;
      renderAudit();
    } catch (err) {
      $('#audit-events').innerHTML = `<div class="empty">${esc(err.message)}</div>`;
      toast(err.message, 'error');
    }
  }

  function memoryItemHtml(m) {
    const promoted = m.status === 'promoted';
    const when = promoted ? (m.promoted_on || m.date) : m.date;
    const metaBits = [
      `<span class="tag ${promoted ? 'tag-sage' : 'tag-amber'}">${promoted ? 'Promoted' : 'Private'}</span>`,
      `<span class="tag">${esc(claimLabel(m.claim_type))}</span>`,
      `<span><strong>${esc(m.author_name || '—')}</strong> · ${esc(roleLabel(m.author_role_key))}</span>`,
      `<span>${esc(fmtDate(when))}</span>`,
      `<span><code>${esc(m.id)}</code></span>`,
      m.source === 'runtime' ? '<span class="tag tag-espresso">new</span>' : '',
    ].filter(Boolean);
    return `<div class="memory-item ${promoted ? 'is-promoted' : 'is-private'}">
      <div class="memory-text">${esc(m.text)}</div>
      <div class="memory-meta">${metaBits.join('')}</div>
    </div>`;
  }

  function eventHtml(e) {
    const who = `<span class="who">${esc(e.employee_name || '—')}</span> · ${esc(roleLabel(e.role_key))}`;
    let badge = '';
    let body = '';
    if (e.type === 'decision') {
      badge = verdictBadge(e.verdict);
      body = `<div class="event-title">${esc(e.question || e.title)}</div>
        <div class="event-meta">${who} <span><code>${esc(e.id)}</code></span>${(e.rule_keys || []).map(k => `<span class="mini-code">${esc(k)}</span>`).join('')}${e.trace_ref ? `<span>trace ${esc(e.trace_ref)}</span>` : ''}${e.resolved_at ? '<span class="tag tag-sage">approved</span>' : '<span class="tag tag-amber">open</span>'}<button class="link-btn" type="button" data-open-decision="${esc(e.id)}">Open card →</button></div>
        ${e.note ? `<div class="event-text">Manager note: ${esc(e.note)}</div>` : ''}`;
    } else if (e.type === 'learning') {
      badge = '<span class="tag tag-sage">Learning</span>';
      body = `<div class="event-title">${esc(e.title)}</div>
        <div class="event-text">${esc(e.text || '')}</div>
        <div class="event-meta">${who} <span><code>${esc(e.id)}</code></span></div>`;
    } else if (e.type === 'memory') {
      badge = '<span class="tag tag-amber">Memory</span>';
      body = `<div class="event-title">${esc(e.title)}</div>
        <div class="event-text">${esc(e.text || '')}</div>
        <div class="event-meta">${who} <span><code>${esc(e.id)}</code></span></div>`;
    } else if (e.type === 'handover' || e.type === 'handover_ack') {
      badge = `<span class="tag ${e.type === 'handover_ack' ? 'tag-sage' : 'tag-espresso'}">${e.type === 'handover_ack' ? 'Ack' : 'Handoff'}</span>`;
      body = `<div class="event-title">${esc(e.title)}</div>
        <div class="event-text">${esc(e.text || '')}</div>
        <div class="event-meta">${who}${e.content_hash ? ` <span><code>${esc(shortHash(e.content_hash))}</code></span>` : ''}</div>`;
    } else if (e.type === 'gap_resolved') {
      badge = '<span class="tag tag-terra">Gap</span>';
      const before = e.before || {};
      const after = e.after || {};
      body = `<div class="event-title">${esc(e.title)}</div>
        <div class="event-text">“${esc(e.text || '')}”</div>
        <div class="event-meta">${who} ${bandBadge(before.band)} <span class="arrow">→</span> ${bandBadge(after.band)} <span>score ${fmtScore(before.score)} → ${fmtScore(after.score)}</span></div>`;
    } else {
      badge = `<span class="tag">${esc(e.type)}</span>`;
      body = `<div class="event-title">${esc(e.title || e.id)}</div>`;
    }
    return `<div class="event">
      <div class="event-when">${esc(fmtWhen(e.at))}</div>
      <div class="event-main">
        <div class="event-top">${badge}</div>
        ${body}
      </div>
    </div>`;
  }

  function renderAudit() {
    const data = state.auditData;
    if (!data) return;
    const st = data.stats || {};

    $('#audit-stats').innerHTML = [
      stat(st.decisions ?? 0, `decisions · ${st.decisions_approved ?? 0} approved`),
      stat(st.learnings ?? 0, 'promoted Learnings', 'sage'),
      stat(st.memories_private ?? 0, 'private / candidate memories', 'amber'),
      stat(st.gaps_open ?? 0, `open gaps · ${st.gaps_resolved ?? 0} resolved`, (st.gaps_open ?? 0) ? 'terra' : 'sage'),
    ].join('');

    const byNewest = (a, b) => String(b.promoted_on || b.date || '').localeCompare(String(a.promoted_on || a.date || ''))
      || String(a.id).localeCompare(String(b.id));
    const learnings = (data.learnings || []).slice().sort(byNewest);
    const privates = (data.private_memories || []).slice().sort(byNewest);
    $('#learnings-count').textContent = String(learnings.length);
    $('#private-count').textContent = String(privates.length);
    $('#learnings-list').innerHTML = learnings.length
      ? learnings.map(memoryItemHtml).join('')
      : '<div class="empty">No promoted Learnings yet.</div>';
    $('#private-memories-list').innerHTML = privates.length
      ? privates.map(memoryItemHtml).join('')
      : '<div class="empty">No private memories.</div>';

    const counts = data.role_counts || {};
    const filters = [['all', 'All'], ['manager', 'Manager'], ['staff', 'Staff'], ['new_hire', 'New Hire']];
    $('#audit-role-filters').innerHTML = filters.map(([key, label]) => `
      <button class="chip ${state.auditFilter === key ? 'is-active' : ''}" type="button" data-audit-role="${key}">${esc(label)}<span class="n">${esc(String(counts[key] ?? 0))}</span></button>`).join('');

    const events = data.events || [];
    $('#audit-events').innerHTML = events.length
      ? events.map(eventHtml).join('')
      : '<div class="empty">No audit events for this role filter yet.</div>';
  }

  async function openDecisionFromAudit(id) {
    try {
      const out = await api(`/api/decisions/${encodeURIComponent(id)}`);
      state.decisionCard = out.decision_card;
      state.decisionExplanation = out.explanation;
      state.lastDecisionId = out.decision_card.id;
      state.lastScenario = null;
      state.rerunNotice = null;
      setTab('decision');
      renderScenarios();
      renderDecision();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  // ================================================================== TABS
  function syncStickyOffsets() {
    const topbar = document.querySelector('.topbar');
    if (topbar) {
      document.documentElement.style.setProperty('--tabs-top', `${topbar.offsetHeight}px`);
    }
  }

  function setTab(tab) {
    state.tab = tab;
    $$('.tab').forEach(b => {
      const on = b.dataset.tab === tab;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    $$('.panel').forEach(p => p.classList.toggle('is-active', p.id === `panel-${tab}`));
    // Keep the active tab visible on narrow screens (horizontal scroll only).
    const bar = document.querySelector('.tabs-inner');
    const activeBtn = document.querySelector(`.tab[data-tab="${tab}"]`);
    if (bar && activeBtn && bar.scrollWidth > bar.clientWidth) {
      bar.scrollLeft = Math.max(0, activeBtn.offsetLeft - (bar.clientWidth - activeBtn.offsetWidth) / 2);
    }
    if (tab === 'decision' && !state.loaded.decision) {
      state.loaded.decision = true;
      ensureDecisionLoaded();
    }
    if (tab === 'gaps' && !state.loaded.gaps) {
      state.loaded.gaps = true;
      loadGaps();
    }
    if (tab === 'audit' && !state.loaded.audit) {
      state.loaded.audit = true;
      loadAudit();
    }
    if (tab === 'ask' && !state.loaded.ask) state.loaded.ask = true;
  }

  function onRoleChange() {
    state.viewRole = $('#role-select').value;
    const empId = ROLE_PERSON[state.viewRole];
    $('#ask-employee').value = empId;
    $('#decide-employee').value = empId;
    if (state.tab === 'board') renderBoard();
    if (state.tab === 'decision') renderDecision();
    if (state.tab === 'gaps') renderGaps();
    toast(`Viewing as ${roleLabel(state.viewRole)} · ${employeeName(empId)}`);
  }

  // ================================================================ EVENTS
  function bindEvents() {
    // tabs
    $$('.tab').forEach(btn => btn.addEventListener('click', () => setTab(btn.dataset.tab)));

    // role switch
    $('#role-select').addEventListener('change', onRoleChange);

    // shift board: date + shift selection + handover actions
    $('#board-date').addEventListener('change', async (e) => {
      state.boardDate = e.target.value;
      state.selectedShiftId = pickDefaultShiftFor(state.boardDate);
      await loadBoard();
    });

    $('#board-shifts').addEventListener('click', (e) => {
      const card = e.target.closest('.shift-card');
      if (!card) return;
      state.selectedShiftId = card.dataset.shiftId;
      renderBoard();
    });
    $('#board-shifts').addEventListener('keydown', (e) => {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      const card = e.target.closest('.shift-card');
      if (!card) return;
      e.preventDefault();
      state.selectedShiftId = card.dataset.shiftId;
      renderBoard();
    });

    $('#board-handover').addEventListener('submit', (e) => {
      if (e.target.id !== 'handover-ack-form') return;
      e.preventDefault();
      acknowledgeHandover();
    });
    $('#board-handover').addEventListener('click', (e) => {
      if (e.target.closest('#handover-generate')) generateHandover();
    });

    // ask
    $('#ask-examples').addEventListener('click', (e) => {
      const chip = e.target.closest('[data-example]');
      if (!chip) return;
      $('#ask-question').value = chip.dataset.example;
      submitAsk(chip.dataset.example, $('#ask-employee').value);
    });
    $('#ask-form').addEventListener('submit', (e) => {
      e.preventDefault();
      submitAsk($('#ask-question').value, $('#ask-employee').value);
    });
    $('#ask-result').addEventListener('click', (e) => {
      if (e.target.closest('[data-action="open-decision"]')) {
        setTab('decision');
        renderScenarios();
        renderDecision();
      }
    });

    // decision
    $('#decision-scenarios').addEventListener('click', (e) => {
      const card = e.target.closest('[data-scenario]');
      if (!card) return;
      const idx = Number(card.dataset.scenario);
      const sc = SCENARIOS[idx];
      if (!sc) return;
      $('#decide-question').value = sc.question;
      runDecide(sc.question, $('#decide-employee').value, idx);
    });
    $('#decide-form').addEventListener('submit', (e) => {
      e.preventDefault();
      runDecide($('#decide-question').value, $('#decide-employee').value, null);
    });
    $('#decision-result').addEventListener('click', (e) => {
      const approveBtn = e.target.closest('[data-action="approve"]');
      if (approveBtn) { approveDecision(approveBtn.dataset.decisionId); return; }
      const rerunBtn = e.target.closest('[data-action="rerun"]');
      if (rerunBtn) { rerunDecision(rerunBtn.dataset.decisionId); }
    });

    // gaps
    $('#gaps-rescan').addEventListener('click', rescanGaps);
    $('#gaps-list').addEventListener('submit', (e) => {
      const form = e.target.closest('.gap-form');
      if (!form) return;
      e.preventDefault();
      resolveGap(form);
    });

    // audit
    $('#audit-role-filters').addEventListener('click', (e) => {
      const chip = e.target.closest('[data-audit-role]');
      if (!chip) return;
      state.auditFilter = chip.dataset.auditRole;
      loadAudit();
    });
    $('#audit-events').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-open-decision]');
      if (btn) openDecisionFromAudit(btn.dataset.openDecision);
    });
  }

  window.addEventListener('DOMContentLoaded', init);
})();
