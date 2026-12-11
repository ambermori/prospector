"use strict";
// 所有数据按品牌隔离（Brand 页和顶栏切换）。① 公司池（官方登记或导入名单，本地筛选，已有客户名单排除）→ ② 在 LinkedIn 上找首要联系人（找不到的可勾选网页补充）→ ③ persona + 导入的外联模板 + 导出。
// 数据都在 Python 那边；公司池单独 get_pool() 取（上千家，不随轮询传）。筛选全在本地做。

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const api = () => window.pywebview.api;

let S = null;       // get_state()
let POOL = [];      // 公司池
let pollTimer = null;
let shown = 200;
let PICKED = new Set();     // ① 里勾选的公司
let NF_PICKED = new Set();  // ② 里勾选要网页补充的
let EXCL = new Set();       // 已有客户（排除）
let CL = null;              // 已有客户名单
const F = { divisions: null, sizes: null, arr: new Set(), hq: false, q: "", sort: "default" };

const CHECK = {
  verified: ["✓ Source checked", "b-verified"], manual: ["✎ Manual", "b-manual"],
  unverified: ["~ Source mismatch", "b-unverified"], missing: ["— No source", "b-missing"],
};

function uiLabel(s) { return `<span data-i18n="${esc(s)}">${esc(I18n.t(s))}</span>`; }

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
const badge = (check) => { const [t, c] = CHECK[check] || CHECK.missing; return `<span class="badge ${c}">${uiLabel(t)}</span>`; };
const srcLink = (url, label = "Source") => url ? `<button type="button" class="link src" data-url="${esc(url)}" title="${esc(url)}">${esc(label)}</button>` : "";
const clone = (o) => JSON.parse(JSON.stringify(o));
function debounce(fn, ms) { let t = null; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
function toast(msg, ms = 3500) {
  const t = $("#toast"); I18n.text(t, msg); t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => { t.hidden = true; }, ms);
}
function norm(s) {
  return String(s || "").normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
}
function titleCase(s) { return String(s || "").toLowerCase().replace(/(^|[\s\-'(])([a-zà-ÿ])/g, (m, a, b) => a + b.toUpperCase()); }
function primary(a) { return (a.contacts || [])[a.primary_contact ?? -1] || {}; }
function liBadge(ct) {
  const li = ct.linkedin;
  if (li && li.status === "current") {
    const tip = `Current on LinkedIn (checked ${li.checked_at || "?"})${li.evidence ? `\n${li.evidence}` : ""}`;
    return `<span class="badge b-verified" title="${esc(tip)}"><span data-i18n=&#10003;&#32;Current>✓ Current</span></span>`;
  }
  if (ct.confirmed) return `<span class="badge b-manual"><span data-i18n=&#9998;&#32;Confirmed&#32;by&#32;you>✎ Confirmed by you</span></span>`;
  return `<span class="badge b-missing"><span data-i18n=Not&#32;checked&#32;on&#32;LinkedIn>Not checked on LinkedIn</span></span>`;
}
function replacedNote(a, ct) {
  if (!ct.replaces) return "";
  const old = (a.contacts || []).find((x) => x.name === ct.replaces) || {};
  const why = { left: "has left", not_found: "not found on LinkedIn", unclear: "current role unclear" }[(old.linkedin || {}).status] || "not confirmed as current";
  return `<div class="li-ev" title="Previous contact ${esc(why)}">↻ Replaces ${esc(ct.replaces)}</div>`;
}
// 后台任务按 label 区分（和 api.py 的 _start 标签一致）
const PULL_LABEL = "Pull company pool";
const DRAFT_LABEL = "Draft brand from website";
const isLeadJob = (j) => j.label.endsWith("(AI)");
const accounts = () => (S && S.campaign ? S.campaign.accounts : {});
const target = () => S.settings.target;

// ---------------- 启动 ----------------

window.addEventListener("pywebviewready", async () => {
  await initPreferences();
  bind();
  S = await api().get_state();
  POOL = await api().get_pool();
  resetFilters();
  renderAll();
  await loadClients();
  if (S.job && S.job.running) { $("#jobbar").hidden = false; startPolling(); }
  await loadTemplates();
  await loadLeads();
  renderBrand();
  if (S.demo || !S.brand.offer) showTab("brand");
});

// 窄窗口下表格改成上下排列（style.css），每格靠 data-label 显示列名
function labelTableCells() {
  $$(".tbl").forEach((table) => {
    const heads = [...table.querySelectorAll("thead th")].map((th) => th.textContent.trim());
    table.querySelectorAll("tbody td").forEach((td) => {
      const label = td.hasAttribute("colspan") ? "" : heads[td.cellIndex] || "";
      if (td.dataset.label !== label) td.dataset.label = label;
    });
  });
}
new MutationObserver(() => requestAnimationFrame(labelTableCells)).observe(document.querySelector("main"), { childList: true, subtree: true });

function showTab(name) {
  $$("#tabs button").forEach((x) => x.classList.toggle("active", x.dataset.tab === name));
  $$(".tab").forEach((p) => { p.hidden = p.dataset.panel !== name; });
  renderDemoGuide(name);
  requestAnimationFrame(() => { $("main").scrollTop = 0; });
}

// 换品牌后所有数据都要重取
async function reloadBrand() {
  BR_DRAFT = null;
  PICKED.clear(); NF_PICKED.clear();
  LD_OPEN.clear();
  $("#jobbar").hidden = true;
  CRITERIA.forEach(([sel]) => { delete $(sel).dataset.saved; });   // 没保存的改动不带到别的品牌
  await refresh({ pool: true });
  await loadTemplates();
  await loadLeads();
  renderBrand();
  if (!S.brand.offer) showTab("brand");
}

// ---------------- 品牌 ----------------

const BR_TEXT = { name: "#br-name", website: "#br-website", offer: "#br-offer" };
let BR_DRAFT = null;   // AI 起草里不在表单上的字段（叫法、触发事件、标准等），点 Save 时一起存

function fillBrand(b) {
  Object.entries(BR_TEXT).forEach(([k, sel]) => { if (b[k] !== undefined) $(sel).value = b[k]; });
  if (b.facts) { $("#br-facts").innerHTML = ""; b.facts.forEach(addFactRow); }
}

// 事实的编号（S1…）只给 AI 和标准引用用，页面上不显示；留在行上，删改别的行时编号不变
function addFactRow(f = {}) {
  const row = document.createElement("div");
  row.className = "fact-row";
  row.dataset.id = f.id || "";
  row.innerHTML = `<textarea class="f-text" rows="1" spellcheck="false" placeholder="Fact" aria-label="Fact">${esc(f.text || "")}</textarea>
    <input class="f-url" type="text" spellcheck="false" placeholder="Source URL" aria-label="Source URL" value="${esc(f.url || "")}">
    <button type="button" class="del" title="Delete">✕</button>`;
  $(".del", row).addEventListener("click", () => row.remove());
  $("#br-facts").appendChild(row);
  return row;
}

function readFacts() {
  const rows = $$("#br-facts .fact-row").filter((r) => $(".f-text", r).value.trim());
  // 新事实取最大编号 + 1，不复用中间删掉的编号，免得标准里的引用指错
  let n = Math.max(0, ...rows.map((r) => Number((r.dataset.id || "").replace(/\D/g, "")) || 0));
  return rows.map((r) => {
    const id = r.dataset.id || `S${(n += 1)}`;
    return { id, text: $(".f-text", r).value.trim(), url: $(".f-url", r).value.trim() };
  });
}

function renderBrand() {
  fillBrand(S.brand);
  $("#br-sample").hidden = !S.brand.is_sample;
  $("#br-personas").value = "";
  $("#br-personas-wrap").hidden = true;
  BR_DRAFT = null;
}

function readBrand() {
  const b = {};
  Object.entries(BR_TEXT).forEach(([k, sel]) => { b[k] = $(sel).value.trim(); });
  b.facts = readFacts();
  return b;
}

function readPersonas() {
  return $("#br-personas").value.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
    const i = l.indexOf(":");
    return i > 0 ? { name: l.slice(0, i).trim(), titles: l.slice(i + 1).split(",").map((x) => x.trim()).filter(Boolean) } : { name: l, titles: [] };
  });
}

function applyDraft(d) {
  fillBrand(d.brand);
  BR_DRAFT = d.brand;
  $("#br-personas").value = d.personas.map((p) => `${p.name}: ${(p.titles || []).join(", ")}`).join("\n");
  $("#br-personas-wrap").hidden = !d.personas.length;
  showTab("brand");
  toast("Draft filled in. Review it, then press Save.", 8000);
}

function bindBrand() {
  $("#brand-select").addEventListener("change", async (e) => {
    const r = await api().switch_brand(e.target.value);
    if (!r.ok) { toast(r.error, 5000); e.target.value = S.brand.id; return; }
    await reloadBrand();
  });
  $("#new-brand").addEventListener("click", () => {
    $("#new-brand-box").hidden = false;
    $("#new-brand-name").focus();
  });
  $("#new-brand-go").addEventListener("click", async () => {
    const r = await api().create_brand($("#new-brand-name").value);
    if (!r.ok) { toast(r.error, 5000); return; }
    $("#new-brand-name").value = "";
    $("#new-brand-box").hidden = true;
    await reloadBrand();
    toast("Brand created");
  });
  $("#new-brand-cancel").addEventListener("click", () => { $("#new-brand-box").hidden = true; });
  $("#br-save").addEventListener("click", async () => {
    const drafted = !!BR_DRAFT;
    const r = await api().save_brand({ ...BR_DRAFT, ...readBrand() }, readPersonas());
    if (!r.ok) { toast(r.error, 5000); return; }
    S = await api().get_state();
    renderTop();
    renderBrand();
    await loadTemplates();
    await loadLeads();
    toast(drafted ? "Saved. Check the criteria in ④." : "Saved");
  });
  $("#br-add-fact").addEventListener("click", () => $(".f-text", addFactRow()).focus());
  $("#br-draft").addEventListener("click", () => startJob(api().start_brand_draft($("#br-website").value)));
}

async function refresh({ pool = false } = {}) {
  S = await api().get_state();
  if (pool) { POOL = await api().get_pool(); resetFilters(); PICKED.clear(); NF_PICKED.clear(); await loadClients(); }
  renderAll();
}

function renderAll() {
  renderTop(); renderPull(); renderFilters(); renderPool(); renderContacts(); renderOutreach(); renderJob(S.job);
}

function bind() {
  const demoAction = async (action) => {
    const result = await action();
    if (!result.ok) { toast(result.error); return; }
    await reloadBrand();
    showTab("brand");
  };
  $("#demo-open").addEventListener("click", () => demoAction(() => api().enter_demo()));
  $("#demo-reset").addEventListener("click", () => {
    if (confirm(I18n.t("Restore the original collected results? Edits to this research example will be replaced; your other brands will be kept."))) demoAction(() => api().reset_demo());
  });
  $("#demo-leave").addEventListener("click", () => demoAction(() => api().leave_demo()));
  $("#demo-next").addEventListener("click", () => showTab($("#demo-next").dataset.next));
  $("#tabs").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-tab]");
    if (!b) return;
    showTab(b.dataset.tab);
  });
  bindBrand();
  $("#cols-btn").addEventListener("click", () => { $("#cols-pop").hidden = !$("#cols-pop").hidden; });
  document.addEventListener("click", (e) => {
    // 点「列」面板外面就关掉（面板内容会重画，所以按事件路径判断）
    if (!e.composedPath().some((n) => n.id === "cols-pop" || n.id === "cols-btn")) $("#cols-pop").hidden = true;
  });
  document.addEventListener("click", async (e) => {
    const u = e.target.closest("[data-url]");
    if (u) {
      e.preventDefault();
      api().open_url(u.dataset.url);
    }
  });
  $("#campaign-select").addEventListener("change", async (e) => { await api().open_campaign(e.target.value); await refresh({ pool: true }); });
  $("#new-campaign").addEventListener("click", async () => { await api().new_campaign(); await refresh({ pool: true }); toast("Created an empty campaign"); });

  $("#job-stop").addEventListener("click", () => api().stop_job());
  $("#job-toggle").addEventListener("click", () => { $("#job-log").hidden = !$("#job-log").hidden; });
  $("#job-close").addEventListener("click", () => { $("#jobbar").hidden = true; });

  // ① 拉取 + 筛选
  $("#pull").addEventListener("click", () => {
    const sizes = $$(".size").filter((x) => x.checked).map((x) => x.value);
    if (!sizes.length) { toast("Tick at least one employee range"); return; }
    const hasDone = Object.keys(accounts()).length > 0;
    if (hasDone && !confirm("This campaign already has contact searches. Pulling again starts a new campaign (the current one is kept). Continue?")) return;
    const list = (sel) => $(sel).value.split(",").map((x) => x.trim()).filter(Boolean);
    startJob(api().start_pull(sizes, $("#include-groups").checked, list("#pool-deps"), [...POOL_SECTIONS], list("#pool-excl")));
  });
  $("#pool-import").addEventListener("click", async () => {
    const path = await api().pick_pool_file();
    if (!path) return;
    const r = await api().import_pool(path);
    if (!r.ok) { toast(r.error, 5000); return; }
    await refresh({ pool: true });
    toast(`Read ${r.read}; added ${r.added}; the pool now has ${r.total}`, 5000);
  });
  $("#f-hq").addEventListener("change", (e) => { F.hq = e.target.checked; shown = 200; renderFilters(); renderPool(); });
  $("#f-q").addEventListener("input", debounce((e) => { F.q = norm(e.target.value); shown = 200; renderFilters(); renderPool(); }, 200));
  $("#f-sort").addEventListener("change", (e) => { F.sort = e.target.value; renderPool(); });
  $("#pool-more").addEventListener("click", () => { shown += 300; renderPool(); });

  // ① 已有客户名单 / 勾选
  $("#cl-import").addEventListener("click", async () => {
    const path = await api().pick_clients_file();
    if (path) await importClients(path, "");
  });
  $("#cl-toggle").addEventListener("click", () => { $("#cl-panel").hidden = !$("#cl-panel").hidden; });
  $("#cl-paste-go").addEventListener("click", async () => {
    const text = $("#cl-paste").value;
    if (!text.trim()) { toast("Paste a list first"); return; }
    await importClients("", text);
    $("#cl-paste").value = "";
  });
  $("#pick-page").addEventListener("change", (e) => {
    filteredPool().slice(0, shown).forEach((c) => { if (e.target.checked) PICKED.add(c.siren); else PICKED.delete(c.siren); });
    renderPool();
  });
  $("#pick-clear").addEventListener("click", () => { PICKED.clear(); renderPool(); });

  // ② 联系人（LinkedIn）
  $("#find").addEventListener("click", () => {
    const order = scopeOrder();
    if (!order.length) { toast("No companies to search: loosen the filters in ① or select companies"); return; }
    const mode = ($$("input[name=mode]").find((x) => x.checked) || {}).value || "target";
    startJob(api().start_find_linkedin(order, mode, Number($("#target").value) || 10,
      Number($("#batch").value) || 30, Number($("#li-pages").value) || 100));
  });
  $("#nf-all").addEventListener("change", (e) => {
    $$("#nf-body .nfp").forEach((x) => { x.checked = e.target.checked; if (x.checked) NF_PICKED.add(x.dataset.s); else NF_PICKED.delete(x.dataset.s); });
    renderNfPicked();
  });
  $("#web-enrich").addEventListener("click", () => {
    if (!NF_PICKED.size) { toast("Select the companies to fill in first"); return; }
    if (!confirm(`Fill in ${NF_PICKED.size} companies with web search, about $${(NF_PICKED.size * 0.27).toFixed(2)}. Continue?`)) return;
    startJob(api().start_web_enrich([...NF_PICKED]));
    NF_PICKED.clear();
  });
  $("#persona-new").addEventListener("click", async () => {
    const p = { id: newId(), name: "", titles: [], aliases: [], templates: [],
      active: { email1: "", followup: "", inmail: "", connect: "" }, dates: {} };
    TP.data.personas.push(p);
    await saveTP();
    const inp = $$("#roles .row .l").pop();
    if (inp) inp.focus();
  });
  // 使用说明（PLAYBOOK.md）：页面上不放大段说明
  $("#help").addEventListener("click", () => openGuide());
  $("#help-close").addEventListener("click", () => closeHelp());
  $("#help-modal").addEventListener("click", (e) => { if (e.target.id === "help-modal") closeHelp(); });
  document.addEventListener("keydown", (e) => {
    if ($("#help-modal").hidden) return;
    if (e.key === "Escape") closeHelp();
    else if (GUIDE.mode === "edit" && e.ctrlKey && e.key.toLowerCase() === "s") { e.preventDefault(); saveGuide(); }
  });
  // 自定义使用指南：存 data/guide，切到编辑框改 markdown
  $("#help-edit").addEventListener("click", async () => {
    const src = await api().get_playbook_source(I18n.language);
    GUIDE.original = src.text;
    $("#help-editor").value = src.text;
    setGuideMode("edit");
    $("#help-editor").focus();
  });
  $("#help-cancel").addEventListener("click", () => {
    if (guideDirty() && !confirm(I18n.t("Discard your changes to the guide?"))) return;
    setGuideMode("read");
  });
  $("#help-save").addEventListener("click", () => saveGuide());
  $("#help-reset").addEventListener("click", async () => {
    if (!confirm(I18n.t("Restore the default guide? Your edited version will be deleted."))) return;
    $("#help-body").innerHTML = await api().reset_playbook(I18n.language);
    GUIDE.custom = false;
    setGuideMode("read");
    toast("Default guide restored");
  });

  // ③ persona 与模板 / 导出
  bindOutreach();
  bindLeads();
  $("#export-xlsx").addEventListener("click", () => doExport(api().export_xlsx()));
  $("#export-md").addEventListener("click", () => doExport(api().export_md()));
  $("#open-exports").addEventListener("click", () => api().open_path(""));
}

