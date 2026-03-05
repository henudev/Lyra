const state = {
  versions: [],
  instances: [],
  configHistory: [],
  selectedConfigVersion: "",
  selectedConfigFile: "",
  editorMaximized: false,
};

const el = {
  refreshAll: document.getElementById("refresh-all"),
  openConfigModal: document.getElementById("open-config-modal"),
  closeConfigModal: document.getElementById("close-config-modal"),
  configModal: document.getElementById("config-modal"),
  refreshConfigs: document.getElementById("refresh-configs"),
  createForm: document.getElementById("create-form"),
  configEditorForm: document.getElementById("config-editor-form"),
  userId: document.getElementById("user-id"),
  configVersion: document.getElementById("config-version"),
  image: document.getElementById("image"),
  instanceList: document.getElementById("instance-list"),
  instanceCount: document.getElementById("instance-count"),
  healthDocker: document.getElementById("health-docker"),
  healthImage: document.getElementById("health-image"),
  healthConfig: document.getElementById("health-config"),
  configHistory: document.getElementById("config-history"),
  baseVersion: document.getElementById("base-version"),
  targetVersion: document.getElementById("target-version"),
  configFileSelect: document.getElementById("config-file-select"),
  configNote: document.getElementById("config-note"),
  configContent: document.getElementById("config-content"),
  importConfigFileBtn: document.getElementById("import-config-file"),
  importConfigFileInput: document.getElementById("import-config-file-input"),
  formatJson: document.getElementById("format-json"),
  toggleEditorSize: document.getElementById("toggle-editor-size"),
  jsonStatus: document.getElementById("json-status"),
  configPreview: document.getElementById("config-preview"),
  modalShell: document.querySelector(".modal-shell"),
  editorHint: document.getElementById("editor-hint"),
  toast: document.getElementById("toast"),
};

const api = {
  async get(path) {
    const res = await fetch(path);
    const data = await parseJson(res);
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  },
  async post(path, body = {}) {
    const res = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await parseJson(res);
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  },
  async del(path) {
    const res = await fetch(path, { method: "DELETE" });
    const data = await parseJson(res);
    if (!res.ok && res.status !== 204) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  },
};

async function parseJson(res) {
  const text = await res.text();
  if (!text) return {};
  try {
    return JSON.parse(text);
  } catch {
    return { error: text };
  }
}

function showToast(message, level = "info") {
  el.toast.textContent = message;
  el.toast.className = `toast ${level}`;
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => {
    el.toast.className = "toast hidden";
  }, 3200);
}

function badgeClass(status) {
  if (status === "running") return "running";
  if (status === "error") return "error";
  if (status === "missing") return "missing";
  return "exited";
}

