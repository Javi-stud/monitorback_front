/** Main dashboard controller for MonitorWatch Central Server. */

import { api, getAdminKey, setAdminKey, UnauthorizedError } from "./api.js";
import {
  escapeHtml,
  eventLabel,
  formatBytes,
  formatDuration,
  formatRelativeTime,
  formatTimestamp,
  renderBarList,
  eventTone,
  renderEventFeed,
  renderEventsTable,
  renderReportTable,
  renderExtBadge,
  renderIcon,
  renderKpi,
  renderPagination,
  renderSkeleton,
  renderStatusBadge,
  renderUserChip,
  shortUsername,
} from "./components.js";

const THEME_KEY = "monitorwatch_theme";

const VIEW_META = {
  overview: {
    title: "Laboratory overview",
    subtitle: "Live workstation telemetry, software changes, and file detections",
  },
  computers: {
    title: "Laboratory computers",
    subtitle: "Connected workstations, network identity, and active student sessions",
  },
  software: {
    title: "Installed software",
    subtitle: "Separate install and uninstall reports reported by laboratory agents",
  },
  files: {
    title: "File activity",
    subtitle: "New files detected inside monitored laboratory user folders",
  },
  events: {
    title: "Events and sessions",
    subtitle: "Chronological monitoring events and student login durations",
  },
  reports: {
    title: "Activity reports",
    subtitle: "Filterable laboratory summaries with CSV export and print support",
  },
};

const state = {
  activeView: "overview",
  eventsSubtab: "events-log",
  computersCache: [],
  pagination: {
    computers: { limit: 12, offset: 0 },
    software: { limit: 12, offset: 0 },
    files: { limit: 12, offset: 0 },
    events: { limit: 12, offset: 0 },
    sessions: { limit: 12, offset: 0 },
  },
  autoRefreshTimer: null,
  drawerReturnFocus: null,
};

/* ───────── Small UI helpers ───────── */

function showBanner(message) {
  const banner = document.getElementById("alert-banner");
  banner.textContent = message;
  banner.classList.remove("hidden");
}

function clearBanner() {
  const banner = document.getElementById("alert-banner");
  banner.textContent = "";
  banner.classList.add("hidden");
}

function showToast(message, type = "info") {
  const region = document.getElementById("toast-region");
  const toast = document.createElement("div");
  toast.className = `toast ${type === "error" ? "error" : ""}`;
  toast.textContent = message;
  region.appendChild(toast);
  setTimeout(() => toast.remove(), 4500);
}

/** Show a skeleton placeholder only on first load, so auto-refresh never flashes. */
function skeletonIfEmpty(el, rows = 6) {
  if (el && !el.innerHTML.trim()) el.innerHTML = renderSkeleton(rows);
}

function setHealthStatus(ok, label) {
  const dot = document.getElementById("server-health-dot");
  const text = document.getElementById("server-health-label");
  dot.classList.toggle("ok", ok);
  dot.classList.toggle("error", !ok);
  text.textContent = label;
}

function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch {
    // storage unavailable — theme just won't persist
  }
}

function syncComputerDropdowns(computers) {
  state.computersCache = computers;
  document.querySelectorAll(".computer-select").forEach((select) => {
    const previous = select.value;
    const options = [
      '<option value="">All computers</option>',
      ...computers.map((c) => `<option value="${c.id}">${escapeHtml(c.computer_name)}</option>`),
    ];
    select.innerHTML = options.join("");
    if (previous && computers.some((c) => String(c.id) === previous)) {
      select.value = previous;
    }
  });
}

/** Wire click (and Enter/Space for non-button rows) to open the computer drawer. */
function bindComputerTargets(root) {
  root.querySelectorAll("[data-computer-id]").forEach((el) => {
    const open = () => openComputerDrawer(Number(el.dataset.computerId));
    el.addEventListener("click", open);
    if (el.tagName !== "BUTTON") {
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          open();
        }
      });
    }
  });
}

async function refreshHealthAndComputersList() {
  try {
    const health = await api.getHealth();
    setHealthStatus(health.status === "ok", health.status === "ok" ? "Server online" : "Server degraded");
  } catch {
    setHealthStatus(false, "Server unreachable");
  }
}

/* ───────── Views ───────── */

const FILE_TONES = ["blue", "teal", "violet", "amber", "emerald"];

function renderLabStatus(summary) {
  const total = Number(summary.total_computers) || 0;
  const online = Number(summary.online_computers) || 0;
  const offline = Number(summary.offline_computers) || 0;
  const pct = total ? Math.round((online / total) * 100) : 0;
  return `
    <div class="donut ${total ? "" : "empty"}" style="--pct:${pct}" role="img" aria-label="${pct}% of computers online">
      <div class="donut-center"><strong>${pct}%</strong><span>online</span></div>
    </div>
    <div class="legend">
      <div class="legend-row"><span class="legend-label"><span class="legend-dot" style="background:var(--c-emerald)"></span>Online</span><strong>${online}</strong></div>
      <div class="legend-row"><span class="legend-label"><span class="legend-dot" style="background:var(--c-rose)"></span>Offline</span><strong>${offline}</strong></div>
      <div class="legend-note">Marked offline after ${escapeHtml(summary.disconnection_timeout_seconds)}s without a heartbeat</div>
    </div>`;
}