// ---------------- 使用指南（可自定义） ----------------
// mode: none = 弹窗显示的不是指南（Prompt & output）；read / edit
const GUIDE = { mode: "none", custom: false, original: "" };

function setGuideMode(mode) {
  GUIDE.mode = mode;
  const editing = mode === "edit";
  $("#help-body").hidden = editing;
  $("#help-editor").hidden = !editing;
  $("#help-edit").hidden = mode !== "read";
  $("#help-reset").hidden = mode !== "read" || !GUIDE.custom;
  $("#help-save").hidden = !editing;
  $("#help-cancel").hidden = !editing;
  $("#help-close").hidden = editing;
}

function guideDirty() { return GUIDE.mode === "edit" && $("#help-editor").value !== GUIDE.original; }

async function openGuide() {
  I18n.text($("#help-title"), "Guide");
  const src = await api().get_playbook_source(I18n.language);
  GUIDE.custom = src.custom;
  $("#help-body").innerHTML = await api().get_playbook(I18n.language);
  setGuideMode("read");
  $("#help-modal").hidden = false;
  $("#help-body").scrollTop = 0;
}

async function saveGuide() {
  const text = $("#help-editor").value;
  try {
    $("#help-body").innerHTML = await api().save_playbook(I18n.language, text);
  } catch (e) { toast(String(e), 5000); return; }
  GUIDE.custom = true;
  setGuideMode("read");
  $("#help-body").scrollTop = 0;
  toast("Guide saved");
}

function closeHelp() {
  if (guideDirty() && !confirm(I18n.t("Discard your changes to the guide?"))) return;
  if (GUIDE.mode === "edit") setGuideMode("read");
  $("#help-modal").hidden = true;
}

// ---------------- 后台任务 ----------------

async function startJob(promise) {
  const r = await promise;
  if (!r.ok) { toast(r.error, 5000); return; }
  $("#jobbar").hidden = false; $("#job-log").hidden = false;
  startPolling();
}

function startPolling() {
  clearInterval(pollTimer);
  let lastDone = -1;
  pollTimer = setInterval(async () => {
    const j = await api().get_job();
    renderJob(j);
    if (!j) { clearInterval(pollTimer); return; }
    if (j.running && j.done !== lastDone && j.label !== PULL_LABEL) {
      lastDone = j.done;
      S = await api().get_state();
      renderTop(); renderContacts(); renderPool();
      if (isLeadJob(j)) loadLeads();
    }
    if (!j.running) {
      clearInterval(pollTimer);
      await refresh({ pool: j.label === PULL_LABEL });
      if (isLeadJob(j)) await loadLeads();
      if (j.label === DRAFT_LABEL && j.result && j.result.draft) { applyDraft(j.result.draft); return; }
      if (j.error) toast("Error: " + j.error, 6000);
      else if (j.result && j.result.summary) toast(j.result.summary, 8000);
      else toast(`"${j.label}" finished`);
    }
  }, 1000);
}

function renderJob(j) {
  if (!j) return;
  I18n.text($("#job-label"), j.label + (j.running ? (j.cancelling ? " (stopping)" : "…") : (j.error ? " (error)" : " (done)")));
  $("#job-progress").style.width = (j.total ? Math.min(100, Math.round((100 * j.done) / j.total)) : 0) + "%";
  I18n.text($("#job-count"), `${j.done}/${j.total} · ${j.elapsed}s`);
  $("#job-stop").hidden = !j.running;
  $("#job-close").hidden = j.running;
  const log = $("#job-log");
  log.textContent = j.log.join("\n");
  log.scrollTop = log.scrollHeight;
  $$("#pull, #find, #web-enrich, #ld-enrich, #ld-assess, #ld-contacts, #ld-save-criteria, #br-save, #br-draft, #brand-select, #new-brand").forEach((b) => { b.disabled = j.running; });
}

// ---------------- 顶栏 ----------------

// campaign id 20261010_010720 → 2026-10-10 01:07
const campaignDate = (id) => { const m = /^(\d{4})(\d\d)(\d\d)_(\d\d)(\d\d)/.exec(id); return m ? `${m[1]}-${m[2]}-${m[3]} ${m[4]}:${m[5]}` : id; };
const fmt = (k) => Number(k || 0).toLocaleString("en-US");

function renderTop() {
  $("#brand-select").innerHTML = S.brands.map((b) => `<option value="${esc(b.id)}">${esc(b.name)}</option>`).join("");
  $("#brand-select").value = S.brand.id;
  const sel = $("#campaign-select");
  const items = S.campaigns.slice();
  if (!items.some((c) => c.id === S.campaign.id)) items.unshift({ id: S.campaign.id, pool: 0, complete: 0 });
  sel.innerHTML = items.map((c) => `<option value="${esc(c.id)}" title="Pool ${c.pool} · with a contact ${c.complete}">${esc(campaignDate(c.id))}</option>`).join("");
  sel.value = S.campaign.id;
  $("#nokey").hidden = !!S.has_key || !!S.demo;
  $("#demo-banner").hidden = !S.demo;
  $("#demo-open").hidden = !!S.demo;
  I18n.text($("#clients-heading"), S.demo ? "Illustrative exclusions (no customer claim)" : "Existing clients (excluded)");
  renderDemoGuide();
}

const DEMO_STEPS = {
  brand: ["Review the brand facts collected from Manutan's public website. This independent product example does not represent Manutan or claim customer relationships.", "pool", "Explore Company pool"],
  pool: ["Filter the actual French registry results by industry, size and district. The researched shortlist is also included. Pull company pool performs a new registry query, not a replay.", "contacts", "Explore Contacts (LinkedIn)"],
  contacts: ["These business roles were found through public web research. Source links open the actual pages; they were not verified through a logged-in LinkedIn session. Missing roles remain unresolved.", "leads", "Explore Lead prioritisation"],
  leads: ["Open a company to inspect sourced facts, information gaps, actual search records and model judgements. Assessment was run on the collected evidence. A new assessment requires your API key.", "sequence", "Explore Outreach & export"],
  sequence: ["Review illustrative outreach drafts filled with collected company and contact details. Templates are examples, not company statements, and no messages have been sent. Exports retain source links and the snapshot notice.", "brand", "Back to Brand"]
};
function renderDemoGuide(name) {
  if (!S || !S.demo) return;
  I18n.text($("#demo-captured"), `Collected: ${S.demo_info?.captured_at || ""}`);
  const tab = name || $("#tabs button.active")?.dataset.tab || "brand";
  const [text, next, label] = DEMO_STEPS[tab];
  I18n.text($("#demo-context"), text);
  I18n.text($("#demo-next"), label);
  $("#demo-next").dataset.next = next;
}

// ---------------- ① 公司池 ----------------

let POOL_SECTIONS = new Set();

function renderPull() {
  const s = S.settings, o = S.pool_options;
  if (!$(".size") || $("#size-opts").dataset.brand !== S.brand.id) {
    $("#size-opts").dataset.brand = S.brand.id;
    $("#size-opts").innerHTML = o.sizes.map(([k, v]) => `<label class="check"><input type="checkbox" class="size" value="${esc(k)}"> ${esc(v)}</label>`).join("");
    $$(".size").forEach((x) => { x.checked = s.size_codes.includes(x.value); });
    $("#pool-deps").value = (s.departments || []).join(", ");
    $("#pool-excl").value = (s.excluded_divisions || []).join(", ");
    POOL_SECTIONS = new Set(s.sections || []);
  }
  const box = $("#pool-sections");
  box.innerHTML = "";
  Object.entries(o.sections).forEach(([k, v]) => {
    const b = document.createElement("span");
    b.className = "chip" + (POOL_SECTIONS.has(k) ? " on" : "");
    I18n.text(b, v);
    b.addEventListener("click", () => { if (POOL_SECTIONS.has(k)) POOL_SECTIONS.delete(k); else POOL_SECTIONS.add(k); renderPull(); });
    box.appendChild(b);
  });
  $("#include-groups").checked = !!s.include_groups;
  const p = S.campaign.pull;
  const info = $("#pull-info");
  I18n.text(info, p ? `Last update ${String(p.pulled_at).slice(0, 10)} · ${fmt(p.kept)} companies${p.imported ? ` · ${fmt(p.imported)} imported` : ""}${p.complete_pull ? "" : " · incomplete"}` : "");
  info.title = p && p.total_api ? `${fmt(p.total_api)} companies in the register match; after removing those without an address in ${o.area} and the excluded divisions, ${fmt(p.kept)} remain.` : "";
}