function formatTime(v) {
  if (!v) return "-";
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return v;
  return d.toLocaleString();
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function isSemver(value) {
  return /^\d+\.\d+\.\d+$/.test((value || "").trim());
}

function createInstanceCard(inst) {
  const status = inst.runtime_status || "unknown";

  const card = document.createElement("article");
  card.className = "instance-card";
  card.innerHTML = `
    <div class="instance-top">
      <h3 class="instance-title">${escapeHtml(inst.user_id)}</h3>
      <span class="badge ${badgeClass(status)}">${status}</span>
    </div>
    <div class="meta-grid">
      <div>容器名<strong>${escapeHtml(inst.container_name)}</strong></div>
      <div>访问地址<strong>http://127.0.0.1:${escapeHtml(inst.host_port)}</strong></div>
      <div>配置版本<strong>${escapeHtml(inst.config_version)}</strong></div>
      <div>镜像<strong>${escapeHtml(inst.image)}</strong></div>
      <div>容器 ID<strong>${escapeHtml(inst.container_id || "-")}</strong></div>
      <div>更新时间<strong>${escapeHtml(formatTime(inst.updated_at))}</strong></div>
    </div>
    ${inst.last_error ? `<p style="margin:0;color:#c93333;font-size:0.85rem;">错误：${escapeHtml(inst.last_error)}</p>` : ""}
    <div class="actions">
      <button class="btn small" data-action="start" data-id="${inst.id}">启动</button>
      <button class="btn small" data-action="stop" data-id="${inst.id}">停止</button>
      <button class="btn small" data-action="restart" data-id="${inst.id}">重启</button>
      <button class="btn small" data-action="reset-config" data-id="${inst.id}">重置配置</button>
      <button class="btn small danger" data-action="delete" data-id="${inst.id}">删除</button>
    </div>
  `;
  return card;
}

function renderInstances() {
  el.instanceList.innerHTML = "";
  el.instanceCount.textContent = `${state.instances.length} instances`;

  if (state.instances.length === 0) {
    const empty = document.createElement("p");
    empty.className = "mono";
    empty.textContent = "暂无实例，请先创建用户实例。";
    el.instanceList.appendChild(empty);
    return;
  }

  state.instances
    .slice()
    .sort((a, b) => a.user_id.localeCompare(b.user_id))
    .forEach((inst) => el.instanceList.appendChild(createInstanceCard(inst)));
}

function renderVersions(preferredValue = "") {
  const current = preferredValue || el.configVersion.value;
  el.configVersion.innerHTML = "";

  if (!state.versions.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "无可用版本";
    el.configVersion.appendChild(opt);
    return;
  }

  state.versions.forEach((v) => {
    const opt = document.createElement("option");
    opt.value = v;
    opt.textContent = v;
    el.configVersion.appendChild(opt);
  });

  if (current && state.versions.includes(current)) {
    el.configVersion.value = current;
  } else {
    el.configVersion.value = state.versions[state.versions.length - 1];
  }
}

function renderConfigHistory() {
  el.configHistory.innerHTML = "";
  if (!state.configHistory.length) {
    const empty = document.createElement("p");
    empty.className = "mono";
    empty.textContent = "暂无配置历史";
    el.configHistory.appendChild(empty);
    return;
  }

  state.configHistory
    .slice()
    .reverse()
    .forEach((item) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `history-item${item.version === state.selectedConfigVersion ? " active" : ""}`;
      btn.dataset.version = item.version;
      btn.innerHTML = `
        <div class="line-1">
          <span>${escapeHtml(item.version)}</span>
          ${item.is_latest ? '<span class="latest-tag">latest</span>' : ""}
        </div>
        <div class="line-2">base: ${escapeHtml(item.base_version || "-")}</div>
        <div class="line-2">time: ${escapeHtml(formatTime(item.created_at))}</div>
        <div class="line-2">note: ${escapeHtml(item.note || "-")}</div>
      `;
      el.configHistory.appendChild(btn);
    });
}

function renderBaseVersionOptions(selected = "") {
  const current = selected ?? "";
  el.baseVersion.innerHTML = "";

  const empty = document.createElement("option");
  empty.value = "";
  empty.textContent = "（空）使用当前默认版本";
  el.baseVersion.appendChild(empty);

  state.versions.forEach((version) => {
    const opt = document.createElement("option");
    opt.value = version;
    opt.textContent = version;
    el.baseVersion.appendChild(opt);
  });

  if (current && state.versions.includes(current)) {
    el.baseVersion.value = current;
  } else {
    el.baseVersion.value = "";
  }
}

function renderConfigFileOptions(files, selected) {
  el.configFileSelect.innerHTML = "";
  if (!files || files.length === 0) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "无可编辑文件";
    el.configFileSelect.appendChild(opt);
    return;
  }

  files.forEach((file) => {
    const opt = document.createElement("option");
    opt.value = file;
    opt.textContent = file;
    el.configFileSelect.appendChild(opt);
  });
  el.configFileSelect.value = selected;
}

function updateJsonRender() {
  const raw = el.configContent.value || "";
  const isJsonFile = (state.selectedConfigFile || "").toLowerCase().endsWith(".json");

  if (!raw.trim()) {
    el.jsonStatus.textContent = "JSON 状态：待检测";
    el.jsonStatus.className = "mono";
    el.configPreview.textContent = "暂无内容";
    return;
  }

  if (!isJsonFile) {
    el.jsonStatus.textContent = "JSON 状态：当前文件非 JSON，仅展示原文";
    el.jsonStatus.className = "mono";
    el.configPreview.textContent = raw;
    return;
  }

  try {
    const parsed = JSON.parse(raw);
    el.jsonStatus.textContent = "JSON 状态：合法";
    el.jsonStatus.className = "mono ok";
    el.configPreview.textContent = JSON.stringify(parsed, null, 2);
  } catch (err) {
    el.jsonStatus.textContent = `JSON 状态：不合法（${err.message}）`;
    el.jsonStatus.className = "mono bad";
    el.configPreview.textContent = raw;
  }
}

function toggleEditorSize() {
  state.editorMaximized = !state.editorMaximized;
  el.modalShell.classList.toggle("editor-maximized", state.editorMaximized);
  el.toggleEditorSize.textContent = state.editorMaximized ? "恢复默认大小" : "全屏编辑";
}

