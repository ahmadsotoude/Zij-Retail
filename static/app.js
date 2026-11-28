"use strict";

/* ------------------------------------------------------------------ */
/*  Zij Retail dashboard — Persian RTL front-end                        */
/* ------------------------------------------------------------------ */

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

const FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹";
const STATUS_META = {
  GREEN: { label: "سودآور", className: "status-green", color: "#1e7a47" },
  YELLOW: { label: "اثر کم / ریسک جانشینی", className: "status-yellow", color: "#b7791f" },
  RED: { label: "هدررفت حاشیه سود", className: "status-red", color: "#b3382c" },
};
const QUALITY_META = {
  Actual: { label: "واقعی", className: "actual" },
  Estimated: { label: "برآوردی", className: "estimated" },
  "Insufficient Data": { label: "داده ناکافی", className: "estimated" },
};
const PAGE_TITLES = {
  overview: "نمای کلی",
  leaks: "شناسایی نشت سود",
  simulator: "شبیه‌ساز پروموشن",
  reports: "گزارش مدیریتی",
  data: "مدیریت داده",
  settings: "تنظیمات و روش‌شناسی",
};
const METHOD_TITLES = {
  revenue: "درآمد",
  gross_profit: "سود ناخالص",
  discount_cost: "هزینه تخفیف",
  installment_pmt: "محاسبه قسط بازار ایران",
  installment_pv: "ارزش حال فروش قسطی",
  installment_cannibalization: "مهاجرت نقدی به قسطی",
  baseline: "فروش مبنا و فروش افزایشی",
  cannibalization: "جانشینی (Cannibalization)",
  net_profit_impact: "اثر سود خالص",
  inflation: "تعدیل تورم",
  elasticity: "کشش قیمتی",
  simulator: "شبیه‌ساز پروموشن و قسطی",
  inflation_adjusted_profit: "سود تعدیل‌شده با تورم",
  status: "قواعد وضعیت طرح",
  traceability: "ردیابی تحلیل",
  causality: "محدودیت علیت",
  currency: "واحد پول",
};

const INSTALLMENT_PRESETS = {
  bnpl4: { months: 4, down: 0, rate: 0, fee: 3.5, defaultRate: 0, method: "reducing" },
  store6: { months: 6, down: 30, rate: 2.5, fee: 0, defaultRate: 1.0, method: "reducing" },
  store12: { months: 12, down: 20, rate: 2.8, fee: 0, defaultRate: 1.5, method: "reducing" },
  cheque4: { months: 4, down: 25, rate: 0, fee: 0, defaultRate: 2.0, method: "reducing" },
};

const state = {
  meta: null,
  page: "overview",
  basis: localStorage.getItem("reason.basis") || "nominal",
  baseMonth: localStorage.getItem("reason.baseMonth") || "",
  from: localStorage.getItem("reason.from") || "",
  to: localStorage.getItem("reason.to") || "",
  company: localStorage.getItem("reason.company") || "گروه گلرنگ",
  user: localStorage.getItem("reason.user") || "کاربر تحلیلگر",
  leaksRows: [],
  leaksSort: { key: "net_profit_impact", dir: 1 },
  detail: null,
  simDefaults: null,
  simResult: null,
  simMode: "discount",
  simBusy: false,
  inflationRows: [],
  uploadToken: null,
  uploadFile: null,
  charts: {},
};

/* ------------------------------------------------------------------ */
/*  Formatting                                                          */
/* ------------------------------------------------------------------ */

function faDigits(value) {
  return String(value).replace(/[0-9]/g, (d) => FA_DIGITS[Number(d)]).replace(/\./g, "٫");
}

function nfa(value, digits = 0) {
  const num = Number(value);
  if (value === null || value === undefined || Number.isNaN(num)) return "—";
  const abs = Math.abs(num);
  let text;
  try {
    text = abs.toLocaleString("fa-IR", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
  } catch (err) {
    text = faDigits(abs.toFixed(digits));
  }
  return (num < 0 ? "−" : "") + text;
}

function fmtRial(value, options = {}) {
  const num = Number(value);
  if (value === null || value === undefined || Number.isNaN(num)) return "—";
  const abs = Math.abs(num);
  const compact = options.compact !== false;
  let text;
  if (compact && abs >= 1e9) {
    const digits = abs >= 1e11 ? 0 : abs >= 1e10 ? 1 : 2;
    text = `${nfa(abs / 1e9, digits)} میلیارد ریال`;
  } else if (compact && abs >= 1e6) {
    const digits = abs >= 1e9 ? 0 : abs >= 1e8 ? 1 : 2;
    text = `${nfa(abs / 1e6, digits)} میلیون ریال`;
  } else if (compact && abs >= 1e4) {
    text = `${nfa(abs / 1e3, 0)} هزار ریال`;
  } else {
    text = `${nfa(abs, 0)} ریال`;
  }
  return (num < 0 ? "−" : "") + text;
}

function fmtPct(value, digits = 1) {
  return `${nfa(value, digits)}٪`;
}

function fmtPctFraction(value, digits = 1) {
  return fmtPct(Number(value || 0) * 100, digits);
}

function fmtAxis(value) {
  const num = Number(value) || 0;
  if (num === 0) return "۰";
  const abs = Math.abs(num);
  let text;
  if (abs >= 1e9) text = `${nfa(abs / 1e9, 1)} میلیارد`;
  else if (abs >= 1e6) text = `${nfa(abs / 1e6, 0)} میلیون`;
  else text = nfa(abs, 0);
  return num < 0 ? `(${text})` : text;
}

function fmtUnits(value) {
  return `${nfa(Math.round(Number(value) || 0), 0)} واحد`;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function statusBadge(status) {
  const meta = STATUS_META[status] || { label: status || "—", className: "" };
  return `<span class="badge ${meta.className}">${meta.label}</span>`;
}

function fmtPlanBadge(row) {
  if (row && row.event_type === "installment") {
    const months = nfa(row.installment_months || 0);
    return `<span class="badge mode-inst">قسطی ${months} ماهه</span>`;
  }
  return `<span class="badge mode-cash">${fmtPct(row ? row.discount_pct : 0)} تخفیف</span>`;
}

function qualityTag(quality) {
  const meta = QUALITY_META[quality] || { label: quality || "—", className: "estimated" };
  return `<span class="tag ${meta.className}">${meta.label}</span>`;
}

function tagByBasis() {
  return state.basis === "real"
    ? `<span class="tag actual">تعدیل‌شده با تورم</span>`
    : `<span class="tag estimated">اسمی</span>`;
}

function toast(message, type = "info") {
  const el = $("#toast");
  el.textContent = message;
  el.className = `toast${type === "error" ? " error" : ""}`;
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => el.classList.add("is-hidden"), 4200);
}

function showAlert(message, type = "warn") {
  const el = $("#global-alert");
  if (!message) {
    el.classList.add("is-hidden");
    return;
  }
  el.textContent = message;
  el.className = `global-alert${type === "error" ? " error" : ""}`;
}

function handleError(error) {
  console.error(error);
  const message = error && error.message ? error.message : "خطای نامشخص در پردازش درخواست";
  showAlert(message, "error");
  toast(message, "error");
}

/* ------------------------------------------------------------------ */
/*  API helpers                                                         */
/* ------------------------------------------------------------------ */

function qs(params = {}) {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== null && value !== undefined && value !== "") search.set(key, value);
  });
  const text = search.toString();
  return text ? `?${text}` : "";
}

function globalParams(extra = {}) {
  return {
    price_basis: state.basis,
    base_month: state.basis === "real" ? state.baseMonth || undefined : undefined,
    date_from: state.from || undefined,
    date_to: state.to || undefined,
    ...extra,
  };
}

async function api(path, options = {}) {
  const config = { ...options };
  if (config.json !== undefined) {
    config.body = JSON.stringify(config.json);
    config.headers = { ...(config.headers || {}), "Content-Type": "application/json" };
    delete config.json;
  }
  const response = await fetch(path, config);
  if (!response.ok) {
    let message = `خطای ${response.status}`;
    try {
      const payload = await response.json();
      if (typeof payload.detail === "string") message = payload.detail;
      else if (payload.detail) message = JSON.stringify(payload.detail);
    } catch (err) {
      /* keep generic message */
    }
    throw new Error(message);
  }
  const type = response.headers.get("content-type") || "";
  return type.includes("application/json") ? response.json() : response;
}

async function downloadResponse(url, options, filename) {
  const response = await fetch(url, options);
  if (!response.ok) {
    let message = `خطای ${response.status}`;
    try {
      const payload = await response.json();
      if (typeof payload.detail === "string") message = payload.detail;
    } catch (err) { /* ignore */ }
    throw new Error(message);
  }
  const blob = await response.blob();
  const anchor = document.createElement("a");
  anchor.href = URL.createObjectURL(blob);
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(anchor.href), 4000);
}

/* ------------------------------------------------------------------ */
/*  Icons                                                               */
/* ------------------------------------------------------------------ */

const ICONS = {
  coins: '<svg viewBox="0 0 24 24"><path d="M12 2c4.4 0 8 1.6 8 3.5S16.4 9 12 9 4 7.4 4 5.5 7.6 2 12 2Zm8 6.1v3.4c0 1.9-3.6 3.5-8 3.5s-8-1.6-8-3.5V8.1c1.7 1.3 4.7 1.9 8 1.9s6.3-.6 8-1.9Zm0 5.5v3.4c0 1.9-3.6 3.5-8 3.5s-8-1.6-8-3.5v-3.4c1.7 1.3 4.7 1.9 8 1.9s6.3-.6 8-1.9Z"/></svg>',
  leak: '<svg viewBox="0 0 24 24"><path d="M12 2 1 21h22L12 2Zm0 6 6.5 11h-13L12 8Zm-1 3v4h2v-4h-2Zm0 5v2h2v-2h-2Z"/></svg>',
  shuffle: '<svg viewBox="0 0 24 24"><path d="M17 3h4v4h-2V6.4l-4.3 4.3-1.4-1.4L17.6 5H17V3ZM3 6h4.2l3.3 3.3-1.4 1.4L6.4 8H3V6Zm14 11.6L13.6 14l1.4-1.4L19 16.6V19h-4v-2h2ZM3 16h3.4l3.3-3.3 1.4 1.4L7.2 18H3v-2Z"/></svg>',
  recovery: '<svg viewBox="0 0 24 24"><path d="M13 3a9 9 0 1 0 8.9 10.5h-2.1A7 7 0 1 1 13 5v3l4.5-4L13 0v3Zm-2 5v6l5 3 1-1.7-4-2.3V8h-2Z"/></svg>',
  chart: '<svg viewBox="0 0 24 24"><path d="M4 19h16v2H4v-2ZM5 9h2v8H5V9Zm4-5h2v13H9V4Zm4 8h2v5h-2v-5Zm4-6h2v11h-2V6Z"/></svg>',
  target: '<svg viewBox="0 0 24 24"><path d="M12 2a10 10 0 1 0 10 10h-2a8 8 0 1 1-8-8V2Zm0 5a5 5 0 1 0 5 5h-2a3 3 0 1 1-3-3V7Zm0 3a2 2 0 1 0 2 2h-2V10Z"/></svg>',
  box: '<svg viewBox="0 0 24 24"><path d="m12 2 9 5v10l-9 5-9-5V7l9-5Zm0 2.3L5.3 8 12 11.7 18.7 8 12 4.3ZM5 9.7v6.1l6 3.4v-6.1L5 9.7Zm8 9.5 6-3.4V9.7l-6 3.4v6.1Z"/></svg>',
  receipt: '<svg viewBox="0 0 24 24"><path d="M5 2h14v20l-2.3-1.6L14.4 22 12 20.4 9.6 22l-2.3-1.6L5 22V2Zm3 5v2h8V7H8Zm0 4v2h8v-2H8Zm0 4v2h5v-2H8Z"/></svg>',
  tag: '<svg viewBox="0 0 24 24"><path d="M20 10.6V4h-6.6L3 14.4 9.6 21 20 10.6ZM15.5 8.5a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3Z"/></svg>',
};

/* ------------------------------------------------------------------ */
/*  Charts setup                                                        */
/* ------------------------------------------------------------------ */

const promoShadePlugin = {
  id: "promoShade",
  beforeDatasetsDraw(chart, _args, options) {
    const indexes = options && options.indexes;
    if (!indexes || !indexes.length) return;
    const scale = chart.scales.x;
    if (!scale) return;
    const first = Math.min(...indexes);
    const last = Math.max(...indexes);
    const step = scale.width / Math.max(1, scale.max - scale.min + 1);
    const start = scale.getPixelForValue(first) - step / 2;
    const width = scale.getPixelForValue(last) - scale.getPixelForValue(first) + step;
    const area = chart.chartArea;
    const ctx = chart.ctx;
    ctx.save();
    ctx.fillStyle = "rgba(183,121,31,.10)";
    ctx.fillRect(start, area.top, width, area.height);
    ctx.restore();
  },
};

const recMarkerPlugin = {
  id: "recMarker",
  afterDatasetsDraw(chart, _args, options) {
    if (!options || options.index === undefined || options.index === null) return;
    const x = chart.scales.x.getPixelForValue(options.index);
    const area = chart.chartArea;
    const ctx = chart.ctx;
    ctx.save();
    ctx.strokeStyle = "#b7791f";
    ctx.setLineDash([4, 4]);
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(x, area.top);
    ctx.lineTo(x, area.bottom);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = "#8a5308";
    ctx.font = "11px Vazirmatn, Tahoma, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(options.label || "", x, area.top + 12);
    ctx.restore();
  },
};

