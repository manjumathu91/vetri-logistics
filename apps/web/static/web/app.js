/* Vetri Logistics web dashboards. Talks ONLY to the existing REST API with the login session + CSRF token.
   Every value shown is escaped (esc) before it is placed in HTML. */
(() => {
  const cfg = JSON.parse(document.getElementById("module-config").textContent);
  const meta = JSON.parse(document.getElementById("page-meta").textContent);
  const page = document.getElementById("page");
  const API = meta.api;

  // ---------------------------------------------------------------- helpers
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const get = (o, path) => path.split(".").reduce((a, k) => (a == null ? a : a[k]), o);
  const csrfToken = () => (document.querySelector("[name=csrfmiddlewaretoken]") || {}).value || "";
  const fmtDate = (v) => (v ? new Date(v).toLocaleDateString() : "—");
  const fmtDateTime = (v) => (v ? new Date(v).toLocaleString() : "—");
  const title = (s) => String(s ?? "").replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
  const TONE = { ACTIVE: "success", APPROVED: "success", RESOLVED: "success", COMPLETED: "success", PASSED: "success", CLOSED: "dark", COMPLETION_APPROVED: "success", COMPLETION_SUBMITTED: "warning", COMPLETION_RETURNED: "danger", SENT: "success", ADMIN_APPROVED: "success",
    OPEN: "danger", REJECTED: "danger", FAILED: "danger", CANCELLED: "secondary", INACTIVE: "secondary", MANAGER_REJECTED: "danger", MANAGER_CORRECTION: "warning", RETURNED: "warning", ADMIN_REJECTED: "danger",
    PENDING: "warning", REPORTED: "warning", ACKNOWLEDGED: "warning", UNDER_REPAIR: "info", IN_PROGRESS: "primary", SUBMITTED_TO_MANAGER: "warning",
    MANAGER_APPROVED: "info", ASSIGNED_TO_SUPERVISOR: "info", CREATED: "secondary", HIGH: "danger", URGENT: "danger", CRITICAL: "danger", ON_LEAVE: "warning" };
  const badge = (v) => `<span class="badge text-bg-${TONE[v] || "secondary"}">${esc(title(v))}</span>`;

  function errorText(data, status) {
    const e = data && data.error;
    if (!e) return `Request failed (${status}).`;
    const parts = [e.message && e.message !== "error" ? e.message : ""];
    const d = e.details;
    if (d && typeof d === "object") for (const [k, v] of Object.entries(d)) parts.push(`${k === "non_field_errors" || k === "detail" ? "" : title(k) + ": "}${[].concat(v).join(" ")}`);
    return parts.filter(Boolean).join(" · ") || `Request failed (${status}).`;
  }
  async function api(url, { method = "GET", body = null, form = false } = {}) {
    const headers = { Accept: "application/json", "X-CSRFToken": csrfToken() };
    if (body && !form) headers["Content-Type"] = "application/json";
    const res = await fetch(url, { method, headers, body: body && !form ? JSON.stringify(body) : body, credentials: "same-origin" });
    if (res.status === 204) return null;
    let data = null;
    try { data = await res.json(); } catch (_) { /* not JSON */ }
    if (res.status === 401) { location.href = "/login/?next=" + encodeURIComponent(location.pathname); throw new Error("Session expired"); }
    // Signing in again in another tab changes the token; reload this page to pick up the new one.
    if (res.status === 403 && JSON.stringify(data).includes("CSRF")) { location.reload(); throw new Error("Page refreshed. Please try again."); }
    if (!res.ok) { const err = new Error(errorText(data, res.status)); err.status = res.status; err.data = data; throw err; }
    return data;
  }
  const qs = (o) => Object.entries(o).filter(([, v]) => v !== "" && v != null).map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join("&");

  function toast(msg, kind = "success") {
    const el = document.createElement("div");
    el.className = `toast align-items-center text-bg-${kind} border-0`;
    el.setAttribute("role", "alert");
    el.innerHTML = `<div class="d-flex"><div class="toast-body">${esc(msg)}</div><button class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast" aria-label="Close"></button></div>`;
    document.getElementById("toasts").appendChild(el);
    const t = new bootstrap.Toast(el, { delay: kind === "danger" ? 7000 : 3500 });
    el.addEventListener("hidden.bs.toast", () => el.remove());
    t.show();
  }
  const modalOf = (id) => bootstrap.Modal.getOrCreateInstance(document.getElementById(id));

  // ---------------------------------------------------------------- field inputs (forms and prompts)
  async function optionsFor(field) {
    if (field.choices) return field.choices;
    if (field.lookup) {
      const data = await api(field.lookup.endpoint + (field.lookup.endpoint.includes("?") ? "&" : "?") + (field.lookup.params || "page_size=100"));
      const rows = data.results || data;
      return rows.map((r) => ({ value: r.id, label: get(r, field.lookup.label) || r.full_name || r.username || r.employee_code || r.registration_number || `#${r.id}` }));
    }
    return [];
  }
  async function inputHtml(field, value) {
    const id = "f_" + field.name.replace(/\./g, "_");
    const req = field.required ? "required" : "";
    const label = `<label class="form-label" for="${id}">${esc(field.label)}${field.required ? " *" : ""}</label>`;
    if (field.type === "hidden") return `<input type="hidden" name="${esc(field.name)}" value="${esc(field.value)}">`;
    if (field.type === "checkbox")
      return `<div class="col-md-6"><div class="form-check mt-4"><input class="form-check-input" type="checkbox" id="${id}" name="${esc(field.name)}" ${value ? "checked" : ""}><label class="form-check-label" for="${id}">${esc(field.label)}</label></div></div>`;
    let control;
    if (field.type === "select") {
      const opts = await optionsFor(field);
      control = `<select class="form-select" id="${id}" name="${esc(field.name)}" ${req}><option value="">${field.required ? "Select…" : "—"}</option>` +
        opts.map((o) => `<option value="${esc(o.value)}" ${String(o.value) === String(value ?? "") ? "selected" : ""}>${esc(o.label)}</option>`).join("") + "</select>";
    } else if (field.type === "textarea") {
      control = `<textarea class="form-control" id="${id}" name="${esc(field.name)}" rows="3" ${req}>${esc(value)}</textarea>`;
    } else if (field.type === "file") {
      control = `<input class="form-control" type="file" id="${id}" name="${esc(field.name)}" accept=".pdf,.jpg,.jpeg,.png">`;
    } else {
      let v = value ?? "";
      if (field.type === "datetime-local" && v) { const d = new Date(v); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); v = d.toISOString().slice(0, 16); }
      control = `<input class="form-control" type="${esc(field.type)}" id="${id}" name="${esc(field.name)}" value="${esc(v)}" ${field.step ? `step="${esc(field.step)}"` : ""} ${req} ${field.type === "password" ? 'autocomplete="new-password"' : ""}>`;
    }
    return `<div class="col-md-6">${label}${control}<div class="invalid-feedback"></div></div>`;
  }
  function collect(formEl, fields, original, multipart) {
    const out = multipart ? new FormData() : {};
    const put = (name, v) => {
      if (multipart) { out.append(name, v); return; }
      const parts = name.split("."); let o = out;
      parts.slice(0, -1).forEach((p) => { o = o[p] = o[p] || {}; });
      o[parts[parts.length - 1]] = v;
    };
    for (const f of fields) {
      const el = formEl.elements[f.name];
      if (!el) continue;
      if (f.type === "file") { if (el.files[0]) put(f.name, el.files[0]); continue; }
      let v = f.type === "checkbox" ? el.checked : el.value;
      if (f.type === "datetime-local" && v) v = new Date(v).toISOString();
      const had = original && get(original, f.name) != null && get(original, f.name) !== "";
      if (v === "" && !had) continue;
      if (v === "") v = null;
      else if (f.type === "number" && v !== null) v = multipart ? v : Number(v);
      else if (f.type === "select" && f.lookup && v !== null) v = multipart ? v : Number(v);
      put(f.name, v === null && multipart ? "" : v);
    }
    return out;
  }
  function showFormErrors(formEl, err) {
    const alert = formEl.querySelector(".form-alert");
    alert.textContent = err.message; alert.classList.remove("d-none");
    const d = err.data && err.data.error && err.data.error.details;
    formEl.querySelectorAll(".is-invalid").forEach((e) => e.classList.remove("is-invalid"));
    if (d) for (const k of Object.keys(d)) {
      const el = formEl.elements[k] || formEl.elements[`new_user.${k}`];
      if (el) { el.classList.add("is-invalid"); const fb = el.parentElement.querySelector(".invalid-feedback"); if (fb) fb.textContent = [].concat(d[k]).join(" "); }
    }
  }

  async function openForm(mod, row) {
    const editing = !!row;
    let original = null;
    const box = document.querySelector("#formModal .modal-content");
    box.innerHTML = `<div class="modal-body">Loading…</div>`;
    modalOf("formModal").show();
    try { original = editing ? await api(`${mod.endpoint}${row.id}/`) : null; } catch (e) { box.innerHTML = `<div class="modal-body text-danger">${esc(e.message)}</div>`; return; }
    const fields = mod.form.filter((f) => (editing ? !f.create_only : !f.edit_only));
    const inputs = await Promise.all(fields.map((f) => inputHtml(f, editing ? get(original, f.name) : f.value)));
    box.innerHTML = `<form class="modal-form" novalidate><div class="modal-header"><h2 class="h5 modal-title">${editing ? "Edit" : "Add"} — ${esc(mod.title)}</h2><button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button></div>
      <div class="modal-body"><div class="alert alert-danger form-alert d-none"></div><div class="row g-3">${inputs.join("")}</div></div>
      <div class="modal-footer"><button type="button" class="btn btn-light" data-bs-dismiss="modal">Cancel</button><button class="btn btn-primary" type="submit">${editing ? "Save changes" : "Create"}</button></div></form>`;
    const formEl = box.querySelector("form");
    formEl.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      if (!formEl.reportValidity()) return;
      const btn = formEl.querySelector("[type=submit]"); btn.disabled = true;
      try {
        const body = collect(formEl, fields, original, !!mod.multipart);
        await api(editing ? `${mod.endpoint}${row.id}/` : mod.endpoint, { method: editing ? "PATCH" : "POST", body, form: !!mod.multipart });
        modalOf("formModal").hide(); toast(editing ? "Changes saved." : "Created successfully."); state.reload();
      } catch (e) { showFormErrors(formEl, e); } finally { btn.disabled = false; }
    });
  }

  // ---------------------------------------------------------------- confirm / prompt
  async function confirmDialog({ title: t, message, prompt, danger }) {
    const box = document.querySelector("#confirmModal .modal-content");
    let promptHtml = "";
    if (prompt) {
      const f = { name: prompt.field, label: prompt.label, type: prompt.type === "select" ? "select" : prompt.type === "password" ? "password" : "textarea", required: prompt.required, lookup: prompt.lookup };
      promptHtml = `<div class="mt-3">${(await inputHtml(f, "")).replace('class="col-md-6"', "")}</div>`;
    }
    box.innerHTML = `<form class="modal-form" novalidate><div class="modal-header"><h2 class="h5 modal-title">${esc(t)}</h2><button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button></div>
      <div class="modal-body"><p class="mb-0">${esc(message || "")}</p>${promptHtml}</div>
      <div class="modal-footer"><button type="button" class="btn btn-light" data-bs-dismiss="modal">Cancel</button><button class="btn btn-${danger ? "danger" : "primary"}" type="submit">Confirm</button></div></form>`;
    modalOf("confirmModal").show();
    return new Promise((resolve) => {
      const formEl = box.querySelector("form"); let done = false;
      formEl.addEventListener("submit", (ev) => {
        ev.preventDefault();
        if (!formEl.reportValidity()) return;
        done = true; const val = prompt ? formEl.elements[prompt.field].value : null;
        modalOf("confirmModal").hide(); resolve({ ok: true, value: val });
      });
      document.getElementById("confirmModal").addEventListener("hidden.bs.modal", () => { if (!done) resolve({ ok: false }); }, { once: true });
    });
  }
  async function runAction(a, row, reload) {
    const needsDialog = a.confirm || a.prompt;
    let value = null;
    if (needsDialog) {
      const r = await confirmDialog({ title: a.label, message: a.confirm || "", prompt: a.prompt, danger: a.style === "danger" });
      if (!r.ok) return; value = r.value;
    }
    const body = {};
    if (a.prompt && value !== "" && value != null) body[a.prompt.field] = a.prompt.type === "select" ? Number(value) : value;
    try { await api(a.url.replace("{id}", row.id), { method: a.method, body }); toast(`${a.label}: done.`); reload(); }
    catch (e) { toast(e.message, "danger"); }
  }
  const whenOk = (a, row) => {
    if (a.when && a.when.never) return false;
    return Object.entries(a.when || {}).every(([k, vals]) => vals.includes(row[k]));
  };

  // ---------------------------------------------------------------- list pages
  const state = { page: 1, search: "", filters: {}, reload: () => {} };
  function cell(col, row) {
    const v = get(row, col.key);
    if (col.type === "bool") return v ? '<i class="bi bi-check-circle-fill text-success"></i>' : '<i class="bi bi-x-circle text-muted"></i>';
    if (col.type === "badge" || col.type === "status") return v ? badge(v) : "—";
    if (col.type === "date") return esc(fmtDate(v));
    if (col.type === "datetime") return esc(fmtDateTime(v));
    const s = v == null || v === "" ? "—" : String(v);
    return s.length > 45 ? `<span title="${esc(s)}">${esc(s.slice(0, 45))}…</span>` : esc(s);
  }
  async function listPage() {
    const mod = cfg;
    const filtersHtml = (mod.filters || []).map((f) => `<select class="form-select form-select-sm w-auto" data-filter="${esc(f.name)}" aria-label="Filter by ${esc(f.label)}"><option value="">${esc(f.label)}: all</option>${f.choices.map((c) => `<option value="${esc(c.value)}">${esc(c.label)}</option>`).join("")}</select>`).join("");
    const dateHtml = [["created_from", "From"], ["created_to", "To"]].map(([n, l]) => `<label class="date-filter">${l} <input type="date" class="form-control form-control-sm" data-filter="${n}"></label>`).join("") + '<button type="button" class="btn btn-sm btn-outline-secondary" data-clear><i class="bi bi-x-circle"></i> Clear filters</button>';
    const toolbarActs = (mod.toolbar || []).map((a, i) => `<button class="btn btn-sm btn-outline-secondary" data-toolbar="${i}">${esc(a.label)}</button>`).join("");
    page.innerHTML = `${mod.read_only_note ? `<div class="alert alert-info py-2">${esc(mod.read_only_note)}</div>` : ""}
      <div class="card"><div class="card-body">
        <div class="d-flex flex-wrap gap-2 align-items-center mb-3">
          ${mod.search ? '<input class="form-control form-control-sm w-auto" style="min-width:220px" type="search" placeholder="Search…" id="q" aria-label="Search">' : ""}
          ${filtersHtml}${dateHtml}${toolbarActs}
          ${mod.can_create ? '<button class="btn btn-sm btn-primary ms-auto" id="addBtn"><i class="bi bi-plus-lg"></i> Add</button>' : ""}
        </div>
        <div class="table-wrap" tabindex="0" role="region" aria-label="Table, scrolls sideways"><table class="table table-hover table-sm align-middle mb-0"><thead><tr>${mod.columns.map((c) => `<th>${esc(c.label)}</th>`).join("")}<th><span class="visually-hidden">Actions</span></th></tr></thead><tbody id="rows"><tr><td colspan="99" class="text-muted">Loading…</td></tr></tbody></table></div>
        <div class="d-flex justify-content-between align-items-center mt-3"><small class="text-muted" id="count"></small><div class="btn-group btn-group-sm"><button class="btn btn-outline-secondary" id="prev">Previous</button><button class="btn btn-outline-secondary" id="next">Next</button></div></div>
      </div></div>`;
    const body = document.getElementById("rows");
    let rows = [];
    async function load() {
      body.innerHTML = '<tr><td colspan="99" class="text-muted">Loading…</td></tr>';
      try {
        const data = await api(`${mod.endpoint}?${qs({ ...(mod.params || {}), ...state.filters, search: state.search, page: state.page })}`);
        rows = data.results || [];
        document.getElementById("count").textContent = `${data.count} record${data.count === 1 ? "" : "s"} · page ${state.page}`;
        document.getElementById("prev").disabled = !data.previous; document.getElementById("next").disabled = !data.next;
        if (!rows.length) { body.innerHTML = `<tr><td colspan="99" class="text-center text-muted py-4">No records found.</td></tr>`; return; }
        body.innerHTML = rows.map((r, i) => `<tr>${mod.columns.map((c) => `<td>${cell(c, r)}</td>`).join("")}<td class="text-end">${rowButtons(r, i)}</td></tr>`).join("");
      } catch (e) {
        // The last record on a later page was removed: step back instead of showing "Invalid page".
        if (e.status === 404 && state.page > 1) { state.page--; return load(); }
        body.innerHTML = `<tr><td colspan="99" class="text-danger">${esc(e.message)}</td></tr>`; }
    }
    function rowButtons(r, i) {
      const b = [];
      if (mod.detail) b.push(`<button class="btn btn-sm btn-outline-primary" data-view="${i}" title="View details"><i class="bi bi-eye"></i></button>`);
      if (mod.download) b.push(`<a class="btn btn-sm btn-outline-secondary" href="${API}${mod.download.replace("{id}", r.id)}" title="Download"><i class="bi bi-download"></i></a>`);
      (mod.actions || []).forEach((a, ai) => { if (whenOk(a, r)) b.push(`<button class="btn btn-sm btn-outline-${a.style}" data-act="${ai}" data-row="${i}">${esc(a.label)}</button>`); });
      if (mod.can_edit) b.push(`<button class="btn btn-sm btn-outline-secondary" data-edit="${i}" title="Edit"><i class="bi bi-pencil"></i></button>`);
      if (mod.can_delete) b.push(`<button class="btn btn-sm btn-outline-danger" data-del="${i}" title="${esc(mod.delete_label || "Delete")}"><i class="bi bi-trash"></i></button>`);
      return `<div class="d-inline-flex gap-1 flex-nowrap">${b.join("")}</div>`;
    }
    state.reload = load;
    let timer;
    const q = document.getElementById("q");
    if (q) q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { state.search = q.value.trim(); state.page = 1; load(); }, 300); });
    page.querySelector("[data-clear]").addEventListener("click", () => {
      page.querySelectorAll("[data-filter]").forEach((el) => { el.value = ""; });
      const box = page.querySelector('input[type="search"], input[placeholder^="Search"]'); if (box) box.value = "";
      state.filters = {}; state.search = ""; state.page = 1; load();
    });
    page.querySelectorAll("[data-filter]").forEach((s) => s.addEventListener("change", () => { state.filters[s.dataset.filter] = s.value; state.page = 1; load(); }));
    document.getElementById("prev").onclick = () => { if (state.page > 1) { state.page--; load(); } };
    document.getElementById("next").onclick = () => { state.page++; load(); };
    const add = document.getElementById("addBtn"); if (add) add.onclick = () => openForm(mod, null);
    page.querySelectorAll("[data-toolbar]").forEach((b) => b.onclick = () => runAction(mod.toolbar[b.dataset.toolbar], { id: 0 }, load));
    body.addEventListener("click", async (ev) => {
      const t = ev.target.closest("button"); if (!t) return;
      if (t.dataset.view != null) return openTripDetail(rows[t.dataset.view]);
      if (t.dataset.edit != null) return openForm(mod, rows[t.dataset.edit]);
      if (t.dataset.act != null) return runAction(mod.actions[t.dataset.act], rows[t.dataset.row], load);
      if (t.dataset.del != null) {
        const r = rows[t.dataset.del];
        const ans = await confirmDialog({ title: mod.delete_label || "Delete", message: mod.delete_confirm || "Are you sure?", danger: true });
        if (!ans.ok) return;
        try { await api(`${mod.endpoint}${r.id}/`, { method: "DELETE" }); toast(`${mod.delete_label || "Deleted"}: done.`); load(); } catch (e) { toast(e.message, "danger"); }
      }
    });
    load();
  }

  // ---------------------------------------------------------------- trip detail panel
  const dl = (pairs) => `<dl class="row mb-0">${pairs.filter(([, v]) => v != null && v !== "").map(([k, v]) => `<dt class="col-5 text-muted fw-normal">${esc(k)}</dt><dd class="col-7">${v}</dd>`).join("")}</dl>`;
  async function openTripDetail(row) {
    const panel = document.getElementById("detailPanel"); const bodyEl = panel.querySelector(".offcanvas-body");
    panel.querySelector(".offcanvas-title").textContent = row.trip_no || "Trip";
    bodyEl.innerHTML = "Loading…"; bootstrap.Offcanvas.getOrCreateInstance(panel).show();
    const safe = (p) => p.catch(() => null);
    const [t, hist, ver, ups, checks] = await Promise.all([
      safe(api(`${API}trips/${row.id}/`)), safe(api(`${API}trips/${row.id}/approval-history/`)), safe(api(`${API}trips/${row.id}/verifications/`)),
      safe(api(`${API}trips/${row.id}/updates/?page_size=50`)), safe(api(`${API}trips/${row.id}/checks/`)),
    ]);
    if (!t) { bodyEl.textContent = "Could not load this trip."; return; }
    const cur = (ver || []).find((v) => v.is_current) || (ver || [])[0];
    const flag = (ok) => (ok ? '<i class="bi bi-check-circle-fill text-success"></i>' : '<i class="bi bi-x-circle-fill text-danger"></i>');
    let html = `<h3 class="h6">Trip</h3>${dl([["Status", badge(t.status)], ["Route", esc(`${t.origin} → ${t.destination}`)], ["Scheduled start", esc(fmtDateTime(t.scheduled_start))],
      ["Scheduled end", t.scheduled_end ? esc(fmtDateTime(t.scheduled_end)) : ""], ["Distance (km)", esc(t.distance_km)], ["Cargo", esc(t.cargo_description)], ["Cargo weight (t)", esc(t.cargo_weight_tons)],
      ["Customer", esc(t.customer_name)], ["Remarks", esc(t.remarks)], ["Round", esc(t.round_no)]])}
      <h3 class="h6 mt-4">People &amp; vehicle</h3>${dl([["Supervisor", esc(t.supervisor_name)], ["Driver", esc(t.driver_name)], ["Driver phone", esc(t.driver_phone)], ["Vehicle", esc(t.vehicle_registration)], ["Created by", esc(t.created_by_name)]])}`;
    html += `<h3 class="h6 mt-4">Supervisor verification</h3>` + (cur ? dl([["Trip details", flag(cur.trip_details_ok)], ["Driver", flag(cur.driver_ok)], ["Vehicle", flag(cur.vehicle_ok)], ["Documents", flag(cur.documents_ok)],
      ["Passed", flag(cur.is_passed)], ["By", esc(cur.verified_by_name)], ["Remarks", esc(cur.remarks)]]) : '<p class="text-muted small">Not verified yet.</p>');
    if (checks) {
      html += `<h4 class="h6 mt-3">System checks ${checks.all_clear ? '<span class="badge text-bg-success">all clear</span>' : '<span class="badge text-bg-danger">problems found</span>'}</h4>`;
      const probs = ["trip_details", "driver", "vehicle", "documents"].flatMap((k) => (checks[k] || []).map((m) => `<li><strong>${esc(title(k))}:</strong> ${esc(m)}</li>`));
      if (probs.length) html += `<ul class="small">${probs.join("")}</ul>`;
    }
    html += `<h3 class="h6 mt-4">Approval history</h3>` + ((hist || []).length ? (hist || []).map((h) => `<div class="timeline-item"><div class="small"><strong>${esc(title(h.stage))} · ${esc(title(h.action))}</strong> — ${esc(h.actor_name)} <span class="text-muted">(${esc(fmtDateTime(h.created_at))})</span></div>${h.reason ? `<div class="small text-muted">${esc(h.reason)}</div>` : ""}</div>`).join("") : '<p class="text-muted small">No history yet.</p>');
    const upRows = (ups && ups.results) || [];
    html += `<h3 class="h6 mt-4">Driver updates</h3>` + (upRows.length ? upRows.map((u) => `<div class="timeline-item"><div class="small"><strong>${esc(title(u.update_type))}</strong>${u.location_text ? ` · ${esc(u.location_text)}` : ""}${u.odometer_km != null ? ` · ${esc(u.odometer_km)} km` : ""} <span class="text-muted">(${esc(fmtDateTime(u.created_at))})</span></div>${u.notes ? `<div class="small">${esc(u.notes)}</div>` : ""}${(u.attachments || []).map((a) => `<a class="small me-2" href="${esc(a.download_url)}"><i class="bi bi-paperclip"></i>${esc(a.original_filename)}</a>`).join("")}</div>`).join("") : '<p class="text-muted small">No driver updates.</p>');
    if (["COMPLETED", "COMPLETION_SUBMITTED", "COMPLETION_APPROVED", "COMPLETION_RETURNED", "CLOSED"].includes(t.status)) {
      const cv = await api(`${API}trips/${row.id}/completion-verifications/`).catch(() => null);
      const ccur = (cv || []).find((v) => v.is_current) || (cv || [])[0];
      html += `<h3 class="h6 mt-4">Completion verification</h3>` + (ccur ? dl([["Information", flag(ccur.information_ok)], ["Cargo", flag(ccur.cargo_ok)], ["Attachments", flag(ccur.attachments_ok)], ["Passed", flag(ccur.is_passed)], ["By", esc(ccur.verified_by_name)], ["Remarks", esc(ccur.remarks)]]) : '<p class="text-muted small">Awaiting Supervisor completion verification.</p>');
      const rep = await api(`${API}trips/${row.id}/completion-report/`).catch(() => null);
      if (rep) html += `<h3 class="h6 mt-4">Completion report</h3>${dl([["Summary", esc(rep.summary)], ["Cargo condition", esc(rep.cargo_condition)], ["Receiver", esc(rep.receiver_name)], ["Delivered at", rep.delivered_at ? esc(fmtDateTime(rep.delivered_at)) : ""], ["Delay reason", esc(rep.delay_reason)], ["Distance (km)", esc(rep.distance_km)]])}`;
    }
    bodyEl.innerHTML = html;
  }

  // ---------------------------------------------------------------- dashboard
  const charts = [];
  // Horizontal bars with the value written in each label; zero rows are hidden so the chart stays readable.
  function chart(id, obj, type = "bar", animate = true) {
    const el = document.getElementById(id); if (!el || !window.Chart) return;
    const rows = Object.entries(obj).map(([k, v]) => [title(k), Number(v)]).filter(([, v]) => v > 0);
    if (!rows.length) { el.parentElement.innerHTML = '<p class="chart-empty">No data yet.</p>'; return; }
    const colors = ["#2563eb", "#f59e0b", "#10b981", "#8b5cf6", "#ef4444", "#06b6d4", "#ec4899", "#84cc16", "#f97316", "#64748b"];
    if (type === "doughnut") {
      charts.push(new Chart(el, { type, data: { labels: rows.map(([k, v]) => `${k}: ${v}`), datasets: [{ data: rows.map(([, v]) => v), backgroundColor: rows.map((_, i) => colors[i % colors.length]), hoverOffset: 12 }] },
        options: { animation: animate && { duration: 900 }, responsive: true, maintainAspectRatio: false, layout: { padding: 8 }, plugins: { legend: { position: "bottom" } } } }));
      return;
    }
    charts.push(new Chart(el, { type: "bar", data: { labels: rows.map(([k, v]) => `${k}: ${v}`), datasets: [{ data: rows.map(([, v]) => v), backgroundColor: rows.map((_, i) => colors[i % colors.length]), hoverBorderColor: "#1a1f29", hoverBorderWidth: 2, borderRadius: 6, maxBarThickness: 22 }] },
      options: { indexAxis: "y", animation: animate && { duration: 900 }, responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { x: { beginAtZero: true, ticks: { precision: 0 } }, y: { ticks: { autoSkip: false } } } } }));
  }
  const BOARD = [
    ["Planning", ["CREATED", "ASSIGNED_TO_SUPERVISOR", "MANAGER_CORRECTION"]],
    ["Approval", ["SUBMITTED_TO_MANAGER", "MANAGER_APPROVED"]],
    ["On the road", ["ADMIN_APPROVED", "IN_PROGRESS"]],
    ["Closing", ["COMPLETED", "COMPLETION_SUBMITTED", "COMPLETION_APPROVED", "COMPLETION_RETURNED"]],
    ["Closed", ["CLOSED"]],
  ];
  let seenStatus = null; // trip id -> status at the last refresh, to highlight cards that moved
  function boardHtml(trips, counts, base) {
    const cols = BOARD.map(([name, statuses]) => {
      const total = statuses.reduce((n, k) => n + (counts[k] || 0), 0);
      const rows = trips.filter((r) => statuses.includes(r.status)).slice(0, 5);
      const cards = rows.map((r) => `<button type="button" class="trip-card ${seenStatus && seenStatus[r.id] !== r.status ? "moved" : ""}" data-trip="${esc(r.id)}"><strong>${esc(r.trip_no || "Draft trip")}</strong><span>${esc(r.origin)} → ${esc(r.destination)}</span>${badge(r.status)}</button>`).join("");
      return `<section class="board-col"><h3>${name}<span>${total}</span></h3>${cards || `<p class="empty">${total ? "Open Trips to see these" : "No trips"}</p>`}${rows.length && total > rows.length ? `<a href="${esc(base)}trips/">+${total - rows.length} more</a>` : ""}</section>`;
    }).join("");
    return `<h2 class="h6">Trips by status</h2><div class="board mb-3">${cols}</div>`;
  }
  function countUp(root) {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    root.querySelectorAll(".stat-card .value").forEach((el) => {
      const end = Number(el.textContent); if (!Number.isInteger(end) || end < 1) return;
      const start = performance.now();
      const step = (now) => { const p = Math.min(1, (now - start) / 600); el.textContent = Math.round(end * p); if (p < 1) requestAnimationFrame(step); };
      requestAnimationFrame(step);
    });
  }
  const ICONS = { "Active trips": "truck", "Needs my approval": "check2-circle", "Pending approvals": "hourglass-split", "Active SOS alerts": "exclamation-octagon" };
  const stat = (label, value, tone = "", href = "") => `<div class="col-6 col-lg-3"><div class="card stat-card ${tone} ${ICONS[label] ? "hue hue-" + ICONS[label] : ""} shadow-sm h-100"><div class="card-body py-3">${ICONS[label] ? `<i class="bi bi-${ICONS[label]} stat-icon" aria-hidden="true"></i>` : ""}<div class="text-muted small">${esc(label)}</div><div class="value">${esc(value)}</div>${href ? `<a class="small stretched-link" href="${esc(href)}">View</a>` : ""}</div></div></div>`;
  async function dashboardPage(refresh = false) {
    const base = `/app/${meta.area}/`;
    let d;
    try { d = await api(`${API}reports/dashboard/`); } catch (e) { if (!refresh) page.innerHTML = `<div class="alert alert-danger">${esc(e.message)}</div>`; return; }
    const [list, recent, notes] = await Promise.all([api(`${API}trips/?page_size=100`).catch(() => null), api(`${API}trip-updates/?page_size=6`).catch(() => null), api(`${API}notifications/?page_size=5`).catch(() => null)]);
    const t = d.trips, a = d.approvals, m = d.mechanical_issues, tot = d.totals, c = d.compliance;
    const trips = (list && list.results) || [];
    const more = [["Total trips", t.total, "trips/"], ["Open issues", m.open, "issues/"], ["In repair", m.in_progress, "issues/"], ["Resolved issues", m.resolved, "issues/"],
      ...(tot ? [["Drivers", `${tot.drivers.active} / ${tot.drivers.total}`, "drivers/"], ["Supervisors", `${tot.supervisors.active} / ${tot.supervisors.total}`, "supervisors/"], ["Vehicles", `${tot.vehicles.active} / ${tot.vehicles.total}`, "vehicles/"]] : []),
      ["Expenses to approve", a.expenses_awaiting_manager, "expenses/"], ["Rejected / cancelled trips", ["MANAGER_REJECTED", "ADMIN_REJECTED", "CANCELLED"].reduce((n, k) => n + (t.by_status[k] || 0), 0), "trips/"]];
    let html = `${d.sos.active ? `<a class="sos-strip" href="${base}sos/"><i class="bi bi-exclamation-octagon-fill"></i> ${esc(d.sos.active)} active SOS alert(s). Open now</a>` : ""}
    <div class="row g-3 mb-3">
      ${stat("Active trips", t.in_progress, "", base + "trips/")}${stat("Needs my approval", a.awaiting_my_approval, a.awaiting_my_approval ? "warn" : "", base + "trips/")}
      ${stat("Pending approvals", a.total, a.total ? "warn" : "", base + "trips/")}${stat("Active SOS alerts", d.sos.active, d.sos.active ? "bad" : "", base + "sos/")}
    </div>
    <div class="chips mb-3">${more.map(([l, v, h]) => `<a href="${esc(base + h)}">${esc(l)} <strong>${esc(v)}</strong></a>`).join("")}</div>
    ${boardHtml(trips, t.by_status, base)}
    <div class="row g-3 mb-3">
      <div class="col-lg-4"><div class="card h-100"><div class="card-header">Trips by status</div><div class="card-body"><div class="chart-box"><canvas id="c1" role="img" aria-label="Trips by status"></canvas></div></div></div></div><div class="col-lg-4"><div class="card h-100"><div class="card-header">Mechanical issues by category</div><div class="card-body"><div class="chart-box"><canvas id="c2" role="img" aria-label="Mechanical issues by category"></canvas></div></div></div></div><div class="col-lg-4"><div class="card h-100"><div class="card-header">Expenses by status (count)</div><div class="card-body"><div class="chart-box"><canvas id="c3" role="img" aria-label="Expenses by status (count)"></canvas></div></div></div></div>
    </div>
    <div class="row g-3 mb-3">
      <div class="col-lg-7"><div class="card h-100"><div class="card-header d-flex justify-content-between"><span>Waiting for my action</span><a class="small" href="${base}trips/">All trips</a></div><div class="table-wrap" tabindex="0" role="region" aria-label="Table, scrolls sideways"><table class="table table-sm mb-0"><thead><tr><th>Trip</th><th>Route</th><th>Supervisor</th><th>Driver</th><th>Status</th></tr></thead><tbody>
        ${(d.approval_queue || []).map((q) => `<tr><td>${esc(q.trip_no)}</td><td>${esc(q.origin)} → ${esc(q.destination)}</td><td>${esc(q.supervisor_name)}</td><td>${esc(q.driver_name)}</td><td>${badge(q.status)}</td></tr>`).join("") || '<tr><td colspan="5" class="text-muted text-center py-3">Nothing waiting.</td></tr>'}</tbody></table></div></div></div>
      <div class="col-lg-5"><div class="card h-100"><div class="card-header d-flex justify-content-between"><span class="text-danger"><i class="bi bi-exclamation-octagon"></i> Active SOS</span><a class="small" href="${base}sos/">All SOS</a></div><ul class="list-group list-group-flush">
        ${(d.sos.latest_active || []).map((s) => `<li class="list-group-item"><div class="d-flex justify-content-between"><strong>${esc(s.category_display)}</strong>${badge(s.status)}</div><div class="small text-muted">${esc(s.driver_name)} · ${esc(s.trip_no || "no trip")} · ${esc(s.location_text)}</div></li>`).join("") || '<li class="list-group-item text-muted">No active alerts.</li>'}</ul></div></div>
    </div>
    <div class="row g-3">
      ${c ? `<div class="col-lg-4"><div class="card h-100"><div class="card-header">Compliance alerts (next ${esc(c.window_days)} days)</div><ul class="list-group list-group-flush small">
        ${[["Licences expired", c.licences_expired, 1], ["Licences expiring", c.licences_expiring], ["Vehicle papers expired", c.vehicle_items_expired, 1], ["Vehicle papers expiring", c.vehicle_items_expiring], ["Documents expired", c.documents_expired, 1], ["Documents unverified", c.documents_unverified]].map(([l, n, bad]) => `<li class="list-group-item d-flex justify-content-between">${esc(l)}<span class="badge text-bg-${n ? (bad ? "danger" : "warning") : "success"}">${esc(n)}</span></li>`).join("")}</ul></div></div>` : ""}
      <div class="col-lg-4"><div class="card h-100"><div class="card-header">Recent driver updates</div><ul class="list-group list-group-flush small">
        ${((recent && recent.results) || []).map((u) => `<li class="list-group-item"><strong>${esc(u.trip_no || "")}</strong> ${esc(title(u.update_type))} — ${esc(u.location_text || u.notes || "")}<div class="text-muted">${esc(fmtDateTime(u.created_at))}</div></li>`).join("") || '<li class="list-group-item text-muted">No updates yet.</li>'}</ul></div></div>
      <div class="col-lg-4"><div class="card h-100"><div class="card-header d-flex justify-content-between"><span>Recent notifications</span><a class="small" href="${base}notifications/">All</a></div><ul class="list-group list-group-flush small">
        ${((notes && notes.results) || []).map((n) => `<li class="list-group-item ${n.is_read ? "" : "fw-semibold"}">${esc(n.title)}<div class="text-muted fw-normal">${esc(fmtDateTime(n.created_at))}</div></li>`).join("") || '<li class="list-group-item text-muted">No notifications.</li>'}</ul></div></div>
    </div>
    <p class="text-muted small mt-3">Generated ${esc(fmtDateTime(d.generated_at))} · pending approvals = trips awaiting Manager (${esc(a.trips_awaiting_manager)}) + trips awaiting Admin (${esc(a.trips_awaiting_admin)}) + expenses awaiting Manager (${esc(a.expenses_awaiting_manager)}).</p>`;
    charts.splice(0).forEach((c) => c.destroy());
    const oldBoard = page.querySelector(".board"), scrolled = oldBoard ? oldBoard.scrollLeft : 0, y = window.scrollY;
    page.innerHTML = html;
    if (refresh) { page.querySelector(".board").scrollLeft = scrolled; window.scrollTo(0, y); }
    page.querySelectorAll("[data-trip]").forEach((el) => el.addEventListener("click", () => openTripDetail(trips.find((r) => String(r.id) === el.dataset.trip))));
    chart("c1", t.by_status, "doughnut", !refresh);
    chart("c2", m.by_category, "bar", !refresh);
    chart("c3", Object.fromEntries(Object.entries(d.expenses.by_status).map(([k, x]) => [k, x.count])), "bar", !refresh);
    seenStatus = Object.fromEntries(trips.map((r) => [r.id, r.status]));
    if (!refresh) {
      countUp(page);
      setInterval(() => { if (!document.hidden && !document.querySelector(".offcanvas.show, .modal.show")) dashboardPage(true); }, 30000);
    }
  }

  // ---------------------------------------------------------------- reports / system / activity
  function reportTable(rep) {
    const rows = rep.rows || [];
    const totals = rep.totals ? `<div class="row g-2 mb-3">${Object.entries(rep.totals).filter(([, v]) => typeof v !== "object").map(([k, v]) => `<div class="col-6 col-md-3"><div class="card"><div class="card-body py-2"><div class="small text-muted">${esc(title(k))}</div><div class="fw-bold">${esc(v ?? "—")}</div></div></div></div>`).join("")}</div>` : "";
    if (!rows.length) return totals + '<p class="text-muted">No data for this period.</p>';
    const cols = Object.keys(rows[0]).filter((k) => typeof rows[0][k] !== "object");
    return totals + `<div class="table-wrap" tabindex="0" role="region" aria-label="Table, scrolls sideways"><table class="table table-sm table-striped"><thead><tr>${cols.map((c) => `<th>${esc(title(c))}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${cols.map((c) => `<td>${esc(r[c] ?? "—")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }
  async function reportsPage() {
    const localDay = (ms) => new Date(ms - new Date(ms).getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
    const today = localDay(Date.now()), from = localDay(Date.now() - 29 * 864e5);
    page.innerHTML = `<div class="card mb-3"><div class="card-body"><form class="row g-2 align-items-end" id="rf">
      <div class="col-md-3"><label class="form-label small" for="r_report">Report</label><select class="form-select form-select-sm" id="r_report" name="report">${cfg.reports.map((r) => `<option value="${esc(r.url)}">${esc(r.label)}</option>`).join("")}</select></div>
      <div class="col-md-2"><label class="form-label small" for="r_date_from">From</label><input class="form-control form-control-sm" type="date" id="r_date_from" name="date_from" value="${from}"></div>
      <div class="col-md-2"><label class="form-label small" for="r_date_to">To</label><input class="form-control form-control-sm" type="date" id="r_date_to" name="date_to" value="${today}"></div>
      <div class="col-md-5 d-flex gap-2"><button class="btn btn-sm btn-primary" type="submit">Run report</button><a class="btn btn-sm btn-outline-secondary" id="csv" href="#" role="button"><i class="bi bi-download"></i> CSV</a></div></form></div></div><div id="rout"></div>`;
    const f = document.getElementById("rf");
    const url = () => `${f.elements.report.value}?${qs({ date_from: f.elements.date_from.value, date_to: f.elements.date_to.value })}`;
    async function run() {
      const out = document.getElementById("rout"); out.textContent = "Loading…";
      try { out.innerHTML = reportTable(await api(url())); } catch (e) { out.innerHTML = `<div class="alert alert-danger">${esc(e.message)}</div>`; }
    }
    f.addEventListener("submit", (ev) => { ev.preventDefault(); run(); });
    document.getElementById("csv").addEventListener("click", async (ev) => {
      ev.preventDefault();
      try {
        const res = await fetch(url() + "&export=csv", { credentials: "same-origin" });
        if (res.status === 401) { location.href = "/login/?next=" + encodeURIComponent(location.pathname); return; }
        if (!res.ok) throw new Error(`Download failed (${res.status}).`);
        const name = (/filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "") || [])[1] || "report.csv";
        const a = document.createElement("a"); a.href = URL.createObjectURL(await res.blob()); a.download = name;
        document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      } catch (e) { toast(e.message, "danger"); }
    });
    run();
  }
  async function systemPage() {
    const [d, health, dels] = await Promise.all([api(`${API}reports/dashboard/`), api(`${API}health/`).catch(() => null), api(`${API}notification-deliveries/?status=FAILED&page_size=10`).catch(() => null)]);
    const s = d.system || {};
    page.innerHTML = `<div class="row g-3 mb-3">${stat("API health", health ? (health.status || "ok") : "unknown", health ? "good" : "bad")}${stat("Failed notification deliveries", s.failed_notification_deliveries ?? 0, s.failed_notification_deliveries ? "bad" : "good", "/app/admin/deliveries/")}${stat("Pending deliveries", s.pending_notification_deliveries ?? 0, "", "/app/admin/deliveries/")}${stat("Unverified documents", d.compliance.documents_unverified, "warn", "/app/admin/documents/")}</div>
      <div class="row g-3"><div class="col-md-5"><div class="card h-100"><div class="card-header">Active users by role</div><ul class="list-group list-group-flush">${Object.entries(s.active_users_by_role || {}).map(([r, n]) => `<li class="list-group-item d-flex justify-content-between">${esc(title(r))}<span class="badge text-bg-primary">${esc(n)}</span></li>`).join("")}</ul></div></div>
      <div class="col-md-7"><div class="card h-100"><div class="card-header">Latest failed deliveries</div><ul class="list-group list-group-flush small">${((dels && dels.results) || []).map((x) => `<li class="list-group-item">${esc(x.title || x.channel)} — <span class="text-danger">${esc(x.error)}</span></li>`).join("") || '<li class="list-group-item text-muted">None.</li>'}</ul></div></div></div>`;
  }
  async function activityPage() {
    const [users, ups, notes] = await Promise.all([api(`${API}users/?ordering=-date_joined&page_size=10`), api(`${API}trip-updates/?page_size=10`), api(`${API}notification-deliveries/?page_size=10`).catch(() => null)]);
    const list = (rows, f) => `<ul class="list-group list-group-flush small">${rows.map((r) => `<li class="list-group-item">${f(r)}</li>`).join("") || '<li class="list-group-item text-muted">Nothing yet.</li>'}</ul>`;
    page.innerHTML = `<div class="alert alert-info py-2 small">Activity is assembled from the records the system already keeps (accounts, driver updates, notification deliveries; each trip's approval history is in the Trips detail panel). There is no separate system-wide audit log.</div>
      <div class="row g-3"><div class="col-lg-4"><div class="card h-100"><div class="card-header">Accounts (last login)</div>${list(users.results, (u) => `<strong>${esc(u.username)}</strong> ${badge(u.role)}<div class="text-muted">${u.last_login ? esc(fmtDateTime(u.last_login)) : "never signed in"}</div>`)}</div></div>
      <div class="col-lg-4"><div class="card h-100"><div class="card-header">Latest driver updates</div>${list(ups.results, (u) => `<strong>${esc(u.trip_no || "")}</strong> ${esc(title(u.update_type))} — ${esc(u.created_by_name || "")}<div class="text-muted">${esc(fmtDateTime(u.created_at))}</div>`)}</div></div>
      <div class="col-lg-4"><div class="card h-100"><div class="card-header">Latest notification deliveries</div>${list((notes && notes.results) || [], (n) => `${esc(n.title || n.channel)} ${badge(n.status)}<div class="text-muted">${esc(fmtDateTime(n.created_at))}</div>`)}</div></div></div>`;
  }


  // ---------------------------------------------------------------- live SOS alert (every page)
  // Polls unread SOS notifications and shows a red, impossible-to-miss banner with a beep until acknowledged/read.
  (function sosWatcher() {
    const SOS = ["SOS_CREATED", "SOS_REMINDER"];
    const host = document.createElement("div");
    host.id = "sosAlerts"; host.setAttribute("role", "alert"); host.setAttribute("aria-live", "assertive");
    host.style.cssText = "position:fixed;top:0;left:0;right:0;z-index:2000;display:flex;flex-direction:column;gap:2px";
    document.body.appendChild(host);
    const seen = new Set(); const baseTitle = document.title; let flash = null;
    const beep = () => { try { const c = new (window.AudioContext || window.webkitAudioContext)(); const o = c.createOscillator(); o.type = "square"; o.frequency.value = 880; o.connect(c.destination); o.start(); setTimeout(() => { o.stop(); c.close(); }, 700); } catch (e) { /* needs a first click in some browsers */ } };
    const sosUrl = `/app/${cfg_area()}/sos/`;
    function cfg_area() { try { return JSON.parse(document.getElementById("page-meta").textContent).area; } catch (e) { return "manager"; } }
    async function dismiss(id, el) { try { await api(`${API}notifications/${id}/read/`, { method: "POST" }); } catch (e) { /* ignore */ } el.remove(); if (!host.children.length) stopFlash(); }
    function stopFlash() { if (flash) { clearInterval(flash); flash = null; document.title = baseTitle; } }
    function startFlash() { if (flash) return; let on = false; flash = setInterval(() => { on = !on; document.title = on ? "🚨 SOS ALERT" : baseTitle; }, 900); }
    async function poll() {
      try {
        const lists = await Promise.all(SOS.map((e) => api(`${API}notifications/?is_read=false&event=${e}&page_size=10`)));
        const items = lists.flatMap((l) => (l && l.results) || []);
        const ids = new Set(items.map((n) => n.id));
        [...host.children].forEach((el) => { if (!ids.has(Number(el.dataset.id))) el.remove(); });
        let fresh = false;
        items.forEach((n) => {
          if (host.querySelector(`[data-id="${n.id}"]`)) return;
          const el = document.createElement("div");
          el.dataset.id = n.id; el.className = "bg-danger text-white px-3 py-2 d-flex align-items-center gap-3 shadow";
          el.innerHTML = `<i class="bi bi-exclamation-octagon-fill fs-4"></i><div class="flex-grow-1"><strong>${esc(n.title)}</strong><div class="small">${esc(n.body)}</div></div><a class="btn btn-sm btn-light" href="${sosUrl}">Open SOS</a><button class="btn btn-sm btn-outline-light" type="button">Dismiss</button>`;
          el.querySelector("button").addEventListener("click", () => dismiss(n.id, el));
          host.appendChild(el);
          if (!seen.has(n.id)) { seen.add(n.id); fresh = true; }
        });
        if (fresh) { beep(); startFlash(); try { if ("Notification" in window && Notification.permission === "granted") new Notification(items[0].title, { body: items[0].body }); } catch (e) { /* optional */ } }
        if (!host.children.length) stopFlash();
      } catch (e) { /* a failed poll must never break the page */ }
    }
    try { if ("Notification" in window && Notification.permission === "default") Notification.requestPermission(); } catch (e) { /* optional */ }
    poll(); setInterval(poll, 10000);
  })();

  // ---------------------------------------------------------------- boot
  document.getElementById("menuToggle").addEventListener("click", () => document.getElementById("sidebar").classList.toggle("open"));
  // Phones: tapping outside the open menu (or pressing Escape) closes it.
  const closeMenu = () => document.getElementById("sidebar").classList.remove("open");
  document.addEventListener("click", (ev) => { if (!ev.target.closest("#sidebar, #menuToggle")) closeMenu(); });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") closeMenu(); });
  const pages = { dashboard: dashboardPage, crud: listPage, reports: reportsPage, system: systemPage, activity: activityPage };
  // ---------------------------------------------------------------- my profile
  async function profilePage() {
    const me = await api(`${API}auth/me/`);
    const input = (name, label, type, value = "", extra = "") => `<div class="mb-3"><label class="form-label" for="p_${name}">${label}</label><input class="form-control" id="p_${name}" name="${name}" type="${type}" value="${esc(value)}" ${extra}></div>`;
    const card = (id, heading, fields, button) => `<div class="col-lg-6"><form class="card h-100" id="${id}"><div class="card-header">${heading}</div><div class="card-body">${fields}<div class="alert d-none" role="alert"></div><button class="btn btn-primary" type="submit">${button}</button></div></form></div>`;
    page.innerHTML = `<div class="row g-3">${card("detailsForm", "My details", input("username", "Username", "text", me.username, "required") + input("first_name", "First name", "text", me.first_name) + input("last_name", "Last name", "text", me.last_name) + input("email", "Email", "email", me.email, "required") + input("phone", "Phone", "tel", me.phone || ""), "Save details")}
      ${card("passwordForm", "Change password", input("old_password", "Current password", "password", "", 'required autocomplete="current-password"') + input("new_password", "New password", "password", "", 'required autocomplete="new-password"') + input("confirm_password", "Confirm new password", "password", "", 'required autocomplete="new-password"'), "Change password")}</div>`;
    const bind = (id, url, method, done) => document.getElementById(id).addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const form = ev.target, box = form.querySelector(".alert"), button = form.querySelector("[type=submit]");
      box.className = "alert d-none"; button.disabled = true;
      try {
        const res = await fetch(url, { method, credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() }, body: JSON.stringify(Object.fromEntries(new FormData(form))) });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          const err = data.error || data, details = err.details || {};
          throw new Error(Object.entries(details).map(([k, v]) => `${title(k)}: ${[].concat(v).join(" ")}`).join(" ") || err.message || `Could not save (${res.status}).`);
        }
        done(box);
      } catch (e) { box.textContent = e.message; box.className = "alert alert-danger"; }
      button.disabled = false;
    });
    bind("detailsForm", `${API}auth/me/`, "PATCH", (box) => { box.textContent = "Saved."; box.className = "alert alert-success"; });
    bind("passwordForm", `${API}auth/change-password/`, "POST", (box) => { box.textContent = "Password changed. Opening the login page…"; box.className = "alert alert-success"; setTimeout(() => { location.href = "/login/"; }, 1500); });
  }
  pages.profile = profilePage;

  (pages[cfg.kind] || listPage)().catch((e) => { page.innerHTML = `<div class="alert alert-danger">${esc(e.message)}</div>`; });
})();