function formatJsonContent() {
  if (!(state.selectedConfigFile || "").toLowerCase().endsWith(".json")) {
    showToast("当前文件不是 JSON，无法自动格式化", "error");
    return;
  }
  try {
    const parsed = JSON.parse(el.configContent.value || "");
    el.configContent.value = JSON.stringify(parsed, null, 2);
    updateJsonRender();
    showToast("JSON 已格式化");
  } catch (err) {
    showToast(`JSON 格式化失败：${err.message}`, "error");
  }
}

function setEditorHint(text) {
  el.editorHint.textContent = text;
}

function openConfigModal() {
  el.configModal.classList.remove("hidden");
  document.body.classList.add("modal-open");
}

function closeConfigModal() {
  el.configModal.classList.add("hidden");
  document.body.classList.remove("modal-open");
  if (state.editorMaximized) {
    toggleEditorSize();
  }
}

async function refreshHealth() {
  const health = await api.get("/api/health");
  el.healthDocker.textContent = health.docker || "-";
  el.healthImage.textContent = health.default_image || "-";
  el.healthConfig.textContent = health.default_config_version || "-";
}

async function refreshVersions(preferredValue = "") {
  const data = await api.get("/api/config-versions");
  state.versions = data.versions || [];
  renderVersions(preferredValue);
}

async function refreshConfigHistory() {
  const data = await api.get("/api/default-configs");
  state.configHistory = data.items || [];
  renderConfigHistory();
  renderBaseVersionOptions(el.baseVersion.value);
}

async function refreshInstances() {
  const data = await api.get("/api/instances");
  state.instances = data.instances || [];
  renderInstances();
}

async function loadConfigVersion(version, filePath = "") {
  if (!version) return;
  const query = filePath ? `?file=${encodeURIComponent(filePath)}` : "";
  const data = await api.get(`/api/default-configs/${encodeURIComponent(version)}${query}`);

  state.selectedConfigVersion = data.version;
  state.selectedConfigFile = data.selected_file;
  renderBaseVersionOptions(el.baseVersion.value);
  el.configContent.value = data.content || "";
  renderConfigFileOptions(data.files || [], data.selected_file);
  renderConfigHistory();
  renderVersions(data.version);
  setEditorHint(`当前编辑: ${data.version}/${data.selected_file}`);
  updateJsonRender();
}

async function ensureEditorLoaded() {
  if (!state.configHistory.length) return;
  const allVersions = state.configHistory.map((item) => item.version);
  const target = allVersions.includes(state.selectedConfigVersion)
    ? state.selectedConfigVersion
    : state.configHistory[state.configHistory.length - 1].version;
  await loadConfigVersion(target);
}