const centerTextPlugin = {
  id: "centerText",
  afterDraw(chart, _args, options) {
    if (!options || !options.text) return;
    const { ctx, chartArea } = chart;
    const x = (chartArea.left + chartArea.right) / 2;
    const y = (chartArea.top + chartArea.bottom) / 2;
    ctx.save();
    ctx.textAlign = "center";
    ctx.fillStyle = "#172033";
    ctx.font = "700 20px Vazirmatn, Tahoma, sans-serif";
    ctx.fillText(options.text, x, y);
    if (options.label) {
      ctx.fillStyle = "#6f6a60";
      ctx.font = "10px Vazirmatn, Tahoma, sans-serif";
      ctx.fillText(options.label, x, y + 18);
    }
    ctx.restore();
  },
};

function setupChartDefaults() {
  if (!window.Chart) return;
  Chart.defaults.font.family = "Vazirmatn, Tahoma, sans-serif";
  Chart.defaults.font.size = 10;
  Chart.defaults.color = "#6f6a60";
  Chart.defaults.borderColor = "#eae6de";
  Chart.register(promoShadePlugin, recMarkerPlugin, centerTextPlugin);
}

function makeChart(id, config) {
  if (!window.Chart) return null;
  if (state.charts[id]) state.charts[id].destroy();
  const canvas = document.getElementById(id);
  if (!canvas) return null;
  const callerPlugins = (config.options && config.options.plugins) || {};
  const defaultLegend = { display: false, rtl: true, labels: { usePointStyle: true, boxWidth: 8, padding: 14 } };
  const defaultTooltip = {
    rtl: true,
    textDirection: "rtl",
    backgroundColor: "#13293f",
    titleFont: { family: "Vazirmatn" },
    bodyFont: { family: "Vazirmatn" },
    padding: 10,
    cornerRadius: 8,
  };
  config.options = {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: "index", intersect: false },
    ...config.options,
    plugins: {
      ...callerPlugins,
      legend: { ...defaultLegend, ...(callerPlugins.legend || {}) },
      tooltip: { ...defaultTooltip, ...(callerPlugins.tooltip || {}) },
    },
  };
  state.charts[id] = new Chart(canvas.getContext("2d"), config);
  return state.charts[id];
}

const AXIS = {
  grid: { color: "#eae6de", drawTicks: false },
  border: { display: false },
  ticks: { font: { size: 10 }, padding: 6 },
};

/* ------------------------------------------------------------------ */
/*  Meta + global controls                                              */
/* ------------------------------------------------------------------ */

async function loadMeta({ keepSelection = true } = {}) {
  const previous = keepSelection ? { from: state.from, to: state.to, base: state.baseMonth } : {};
  const meta = await api(`/api/meta${qs({ price_basis: state.basis, base_month: state.basis === "real" ? state.baseMonth : undefined })}`);
  state.meta = meta;
  const months = meta.months || [];
  if (!months.length) throw new Error("داده‌ای برای نمایش وجود ندارد.");

  if (!previous.from || !months.some((m) => m.value === previous.from)) {
    state.from = months[Math.max(0, months.length - 6)].value;
  } else {
    state.from = previous.from;
  }
  if (!previous.to || !months.some((m) => m.value === previous.to)) {
    state.to = months[months.length - 1].value;
  } else {
    state.to = previous.to;
  }
  state.baseMonth = previous.base || meta.inflation.base_month || months[months.length - 1].value;
  if (!months.some((m) => m.value === state.baseMonth)) state.baseMonth = months[months.length - 1].value;

  persistSelection();
  populateGlobalControls();
  populateMetaSelects();
  applyIdentity();
  renderSidebarStatus();
}

function persistSelection() {
  localStorage.setItem("reason.basis", state.basis);
  localStorage.setItem("reason.baseMonth", state.baseMonth);
  localStorage.setItem("reason.from", state.from);
  localStorage.setItem("reason.to", state.to);
}

function monthOptions(selected) {
  return (state.meta.months || [])
    .map((month) => `<option value="${month.value}"${month.value === selected ? " selected" : ""}>${month.label}</option>`)
    .join("");
}

function populateGlobalControls() {
  $("#date-from").innerHTML = monthOptions(state.from);
  $("#date-to").innerHTML = monthOptions(state.to);
  $("#base-month").innerHTML = monthOptions(state.baseMonth);
  $("#settings-base-month").innerHTML = monthOptions(state.baseMonth);
  $("#settings-basis").value = state.basis;
  $("#basis-toggle").querySelectorAll("button").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.basis === state.basis);
  });
  $("#base-month-wrap").classList.toggle("is-hidden", state.basis !== "real");
  updateBasisBadges();
}

function updateBasisBadges() {
  const label = state.basis === "real" ? "تعدیل‌شده با تورم" : "اسمی";
  ["#ov-basis-badge", "#leaks-basis-badge"].forEach((selector) => {
    const el = $(selector);
    if (el) el.textContent = label;
  });
}

function fillSelect(element, items, placeholder, valueKey = "value", labelKey = "label") {
  if (!element) return;
  element.innerHTML = (placeholder ? `<option value="">${placeholder}</option>` : "") +
    items.map((item) => {
      const value = typeof item === "string" ? item : item[valueKey];
      const label = typeof item === "string" ? item : item[labelKey];
      const emoji = typeof item === "string" ? "" : item.emoji;
      const text = emoji ? `${emoji} ${label}` : label;
      return `<option value="${escapeHtml(value)}">${escapeHtml(text)}</option>`;
    }).join("");
}

function populateMetaSelects() {
  const meta = state.meta;
  fillSelect($("#flt-category"), meta.categories || [], "همه دسته‌ها");
  fillSelect($("#flt-sku"), meta.skus || [], "همه کالاها");
  fillSelect($("#flt-cluster"), meta.clusters || [], "همه خوشه‌ها");
  fillSelect($("#sim-sku"), meta.skus || [], "");
  fillSelect($("#sim-cluster"), meta.clusters || [], "");
  const preferredSku = (meta.skus || []).find((item) => item.value === "SKU-5002") || (meta.skus || [])[0];
  if (preferredSku) $("#sim-sku").value = preferredSku.value;
  $("#sim-cluster").value = meta.clusters.includes("تهران") ? "تهران" : (meta.clusters[0] || "");
}

function applyIdentity() {
  const eyebrow = $(".topbar .eyebrow");
  if (eyebrow) eyebrow.textContent = `داشبورد مدیریتی · ${state.company}`;
  const userChip = $(".user-chip strong");
  if (userChip) userChip.textContent = state.user;
  $(".user-chip .avatar").textContent = (state.user || "ک").trim().slice(0, 1);
  const companyInput = $("#settings-company");
  const userInput = $("#settings-user");
  if (companyInput) companyInput.value = state.company;
  if (userInput) userInput.value = state.user;
}

function renderSidebarStatus() {
  const summary = state.meta.summary || {};
  const label = summary.last_update ? summary.last_update.label : "—";
  $("#side-data-status").textContent = label;
  $("#side-data-status").title = `${nfa(summary.rows)} رکورد · ${nfa(summary.skus)} کالا`;
}

function bindGlobalControls() {
  $("#date-from").addEventListener("change", (event) => {
    state.from = event.target.value;
    if (state.from > state.to) {
      state.to = state.from;
      $("#date-to").value = state.to;
    }
    persistSelection();
    refreshCurrentPage();
  });
  $("#date-to").addEventListener("change", (event) => {
    state.to = event.target.value;
    if (state.to < state.from) {
      state.from = state.to;
      $("#date-from").value = state.from;
    }
    persistSelection();
    refreshCurrentPage();
  });
  $("#basis-toggle").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-basis]");
    if (!button || button.dataset.basis === state.basis) return;
    state.basis = button.dataset.basis;
    if (state.basis === "real" && !state.baseMonth) {
      state.baseMonth = state.meta.inflation.base_month;
    }
    persistSelection();
    populateGlobalControls();
    refreshCurrentPage();
  });
  $("#base-month").addEventListener("change", (event) => {
    state.baseMonth = event.target.value;
    persistSelection();
    refreshCurrentPage();
  });
  $("#settings-basis").addEventListener("change", (event) => {
    state.basis = event.target.value;
    persistSelection();
    populateGlobalControls();
  });
  $("#settings-base-month").addEventListener("change", (event) => {
    state.baseMonth = event.target.value;
    persistSelection();
    populateGlobalControls();
  });
  $("#settings-save").addEventListener("click", () => {
    state.company = ($("#settings-company").value || "گروه گلرنگ").trim();
    state.user = ($("#settings-user").value || "کاربر تحلیلگر").trim();
    localStorage.setItem("reason.company", state.company);
    localStorage.setItem("reason.user", state.user);
    persistSelection();
    populateGlobalControls();
    applyIdentity();
    toast("تنظیمات نمایش ذخیره شد.");
    refreshCurrentPage();
  });
}

/* ------------------------------------------------------------------ */
/*  Routing                                                             */
/* ------------------------------------------------------------------ */