async function loadOverview() {
  skeletonIfEmpty(document.getElementById("overview-pc-grid"), 5);
  skeletonIfEmpty(document.getElementById("overview-recent-events"), 6);

  const summary = await api.getDashboardSummary();
  document.getElementById("badge-computers").textContent = `${summary.online_computers}/${summary.total_computers}`;
  syncComputerDropdowns(summary.computers);

  const onlinePct = summary.total_computers ? (summary.online_computers / summary.total_computers) * 100 : 0;

  document.getElementById("overview-kpis").innerHTML = [
    renderKpi({
      label: "Computers online",
      value: `${summary.online_computers} <span class="muted" style="font-size:16px;font-weight:500">/ ${summary.total_computers}</span>`,
      note: `${summary.offline_computers} offline (timeout ${summary.disconnection_timeout_seconds}s)`,
      icon: "monitor",
      tone: "blue",
      progress: onlinePct,
    }),
    renderKpi({
      label: "Active student sessions",
      value: summary.active_sessions,
      note: "Currently logged-in laboratory users",
      icon: "users",
      tone: "teal",
    }),
    renderKpi({
      label: "Installed software records",
      value: summary.installed_software_total,
      note: `${summary.software_events_24h} install/uninstall changes in 24h`,
      icon: "package",
      tone: "violet",
    }),
    renderKpi({
      label: "File detections (24h)",
      value: summary.file_events_24h,
      note: `${summary.total_events} total events logged`,
      icon: "file",
      tone: "amber",
    }),
  ].join("");

  document.getElementById("overview-lab-status").innerHTML = renderLabStatus(summary);

  const pcGrid = document.getElementById("overview-pc-grid");
  if (!summary.computers.length) {
    pcGrid.innerHTML = '<div class="empty-state">No laboratory computers have registered yet.</div>';
  } else {
    pcGrid.innerHTML = summary.computers
      .map(
        (pc) => `
        <button type="button" class="pc-card ${pc.status === "ONLINE" ? "is-online" : "is-offline"}" data-computer-id="${pc.id}">
          <div class="pc-card-top">
            <span class="pc-icon">${renderIcon("monitor")}</span>
            <span class="pc-title">
              <span class="pc-card-name" title="${escapeHtml(pc.computer_name)}">${escapeHtml(pc.computer_name)}</span>
              <span class="mono-text muted">${escapeHtml(pc.ip_address || "—")}</span>
            </span>
            ${renderStatusBadge(pc.status)}
          </div>
          <div class="pc-card-row">
            <span class="muted">User</span>
            ${renderUserChip(pc.active_username)}
          </div>
          <div class="pc-card-foot">
            <span class="muted">Last heartbeat</span>
            <strong>${escapeHtml(formatRelativeTime(pc.last_heartbeat_at))}</strong>
          </div>
        </button>`
      )
      .join("");
    bindComputerTargets(pcGrid);
  }

  const breakdownItems = Object.entries(summary.event_breakdown || {})
    .map(([type, count]) => ({ label: eventLabel(type), count, tone: eventTone(type) }))
    .sort((a, b) => b.count - a.count);
  document.getElementById("overview-event-breakdown").innerHTML = renderBarList(
    breakdownItems,
    "label",
    "count",
    "No events recorded yet."
  );

  const fileTypeItems = (summary.top_file_names || summary.top_file_extensions || []).map((item, i) => ({
    ...item,
    label: item.file_name || item.extension,
    tone: FILE_TONES[i % FILE_TONES.length],
  }));
  document.getElementById("overview-file-types").innerHTML = renderBarList(
    fileTypeItems,
    "label",
    "count",
    "No files detected yet."
  );

  document.getElementById("overview-recent-events").innerHTML = renderEventFeed(
    summary.recent_events,
    "No recent monitoring events."
  );
}

async function loadComputers() {
  const wrap = document.getElementById("computers-table-wrap");
  skeletonIfEmpty(wrap);

  const { limit, offset } = state.pagination.computers;
  const search = document.getElementById("computers-search").value.trim();
  const status = document.getElementById("computers-status-filter").value;
  const res = await api.listComputers({ search, status, limit, offset });

  if (!res.items.length) {
    wrap.innerHTML = '<div class="empty-state">No computers match the current filters.</div>';
  } else {
    const rows = res.items
      .map(
        (pc) => `
        <tr class="clickable-row" data-computer-id="${pc.id}" tabindex="0">
          <td><strong>${escapeHtml(pc.computer_name)}</strong><span class="cell-sub mono-text">${escapeHtml(pc.computer_uuid)}</span></td>
          <td>${renderStatusBadge(pc.status)}</td>
          <td>${renderUserChip(pc.active_username)}</td>
          <td class="mono-text">${escapeHtml(pc.ip_address || "—")}<span class="cell-sub">${escapeHtml(pc.mac_address || "—")}</span></td>
          <td class="mono-text">${escapeHtml(pc.agent_version || "—")}</td>
          <td>${pc.installed_software_count}</td>
          <td>${pc.file_event_count}</td>
          <td>${escapeHtml(formatRelativeTime(pc.last_heartbeat_at))}<span class="cell-sub mono-text">${escapeHtml(formatTimestamp(pc.last_heartbeat_at))}</span></td>
        </tr>`
      )
      .join("");

    wrap.innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Workstation</th>
            <th>Status</th>
            <th>Active user</th>
            <th>Network</th>
            <th>Agent</th>
            <th>Software</th>
            <th>Files</th>
            <th>Last heartbeat</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>`;
    bindComputerTargets(wrap);
  }

  renderPagination(
    document.getElementById("computers-pagination"),
    { total: res.total, limit: res.limit, offset: res.offset },
    (nextOffset) => {
      state.pagination.computers.offset = nextOffset;
      runActiveLoader();
    }
  );
}

async function loadSoftware() {
  const wrap = document.getElementById("software-table-wrap");
  skeletonIfEmpty(wrap);

  const { limit, offset } = state.pagination.software;
  const search = document.getElementById("software-search").value.trim();
  const computer_id = document.getElementById("software-computer-filter").value;
  const status = document.getElementById("software-status-filter").value;
  const res = await api.listSoftware({ search, computer_id, status, limit, offset });

  if (!res.items.length) {
    wrap.innerHTML = '<div class="empty-state">No software records match the current filters.</div>';
  } else {
    const rows = res.items
      .map(
        (sw) => `
        <tr>
          <td><strong>${escapeHtml(sw.software_name)}</strong></td>
          <td class="mono-text">${escapeHtml(sw.software_version || "—")}</td>
          <td>${escapeHtml(sw.computer_name)}</td>
          <td>${escapeHtml(shortUsername(sw.installed_by_username) || "—")}</td>
          <td><span class="badge ${sw.is_installed ? "badge-online" : "badge-offline"}"><span class="badge-dot"></span>${sw.is_installed ? "Installed" : "Uninstalled"}</span></td>
          <td>
            <span class="mono-text">${escapeHtml(formatTimestamp(sw.last_detected_at))}</span>
            <span class="cell-sub">${escapeHtml(formatRelativeTime(sw.last_detected_at))}</span>
          </td>
        </tr>`
      )
      .join("");

    wrap.innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Software</th>
            <th>Version</th>
            <th>Computer</th>
            <th>User</th>
            <th>Report</th>
            <th>Detected at</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>`;
  }

  renderPagination(
    document.getElementById("software-pagination"),
    { total: res.total, limit: res.limit, offset: res.offset },
    (nextOffset) => {
      state.pagination.software.offset = nextOffset;
      runActiveLoader();
    }
  );
}