async function loadClients() {
  CL = await api().get_clients_list();
  renderClients();
}

function renderClients() {
  if (!CL) return;
  const cc = $("#cl-count");
  const nx = (S.campaign.excluded || []).length;
  I18n.text(cc, `${CL.items.length} on the list · ${nx} in this pool`);
  cc.title = `${nx} of the ${CL.items.length} clients are in this company pool and are left out of it; the rest were never in it (other size, location or sector)`;
  $("#cl-list").innerHTML = CL.items.map((x, i) => `
    <div class="cl-item"><span>${esc(x.name)}${x.siren ? ` <span class="muted small">SIREN ${esc(x.siren)}</span>` : ""}</span>
      <span class="muted small">${esc(x.source || "")}</span><button type="button" class="del" data-i="${i}" title="Remove from list">✕</button></div>`).join("")
    || '<p class="muted small"><span data-i18n=The&#32;list&#32;is&#32;empty>The list is empty</span></p>';
  $$("#cl-list .del").forEach((b) => b.addEventListener("click", async () => {
    CL = await api().remove_client(Number(b.dataset.i));
    S = await api().get_state();
    renderClients(); renderFilters(); renderPool(); renderContacts();
  }));
}

async function importClients(path, text) {
  const mode = ($$("input[name=cl-mode]").find((x) => x.checked) || {}).value || "append";
  if (mode === "replace" && !confirm("Replace the whole list? Every company on it now will be replaced.")) return;
  const r = await api().import_clients(path || "", text || "", mode);
  if (!r.ok) { toast(r.error, 5000); return; }
  S = await api().get_state();
  await loadClients();
  renderFilters(); renderPool(); renderContacts();
  toast(`Read ${r.read}; the list now has ${r.total}, ${r.excluded} excluded from the pool`, 5000);
}

function resetFilters() {
  F.divisions = new Set(POOL.map((c) => c.division));
  F.sizes = new Set(POOL.map((c) => c.size_code));
  F.arr = new Set(); F.hq = false; F.q = ""; shown = 200;
  $("#f-hq").checked = false; $("#f-q").value = "";
}

function isExcluded(c) { return EXCL.has(c.siren); }

function filteredPool({ ignore = "" } = {}) {
  let out = POOL.filter((c) =>
    (ignore === "div" || F.divisions.has(c.division)) &&
    (ignore === "size" || F.sizes.has(c.size_code)) &&
    (ignore === "arr" || !F.arr.size || F.arr.has(c.arrondissement)) &&
    (!F.hq || c.hq_in_area) &&
    (!F.q || norm(c.name).includes(F.q)) && !isExcluded(c));
  if (F.sort === "size") {
    const r = Object.fromEntries(S.pool_options.sizes.map(([k], i) => [k, -i]));
    out = out.slice().sort((a, b) => (r[a.size_code] ?? 9) - (r[b.size_code] ?? 9) || a.name.localeCompare(b.name));
  } else if (F.sort === "name") {
    out = out.slice().sort((a, b) => a.name.localeCompare(b.name));
  }
  return out;
}

function chipGroup(el, items, set, onChange) {
  el.innerHTML = "";
  items.forEach(([value, label, n]) => {
    const b = document.createElement("span");
    b.className = "chip" + (set.has(value) ? " on" : "");
    b.innerHTML = `${uiLabel(label)} <span class="n">${n}</span>`;
    b.addEventListener("click", () => { if (set.has(value)) set.delete(value); else set.add(value); onChange(); });
    el.appendChild(b);
  });
}

function renderFilters() {
  EXCL = new Set(S.campaign.excluded || []);
  $("#filter-card").hidden = POOL.length === 0;
  if (!POOL.length) return;
  const changed = () => { shown = 200; renderFilters(); renderPool(); renderScope(); };
  const count = (list, key) => list.reduce((m, c) => (m[c[key]] = (m[c[key]] || 0) + 1, m), {});

  const byDiv = count(filteredPool({ ignore: "div" }), "division");
  const divs = [...new Set(POOL.map((c) => c.division))].sort();
  const label = Object.fromEntries(POOL.map((c) => [c.division, c.division_label]));
  chipGroup($("#f-divisions"), divs.map((d) => [d, label[d], byDiv[d] || 0]), F.divisions, changed);

  const bySize = count(filteredPool({ ignore: "size" }), "size_code");
  const sizes = [...new Set(POOL.map((c) => c.size_code))].sort();
  const sl = Object.fromEntries(POOL.map((c) => [c.size_code, c.size_label]));
  chipGroup($("#f-sizes"), sizes.map((s) => [s, sl[s], bySize[s] || 0]), F.sizes, changed);

  const byArr = count(filteredPool({ ignore: "arr" }), "arrondissement");
  const arrs = [...new Set(POOL.map((c) => c.arrondissement))].filter(Boolean).sort((a, b) => a - b);
  $("#f-arr").closest(".filter-row").hidden = !arrs.length;
  chipGroup($("#f-arr"), arrs.map((a) => [a, a + "e", byArr[a] || 0]), F.arr, changed);

  const nx = POOL.filter(isExcluded).length;
  const fc = $("#filtered-count");
  I18n.text(fc, `${fmt(filteredPool().length)} / ${fmt(POOL.length)}` + (nx ? ` · ${nx} existing clients left out` : ""));
  fc.title = nx ? "Existing clients (see the card above) are never shown or searched" : "";
}

function contactCell(siren) {
  const a = accounts()[siren];
  if (!a) return '<span class="muted small"><span data-i18n=Not&#32;searched>Not searched</span></span>';
  if (a.removed) return '<span class="badge b-missing"><span data-i18n=Removed>Removed</span></span>';
  if (a.status === "client") return `<span class="badge b-missing">Existing client (${esc(a.client_match)})</span>`;
  if (a.status === "complete") {
    const ct = primary(a);
    const li = ct.check === "linkedin";
    return `<div class="small"><b>${esc(ct.name)}</b> · ${esc(ct.title)}</div><span class="badge ${li ? "b-verified" : "b-manual"}">${li ? "LinkedIn" : "Web"}</span>`;
  }
  if (a.status === "error") return '<span class="badge b-bad"><span data-i18n=Error>Error</span></span>';
  return `<span class="badge b-unverified" title="${a.web ? "Not found on LinkedIn or the web" : "Not found on LinkedIn"}"><span data-i18n=&#10007;&#32;Not&#32;found>✗ Not found</span></span>`;
}

function companyName(name) {
  const value = esc(name);
  return String(name || "").length > 65
    ? `<details class="cell-expand"><summary title="${value}"><span class="co-name">${value}</span></summary></details>`
    : `<div class="co-name">${value}</div>`;
}

function renderPool() {
  const list = filteredPool();
  $("#pool-table").hidden = POOL.length === 0;
  $("#pool-empty").hidden = POOL.length > 0;
  $("#pick-row").hidden = POOL.length === 0;
  const page = list.slice(0, shown);
  $("#pool-body").innerHTML = page.map((c, i) => `
    <tr><td><input type="checkbox" class="pk" data-s="${esc(c.siren)}" ${PICKED.has(c.siren) ? "checked" : ""}></td>
      <td class="num">${i + 1}</td>
      <td>${companyName(titleCase(c.name))}<div class="small muted">${c.imported ? "Imported" : `SIREN ${esc(c.siren)}`}${c.hq_in_area ? "" : " · head office outside the target area"}</div></td>
      <td>${esc(c.size_label)}</td>
      <td class="small">${esc(titleCase(c.site_address))}</td>
      <td class="small">${esc(c.division_label)}</td>
      <td>${contactCell(c.siren)}</td></tr>`).join("");
  $$("#pool-body .pk").forEach((x) => x.addEventListener("change", () => {
    if (x.checked) PICKED.add(x.dataset.s); else PICKED.delete(x.dataset.s);
    renderPickCount();
  }));
  $("#pick-page").checked = page.length > 0 && page.every((c) => PICKED.has(c.siren));
  $("#pool-more").hidden = list.length <= shown;
  I18n.text($("#pool-more"), `Show more (${list.length - shown} left)`);
  renderPickCount();
}

function renderPickCount() {
  I18n.text($("#pick-count"), PICKED.size ? `${PICKED.size} selected` : "None selected");
  renderScope();
}

// ---------------- ② 联系人（LinkedIn） ----------------

function poolOf(siren) { return POOL.find((c) => c.siren === siren) || {}; }

function scopeOrder() {
  const scope = ($$("input[name=scope]").find((x) => x.checked) || {}).value || "filtered";
  if (scope === "picked") {
    const order = new Map(POOL.map((c, i) => [c.siren, i]));
    return [...PICKED].filter((s) => !EXCL.has(s)).sort((a, b) => (order.get(a) ?? 0) - (order.get(b) ?? 0));
  }
  return filteredPool().map((c) => c.siren);
}

// 上一轮的一行短总结（完整总结 + 建议放 title）
function shortReport(r) {
  const at = String(r.at || "").slice(5, 16);
  const parts = r.channel === "web" ? [`Last web fill-in ${at}`, `${r.tried} searched`, `${r.found} found`]
    : [`Last run ${at}`, `searched ${r.tried}`, `found ${r.found}`, `not found ${r.no_contact}`];
  if (r.errors) parts.push(`${r.errors} error${r.errors > 1 ? "s" : ""}`);
  if (r.stopped) parts.push(`stopped: ${r.stopped}`);
  return parts.join(" · ");
}

function renderScope() {
  const unchecked = (list) => list.filter((s) => { const a = accounts()[s]; return !a || a.status === "error"; }).length;
  const filt = filteredPool().map((c) => c.siren);
  const sf = $("#scope-filtered");
  I18n.text(sf, `(${fmt(unchecked(filt))} unsearched)`);
  sf.title = `${fmt(filt.length)} companies after the filters in ①`;
  I18n.text($("#scope-picked"), `(${PICKED.size})`);
}