function setPage(page) {
  state.page = page;
  $$(".page").forEach((section) => section.classList.toggle("is-active", section.id === `page-${page}`));
  $$(".nav-item").forEach((item) => item.classList.toggle("is-active", item.dataset.page === page));
  $("#page-title").textContent = PAGE_TITLES[page] || "زیج ریتیل";
  document.body.classList.remove("nav-open");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

async function route() {
  const hash = (location.hash || "#overview").replace("#", "");
  const page = PAGE_TITLES[hash] ? hash : "overview";
  setPage(page);
  showAlert("");
  await refreshCurrentPage();
}

async function refreshCurrentPage() {
  if (!state.meta) return;
  try {
    if (state.page === "overview") await loadOverview();
    else if (state.page === "leaks") await loadLeaks();
    else if (state.page === "simulator") await ensureSimulator();
    else if (state.page === "reports") await loadReport();
    else if (state.page === "data") await loadDataPage();
    else if (state.page === "settings") renderSettings();
  } catch (error) {
    handleError(error);
  }
}

function bindNavigation() {
  $$(".nav-item").forEach((item) => {
    item.addEventListener("click", () => {
      location.hash = item.dataset.page;
      if (location.hash === `#${state.page}`) route();
    });
  });
  $$("[data-goto]").forEach((el) => {
    el.addEventListener("click", () => { location.hash = el.dataset.goto; });
  });
  $("#menu-toggle").addEventListener("click", () => document.body.classList.toggle("nav-open"));
  window.addEventListener("hashchange", route);
}

/* ------------------------------------------------------------------ */
/*  Overview                                                            */
/* ------------------------------------------------------------------ */

function renderKpis(container, items) {
  const target = typeof container === "string" ? $(container) : container;
  if (!target) return;
  target.innerHTML = items.map((item) => `
    <article class="kpi-card ${item.accent || "accent-navy"}">
      <div class="kpi-top">
        <span class="kpi-label">${item.label}</span>
        <span class="kpi-icon">${ICONS[item.icon] || ICONS.chart}</span>
      </div>
      <strong class="kpi-value">${item.value}</strong>
      <div class="kpi-foot">
        <span class="kpi-hint">${item.hint || ""}</span>
        ${item.tag ? `<span class="tag ${item.tagClass || "actual"}">${item.tag}</span>` : ""}
      </div>
    </article>`).join("");
}

async function loadOverview() {
  const data = await api(`/api/overview${qs(globalParams())}`);
  const k = data.kpis;
  $("#ov-period-note").textContent = `${data.period.from_label} تا ${data.period.to_label} · ${nfa(k.total_events)} تخفیف`;
  updateBasisBadges();

  renderKpis("#ov-kpis", [
    {
      label: "مجموع هزینه تخفیف و قسطی",
      value: fmtRial(k.total_promo_cost !== undefined ? k.total_promo_cost : k.total_discount),
      hint: k.installment_events ? `${nfa(k.total_events)} طرح (${nfa(k.installment_events)} قسطی)` : `${nfa(k.total_events)} تخفیف تحلیل‌شده`,
      tag: "واقعی", tagClass: "actual", icon: "receipt", accent: "accent-navy",
    },
    {
      label: "برآورد نشت حاشیه سود",
      value: fmtRial(k.margin_leakage),
      hint: `${fmtPct((k.margin_leakage / Math.max(1, k.total_discount)) * 100)} از کل تخفیف`,
      tag: "برآوردی", tagClass: "estimated", icon: "leak", accent: "accent-red",
    },
    {
      label: "نرخ جانشینی",
      value: fmtPctFraction(k.cannibalization_rate),
      hint: "از فروش افزایشی ظاهری",
      tag: "برآوردی", tagClass: "estimated", icon: "shuffle", accent: "accent-amber",
    },
    {
      label: "فرصت بازیابی سود",
      value: fmtRial(k.potential_recovery),
      hint: "در صورت اصلاح سیاست تخفیف",
      tag: "برآوردی", tagClass: "estimated", icon: "recovery", accent: "accent-green",
    },
  ]);

  const monthly = data.monthly || [];
  makeChart("ov-monthly", {
    type: "bar",
    data: {
      labels: monthly.map((m) => m.label),
      datasets: [
        {
          type: "bar", label: "سود ناخالص", data: monthly.map((m) => m.gross_profit),
          backgroundColor: "rgba(29,59,92,.82)", hoverBackgroundColor: "#16324f",
          borderRadius: 5, maxBarThickness: 34, yAxisID: "y", order: 2,
        },
        {
          type: "line", label: "هزینه تخفیف", data: monthly.map((m) => m.discount_cost),
          borderColor: "#b7791f", backgroundColor: "#b7791f", borderWidth: 2,
          tension: 0.35, pointRadius: 3, pointHoverRadius: 5, yAxisID: "y1", order: 1,
        },
      ],
    },
    options: {
      plugins: {
        legend: { display: true, position: "top", align: "start", rtl: true, labels: { usePointStyle: true, boxWidth: 8, padding: 16 } },
        tooltip: { callbacks: { label: (ctx) => `${ctx.dataset.label}: ${fmtRial(ctx.parsed.y)}` } },
      },
      scales: {
        x: { grid: { display: false }, border: { display: false }, ticks: { font: { size: 9.5 }, maxRotation: 0, autoSkip: true } },
        y: { position: "right", ...AXIS, ticks: { ...AXIS.ticks, callback: (value) => fmtAxis(value) } },
        y1: { position: "left", grid: { display: false }, border: { display: false }, ticks: { ...AXIS.ticks, callback: (value) => fmtAxis(value) } },
      },
    },
  });

  const counts = data.status_counts || {};
  const total = Math.max(1, (counts.GREEN || 0) + (counts.YELLOW || 0) + (counts.RED || 0));
  makeChart("ov-status", {
    type: "doughnut",
    data: {
      labels: ["سودآور", "اثر کم / ریسک جانشینی", "هدررفت حاشیه سود"],
      datasets: [{
        data: [counts.GREEN || 0, counts.YELLOW || 0, counts.RED || 0],
        backgroundColor: ["#1e7a47", "#b7791f", "#b3382c"],
        borderColor: "#fff", borderWidth: 3, hoverOffset: 4,
      }],
    },
    options: {
      cutout: "68%",
      plugins: {
        centerText: { text: nfa(total), label: "تخفیف تحلیل‌شده" },
        tooltip: { callbacks: { label: (ctx) => `${ctx.label}: ${nfa(ctx.parsed)} (${fmtPct((ctx.parsed / total) * 100)})` } },
      },
    },
  });

  const legend = $("#ov-status-legend");
  legend.innerHTML = [
    ["GREEN", counts.GREEN || 0],
    ["YELLOW", counts.YELLOW || 0],
    ["RED", counts.RED || 0],
  ].map(([status, count]) => {
    const meta = STATUS_META[status];
    return `<div class="legend-row"><i class="legend-swatch" style="background:${meta.color}"></i><span>${meta.label}</span><strong>${nfa(count)} <small class="muted">(${fmtPct((count / total) * 100, 0)})</small></strong></div>`;
  }).join("");

  $("#ov-mini-stats").innerHTML = `
    <div><span>فروش افزایشی برآوردی</span><strong>${fmtUnits(k.incremental_sales_units)}</strong></div>
    <div><span>اثر سود خالص</span><strong class="${k.net_profit_impact_total < 0 ? "neg" : "pos"}">${fmtRial(k.net_profit_impact_total)}</strong></div>
    <div><span>سهم تخفیف‌های سودآور</span><strong>${fmtPct(k.green_share)}</strong></div>`;

  const categories = (data.categories || []).slice().sort((a, b) => b.discount_cost - a.discount_cost);
  makeChart("ov-category", {
    type: "bar",
    data: {
      labels: categories.map((c) => c.category),
      datasets: [{
        label: "هزینه تخفیف",
        data: categories.map((c) => c.discount_cost),
        backgroundColor: ["#16324f", "#1d3b5c", "#25506e", "#0d6f73", "#3f8a86", "#7fb0a8"],
        borderRadius: 5, maxBarThickness: 22,
      }],
    },
    options: {
      indexAxis: "y",
      plugins: { tooltip: { callbacks: { label: (ctx) => fmtRial(ctx.parsed.x) } } },
      scales: {
        x: { grid: { color: "#eae6de" }, border: { display: false }, ticks: { ...AXIS.ticks, callback: (value) => fmtAxis(value) } },
        y: { grid: { display: false }, border: { display: false }, ticks: { font: { size: 10.5 } } },
      },
    },
  });

  const top = (data.top_leaks || []).slice(0, 6);
  $("#ov-top-leaks tbody").innerHTML = top.length
    ? top.map((row) => `
      <tr data-leak-id="${row.id}" class="clickable">
        <td><div class="product-cell"><span class="product-emoji" aria-hidden="true">${escapeHtml(row.emoji || "🛒")}</span><div class="product-copy"><strong>${escapeHtml(row.product_name)}</strong><span>${escapeHtml(row.cluster)} · ${escapeHtml(row.start_label)}</span></div></div></td>
        <td>${fmtPlanBadge(row)}</td>
        <td class="${row.net_profit_impact < 0 ? "neg" : "pos"}">${fmtRial(row.net_profit_impact)}</td>
        <td>${statusBadge(row.status)}</td>
      </tr>`).join("")
    : `<tr><td colspan="4" class="empty">تخفیفی در این بازه یافت نشد.</td></tr>`;
  $$("#ov-top-leaks tbody tr[data-leak-id]").forEach((row) => {
    row.addEventListener("click", () => openDetail(row.dataset.leakId));
  });
}

/* ------------------------------------------------------------------ */
/*  Profit Leak Detector                                                */
/* ------------------------------------------------------------------ */

function readLeakFilters() {
  return {
    category: $("#flt-category").value,
    sku: $("#flt-sku").value,
    cluster: $("#flt-cluster").value,
    status: $("#flt-status").value,
    event_type: $("#flt-event-type").value,
    discount_min: $("#flt-discount-min").value,
    discount_max: $("#flt-discount-max").value,
  };
}

async function loadLeaks() {
  const filters = readLeakFilters();
  const data = await api(`/api/leaks${qs(globalParams(filters))}`);
  state.leaksRows = data.rows || [];
  const k = data.kpis;
  $("#leaks-period-badge").textContent = `${data.period.from_label} تا ${data.period.to_label}`;
  $("#leaks-data-asof").textContent = `آخرین داده: ${data.data_as_of_label || "—"}`;
  updateBasisBadges();

  renderKpis("#leaks-kpis", [
    {
      label: "مجموع هزینه تخفیف و اقساط",
      value: fmtRial(k.total_promo_cost !== undefined ? k.total_promo_cost : k.total_discount),
      hint: k.installment_events ? `${nfa(data.count)} طرح (${nfa(k.installment_events)} قسطی)` : `${nfa(data.count)} ردیف در فیلتر جاری`,
      tag: "واقعی", icon: "receipt", accent: "accent-navy",
    },
    {
      label: "برآورد نشت حاشیه سود",
      value: fmtRial(k.margin_leakage),
      hint: "تخفیف بدون ارزش اقتصادی اثبات‌شده",
      tag: "برآوردی", tagClass: "estimated", icon: "leak", accent: "accent-red",
    },
    {
      label: "نرخ جانشینی",
      value: fmtPctFraction(k.cannibalization_rate),
      hint: "جلو افتادن خریدهای دوره بعد",
      tag: "برآوردی", tagClass: "estimated", icon: "shuffle", accent: "accent-amber",
    },
    {
      label: "فرصت بازیابی سود",
      value: fmtRial(k.potential_recovery),
      hint: "اصلاح درصد و مدت تخفیف",
      tag: "برآوردی", tagClass: "estimated", icon: "recovery", accent: "accent-green",
    },
  ]);

  const warningEl = $("#leaks-warning");
  warningEl.innerHTML = (data.warnings || []).length
    ? data.warnings.map((warning) => `<div class="issue warn" style="margin-bottom:8px">${escapeHtml(warning)}</div>`).join("")
    : "";

  $("#leaks-count").textContent = `${nfa(data.count)} تخفیف منطبق با فیلترها · برای جزئیات روی ردیف کلیک کنید`;
  renderLeaksTable();
}

function sortLeaks(rows) {
  const { key, dir } = state.leaksSort;
  return rows.slice().sort((a, b) => {
    if (key === "status") {
      const order = { GREEN: 1, YELLOW: 2, RED: 3 };
      return dir * ((order[a.status] || 9) - (order[b.status] || 9));
    }
    if (key === "discount_pct") {
      const va = a.event_type === "installment" ? 100 + (Number(a.installment_months) || 0) : (Number(a.discount_pct) || 0);
      const vb = b.event_type === "installment" ? 100 + (Number(b.installment_months) || 0) : (Number(b.discount_pct) || 0);
      return dir * (va - vb);
    }
    if (key === "product_name" || key === "cluster") {
      return dir * String(a[key] || "").localeCompare(String(b[key] || ""), "fa");
    }
    return dir * ((Number(a[key]) || 0) - (Number(b[key]) || 0));
  });
}

function renderLeaksTable() {
  const rows = sortLeaks(state.leaksRows);
  const tbody = $("#leaks-tbody");
  tbody.innerHTML = rows.length
    ? rows.map((row) => {
      const cann = Number(row.cannibalization_rate || 0) * 100;
      return `
        <tr data-leak-id="${row.id}">
          <td><div class="product-cell"><span class="product-emoji" aria-hidden="true">${escapeHtml(row.emoji || "🛒")}</span><div class="product-copy"><strong>${escapeHtml(row.product_name)}</strong><span>${escapeHtml(row.sku)} · ${escapeHtml(row.category)} · ${escapeHtml(row.start_label)}</span></div></div></td>
          <td>${escapeHtml(row.cluster)}</td>
          <td>${fmtPlanBadge(row)}</td>
          <td class="numeric">${nfa(row.promo_units)}</td>
          <td class="numeric">${fmtPct(row.gross_margin_pct)}</td>
          <td class="numeric">${nfa(row.incremental_units)}</td>
          <td class="numeric">${fmtPct(cann)}</td>
          <td class="numeric ${row.net_profit_impact < 0 ? "neg" : "pos"}">${fmtRial(row.net_profit_impact)}</td>
          <td>${statusBadge(row.status)}</td>
        </tr>`;
    }).join("")
    : `<tr><td colspan="9" class="empty">تخفیفی با این فیلترها یافت نشد. بازه زمانی یا فیلترها را تغییر دهید.</td></tr>`;

  $$("#leaks-tbody tr[data-leak-id]").forEach((row) => {
    row.addEventListener("click", () => openDetail(row.dataset.leakId));
  });

  $$("#leaks-table th.sortable").forEach((th) => {
    const active = th.dataset.sort === state.leaksSort.key;
    th.classList.toggle("sort-asc", active && state.leaksSort.dir === 1);
    th.classList.toggle("sort-desc", active && state.leaksSort.dir === -1);
  });
}

function bindLeakControls() {
  ["#flt-category", "#flt-sku", "#flt-cluster", "#flt-status", "#flt-event-type", "#flt-discount-min", "#flt-discount-max"].forEach((selector) => {
    $(selector).addEventListener("change", () => loadLeaks().catch(handleError));
  });
  $("#flt-reset").addEventListener("click", () => {
    $("#flt-category").value = "";
    $("#flt-sku").value = "";
    $("#flt-cluster").value = "";
    $("#flt-status").value = "";
    $("#flt-event-type").value = "";
    $("#flt-discount-min").value = "";
    $("#flt-discount-max").value = "";
    loadLeaks().catch(handleError);
  });
  $("#leaks-table thead").addEventListener("click", (event) => {
    const th = event.target.closest("th.sortable");
    if (!th) return;
    const key = th.dataset.sort;
    if (state.leaksSort.key === key) state.leaksSort.dir *= -1;
    else state.leaksSort = { key, dir: key === "status" ? 1 : -1 };
    renderLeaksTable();
  });
  $("#leaks-report-link").addEventListener("click", () => { location.hash = "reports"; });
}

/* ------------------------------------------------------------------ */
/*  Detail modal                                                        */
/* ------------------------------------------------------------------ */

async function openDetail(id) {
  const backdrop = $("#modal-backdrop");
  backdrop.classList.remove("is-hidden");
  document.body.style.overflow = "hidden";
  $("#modal-body").innerHTML = `<div class="empty">در حال بارگذاری جزئیات…</div>`;
  try {
    const detail = await api(`/api/leaks/${encodeURIComponent(id)}${qs({ price_basis: state.basis, base_month: state.basis === "real" ? state.baseMonth : undefined })}`);
    state.detail = detail;
    renderDetail(detail);
  } catch (error) {
    $("#modal-body").innerHTML = `<div class="issue error">${escapeHtml(error.message)}</div>`;
    handleError(error);
  }
}

function closeDetail() {
  $("#modal-backdrop").classList.add("is-hidden");
  document.body.style.overflow = "";
  if (state.charts["detail-units"]) { state.charts["detail-units"].destroy(); delete state.charts["detail-units"]; }
  if (state.charts["detail-profit"]) { state.charts["detail-profit"].destroy(); delete state.charts["detail-profit"]; }
}

function renderDetail(detail) {
  $("#modal-title").innerHTML = `<span class="product-emoji lg" aria-hidden="true">${escapeHtml(detail.emoji || "🛒")}</span>${escapeHtml(detail.product_name)}`;
  $("#modal-subtitle").textContent = `${detail.sku} · ${detail.category} · ${detail.cluster} · ${detail.start_label} تا ${detail.end_label}`;
  const badge = $("#modal-status");
  badge.className = `badge ${(STATUS_META[detail.status] || {}).className || ""}`;
  badge.textContent = (STATUS_META[detail.status] || {}).label || detail.status;

  const series = detail.series || [];
  const promoIndexes = series.map((point, index) => (point.phase === "promo" ? index : null)).filter((v) => v !== null);
  const isInst = detail.event_type === "installment";

  $("#modal-body").innerHTML = `
    <div class="detail-metrics">
      <div class="detail-metric"><span>${isInst ? "طرح قسطی" : "درصد تخفیف"}</span><strong>${isInst ? `${nfa(detail.installment_months)} قسط (${fmtPct(detail.down_payment_pct)} پیش)` : fmtPct(detail.discount_pct)}</strong></div>
      <div class="detail-metric"><span>فروش دوره</span><strong>${fmtUnits(detail.promo_units)}</strong></div>
      <div class="detail-metric"><span>فروش افزایشی برآوردی</span><strong>${fmtUnits(detail.incremental_units)}</strong></div>
      <div class="detail-metric"><span>نرخ جانشینی</span><strong>${fmtPctFraction(detail.cannibalization_rate)}</strong></div>
      <div class="detail-metric"><span>اثر سود خالص</span><strong class="${detail.net_profit_impact < 0 ? "neg" : "pos"}">${fmtRial(detail.net_profit_impact)}</strong></div>
      <div class="detail-metric"><span>${isInst ? "سود ظاهری (اسمی)" : "حاشیه سود دوره"}</span><strong>${isInst ? fmtRial(detail.nominal_gross_profit) : fmtPct(detail.gross_margin_pct)}</strong></div>
      <div class="detail-metric"><span>${isInst ? "هزینه تأمین مالی و کارمزد" : "هزینه تخفیف"}</span><strong>${fmtRial(isInst ? detail.installment_cost : detail.discount_cost)}</strong></div>
      <div class="detail-metric"><span>کیفیت داده</span><strong>${qualityTag(detail.data_quality)}</strong></div>
    </div>

    ${isInst ? `
    <div class="detail-block" style="border-top:0;padding-top:0;margin-bottom:12px">
      <strong>جزئیات ساختار قسطی ثبت‌شده</strong>
      <div class="trace-list">
        <div><span>روش محاسبه قسط</span><strong>${escapeHtml(detail.installment_method_label || "متناقص بانکی")}</strong></div>
        <div><span>نرخ سود ماهانه مشتری</span><strong>${fmtPct(detail.installment_rate_pct, 2)}</strong></div>
        <div><span>کارمزد پلتفرم / درگاه</span><strong>${fmtPct(detail.platform_fee_pct, 2)} (${fmtRial(detail.platform_fee_cost)})</strong></div>
        <div><span>هزینه زمانی پول (تأمین مالی)</span><strong>${fmtRial(detail.financing_cost)}</strong></div>
        <div><span>سود ناخالص واقعی (ارزش حال)</span><strong>${fmtRial(detail.promo_gross_profit)}</strong></div>
        <div><span>شکاف سود ظاهری و واقعی</span><strong class="neg">${fmtRial(detail.nominal_vs_pv_gap)}</strong></div>
      </div>
    </div>` : ""}

    <div class="detail-charts">
      <div class="detail-chart">
        <h4>فروش قبل، حین و بعد از ${isInst ? "طرح قسطی" : "تخفیف"}</h4>
        <div class="chart-wrap"><canvas id="detail-units"></canvas></div>
      </div>
      <div class="detail-chart">
        <h4>سود ناخالص اقتصادی روزانه</h4>
        <div class="chart-wrap"><canvas id="detail-profit"></canvas></div>
      </div>
    </div>

    <div class="detail-block">
      <strong>تحلیل الگوریتم</strong>
      <p>${escapeHtml(detail.explanation)}</p>
      ${detail.status_reason ? `<p class="muted" style="font-size:10.5px">${escapeHtml(detail.status_reason)}</p>` : ""}
    </div>
    <div class="detail-block">
      <strong>پیشنهاد اقدام</strong>
      <p>${escapeHtml(detail.recommendation)}</p>
    </div>
    <div class="detail-block">
      <strong>ردیابی و فرض‌های تحلیل</strong>
      <div class="trace-list">
        <div><span>روش مبنای فروش</span><strong style="font-weight:500;font-size:10.5px;line-height:1.7">${escapeHtml(detail.trace.baseline_method)}</strong></div>
        <div><span>روزهای مبنای محاسبه</span><strong>${nfa(detail.trace.baseline_days)} روز</strong></div>
        <div><span>پنجره پس از طرح</span><strong>${nfa(detail.trace.post_days)} روز</strong></div>
        <div><span>رکوردهای منبع</span><strong>${nfa(detail.trace.source_rows)}</strong></div>
        <div><span>تغییر قیمت واقعی</span><strong>${fmtPct(detail.real_price_change_pct)}</strong></div>
        <div><span>تغییر مقدار فروش</span><strong>${fmtPct(detail.qty_change_pct)}</strong></div>
        <div><span>کشش مشاهده‌شده</span><strong>${nfa(detail.elasticity_observation, 2)}</strong></div>
        <div><span>منبع کشش</span><strong style="font-weight:500;font-size:10.5px">${escapeHtml(detail.elasticity_source || "—")}</strong></div>
        <div><span>مبنای قیمت</span><strong>${detail.price_basis === "real" ? "تعدیل‌شده با تورم" : "اسمی"}</strong></div>
      </div>
    </div>
    <div class="detail-actions">
      <button class="btn btn-primary" id="detail-simulate">${isInst ? "شبیه‌سازی فروش قسطی این کالا" : "شبیه‌سازی تخفیف این کالا"}</button>
      <button class="btn btn-secondary" id="detail-close-2">بستن</button>
    </div>`;

  const labels = series.map((point) => point.date_label);
  makeChart("detail-units", {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          label: "فروش واقعی", data: series.map((p) => p.units),
          borderColor: "#1d3b5c", backgroundColor: "rgba(29,59,92,.08)",
          fill: true, borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.25,
        },
        {
          label: "فروش مورد انتظار (بدون تخفیف)", data: series.map((p) => p.expected_units),
          borderColor: "#94a3b8", borderDash: [4, 4], borderWidth: 1.4,
          pointRadius: 0, tension: 0.25,
        },
      ],
    },
    options: {
      plugins: {
        legend: { display: true, position: "top", align: "start", labels: { usePointStyle: true, boxWidth: 8 } },
        promoShade: { indexes: promoIndexes },
        tooltip: { callbacks: { label: (ctx) => `${ctx.dataset.label}: ${nfa(ctx.parsed.y, 0)} واحد` } },
      },
      scales: {
        x: { grid: { display: false }, ...{ border: { display: false } }, ticks: { maxTicksLimit: 8, font: { size: 8.5 }, maxRotation: 0 } },
        y: { ...AXIS, ticks: { ...AXIS.ticks, callback: (value) => nfa(value, 0) } },
      },
    },
  });

  makeChart("detail-profit", {
    type: "bar",
    data: {
      labels,
      datasets: [{
        label: "سود ناخالص", data: series.map((p) => p.gross_profit),
        backgroundColor: series.map((p) => (p.gross_profit < 0 ? "#b3382c" : "rgba(13,111,115,.72)")),
        borderRadius: 2, maxBarThickness: 12,
      }],
    },
    options: {
      plugins: {
        promoShade: { indexes: promoIndexes },
        tooltip: { callbacks: { label: (ctx) => fmtRial(ctx.parsed.y) } },
      },
      scales: {
        x: { grid: { display: false }, border: { display: false }, ticks: { maxTicksLimit: 8, font: { size: 8.5 }, maxRotation: 0 } },
        y: { ...AXIS, ticks: { ...AXIS.ticks, callback: (value) => fmtAxis(value) } },
      },
    },
  });

  $("#detail-simulate").addEventListener("click", async () => {
    closeDetail();
    location.hash = "simulator";
    setSimMode(isInst ? "installment" : "discount");
    await ensureSimulator(true);
    $("#sim-sku").value = detail.sku;
    if (state.meta.clusters.includes(detail.cluster)) $("#sim-cluster").value = detail.cluster;
    await loadSimDefaults(false);
    if (isInst) {
      $("#sim-inst-preset").value = "custom";
      $("#sim-inst-method").value = detail.installment_method || "reducing";
      $("#sim-inst-months").value = detail.installment_months || 6;
      $("#sim-inst-down").value = detail.down_payment_pct ?? 25;
      $("#sim-inst-rate").value = detail.installment_rate_pct ?? 2.0;
      $("#sim-inst-fee").value = detail.platform_fee_pct ?? 0;
      $("#sim-inst-default").value = detail.default_rate_pct ?? 1.0;
    }
    await runSimulation();
  });
  $("#detail-close-2").addEventListener("click", closeDetail);
}

