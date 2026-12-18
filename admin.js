// Admin token is stored strictly in memory for the current view lifecycle.
let adminToken = '';
let activeTab = 'enquiries';

const authSection = document.getElementById('authSection');
const dashboardSection = document.getElementById('dashboardSection');
const adminLoginForm = document.getElementById('adminLoginForm');
const adminTokenInput = document.getElementById('adminTokenInput');
const authError = document.getElementById('authError');
const refreshBtn = document.getElementById('refreshBtn');
const logoutBtn = document.getElementById('logoutBtn');
const searchInput = document.getElementById('searchInput');
const statusFilter = document.getElementById('statusFilter');
const filterControls = document.getElementById('filterControls');
const dashboardAlert = document.getElementById('dashboardAlert');
const tableContainer = document.getElementById('tableContainer');

const statTotalEnquiries = document.getElementById('statTotalEnquiries');
const statNewEnquiries = document.getElementById('statNewEnquiries');
const statScheduledAppts = document.getElementById('statScheduledAppts');
const statTotalCalls = document.getElementById('statTotalCalls');

const TAB_STATUS_OPTIONS = {
    enquiries: ['new', 'contacted', 'resolved'],
    appointments: ['scheduled', 'completed', 'cancelled'],
    calls: [],
};

async function apiFetch(path, options = {}) {
    const headers = { ...(options.headers || {}), 'X-Admin-Token': adminToken };
    if (options.body && !headers['Content-Type']) {
        headers['Content-Type'] = 'application/json';
    }
    const res = await fetch(path, { ...options, headers });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
        const msg = data && data.detail ? data.detail : `Request failed (HTTP ${res.status})`;
        const err = new Error(msg);
        err.status = res.status;
        throw err;
    }
    return data;
}

function showDashboardError(msg) {
    if (!msg) {
        dashboardAlert.textContent = '';
        dashboardAlert.classList.add('hidden');
        return;
    }
    dashboardAlert.textContent = msg;
    dashboardAlert.classList.remove('hidden');
}

function setAuthenticatedState(isAuthed) {
    authSection.classList.toggle('hidden', isAuthed);
    dashboardSection.classList.toggle('hidden', !isAuthed);
    refreshBtn.classList.toggle('hidden', !isAuthed);
    logoutBtn.classList.toggle('hidden', !isAuthed);
}

function populateStatusFilter() {
    const options = TAB_STATUS_OPTIONS[activeTab] || [];
    filterControls.classList.toggle('hidden', activeTab === 'calls');
    statusFilter.innerHTML = '';
    const allOpt = document.createElement('option');
    allOpt.value = '';
    allOpt.textContent = 'All statuses';
    statusFilter.appendChild(allOpt);
    options.forEach((s) => {
        const opt = document.createElement('option');
        opt.value = s;
        opt.textContent = s.charAt(0).toUpperCase() + s.slice(1);
        statusFilter.appendChild(opt);
    });
}