function renderContacts() {
  const reps = S.campaign.reports || [];
  const last = reps[reps.length - 1];
  const rp = $("#last-report");
  rp.hidden = !last;
  if (last) {
    I18n.text(rp, shortReport(last));
    rp.title = last.summary || "";
    rp.className = "report" + (last.missing > 0 || last.stopped ? " bad" : "");
  }
  const s = S.settings;
  $$("input[name=mode]").forEach((x) => { x.checked = x.value === (s.find_mode || "target"); });
  $("#target").value = s.target;
  $("#batch").value = s.batch_size || 30;
  $("#li-pages").value = s.linkedin_max_pages || 100;
  renderScope();
  renderPersonas();

  const order = new Map(POOL.map((c, i) => [c.siren, i]));
  const all = Object.values(accounts()).sort((a, b) => (order.get(a.siren) ?? 1e9) - (order.get(b.siren) ?? 1e9));
  const done = all.filter((a) => a.status === "complete" && !a.removed);
  const nf = all.filter((a) => !(a.status === "complete" && !a.removed) && a.status !== "client");
  I18n.text($("#done-count"), `${done.length}`);
  $("#done-empty").hidden = done.length > 0;
  const cols = doneCols();
  const widths = {size: 100, address: 200, industry: 160, website: 150, hq: 160, sites: 80, siren: 110, source: 120};
  const columnWidths = [44, 220, ...cols.map(k => widths[k] || 140), 280, 88];
  // 按比例分配，表格跟着窗口宽度收缩，不靠横向滚动
  const totalWidth = columnWidths.reduce((sum, width) => sum + width, 0);
  $("#done-columns").innerHTML = columnWidths.map(width => `<col style="width:${(100 * width / totalWidth).toFixed(2)}%">`).join("");
  $("#done-head").innerHTML = `<tr><th>#</th><th><span data-i18n=Company>Company</span></th>${cols.map((k) => `<th><span data-i18n="${esc(DONE_COLS[k].label)}">${DONE_COLS[k].label}</span></th>`).join("")}<th><span data-i18n=Contact>Contact</span></th><th></th></tr>`;
  renderColsPop();
  const body = $("#done-body");
  body.innerHTML = "";
  done.forEach((a, i) => {
    const c = poolOf(a.siren), ct = primary(a);
    const alts = (a.contacts || []).map((x, j) => [x, j]).filter(([x, j]) => j !== a.primary_contact && x.name
      && !(x.linkedin && ["left", "not_found"].includes(x.linkedin.status)));
    const others = alts.length ? `<div class="alts">Also found: ${alts.map(([x, j]) =>
      `<span class="alt">${(x.linkedin && x.linkedin.url) || x.source_url ? srcLink((x.linkedin && x.linkedin.url) || x.source_url, x.name) : esc(x.name)}
        · ${esc(x.title)} <button type="button" class="link pick" data-j="${j}"><span data-i18n=Make&#32;primary>Make primary</span></button></span>`).join("")}</div>` : "";
    const viaLi = ct.check === "linkedin";
    const name = a.company_li || a.display_name, reg = titleCase((c.name || "").split(" (")[0]);
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="num">${i + 1}</td>
      <td>${companyName(name)}${reg && coKey(reg) !== coKey(name) ? `<div class="small muted" title="Official registered name">${esc(reg)}</div>` : ""}</td>
      ${cols.map((k) => `<td${DONE_COLS[k].cls ? ` class="${DONE_COLS[k].cls}"` : ""}>${DONE_COLS[k].cell(a, c, ct)}</td>`).join("")}
      <td><b ${ct.abbreviated ? 'title="LinkedIn only shows the initial of the last name"' : ""}>${esc(ct.name)}</b><div class="small">${esc(ct.title)}${personaLabel(a, ct)}</div>
        <div>${liBadge(ct)} ${srcLink(ct.source_url, viaLi ? "Profile" : "Source")}</div>
${replacedNote(a, ct)}${others}</td>
      <td><button type="button" class="ghost small-btn rm" title="Removed companies no longer count as having a contact"><span data-i18n=Remove>Remove</span></button></td>`;
    $$(".pick", tr).forEach((b) => b.addEventListener("click", async () => {
      S = await api().update_contact(a.siren, { primary: Number(b.dataset.j) });
      renderAll();
      toast(`Primary contact for ${a.display_name} is now ${a.contacts[Number(b.dataset.j)].name}`);
    }));
    $(".rm", tr).addEventListener("click", async () => { S = await api().remove_account(a.siren, true); renderAll(); toast(`Removed ${a.display_name}`); });
    body.appendChild(tr);
  });

  $("#nf-card").hidden = nf.length === 0;
  I18n.text($("#nf-count"), `${nf.length}`);
  const tb = $("#nf-body");
  tb.innerHTML = "";
  nf.forEach((a) => {
    const c = poolOf(a.siren);
    const ls = a.linkedin_search;
    let result;
    if (a.removed) result = "Removed by you";
    else if (a.status === "error") result = `Error: ${esc(a.error)}`;
    else {
      result = !ls ? `<span title="Only searched on the web before"><span data-i18n=Not&#32;searched&#32;yet>Not searched yet</span></span>`
        : ls.status === "unsearchable" ? `<span title="Registered name too short or too long to search on LinkedIn; try web fill-in"><span data-i18n=Name&#32;not&#32;searchable>Name not searchable</span></span>`
        : `<span title="Searched: ${esc((ls.queries || []).join("; "))}"><span data-i18n=No&#32;one&#32;in&#32;a&#32;target&#32;role>No one in a target role</span></span>`;
      if (a.web) result += `<br><span${a.linkedin_result === "left" ? ' title="The person found on the web has left, per LinkedIn"' : ""}><span data-i18n=Not&#32;on&#32;the&#32;web&#32;either>Not on the web either</span></span>`;
    }
    const canWeb = !a.removed && a.status !== "error";
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${canWeb ? `<input type="checkbox" class="nfp" data-s="${esc(a.siren)}" ${NF_PICKED.has(a.siren) ? "checked" : ""}>` : ""}</td>
      <td>${companyName(a.display_name || titleCase(c.name))}<div class="small muted">${esc(c.size_label || "")} employees · ${esc(titleCase(c.site_address || ""))}</div></td>
      <td class="small">${result}</td>
      <td><div class="contact-edit"><input type="text" class="nn" placeholder="Full name"><input type="text" class="nt" placeholder="Job title"><button type="button" class="ghost small-btn add"><span data-i18n=Save>Save</span></button></div></td>
      <td>${a.removed ? '<button type="button" class="ghost small-btn back"><span data-i18n=Restore>Restore</span></button>' : ""}</td>`;
    const cb = $(".nfp", tr);
    if (cb) cb.addEventListener("change", () => { if (cb.checked) NF_PICKED.add(a.siren); else NF_PICKED.delete(a.siren); renderNfPicked(); });
    const back = $(".back", tr);
    if (back) back.addEventListener("click", async () => { S = await api().remove_account(a.siren, false); renderAll(); });
    $(".add", tr).addEventListener("click", async () => {
      const name = $(".nn", tr).value.trim(), title = $(".nt", tr).value.trim();
      if (!name || !title) { toast("Enter both a name and a job title"); return; }
      S = await api().update_contact(a.siren, { index: -1, name, title });
      if (a.removed) S = await api().remove_account(a.siren, false);
      renderAll();
    });
    tb.appendChild(tr);
  });
  renderNfPicked();
}

// ②「有联系人」表的可选列（公司 / 联系人固定）；显示哪些、什么顺序存 settings.done_columns
const SITE = (u) => u.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
const DONE_COLS = {
  size: { label: "Employees", cell: (a, c) => esc(c.size_label || "") },
  address: { label: "Location", cls: "small", cell: (a, c) => esc(titleCase(c.site_address || "")) },
  industry: { label: "Industry", cls: "small", cell: (a, c) => `<span title="NAF ${esc(c.naf || "")}">${esc(c.division_label || "")}</span>` },
  website: { label: "Website", cls: "small", cell: (a) => (a.website ? srcLink(a.website, SITE(a.website)) : "") },
  hq: { label: "Head office", cls: "small", cell: (a, c) => (c.hq_in_area ? '<span class="muted"><span data-i18n=In&#32;the&#32;target&#32;area>In the target area</span></span>' : esc(titleCase(c.hq_address || ""))) },
  sites: { label: "Sites", cls: "num", cell: (a, c) => esc(c.sites ?? "") },
  siren: { label: "SIREN", cls: "small", cell: (a) => (/^\d{9}$/.test(a.siren) ? esc(a.siren) : "") },
  source: {
    label: "Found via", cls: "small",
    cell: (a, c, ct) => esc({ linkedin: "LinkedIn", "web+linkedin": "Web → LinkedIn", web: "Web", manual: "Manual" }[a.source]
      || (ct.check === "linkedin" ? "LinkedIn" : "Web")),
  },
};

function doneCols() { return (S.settings.done_columns || []).filter((k) => DONE_COLS[k]); }

// 比较公司名：忽略大小写、重音、公司形式、标点（Matera = MATERA SAS，不重复显示登记名）
function coKey(s) {
  return String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
    .replace(/\b(sas|sasu|sa|sarl|eurl|snc|se|sca|scs)\b/g, "").replace(/[^a-z0-9]/g, "");
}

async function saveDoneCols(cols) {
  S.settings = await api().save_settings({ ...S.settings, done_columns: cols });
  renderContacts();
}

function renderColsPop() {
  const on = doneCols(), off = Object.keys(DONE_COLS).filter((k) => !on.includes(k));
  const pop = $("#cols-pop");
  pop.innerHTML = on.map((k, i) => `<label><input type="checkbox" checked data-k="${k}"><span class="col-name"><span data-i18n="${esc(DONE_COLS[k].label)}">${DONE_COLS[k].label}</span></span>
      <button type="button" class="link up" data-i="${i}" ${i === 0 ? "disabled" : ""}>↑</button><button type="button" class="link down" data-i="${i}" ${i === on.length - 1 ? "disabled" : ""}>↓</button></label>`).join("")
    + (on.length && off.length ? "<hr>" : "")
    + off.map((k) => `<label><input type="checkbox" data-k="${k}"><span class="col-name"><span data-i18n="${esc(DONE_COLS[k].label)}">${DONE_COLS[k].label}</span></span></label>`).join("");
  $$("input", pop).forEach((x) => x.addEventListener("change", () =>
    saveDoneCols(x.checked ? [...on, x.dataset.k] : on.filter((k) => k !== x.dataset.k))));
  $$(".up, .down", pop).forEach((b) => b.addEventListener("click", (e) => {
    e.preventDefault();
    const i = Number(b.dataset.i), j = i + (b.classList.contains("up") ? -1 : 1), next = [...on];
    [next[i], next[j]] = [next[j], next[i]];
    saveDoneCols(next);
  }));
}

function renderNfPicked() {
  I18n.text($("#nf-picked"), NF_PICKED.size ? `${NF_PICKED.size} selected · ≈ $${(NF_PICKED.size * 0.27).toFixed(2)}` : "");
}

// ② 的 persona：名称 + LinkedIn 关键词，从上到下 = 搜索优先级。③ 沿用（同一个 TP 对象，存 data/templates.json）
function renderPersonas() {
  const box = $("#roles");
  if (!TP) { box.innerHTML = ""; return; }
  const ps = TP.data.personas;
  box.innerHTML = "";
  ps.forEach((p, i) => {
    const row = document.createElement("div");
    row.className = "row role";
    const nokw = () => (p.titles || []).length ? "" : `<span class="badge b-missing" title="No keywords, so it is not searched"><span data-i18n=Not&#32;searched>Not searched</span></span>`;
    row.innerHTML = `
      <span class="small muted">${i + 1}.</span>
      <input type="text" class="l" value="${esc(p.name)}" placeholder="Name">
      <input type="text" class="t" value="${esc((p.titles || []).join(", "))}" placeholder="LinkedIn keywords, comma-separated">
      <span class="kw">${nokw()}</span>
      <span class="role-move"><button type="button" class="link up" title="Move up">↑</button><button type="button" class="link down" title="Move down">↓</button></span>
      <button type="button" class="del" title="Delete">✕</button>`;
    $(".l", row).addEventListener("input", (e) => { p.name = e.target.value; saveTPText(); renderTpList(); });
    $(".t", row).addEventListener("input", (e) => {
      p.titles = e.target.value.split(",").map((x) => x.trim()).filter(Boolean);
      $(".kw", row).innerHTML = nokw();
      saveTPText();
    });
    const move = async (j) => { ps.splice(j, 0, ps.splice(i, 1)[0]); await saveTP(); };
    $(".up", row).addEventListener("click", () => { if (i > 0) move(i - 1); });
    $(".down", row).addEventListener("click", () => { if (i < ps.length - 1) move(i + 1); });
    $(".del", row).addEventListener("click", async () => {
      const n = (p.templates || []).length;
      if (!confirm(`Delete "${p.name || "(untitled)"}"${n ? ` and its ${n} template${n > 1 ? "s" : ""}` : ""}?`)) return;
      TP.data.personas = ps.filter((x) => x !== p);
      await saveTP();
    });
    box.appendChild(row);
  });
}

// ---------------- ③ persona 与外联模板 / 导出 ----------------
// 模板在 Python 那边（app/templates.py，data/templates.json，全局）。改文字 → 防抖整体保存，只更新提醒 / 变量标签，
// 不重画输入框（不然光标会跳）；加删模板、换 persona、勾职位 → 立即保存并重画。

let TP = null;        // get_templates()：{data, custom_vars, checks, vars, builtin}
let CUR_P = "";       // 当前 persona id
let TPI = null;       // 导入候选 {cands, source}
// 每个 persona 4 个模板分两类；connect 一个模板两条消息（note = 加好友备注，body = 接受后的消息）
const TOUCHES = ["email1", "followup", "inmail", "connect"];
const GROUPS = [["Email", ["email1", "followup"]], ["LinkedIn", ["inmail", "connect"]]];
const TOUCH_TITLE = (t) => ({ email1: "Email 1", followup: "Follow-up email", inmail: "InMail",
  connect: "Connection request + after acceptance" }[t]);
const TOUCH_SHORT = { email1: "Email 1", followup: "Follow-up email", inmail: "InMail", connect: "Connection" };
// 导入时一段文字的类型（connect 的两条分开，导入时相邻的合成一个模板）
const PARTS = ["email1", "followup", "inmail", "connect_note", "connect_body"];
const PART_LABEL = { email1: "Email 1", followup: "Follow-up email", inmail: "InMail",
  connect_note: "Connection request", connect_body: "After acceptance" };
const HAS_SUBJECT = (t) => t !== "connect";
const GROUP_ICON = { Email: "✉", LinkedIn: "in" };
const groupsHtml = (fn) => GROUPS.map(([g, ts]) => `<div class="tgroup g-${g.toLowerCase()}">
  <div class="tgroup-title"><span class="gicon">${GROUP_ICON[g]}</span>${uiLabel(g)}</div>
  <div class="touches two">${ts.map(fn).join("")}</div></div>`).join("");