async function loadFiles() {
  const wrap = document.getElementById("files-table-wrap");
  skeletonIfEmpty(wrap);

  const { limit, offset } = state.pagination.files;
  const search = document.getElementById("files-search").value.trim();
  const computer_id = document.getElementById("files-computer-filter").value;
  const extension = document.getElementById("files-ext-filter").value.trim();
  const date_from = document.getElementById("files-date-from").value;
  const date_to = document.getElementById("files-date-to").value;

  const res = await api.listFiles({
    search,
    computer_id,
    extension,
    date_from,
    date_to,
    limit,
    offset,
  });

  if (!res.items.length) {
    wrap.innerHTML = '<div class="empty-state">No file activity records match the current filters.</div>';
  } else {
    const rows = res.items
      .map(
        (f) => `
        <tr>
          <td><strong>${escapeHtml(f.file_name)}</strong><span class="cell-sub mono-text path-text" title="${escapeHtml(f.file_path)}">${escapeHtml(f.file_path)}</span></td>
          <td>${renderExtBadge(f.file_extension)}</td>
          <td class="mono-text">${escapeHtml(formatBytes(f.file_size))}</td>
          <td>${escapeHtml(f.computer_name)}</td>
          <td>${escapeHtml(shortUsername(f.computer_username) || "—")}</td>
          <td>
            <span class="mono-text">${escapeHtml(formatTimestamp(f.detected_at))}</span>
            <span class="cell-sub">${escapeHtml(formatRelativeTime(f.detected_at))}</span>
          </td>
        </tr>`
      )
      .join("");

    wrap.innerHTML = `
      <table>
        <thead>
          <tr>
            <th>File</th>
            <th>Type</th>
            <th>Size</th>
            <th>Computer</th>
            <th>Windows user</th>
            <th>Detected at</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>`;
  }

  renderPagination(
    document.getElementById("files-pagination"),
    { total: res.total, limit: res.limit, offset: res.offset },
    (nextOffset) => {
      state.pagination.files.offset = nextOffset;
      runActiveLoader();
    }
  );
}