async function refreshAll() {
  try {
    await Promise.all([refreshHealth(), refreshInstances()]);
    await refreshVersions(el.configVersion.value || state.selectedConfigVersion);
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function handleCreate(e) {
  e.preventDefault();
  const payload = {
    userId: el.userId.value.trim(),
    configVersion: el.configVersion.value,
  };
  if (el.image.value.trim()) {
    payload.image = el.image.value.trim();
  }

  try {
    await api.post("/api/instances", payload);
    showToast("实例创建请求已完成");
    el.userId.value = "";
    el.image.value = "";
    await refreshInstances();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function handleActionClick(e) {
  const btn = e.target.closest("button[data-action]");
  if (!btn) return;

  const action = btn.dataset.action;
  const id = btn.dataset.id;

  try {
    if (action === "delete") {
      if (!window.confirm("确认删除该实例？会强制删除对应容器。")) return;
      await api.del(`/api/instances/${id}`);
      showToast("实例已删除");
    } else if (action === "reset-config") {
      if (!window.confirm("确认重置配置？系统会备份后恢复默认配置。")) return;
      await api.post(`/api/instances/${id}/reset-config`, { configVersion: el.configVersion.value });
      showToast("配置已重置");
    } else {
      await api.post(`/api/instances/${id}/${action}`);
      showToast(`实例操作成功：${action}`);
    }
    await refreshInstances();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function handleConfigSave(e) {
  e.preventDefault();

  if (!state.selectedConfigVersion || !state.selectedConfigFile) {
    showToast("请先选择一个历史版本和文件", "error");
    return;
  }

  const targetVersion = (el.targetVersion.value || "").trim();
  if (!isSemver(targetVersion)) {
    showToast("保存版本号必须是 x.y.z 格式，例如 1.0.0", "error");
    return;
  }

  if ((state.selectedConfigFile || "").toLowerCase().endsWith(".json")) {
    try {
      JSON.parse(el.configContent.value || "");
    } catch (err) {
      showToast(`JSON 内容不合法：${err.message}`, "error");
      return;
    }
  }

  const payload = {
    baseVersion: el.baseVersion.value || "",
    targetVersion,
    note: el.configNote.value.trim(),
    updates: [
      {
        path: state.selectedConfigFile,
        content: el.configContent.value,
      },
    ],
  };

  try {
    const result = await api.post("/api/default-configs", payload);
    showToast(`已保存新版本 ${result.version}`);
    el.configNote.value = "";
    el.targetVersion.value = "";
    await refreshVersions(result.version);
    await refreshConfigHistory();
    await loadConfigVersion(result.version, state.selectedConfigFile);
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function handleHistoryClick(e) {
  const target = e.target.closest("button[data-version]");
  if (!target) return;

  const version = target.dataset.version;
  try {
    await loadConfigVersion(version);
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function handleFileSelectChange() {
  if (!state.selectedConfigVersion) return;
  try {
    await loadConfigVersion(state.selectedConfigVersion, el.configFileSelect.value);
  } catch (err) {
    showToast(err.message, "error");
  }
}

function handleEditorContentInput() {
  updateJsonRender();
}

function handleFormatJson() {
  formatJsonContent();
}

function handleToggleEditorSize() {
  toggleEditorSize();
}

function handleImportConfigFileClick() {
  el.importConfigFileInput.click();
}

async function handleImportConfigFileChange() {
  const file = el.importConfigFileInput.files && el.importConfigFileInput.files[0];
  if (!file) return;
  if (file.size > 1024 * 1024) {
    showToast("导入文件过大，限制 1MB", "error");
    el.importConfigFileInput.value = "";
    return;
  }

  try {
    const content = await file.text();
    el.configContent.value = content;
    updateJsonRender();
    showToast(`已导入文件：${file.name}`);
  } catch (err) {
    showToast(`导入失败：${err.message}`, "error");
  } finally {
    el.importConfigFileInput.value = "";
  }
}

async function handleRefreshConfigs() {
  try {
    await refreshConfigHistory();
    await ensureEditorLoaded();
    showToast("配置历史已刷新");
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function handleOpenConfigModal() {
  openConfigModal();
  setEditorHint("正在加载默认配置历史...");
  el.configPreview.textContent = "加载中...";
  el.jsonStatus.textContent = "JSON 状态：待检测";
  el.jsonStatus.className = "mono";
  try {
    await refreshConfigHistory();
    await ensureEditorLoaded();
    if (!state.selectedConfigVersion) {
      setEditorHint("暂无可编辑的默认配置版本");
      el.configPreview.textContent = "暂无内容";
    }
  } catch (err) {
    setEditorHint("加载失败，请点击“刷新历史”重试");
    el.configPreview.textContent = "加载失败";
    showToast(err.message, "error");
  }
}

function handleCloseConfigModal() {
  closeConfigModal();
}

function handleModalBackdropClick(e) {
  if (e.target === el.configModal) {
    closeConfigModal();
  }
}

function handleKeydown(e) {
  if (e.key === "Escape" && !el.configModal.classList.contains("hidden")) {
    closeConfigModal();
  }
}

function bind() {
  el.refreshAll.addEventListener("click", refreshAll);
  el.openConfigModal.addEventListener("click", handleOpenConfigModal);
  el.closeConfigModal.addEventListener("click", handleCloseConfigModal);
  el.configModal.addEventListener("click", handleModalBackdropClick);
  window.addEventListener("keydown", handleKeydown);
  el.refreshConfigs.addEventListener("click", handleRefreshConfigs);
  el.createForm.addEventListener("submit", handleCreate);
  el.configEditorForm.addEventListener("submit", handleConfigSave);
  el.configContent.addEventListener("input", handleEditorContentInput);
  el.importConfigFileBtn.addEventListener("click", handleImportConfigFileClick);
  el.importConfigFileInput.addEventListener("change", handleImportConfigFileChange);
  el.formatJson.addEventListener("click", handleFormatJson);
  el.toggleEditorSize.addEventListener("click", handleToggleEditorSize);
  el.instanceList.addEventListener("click", handleActionClick);
  el.configHistory.addEventListener("click", handleHistoryClick);
  el.configFileSelect.addEventListener("change", handleFileSelectChange);
}

(async function boot() {
  bind();
  await refreshAll();
  renderBaseVersionOptions(el.baseVersion.value);
  updateJsonRender();
})();