const newId = () => Math.random().toString(16).slice(2, 12);
const personaOf = (role) => (TP ? TP.data.personas.find((p) => p.id === role || (p.aliases || []).includes(role)) : null);
// 这家公司实际用的 persona：③ 里手动选的优先，否则按联系人被搜到时的 persona
const accPersona = (a, ct) => {
  const pid = (a.outreach_vars || {}).persona_id;
  return (pid && TP && TP.data.personas.find((p) => p.id === pid)) || personaOf(ct.role);
};
// ② 表格里的 persona：③ 手动选的标出来，免得看起来像按职位归错了类
const personaLabel = (a, ct) => {
  const p = accPersona(a, ct);
  if (!p) return "";
  const auto = personaOf(ct.role);
  if (p === auto) return ` · <span class="muted">${esc(p.name)}</span>`;
  return ` · <span class="muted" title="Chosen manually in ③; by job title it would be ${esc(auto ? auto.name : "unassigned")}">${esc(p.name)} (set in ③)</span>`;
};
const curPersona = () => (TP ? TP.data.personas.find((p) => p.id === CUR_P) : null);

async function loadTemplates() {
  TP = await api().get_templates();
  if (!curPersona()) CUR_P = TP.data.personas.length ? TP.data.personas[0].id : "";
  renderContacts();  // ② 联系人表里的 persona 名要等 TP 到了才有
  renderOutreach();
}

function bindOutreach() {
  $("#tp-import-open").addEventListener("click", () => { $("#tpi-card").hidden = false; $("#tpi-card").scrollIntoView({ behavior: "smooth" }); });
  $("#tpi-close").addEventListener("click", () => { $("#tpi-card").hidden = true; });
  $("#tpi-file").addEventListener("click", async () => {
    const path = await api().pick_template_file();
    if (path) await parseImport(path, "");
  });
  $("#tpi-parse").addEventListener("click", () => {
    const text = $("#tpi-text").value;
    if (!text.trim()) { toast("Paste templates or choose a file first"); return; }
    parseImport("", text);
  });
  $("#tpi-go").addEventListener("click", doImport);
}

// 结构性改动：保存后用服务器返回的整份数据重画
async function saveTP() {
  TP = await api().save_templates(TP.data);
  if (!curPersona()) CUR_P = TP.data.personas.length ? TP.data.personas[0].id : "";
  renderOutreach();
}

// 打字：只存，不换 TP.data（换了会丢掉保存途中又打的字）
async function saveTPNow() {
  const r = await api().save_templates(TP.data);
  TP.checks = r.checks; TP.vars = r.vars;
  const namesChanged = r.custom_vars.join("\n") !== TP.custom_vars.join("\n");
  TP.custom_vars = r.custom_vars;
  renderTpMeta();
  if (namesChanged && !$("#tp-vars").contains(document.activeElement)) renderVars();
  loadPersonalized();
}
const saveTPText = debounce(saveTPNow, 500);

function renderOutreach() {
  if (!TP || !S) return;
  renderPersonas(); renderTpList(); renderTpMain(); renderVars(); loadPersonalized();
  const n = S.campaign.complete, t = target();
  const w = $("#export-warn");
  w.hidden = n >= t;
  w.textContent = `Only ${n} / ${t} with a contact — the export notes the shortfall.`;
}

function renderTpList() {
  const ps = TP.data.personas;
  I18n.text($("#tp-count"), `${ps.length} persona${ps.length === 1 ? "" : "s"}`);
  const box = $("#tp-list");
  box.innerHTML = ps.length ? "" : `<p class="muted small">No personas yet</p>`;
  ps.forEach((p) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "tp-item" + (p.id === CUR_P ? " on" : "");
    const warn = (TP.checks[p.id] || []).length;
    b.innerHTML = `<b>${esc(p.name || "(untitled)")}</b>${warn ? ` <span class="tp-dot" title="${esc(TP.checks[p.id].join("; "))}">⚠ ${warn}</span>` : ""}
${(p.titles || []).length ? "" : ` <span class="badge b-missing" title="No keywords in ②, so it is not searched"><span data-i18n=Not&#32;searched>Not searched</span></span>`}`;
    b.addEventListener("click", () => { CUR_P = p.id; renderTpList(); renderTpMain(); });
    box.appendChild(b);
  });
}

function renderTpMain() {
  const box = $("#tp-main");
  const p = curPersona();
  if (!p) { box.innerHTML = `<p class="empty">Create a persona in ② first</p>`; return; }
  box.innerHTML = `
    <h3 class="tp-title">${esc(p.name || "(untitled)")}</h3>
    <div class="tp-warn seq-warn" hidden></div>
    ${groupsHtml((t) => touchHtml(p, t))}`;
  TOUCHES.forEach((t) => bindTouch(p, t, $(`.touch[data-touch="${t}"]`, box)));
  renderTpMeta();
}

function activeTpl(p, touch) {
  const ts = p.templates.filter((x) => x.touch === touch);
  return ts.find((x) => x.id === (p.active || {})[touch]) || ts[0] || null;
}

// 一个模板的可编辑字段：默认是阅读视图（.rv），双击进编辑（.ed），点框外自动保存并回到阅读视图
const FIELDS = (touch) => [
  ...(HAS_SUBJECT(touch) ? [{ f: "subject", tag: "input", empty: "Subject" }] : []),
  ...(touch === "connect" ? [{ f: "note", tag: "textarea", empty: "Note (optional)", part: "Connection request" }] : []),
  { f: "body", tag: "textarea", empty: touch === "connect" ? "Message to send once they accept" : "Body", part: touch === "connect" ? "After acceptance" : "" },
];
const vnorm = (s) => String(s || "").normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]/g, "");
const VAR_RE = /\[([^\[\]\n]{1,40})\](?!\()|\{\{\s*([^{}\n]{1,40}?)\s*\}\}/g;

// 阅读视图：保留换行，占位按状态上色（自动填 = 绿，填了值的自定义 = 蓝，未填 = 红）
function rvHtml(text, tid, empty) {
  if (!String(text || "").trim()) return `<span class="rv-empty">${uiLabel(empty)}</span>`;
  const info = new Map((TP.vars[tid] || []).map((v) => [vnorm(v.name), v]));
  let out = "", i = 0;
  String(text).replace(VAR_RE, (m, a, b, at) => {
    const v = info.get(vnorm(a || b));
    const cls = !v ? "" : v.field ? "auto" : v.filled ? "custom" : "empty";
    out += esc(text.slice(i, at)) + `<span class="ph ${cls}">${esc(m)}</span>`;
    i = at + m.length;
    return m;
  });
  return out + esc(text.slice(i));
}

function touchHtml(p, touch) {
  const ts = p.templates.filter((x) => x.touch === touch);
  const t = activeTpl(p, touch);
  const date = (p.dates || {})[touch] || "";
  const opts = ts.map((x, i) => `<option value="${esc(x.id)}" ${t && x.id === t.id ? "selected" : ""}>Template ${i + 1}${x.subject ? " · " + esc(x.subject.slice(0, 28)) : ""}</option>`).join("");
  const ins = `<select class="tins"><option value="" data-i18n=Insert&#32;variable&#8230;>Insert variable…</option>
      <optgroup label="Filled per contact">${TP.builtin.map((b) => `<option value="${esc(b.name)}">[${esc(b.name)}] (${esc(b.label)})</option>`).join("")}</optgroup>
      ${TP.custom_vars.length ? `<optgroup label="Custom">${TP.custom_vars.map((n) => `<option value="${esc(n)}">[${esc(n)}]</option>`).join("")}</optgroup>` : ""}
      <option value="__new" data-i18n=&#43;&#32;New&#32;variable&#32;&#47;&#32;link&#8230;>+ New variable / link…</option></select>`;
  const fields = t ? FIELDS(touch).map((x) => `
      ${x.part ? `<div class="tpart">${uiLabel(x.part)}${x.f === "note" ? ` <span class="counter cn"></span>` : ""}</div>` : ""}
      <div class="rv rv-${x.f}" data-f="${x.f}" title="Double-click to edit">${rvHtml(t[x.f] || "", t.id, x.empty)}</div>
      ${x.tag === "input" ? `<input type="text" class="ed" data-f="${x.f}" value="${esc(t[x.f] || "")}" hidden>`
        : `<textarea class="ed ed-${x.f}" data-f="${x.f}" hidden>${esc(t[x.f] || "")}</textarea>`}`).join("") : "";
  return `<div class="touch" data-touch="${touch}" ${t ? `data-tid="${esc(t.id)}"` : ""}>
    <div class="touch-title">${uiLabel(TOUCH_TITLE(touch))}
      ${date ? `<input type="date" class="tdate" value="${esc(date)}" title="Planned send date (optional)"><button type="button" class="link tdate-x" title="Remove date">✕</button>`
        : `<button type="button" class="link tdate-add" title="Optional: pick a planned send date"><span data-i18n=&#43;&#32;Date>+ Date</span></button>`}
      ${ts.length > 1 ? `<select class="tsel" title="Template used for this step">${opts}</select>` : ""}
      <button type="button" class="link tnew"><span data-i18n=New>New</span></button>${t ? `<button type="button" class="link tdel"><span data-i18n=Delete>Delete</span></button>` : ""}
      <button type="button" class="link tcopy" ${t ? "" : "hidden"}><span data-i18n=Copy>Copy</span></button></div>
    ${t ? `${fields}
      <div class="ttools">${ins}${touch === "inmail" ? `<span class="counter cb"></span>` : ""}<span class="muted small">${esc(t.source || "")}</span></div>
      <div class="chips-row" data-tid="${esc(t.id)}"></div>`
    : `<p class="muted small tnone"><span data-i18n=No&#32;template&#32;yet>No template yet</span></p>`}
  </div>`;
}

function openEdit(el, f) {
  const rv = $(`.rv[data-f="${f}"]`, el), ed = $(`.ed[data-f="${f}"]`, el);
  if (!rv || !ed) return;
  rv.hidden = true;
  ed.hidden = false;
  ed.focus();
  ed.selectionStart = ed.selectionEnd = ed.value.length;
}

function bindTouch(p, touch, el) {
  const t = activeTpl(p, touch);
  $(".tnew", el).addEventListener("click", async () => {
    const x = { id: newId(), touch, subject: "", body: "", source: "Created manually", updated_at: "" };
    if (touch === "connect") x.note = "";
    p.templates.push(x);
    p.active = { ...(p.active || {}), [touch]: x.id };
    await saveTP();
    openEdit($(`#tp-main .touch[data-touch="${touch}"]`), FIELDS(touch)[0].f);  // 新建的直接进编辑
  });
  const da = $(".tdate-add", el), di = $(".tdate", el), dx = $(".tdate-x", el);
  if (da) da.addEventListener("click", async () => {
    p.dates = { ...(p.dates || {}), [touch]: new Date().toISOString().slice(0, 10) };
    await saveTP();
    const inp = $(`#tp-main .touch[data-touch="${touch}"] .tdate`);
    if (inp) { inp.focus(); try { inp.showPicker(); } catch (e) { /* 有的环境不让程序打开日历 */ } }
  });
  if (di) di.addEventListener("change", () => {
    p.dates = { ...(p.dates || {}), [touch]: di.value };
    if (!di.value) delete p.dates[touch];
    saveTPText();
  });
  if (dx) dx.addEventListener("click", async () => { const d = { ...(p.dates || {}) }; delete d[touch]; p.dates = d; await saveTP(); });
  const sel = $(".tsel", el);
  if (sel) sel.addEventListener("change", async () => { p.active = { ...(p.active || {}), [touch]: sel.value }; await saveTP(); });
  if (!t) return;
  $(".tdel", el).addEventListener("click", async () => {
    if (!confirm(`Delete this ${TOUCH_SHORT[touch]} template?`)) return;
    p.templates = p.templates.filter((x) => x !== t);
    const rest = p.templates.find((x) => x.touch === touch);
    p.active = { ...(p.active || {}), [touch]: rest ? rest.id : "" };
    await saveTP();
  });
  const cn = $(".cn", el), cb = $(".cb", el), L = TP.limits;
  const count = () => {
    if (cn) {
      const n = (t.note || "").length;
      cn.textContent = `${n}/${L.note_free}`;
      cn.title = `LinkedIn limit: ${L.note_free} characters on a free account, ${L.note_premium} on Premium`;
      cn.classList.toggle("over", n > L.note_free);
    }
    if (cb) { const n = (t.body || "").length; cb.textContent = `${n}/${L.inmail}`; cb.classList.toggle("over", n > L.inmail); }
  };
  count();
  // 最近编辑过的字段和它失焦前的光标位置（「插入变量」插到这里）
  let last = null;
  const empties = Object.fromEntries(FIELDS(touch).map((x) => [x.f, x.empty]));
  $$(".rv", el).forEach((rv) => rv.addEventListener("dblclick", () => openEdit(el, rv.dataset.f)));
  $$(".ed", el).forEach((ed) => {
    const f = ed.dataset.f, rv = $(`.rv[data-f="${f}"]`, el);
    ed.addEventListener("input", () => { t[f] = ed.value; count(); saveTPText(); });
    ed.addEventListener("keydown", (e) => { if (e.key === "Escape" || (e.key === "Enter" && ed.tagName === "INPUT")) ed.blur(); });
    ed.addEventListener("blur", async () => {
      last = { f, a: ed.selectionStart, b: ed.selectionEnd };
      t[f] = ed.value;
      ed.hidden = true;
      rv.hidden = false;
      rv.innerHTML = rvHtml(t[f], t.id, empties[f]);
      await saveTPNow();  // 点框外 = 立即保存
    });
  });
  $(".tins", el).addEventListener("change", async (e) => {
    let name = e.target.value;
    e.target.value = "";
    if (name === "__new") {
      name = (prompt("Variable name (e.g. Calendar link, Your Name)") || "").trim().replace(/[\[\]{}]/g, "");
      if (!name) return;
      if (!(name in TP.data.variables)) TP.data.variables[name] = "";
    }
    if (!name) return;
    const pos = last || { f: "body", a: (t.body || "").length, b: (t.body || "").length };
    const v = t[pos.f] || "", tok = `[${name}]`;
    const a = Math.min(pos.a ?? v.length, v.length), b = Math.min(pos.b ?? v.length, v.length);
    t[pos.f] = v.slice(0, a) + tok + v.slice(b);
    last = { f: pos.f, a: a + tok.length, b: a + tok.length };
    $(`.ed[data-f="${pos.f}"]`, el).value = t[pos.f];
    $(`.rv[data-f="${pos.f}"]`, el).innerHTML = rvHtml(t[pos.f], t.id, empties[pos.f]);
    count();
    await saveTPNow();
  });
  $(".tcopy", el).addEventListener("click", async () => {
    const text = touch === "connect" ? `Connection request:\n${t.note || ""}\n\nAfter acceptance:\n${t.body || ""}`
      : `Subject: ${t.subject || ""}\n\n${t.body || ""}`;
    if (await api().copy(text)) toast("Copied (template text, placeholders not filled)");
  });
}