/* ------------------------------------------------------------------ */
/*  Simulator                                                           */
/* ------------------------------------------------------------------ */

function setSimMode(mode) {
  state.simMode = mode === "installment" ? "installment" : "discount";
  const toggle = $("#sim-mode-toggle");
  if (toggle) {
    toggle.querySelectorAll("button[data-mode]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.mode === state.simMode);
    });
  }
  const instBox = $("#sim-installment-fields");
  if (instBox) instBox.classList.toggle("is-hidden", state.simMode !== "installment");
  const discLabel = $("#sim-discount-label");
  if (discLabel) {
    discLabel.innerHTML = state.simMode === "installment"
      ? `تخفیف نقدی رقیب (٪) <i class="tip-dot" aria-hidden="true">؟</i>`
      : `تخفیف سنتی (٪) <i class="tip-dot" aria-hidden="true">؟</i>`;
  }
}

function applyInstallmentPreset(key) {
  const preset = INSTALLMENT_PRESETS[key];
  if (!preset) return;
  $("#sim-inst-months").value = preset.months;
  $("#sim-inst-down").value = preset.down;
  $("#sim-inst-rate").value = preset.rate;
  $("#sim-inst-fee").value = preset.fee;
  $("#sim-inst-default").value = preset.defaultRate;
  $("#sim-inst-method").value = preset.method;
}

function bindSimulatorControls() {
  $("#sim-form").addEventListener("submit", (event) => {
    event.preventDefault();
    runSimulation();
  });
  ["#sim-run", "#sim-run-2"].forEach((selector) => $(selector).addEventListener("click", (event) => {
    event.preventDefault();
    runSimulation();
  }));
  const modeToggle = $("#sim-mode-toggle");
  if (modeToggle) {
    modeToggle.addEventListener("click", (event) => {
      const btn = event.target.closest("button[data-mode]");
      if (!btn || btn.dataset.mode === state.simMode) return;
      setSimMode(btn.dataset.mode);
      runSimulation();
    });
  }
  const presetSelect = $("#sim-inst-preset");
  if (presetSelect) {
    presetSelect.addEventListener("change", () => {
      if (presetSelect.value !== "custom") {
        applyInstallmentPreset(presetSelect.value);
        runSimulation();
      }
    });
  }
  ["#sim-inst-months", "#sim-inst-down", "#sim-inst-rate", "#sim-inst-fee", "#sim-inst-default", "#sim-inst-method"].forEach((sel) => {
    const el = $(sel);
    if (el) el.addEventListener("change", () => { $("#sim-inst-preset").value = "custom"; });
  });
  $("#sim-sku").addEventListener("change", () => {
    // A new SKU may not stock the previous cluster; reload with its own mode cluster.
    $("#sim-cluster").value = "";
    loadSimDefaults(true).catch(handleError);
  });
  $("#sim-cluster").addEventListener("change", () => loadSimDefaults(true).catch(handleError));
  $("#sim-reset").addEventListener("click", () => loadSimDefaults(true).catch(handleError));
  $("#sim-save").addEventListener("click", saveScenario);
  $("#sim-export").addEventListener("click", exportSimulation);
  $("#sim-compare").addEventListener("click", () => {
    const panel = $("#sim-comparison");
    if (panel) panel.closest(".panel").scrollIntoView({ behavior: "smooth", block: "center" });
  });
  $("#sim-refresh-scenarios").addEventListener("click", loadScenarios);
}

async function ensureSimulator(force = false) {
  if (state.simResult && !force) {
    renderSimulation(state.simResult);
    return;
  }
  await loadSimDefaults(true);
}

