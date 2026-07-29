"use strict";

const state = {
  csrf: "",
  path: "",
  inventory: [],
  selected: null,
  graphCenter: null,
  graphData: null,
  onelakeEntries: new Map(),
  processDefinition: null,
  processRuns: [],
};

const $ = (selector) => document.querySelector(selector);
const byId = (id) => document.getElementById(id);
const node = (tag, className, text) => {
  const value = document.createElement(tag);
  if (className) value.className = className;
  if (text !== undefined) value.textContent = text;
  return value;
};
const notice = (target, message) => {
  target.textContent = message || "";
  target.classList.toggle("hidden", !message);
};

async function api(path, { method = "GET", body, timeout = 10000 } = {}) {
  if (method === "POST" && !state.csrf) await loadSession();
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  const headers = { Accept: "application/json" };
  if (method === "POST") {
    headers["Content-Type"] = "application/json";
    headers["X-Fabric-Inspector-CSRF"] = state.csrf;
  }
  try {
    const response = await fetch(path, {
      method,
      headers,
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    const payload = await response.json();
    if (!response.ok || payload.status !== "ok") {
      throw new Error(payload.error?.message || `Error HTTP ${response.status}`);
    }
    return payload.data;
  } catch (error) {
    if (error.name === "AbortError") throw new Error("La operación superó el tiempo máximo.");
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

async function loadSession() {
  state.csrf = (await api("/api/session")).csrf_token;
}

const formatDate = (value) => value ? new Intl.DateTimeFormat("es-CL", {
  dateStyle: "short", timeStyle: "short",
}).format(new Date(value)) : "DESCONOCIDO";
const formatNumber = (value) => value === null || value === undefined
  ? "DESCONOCIDO" : new Intl.NumberFormat("es-CL").format(value);
const ageDays = (value) => value ? (Date.now() - new Date(value).getTime()) / 86400000 : null;
const sourceLabel = (value) => ({ live: "EN VIVO", cache: "CACHÉ", unknown: "DESCONOCIDO" }[value] || "DESCONOCIDO");

async function loadProcessDefinition() {
  try {
    state.processDefinition = await api("/api/process/definition");
    byId("process-title").textContent = state.processDefinition.name;
    renderProcessGraph();
  } catch (error) {
    notice(byId("process-error"), error.message);
  }
}

async function loadProcessRuns() {
  notice(byId("process-error"), "");
  try {
    const data = await api("/api/process/runs", {
      method: "POST", body: { limit: 25 }, timeout: 180000,
    });
    state.processRuns = data.runs;
    const select = byId("process-run-select");
    select.replaceChildren(...data.runs.map((run) => {
      const option = node("option", "", `${formatDate(run.started_at)} · ${run.status}`);
      option.value = run.run_id;
      return option;
    }));
    renderProcessRun(data.runs[0] || null);
  } catch (error) {
    notice(byId("process-error"), error.message);
  }
}

function renderProcessRun(run) {
  byId("process-status").textContent = run?.status || "DESCONOCIDO";
  byId("process-progress").textContent = run ? `${run.steps_observed}/${run.steps_total}` : "—";
  byId("process-duration").textContent = !run || run.duration_seconds === null
    ? "—" : `${formatNumber(Math.round(run.duration_seconds))} s`;
  byId("process-mode").textContent = run?.mode || "—";
  if (!run) {
    byId("process-timeline").textContent = "No hay corridas disponibles.";
    return;
  }
  byId("process-timeline").replaceChildren(...run.steps.map((step) => {
    const item = node("div", `process-step ${step.status}`);
    item.append(
      node("strong", "", `${step.order}. ${step.stage_id}`),
      node("div", "", `${step.status} · ${step.duration_seconds === null ? "duración desconocida" : `${Math.round(step.duration_seconds)} s`}`),
      node("small", "", step.error_type ? `Tipo de error: ${step.error_type}` : step.reason),
    );
    return item;
  }));
}

function renderProcessGraph() {
  const svg = byId("process-graph");
  svg.replaceChildren();
  const definition = state.processDefinition;
  if (!definition) return;
  const namespace = "http://www.w3.org/2000/svg";
  const defs = document.createElementNS(namespace, "defs");
  const marker = document.createElementNS(namespace, "marker");
  marker.setAttribute("id", "process-arrow"); marker.setAttribute("markerWidth", "8");
  marker.setAttribute("markerHeight", "8"); marker.setAttribute("refX", "7");
  marker.setAttribute("refY", "3"); marker.setAttribute("orient", "auto");
  const arrow = document.createElementNS(namespace, "path");
  arrow.setAttribute("d", "M0,0 L0,6 L8,3 z"); arrow.setAttribute("fill", "#879b94");
  marker.append(arrow); defs.append(marker); svg.append(defs);
  const levels = new Map(definition.stages.map((stage) => [stage.id, 0]));
  for (let pass = 0; pass < definition.stages.length; pass += 1) {
    definition.dependencies.forEach((edge) => {
      levels.set(edge.target, Math.max(levels.get(edge.target), levels.get(edge.source) + 1));
    });
  }
  const columns = new Map();
  definition.stages.forEach((stage) => {
    const level = levels.get(stage.id);
    if (!columns.has(level)) columns.set(level, []);
    columns.get(level).push(stage);
  });
  const positions = new Map();
  columns.forEach((stages, level) => stages.forEach((stage, index) => {
    positions.set(stage.id, { x: 90 + level * 140, y: 50 + index * (520 / Math.max(stages.length, 1)) });
  }));
  definition.dependencies.forEach((edge) => {
    const from = positions.get(edge.source); const to = positions.get(edge.target);
    const line = document.createElementNS(namespace, "line");
    line.setAttribute("x1", from.x + 50); line.setAttribute("y1", from.y + 20);
    line.setAttribute("x2", to.x - 50); line.setAttribute("y2", to.y + 20);
    line.setAttribute("class", "process-edge"); svg.append(line);
  });
  definition.stages.forEach((stage) => {
    const position = positions.get(stage.id);
    const known = stage.outputs.some((output) => state.inventory.some((item) => output.endsWith(`${item.schema}.${item.name}`)));
    const rect = document.createElementNS(namespace, "rect");
    rect.setAttribute("x", position.x - 55); rect.setAttribute("y", position.y);
    rect.setAttribute("width", "110"); rect.setAttribute("height", "42");
    rect.setAttribute("rx", "7"); rect.setAttribute("class", `process-node${known ? " audit-known" : ""}`);
    const label = document.createElementNS(namespace, "text");
    label.setAttribute("x", position.x); label.setAttribute("y", position.y + 18);
    label.setAttribute("class", "process-label");
    const first = document.createElementNS(namespace, "tspan");
    first.setAttribute("x", position.x); first.textContent = stage.label.slice(0, 18);
    const second = document.createElementNS(namespace, "tspan");
    second.setAttribute("x", position.x); second.setAttribute("dy", "14");
    second.textContent = known ? "auditada" : "desconocida";
    label.append(first, second); svg.append(rect, label);
  });
}

async function loadDashboard() {
  notice(byId("page-error"), "");
  try {
    const data = await api("/api/dashboard");
    const health = data.health;
    byId("global-status").textContent = health.status === "healthy" ? "Saludable" : "Capacidad limitada";
    byId("global-status").className = `badge ${health.status}`;
    byId("system-value").textContent = health.status === "healthy" ? "Saludable" : "Degradado";
    byId("system-detail").textContent = health.status === "healthy" ? "Operativo" : "Operativo con límites";
    byId("onelake-value").textContent = data.onelake.status === "available" ? "Disponible" : "No disponible";
    byId("onelake-detail").textContent = data.onelake.reason || "Ruta local accesible";
    byId("connections-value").textContent = String(data.connections.connections.length);
    byId("environment-value").textContent = data.config.environment;
    byId("version-detail").textContent = `Versión ${health.version}`;
    byId("last-updated").textContent = formatDate(health.checked_at);
    notice(
      byId("source-link-warning"),
      data.config.sources_linked
        ? `Vinculación declarada: SQL ${data.config.sql_environment_label} ↔ OneLake ${data.config.onelake_environment_label}. No confirma igualdad ni linaje.`
        : "",
    );
  } catch (error) {
    notice(byId("page-error"), error.message);
  }
}

async function checkWarehouse() {
  notice(byId("sql-error"), "");
  try {
    const data = await api("/api/sql/health", { method: "POST", body: {}, timeout: 180000 });
    byId("warehouse-status").textContent = data.status === "available" ? "Disponible" : "No disponible";
    byId("warehouse-auth").textContent = data.authentication;
    byId("warehouse-latency").textContent = data.latency_ms === null ? "—" : `${data.latency_ms} ms`;
    byId("warehouse-checked").textContent = formatDate(data.checked_at);
    if (data.reason) notice(byId("sql-error"), data.reason);
  } catch (error) {
    byId("warehouse-status").textContent = "No disponible";
    notice(byId("sql-error"), error.message);
  }
}

async function loadCatalog(source = "live") {
  notice(byId("sql-error"), "");
  byId("catalog-summary").textContent = source === "live" ? "Consultando en vivo…" : "Cargando caché…";
  try {
    const data = await api("/api/sql/catalog", {
      method: "POST", body: { limit: 1000, source }, timeout: source === "live" ? 180000 : 15000,
    });
    state.inventory = data.objects;
    populateFilters();
    renderInventory();
    const observed = data.observed_at ? ` · observado ${formatDate(data.observed_at)}` : "";
    byId("catalog-summary").textContent = `${data.objects.length} objetos · ${sourceLabel(data.source_status)}${observed}${data.truncated ? " · TRUNCADO" : ""}`;
  } catch (error) {
    byId("catalog-summary").textContent = "No disponible";
    notice(byId("sql-error"), error.message);
  }
}

function populateFilters() {
  fillSelect("filter-schema", [...new Set(state.inventory.map((x) => x.schema))].sort());
  fillSelect("filter-subdomain", [...new Set(state.inventory.map((x) => x.subdomain).filter(Boolean))].sort());
}

function fillSelect(id, values) {
  const select = byId(id);
  const current = select.value;
  const first = select.options[0].cloneNode(true);
  select.replaceChildren(first, ...values.map((value) => node("option", "", value)));
  select.value = current;
}

function filteredInventory() {
  const text = byId("filter-text").value.trim().toLowerCase();
  const schema = byId("filter-schema").value;
  const subdomain = byId("filter-subdomain").value;
  const kind = byId("filter-kind").value;
  const source = byId("filter-source").value;
  const signal = byId("filter-signal").value;
  const lineage = byId("filter-lineage").value;
  const rows = byId("filter-rows").value;
  const age = Number(byId("filter-age").value || 0);
  const freshness = byId("filter-freshness").value;
  const result = state.inventory.filter((item) => {
    const degree = item.upstream_count + item.downstream_count;
    const searchable = `${item.schema}.${item.name} ${item.subdomain || ""}`.toLowerCase();
    if (text && !searchable.includes(text)) return false;
    if (schema && item.schema !== schema) return false;
    if (subdomain && item.subdomain !== subdomain) return false;
    if (kind && item.kind !== kind) return false;
    if (source && item.source_status !== source) return false;
    if (signal && !item.hygiene_signals.includes(signal)) return false;
    if (lineage === "yes" && degree === 0) return false;
    if (lineage === "no" && degree > 0) return false;
    if (rows === "empty" && item.exact_row_count !== 0) return false;
    if (rows === "known" && item.exact_row_count === null) return false;
    if (rows === "unknown" && item.exact_row_count !== null) return false;
    if (age && (ageDays(item.catalog_modified_at) ?? -1) <= age) return false;
    if (freshness === "known" && !item.data_freshness_at) return false;
    if (freshness === "unknown" && item.data_freshness_at) return false;
    if (freshness === "90" && (ageDays(item.data_freshness_at) ?? -1) <= 90) return false;
    return true;
  });
  const sort = byId("sort-inventory").value;
  const direction = byId("sort-direction").value;
  const values = {
    name: (x) => `${x.schema}.${x.name}`,
    rows: (x) => x.exact_row_count,
    columns: (x) => x.column_count,
    modified: (x) => x.catalog_modified_at ? Date.parse(x.catalog_modified_at) : null,
    freshness: (x) => x.data_freshness_at ? Date.parse(x.data_freshness_at) : null,
    lineage: (x) => x.upstream_count + x.downstream_count,
  };
  const identity = (x) => `${x.schema}.${x.name}`;
  return result.sort((a, b) => {
    const av = values[sort](a); const bv = values[sort](b);
    const aMissing = av === null || av === undefined || (typeof av === "number" && Number.isNaN(av));
    const bMissing = bv === null || bv === undefined || (typeof bv === "number" && Number.isNaN(bv));
    if (aMissing !== bMissing) return aMissing ? 1 : -1;
    if (!aMissing) {
      const compared = typeof av === "number"
        ? av - bv
        : String(av).localeCompare(String(bv), "es", { numeric: true, sensitivity: "base" });
      if (compared) return direction === "desc" ? -compared : compared;
    }
    return identity(a).localeCompare(identity(b), "es", { numeric: true, sensitivity: "base" });
  });
}

function renderInventory() {
  const items = filteredInventory();
  byId("catalog-list").replaceChildren(...items.map((item) => {
    const row = node("tr", "inventory-row");
    row.dataset.schema = item.schema; row.dataset.name = item.name;
    const source = node("span", `badge ${item.source_status}`, sourceLabel(item.source_status));
    const signals = node("div", "signal-list");
    item.hygiene_signals.forEach((value) => signals.append(node("span", "signal", value)));
    const cells = [
      source, item.schema, item.name, item.subdomain || "—", formatNumber(item.exact_row_count),
      formatNumber(item.column_count), formatDate(item.catalog_modified_at), formatDate(item.data_freshness_at),
      `${item.upstream_count}/${item.downstream_count}`, signals,
    ];
    cells.forEach((value) => {
      const cell = node("td"); typeof value === "string" ? cell.textContent = value : cell.append(value); row.append(cell);
    });
    return row;
  }));
  if (!items.length) {
    const row = node("tr"); const cell = node("td", "empty-state", "No hay objetos con estos filtros."); cell.colSpan = 10; row.append(cell); byId("catalog-list").append(row);
  }
}

async function selectObject(schema, name) {
  state.selected = state.inventory.find((x) => x.schema === schema && x.name === name) || null;
  byId("sql-detail-title").textContent = `${schema}.${name}`;
  byId("sql-detail").replaceChildren(node("div", "loading", "Cargando columnas…"));
  try {
    const data = await api("/api/sql/describe", { method: "POST", body: { schema, name }, timeout: 180000 });
    renderObjectDetail(data);
  } catch (error) {
    byId("sql-detail").replaceChildren(node("div", "notice error", error.message));
  }
}

function renderObjectDetail(data) {
  const item = state.selected;
  const wrap = node("div", "object-detail");
  const meta = node("dl", "detail-grid");
  [
    ["Fuente", sourceLabel(item?.source_status)], ["Observado", formatDate(item?.observed_at)],
    ["Creado catálogo", formatDate(item?.catalog_created_at)], ["Modificado catálogo", formatDate(item?.catalog_modified_at)],
    ["Filas medidas", formatNumber(item?.exact_row_count)], ["Medición", formatDate(item?.metrics_measured_at)],
    ["Frescura datos", formatDate(item?.data_freshness_at)], ["Subdominio", `${item?.subdomain || "—"} (inferido)`],
  ].forEach(([key, value]) => { const row = node("div"); row.append(node("dt", "", key), node("dd", "", value)); meta.append(row); });
  const temporal = data.columns.filter((column) => ["date", "datetime", "datetime2", "datetimeoffset", "smalldatetime"].includes(column.data_type.toLowerCase()));
  const label = node("label", "field", "Columna temporal para frescura");
  const select = node("select"); select.id = "freshness-column"; select.append(node("option", "", "No medir frescura"));
  temporal.forEach((column) => { const option = node("option", "", `${column.name} · ${column.data_type}`); option.value = column.name; select.append(option); });
  label.append(select);
  const actions = node("div", "actions");
  const audit = node("button", "button primary", "Auditar tabla"); audit.id = "audit-table"; audit.disabled = data.object.kind !== "table";
  const sample = node("button", "button secondary", "Muestra 100"); sample.id = "sample-table";
  const lineage = node("button", "button secondary", "Ver linaje"); lineage.id = "view-lineage";
  actions.append(audit, sample, lineage);
  const columns = node("div", "column-list");
  data.columns.forEach((column) => columns.append(node("div", "", `${column.name} · ${column.data_type}${column.nullable ? " · nullable" : ""}${column.sensitive ? " · sensible" : ""}`)));
  wrap.append(meta, label, actions, node("h4", "", `Columnas (${data.columns.length})`), columns);
  byId("sql-detail").replaceChildren(wrap);
}

async function auditSelected() {
  if (!state.selected) return;
  const button = byId("audit-table"); button.disabled = true; button.textContent = "Midiendo…";
  try {
    const freshness = byId("freshness-column").value || null;
    const data = await api("/api/sql/audit-table", {
      method: "POST",
      body: { schema: state.selected.schema, name: state.selected.name, freshness_column: freshness },
      timeout: 180000,
    });
    Object.assign(state.selected, {
      exact_row_count: data.exact_row_count,
      freshness_column: data.freshness_column,
      data_freshness_at: data.data_freshness_at,
      metrics_measured_at: data.measured_at,
      hygiene_signals: data.hygiene_signals,
      source_status: "live",
    });
    renderInventory();
    await selectObject(state.selected.schema, state.selected.name);
  } catch (error) {
    notice(byId("sql-error"), error.message);
  } finally {
    if (button.isConnected) { button.disabled = false; button.textContent = "Auditar tabla"; }
  }
}

async function sampleSelected() {
  if (!state.selected) return;
  try {
    const data = await api("/api/sql/sample", {
      method: "POST", body: { schema: state.selected.schema, name: state.selected.name, max_rows: 100 }, timeout: 180000,
    });
    renderSqlResult(data);
  } catch (error) { notice(byId("sql-query-error"), error.message); }
}

async function submitSql(preview) {
  notice(byId("sql-query-error"), "");
  try {
    const data = await api(preview ? "/api/sql/validate" : "/api/sql/query", {
      method: "POST", body: { query: byId("sql-editor").value, max_rows: 1000, preview }, timeout: 180000,
    });
    if (preview) {
      byId("sql-validation").textContent = `Permitida · ${data.statement_type} · máximo ${data.max_rows} filas`;
      byId("sql-validation").classList.remove("hidden");
    } else renderSqlResult(data);
  } catch (error) { notice(byId("sql-query-error"), error.message); }
}

function renderSqlResult(data) {
  byId("sql-query-summary").textContent = `${data.row_count} filas · ${data.elapsed_ms} ms${data.truncated ? " · truncado" : ""}`;
  const table = node("table", "sql-table");
  const head = node("tr"); data.columns.forEach((name) => head.append(node("th", "", name)));
  const thead = node("thead"); thead.append(head); const body = node("tbody");
  data.rows.forEach((values) => { const row = node("tr"); values.forEach((value) => row.append(node("td", "", value === null ? "NULL" : String(value)))); body.append(row); });
  table.append(thead, body); byId("sql-results").replaceChildren(table);
}

async function graphSearch() {
  const search = byId("graph-search").value.trim();
  if (!search) return;
  try {
    const items = await api("/api/graph/search", { method: "POST", body: { search, limit: 25 } });
    byId("graph-search-results").replaceChildren(...items.map((item) => {
      const button = node("button", "graph-result", `${item.node_type} · ${item.qualified_name || item.name} · ${item.origin}`);
      button.dataset.nodeId = item.id; return button;
    }));
  } catch (error) { notice(byId("graph-error"), error.message); }
}

async function showLineage(nodeId) {
  state.graphCenter = nodeId;
  showView("lineage-view");
  try {
    const data = await api("/api/graph/neighborhood", {
      method: "POST", body: { node_id: nodeId, depth: Number(byId("graph-depth").value), limit: 100 },
    });
    state.graphData = data; renderGraph(data);
  } catch (error) { notice(byId("graph-error"), error.message); }
}

function renderGraph(data) {
  const svg = byId("lineage-graph"); svg.replaceChildren();
  const center = data.nodes.find((x) => x.id === data.center_id);
  const incoming = data.edges.filter((x) => x.target_id === data.center_id).map((x) => x.source_id);
  const outgoing = data.edges.filter((x) => x.source_id === data.center_id).map((x) => x.target_id);
  const positions = new Map();
  positions.set(data.center_id, [500, 260]);
  incoming.forEach((id, i) => positions.set(id, [160, 70 + i * Math.min(80, 380 / Math.max(1, incoming.length - 1))]));
  outgoing.forEach((id, i) => positions.set(id, [840, 70 + i * Math.min(80, 380 / Math.max(1, outgoing.length - 1))]));
  data.nodes.filter((x) => !positions.has(x.id)).forEach((item, i) => positions.set(item.id, [500, 60 + (i % 6) * 75]));
  data.edges.forEach((edge) => {
    const a = positions.get(edge.source_id); const b = positions.get(edge.target_id); if (!a || !b) return;
    const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
    ["x1", "y1", "x2", "y2"].forEach((key, i) => line.setAttribute(key, [a[0], a[1], b[0], b[1]][i]));
    line.setAttribute("class", `edge ${edge.origin}`); svg.append(line);
  });
  data.nodes.forEach((item) => {
    const [x, y] = positions.get(item.id);
    const group = document.createElementNS("http://www.w3.org/2000/svg", "g"); group.setAttribute("class", `graph-node ${item.origin}`);
    const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect"); rect.setAttribute("x", x - 110); rect.setAttribute("y", y - 25); rect.setAttribute("width", 220); rect.setAttribute("height", 50); rect.setAttribute("rx", 10);
    const text = document.createElementNS("http://www.w3.org/2000/svg", "text"); text.setAttribute("x", x); text.setAttribute("y", y + 4); text.textContent = (item.qualified_name || item.name).slice(0, 30);
    group.append(rect, text); svg.append(group);
  });
  const relations = data.edges.map((edge) => node("div", `relation ${edge.origin}`, `${edge.relation_type} · ${edge.origin} · ${edge.confidence}`));
  byId("graph-list").replaceChildren(node("strong", "", center?.qualified_name || center?.name || data.center_id), ...relations);
}

async function scanFabric() {
  notice(byId("graph-error"), "");
  try {
    const data = await api("/api/fabric/scan", { method: "POST", body: { max_items: 1000, include_relations: true }, timeout: 300000 });
    notice(byId("graph-error"), `Escaneo completado: ${data.node_count} nodos y ${data.edge_count} relaciones.`);
  } catch (error) { notice(byId("graph-error"), error.message); }
}

function showView(id) {
  document.querySelectorAll(".view").forEach((view) => view.classList.toggle("hidden", view.id !== id));
  document.querySelectorAll(".tab").forEach((tab) => tab.classList.toggle("active", tab.dataset.view === id));
}

function breadcrumbs() {
  const parts = state.path ? state.path.split(/[\\/]/) : [];
  const root = node("button", "crumb", "OneLake");
  root.dataset.path = "";
  const nodes = [root];
  let current = "";
  parts.forEach((part) => { current = current ? `${current}/${part}` : part; const button = node("button", "crumb", part); button.dataset.path = current; nodes.push(node("span", "", "›"), button); });
  byId("breadcrumbs").replaceChildren(...nodes);
}

async function loadFolder(path = state.path) {
  const query = new URLSearchParams({ path, limit: "50" });
  if (byId("extension-filter").value) query.set("extensions", byId("extension-filter").value);
  if (byId("availability-filter").value) query.set("availability", byId("availability-filter").value);
  notice(byId("explorer-error"), "");
  byId("explorer-loading").classList.remove("hidden");
  try {
    const data = await api(`/api/onelake/list?${query}`);
    state.path = path; breadcrumbs();
    state.onelakeEntries = new Map(data.entries.map((entry) => [entry.path, entry]));
    const entries = data.entries.map((entry) => {
      const button = node("button", "entry-row", `${entry.kind === "directory" ? "DIR" : entry.extension || "FILE"} · ${entry.path.split(/[\\/]/).at(-1)} · ${entry.availability} · ${formatDate(entry.modified_at)}`);
      button.dataset.path = entry.path;
      button.dataset.kind = entry.kind;
      button.dataset.availability = entry.availability;
      return button;
    });
    byId("entry-list").replaceChildren(...(entries.length
      ? entries
      : [node("div", "empty-state", byId("availability-filter").value === "local"
        ? "No hay elementos locales en esta carpeta. Cambia el filtro para consultar metadata de placeholders."
        : "No hay entradas para estos filtros.")]));
    byId("entry-summary").textContent = `${data.entries.length} entradas${data.truncated ? " · truncado" : ""}`;
  } catch (error) {
    notice(byId("explorer-error"), error.message);
  } finally {
    byId("explorer-loading").classList.add("hidden");
  }
}

async function showInfo(path) {
  try {
    const entry = (await api(`/api/onelake/info?path=${encodeURIComponent(path)}`)).entry;
    renderOneLakeEntry(entry);
  } catch (error) { notice(byId("explorer-error"), error.message); }
}

function renderOneLakeEntry(entry) {
  const list = node("dl", "detail-grid");
  [["Ruta relativa", entry.path], ["Tipo", entry.kind], ["Disponibilidad", entry.availability], ["Tamaño", formatNumber(entry.size_bytes)], ["Modificado", formatDate(entry.modified_at)]].forEach(([key, value]) => { const row = node("div"); row.append(node("dt", "", key), node("dd", "", value)); list.append(row); });
  const actions = node("div", "actions");
  if (entry.availability === "local" && entry.kind === "file" && entry.extension === ".parquet") {
    const inspect = node("button", "button primary", "Inspeccionar Parquet");
    inspect.dataset.inspectParquet = entry.path; actions.append(inspect);
  }
  if (entry.availability === "local" && entry.kind === "directory") {
    const inspect = node("button", "button secondary", "Inspeccionar Delta");
    inspect.dataset.inspectDelta = entry.path; actions.append(inspect);
  }
  const availabilityNote = entry.availability === "placeholder"
    ? node("p", "notice warning", "Solo metadata: el contenido no está disponible localmente y no se hidratará.")
    : null;
  byId("detail-content").replaceChildren(
    list,
    ...(availabilityNote ? [availabilityNote] : []),
    actions,
  );
}

async function inspectOneLakeFormat(path, format) {
  notice(byId("explorer-error"), "");
  byId("detail-content").replaceChildren(node("div", "loading", "Inspeccionando metadata local…"));
  try {
    const data = await api(`/api/onelake/inspect-${format}`, {
      method: "POST", body: { path }, timeout: 60000,
    });
    const values = format === "parquet"
      ? [
        ["Formato", "Parquet"], ["Ruta relativa", data.path], ["Filas declaradas", formatNumber(data.row_count)],
        ["Columnas", formatNumber(data.column_count)], ["Row groups", formatNumber(data.row_group_count)],
        ["Footer", `${formatNumber(data.metadata_bytes)} bytes`], ["Versión", data.format_version || "DESCONOCIDO"],
        ["Productor", data.created_by || "DESCONOCIDO"], ["Inspeccionado", formatDate(data.inspected_at)],
      ]
      : [
        ["Formato", "Delta"], ["Ruta relativa", data.path], ["Versión", formatNumber(data.version)],
        ["Archivos activos", formatNumber(data.active_file_count)], ["Creado", formatDate(data.created_at)],
        ["Particiones", data.partition_columns.join(", ") || "Ninguna"],
        ["Protocolo", `reader ${data.min_reader_version} · writer ${data.min_writer_version}`],
        ["Configuración", data.configuration_keys.join(", ") || "Ninguna"],
        ["Inspeccionado", formatDate(data.inspected_at)],
      ];
    const list = node("dl", "detail-grid");
    values.forEach(([key, value]) => {
      const row = node("div"); row.append(node("dt", "", key), node("dd", "", value)); list.append(row);
    });
    const schema = node("div", "column-list");
    data.schema.forEach((field) => schema.append(
      node("div", "", `${field.name} · ${field.data_type}${field.nullable ? " · nullable" : ""}`),
    ));
    byId("detail-content").replaceChildren(list, node("h4", "", `Esquema (${data.schema.length})`), schema);
  } catch (error) {
    notice(byId("explorer-error"), error.message);
    await showInfo(path);
  }
}

byId("refresh-all").addEventListener("click", loadDashboard);
byId("refresh-process").addEventListener("click", loadProcessRuns);
byId("process-run-select").addEventListener("change", (event) => {
  renderProcessRun(state.processRuns.find((run) => run.run_id === event.target.value) || null);
});
byId("check-warehouse").addEventListener("click", checkWarehouse);
byId("load-catalog").addEventListener("click", () => loadCatalog("live"));
byId("validate-sql").addEventListener("click", () => submitSql(true));
byId("execute-sql").addEventListener("click", () => submitSql(false));
byId("scan-fabric").addEventListener("click", scanFabric);
byId("graph-search-button").addEventListener("click", graphSearch);
byId("export-graph").addEventListener("click", async () => {
  if (!state.graphCenter) return;
  const data = await api("/api/graph/export", { method: "POST", body: { node_id: state.graphCenter, depth: Number(byId("graph-depth").value), limit: 100, format: "json" } });
  const blob = new Blob([data.content], { type: "application/json" }); const link = node("a"); link.href = URL.createObjectURL(blob); link.download = "fabric-lineage.json"; link.click(); URL.revokeObjectURL(link.href);
});
document.querySelectorAll(".tab").forEach((tab) => tab.addEventListener("click", () => showView(tab.dataset.view)));
document.querySelectorAll(".filters input, .filters select").forEach((control) => control.addEventListener("input", renderInventory));
byId("catalog-list").addEventListener("click", (event) => { const row = event.target.closest("tr[data-schema]"); if (row) selectObject(row.dataset.schema, row.dataset.name); });
byId("sql-detail").addEventListener("click", (event) => {
  if (event.target.id === "audit-table") auditSelected();
  if (event.target.id === "sample-table") sampleSelected();
  if (event.target.id === "view-lineage" && state.selected) showLineage(`sql:${state.selected.kind}:${state.selected.schema}.${state.selected.name}`);
});
byId("graph-search-results").addEventListener("click", (event) => { const button = event.target.closest("[data-node-id]"); if (button) showLineage(button.dataset.nodeId); });
byId("refresh-folder").addEventListener("click", () => loadFolder());
byId("extension-filter").addEventListener("change", () => loadFolder());
byId("availability-filter").addEventListener("change", () => loadFolder());
byId("breadcrumbs").addEventListener("click", (event) => { const button = event.target.closest("[data-path]"); if (button) loadFolder(button.dataset.path); });
byId("entry-list").addEventListener("click", (event) => {
  const button = event.target.closest("[data-path]"); if (!button) return;
  notice(byId("explorer-error"), "");
  const entry = state.onelakeEntries.get(button.dataset.path);
  if (entry && entry.availability !== "local") renderOneLakeEntry(entry);
  else showInfo(button.dataset.path);
  if (button.dataset.kind === "directory" && button.dataset.availability === "local") {
    loadFolder(button.dataset.path);
  }
});
byId("detail-content").addEventListener("click", (event) => {
  const parquet = event.target.closest("[data-inspect-parquet]");
  const delta = event.target.closest("[data-inspect-delta]");
  if (parquet) inspectOneLakeFormat(parquet.dataset.inspectParquet, "parquet");
  if (delta) inspectOneLakeFormat(delta.dataset.inspectDelta, "delta");
});

loadSession().then(() => loadCatalog("cache")).catch((error) => notice(byId("sql-error"), error.message));
loadProcessDefinition();
loadDashboard();
breadcrumbs();
loadFolder();
setInterval(() => { if (document.visibilityState === "visible") loadDashboard(); }, 30000);
