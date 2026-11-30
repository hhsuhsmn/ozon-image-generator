"use strict";
const el = (id) => document.getElementById(id);
const escapeHTML = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) =>
  ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[ch]);
const sourceName = {hero:"主图", benefit:"卖点", detail:"细节", function:"功能", size:"尺寸", scene:"场景"};
const statusName = {running:"运行中", prepared:"已准备", paused:"待处理", done:"已完成",
  blocked:"待补齐", pending:"等待", failed:"失败"};
const artifactName = {"01-evidence.json":"商品证据", "02-facts.json":"事实与文案", "02-reference-analysis.json":"参考分析",
  "03-plan.json":"套图规划", "04-generation.json":"生成记录", "05-review.json":"质检报告"};
let state, selectedSource = null, selectedSku = null, selectedJob = null, checked = new Set();
let productKey, jobKey, busy = false, polling = false, imageReady = false;

function notice(message) {
  el("notice").hidden = !message;
  el("notice").textContent = message || "";
}

async function refresh() {
  if (polling) return;
  polling = true;
  try {
    const response = await fetch("/api/status", {cache:"no-store"});
    if (!response.ok) throw Error("无法读取工作台状态。");
    const current = await response.json();
    if (!state || el("settings").hidden) {
      for (const [key, value] of Object.entries(current.paths)) el("settings-form").elements.namedItem(key).value = value;
    }
    state = current;
    if (!state.sources.some((row) => row.id === selectedSource)) {
      selectedSource = state.sources[0]?.id ?? null;
      selectedSku = null;
    }
    if (!state.jobs.some((row) => row.id === selectedJob)) pickJob(state.jobs[0]?.id ?? null);
    render();
  } catch (error) {
    notice(error.message);
  } finally { polling = false; }
}

function product() { return state?.sources.find(row => row.id === selectedSource); }
function pickJob(id) { selectedJob = id; checked = new Set(); jobKey = null; }
const fileUrl = (job, name) => "/files/" + encodeURIComponent(job.id) + "/" + name.split("/").map(encodeURIComponent).join("/");

function render() {
  const current = product();
  el("api-state").textContent = state.reasoning_ready ? "推理已配置" : "等待推理配置";
  el("api-state").classList.toggle("warn", !state.reasoning_ready);
  el("ref-state").textContent = state.reference_count ? `${state.reference_count} 张参考图` : "未放入参考图";
  el("ref-state").classList.toggle("warn", !state.reference_count);
  el("inbox-count").textContent = `${state.sources.length} 份有效采集${state.ignored ? " · 已跳过 " + state.ignored + " 份其他 JSON" : ""}`;
  el("files").innerHTML = state.sources.length ? state.sources.map(row =>
    `<button class="file" type="button" data-source="${row.id}" aria-current="${row.id === selectedSource}">
      <strong>${escapeHTML(row.title)}</strong><small>${row.offer} · ${row.skus.length || "无独立"} SKU · ${row.photos} 张采集图</small></button>`
  ).join("") : '<p class="muted">将采集器导出的 JSON 放进下载目录。列表会自动更新。</p>';
  const newKey = current && `${current.id}/${current.updated}`;
  if (newKey !== productKey) {
    productKey = newKey;
    if (current && current.skus.length <= 1) selectedSku = 0;
    if (current && selectedSku !== null && selectedSku >= Math.max(1, current.skus.length)) selectedSku = null;
    el("product").innerHTML = current ?
      `<h3>${escapeHTML(current.title)}</h3><div class="product-meta">
      <a href="${escapeHTML(current.url)}" target="_blank" rel="noreferrer">查看 1688 商品</a>
      <span class="muted">${escapeHTML(current.file)}</span></div>
      ${current.skus.length ? `<label>处理的 SKU<select id="sku"><option value="">请选择</option>${current.skus.map((sku, index) =>
          `<option value="${index}">${escapeHTML(sku.name)}${sku.photo ? "" : " · 无独立图片"}</option>`).join("")}</select></label>`
          : '<p class="muted">采集记录未包含独立规格。</p>'}` : '<p class="muted">选择一份采集文件。</p>';
    if (el("sku")) {
      el("sku").value = selectedSku ?? "";
      el("sku").onchange = ({target}) => { selectedSku = target.value === "" ? null : Number(target.value); buttons(); };
    }
  }
  el("actions").hidden = !current;
  el("image-api").disabled = !state.image_ready;
  if (!state.image_ready || !imageReady) el("image-api").checked = state.image_ready;
  imageReady = state.image_ready;
  buttons();
  el("jobs").innerHTML = state.jobs.map(job =>
    `<button class="job" type="button" data-job="${job.id}" aria-current="${job.id === selectedJob}">
      <strong>${escapeHTML(job.title)}</strong><small>${statusName[job.state]}</small></button>`).join("");
  const job = state.jobs.find(row => row.id === selectedJob);
  const nextJobKey = JSON.stringify(job);
  if (nextJobKey !== jobKey) {
    jobKey = nextJobKey;
    drawJob(job);
  }
}

function buttons() {
  for (const id of ["generate", "prepare"]) el(id).disabled = busy || selectedSku === null || !selectedSource;
}