async function loadSimDefaults(autoRun = true) {
  const sku = $("#sim-sku").value;
  if (!sku) return;
  const cluster = $("#sim-cluster").value || null;
  const defaults = await api(`/api/simulator/defaults${qs({ sku, cluster })}`);
  state.simDefaults = defaults;
  $("#sim-category").value = defaults.category || "";
  $("#sim-price").value = Math.round(defaults.price);
  $("#sim-cost").value = Math.round(defaults.unit_cost);
  $("#sim-inventory").value = Math.round(defaults.inventory);
  $("#sim-discount").value = defaults.traditional_discount;
  $("#sim-elasticity").value = Number(defaults.elasticity).toFixed(2);
  $("#sim-inflation").value = defaults.inflation_rate;
  $("#sim-cannibalization").value = defaults.cannibalization_rate;
  $("#sim-duration").value = defaults.duration_days;
  $("#sim-baseline").value = defaults.baseline_daily_units;
  if ($("#sim-financing-rate")) $("#sim-financing-rate").value = defaults.financing_rate ?? 38;
  if ($("#sim-inst-months")) $("#sim-inst-months").value = defaults.installment_months ?? 6;
  if ($("#sim-inst-down")) $("#sim-inst-down").value = defaults.down_payment_pct ?? 25;
  if ($("#sim-inst-rate")) $("#sim-inst-rate").value = defaults.installment_rate_pct ?? 2.0;
  if ($("#sim-inst-fee")) $("#sim-inst-fee").value = defaults.platform_fee_pct ?? 0;
  if ($("#sim-inst-default")) $("#sim-inst-default").value = defaults.default_rate_pct ?? 1.0;
  if ($("#sim-inst-method")) $("#sim-inst-method").value = defaults.installment_method || "reducing";
  if ($("#sim-inst-lift")) $("#sim-inst-lift").value = defaults.installment_lift_pct ?? 20;
  if ($("#sim-cash-cann")) $("#sim-cash-cann").value = defaults.cash_cannibalization_rate ?? 35;
  if ($("#sim-inst-discount")) $("#sim-inst-discount").value = 0;
  if ($("#sim-inst-preset")) $("#sim-inst-preset").value = "custom";
  if (defaults.cluster && state.meta.clusters.includes(defaults.cluster)) {
    $("#sim-cluster").value = defaults.cluster;
  }
  const observations = defaults.elasticity_observations;
  $("#sim-source-note").innerHTML = `تقاضای پایه از <strong>${nfa(defaults.baseline_sample_days)}</strong> روز تاریخچه (بدون روزهای پروموشن) برآورد شده است. کشش قیمتی: <strong>${nfa(defaults.elasticity, 2)}</strong> · منبع: ${escapeHtml(defaults.elasticity_source || "—")}${observations ? ` (${nfa(observations)} مشاهده)` : ""}.${defaults.has_installment_history ? " سابقه فروش قسطی این کالا بارگذاری شد." : ""}`;
  if (autoRun) await runSimulation();
}

function simPayload() {
  const value = (id, fallback = 0) => {
    const el = $(id);
    if (!el) return fallback;
    const parsed = parseFloat(el.value);
    return Number.isFinite(parsed) ? parsed : fallback;
  };
  return {
    sale_mode: state.simMode || "discount",
    sku: $("#sim-sku").value,
    cluster: $("#sim-cluster").value || null,
    product_name: state.simDefaults ? state.simDefaults.product_name : "",
    price: value("#sim-price"),
    unit_cost: value("#sim-cost"),
    inventory: value("#sim-inventory"),
    discount_pct: value("#sim-discount"),
    elasticity: value("#sim-elasticity"),
    inflation_rate: value("#sim-inflation"),
    cannibalization_rate: value("#sim-cannibalization"),
    duration_days: Math.round(value("#sim-duration", 14)),
    baseline_daily_units: value("#sim-baseline"),
    installment_months: Math.round(value("#sim-inst-months", 6)),
    down_payment_pct: value("#sim-inst-down", 25),
    installment_rate_pct: value("#sim-inst-rate", 2),
    platform_fee_pct: value("#sim-inst-fee", 0),
    default_rate_pct: value("#sim-inst-default", 1),
    financing_rate: value("#sim-financing-rate", 38),
    installment_lift_pct: value("#sim-inst-lift", 20),
    cash_cannibalization_rate: value("#sim-cash-cann", 35),
    installment_discount_pct: value("#sim-inst-discount", 0),
    installment_method: $("#sim-inst-method") ? $("#sim-inst-method").value : "reducing",
  };
}

async function runSimulation() {
  if (state.simBusy) {
    state.simPending = true;
    return;
  }
  state.simBusy = true;
  const buttons = ["#sim-run", "#sim-run-2"];
  buttons.forEach((selector) => { $(selector).disabled = true; });
  try {
    const payload = simPayload();
    if (payload.price <= 0) throw new Error("قیمت فروش باید بزرگ‌تر از صفر باشد.");
    const result = await api("/api/simulate", { method: "POST", json: payload });
    state.simResult = result;
    renderSimulation(result);
  } catch (error) {
    handleError(error);
  } finally {
    state.simBusy = false;
    buttons.forEach((selector) => { $(selector).disabled = false; });
    if (state.simPending) {
      state.simPending = false;
      runSimulation();
    }
  }
}