// 提醒 + 每个模板识别到的变量；阅读视图的占位颜色跟着变量状态重画
function renderTpMeta() {
  const p = curPersona();
  if (!p) return;
  const w = $("#tp-main .tp-warn");
  const list = TP.checks[p.id] || [];
  if (w) { w.hidden = !list.length; w.innerHTML = list.map((x) => "⚠ " + esc(x)).join("<br>"); }
  $$("#tp-main .chips-row").forEach((row) => {
    const vs = TP.vars[row.dataset.tid] || [];
    row.innerHTML = vs.length ? "Detected: " + vs.map((v) => v.field
      ? `<span class="vchip auto" title="Filled per contact">[${esc(v.name)}] → ${esc(v.label)}</span>`
      : `<span class="vchip ${v.filled ? "custom" : "empty"}" title="${v.filled ? "Value set under Variables" : "No value yet: set it under Variables below"}">[${esc(v.name)}]${v.filled ? "" : " (empty)"}</span>`).join("")
      : `<span class="muted small">No placeholders detected</span>`;
  });
  $$("#tp-main .touch[data-tid]").forEach((el) => {
    const t = p.templates.find((x) => x.id === el.dataset.tid);
    if (!t) return;
    FIELDS(el.dataset.touch).forEach((x) => {
      const rv = $(`.rv[data-f="${x.f}"]`, el);
      if (rv && !rv.hidden) rv.innerHTML = rvHtml(t[x.f] || "", t.id, x.empty);
    });
  });
  renderTpList();
}

// 变量：自动填的只读；自定义的可以加、删（删正在用的会连模板里的占位一起去掉，先确认）
function renderVars() {
  const box = $("#tp-vars");
  box.innerHTML = `<div class="vars-auto"><span class="muted small"><span data-i18n=Filled&#32;per&#32;contact>Filled per contact</span></span>
      ${TP.builtin.map((b) => `<span class="vchip auto" title="Filled per contact: ${esc(b.label)}">[${esc(b.name)}]</span>`).join("")}</div>`;
  const uses = (n) => Object.values(TP.vars).filter((vs) => vs.some((v) => vnorm(v.name) === vnorm(n))).length;
  TP.custom_vars.forEach((n) => {
    const row = document.createElement("div");
    row.className = "var-row";
    row.innerHTML = `<span class="vname">[${esc(n)}]</span>
      <input type="text" value="${esc(TP.data.variables[n] ?? "")}" placeholder="${/link|url|lien/i.test(n) ? "https://…" : "Value"}">
      <button type="button" class="del" title="Delete this variable">✕</button>`;
    $("input", row).addEventListener("input", (e) => { TP.data.variables[n] = e.target.value; saveTPText(); });
    $(".del", row).addEventListener("click", async () => {
      const k = uses(n);
      if (k && !confirm(`[${n}] is used in ${k} template${k > 1 ? "s" : ""}. Deleting it also removes the placeholder from them. Continue?`)) return;
      const r = await api().delete_variable(n);
      TP = r.templates;
      renderOutreach();
      toast(k ? `Deleted [${n}], ${r.templates_changed} template(s) updated` : `Deleted [${n}]`);
    });
    box.appendChild(row);
  });
  const add = document.createElement("div");
  add.className = "var-row var-add";
  add.innerHTML = `<input type="text" class="vnew" placeholder="New variable name">
    <button type="button" class="ghost small-btn vadd"><span data-i18n=&#43;&#32;Add&#32;variable>+ Add variable</span></button><span></span>`;
  const doAdd = async () => {
    const name = $(".vnew", add).value.trim().replace(/[\[\]{}]/g, "");
    if (!name) { toast("Enter a variable name first"); return; }
    const r = await api().add_variable(name);
    if (!r.ok) { toast(r.error, 5000); return; }
    TP = r.templates;
    renderOutreach();
    const inp = $$("#tp-vars .var-row:not(.var-add) input").pop();
    if (inp) inp.focus();
  };
  $(".vadd", add).addEventListener("click", doAdd);
  $(".vnew", add).addEventListener("keydown", (e) => { if (e.key === "Enter") doAdd(); });
  box.appendChild(add);
}

// ---- 导入 ----

async function parseImport(path, text) {
  const r = await api().parse_templates(path, text);
  if (!r.ok) { toast(r.error, 6000); return; }
  TPI = r;
  r.cands.forEach((c) => {
    c.on = !c.duplicate;
    c.target = c.persona_id || (c.persona_name ? "__new" : (CUR_P || "__new"));
  });
  renderImportCands();
}

