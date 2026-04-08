const state = {
  data: null,
  contextTarget: null,
};

const els = {
  breadcrumbs: document.getElementById("breadcrumbs"),
  fileList: document.getElementById("fileList"),
  cwdCard: document.getElementById("cwdCard"),
  eventsPanel: document.getElementById("eventsPanel"),
  shellHistory: document.getElementById("shellHistory"),
  terminalOutput: document.getElementById("terminalOutput"),
  terminalForm: document.getElementById("terminalForm"),
  terminalInput: document.getElementById("terminalInput"),
  selectionInfo: document.getElementById("selectionInfo"),
  backBtn: document.getElementById("backBtn"),
  forwardBtn: document.getElementById("forwardBtn"),
  refreshBtn: document.getElementById("refreshBtn"),
  newFileBtn: document.getElementById("newFileBtn"),
  newFolderBtn: document.getElementById("newFolderBtn"),
  openBtn: document.getElementById("openBtn"),
  renameBtn: document.getElementById("renameBtn"),
  copyBtn: document.getElementById("copyBtn"),
  moveBtn: document.getElementById("moveBtn"),
  deleteBtn: document.getElementById("deleteBtn"),
  contextMenu: document.getElementById("contextMenu"),
};

async function request(path, payload = undefined) {
  const response = await fetch(path, {
    method: payload ? "POST" : "GET",
    headers: payload ? { "Content-Type": "application/json" } : {},
    body: payload ? JSON.stringify(payload) : undefined,
  });
  const data = await response.json();
  if (!response.ok || data.ok === false) {
    throw new Error(data.error || "Erreur inconnue");
  }
  return data;
}

function formatSize(value) {
  if (value === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let size = value;
  let idx = 0;
  while (size >= 1024 && idx < units.length - 1) {
    size /= 1024;
    idx += 1;
  }
  return `${size.toFixed(size >= 10 || idx === 0 ? 0 : 1)} ${units[idx]}`;
}

function relativeParent(path) {
  const parts = path.split("/").filter(Boolean);
  parts.pop();
  return `/${parts.join("/")}` || "/";
}

function updateState(next) {
  state.data = next.state || next;
  render();
}

function renderBreadcrumbs() {
  const cwd = state.data.cwd;
  const parts = cwd.split("/").filter(Boolean);
  const crumbs = [{ label: "/", path: "/" }];
  let current = "";
  for (const part of parts) {
    current += `/${part}`;
    crumbs.push({ label: part, path: current });
  }
  els.breadcrumbs.innerHTML = "";
  crumbs.forEach((crumb, index) => {
    const button = document.createElement("button");
    button.className = `crumb${index === crumbs.length - 1 ? " active" : ""}`;
    button.textContent = crumb.label;
    button.addEventListener("click", () => openPath(crumb.path));
    els.breadcrumbs.appendChild(button);
  });
}

function renderFiles() {
  els.fileList.innerHTML = "";
  const selected = state.data.selected;
  for (const item of state.data.items) {
    const row = document.createElement("div");
    row.className = `file-row${selected === item.path ? " selected" : ""}`;
    row.draggable = true;
    row.dataset.path = item.path;

    row.innerHTML = `
      <div class="file-name">
        <span>${item.isDir ? "▣" : "•"}</span>
        <span class="file-label">${item.name}</span>
      </div>
      <span>${item.isDir ? "Dossier" : "Fichier"}</span>
      <span>${item.isDir ? "—" : formatSize(item.size)}</span>
    `;

    row.addEventListener("click", () => selectItem(item.path));
    row.addEventListener("dblclick", () => {
      selectItem(item.path);
      if (item.isDir) {
        openPath(item.path);
      }
    });
    row.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      selectItem(item.path);
      openContextMenu(event.clientX, event.clientY, item.path);
    });
    row.addEventListener("dragstart", (event) => {
      event.dataTransfer.setData("text/plain", item.path);
      event.dataTransfer.effectAllowed = "copyMove";
    });
    row.addEventListener("dragover", (event) => {
      if (item.isDir) {
        event.preventDefault();
        event.dataTransfer.dropEffect = event.ctrlKey ? "copy" : "move";
      }
    });
    row.addEventListener("drop", async (event) => {
      if (!item.isDir) return;
      event.preventDefault();
      const source = event.dataTransfer.getData("text/plain");
      const mode = event.ctrlKey ? "copy" : "move";
      if (source && source !== item.path) {
        await transferItem(source, item.path, mode);
      }
    });
    els.fileList.appendChild(row);
  }
}

function renderEvents() {
  els.eventsPanel.innerHTML = state.data.events
    .map(
      (event) => `
        <div class="event">
          <div class="event-kind">${event.kind}</div>
          <div>${event.message}</div>
          ${event.command ? `<div class="muted history-command">${event.command}</div>` : ""}
        </div>
      `
    )
    .join("");
}

function renderShellHistory() {
  const escapeHtml = (value) =>
    value
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;");

  els.shellHistory.innerHTML = state.data.shellLog
    .map(
      (entry) => `
        <div class="history-entry">
          <div class="history-command">$ ${escapeHtml(entry.command)}</div>
          <div class="muted">${escapeHtml(entry.cwdBefore)} -> ${escapeHtml(entry.cwdAfter)}</div>
          ${entry.output ? `<div>${escapeHtml(entry.output)}</div>` : ""}
        </div>
      `
    )
    .join("");
}