function renderSimulation(result) {
  const isInst = result.sale_mode === "installment";
  const rec = result.recommended;
  const traditional = result.traditional;
  const noDiscount = result.no_discount;
  const selected = result.selected || rec;
  const product = result.product || {};

  if (isInst) {
    const plan = result.recommended_plan || {};
    const uplift = rec.net_incremental_profit - selected.net_incremental_profit;
    const recMonths = Number(plan.months || 0);
    $("#sim-rec-metric-label").textContent = "ساختار قسطی بهینه";
    $("#sim-rec-discount").textContent = recMonths > 0 ? `${nfa(recMonths)} قسط` : "فروش نقدی";
    $("#sim-rec-product").innerHTML = `<span class="rec-emoji" aria-hidden="true">${escapeHtml(product.emoji || state.simDefaults?.emoji || "🛒")}</span><span>${escapeHtml(product.product_name || "")}</span><em>${escapeHtml(product.sku || "")}${product.cluster ? ` · ${escapeHtml(product.cluster)}` : ""}</em>`;
    $("#sim-rec-title").textContent = plan.use_cash_instead
      ? "فروش قسطی روی این کالا زیان‌ده است؛ فروش نقدی توصیه می‌شود"
      : `${plan.label} با سود افزایشی خالص ${fmtRial(rec.net_incremental_profit)}`;
    $("#sim-rec-subtitle").textContent = `دوره ${nfa(result.inputs.duration_days)} روزه · هزینه سرمایه سالانه ${fmtPct(result.inputs.financing_rate)} · سود ظاهری اسمی ${fmtRial(rec.nominal_net_incremental_profit)}`;
    $("#sim-inflation-note").textContent = `تورم دوره: ${fmtPct(result.inflation_period_pct, 2)}`;

    const instPanel = $("#sim-inst-breakdown-panel");
    const ue = selected.unit_economics || {};
    if (instPanel) {
      instPanel.classList.remove("is-hidden");
      $("#sim-inst-breakdown-sub").textContent = `طرح انتخابی: ${nfa(selected.installment_months)} قسط (${result.inputs.installment_method === "flat" ? "ساده بازاری" : "متناقص بانکی PMT"})`;
      $("#sim-inst-breakeven-badge").textContent = `نرخ سود ماهانه سر‌به‌سر: ${fmtPct(ue.breakeven_monthly_rate_pct, 2)}`;
      $("#sim-inst-breakdown-grid").innerHTML = `
        <div class="detail-metric"><span>پیش‌پرداخت هر واحد</span><strong>${fmtRial(ue.down_payment)}</strong></div>
        <div class="detail-metric"><span>مبلغ هر قسط ماهانه</span><strong>${fmtRial(ue.monthly_installment)}</strong></div>
        <div class="detail-metric"><span>جمع پرداختی مشتری</span><strong>${fmtRial(ue.customer_total_paid)}</strong></div>
        <div class="detail-metric"><span>کارمزد پلتفرم / درگاه</span><strong>${fmtRial(ue.platform_fee)}</strong></div>
        <div class="detail-metric"><span>هزینه زمانی پول (تأمین مالی)</span><strong class="neg">${fmtRial(ue.financing_cost)}</strong></div>
        <div class="detail-metric"><span>ارزش حال خالص دریافتی</span><strong class="pos">${fmtRial(ue.pv_inflow)}</strong></div>
        <div class="detail-metric"><span>سهم خریداران قسطی از کل فروش</span><strong>${fmtPct(selected.installment_share_pct)} (${fmtUnits(selected.installment_units)})</strong></div>
        <div class="detail-metric"><span>زیان نکول برآوردی</span><strong>${fmtRial(ue.default_loss)}</strong></div>
      `;
    }

    $("#sim-curve-title").textContent = "منحنی سود واقعی در برابر سود ظاهری اقساط";
    $("#sim-curve-subtitle").textContent = "مقایسه سود افزایشی خالص ارزش‌حال‌شده با سود اسمی روی کاغذ بر حسب تعداد اقساط";
    $("#sim-curve-legend").innerHTML = `
      <span><i class="line-dot navy"></i>سود واقعی (ارزش‌حال‌شده)</span>
      <span><i class="line-dot teal"></i>سود ظاهری (اسمی)</span>
      <span><i class="line-dot amber"></i>تعداد اقساط بهینه</span>`;

    const curve = result.curve || [];
    const recIndex = curve.findIndex((point) => Number(point.months) === recMonths);
    makeChart("sim-curve", {
      type: "line",
      data: {
        labels: curve.map((point) => point.label),
        datasets: [
          {
            label: "سود واقعی (ارزش‌حال‌شده)", data: curve.map((point) => point.net_incremental_profit),
            borderColor: "#1d3b5c", backgroundColor: "rgba(29,59,92,.07)",
            borderWidth: 2.2, tension: 0.25, fill: true, pointRadius: 3, pointHoverRadius: 5,
          },
          {
            label: "سود ظاهری (اسمی)", data: curve.map((point) => point.nominal_net_incremental_profit),
            borderColor: "#0d6f73", borderDash: [5, 4], borderWidth: 1.8,
            tension: 0.25, pointRadius: 2.5, pointHoverRadius: 4,
          },
        ],
      },
      options: {
        plugins: {
          legend: { display: true, position: "top", align: "start", labels: { usePointStyle: true, boxWidth: 8 } },
          recMarker: { index: recIndex >= 0 ? recIndex : null, label: "نقطه بهینه" },
          tooltip: {
            callbacks: {
              label: (ctx) => `${ctx.dataset.label}: ${fmtRial(ctx.parsed.y)}`,
              afterBody: (items) => {
                const point = curve[items[0].dataIndex];
                return point ? `حجم فروش: ${nfa(point.predicted_volume)} واحد · هزینه اقساط: ${fmtRial(point.installment_cost)}` : "";
              },
            },
          },
        },
        scales: {
          x: { grid: { display: false }, border: { display: false }, ticks: { font: { size: 9.5 } } },
          y: {
            ...AXIS,
            grid: { color: (ctx) => (ctx.tick.value === 0 ? "#b8b1a5" : "#eae6de") },
            ticks: { ...AXIS.ticks, callback: (value) => fmtAxis(value) },
          },
        },
      },
    });

    renderKpis("#sim-outputs", [
      {
        label: "حجم فروش طرح بهینه",
        value: `${nfa(rec.predicted_volume)} <small>واحد</small>`,
        hint: `پوشش موجودی ${fmtPct(rec.fulfillment_pct)}`,
        tag: "پیش‌بینی", tagClass: "predicted", icon: "box", accent: "accent-navy",
      },
      {
        label: "ارزش حال درآمد (PV)",
        value: fmtRial(rec.pv_revenue),
        hint: `دریافتی اسمی ${fmtRial(rec.revenue)}`,
        tag: "پیش‌بینی", tagClass: "predicted", icon: "receipt", accent: "accent-teal",
      },
      {
        label: "سود ناخالص واقعی (PV)",
        value: fmtRial(rec.gross_profit),
        hint: `حاشیه سود مؤثر ${fmtPct(rec.gross_margin_pct)}`,
        tag: "پیش‌بینی", tagClass: "predicted", icon: "chart", accent: "accent-green",
      },
      {
        label: "هزینه تأمین مالی و کارمزد",
        value: fmtRial(rec.installment_cost),
        hint: `${fmtUnits(rec.installment_units)} فروش قسطی (${fmtPct(rec.installment_share_pct)})`,
        tag: "پیش‌بینی", tagClass: "predicted", icon: "tag", accent: "accent-amber",
      },
      {
        label: "اثر جانشینی زمانی",
        value: fmtRial(rec.cannibalization_impact),
        hint: `${fmtUnits(rec.cannibalized_units)} با نرخ ${fmtPct(result.inputs.cannibalization_rate)}`,
        tag: "پیش‌بینی", tagClass: "predicted", icon: "shuffle", accent: "accent-amber",
      },
      {
        label: "سود افزایشی خالص واقعی",
        value: fmtRial(rec.net_incremental_profit),
        hint: `${uplift >= 0 ? "+" : ""}${fmtRial(uplift)} نسبت به طرح انتخابی`,
        tag: "پیش‌بینی", tagClass: "predicted", icon: "recovery", accent: rec.net_incremental_profit >= 0 ? "accent-green" : "accent-red",
      },
      {
        label: "سود ظاهری روی کاغذ (اسمی)",
        value: fmtRial(rec.nominal_net_incremental_profit),
        hint: "بدون کسر هزینه زمانی پول",
        tag: "اسمی", tagClass: "estimated", icon: "coins", accent: "accent-teal",
      },
      {
        label: "طرح پیشنهادی زیج",
        value: recMonths > 0 ? `${nfa(recMonths)} قسط` : "نقدی",
        hint: recMonths > 0 ? `پیش ${fmtPct(plan.down_payment_pct, 0)} · سود ${fmtPct(plan.installment_rate_pct, 1)}` : "جلوگیری از نشت سود",
        tag: "توصیه", tagClass: "actual", icon: "target", accent: "accent-navy",
      },
    ]);

    $("#sim-comparison-sub").textContent = "نقدی بدون طرح · تخفیف نقدی سنتی · طرح قسطی انتخابی · پیشنهاد بهینه زیج";
    $("#sim-comparison thead").innerHTML = "<tr><th>شاخص</th><th>نقدی بدون طرح</th><th>تخفیف نقدی سنتی</th><th>طرح قسطی انتخابی</th><th>پیشنهاد بهینه زیج</th></tr>";
    const rows = [
      ["ساختار طرح", "نقدی ۰٪", `تخفیف ${fmtPct(traditional.discount_pct)}`, `${nfa(selected.installment_months)} قسط (${fmtPct(selected.down_payment_pct, 0)} پیش)`, recMonths > 0 ? `${nfa(rec.installment_months)} قسط (${fmtPct(rec.down_payment_pct, 0)} پیش)` : "نقدی ۰٪"],
      ["حجم فروش پیش‌بینی‌شده", nfa(noDiscount.predicted_volume), nfa(traditional.predicted_volume), nfa(selected.predicted_volume), nfa(rec.predicted_volume)],
      ["ارزش حال درآمد (PV)", fmtRial(noDiscount.pv_revenue), fmtRial(traditional.pv_revenue), fmtRial(selected.pv_revenue), fmtRial(rec.pv_revenue)],
      ["سود ناخالص واقعی (PV)", fmtRial(noDiscount.gross_profit), fmtRial(traditional.gross_profit), fmtRial(selected.gross_profit), fmtRial(rec.gross_profit)],
      ["هزینه تخفیف / اقساط", fmtRial(0), fmtRial(traditional.discount_cost), fmtRial(selected.installment_cost + selected.discount_cost), fmtRial(rec.installment_cost + rec.discount_cost)],
      ["اثر جانشینی زمانی", fmtRial(noDiscount.cannibalization_impact), fmtRial(traditional.cannibalization_impact), fmtRial(selected.cannibalization_impact), fmtRial(rec.cannibalization_impact)],
      ["سود افزایشی ظاهری (اسمی)", fmtRial(noDiscount.nominal_net_incremental_profit), fmtRial(traditional.nominal_net_incremental_profit), fmtRial(selected.nominal_net_incremental_profit), fmtRial(rec.nominal_net_incremental_profit)],
      ["سود افزایشی خالص واقعی (PV)", fmtRial(noDiscount.net_incremental_profit), fmtRial(traditional.net_incremental_profit), fmtRial(selected.net_incremental_profit), fmtRial(rec.net_incremental_profit)],
      ["پوشش موجودی", fmtPct(noDiscount.fulfillment_pct), fmtPct(traditional.fulfillment_pct), fmtPct(selected.fulfillment_pct), fmtPct(rec.fulfillment_pct)],
    ];
    $("#sim-comparison tbody").innerHTML = rows.map((row) => `
      <tr><td>${row[0]}</td><td>${row[1]}</td><td>${row[2]}</td><td>${row[3]}</td><td class="rec-col">${row[4]}</td></tr>`).join("");
  } else {
    const instPanel = $("#sim-inst-breakdown-panel");
    if (instPanel) instPanel.classList.add("is-hidden");
    const recDiscount = Number(result.recommended_discount);
    const uplift = rec.net_incremental_profit - traditional.net_incremental_profit;
    const recLabel = fmtPct(recDiscount, recDiscount % 1 === 0 ? 0 : 1);

    $("#sim-rec-metric-label").textContent = "درصد تخفیف بهینه";
    $("#sim-rec-discount").textContent = recLabel;
    $("#sim-rec-product").innerHTML = `<span class="rec-emoji" aria-hidden="true">${escapeHtml(product.emoji || state.simDefaults?.emoji || "🛒")}</span><span>${escapeHtml(product.product_name || "")}</span><em>${escapeHtml(product.sku || "")}${product.cluster ? ` · ${escapeHtml(product.cluster)}` : ""}</em>`;
    $("#sim-rec-title").textContent = recDiscount > 0
      ? `تخفیف ${recLabel} با سود افزایشی خالص ${fmtRial(rec.net_incremental_profit)}`
      : "حفظ قیمت فعلی؛ تخفیف پیشنهادی صفر است";
    $("#sim-rec-subtitle").textContent = `دوره ${nfa(result.inputs.duration_days)} روزه · اثر تورم دوره ${fmtPct(result.inflation_period_pct, 2)}${recDiscount === 0 ? " · در این شرایط، کمترین تخفیف بیشترین سود خالص را دارد." : ""}`;
    $("#sim-inflation-note").textContent = `تورم دوره: ${fmtPct(result.inflation_period_pct, 2)}`;

    $("#sim-curve-title").textContent = "نمودار بهینه‌سازی سود";
    $("#sim-curve-subtitle").textContent = "اثر درصد تخفیف بر سود افزایشی خالص";
    $("#sim-curve-legend").innerHTML = `
      <span><i class="line-dot navy"></i>سود افزایشی خالص</span>
      <span><i class="line-dot teal"></i>تعدیل‌شده با تورم</span>
      <span><i class="line-dot amber"></i>نقطه پیشنهادی</span>`;

    const curve = result.curve || [];
    const recIndex = curve.findIndex((point) => Number(point.discount_pct) === recDiscount);
    makeChart("sim-curve", {
      type: "line",
      data: {
        labels: curve.map((point) => nfa(point.discount_pct, 0)),
        datasets: [
          {
            label: "سود افزایشی خالص", data: curve.map((point) => point.net_incremental_profit),
            borderColor: "#1d3b5c", backgroundColor: "rgba(29,59,92,.07)",
            borderWidth: 2.2, tension: 0.25, fill: true, pointRadius: 0, pointHoverRadius: 4,
          },
          {
            label: "تعدیل‌شده با تورم", data: curve.map((point) => point.real_net_incremental_profit),
            borderColor: "#0d6f73", borderDash: [5, 4], borderWidth: 1.6,
            tension: 0.25, pointRadius: 0, pointHoverRadius: 4,
          },
        ],
      },
      options: {
        plugins: {
          legend: { display: true, position: "top", align: "start", labels: { usePointStyle: true, boxWidth: 8 } },
          recMarker: { index: recIndex >= 0 ? recIndex : null, label: "نقطه بهینه" },
          tooltip: {
            title: (items) => `تخفیف ${items[0].label}٪`,
            callbacks: {
              label: (ctx) => `${ctx.dataset.label}: ${fmtRial(ctx.parsed.y)}`,
              afterBody: (items) => {
                const point = curve[items[0].dataIndex];
                return point ? `حجم فروش پیش‌بینی‌شده: ${nfa(point.predicted_volume)} واحد` : "";
              },
            },
          },
        },
        scales: {
          x: {
            grid: { display: false }, border: { display: false },
            ticks: { callback: (value, index) => `${faDigits(curve[index] ? curve[index].discount_pct : value)}٪`, maxTicksLimit: 13, font: { size: 9 } },
          },
          y: {
            ...AXIS,
            grid: { color: (ctx) => (ctx.tick.value === 0 ? "#b8b1a5" : "#eae6de") },
            ticks: { ...AXIS.ticks, callback: (value) => fmtAxis(value) },
          },
        },
      },
    });

    renderKpis("#sim-outputs", [
      {
        label: "حجم فروش پیش‌بینی‌شده",
        value: `${nfa(rec.predicted_volume)} <small>واحد</small>`,
        hint: `پوشش موجودی ${fmtPct(rec.fulfillment_pct)}`,
        tag: "پیش‌بینی", tagClass: "predicted", icon: "box", accent: "accent-navy",
      },
      {
        label: "درآمد پیش‌بینی‌شده",
        value: fmtRial(rec.revenue),
        hint: `قیمت فروش ${fmtRial(result.inputs.price)}`,
        tag: "پیش‌بینی", tagClass: "predicted", icon: "receipt", accent: "accent-teal",
      },
      {
        label: "سود ناخالص",
        value: fmtRial(rec.gross_profit),
        hint: `حاشیه سود ${fmtPct(rec.gross_margin_pct)}`,
        tag: "پیش‌بینی", tagClass: "predicted", icon: "chart", accent: "accent-green",
      },
      {
        label: "هزینه تخفیف",
        value: fmtRial(rec.discount_cost),
        hint: `${fmtUnits(rec.sold_volume)} فروش تخفیف‌دار`,
        tag: "پیش‌بینی", tagClass: "predicted", icon: "tag", accent: "accent-amber",
      },
      {
        label: "اثر جانشینی",
        value: fmtRial(rec.cannibalization_impact),
        hint: `${fmtUnits(rec.cannibalized_units)} با نرخ ${fmtPct(result.inputs.cannibalization_rate)}`,
        tag: "پیش‌بینی", tagClass: "predicted", icon: "shuffle", accent: "accent-amber",
      },
      {
        label: "سود افزایشی خالص",
        value: fmtRial(rec.net_incremental_profit),
        hint: `${uplift >= 0 ? "+" : ""}${fmtRial(uplift)} نسبت به تخفیف سنتی`,
        tag: "پیش‌بینی", tagClass: "predicted", icon: "recovery", accent: rec.net_incremental_profit >= 0 ? "accent-green" : "accent-red",
      },
      {
        label: "سود خالص تعدیل‌شده با تورم",
        value: fmtRial(rec.real_net_incremental_profit),
        hint: `با تورم سالانه ${fmtPct(result.inputs.inflation_rate)}`,
        tag: "پیش‌بینی", tagClass: "predicted", icon: "coins", accent: "accent-teal",
      },
      {
        label: "تخفیف پیشنهادی",
        value: fmtPct(recDiscount, recDiscount % 1 === 0 ? 0 : 1),
        hint: `در مقابل تخفیف سنتی ${fmtPct(result.inputs.discount_pct)}`,
        tag: "توصیه", tagClass: "actual", icon: "target", accent: "accent-navy",
      },
    ]);

    $("#sim-comparison-sub").textContent = "بدون تخفیف · تخفیف سنتی · پیشنهاد زیج";
    $("#sim-comparison thead").innerHTML = "<tr><th>شاخص</th><th>بدون تخفیف</th><th>تخفیف سنتی</th><th>پیشنهاد زیج</th></tr>";
    const rows = [
      ["درصد تخفیف", fmtPct(noDiscount.discount_pct), fmtPct(traditional.discount_pct), fmtPct(rec.discount_pct)],
      ["حجم فروش پیش‌بینی‌شده", nfa(noDiscount.predicted_volume), nfa(traditional.predicted_volume), nfa(rec.predicted_volume)],
      ["درآمد", fmtRial(noDiscount.revenue), fmtRial(traditional.revenue), fmtRial(rec.revenue)],
      ["سود ناخالص", fmtRial(noDiscount.gross_profit), fmtRial(traditional.gross_profit), fmtRial(rec.gross_profit)],
      ["هزینه تخفیف", fmtRial(noDiscount.discount_cost), fmtRial(traditional.discount_cost), fmtRial(rec.discount_cost)],
      ["اثر جانشینی", fmtRial(noDiscount.cannibalization_impact), fmtRial(traditional.cannibalization_impact), fmtRial(rec.cannibalization_impact)],
      ["سود افزایشی خالص", fmtRial(noDiscount.net_incremental_profit), fmtRial(traditional.net_incremental_profit), fmtRial(rec.net_incremental_profit)],
      ["سود خالص تعدیل‌شده با تورم", fmtRial(noDiscount.real_net_incremental_profit), fmtRial(traditional.real_net_incremental_profit), fmtRial(rec.real_net_incremental_profit)],
      ["پوشش موجودی", fmtPct(noDiscount.fulfillment_pct), fmtPct(traditional.fulfillment_pct), fmtPct(rec.fulfillment_pct)],
    ];
    $("#sim-comparison tbody").innerHTML = rows.map((row) => `
      <tr><td>${row[0]}</td><td>${row[1]}</td><td>${row[2]}</td><td class="rec-col">${row[3]}</td></tr>`).join("");
  }

  const stock = result.stock_alert;
  const stockEl = $("#sim-stock");
  const levelClass = stock.level === "red" ? "bad" : stock.level === "yellow" ? "warn" : "";
  stockEl.className = `stock-alert ${levelClass}`;
  stockEl.innerHTML = `<span class="stock-dot"></span><div><strong>${escapeHtml(stock.label)}</strong><p>${escapeHtml(stock.message)} تقاضای پیش‌بینی‌شده ${nfa(stock.predicted_volume)} واحد در برابر موجودی ${nfa(stock.inventory)} واحد (${fmtPct(stock.coverage_pct)}).</p></div>`;
  const bar = $("#sim-stock-bar");
  bar.style.width = `${Math.min(100, Math.max(3, Number(stock.coverage_pct) || 0))}%`;
  bar.style.background = stock.level === "red" ? "#b3382c" : stock.level === "yellow" ? "#b7791f" : "#1e7a47";

  $("#sim-assumptions").innerHTML = (result.assumptions || []).map((text) => `<li>${escapeHtml(text)}</li>`).join("");
}

async function saveScenario() {
  try {
    if (!state.simResult) await runSimulation();
    if (!state.simResult) return;
    await api("/api/scenarios", { method: "POST", json: { inputs: simPayload(), user: state.user } });
    toast("سناریو ذخیره شد.");
    loadScenarios();
  } catch (error) {
    handleError(error);
  }
}