function drawJob(job) {
  if (!job) { el("job-detail").innerHTML = '<p class="muted">生成任务及图片会显示在这里。</p>'; return; }
  for (const key of job.confirmed) checked.add(key);
  const allowEdit = job.state !== "running" && job.stages.understand !== "done";
  const needsMatch = allowEdit && job.multiple_skus && job.assets.length && !job.assets.some(item => item.id.startsWith("sku-"));
  const url = (name) => escapeHTML(fileUrl(job, name));
  el("job-detail").innerHTML = `<div class="job-info">
    <p class="muted location">${escapeHTML(job.folder)}</p>
    ${job.sku_name ? `<p>本次 SKU：<strong>${escapeHTML(job.sku_name)}</strong></p>` : ""}
    <ol class="steps">${Object.entries(state.stage_labels).map(([key,label]) => {
      const value = job.stages[key] || "pending";
      return `<li class="${escapeHTML(value)}"><span>${escapeHTML(label)}</span><small>${statusName[value] || ""}</small></li>`;
    }).join("")}</ol>
    ${job.error ? `<p class="notice">${escapeHTML(job.error)}</p>` : ""}
    ${job.failed_assets ? `<p class="muted">${job.failed_assets} 张采集图片未保存，详情见商品证据。</p>` : ""}
    ${job.assets.length && job.multiple_skus && allowEdit ? `<h3>核对所选 SKU 的其他图片</h3>
      ${needsMatch ? '<p class="muted">没有独立 SKU 图。只勾选同规格、同款式的共用图，确认后继续生成。</p>' : ""}
      <div class="assets">${job.assets.filter(item => !item.id.startsWith("sku-")).map(item =>
        `<label><img loading="lazy" src="${url(item.file)}" alt=""><span>
          <input type="checkbox" data-asset="${escapeHTML(item.id)}" ${checked.has(item.id) ? "checked" : ""}>
          ${escapeHTML(item.id)}</span></label>`).join("")}</div>` : ""}
    <div class="button-row">${job.stages.review !== "done" && job.state !== "running" ?
      `<button type="button" data-action="resume" ${needsMatch && !checked.size ? "disabled" : ""}>继续生成</button>` : ""}
      <button type="button" class="secondary" data-action="open">打开输出目录</button></div>
    ${job.images.length ? `<h3>成图 ${job.images.length} 张${job.qc_flags ? ` · ${job.qc_flags} 张待复核` : ""}</h3>
    <div class="gallery">${job.images.map(image => `<a href="${url(image.file)}" target="_blank" rel="noreferrer">
      <img loading="lazy" src="${url(image.file)}" alt="${escapeHTML(image.headline)}"><span>${sourceName[image.kind] || ""}</span></a>`).join("")}</div>` : ""}
    <div class="artifact-links">${job.artifacts.filter(name => artifactName[name]).map(name =>
      `<a href="${url(name)}" target="_blank" rel="noreferrer">${artifactName[name]}</a>`).join("")}</div>
  </div>`;
}

async function post(endpoint, payload) {
  if (busy || !state) return;
  busy = true; buttons(); notice(null);
  try {
    const response = await fetch(endpoint, {method:"POST", headers:{"Content-Type":"application/json", "X-Workbench-Token":state.token},
      body:JSON.stringify(payload)});
    const result = await response.json();
    if (!response.ok) throw Error(result.error || "操作未完成。");
    if (result.id) pickJob(result.id);
    if (endpoint === "/api/settings") el("settings").hidden = true;
    await refresh();
  } catch (error) { notice(error.message); }
  finally { busy = false; buttons(); }
}

el("toggle-settings").onclick = () => { el("settings").hidden = !el("settings").hidden; };
el("settings-form").onsubmit = (event) => { event.preventDefault(); post("/api/settings", Object.fromEntries(new FormData(event.currentTarget))); };
el("files").onclick = (event) => {
  const id = event.target.closest("[data-source]")?.dataset.source;
  if (id && id !== selectedSource) { selectedSku = null; selectedSource = id; render(); }
};
el("jobs").onclick = (event) => {
  const id = event.target.closest("[data-job]")?.dataset.job;
  if (id && id !== selectedJob) { pickJob(id); render(); }
};
el("job-detail").onchange = (event) => {
  const {target} = event;
  if (!target.dataset.asset) return;
  target.checked ? checked.add(target.dataset.asset) : checked.delete(target.dataset.asset);
  const job = state?.jobs.find(row => row.id === selectedJob);
  const resume = el("job-detail").querySelector('[data-action="resume"]');
  if (resume && job?.multiple_skus && !job.assets.some(item => item.id.startsWith("sku-"))) {
    resume.disabled = !checked.size;
  }
};
el("job-detail").onclick = (event) => {
  const action = event.target.closest("[data-action]")?.dataset.action;
  if (action === "resume") {
    const row = state.jobs.find(job => job.id === selectedJob);
    const request = {id:selectedJob};
    if (row.stages.understand !== "done" && row.multiple_skus && row.assets.length) request.confirmed = [...checked];
    post("/api/resume", request);
  }
  if (action === "open") post("/api/open", {id:selectedJob});
};
for (const [id, until] of [["generate","review"],["prepare","prepare"]]) {
  el(id).onclick = () => post("/api/generate", {source:selectedSource, sku:selectedSku, until, image_api:el("image-api").checked});
}
refresh(); setInterval(refresh, 3000);