function renderImportCands() {
  const box = $("#tpi-cands");
  $("#tpi-actions").hidden = !TPI;
  if (!TPI) { box.innerHTML = ""; return; }
  box.innerHTML = `<p class="small">Detected ${TPI.cands.length} block${TPI.cands.length === 1 ? "" : "s"} (${esc(TPI.source)}):</p>`;
  TPI.cands.forEach((c) => {
    const row = document.createElement("div");
    row.className = "tpi-cand" + (c.duplicate ? " dup" : "");
    const newLabel = `New: ${c.persona_name || `Persona ${TP.data.personas.length + 1}`}`;
    const lines = c.body.split("\n").filter((x) => x.trim()).slice(0, 2);
    row.innerHTML = `
      <input type="checkbox" class="on" ${c.on ? "checked" : ""}>
      <div>
        <div class="inline">
          <select class="tp">${TP.data.personas.map((p) => `<option value="${esc(p.id)}" ${c.target === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}
            <option value="__new" ${c.target === "__new" ? "selected" : ""}>${esc(newLabel)}</option></select>
          <select class="tt">${PARTS.map((t) => `<option value="${t}" ${c.touch === t ? "selected" : ""}>${PART_LABEL[t]}</option>`).join("")}</select>
          ${c.duplicate ? `<span class="badge b-missing">This persona already has the same template</span>` : ""}
        </div>
        ${c.subject ? `<div><b>Subject:</b> ${esc(c.subject)}</div>` : ""}
        <div class="muted small">${lines.map(esc).join(" / ")}${c.body.split("\n").filter((x) => x.trim()).length > 2 ? " …" : ""}</div>
        <div class="small">${c.var_info.map((v) => `<span class="vchip ${v.field ? "auto" : (v.filled ? "custom" : "empty")}">[${esc(v.name)}]${v.field ? " → " + esc(v.label) : ""}</span>`).join("") || `<span class="muted">No placeholders</span>`}</div>
      </div>`;
    $(".on", row).addEventListener("change", (e) => { c.on = e.target.checked; renderImportMsg(); });
    $(".tp", row).addEventListener("change", (e) => { c.target = e.target.value; });
    $(".tt", row).addEventListener("change", (e) => { c.touch = e.target.value; });
    box.appendChild(row);
  });
  renderImportMsg();
}

function renderImportMsg() {
  I18n.text($("#tpi-msg"), `${TPI.cands.filter((c) => c.on).length} / ${TPI.cands.length} selected`);
}

async function doImport() {
  const picked = TPI.cands.filter((c) => c.on);
  if (!picked.length) { toast("Nothing selected"); return; }
  const r = await api().import_templates(picked.map((c) => ({
    persona_id: c.target === "__new" ? "" : c.target,
    persona_name: c.target === "__new" ? (c.persona_name || `Persona ${TP.data.personas.length + 1}`) : "",
    touch: c.touch, subject: c.subject, body: c.body })), TPI.source);
  if (!r.ok) { toast(r.error, 5000); return; }
  TP = r.templates;
  const first = picked[0];
  if (first.target !== "__new") CUR_P = first.target;
  else { const p = TP.data.personas.find((x) => x.name === (first.persona_name || "")); if (p) CUR_P = p.id; }
  if (!curPersona()) CUR_P = TP.data.personas.length ? TP.data.personas[0].id : "";
  TPI = null; $("#tpi-text").value = "";
  renderImportCands(); renderOutreach();
  toast(`Imported ${r.added}` + (r.skipped ? ` (${r.skipped} skipped)` : ""));
}

// ---- 每家公司的邮件 ----

const loadPersonalized = debounce(async () => {
  const rows = await api().get_personalized();
  renderPersonalized(rows);
}, 150);

function renderPersonalized(rows) {
  const box = $("#pz-box");
  const groups = new Map();
  rows.forEach((r) => { const k = r.persona || "Unassigned"; groups.set(k, (groups.get(k) || 0) + 1); });
  const pc = $("#pz-count");
  pc.textContent = rows.length ? `${rows.length}` : "";
  pc.title = [...groups].map(([k, n]) => `${k} ${n}`).join(" · ");
  if (!rows.length) { box.innerHTML = `<p class="empty"><span data-i18n=No&#32;company&#32;with&#32;a&#32;contact&#32;in&#32;②&#32;yet&#46;>No company with a contact in ② yet.</span></p>`; return; }
  const open = new Set($$("#pz-box .pz.open").map((d) => d.dataset.s));
  box.innerHTML = "";
  rows.forEach((r, i) => {
    const d = document.createElement("div");
    d.className = "pz" + (open.has(r.siren) ? " open" : "");
    d.dataset.s = r.siren;
    const autoP = personaOf(r.role);
    const opts = `<option value="">${autoP ? `${esc(autoP.name)} (auto, by role)` : "Unassigned"}</option>`
      + TP.data.personas.filter((p) => p !== autoP).map((p) => `<option value="${esc(p.id)}" ${r.persona_manual && r.persona_id === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("");
    const inp = (k, label) => `<label>${uiLabel(label)} <input type="text" class="pv" data-k="${k}" value="${esc(r.vals[k])}" placeholder="${esc(r.auto[k])}"></label>`;
    const mark = (text) => r.missing.reduce((h, n) => h.split(esc(`[${n}]`)).join(`<mark>${esc(`[${n}]`)}</mark>`), esc(text));
    d.innerHTML = `<div class="pz-head">
        <span class="num">${i + 1}</span> <b>${esc(r.vals.company)}</b>
        <span ${r.abbreviated ? 'title="LinkedIn only shows the initial of the last name"' : ""}>${esc(r.contact)}</span>
        <span class="muted">${esc(r.vals.title)}</span>
        <label class="pz-persona ${r.persona ? "" : "unassigned"}">Persona <select class="pp">${opts}</select></label>
        <button type="button" class="link pz-toggle">${uiLabel(open.has(r.siren) ? "Collapse" : "Expand")}</button></div>
      <div class="pz-body">
        <div class="inline pz-vars">${inp("company", "Company")}${inp("first_name", "First name")}${inp("last_name", "Last name")}${inp("title", "Job title")}
          <span class="muted small" title="Clear a field to go back to the LinkedIn value">LinkedIn: ${esc(r.auto.company)} · ${esc(r.auto.full_name)} · ${esc(r.auto.title)}</span></div>
        ${groupsHtml((t) => {
          const x = r.touches[t];
          const day = r.dates[t] ? `<span class="muted small">${esc(r.dates[t])}</span>` : "";
          if (!r.persona) return `<div class="touch"><div class="touch-title">${uiLabel(TOUCH_TITLE(t))}</div><p class="muted small"><span data-i18n=Choose&#32;a&#32;persona&#32;first>Choose a persona first</span></p></div>`;
          if (!x) return `<div class="touch"><div class="touch-title">${uiLabel(TOUCH_TITLE(t))}</div><p class="muted small"><span data-i18n=No&#32;template&#32;yet>No template yet</span></p></div>`;
          const piece = (label, text) => `<div class="tpart">${uiLabel(label)}${text ? `<button type="button" class="link pcopy" data-text="${esc(text)}"><span data-i18n=Copy>Copy</span></button>` : ""}</div>
            <pre class="pz-text">${text ? mark(text) : '<span class="muted"><span data-i18n=&#40;empty&#41;>(empty)</span></span>'}</pre>`;
          if (t === "connect") {
            return `<div class="touch"><div class="touch-title">${uiLabel(TOUCH_TITLE(t))} ${day}</div>
              ${piece("Connection request", x.note)}${piece("After acceptance", x.body)}</div>`;
          }
          const text = `Subject: ${x.subject}\n\n${x.body}`;
          return `<div class="touch"><div class="touch-title">${uiLabel(TOUCH_TITLE(t))} ${day}<button type="button" class="link pcopy" data-text="${esc(text)}"><span data-i18n=Copy>Copy</span></button></div>
            <pre class="pz-text">${mark(text)}</pre></div>`;
        })}
      </div>`;
    $(".pz-toggle", d).addEventListener("click", (e) => {
      d.classList.toggle("open");
      I18n.text(e.currentTarget, d.classList.contains("open") ? "Collapse" : "Expand");
    });
    $(".pp", d).addEventListener("change", async (e) => {
      renderPersonalized(await api().set_outreach_vars(r.siren, { persona_id: e.target.value }));
      S = await api().get_state();
      renderContacts();  // ② 联系人表里的 persona 名跟着变
    });
    $$(".pv", d).forEach((x) => x.addEventListener("change", async () => {
      renderPersonalized(await api().set_outreach_vars(r.siren, { [x.dataset.k]: x.value }));
    }));
    $$(".pcopy", d).forEach((b) => b.addEventListener("click", async () => { if (await api().copy(b.dataset.text)) toast("Copied"); }));
    box.appendChild(d);
  });
}

async function doExport(promise) {
  const r = await promise;
  const m = $("#export-msg");
  m.hidden = false;
  if (!r.ok) { m.textContent = r.error; return; }
  m.innerHTML = `Exported: <button type="button" class="link" id="open-last">${esc(r.path)}</button>`;
  $("#open-last").addEventListener("click", () => api().open_path(r.path));
}

// ---------------- ④ 线索分档 ----------------
// 不打分：AI 按 4 个维度写亮点 / 缺点 / 缺口 + 定性判断，再整组分 A / B / C；执行状态（能不能联系）由代码按规则判断，不参与分档。

let LD = null;          // get_leads()
let LSET = "mock";      // mock = 界面上的 Lead list；real = ② 有联系人的公司
const LD_OPEN = new Set();
const LD_DIMS = ["potential", "switching", "timing", "fit"];
const LD_AS = { Strong: ["Strong", "as-strong"], Moderate: ["Moderate", "as-mod"], Weak: ["Weak", "as-weak"], Unknown: ["Unknown", "as-unk"] };
const LD_CONF = { High: "High", Medium: "Medium", Low: "Low" };
const LD_STATUS = { ready: "b-verified", contacts: "b-unverified", research: "b-missing" };
const LD_STATUS_SHORT = { ready: "Ready", contacts: "Needs contact", research: "Needs research" };
const LD_FACT = { website: "Website", linkedin: "LinkedIn", size: "Size stated online", positioning: "Positioning", current_setup: "Current setup" };
const LD_CHECK = { verified: ["✓ Source checked", "b-verified"], unverified: ["~ Source mismatch", "b-unverified"], missing: ["— No source", "b-missing"] };
const LD_KIND = { list: "Lead list", register: "Official register", web: "Verified online" };
const ldBadge = (c) => { const [t, k] = LD_CHECK[c] || LD_CHECK.missing; return `<span class="badge ${k}">${uiLabel(t)}</span>`; };
const asChip = (a) => { const [t, k] = LD_AS[a] || ["—", "as-none"]; return `<span class="as ${k}" title="${esc(a || "")}">${uiLabel(t)}</span>`; };

async function loadLeads() {
  LD = await api().get_leads();
  renderLeads();
}

function bindLeads() {
  $("#ld-set").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-set]");
    if (!b) return;
    LSET = b.dataset.set;
    renderLeads();
  });
  $("#ld-enrich").addEventListener("click", () => startJob(api().start_lead_enrich(LSET, null)));
  // 没保存的标准不会进 prompt，先拦下来，免得花了钱还是旧标准
  const unsaved = () => {
    const dirty = CRITERIA.some(([sel]) => $(sel).value !== $(sel).dataset.saved);
    if (dirty) toast("Save the criteria first", 5000);
    return dirty;
  };
  $("#ld-assess").addEventListener("click", () => { if (!unsaved()) startJob(api().start_lead_assess(LSET)); });
  $("#ld-contacts").addEventListener("click", () => { if (!unsaved()) startJob(api().start_lead_contacts(LSET, null)); });
  $("#ld-save-criteria").addEventListener("click", async () => {
    const r = await api().save_criteria(Object.fromEntries(CRITERIA.map(([sel, k]) => [k, $(sel).value])));
    if (!r.ok) { toast(r.error, 5000); return; }
    CRITERIA.forEach(([sel]) => { delete $(sel).dataset.saved; });
    await loadLeads();
    toast("Saved");
  });
  $("#ld-assess-call").addEventListener("click", () => { const c = (LD.assess_calls[LSET] || [])[0]; if (c) showCall(c, "Assessment (4 dimensions)"); });
  $("#ld-prio-call").addEventListener("click", () => { const c = (LD.assess_calls[LSET] || [])[1]; if (c) showCall(c, "Prioritisation"); });
  $("#ld-export").addEventListener("click", async () => {
    const r = await api().export_part2();
    if (r.ok) { toast("Exported: " + r.path, 6000); api().open_path(r.path); } else toast(r.error, 5000);
  });
  $("#ld-import-open").addEventListener("click", () => { $("#ld-import").hidden = !$("#ld-import").hidden; });
  const doImport = async (path, text) => {
    if (LD.mock.some((x) => x.enrich || x.assess) && !confirm("Importing a new lead list clears the current enrichment and tiers. Continue?")) return;
    const r = await api().import_leads(path, text);
    if (!r.ok) { toast(r.error, 5000); return; }
    $("#ld-import").hidden = true; $("#ld-import-text").value = "";
    LD_OPEN.clear();
    await loadLeads();
    toast(`Imported ${r.count} leads`);
  };
  $("#ld-import-paste").addEventListener("click", () => doImport("", $("#ld-import-text").value));
  $("#ld-import-file").addEventListener("click", async () => { const p = await api().pick_leads_file(); if (p) doImport(p, ""); });
  $("#ld-import-seed").addEventListener("click", () => doImport("", ""));
}

function sizeText(x) {
  const sourced = x.enrich?.size;
  if (sourced?.check === "verified" && sourced.value) return `${sourced.value} ${sourced.unit || "employees"}`;
  return x.size_label ? `${x.size_label} employees` : `${x.size_value ?? "?"} ${x.size_unit || ""}`;
}

const CRITERIA = [["#ld-dims", "dim_rules", "dims"], ["#ld-tier-rules", "tier_rules", "tiers"], ["#ld-roles", "decision_roles", "roles"]];

function renderLeadRules() {
  const r = LD.rules;
  // 后台任务刷新页面时别冲掉正在改、还没保存的文字：只有存的内容变了才重填
  CRITERIA.forEach(([sel, , k]) => { const t = $(sel); if (t.dataset.saved !== r[k]) { t.value = r[k]; t.dataset.saved = r[k]; } });
  $("#ld-import-seed").hidden = !LD.has_seed;
  $("#ld-rules").innerHTML = `<h4>${esc(LD.brand.name)} facts the AI may cite</h4><ul class="small">${r.facts.map((f) => `<li>[${esc(f.id)}] ${esc(f.text)} ${/^https?:/.test(f.url) ? srcLink(f.url) : `<span class="muted">${esc(f.url)}</span>`}</li>`).join("") || '<li class="muted"><span data-i18n=None&#32;yet>None yet</span></li>'}</ul>`;
}

function renderLeads() {
  if (!LD) return;
  const rows = LD[LSET];
  $$("#ld-set button").forEach((b) => b.classList.toggle("active", b.dataset.set === LSET));
  I18n.text($("#ld-n-mock"), LD.mock.length);
  I18n.text($("#ld-n-real"), LD.real.length);
  $$(".mock-only").forEach((x) => { x.hidden = LSET !== "mock"; });
  if (LSET !== "mock") $("#ld-import").hidden = true;
  const n = { A: 0, B: 0, C: 0 };
  rows.forEach((x) => { const t = (x.assess || {}).tier; if (n[t] !== undefined) n[t] += 1; });
  const assessed = rows.filter((x) => x.assess).length;
  $("#ld-tiers").innerHTML = assessed ? ["A", "B", "C"].map((t) => `<span class="tier tier-${t}">${t} ${n[t]}</span>`).join("") : "";
  const names = Object.fromEntries(rows.map((x) => [x.id, x.name]));
  const start = (LD.start_with[LSET] || []).filter((s) => names[s.id]);
  $("#ld-start").innerHTML = start.length ? `Start with: ${start.map((s) => `<span title="${esc(s.reason)}">★ ${esc(names[s.id])}</span>`).join(", ")}` : "";
  I18n.text($("#ld-usd"), LD.usd ? `≈ $${LD.usd.toFixed(2)}` : "");
  const todo = rows.filter((x) => !x.enrich).length;
  const en = $("#ld-enrich");
  I18n.text(en, todo ? `Enrich accounts (AI) · ${todo}` : "Enrich accounts (AI) ✓");
  en.title = todo ? `${todo} not enriched yet, about $${(todo * 0.2).toFixed(2)}` : "All enriched";
  const as = $("#ld-assess");
  I18n.text(as, assessed ? "Re-assess & prioritise (AI)" : "Assess & prioritise (AI)");
  as.title = `All ${rows.length} leads are assessed together in one call`;
  const ca = rows.filter((x) => (x.assess || {}).tier === "A" && x.status === "contacts" && !x.contacts).length;
  I18n.text($("#ld-contacts"), `Enrich contacts · ${ca}`);
  const calls = LD.assess_calls[LSET] || [];
  $("#ld-assess-call").hidden = !calls[0];
  $("#ld-prio-call").hidden = !calls[1];
  $("#ld-calls").hidden = !calls[0] && !calls[1];
  $("#ld-stale").hidden = !(assessed && LD.stale[LSET]);
  renderLeadRules();

  const body = $("#ld-body");
  body.innerHTML = "";
  rows.forEach((x, i) => {
    const a = x.assess || {}, e = x.enrich;
    const tr = document.createElement("tr");
    tr.className = "ld-main" + (LD_OPEN.has(x.id) ? " ld-open" : "");
    const ident = !e ? '<span class="muted small"><span data-i18n=Not&#32;enriched>Not enriched</span></span>'
      : e.match === "exact" ? `<span class="badge b-verified" title="${esc((e.evidence || {}).value || "Identity verified")}"><span data-i18n=&#10003;&#32;Verified>✓ Verified</span></span>`
      : e.match === "possible" ? '<span class="badge b-unverified" title="Possible match only (not used)"><span data-i18n=Possible>Possible</span></span>'
      : `<span class="badge b-missing" title="No verifiable match${e.rejected.length ? ` · ${e.rejected.length} namesake${e.rejected.length > 1 ? "s" : ""} rejected` : ""}"><span data-i18n=No&#32;match>No match</span></span>`;
    tr.innerHTML = `
      <td class="num">${i + 1}</td>
      <td>${a.tier ? `<span class="tier tier-${a.tier}">${a.tier}</span>` : '<span class="muted">—</span>'}${x.start ? ' <span class="star" title="Start with">★</span>' : ""}</td>
      <td>${companyName(x.name)}<div class="small muted">${esc(x.segment)} · ${esc(x.location)}</div></td>
      <td class="small">${esc(sizeText(x))}${x.siren ? "" : `<div class="muted">${esc(x.vendor || "")}</div>`}</td>
      ${LD_DIMS.map((k) => `<td class="dm">${a[k] ? asChip(a[k].assessment) : '<span class="muted">—</span>'}</td>`).join("")}
      <td class="dm">${a.confidence ? `<span class="small" title="${esc(a.confidence_reason)}"><span data-i18n="${esc(LD_CONF[a.confidence] || esc(a.confidence))}">${LD_CONF[a.confidence] || esc(a.confidence)}</span></span>` : ""}</td>
      <td><span class="badge ${LD_STATUS[x.status]}" title="${esc(LD.status_labels[x.status])}"><span data-i18n="${esc(LD_STATUS_SHORT[x.status] || esc(LD.status_labels[x.status]))}">${LD_STATUS_SHORT[x.status] || esc(LD.status_labels[x.status])}</span></span></td>
      <td class="small">${ident}</td>`;
    tr.addEventListener("click", (ev) => {
      if (ev.target.closest("button, summary")) return;
      if (LD_OPEN.has(x.id)) LD_OPEN.delete(x.id); else LD_OPEN.add(x.id);
      renderLeads();
    });
    body.appendChild(tr);
    if (LD_OPEN.has(x.id)) body.appendChild(leadDetail(x));
  });
}

function factRef(id, facts) {
  const f = facts.find((y) => y.id === id);
  if (!f) return `<span class="fref">${esc(id)}</span>`;
  const tip = `${f.fact} (${LD_KIND[f.kind] || f.kind})`;
  return /^https?:/.test(f.source) ? `<button type="button" class="link fref" data-url="${esc(f.source)}" title="${esc(tip)}">${esc(id)}</button>`
    : `<span class="fref" title="${esc(tip + " · " + f.source)}">${esc(id)}</span>`;
}

function leadDetail(x) {
  const a = x.assess, e = x.enrich;
  const tr = document.createElement("tr");
  tr.className = "ld-detail";
  let left = '<p class="muted"><span data-i18n=Not&#32;assessed&#32;yet&#46;>Not assessed yet.</span></p>';
  if (a) {
    const facts = a.facts || [];
    const sig = (s, mark) => `<li><span class="mk">${mark}</span> ${esc(s.signal)} ${s.fact_ids.map((id) => factRef(id, facts)).join(" ")}${s.kind === "inference" ? ' <span class="muted small"><span data-i18n=&#40;inference&#41;>(inference)</span></span>' : ""}</li>`;
    const dims = LD_DIMS.map((k) => {
      const d = a[k] || {};
      const items = (d.positives || []).map((s) => sig(s, "+")).join("") + (d.negatives || []).map((s) => sig(s, "−")).join("")
        + (d.gaps || []).map((g) => `<li><span class="mk">?</span> <span class="muted">${esc(g)}</span></li>`).join("");
      return `<div class="dim"><h4>${esc(LD.dims[k])} ${asChip(d.assessment)}</h4><ul class="sigs">${items || '<li class="muted">—</li>'}</ul></div>`;
    }).join("");
    left = `<ul class="why">
        <li><b>Why tier ${esc(a.tier)}</b>: ${esc(a.rationale)}</li>
        <li><b><span data-i18n=Strongest&#32;positive>Strongest positive</span></b>: ${esc(a.strongest_positive)}</li>
        <li><b><span data-i18n=Main&#32;risk&#32;&#47;&#32;gap>Main risk / gap</span></b>: ${esc(a.main_risk_or_gap)}</li>
        <li><b><span data-i18n=Next&#32;action>Next action</span></b>: ${esc(a.next_action)}</li>
        ${a.borderline_note ? `<li><b><span data-i18n=Borderline>Borderline</span></b>: ${esc(a.borderline_note)}</li>` : ""}
        <li><b>Data confidence: ${esc(LD_CONF[a.confidence] || a.confidence)}</b> — ${esc(a.confidence_reason)}</li>
        ${(a.time_flags || []).map((f) => `<li class="bad"><b><span data-i18n=Date&#32;check&#32;&#40;code&#41;>Date check (code)</span></b>: ${esc(f)}</li>`).join("")}</ul>
      <div class="dims">${dims}</div>`;
  }
  const factsHtml = a && a.facts && a.facts.length ? `<h4>Facts used in the assessment</h4><ul class="small">${a.facts.map((f) => `<li><b>${esc(f.id)}</b>
      <span class="badge ${f.kind === "list" ? "b-missing" : "b-verified"}">${LD_KIND[f.kind] || esc(f.kind)}</span> ${esc(f.fact)}
      ${/^https?:/.test(f.source) ? srcLink(f.source) : `<span class="muted">(${esc(f.source)})</span>`}</li>`).join("")}</ul>` : "";
  let enr = '<p class="muted"><span data-i18n=Not&#32;enriched&#32;yet&#46;>Not enriched yet.</span></p>';
  if (e) {
    const ev = e.evidence || {};
    const head = e.match === "exact" ? "✓ Identity verified (the organisation found online is this lead)" : e.match === "possible" ? "Possible match only (not used)" : "No verifiable match";
    enr = `<p>${head}${ev.value ? ": " + esc(ev.value) : ""} ${ev.source_url ? srcLink(ev.source_url) : ""}</p>`;
    const facts = Object.keys(LD_FACT).map((k) => [k, e[k]]).filter(([, f]) => f && f.value)
      .map(([k, f]) => `<li>${LD_FACT[k]}: ${esc(k === "size" ? `${f.value} ${f.unit || ""}` : f.value)} ${srcLink(f.source_url)} ${ldBadge(f.check)}</li>`);
    (e.events || []).forEach((f) => facts.push(`<li>Event (${esc(f.date || "date unknown")}): ${esc(f.value)} ${srcLink(f.source_url)} ${ldBadge(f.check)}</li>`));
    if (facts.length) enr += `<ul>${facts.join("")}</ul>`;
    if (e.rejected.length) {
      enr += `<h4>Rejected namesakes</h4><ul>${e.rejected.map((r) => `<li>${r.url ? srcLink(r.url, r.name) : esc(r.name)}${r.location ? ` (${esc(r.location)})` : ""}: ${esc(r.reason)}</li>`).join("")}</ul>`;
    }
  }
  let con;
  if (x.known_contact && x.known_contact.name) {
    const k = x.known_contact;
    con = `<p>${srcLink(k.url, k.name)} · ${esc(k.title)} <span class="badge ${k.verified ? "b-verified" : "b-unverified"}">${uiLabel(k.verified ? "Confirmed current on LinkedIn in ②" : "Public role source; LinkedIn not checked")}</span></p>`;
  } else con = "";
  if (x.contacts) {
    const ppl = x.contacts.people.map((c) => `<li>${c.source_url ? srcLink(c.source_url, c.name) : esc(c.name)} · ${esc(c.title)}${c.email ? ` · ${esc(c.email)}` : ""}
      ${c.linkedin_url ? srcLink(c.linkedin_url, "LinkedIn") : ""} ${ldBadge(c.check)}${c.decision_maker ? "" : ' <span class="muted"><span data-i18n=&#40;not&#32;a&#32;target&#32;role&#41;>(not a target role)</span></span>'}</li>`).join("");
    const g = x.contacts.generic || {};
    con += `<p class="small muted"><span data-i18n=Found&#32;by&#32;contact&#32;enrichment&#58;>Found by contact enrichment:</span></p>` + (ppl ? `<ul>${ppl}</ul>` : '<p class="muted"><span data-i18n=No&#32;named&#32;contact&#32;found&#46;>No named contact found.</span></p>')
      + ((g.email || g.phone) ? `<p>Generic contact: ${esc(g.email || "")} ${esc(g.phone || "")} ${srcLink(g.source_url)} ${ldBadge(g.check)}</p>` : "");
  }
  if (!con) con = `<p class="muted">${x.status === "research" ? "Identity not verified, so no contact search." : "Not enriched yet (only tier A leads with a verified identity)."}</p>`;
  const KIND = { enrich: "Account enrichment", contacts: "Contact enrichment" };
  // 评估 / 分档是整组一起跑的一次调用，这里只截出这条线索的那一段
  const batch = a ? (LD.assess_calls[LSET] || []).map((c, j) => c && `<button type="button" class="link bcall" data-j="${j}"
      title="All leads were sent in one call; this shows the instructions plus this lead's part">${j ? "Prioritisation" : "Assessment"} · ${esc(c.at)}</button>`).filter(Boolean) : [];
  const calls = [...(x.calls || []).map((c, j) => `<button type="button" class="link call" data-j="${j}">${KIND[c.kind] || c.kind} · ${esc(c.at)} · $${(c.usd || 0).toFixed(2)}</button>`), ...batch].join(" ");
  tr.innerHTML = `<td></td><td colspan="10"><div class="cols">
      <div>${left}</div>
      <div>${factsHtml}<h4>Enrichment</h4>${enr}<h4><span data-i18n=Contact>Contact</span></h4>${con}${calls ? `<h4>Prompts &amp; outputs</h4>${calls}` : ""}
        ${e ? '<div><button type="button" class="ghost small-btn redo"><span data-i18n=Re-enrich&#32;this&#32;lead>Re-enrich this lead</span></button></div>' : ""}</div>
    </div></td>`;
  $$(".call", tr).forEach((b) => b.addEventListener("click", () => showCall(x.calls[Number(b.dataset.j)], x.name)));
  $$(".bcall", tr).forEach((b) => b.addEventListener("click", () => {
    const j = Number(b.dataset.j);
    showCall(LD.assess_calls[LSET][j], `${j ? "Prioritisation" : "Assessment"} · ${x.name}`, x.id);
  }));
  const redo = $(".redo", tr);
  if (redo) redo.addEventListener("click", () => startJob(api().start_lead_enrich(LSET, [x.id])));
  return tr;
}

// 整组调用里截出一条线索：说明原文 + 这条线索的输入 + 这条线索的输出（分档那次再带上 start_with 里它的那条）
function leadSlice(r, id) {
  const sep = ["\nLeads and facts:\n", "\nAssessments:\n"].find((s) => r.prompt.includes(s));
  if (!sep) return null;
  try {
    const i = r.prompt.indexOf(sep), rows = JSON.parse(r.prompt.slice(i + sep.length)), out = JSON.parse(r.output);
    const inp = rows.find((y) => y.id === id), o = (out.leads || []).find((y) => y.id === id);
    if (!inp || !o) return null;
    const res = { leads: [o] };
    if (out.start_with) res.start_with = out.start_with.filter((s) => s.id === id);
    return { n: rows.length, prompt: `${r.prompt.slice(0, i + sep.length)}${JSON.stringify([inp], null, 1)}`, output: JSON.stringify(res, null, 1) };
  } catch (_) { return null; }
}

async function showCall(c, title, leadId) {
  const r = await api().get_call(c.raw);
  if (!r.ok) { toast(r.error, 5000); return; }
  let out = r.output;
  try { out = JSON.stringify(JSON.parse(r.output), null, 1); } catch (_) { /* 原样显示 */ }
  let prompt = r.prompt, note = "";
  const s = leadId ? leadSlice(r, leadId) : null;
  if (s) {
    ({ prompt, output: out } = s);
    note = `<p class="small muted">All ${s.n} leads were sent in this one call. Shown: the instructions verbatim, then only this lead's input and output; the other ${s.n - 1} leads are left out. The full call is under Prompts in the toolbar.</p>`;
  }
  const tool = r.tools.length ? `web_search (${esc(JSON.stringify(r.tools[0]))})` : "no web search";
  setGuideMode("none");
  I18n.text($("#help-title"), `Prompt & output · ${title}`);
  $("#help-body").innerHTML = `
    <p class="small muted">Model ${esc(r.model)} · ${tool} · ${esc(c.at)} · ${c.seconds || 0}s · $${(c.usd || 0).toFixed(3)}${s ? " (whole call)" : ""}</p>${note}
    <h3>Prompt (verbatim${s ? ", this lead only" : ""})</h3><pre class="call-pre">${esc(prompt)}</pre>
    ${r.queries.length ? `<h3>Searches the model ran</h3><ul>${r.queries.map((q) => `<li>${esc(q)}</li>`).join("")}</ul>` : ""}
    ${r.sources.length ? `<h3>Pages opened (${r.sources.length})</h3><ul class="small">${r.sources.map((u) => `<li>${srcLink(u, u)}</li>`).join("")}</ul>` : ""}
    <h3>Output (verbatim${s ? ", this lead only" : ""})</h3><pre class="call-pre">${esc(out)}</pre>
    <details><summary><span data-i18n=Output&#32;format&#32;&#40;JSON&#32;schema&#41;>Output format (JSON schema)</span></summary><pre class="call-pre">${esc(JSON.stringify(r.schema, null, 1))}</pre></details>`;
  $("#help-modal").hidden = false;
  $("#help-body").scrollTop = 0;
}

async function initPreferences() {
  const dialog = $("#settings-dialog"), language = $("#ui-language");
  const preferences = await api().get_ui_preferences();
  I18n.setLanguage(preferences.language);
  language.value = I18n.language;
  $("#settings-open").addEventListener("click", () => dialog.showModal());
  $("#settings-close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", e => { if (e.target === dialog) dialog.close(); });
  language.addEventListener("change", async () => {
    language.disabled = true;
    $("#settings-error").hidden = true;
    try {
      const saved = await api().save_ui_preferences(language.value);
      I18n.setLanguage(saved.language);
      if (!$("#help-modal").hidden && GUIDE.mode === "read") await openGuide();
    } catch (error) {
      language.value = I18n.language;
      $("#settings-error").textContent = String(error);
      $("#settings-error").hidden = false;
    } finally { language.disabled = false; }
  });
}