async function loadEventsOrSessions() {
  if (state.eventsSubtab === "events-log") {
    const eventsWrap = document.getElementById("events-table-wrap");
    skeletonIfEmpty(eventsWrap);

    const { limit, offset } = state.pagination.events;
    const search = document.getElementById("events-search").value.trim();
    const computer_id = document.getElementById("events-computer-filter").value;
    const event_type = document.getElementById("events-type-filter").value;
    const date_from = document.getElementById("events-date-from").value;
    const date_to = document.getElementById("events-date-to").value;

    const res = await api.listEvents({
      search,
      computer_id,
      event_type,
      date_from,
      date_to,
      limit,
      offset,
    });
    eventsWrap.innerHTML = renderEventsTable(res.items);
    renderPagination(
      document.getElementById("events-pagination"),
      { total: res.total, limit: res.limit, offset: res.offset },
      (nextOffset) => {
        state.pagination.events.offset = nextOffset;
        runActiveLoader();
      }
    );
    return;
  }

  const wrap = document.getElementById("sessions-table-wrap");
  skeletonIfEmpty(wrap);

  const { limit, offset } = state.pagination.sessions;
  const search = document.getElementById("sessions-search").value.trim();
  const computer_id = document.getElementById("sessions-computer-filter").value;
  const active_only = document.getElementById("sessions-active-only").checked;

  const res = await api.listSessions({ search, computer_id, active_only, limit, offset });
  if (!res.items.length) {
    wrap.innerHTML = '<div class="empty-state">No student sessions match the current filters.</div>';
  } else {
    const rows = res.items
      .map(
        (s) => `
        <tr>
          <td>${renderUserChip(s.username)}</td>
          <td>${escapeHtml(s.computer_name)}</td>
          <td><span class="badge ${s.is_active ? "badge-online" : "badge-neutral"}">${s.is_active ? '<span class="badge-dot"></span>Active' : escapeHtml(s.end_reason || "Ended")}</span></td>
          <td class="mono-text">${escapeHtml(formatTimestamp(s.logged_in_at))}</td>
          <td class="mono-text">${escapeHtml(formatTimestamp(s.logged_out_at))}</td>
          <td class="mono-text">${escapeHtml(formatDuration(s.duration_seconds))}</td>
        </tr>`
      )
      .join("");

    wrap.innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Student username</th>
            <th>Computer</th>
            <th>Status</th>
            <th>Logged in</th>
            <th>Logged out</th>
            <th>Duration</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>`;
  }

  renderPagination(
    document.getElementById("sessions-pagination"),
    { total: res.total, limit: res.limit, offset: res.offset },
    (nextOffset) => {
      state.pagination.sessions.offset = nextOffset;
      runActiveLoader();
    }
  );
}

/* ───────── Reports ───────── */

function getReportFilters() {
  return {
    computer_id: document.getElementById("report-computer-filter").value,
    event_type: document.getElementById("report-type-filter").value,
    username: document.getElementById("report-username-filter").value.trim(),
    date_from: document.getElementById("report-date-from").value,
    date_to: document.getElementById("report-date-to").value,
  };
}

async function generateReport() {
  const out = document.getElementById("report-output");
  out.innerHTML = renderSkeleton(8);

  const filters = getReportFilters();
  const report = await api.getActivityReport(filters);

  const selText = (id) => {
    const s = document.getElementById(id);
    return s.value ? s.options[s.selectedIndex].text : "All";
  };
  const period =
    filters.date_from || filters.date_to
      ? `${filters.date_from || "Beginning"} to ${filters.date_to || "Present"}`
      : "All dates";

  const typeRows = Object.entries(report.by_event_type)
    .map(([type, count]) => `<tr><td>${escapeHtml(eventLabel(type))}</td><td class="num">${count}</td></tr>`)
    .join("");

  const computerRows = report.by_computer
    .map(
      (c) => `<tr>
        <td>${escapeHtml(c.computer_name)}</td>
        <td class="mono-text">${escapeHtml(c.computer_uuid)}</td>
        <td class="num">${c.event_count}</td>
      </tr>`
    )
    .join("");

  out.innerHTML = `
    <article class="report-doc">
      <header class="report-head">
        <div>
          <p class="report-org">MonitorWatch · Laboratory Administration</p>
          <h2 class="report-title">Laboratory Activity Report</h2>
        </div>
        <div class="report-ref">
          <span>Generated</span>
          <strong>${escapeHtml(formatTimestamp(report.generated_at))}</strong>
        </div>
      </header>

      <dl class="report-params">
        <div><dt>Period</dt><dd>${escapeHtml(period)}</dd></div>
        <div><dt>Computer</dt><dd>${escapeHtml(selText("report-computer-filter"))}</dd></div>
        <div><dt>Event type</dt><dd>${escapeHtml(selText("report-type-filter"))}</dd></div>
        <div><dt>Username</dt><dd>${escapeHtml(filters.username ? shortUsername(filters.username) : "All")}</dd></div>
      </dl>

      <section class="report-section">
        <h3>1. Summary</h3>
        <div class="report-two-col">
          <table class="report-table compact">
            <thead><tr><th>Measure</th><th class="num">Value</th></tr></thead>
            <tbody>
              <tr><td>Total matching events</td><td class="num">${report.total_events}</td></tr>
              <tr><td>Computers represented</td><td class="num">${report.by_computer.length}</td></tr>
              <tr><td>Event categories</td><td class="num">${Object.keys(report.by_event_type).length}</td></tr>
            </tbody>
          </table>
          <table class="report-table compact">
            <thead><tr><th>Event type</th><th class="num">Count</th></tr></thead>
            <tbody>${typeRows || '<tr><td colspan="2" class="muted">None</td></tr>'}</tbody>
          </table>
        </div>
      </section>

      ${
        report.by_computer.length
          ? `<section class="report-section">
              <h3>2. Activity by computer</h3>
              <table class="report-table compact">
                <thead><tr><th>Computer</th><th>UUID</th><th class="num">Events</th></tr></thead>
                <tbody>${computerRows}</tbody>
              </table>
            </section>`
          : ""
      }

      <section class="report-section">
        <h3>${report.by_computer.length ? "3" : "2"}. Detailed event log</h3>
        ${renderReportTable(report.events)}
      </section>

      <footer class="report-sign">
        <div><span></span>Prepared by</div>
        <div><span></span>Reviewed by</div>
        <div><span></span>Date</div>
      </footer>
    </article>`;
}

/* ───────── Drawer ───────── */

async function openComputerDrawer(computerId) {
  const backdrop = document.getElementById("drawer-backdrop");
  const drawer = document.getElementById("computer-drawer");
  const body = document.getElementById("drawer-body");

  state.drawerReturnFocus = document.activeElement;
  backdrop.classList.remove("hidden");
  drawer.classList.remove("hidden");
  document.getElementById("drawer-close-btn").focus();
  document.getElementById("drawer-pc-name").textContent = "Loading workstation...";
  document.getElementById("drawer-pc-meta").textContent = "";
  body.innerHTML = renderSkeleton(10);

  try {
    const detail = await api.getComputerDetail(computerId);
    const pc = detail.computer;
    document.getElementById("drawer-pc-name").innerHTML = `${escapeHtml(pc.computer_name)} ${renderStatusBadge(pc.status)}`;
    document.getElementById("drawer-pc-meta").textContent = pc.computer_uuid;

    const softwareRows = detail.installed_software
      .slice(0, 20)
      .map(
        (s) => `
        <tr>
          <td>${escapeHtml(s.software_name)}</td>
          <td class="mono-text">${escapeHtml(s.software_version || "—")}</td>
          <td><span class="badge ${s.is_installed ? "badge-online" : "badge-offline"}"><span class="badge-dot"></span>${s.is_installed ? "Installed" : "Uninstalled"}</span></td>
        </tr>`
      )
      .join("");

    const fileRows = detail.recent_files
      .slice(0, 15)
      .map(
        (f) => `
        <tr>
          <td><strong>${escapeHtml(f.file_name)}</strong> ${renderExtBadge(f.file_extension)}<span class="cell-sub mono-text path-text" title="${escapeHtml(f.file_path)}">${escapeHtml(f.file_path)}</span></td>
          <td class="mono-text">${escapeHtml(formatBytes(f.file_size))}</td>
          <td class="mono-text">${escapeHtml(formatTimestamp(f.detected_at))}</td>
        </tr>`
      )
      .join("");

    body.innerHTML = `
      <div class="detail-grid">
        <div class="detail-item"><label>Active student user</label><span>${escapeHtml(shortUsername(pc.active_username) || "No active user")}</span></div>
        <div class="detail-item"><label>Agent version</label><span class="mono-text">${escapeHtml(pc.agent_version || "—")}</span></div>
        <div class="detail-item"><label>IPv4 address</label><span class="mono-text">${escapeHtml(pc.ip_address || "—")}</span></div>
        <div class="detail-item"><label>MAC address</label><span class="mono-text">${escapeHtml(pc.mac_address || "—")}</span></div>
        <div class="detail-item"><label>Registered</label><span class="mono-text">${escapeHtml(formatTimestamp(pc.registered_at))}</span></div>
        <div class="detail-item"><label>Last heartbeat</label><span class="mono-text">${escapeHtml(formatTimestamp(pc.last_heartbeat_at))}</span></div>
      </div>

      <div class="drawer-section">
        <h3>Software changes &amp; inventory (${detail.installed_software.length})</h3>
        ${
          softwareRows
            ? `<div class="table-wrap"><table><thead><tr><th>Name</th><th>Version</th><th>State</th></tr></thead><tbody>${softwareRows}</tbody></table></div>`
            : '<div class="empty-state">No software changes recorded for this computer yet.</div>'
        }
      </div>

      <div class="drawer-section">
        <h3>Recent detected files (${detail.recent_files.length})</h3>
        ${
          fileRows
            ? `<div class="table-wrap"><table><thead><tr><th>File</th><th>Size</th><th>Detected</th></tr></thead><tbody>${fileRows}</tbody></table></div>`
            : '<div class="empty-state">No files detected on this computer yet.</div>'
        }
      </div>

      <div class="drawer-section">
        <h3>Recent monitoring events</h3>
        <div class="table-wrap">${renderEventsTable(detail.recent_events.slice(0, 15), "No events recorded for this computer.")}</div>
      </div>`;
  } catch (err) {
    document.getElementById("drawer-pc-name").textContent = "Unable to load workstation";
    body.innerHTML = `<div class="alert-banner">${escapeHtml(err.message)}</div>`;
  }
}

function closeDrawer() {
  document.getElementById("drawer-backdrop").classList.add("hidden");
  document.getElementById("computer-drawer").classList.add("hidden");
  const target = state.drawerReturnFocus;
  state.drawerReturnFocus = null;
  if (target && typeof target.focus === "function" && document.contains(target)) {
    target.focus();
  }
}

function isDrawerOpen() {
  return !document.getElementById("computer-drawer").classList.contains("hidden");
}

/* ───────── Navigation & loading ───────── */

function switchView(viewName) {
  state.activeView = viewName;
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === viewName);
  });
  document.querySelectorAll(".view-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `view-${viewName}`);
  });

  const meta = VIEW_META[viewName] || VIEW_META.overview;
  document.getElementById("view-title").textContent = meta.title;
  document.getElementById("view-subtitle").textContent = meta.subtitle;

  runActiveLoader();
}

async function runActiveLoader() {
  const refreshBtn = document.getElementById("refresh-now-btn");
  refreshBtn.classList.add("is-loading");
  clearBanner();

  try {
    await refreshHealthAndComputersList();

    if (state.computersCache.length === 0) {
      try {
        const compRes = await api.listComputers({ limit: 500, offset: 0 });
        syncComputerDropdowns(compRes.items);
        document.getElementById("badge-computers").textContent = `${compRes.items.filter((c) => c.status === "ONLINE").length}/${compRes.total}`;
      } catch {
        // handled by main loader below
      }
    }

    try {
      switch (state.activeView) {
        case "overview":
          await loadOverview();
          break;
        case "computers":
          await loadComputers();
          break;
        case "software":
          await loadSoftware();
          break;
        case "files":
          await loadFiles();
          break;
        case "events":
          await loadEventsOrSessions();
          break;
        case "reports":
          await generateReport();
          break;
      }
      document.getElementById("last-updated-label").textContent = `Last synced: ${new Date().toLocaleTimeString()}`;
    } catch (err) {
      if (err instanceof UnauthorizedError) {
        document.getElementById("admin-key-modal").classList.remove("hidden");
        document.getElementById("admin-key-input").focus();
        return;
      }
      showBanner(err.message || "Unable to load laboratory data.");
    }
  } finally {
    refreshBtn.classList.remove("is-loading");
  }
}

function setupAutoRefresh() {
  const checkbox = document.getElementById("auto-refresh-toggle");
  const startTimer = () => {
    if (state.autoRefreshTimer) clearInterval(state.autoRefreshTimer);
    state.autoRefreshTimer = null;
    if (checkbox.checked) {
      state.autoRefreshTimer = setInterval(() => {
        // Skip reports (would wipe the generated output) and hidden tabs.
        if (state.activeView !== "reports" && !document.hidden) {
          runActiveLoader();
        }
      }, 15000);
    }
  };
  checkbox.addEventListener("change", startTimer);
  startTimer();
}

function bindFilterControls() {
  const debounce = (fn, ms = 250) => {
    let timer;
    return () => {
      clearTimeout(timer);
      timer = setTimeout(fn, ms);
    };
  };

  const resetAndReload = (key) => () => {
    state.pagination[key].offset = 0;
    runActiveLoader();
  };

  // =====================================
// CUSTOM DATE RANGE PICKER
// Events + File Activity
// =====================================

const setupDateRangePicker = (root, fromId, toId, reload) => {
  if (!root) return;

  const fromInput = document.getElementById(fromId);
  const toInput = document.getElementById(toId);

  const trigger = root.querySelector("[data-range-trigger]");
  const popover = root.querySelector("[data-range-popover]");
  const display = root.querySelector("[data-range-display]");

  const monthLabel = root.querySelector("[data-calendar-month]");
  const hint = root.querySelector("[data-range-hint]");
  const calendarDays = root.querySelector("[data-calendar-days]");

  const prevButton = root.querySelector("[data-calendar-prev]");
  const nextButton = root.querySelector("[data-calendar-next]");

  const applyButton = root.querySelector("[data-range-apply]");
  const clearButton = root.querySelector("[data-range-clear]");

  const presetButtons = root.querySelectorAll("[data-range-preset]");

  if (
    !fromInput ||
    !toInput ||
    !trigger ||
    !popover ||
    !display ||
    !monthLabel ||
    !calendarDays
  ) {
    return;
  }

  let draftFrom = fromInput.value || "";
  let draftTo = toInput.value || "";

  const parseDate = (value) => {
    if (!value) return null;

    const [year, month, day] = value.split("-").map(Number);

    return new Date(year, month - 1, day);
  };

  const toDateValue = (date) => {
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, "0");
    const day = String(date.getDate()).padStart(2, "0");

    return `${year}-${month}-${day}`;
  };

  const formatDate = (value) => {
    const date = parseDate(value);

    if (!date) return "";

    return date.toLocaleDateString(undefined, {
      month: "short",
      day: "2-digit",
      year: "numeric",
    });
  };

  const monthStart = (date) => {
    return new Date(date.getFullYear(), date.getMonth(), 1);
  };

  let displayedMonth = monthStart(
    parseDate(draftFrom) || new Date()
  );

  const clearActivePresets = () => {
    presetButtons.forEach((button) => {
      button.classList.remove("is-active");
      button.setAttribute("aria-pressed", "false");
    });
  };

  const setActivePreset = (activeButton) => {
    presetButtons.forEach((button) => {
      const active = button === activeButton;

      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", String(active));
    });
  };

  const updateDisplay = () => {
    if (draftFrom && draftTo) {
      display.textContent =
        `${formatDate(draftFrom)} – ${formatDate(draftTo)}`;
    } else if (draftFrom) {
      display.textContent =
        `${formatDate(draftFrom)} – Choose end date`;
    } else {
      display.textContent = "Select date range";
    }
  };

  const renderCalendar = () => {
    const year = displayedMonth.getFullYear();
    const month = displayedMonth.getMonth();

    monthLabel.textContent = displayedMonth.toLocaleDateString(
      undefined,
      {
        month: "long",
        year: "numeric",
      }
    );

    const firstDay = new Date(year, month, 1).getDay();
    const daysInMonth = new Date(year, month + 1, 0).getDate();

    const todayValue = toDateValue(new Date());

    let html = "";

    // Empty cells before the first day
    for (let i = 0; i < firstDay; i++) {
      html += '<span class="date-range-empty"></span>';
    }

    // Calendar days
    for (let day = 1; day <= daysInMonth; day++) {
      const date = new Date(year, month, day);
      const value = toDateValue(date);

      const isStart = value === draftFrom;
      const isEnd = value === draftTo;

      const isInRange =
        draftFrom &&
        draftTo &&
        value >= draftFrom &&
        value <= draftTo;

      const isToday = value === todayValue;

      const classes = ["date-range-day"];

      if (isInRange) classes.push("is-in-range");
      if (isStart) classes.push("is-start");
      if (isEnd) classes.push("is-end");
      if (isToday) classes.push("is-today");

      html += `
        <button
          type="button"
          class="${classes.join(" ")}"
          data-date="${value}"
          aria-label="${formatDate(value)}"
          aria-pressed="${isStart || isEnd}">
          ${day}
        </button>
      `;
    }

    // Complete the last calendar row
    const remaining = (7 - ((firstDay + daysInMonth) % 7)) % 7;

    for (let i = 0; i < remaining; i++) {
      html += '<span class="date-range-empty"></span>';
    }

    calendarDays.innerHTML = html;

    if (!draftFrom) {
      hint.textContent = "Choose a start date";
    } else if (!draftTo) {
      hint.textContent =
        `Start: ${formatDate(draftFrom)}. Choose an end date.`;
    } else {
      hint.textContent =
        `${formatDate(draftFrom)} – ${formatDate(draftTo)}`;
    }

    applyButton.disabled = !(draftFrom && draftTo);

    updateDisplay();
  };

  const closePicker = () => {
    popover.hidden = true;
    trigger.setAttribute("aria-expanded", "false");

    // Restore the last applied range if selection was incomplete
    draftFrom = fromInput.value || "";
    draftTo = toInput.value || "";

    displayedMonth = monthStart(
      parseDate(draftFrom) || new Date()
    );

    updateDisplay();
  };

  const openPicker = () => {
    draftFrom = fromInput.value || "";
    draftTo = toInput.value || "";

    displayedMonth = monthStart(
      parseDate(draftFrom) || new Date()
    );

    renderCalendar();

    popover.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
  };

  // Open and close popup
  trigger.addEventListener("click", () => {
    if (popover.hidden) {
      openPicker();
    } else {
      closePicker();
    }
  });

  // Previous month
  prevButton.addEventListener("click", () => {
    displayedMonth = new Date(
      displayedMonth.getFullYear(),
      displayedMonth.getMonth() - 1,
      1
    );

    renderCalendar();
  });

  // Next month
  nextButton.addEventListener("click", () => {
    displayedMonth = new Date(
      displayedMonth.getFullYear(),
      displayedMonth.getMonth() + 1,
      1
    );

    renderCalendar();
  });

  // Select start and end dates
  calendarDays.addEventListener("click", (event) => {
    const dayButton = event.target.closest("[data-date]");

    if (!dayButton) return;

    const selectedDate = dayButton.dataset.date;

    if (!draftFrom || draftTo) {
      draftFrom = selectedDate;
      draftTo = "";
    } else if (selectedDate < draftFrom) {
      // Swap dates if the selected end date is earlier
      draftTo = draftFrom;
      draftFrom = selectedDate;
    } else {
      draftTo = selectedDate;
    }

    displayedMonth = monthStart(parseDate(selectedDate));

    clearActivePresets();

    renderCalendar();
  });

  // Apply selected range
  applyButton.addEventListener("click", () => {
    if (!draftFrom || !draftTo) return;

    fromInput.value = draftFrom;
    toInput.value = draftTo;

    clearActivePresets();
    closePicker();

    reload();
  });

  // Clear selected range
  clearButton.addEventListener("click", () => {
    fromInput.value = "";
    toInput.value = "";

    draftFrom = "";
    draftTo = "";

    clearActivePresets();

    closePicker();

    reload();
  });

  // Quick date presets
  presetButtons.forEach((button) => {
    button.addEventListener("click", () => {
      const days = Number(button.dataset.rangePreset);

      if (!Number.isInteger(days) || days < 1) return;

      const endDate = new Date();
      endDate.setHours(0, 0, 0, 0);

      const startDate = new Date(endDate);
      startDate.setDate(startDate.getDate() - days + 1);

      fromInput.value = toDateValue(startDate);
      toInput.value = toDateValue(endDate);

      draftFrom = fromInput.value;
      draftTo = toInput.value;

      setActivePreset(button);
      closePicker();

      reload();
    });
  });

  // Keep the calendar open when interacting with its contents
popover.addEventListener("click", (event) => {
  event.stopPropagation();
});

// Close only when clicking outside the picker
document.addEventListener("click", (event) => {
  const clickedInside =
    root.contains(event.target) ||
    popover.contains(event.target) ||
    trigger.contains(event.target);

  if (!clickedInside && !popover.hidden) {
    closePicker();
  }
});

  // Close using Escape
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !popover.hidden) {
      closePicker();
      trigger.focus();
    }
  });

  updateDisplay();
};

// Initialize File Activity date picker
setupDateRangePicker(
  document.querySelector("#view-files .date-range-picker"),
  "files-date-from",
  "files-date-to",
  resetAndReload("files")
);

// Initialize Events date picker
setupDateRangePicker(
  document.querySelector("#subtab-events-log .date-range-picker"),
  "events-date-from",
  "events-date-to",
  resetAndReload("events")
);

 // Shared date range controls for Events and File Activity

const toLocalDateInputValue = (date) => {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");

  return `${year}-${month}-${day}`;
};

const setupDateRange = (fromId, toId, presetSelector, reloadKey) => {
  const fromInput = document.getElementById(fromId);
  const toInput = document.getElementById(toId);
  const presetButtons = document.querySelectorAll(presetSelector);

  // Prevent invalid date ranges
  const syncDateConstraints = () => {
    fromInput.max = toInput.value || "";
    toInput.min = fromInput.value || "";
  };

  const clearActivePreset = () => {
    presetButtons.forEach((button) => {
      button.classList.remove("is-active");
      button.setAttribute("aria-pressed", "false");
    });
  };

  // Manual date selection
  const handleDateChange = () => {
    syncDateConstraints();
    clearActivePreset();
    resetAndReload(reloadKey)();
  };

  fromInput.addEventListener("change", handleDateChange);
  toInput.addEventListener("change", handleDateChange);

  // Today, 7 days, and 30 days
  presetButtons.forEach((button) => {
    button.addEventListener("click", () => {
      const days = Number(button.dataset.rangeDays);

      const endDate = new Date();
      endDate.setHours(0, 0, 0, 0);

      const startDate = new Date(endDate);
      startDate.setDate(startDate.getDate() - days + 1);

      fromInput.value = toLocalDateInputValue(startDate);
      toInput.value = toLocalDateInputValue(endDate);

      syncDateConstraints();
      clearActivePreset();

      button.classList.add("is-active");
      button.setAttribute("aria-pressed", "true");

      resetAndReload(reloadKey)();
    });
  });

  syncDateConstraints();
};

// Events date range
setupDateRange(
  "events-date-from",
  "events-date-to",
  "#subtab-events-log .events-date-range .date-preset-btn",
  "events"
);

// File Activity date range
setupDateRange(
  "files-date-from",
  "files-date-to",
  "#view-files .files-date-range .date-preset-btn",
  "files"
);

  document.getElementById("computers-search").addEventListener("input", debounce(resetAndReload("computers")));
  document.getElementById("computers-status-filter").addEventListener("change", resetAndReload("computers"));

  document.getElementById("software-search").addEventListener("input", debounce(resetAndReload("software")));
  document.getElementById("software-computer-filter").addEventListener("change", resetAndReload("software"));
  document.getElementById("software-status-filter").addEventListener("change", () => {
    const status = document.getElementById("software-status-filter").value;
    document.querySelectorAll("#view-software .software-subtab").forEach((tab) => {
      tab.classList.toggle("active", tab.dataset.softwareStatus === status);
    });
    state.pagination.software.offset = 0;
    runActiveLoader();
  });

  document.querySelectorAll("#view-software .software-subtab").forEach((tab) => {
    tab.addEventListener("click", () => {
      const status = tab.dataset.softwareStatus || "all";
      document.getElementById("software-status-filter").value = status;
      document.querySelectorAll("#view-software .software-subtab").forEach((t) => {
        t.classList.toggle("active", t === tab);
      });
      state.pagination.software.offset = 0;
      runActiveLoader();
    });
  });

  document.getElementById("files-search").addEventListener("input", debounce(resetAndReload("files")));
  document.getElementById("files-computer-filter").addEventListener("change", resetAndReload("files"));
  document.getElementById("files-ext-filter").addEventListener("input", debounce(resetAndReload("files")));

  document.getElementById("events-search").addEventListener("input", debounce(resetAndReload("events")));
  document.getElementById("events-computer-filter").addEventListener("change", resetAndReload("events"));
  document.getElementById("events-type-filter").addEventListener("change", resetAndReload("events"));
  // Handle manual date selection
const handleEventsDateChange = () => {
  syncEventsDateConstraints();
  clearActiveEventDatePreset();
  resetAndReload("events")();
};

eventsDateFrom.addEventListener("change", handleEventsDateChange);
eventsDateTo.addEventListener("change", handleEventsDateChange);

// Handle quick date presets
eventDatePresetButtons.forEach((button) => {
  button.addEventListener("click", () => {
    applyEventDatePreset(button.dataset.rangeDays, button);
  });
});

  document.getElementById("sessions-search").addEventListener("input", debounce(resetAndReload("sessions")));
  document.getElementById("sessions-computer-filter").addEventListener("change", resetAndReload("sessions"));
  document.getElementById("sessions-active-only").addEventListener("change", resetAndReload("sessions"));

  document.querySelectorAll("#view-events .subtab").forEach((tab) => {
    tab.addEventListener("click", () => {
      state.eventsSubtab = tab.dataset.subtab;
      document.querySelectorAll("#view-events .subtab").forEach((t) => t.classList.toggle("active", t === tab));
      document.getElementById("subtab-events-log").classList.toggle("hidden", state.eventsSubtab !== "events-log");
      document.getElementById("subtab-sessions-log").classList.toggle("hidden", state.eventsSubtab !== "sessions-log");
      runActiveLoader();
    });
  });

  document.getElementById("generate-report-btn").addEventListener("click", () => generateReport().catch(handleReportError));
  document.getElementById("export-csv-btn").addEventListener("click", async () => {
    const url = api.buildReportCsvUrl(getReportFilters());
    const adminKey = getAdminKey();
    if (!adminKey) {
      window.location.href = url;
      return;
    }
    try {
      const resp = await fetch(url, { headers: { "X-Admin-Key": adminKey } });
      if (!resp.ok) throw new Error(`Export failed (${resp.status})`);
      const blob = await resp.blob();
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = "monitorwatch-activity-report.csv";
      link.click();
      URL.revokeObjectURL(link.href);
      showToast("CSV export downloaded.");
    } catch (err) {
      showToast(err.message || "CSV export failed.", "error");
    }
  });
  document.getElementById("print-report-btn").addEventListener("click", () => window.print());
}

function handleReportError(err) {
  if (err instanceof UnauthorizedError) {
    document.getElementById("admin-key-modal").classList.remove("hidden");
    document.getElementById("admin-key-input").focus();
    return;
  }
  document.getElementById("report-output").innerHTML = '<div class="empty-state">Unable to generate the report.</div>';
  showToast(err.message || "Unable to generate the report.", "error");
}

function init() {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
  document.querySelectorAll("[data-jump]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.jump));
  });

  document.getElementById("refresh-now-btn").addEventListener("click", () => runActiveLoader());
  document.getElementById("theme-toggle-btn").addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyTheme(next);
  });

  document.getElementById("drawer-close-btn").addEventListener("click", closeDrawer);
  document.getElementById("drawer-backdrop").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && isDrawerOpen()) closeDrawer();
  });

  document.getElementById("admin-key-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const input = document.getElementById("admin-key-input");
    setAdminKey(input.value);
    input.value = "";
    document.getElementById("admin-key-modal").classList.add("hidden");
    runActiveLoader();
  });

  bindFilterControls();
  setupAutoRefresh();
  runActiveLoader();
}

init();