async function exportSimulation() {
  try {
    if (!state.simResult) await runSimulation();
    if (!state.simResult) return;
    await downloadResponse("/api/simulate/export-pdf", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(simPayload()),
    }, "ZijRetail-Promotion-Simulation.pdf");
    toast("خروجی PDF شبیه‌سازی دانلود شد.");
  } catch (error) {
    handleError(error);
  }
}

async function loadScenarios() {
  const container = $("#sim-scenarios");
  if (!container) return;
  try {
    const data = await api("/api/scenarios");
    const scenarios = data.scenarios || [];
    if (!scenarios.length) {
      container.innerHTML = `<p class="empty">هنوز سناریویی ذخیره نشده است.</p>`;
      return;
    }
    container.innerHTML = scenarios.map((scenario) => {
      const isInstSc = (scenario.sale_mode || (scenario.inputs && scenario.inputs.sale_mode)) === "installment";
      const plan = scenario.recommended_plan || {};
      const badgeText = isInstSc
        ? (plan.months > 0 ? `قسطی ${nfa(plan.months)}م` : "نقدی")
        : fmtPct(scenario.recommended_discount, 0);
      return `
      <div class="scenario-item" data-scenario-id="${scenario.id}">
        <span class="product-emoji" aria-hidden="true">${escapeHtml(scenario.product.emoji || "🛒")}</span>
        <div class="sc-main">
          <strong>${escapeHtml(scenario.product.product_name || scenario.product.sku || "کالای انتخابی")}</strong>
          <span>${escapeHtml(scenario.product.cluster || "")} · ${isInstSc ? "فروش قسطی" : "تخفیف نقدی"} · ${escapeHtml(scenario.created_at_label || "")}</span>
        </div>
        <div class="sc-value">
          <strong>${badgeText}</strong>
          <span>سود: ${fmtRial(scenario.recommended.net_incremental_profit)}</span>
        </div>
        <button class="btn btn-secondary btn-sm" data-load>بارگذاری</button>
        <button class="icon-btn" data-delete aria-label="حذف سناریو">×</button>
      </div>`;
    }).join("");

    $$("#sim-scenarios [data-load]").forEach((button) => {
      button.addEventListener("click", () => {
        const item = button.closest("[data-scenario-id]");
        const scenario = scenarios.find((sc) => sc.id === item.dataset.scenarioId);
        if (scenario) loadScenarioIntoForm(scenario);
      });
    });
    $$("#sim-scenarios [data-delete]").forEach((button) => {
      button.addEventListener("click", async () => {
        const item = button.closest("[data-scenario-id]");
        try {
          await api(`/api/scenarios/${item.dataset.scenarioId}`, { method: "DELETE" });
          toast("سناریو حذف شد.");
          loadScenarios();
        } catch (error) {
          handleError(error);
        }
      });
    });
  } catch (error) {
    container.innerHTML = `<p class="empty">${escapeHtml(error.message)}</p>`;
  }
}

async function loadScenarioIntoForm(scenario) {
  const inputs = scenario.inputs || {};
  const mode = scenario.sale_mode || inputs.sale_mode || "discount";
  setSimMode(mode);
  if (scenario.product.sku) $("#sim-sku").value = scenario.product.sku;
  if (scenario.product.cluster && state.meta.clusters.includes(scenario.product.cluster)) {
    $("#sim-cluster").value = scenario.product.cluster;
  }
  try {
    const defaults = await api(`/api/simulator/defaults${qs({ sku: scenario.product.sku, cluster: scenario.product.cluster })}`);
    state.simDefaults = defaults;
    $("#sim-category").value = defaults.category || "";
    $("#sim-source-note").textContent = "پارامترها از سناریوی ذخیره‌شده بارگذاری شده‌اند.";
  } catch (error) { /* defaults are optional */ }
  $("#sim-price").value = inputs.price;
  $("#sim-cost").value = inputs.unit_cost;
  $("#sim-inventory").value = inputs.inventory;
  $("#sim-discount").value = inputs.discount_pct;
  $("#sim-elasticity").value = inputs.elasticity;
  $("#sim-inflation").value = inputs.inflation_rate;
  $("#sim-cannibalization").value = inputs.cannibalization_rate;
  $("#sim-duration").value = inputs.duration_days;
  $("#sim-baseline").value = inputs.baseline_daily_units;
  if (mode === "installment") {
    $("#sim-inst-preset").value = "custom";
    $("#sim-inst-method").value = inputs.installment_method || "reducing";
    $("#sim-inst-months").value = inputs.installment_months ?? 6;
    $("#sim-inst-down").value = inputs.down_payment_pct ?? 25;
    $("#sim-inst-rate").value = inputs.installment_rate_pct ?? 2;
    $("#sim-inst-fee").value = inputs.platform_fee_pct ?? 0;
    $("#sim-inst-default").value = inputs.default_rate_pct ?? 1;
    $("#sim-financing-rate").value = inputs.financing_rate ?? 38;
    $("#sim-inst-lift").value = inputs.installment_lift_pct ?? 20;
    $("#sim-cash-cann").value = inputs.cash_cannibalization_rate ?? 35;
    $("#sim-inst-discount").value = inputs.installment_discount_pct ?? 0;
  }
  await runSimulation();
}

/* ------------------------------------------------------------------ */
/*  Reports                                                             */
/* ------------------------------------------------------------------ */

async function loadReport() {
  const data = await api(`/api/report${qs(globalParams())}`);
  const k = data.kpis;
  $("#report-hero-title").textContent = `${nfa(k.total_events)} تخفیف تحلیل شد؛ ${nfa(k.red_count)} مورد هدررفت حاشیه سود`;
  $("#report-hero-subtitle").textContent = `اثر سود خالص تخفیف‌ها ${fmtRial(k.net_profit_impact_total)} · فرصت بازیابی سود ${fmtRial(k.potential_recovery)} · سهم تخفیف‌های سودآور ${fmtPct(k.green_share)}`;
  $("#report-period").textContent = `${data.period.from_label} تا ${data.period.to_label}`;
  $("#report-generated").textContent = `تولید گزارش: ${data.generated_at_label}`;
  $("#report-quality-badge").textContent = `واقعی ${nfa(data.data_quality_counts.Actual)} · برآوردی ${nfa(data.data_quality_counts.Estimated || 0)}`;
  $("#report-inflation-badge").textContent = `تورم سالانه: ${fmtPct(data.reported_inflation)}`;
  $("#report-real-base-note").textContent = `ارزش واقعی بر پایه شاخص ${data.real_base_month_label || "—"}`;
  $("#report-events-count").textContent = `${nfa(k.total_events)} تخفیف · آخرین داده ${data.data_as_of_label || "—"}`;

  renderKpis("#report-kpis", [
    {
      label: "مجموع هزینه تخفیف و اقساط",
      value: fmtRial(k.total_promo_cost !== undefined ? k.total_promo_cost : k.total_discount),
      hint: k.installment_events ? `${nfa(k.total_events)} طرح (${nfa(k.installment_events)} قسطی)` : `${nfa(k.total_events)} رویداد تخفیف`,
      tag: "واقعی", icon: "receipt", accent: "accent-navy",
    },
    {
      label: "نشت حاشیه سود شناسایی‌شده",
      value: fmtRial(k.margin_leakage),
      hint: `${nfa(k.red_count)} تخفیف در وضعیت هدررفت`,
      tag: "برآوردی", tagClass: "estimated", icon: "leak", accent: "accent-red",
    },
    {
      label: "فرصت بالقوه بازیابی سود",
      value: fmtRial(k.potential_recovery),
      hint: "اصلاح سیاست تخفیف دوره بعد",
      tag: "برآوردی", tagClass: "estimated", icon: "recovery", accent: "accent-green",
    },
    {
      label: "سهم تخفیف‌های سودآور",
      value: fmtPct(k.green_share),
      hint: `${nfa(k.green_count)} از ${nfa(k.total_events)} تخفیف`,
      tag: "واقعی", icon: "target", accent: "accent-teal",
    },
  ]);

  const monthly = data.monthly || [];
  makeChart("report-monthly", {
    type: "bar",
    data: {
      labels: monthly.map((m) => m.label),
      datasets: [
        {
          label: "سود ناخالص اسمی", data: monthly.map((m) => m.gross_profit_nominal),
          backgroundColor: "rgba(29,59,92,.82)", borderRadius: 4, maxBarThickness: 28,
        },
        {
          label: "سود ناخالص تعدیل‌شده", data: monthly.map((m) => m.gross_profit_real),
          backgroundColor: "rgba(13,111,115,.55)", borderRadius: 4, maxBarThickness: 28,
        },
      ],
    },
    options: {
      plugins: {
        legend: { display: true, position: "top", align: "start", labels: { usePointStyle: true, boxWidth: 8 } },
        tooltip: { callbacks: { label: (ctx) => `${ctx.dataset.label}: ${fmtRial(ctx.parsed.y)}` } },
      },
      scales: {
        x: { grid: { display: false }, border: { display: false }, ticks: { font: { size: 9 }, maxRotation: 0 } },
        y: { position: "right", ...AXIS, ticks: { ...AXIS.ticks, callback: (value) => fmtAxis(value) } },
      },
    },
  });

  $("#report-recommendations").innerHTML = (data.recommendations || [])
    .map((text) => `<li>${escapeHtml(text)}</li>`).join("") || `<li class="empty">پیشنهادی ثبت نشده است.</li>`;

  $("#report-uplift").textContent = fmtRial(data.estimated_uplift_vs_traditional);
  $("#report-uplift-note").textContent = `بر پایه ${nfa(data.estimated_uplift_events)} رویداد و مقایسه تخفیف سنتی با درصد بهینه`;

  $("#report-events tbody").innerHTML = (data.events || []).map((event) => `
    <tr>
      <td><div class="product-cell"><span class="product-emoji" aria-hidden="true">${escapeHtml(event.emoji || "🛒")}</span><div class="product-copy"><strong>${escapeHtml(event.product_name)}</strong><span>${escapeHtml(event.sku)} · ${escapeHtml(event.category)}</span></div></div></td>
      <td>${escapeHtml(event.cluster)}</td>
      <td>${escapeHtml(event.start_label)} – ${escapeHtml(event.end_label)}</td>
      <td>${fmtPlanBadge(event)}</td>
      <td class="numeric">${nfa(event.promo_units)}</td>
      <td class="numeric ${event.net_profit_impact < 0 ? "neg" : "pos"}">${fmtRial(event.net_profit_impact)}</td>
      <td>${statusBadge(event.status)}</td>
    </tr>`).join("") || `<tr><td colspan="7" class="empty">تخفیفی در این بازه ثبت نشده است.</td></tr>`;

  $("#report-methodology").innerHTML = Object.entries(data.methodology || {})
    .map(([key, text]) => `<div class="method-item"><strong>${METHOD_TITLES[key] || key}</strong><p>${escapeHtml(text)}</p></div>`).join("");

  $("#report-warnings").innerHTML = (data.warnings || [])
    .map((warning) => `<div>${escapeHtml(warning)}</div>`).join("");
}

function bindReportControls() {
  $("#report-pdf").addEventListener("click", async () => {
    try {
      await downloadResponse(`/api/report/export/pdf${qs(globalParams())}`, {}, "ZijRetail-Executive-Impact-Report.pdf");
      toast("خروجی PDF گزارش دانلود شد.");
    } catch (error) { handleError(error); }
  });
  $("#report-excel").addEventListener("click", async () => {
    try {
      await downloadResponse(`/api/report/export/excel${qs(globalParams())}`, {}, "ZijRetail-Executive-Impact-Report.xlsx");
      toast("خروجی Excel گزارش دانلود شد.");
    } catch (error) { handleError(error); }
  });
}

/* ------------------------------------------------------------------ */
/*  Data management                                                     */
/* ------------------------------------------------------------------ */

async function loadDataPage() {
  await Promise.all([loadInflationTable(), loadPreviewTable()]);
  updateDataStepper();
}

async function loadInflationTable() {
  const data = await api("/api/inflation");
  state.inflationRows = (data.rows || []).slice().sort((a, b) => a.month.localeCompare(b.month));
  const last = state.inflationRows[state.inflationRows.length - 1];
  const annual = state.meta.summary.inflation.annual_rate;
  $("#inflation-source").textContent = data.source || "—";
  $("#inflation-summary").innerHTML = `
    <div><span>نرخ تورم سالانه</span><strong>${fmtPct(annual)}</strong></div>
    <div><span>آخرین ماه</span><strong style="font-size:11px">${last ? last.label : "—"}</strong></div>
    <div><span>تعداد دوره</span><strong>${nfa(state.inflationRows.length)} ماه</strong></div>`;
  renderInflationRows();
}

function renderInflationRows() {
  const tbody = $("#inflation-table tbody");
  if (!state.inflationRows.length) {
    tbody.innerHTML = `<tr><td colspan="3" class="empty">شاخص تورم ثبت نشده است.</td></tr>`;
    return;
  }
  let index = 100;
  const rows = state.inflationRows.map((row, position) => {
    index = position === 0 ? 100 : index * (1 + Number(row.rate) / 100);
    return `
      <tr data-month="${row.month}">
        <td>${escapeHtml(row.label)}</td>
        <td class="numeric"><input type="number" step="0.1" min="-20" max="50" value="${Number(row.rate)}" data-rate aria-label="نرخ تورم ${escapeHtml(row.label)}"></td>
        <td class="numeric">${nfa(index, 1)}</td>
      </tr>`;
  });
  tbody.innerHTML = rows.join("");
}