function formatDateTime(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

function buildStatusSelect(currentStatus, statuses, onChange) {
    const select = document.createElement('select');
    statuses.forEach((s) => {
        const opt = document.createElement('option');
        opt.value = s;
        opt.textContent = s;
        opt.selected = s === currentStatus;
        select.appendChild(opt);
    });
    select.addEventListener('change', () => onChange(select.value, select));
    return select;
}

function renderTable(headers, rows) {
    tableContainer.innerHTML = '';
    if (!rows.length) {
        const empty = document.createElement('div');
        empty.className = 'empty-state';
        empty.textContent = 'No records match the current filter.';
        tableContainer.appendChild(empty);
        return;
    }

    const table = document.createElement('table');
    const thead = document.createElement('thead');
    const headRow = document.createElement('tr');
    headers.forEach((label) => {
        const th = document.createElement('th');
        th.textContent = label;
        headRow.appendChild(th);
    });
    thead.appendChild(headRow);
    table.appendChild(thead);

    const tbody = document.createElement('tbody');
    rows.forEach((cells) => {
        const tr = document.createElement('tr');
        cells.forEach((cell) => {
            const td = document.createElement('td');
            if (cell instanceof Node) {
                td.appendChild(cell);
            } else {
                td.textContent = cell ?? '—';
            }
            tr.appendChild(td);
        });
        tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    tableContainer.appendChild(table);
}

function makeContactCell(name, email, phone) {
    const wrap = document.createElement('div');
    const strong = document.createElement('div');
    strong.style.fontWeight = '600';
    strong.textContent = name;
    const sub = document.createElement('div');
    sub.className = 'muted';
    sub.textContent = `${phone} · ${email}`;
    wrap.append(strong, sub);
    return wrap;
}

async function loadSummary() {
    const summary = await apiFetch('/api/admin/summary');
    statTotalEnquiries.textContent = String(summary.total_enquiries || 0);
    statNewEnquiries.textContent = String(summary.new_enquiries || 0);
    statScheduledAppts.textContent = String(summary.scheduled_appointments || 0);
    statTotalCalls.textContent = String(summary.total_calls || 0);
}

async function loadActiveTab() {
    showDashboardError('');
    const params = new URLSearchParams();
    if (statusFilter.value) params.set('status', statusFilter.value);
    if (searchInput.value.trim()) params.set('search', searchInput.value.trim());
    const qs = params.toString() ? `?${params.toString()}` : '';

    if (activeTab === 'enquiries') {
        const data = await apiFetch(`/api/admin/enquiries${qs}`);
        const rows = (data.items || []).map((item) => [
            makeContactCell(item.student_name, item.email, item.phone),
            item.program_interest,
            item.qualification || '—',
            item.message || '—',
            buildStatusSelect(item.status, TAB_STATUS_OPTIONS.enquiries, async (nextStatus, el) => {
                el.disabled = true;
                try {
                    await apiFetch(`/api/admin/enquiries/${encodeURIComponent(item.id)}`, {
                        method: 'PATCH',
                        body: JSON.stringify({ status: nextStatus }),
                    });
                    await loadSummary();
                } catch (err) {
                    showDashboardError(err.message);
                } finally {
                    el.disabled = false;
                }
            }),
            formatDateTime(item.created_at),
        ]);
        renderTable(['Student', 'Program', 'Qualification', 'Message', 'Status', 'Created'], rows);
    } else if (activeTab === 'appointments') {
        const data = await apiFetch(`/api/admin/appointments${qs}`);
        const rows = (data.items || []).map((item) => [
            makeContactCell(item.student_name, item.email, item.phone),
            item.program_interest,
            `${item.preferred_date} · ${item.preferred_time}`,
            item.counseling_mode,
            buildStatusSelect(item.status, TAB_STATUS_OPTIONS.appointments, async (nextStatus, el) => {
                el.disabled = true;
                try {
                    await apiFetch(`/api/admin/appointments/${encodeURIComponent(item.id)}`, {
                        method: 'PATCH',
                        body: JSON.stringify({ status: nextStatus }),
                    });
                    await loadSummary();
                } catch (err) {
                    showDashboardError(err.message);
                } finally {
                    el.disabled = false;
                }
            }),
            formatDateTime(item.created_at),
        ]);
        renderTable(['Student', 'Program', 'Slot', 'Mode', 'Status', 'Booked'], rows);
    } else {
        const data = await apiFetch('/api/admin/calls');
        const rows = (data.items || []).map((item) => [
            item.session_id,
            item.model,
            String(item.turn_count || 0),
            item.status,
            formatDateTime(item.started_at),
            formatDateTime(item.ended_at),
        ]);
        renderTable(['Session ID', 'Model', 'Turns', 'Status', 'Started', 'Ended'], rows);
    }
}

async function refreshAll() {
    try {
        await Promise.all([loadSummary(), loadActiveTab()]);
    } catch (err) {
        if (err.status === 401 || err.status === 503) {
            adminToken = '';
            setAuthenticatedState(false);
            authError.textContent = err.message;
            authError.classList.remove('hidden');
            return;
        }
        showDashboardError(err.message);
    }
}

adminLoginForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    authError.classList.add('hidden');
    adminToken = adminTokenInput.value.trim();
    if (!adminToken) return;
    try {
        await loadSummary();
        adminTokenInput.value = '';
        setAuthenticatedState(true);
        populateStatusFilter();
        await loadActiveTab();
    } catch (err) {
        adminToken = '';
        authError.textContent = err.message || 'Authentication failed';
        authError.classList.remove('hidden');
    }
});

document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
        activeTab = btn.dataset.tab;
        document.querySelectorAll('.tab-btn').forEach((other) => {
            const active = other === btn;
            other.classList.toggle('active', active);
            other.setAttribute('aria-selected', String(active));
        });
        populateStatusFilter();
        loadActiveTab().catch((err) => showDashboardError(err.message));
    });
});

statusFilter.addEventListener('change', () => {
    loadActiveTab().catch((err) => showDashboardError(err.message));
});

searchInput.addEventListener('input', () => {
    loadActiveTab().catch((err) => showDashboardError(err.message));
});

refreshBtn.addEventListener('click', refreshAll);

logoutBtn.addEventListener('click', () => {
    adminToken = '';
    tableContainer.innerHTML = '';
    setAuthenticatedState(false);
});