function renderMeta() {
  const selected = state.data.items.find((item) => item.path === state.data.selected);
  els.cwdCard.textContent = state.data.cwd;
  els.selectionInfo.textContent = selected
    ? `${selected.name} · ${selected.isDir ? "dossier" : "fichier"}`
    : "Aucune sélection";
  els.backBtn.disabled = !state.data.history.canGoBack;
  els.forwardBtn.disabled = !state.data.history.canGoForward;
}

function render() {
  renderBreadcrumbs();
  renderFiles();
  renderEvents();
  renderShellHistory();
  renderMeta();
}

async function loadState() {
  const data = await request("/api/state");
  updateState(data);
}

async function selectItem(path) {
  const data = await request("/api/select", { path });
  updateState(data);
}

async function openPath(path) {
  const data = await request("/api/open", { path });
  updateState(data);
}

async function runHistory(direction) {
  const data = await request("/api/history", { direction });
  updateState(data);
}

async function createItem(kind) {
  const defaultName = kind === "folder" ? "nouveau-dossier" : "nouveau-fichier.txt";
  const name = window.prompt(`Nom du ${kind === "folder" ? "dossier" : "fichier"} :`, defaultName);
  if (!name) return;
  const data = await request("/api/create", { kind, name });
  updateState(data);
}

function getSelected() {
  const item = state.data.items.find((entry) => entry.path === state.data.selected);
  if (!item) {
    throw new Error("Sélectionne d'abord un élément");
  }
  return item;
}

async function renameSelected() {
  const selected = getSelected();
  const targetName = window.prompt("Nouveau nom :", selected.name);
  if (!targetName || targetName === selected.name) return;
  const data = await request("/api/rename", { source: selected.path, targetName });
  updateState(data);
}

async function deleteSelected() {
  const selected = getSelected();
  const confirmed = window.confirm(`Supprimer ${selected.name} ?`);
  if (!confirmed) return;
  const data = await request("/api/delete", { paths: [selected.path] });
  updateState(data);
}

async function transferItem(source, destinationDir, mode) {
  const data = await request("/api/transfer", { source, destinationDir, mode });
  updateState(data);
}

async function copyOrMoveSelected(mode) {
  const selected = getSelected();
  const destinationDir = window.prompt(
    `${mode === "copy" ? "Copier" : "Déplacer"} vers quel dossier ?`,
    state.data.cwd
  );
  if (!destinationDir) return;
  await transferItem(selected.path, destinationDir, mode);
}

async function openSelected() {
  const selected = getSelected();
  if (selected.isDir) {
    await openPath(selected.path);
    return;
  }
  els.terminalOutput.textContent = `Fichier sélectionné : ${selected.path}`;
}

function openContextMenu(x, y, path) {
  state.contextTarget = path;
  els.contextMenu.style.left = `${x}px`;
  els.contextMenu.style.top = `${y}px`;
  els.contextMenu.classList.remove("hidden");
}

function closeContextMenu() {
  els.contextMenu.classList.add("hidden");
  state.contextTarget = null;
}

async function runShell(command) {
  const data = await request("/api/shell", { command });
  updateState(data);
  els.terminalOutput.textContent = data.output || "(aucune sortie)";
}

els.terminalForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const command = els.terminalInput.value.trim();
  if (!command) return;
  try {
    await runShell(command);
    els.terminalInput.value = "";
  } catch (error) {
    els.terminalOutput.textContent = error.message;
  }
});

els.backBtn.addEventListener("click", () => runHistory("back").catch(showError));
els.forwardBtn.addEventListener("click", () => runHistory("forward").catch(showError));
els.refreshBtn.addEventListener("click", async () => {
  try {
    const data = await request("/api/refresh", {});
    updateState(data);
  } catch (error) {
    showError(error);
  }
});
els.newFileBtn.addEventListener("click", () => createItem("file").catch(showError));
els.newFolderBtn.addEventListener("click", () => createItem("folder").catch(showError));
els.openBtn.addEventListener("click", () => openSelected().catch(showError));
els.renameBtn.addEventListener("click", () => renameSelected().catch(showError));
els.copyBtn.addEventListener("click", () => copyOrMoveSelected("copy").catch(showError));
els.moveBtn.addEventListener("click", () => copyOrMoveSelected("move").catch(showError));
els.deleteBtn.addEventListener("click", () => deleteSelected().catch(showError));

document.querySelectorAll(".shortcut-btn").forEach((button) => {
  button.addEventListener("click", async () => {
    const target = button.dataset.target === ".." ? relativeParent(state.data.cwd) : state.data.cwd;
    await openPath(target);
  });
});

els.contextMenu.addEventListener("click", async (event) => {
  const action = event.target.dataset.action;
  if (!action) return;
  const target = state.contextTarget;
  closeContextMenu();
  await selectItem(target);
  if (action === "open") await openSelected();
  if (action === "rename") await renameSelected();
  if (action === "copy") await copyOrMoveSelected("copy");
  if (action === "move") await copyOrMoveSelected("move");
  if (action === "delete") await deleteSelected();
}).catch(showError);

window.addEventListener("click", () => closeContextMenu());
window.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closeContextMenu();
  }
});

function showError(error) {
  els.terminalOutput.textContent = error.message;
}

loadState().catch(showError);