async function loadPreviewTable() {
  const data = await api("/api/data/preview?limit=20");
  $("#preview-count").textContent = `${nfa(state.meta.summary.rows)} رکورد · ${nfa(state.meta.summary.file_mb, 1)} مگابایت`;
  $("#preview-table tbody").innerHTML = (data.rows || []).map((row) => `
    <tr>
      <td>${escapeHtml(row.date_label)}</td>
      <td>${escapeHtml(row.branch_name || row.branch)}</td>
      <td>${escapeHtml(row.cluster)}</td>
      <td><div class="product-cell"><span class="product-emoji" aria-hidden="true">${escapeHtml(row.emoji || "🛒")}</span><span class="product-name">${escapeHtml(row.product)}</span></div></td>
      <td>${escapeHtml(row.category)}</td>
      <td class="numeric">${nfa(row.quantity)}</td>
      <td class="numeric">${fmtRial(row.selling_price, { compact: false })}</td>
      <td>${row.payment_type === "installment" ? `<span class="badge mode-inst">قسطی ${nfa(row.installment_months)} ماهه</span>` : `<span class="badge mode-cash">${fmtPct(row.discount)}</span>`}</td>
      <td class="numeric">${nfa(row.inventory)}</td>
    </tr>`).join("") || `<tr><td colspan="9" class="empty">داده‌ای برای نمایش وجود ندارد.</td></tr>`;
}

function updateDataStepper() {
  $("#step-2").classList.toggle("is-done", state.inflationRows.length > 0);
  $("#step-3").classList.toggle("is-done", Boolean(state.uploadToken));
  $("#step-4").classList.toggle("is-done", false);
}

function setUploadFile(file) {
  state.uploadFile = file || null;
  state.uploadToken = null;
  $("#upload-import").disabled = true;
  $("#validation-panel").classList.add("is-hidden");
  if (!file) {
    $("#upload-file-meta").textContent = "";
    $("#upload-validate").disabled = true;
    return;
  }
  $("#upload-file-meta").textContent = `فایل انتخاب‌شده: ${file.name} · ${nfa(file.size / 1024, 1)} کیلوبایت`;
  $("#upload-validate").disabled = false;
  $("#upload-hint").textContent = "برای بررسی ستون‌ها و کیفیت داده، دکمه اعتبارسنجی را بزنید.";
}

async function validateUpload() {
  if (!state.uploadFile) return;
  const button = $("#upload-validate");
  button.disabled = true;
  button.textContent = "در حال بررسی…";
  try {
    const form = new FormData();
    form.append("file", state.uploadFile, state.uploadFile.name);
    const result = await api("/api/data/validate", { method: "POST", body: form });
    state.uploadToken = result.token;
    renderValidation(result);
    $("#validation-panel").classList.remove("is-hidden");
    $("#upload-import").disabled = !result.can_import;
    $("#upload-hint").textContent = result.can_import
      ? "داده از نظر ساختاری قابل ورود است. با تأیید، داده جاری جایگزین می‌شود."
      : "داده دارای خطای ساختاری است؛ پیش از ورود، فایل را اصلاح کنید.";
    updateDataStepper();
  } catch (error) {
    handleError(error);
  } finally {
    button.disabled = false;
    button.textContent = "اعتبارسنجی فایل";
  }
}

function renderValidation(result) {
  const badge = $("#validation-badge");
  badge.className = `badge ${result.can_import ? "ok" : "bad"}`;
  badge.textContent = result.can_import ? "قابل ورود" : "نیازمند اصلاح";
  $("#validation-file").textContent = `${result.filename} · ${nfa(result.rows)} رکورد`;

  const invalidTotal = Object.values(result.invalid_counts || {}).reduce((sum, value) => sum + Number(value), 0);
  $("#validation-cards").innerHTML = `
    <div class="validation-card"><span>تعداد رکورد</span><strong>${nfa(result.rows)}</strong></div>
    <div class="validation-card"><span>ستون‌ها</span><strong>${nfa((result.columns || []).length)}</strong></div>
    <div class="validation-card"><span>رکورد تکراری</span><strong>${nfa(result.duplicates)}</strong></div>
    <div class="validation-card"><span>رکورد نامعتبر</span><strong>${nfa(invalidTotal)}</strong></div>`;

  const issues = [];
  (result.fatal_errors || []).forEach((message) => issues.push(`<div class="issue error">${escapeHtml(message)}</div>`));
  (result.missing_columns || []).forEach((column) => issues.push(`<div class="issue error">ستون الزامی «${escapeHtml(column)}» یافت نشد.</div>`));
  Object.entries(result.missing_values || {}).forEach(([column, count]) => {
    issues.push(`<div class="issue warn">${nfa(count)} مقدار خالی در ستون «${escapeHtml(column)}» شناسایی شد.</div>`);
  });
  Object.entries(result.invalid_counts || {}).forEach(([column, count]) => {
    issues.push(`<div class="issue warn">${nfa(count)} مقدار نامعتبر در ستون «${escapeHtml(column)}» اصلاح یا حذف خواهد شد.</div>`);
  });
  (result.warnings || []).forEach((message) => issues.push(`<div class="issue warn">${escapeHtml(message)}</div>`));
  (result.extra_columns || []).forEach((column) => issues.push(`<div class="issue extra">ستون تکمیلی «${escapeHtml(column)}» شناسایی شد.</div>`));
  if (!issues.length) issues.push(`<div class="issue ok">داده بدون خطای ساختاری شناسایی شد.</div>`);
  $("#validation-issues").innerHTML = `<div class="issue-list">${issues.join("")}</div>`;

  const preview = result.preview || [];
  if (preview.length) {
    const columns = Object.keys(preview[0]).slice(0, 8);
    const titles = {
      date_label: "تاریخ", branch: "شعبه", sku: "SKU", product: "کالا", category: "دسته",
      quantity: "تعداد", selling_price: "قیمت", discount: "تخفیف", inventory: "موجودی",
    };
    $("#validation-preview thead").innerHTML = `<tr>${columns.map((key) => `<th class="${["quantity", "selling_price", "discount", "inventory"].includes(key) ? "numeric" : ""}">${titles[key] || key}</th>`).join("")}</tr>`;
    $("#validation-preview tbody").innerHTML = preview.slice(0, 6).map((row) => `<tr>${columns.map((key) => {
      if (key === "product") {
        return `<td class="product-cell"><span class="product-emoji" aria-hidden="true">${escapeHtml(row.emoji || "🛒")}</span><div class="product-copy"><strong>${escapeHtml(row.product || "—")}</strong></div></td>`;
      }
      let value = row[key];
      if (key === "selling_price") value = fmtRial(value, { compact: false });
      else if (key === "discount") value = fmtPct(value);
      else if (["quantity", "inventory"].includes(key)) value = nfa(value);
      return `<td class="${["quantity", "selling_price", "discount", "inventory"].includes(key) ? "numeric" : ""}">${escapeHtml(value)}</td>`;
    }).join("")}</tr>`).join("");
  }
}

async function importUpload() {
  if (!state.uploadToken) return;
  const button = $("#upload-import");
  button.disabled = true;
  button.textContent = "در حال ورود داده…";
  try {
    const result = await api("/api/data/import", { method: "POST", json: { token: state.uploadToken, derive_inflation: true } });
    toast(`${nfa(result.imported_rows)} رکورد با موفقیت وارد شد. ${result.note || ""}`);
    setUploadFile(null);
    $("#upload-input").value = "";
    await loadMeta();
    await loadDataPage();
    await refreshCurrentPage();
  } catch (error) {
    handleError(error);
    button.disabled = false;
  } finally {
    button.textContent = "تأیید و ورود داده";
  }
}

async function saveInflation() {
  const rows = $$("#inflation-table tbody tr[data-month]").map((tr) => ({
    month: tr.dataset.month,
    rate: parseFloat($("input[data-rate]", tr).value),
  })).filter((row) => Number.isFinite(row.rate));
  if (!rows.length) {
    toast("نرخ تورم معتبری برای ذخیره وجود ندارد.", "error");
    return;
  }
  try {
    await api("/api/inflation", { method: "POST", json: { rows } });
    toast("شاخص تورم ذخیره شد و مبنای تعدیل به‌روزرسانی شد.");
    await loadMeta();
    await loadInflationTable();
  } catch (error) {
    handleError(error);
  }
}

async function uploadInflationFile() {
  const input = $("#inflation-file");
  if (!input.files || !input.files[0]) return;
  const form = new FormData();
  form.append("file", input.files[0], input.files[0].name);
  try {
    const result = await api("/api/inflation/upload", { method: "POST", body: form });
    toast(`${nfa((result.rows || []).length)} دوره شاخص تورم بارگذاری شد.`);
    await loadMeta();
    await loadInflationTable();
    input.value = "";
  } catch (error) {
    handleError(error);
  }
}

async function resetDemoData() {
  const confirmed = window.confirm("داده‌های جاری حذف و داده آزمایشی شش‌ماهه بازتولید می‌شود. ادامه می‌دهید؟");
  if (!confirmed) return;
  try {
    const result = await api("/api/data/reset", { method: "POST", json: {} });
    toast(`داده آزمایشی بازتولید شد: ${nfa(result.rows)} رکورد.`);
    await loadMeta({ keepSelection: false });
    await loadDataPage();
    await refreshCurrentPage();
  } catch (error) {
    handleError(error);
  }
}

function bindDataControls() {
  const input = $("#upload-input");
  input.addEventListener("change", () => setUploadFile(input.files && input.files[0]));
  const dropzone = $("#upload-dropzone");
  ["dragenter", "dragover"].forEach((type) => dropzone.addEventListener(type, (event) => {
    event.preventDefault();
    dropzone.classList.add("dragover");
  }));
  ["dragleave", "drop"].forEach((type) => dropzone.addEventListener(type, (event) => {
    event.preventDefault();
    dropzone.classList.remove("dragover");
  }));
  dropzone.addEventListener("drop", (event) => {
    const file = event.dataTransfer.files && event.dataTransfer.files[0];
    if (file) setUploadFile(file);
  });
  $("#upload-validate").addEventListener("click", validateUpload);
  $("#upload-import").addEventListener("click", importUpload);
  $("#inflation-save").addEventListener("click", saveInflation);
  $("#inflation-file").addEventListener("change", uploadInflationFile);
  $("#data-reset").addEventListener("click", resetDemoData);
}

/* ------------------------------------------------------------------ */
/*  Settings                                                            */
/* ------------------------------------------------------------------ */

function renderSettings() {
  const meta = state.meta;
  const summary = meta.summary;
  $("#settings-thresholds").innerHTML = `
    <div><span>حداکثر نرخ جانشینی برای وضعیت سودآور</span><strong>${fmtPct(meta.thresholds.green_cannibalization_max, 0)}</strong></div>
    <div><span>حداقل نرخ جانشینی برای ریسک</span><strong>${fmtPct(meta.thresholds.red_cannibalization_min, 0)}</strong></div>`;

  $("#settings-stats").innerHTML = `
    <div class="stat-row"><span>رکوردهای فروش</span><strong>${nfa(summary.rows)}</strong></div>
    <div class="stat-row"><span>کالاها و دسته‌ها</span><strong>${nfa(summary.skus)} کالا · ${nfa(summary.categories)} دسته</strong></div>
    <div class="stat-row"><span>شعبه و خوشه</span><strong>${nfa(summary.branches)} شعبه · ${nfa((meta.clusters || []).length)} خوشه</strong></div>
    <div class="stat-row"><span>بازه داده</span><strong>${summary.date_range.label}</strong></div>
    <div class="stat-row"><span>آخرین به‌روزرسانی داده</span><strong>${summary.last_update.label}</strong></div>
    <div class="stat-row"><span>منبع شاخص تورم</span><strong>${escapeHtml(meta.inflation.source)}</strong></div>
    <div class="stat-row"><span>تورم سالانه جاری</span><strong>${fmtPct(meta.inflation.annual_rate)}</strong></div>
    <div class="stat-row"><span>واحد پول</span><strong>ریال ایران (IRR)</strong></div>`;

  $("#settings-methodology").innerHTML = Object.entries(meta.methodology || {})
    .map(([key, text]) => `<div class="method-item"><strong>${METHOD_TITLES[key] || key}</strong><p>${escapeHtml(text)}</p></div>`).join("");
}

/* ------------------------------------------------------------------ */
/*  Global bindings + boot                                              */
/* ------------------------------------------------------------------ */

function bindModal() {
  $("#modal-close").addEventListener("click", closeDetail);
  $("#modal-backdrop").addEventListener("click", (event) => {
    if (event.target === $("#modal-backdrop")) closeDetail();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !$("#modal-backdrop").classList.contains("is-hidden")) closeDetail();
    if (event.key === "Escape") document.body.classList.remove("nav-open");
  });
}

async function init() {
  setupChartDefaults();
  bindNavigation();
  bindGlobalControls();
  bindLeakControls();
  bindSimulatorControls();
  bindReportControls();
  bindDataControls();
  bindModal();
  try {
    await loadMeta();
    await route();
    loadScenarios();
  } catch (error) {
    handleError(error);
    $("#side-data-status").textContent = "خطا در بارگذاری داده";
  }
}

document.addEventListener("DOMContentLoaded", init);
