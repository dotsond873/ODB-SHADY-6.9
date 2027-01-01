"use strict";

const SESSION_KEY = "shady-session";
const chatPanel = document.getElementById("chat-panel");
const chatStatus = document.getElementById("chat-status");
const chatCompose = document.getElementById("chat-compose");
const chatLog = document.getElementById("chat-log");
const connectButton = document.getElementById("connect");
const sendButton = document.getElementById("send");
const attachmentTools = document.getElementById("attachment-tools");
const paperclip = document.getElementById("paperclip");
const actionMenu = document.getElementById("action-menu");
const actionSettings = document.getElementById("action-settings");
const attachmentInput = document.getElementById("chat-attachments");
const cameraInput = document.getElementById("chat-camera");
const attachmentList = document.getElementById("attachment-list");
let selectedAttachments = [];
const authRow = document.getElementById("auth-row");
const codeField = document.getElementById("access-token");
const mode = document.getElementById("mode");
const photo = document.getElementById("photo");
const preview = document.getElementById("photo-preview");
const selective = document.getElementById("selective");
const maskTools = document.getElementById("mask-tools");
const maskEditor = document.getElementById("mask-editor");
const canvas = document.getElementById("mask-canvas");
const modelSelect = document.getElementById("model");
const taskPanel = document.getElementById("task-panel");
const taskTitle = document.getElementById("task-title");
const taskSteps = document.getElementById("task-steps");
const taskNote = document.getElementById("task-note");
const taskRun = document.getElementById("task-run");
const imagePlanDialog = document.getElementById("image-plan-dialog");
const imagePlanPrompt = document.getElementById("image-plan-prompt");
const imagePlanNegative = document.getElementById("image-plan-negative");
const imagePlanGenerate = document.getElementById("image-plan-generate");
const imagePlanCancel = document.getElementById("image-plan-cancel");
let pendingImagePlan = null;

let signedIn = false;
let busy = false;
let loadedPhoto = null;
let photoVersion = 0;
let currentTask = null;

function newSessionId() {
  const id = crypto.randomUUID();
  sessionStorage.setItem(SESSION_KEY, id);
  return id;
}

let sessionId = sessionStorage.getItem(SESSION_KEY) || newSessionId();

async function postJson(url, payload) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  let data = {};
  try {
    data = await response.json();
  } catch {
    data = {};
  }
  if (response.status === 401 && signedIn) showSession(false);
  return { ok: response.ok, status: response.status, data };
}

document.getElementById("enter").addEventListener("click", () => {
  chatPanel.classList.add("open");
  chatPanel.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
});

function showSession(active) {
  signedIn = active;
  chatCompose.classList.toggle("ready", active);
  authRow.style.display = active ? "none" : "flex";
  chatStatus.textContent = active ? "Connected. Shady is listening." : "Enter your private access code.";
  if (active) {
    loadMemories();
    loadModels();
  } else {
    selectedAttachments = [];
    renderAttachments();
    memoryList.replaceChildren();
    taskPanel.classList.remove("show");
    currentTask = null;
  }
}

async function loadModels() {
  try {
    const response = await fetch("/api/models", { cache: "no-store" });
    if (response.status === 401) { showSession(false); return; }
    if (!response.ok) return;
    const data = await response.json();
    const chosen = modelSelect.value;
    const configured = new Set(data.models);
    modelSelect.replaceChildren(new Option("Auto (configured providers)", ""));
    const labels = { gemini: "Gemini", groq: "Groq", openai: "OpenAI" };
    for (const name of ["gemini", "groq", "openai"]) {
      const ready = configured.has(name);
      const option = new Option(labels[name] + (ready ? " — ready" : " — not configured"), name);
      option.disabled = !ready;
      modelSelect.append(option);
    }
    for (const name of data.models) {
      if (!labels[name]) modelSelect.append(new Option(name + " — ready", name));
    }
    if ([...modelSelect.options].some(option => option.value === chosen && !option.disabled)) {
      modelSelect.value = chosen;
    } else {
      modelSelect.value = "";
    }
  } catch {
    // Auto stays selected if the list cannot be loaded.
  }
}

const restore = fetch("/api/session", { cache: "no-store" })
  .then(response => { if (response.ok) showSession(true); })
  .catch(() => {});

authRow.addEventListener("submit", async event => {
  event.preventDefault();
  if (!codeField.value || connectButton.disabled) return;
  connectButton.disabled = true;
  try {
    await restore;
    const check = await fetch("/api/login", { method: "POST", headers: { Authorization: "Bearer " + codeField.value } });
    if (check.status === 401) throw new Error("Check your private access code.");
    if (!check.ok) throw new Error("Shady's server is unavailable.");
    codeField.value = "";
    showSession(true);
  } catch (error) {
    chatStatus.textContent = error.message || "Could not connect.";
  } finally {
    connectButton.disabled = false;
  }
});

document.getElementById("logout").addEventListener("click", async () => {
  try {
    const response = await fetch("/api/logout", { method: "POST" });
    if (!response.ok) throw new Error();
    location.reload();
  } catch {
    chatStatus.textContent = "Sign-out failed. Please try again.";
  }
});

document.getElementById("new-chat").addEventListener("click", () => {
  if (busy) return;
  sessionId = newSessionId();
  chatLog.replaceChildren();
  taskPanel.classList.remove("show");
  currentTask = null;
  chatStatus.textContent = "New conversation. Shady is listening.";
});

function addBubble(role, content) {
  const bubble = document.createElement("div");
  bubble.className = "bubble " + role;
  bubble.textContent = content;
  chatLog.appendChild(bubble);
  chatLog.scrollTop = chatLog.scrollHeight;
  return bubble;
}

const ctx = canvas.getContext("2d");
const maskCanvas = document.createElement("canvas");
const maskCtx = maskCanvas.getContext("2d");
let sourceImage = null, painted = false, previous = null;

function redrawMask() {
  if (!sourceImage) return;
  ctx.drawImage(sourceImage, 0, 0, canvas.width, canvas.height);
  ctx.save();
  ctx.globalAlpha = .5;
ctx.filter = "invert(1)";
  ctx.drawImage(maskCanvas, 0, 0);
  ctx.restore();
}

function resetMask() {
  painted = false;
  previous = null;
  maskCtx.clearRect(0, 0, maskCanvas.width, maskCanvas.height);
  redrawMask();
  updateSend();
}

function paint(event) {
  const rect = canvas.getBoundingClientRect();
  const p = [(event.clientX-rect.left)*canvas.width/rect.width,(event.clientY-rect.top)*canvas.height/rect.height];
  maskCtx.globalCompositeOperation = document.getElementById("mask-brush").value === "erase" ? "destination-out" : "source-over";
  maskCtx.strokeStyle = maskCtx.fillStyle = "#fff";
  maskCtx.lineWidth = Math.max(2, canvas.width * Number(document.getElementById("brush-size").value) / 100);
  maskCtx.lineCap = "round";
  maskCtx.beginPath();
  maskCtx.moveTo(...(previous || p));
  maskCtx.lineTo(p[0]+.01,p[1]);
  maskCtx.stroke();
  previous = p;
  painted = maskCtx.getImageData(0, 0, maskCanvas.width, maskCanvas.height).data.some((v,i) => i % 4 === 3 && v >= 128);
  redrawMask();
  updateSend();
}

canvas.addEventListener("pointerdown", event => {
  if (busy || !sourceImage) return;
  canvas.setPointerCapture(event.pointerId);
  previous = null;
  paint(event);
});
canvas.addEventListener("pointermove", event => {
  if (!busy && canvas.hasPointerCapture(event.pointerId) && previous) paint(event);
});
for (const type of ["pointerup","pointercancel","lostpointercapture"]) canvas.addEventListener(type, () => { previous = null; });
selective.addEventListener("change", updateSend);
document.getElementById("clear-mask").addEventListener("click", () => { if (!busy) resetMask(); });

function updateSend() {
  const editing = mode.value === "edit" && !!loadedPhoto;
  const message = document.getElementById("chat-message").value.trim();
  const hasChatInput = !!message || selectedAttachments.length > 0;
  sendButton.disabled = busy || (mode.value === "chat" && !hasChatInput) || (mode.value === "edit" && (!loadedPhoto || (selective.checked && !painted)));
  attachmentTools.hidden = true;
  attachmentInput.disabled = cameraInput.disabled = busy;
  photo.disabled = busy;
  maskTools.hidden = !editing;
  maskEditor.hidden = !editing || !selective.checked;
  preview.hidden = !editing || selective.checked;
  selective.disabled = busy;
}

mode.addEventListener("change", () => {
  photo.hidden = mode.value !== "edit";
  const labels = {
    chat: "Ask Shady something...",
    create: "Describe your picture...",
    edit: "Describe the changes to your photo...",
    code: "Describe the code or script to build...",
    task: "Describe the task Shady should plan..."
  };
  document.getElementById("chat-message").placeholder = labels[mode.value];
  sendButton.textContent = {chat: "Send", create: "Create picture", edit: "Edit photo", code: "Plan code", task: "Plan task"}[mode.value];
  attachmentTools.hidden = true;
  attachmentList.hidden = mode.value !== "chat";
  updateSend();
  if (mode.value === "edit") chatStatus.textContent = loadedPhoto ? "Photo ready to edit." : "Choose a photo to edit.";
  else if (mode.value === "code") chatStatus.textContent = "Describe the code to build. Shady plans it, you approve each step.";
  else if (mode.value === "task") chatStatus.textContent = "Describe the task. Shady plans it, you approve each step.";
  else if (signedIn) chatStatus.textContent = "Connected. Shady is listening.";
});

function closeActionMenu() {
  actionMenu.hidden = true;
  actionSettings.hidden = true;
  paperclip.setAttribute("aria-expanded", "false");
}
paperclip.addEventListener("click", () => {
  const opening = actionMenu.hidden && actionSettings.hidden;
  actionMenu.hidden = !opening;
  actionSettings.hidden = true;
  paperclip.setAttribute("aria-expanded", String(opening));
});
actionMenu.addEventListener("click", event => {
  const button = event.target.closest("[data-action]");
  if (!button || busy) return;
  const action = button.dataset.action;
  closeActionMenu();
  if (action === "chat") {
    mode.value = "chat";
    mode.dispatchEvent(new Event("change"));
    document.getElementById("chat-message").focus();
  } else if (action === "upload-files") {
    mode.value = "chat";
    mode.dispatchEvent(new Event("change"));
    attachmentInput.click();
  } else if (action === "camera") {
    mode.value = "chat";
    mode.dispatchEvent(new Event("change"));
    cameraInput.click();
  } else if (action === "create-image" || action === "edit-image" || action === "code" || action === "task") {
    mode.value = action === "create-image" ? "create" : action === "edit-image" ? "edit" : action;
    mode.dispatchEvent(new Event("change"));
    if (action === "edit-image") photo.click();
    document.getElementById("chat-message").focus();
  } else if (action === "settings") {
    actionMenu.hidden = true;
    actionSettings.hidden = false;
    paperclip.setAttribute("aria-expanded", "true");
  } else if (action === "create-video") {
    chatStatus.textContent = "Video creation is not connected to this Shady build yet.";
  }
});
actionSettings.addEventListener("click", event => {
  if (event.target.closest("#new-chat,#logout")) closeActionMenu();
});
document.addEventListener("click", event => {
  if (!event.target.closest(".action-menu-wrap") && event.target !== paperclip) closeActionMenu();
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape") {
    closeActionMenu();
    paperclip.focus();
  }
});

const CHAT_FILE_TYPES = {
  ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
  ".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  ".txt": "text/plain", ".md": "text/markdown", ".csv": "text/csv"
};

function renderAttachments() {
  attachmentList.replaceChildren();
  selectedAttachments.forEach((file, index) => {
    const chip = document.createElement("div");
    chip.className = "attachment-chip";
    if (file.type.startsWith("image/")) {
      const thumb = document.createElement("img");
      thumb.alt = "";
      thumb.src = URL.createObjectURL(file);
      thumb.style.cssText = "width:34px;height:34px;object-fit:cover;border-radius:4px";
      chip.append(thumb);
    }
    const name = document.createElement("span");
    name.textContent = file.name + " (" + (file.size / 1024 / 1024).toFixed(1) + " MB)";
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "×";
    remove.setAttribute("aria-label", "Remove " + file.name);
    remove.addEventListener("click", () => {
      selectedAttachments.splice(index, 1);
      renderAttachments();
      updateSend();
    });
    chip.append(name, remove);
    attachmentList.append(chip);
  });
}

function addSelectedFiles(files) {
  const incoming = [...files];
  if (selectedAttachments.length + incoming.length > 4) {
    chatStatus.textContent = "Choose no more than 4 files at a time.";
    return;
  }
  let total = selectedAttachments.reduce((sum, file) => sum + file.size, 0);
  for (const file of incoming) {
    const ext = "." + (file.name.split(".").pop() || "").toLowerCase();
    const mime = Object.values(CHAT_FILE_TYPES).includes(file.type) ? file.type : CHAT_FILE_TYPES[ext];
    if (!mime || !Object.values(CHAT_FILE_TYPES).includes(mime)) {
      chatStatus.textContent = file.name + ": that file type is not supported.";
      return;
    }
    if (!file.size || file.size > 6 * 1024 * 1024 || total + file.size > 24 * 1024 * 1024) {
      chatStatus.textContent = file.name + ": files must be 6 MB each and 24 MB total or less.";
      return;
    }
    if (!selectedAttachments.some(item => item.name === file.name && item.size === file.size && item.lastModified === file.lastModified)) {
      selectedAttachments.push(new File([file], file.name, {type: mime, lastModified: file.lastModified}));
      total += file.size;
    }
  }
  renderAttachments();
  updateSend();
  if (incoming.length) chatStatus.textContent = selectedAttachments.length + " file(s) ready to send with your message.";
}

document.getElementById("chat-message").addEventListener("input", updateSend);

attachmentInput.addEventListener("change", () => {
  addSelectedFiles(attachmentInput.files);
  attachmentInput.value = "";
});
cameraInput.addEventListener("change", () => {
  addSelectedFiles(cameraInput.files);
  cameraInput.value = "";
});

async function readPhoto(file) {
  try {
    return await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.split(",")[1]);
      reader.onerror = () => reject(reader.error || new Error("FileReader failed"));
      reader.onabort = () => reject(new Error("Photo read cancelled"));
      reader.readAsDataURL(file);
    });
  } catch (firstError) {
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = "";
    for (let i = 0; i < bytes.length; i += 8192) {
      binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
    }
    return btoa(binary);
  }
}

photo.addEventListener("change", async () => {
  const version = ++photoVersion;
  loadedPhoto = null;
  preview.removeAttribute("src");
  updateSend();
  const file = photo.files[0];
  if (!file || !file.size || file.size > 10 * 1024 * 1024) {
    chatStatus.textContent = "Choose a nonempty JPEG, PNG or WebP photo up to 10 MB.";
    return;
  }
  chatStatus.textContent = "Reading your photo...";
  try {
    const base64 = await readPhoto(file);
    const mime = file.type || (/\.png$/i.test(file.name) ? "image/png" : /\.webp$/i.test(file.name) ? "image/webp" : "image/jpeg");
    if (!["image/jpeg", "image/png", "image/webp"].includes(mime) || !base64) throw new Error("Unsupported or empty image");
    const url = "data:" + mime + ";base64," + base64;
    const image = new Image();
    image.src = url;
    await image.decode();
    if (version !== photoVersion) return;
    sourceImage = image;
    const scale = Math.min(1, 768 / Math.max(image.naturalWidth, image.naturalHeight));
    canvas.width = maskCanvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
    canvas.height = maskCanvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
    resetMask();
    loadedPhoto = base64;
    preview.src = url;
    if (mode.value === "edit") chatStatus.textContent = "Photo ready to edit.";
  } catch (error) {
    if (version !== photoVersion) return;
    photo.value = "";
    if (mode.value === "edit") chatStatus.textContent = "Could not read photo (" + (error.name || "Error") + "). Save a local copy in Downloads and select it again.";
  } finally {
    if (version === photoVersion) updateSend();
  }
});

function taskButton(label, action, className) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  if (className) button.className = className;
  button.addEventListener("click", action);
  return button;
}

function renderTask(task, note) {
  currentTask = task;
  taskPanel.classList.add("show");
  taskTitle.textContent = task.title + " — " + task.status.replace("_", " ");
  taskSteps.replaceChildren(...task.steps.map(step => {
    const item = document.createElement("li");
    item.className = step.status;
    const head = document.createElement("p");
    head.textContent = (step.position + 1) + ". " + step.tool_name + " — " + step.status.replace("_", " ");
    const description = document.createElement("p");
    description.textContent = step.description || "";
    const args = document.createElement("code");
    args.textContent = step.arguments_preview;
    item.append(head, description, args);
    if (step.status === "waiting_approval" && step.approval_id) {
      const row = document.createElement("div");
      row.className = "step-actions";
      row.append(
        taskButton("Approve & run", () => decide("approve", step.approval_id)),
        taskButton("Deny", () => decide("deny", step.approval_id), "share")
      );
      item.append(row);
    }
    if (step.result_summary) {
      const result = document.createElement("pre");
      result.textContent = step.result_summary;
      item.append(result);
    }
    return item;
  }));
  taskNote.textContent = note || "";
  taskRun.disabled = busy || !["queued", "running"].includes(task.status);
}

async function runStep() {
  if (!currentTask || busy) return;
  taskRun.disabled = true;
  taskNote.textContent = "Running the next step...";
  const result = await postJson("/api/tasks/step", { task_id: currentTask.id });
  if (!result.ok) { taskNote.textContent = result.data.error || "That step could not be run."; return; }
  renderTask(result.data.task, result.data.message + (result.data.step_result ? "\n" + result.data.step_result : ""));
}

async function decide(kind, approvalId) {
  if (!currentTask || busy) return;
  taskNote.textContent = kind === "approve" ? "Running the approved step..." : "Denying the step...";
  const result = await postJson("/api/tasks/" + kind, { task_id: currentTask.id, approval_id: approvalId });
  if (!result.ok) { taskNote.textContent = result.data.error || "That decision could not be applied."; return; }
  renderTask(result.data.task, result.data.message + (result.data.step_result ? "\n" + result.data.step_result : ""));
}

taskRun.addEventListener("click", runStep);

function reviewImagePlan(plan) {
  imagePlanPrompt.value = plan.prompt || "";
  imagePlanNegative.value = plan.negative_prompt || "";
  imagePlanDialog.showModal();
  return new Promise(resolve => {
    pendingImagePlan = resolve;
  });
}

imagePlanGenerate.addEventListener("click", () => {
  if (!pendingImagePlan) return;
  const resolve = pendingImagePlan;
  pendingImagePlan = null;
  imagePlanDialog.close();
  resolve({ prompt: imagePlanPrompt.value.trim(), negative_prompt: imagePlanNegative.value.trim() });
});

imagePlanCancel.addEventListener("click", () => {
  if (!pendingImagePlan) return;
  const resolve = pendingImagePlan;
  pendingImagePlan = null;
  imagePlanDialog.close();
  resolve(null);
});

imagePlanDialog.addEventListener("cancel", event => {
  event.preventDefault();
  imagePlanCancel.click();
});

function shouldCreateImageFromChat(message) {
  const text = message.trim();
  if (!/^(?:please\s+)?(?:generate|draw|paint|render|create|make)\b/i.test(text)) return false;
  if (/\b(?:report|summary|list|plan|code|script|email|letter|document|spreadsheet|website|app|software|schedule|calculation|answer|response|explanation)\b/i.test(text)) return false;
  return /\b(?:image|picture|photo|illustration|artwork|drawing|portrait|logo|icon|wallpaper|painting|scene|avatar)\b/i.test(text)
    || /^(?:please\s+)?(?:generate|draw|paint|render)\s+(?:(?:me|us)\s+)?(?:(?:an?|the|one|two|three|four|five|some)\s+)?[a-z]/i.test(text);
}

async function planCode(message) {
  const bubble = addBubble("user", message);
  const status = addBubble("assistant", "Planning...");
  const result = await postJson("/api/tasks", { request: message, preferred_model: modelSelect.value });
  status.remove();
  if (!result.ok) {
    addBubble("assistant", result.data.error || "Shady could not draft a plan.");
    return;
  }
  renderTask(result.data.task, result.data.message);
  taskPanel.scrollIntoView({ block: "nearest" });
}

document.getElementById("chat-form").addEventListener("submit", async event => {
  event.preventDefault();
  const field = document.getElementById("chat-message");
  const message = field.value.trim();
  if ((!message && !(mode.value === "chat" && selectedAttachments.length)) || !signedIn || sendButton.disabled) return;
  const selectedAction = mode.value;
  const action = selectedAction === "chat" && selectedAttachments.length === 0 && shouldCreateImageFromChat(message) ? "create" : selectedAction;
  if (action === "edit" && !loadedPhoto) {
    chatStatus.textContent = "Choose a JPEG, PNG or WebP photo up to 10 MB.";
    return;
  }
  busy = true;
  mode.disabled = photo.disabled = modelSelect.disabled = true;
  updateSend();
  chatStatus.textContent = action === "chat" ? "Shady is thinking..." : (action === "code" || action === "task") ? "Drafting a plan..." : "Working on your picture...";
  try {
    if (field.value.trim() === message) field.value = "";
    if (action === "code" || action === "task") {
      await planCode(message);
      return;
    }
    const payload = action === "chat"
      ? { message, session_id: sessionId, preferred_model: modelSelect.value }
      : { prompt: message, preferred_model: modelSelect.value };
    if (action === "chat" && selectedAttachments.length) {
      payload.attachments = await Promise.all(selectedAttachments.map(async file => ({
        name: file.name,
        type: file.type || CHAT_FILE_TYPES["." + file.name.split(".").pop().toLowerCase()],
        data: await readPhoto(file)
      })));
    }
    if (action === "edit") {
      payload.photo = loadedPhoto;
      if (selective.checked) {
        const binary = document.createElement("canvas");
        binary.width = maskCanvas.width;
        binary.height = maskCanvas.height;
        const b = binary.getContext("2d");
        b.fillStyle = "#000";
        b.fillRect(0,0,binary.width,binary.height);
        b.drawImage(maskCanvas,0,0);
        payload.mask = binary.toDataURL("image/png").split(",")[1];
      }
    }
    if (action === "create") {
      chatStatus.textContent = "Rebel is preparing the image plan...";
      const planned = await postJson("/api/images/plan", payload);
      if (!planned.ok) throw new Error(planned.data.error || "Rebel could not prepare the image plan.");
      const approved = await reviewImagePlan(planned.data);
      if (!approved) {
        field.value = message;
        chatStatus.textContent = "Image generation cancelled. Your original request is back in the message box.";
        return;
      }
      if (!approved.prompt || approved.prompt.length > 6000) throw new Error("Keep the final image prompt between 1 and 6000 characters.");
      payload.prompt = approved.prompt;
      payload.negative_prompt = approved.negative_prompt;
      payload.plan_approved = true;
      chatStatus.textContent = "Generating the approved image...";
    }
    const endpoint = action === "chat" ? "/api/chat" : "/api/images/" + action;
    const response = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    let data;
    try {
      data = await response.json();
    } catch (_) {
      throw new Error("Shady returned an unreadable " + (action === "chat" ? "message" : "picture") + " response.");
    }
    if (!response.ok) {
      if (response.status === 401) showSession(false);
      throw new Error(data?.error || "The " + (action === "chat" ? "message" : "picture request") + " could not be completed.");
    }
    addBubble("user", message + (action === "chat" && selectedAttachments.length ? "\n[Attached: " + selectedAttachments.map(file => file.name).join(", ") + "]" : ""));
    if (action === "chat") {
      selectedAttachments = [];
      renderAttachments();
      addBubble("assistant", data.reply);
    } else {
      if (!data?.image || typeof data.image !== "string" || !/^data:image\/(png|jpeg|webp);base64,/.test(data.image)) {
        throw new Error("The picture response did not contain a valid image.");
      }
      const bubble = addBubble("assistant", "");
      const picture = document.createElement("img");
      picture.alt = message;
      picture.onload = () => {
        chatLog.scrollTop = chatLog.scrollHeight;
        chatStatus.textContent = action === "edit" ? "Photo edit complete." : "Picture created.";
      };
      picture.onerror = () => {
        bubble.remove();
        chatStatus.textContent = "The returned image could not be displayed. Try the edit again.";
      };
      picture.src = data.image;
      const save = document.createElement("a");
      save.href = data.image;
      save.download = "shady-picture-" + Date.now() + ".png";
      save.textContent = "Save picture";
      bubble.append(picture, save);
      chatStatus.textContent = action === "edit" ? "Validating edited photo..." : "Validating picture...";
      return;
    }
    chatStatus.textContent = "Connected. Shady is listening." + (action === "chat" && data.provider ? " Provider: " + data.provider + "." : "");
  } catch (error) {
    chatStatus.textContent = error.message || "Connection error.";
  } finally {
    busy = false;
    mode.disabled = photo.disabled = modelSelect.disabled = false;
    updateSend();
    if (currentTask) taskRun.disabled = !["queued", "running"].includes(currentTask.status);
  }
});

const memoryList = document.getElementById("memory-list");
const memoryForm = document.getElementById("memory-form");
const memoryField = document.getElementById("memory-content");
const memoryNote = document.getElementById("memory-note");

function memoryRow(memory) {
  const item = document.createElement("li");
  const text = document.createElement("span");
  text.textContent = memory.content;
  const forget = document.createElement("button");
  forget.type = "button";
  forget.className = "share forget";
  forget.textContent = "Forget";
  forget.addEventListener("click", async () => {
    forget.disabled = true;
    try {
      const result = await postJson("/api/memories/delete", { id: memory.id });
      if (!result.ok && result.status !== 404) throw new Error();
      await loadMemories();
    } catch {
      memoryNote.textContent = "Could not remove that memory.";
      forget.disabled = false;
    }
  });
  item.append(text, forget);
  return item;
}

async function loadMemories() {
  try {
    const response = await fetch("/api/memories", { cache: "no-store" });
    if (response.status === 401) { showSession(false); return; }
    if (!response.ok) return;
    const data = await response.json();
    memoryList.replaceChildren(...data.memories.map(memoryRow));
    if (!data.memories.length) {
      const empty = document.createElement("li");
      empty.className = "memory-empty";
      empty.textContent = "Nothing saved yet.";
      memoryList.replaceChildren(empty);
    }
  } catch {
    // Leave the panel usable if the list cannot be loaded.
  }
}

memoryForm.addEventListener("submit", async event => {
  event.preventDefault();
  const content = memoryField.value.trim();
  if (!content || !signedIn) return;
  memoryNote.textContent = "Saving...";
  try {
    const result = await postJson("/api/memories", { content });
    if (!result.ok) throw new Error(result.data.error || "Could not save that memory.");
    memoryField.value = "";
    memoryNote.textContent = "Saved.";
    await loadMemories();
  } catch (error) {
    memoryNote.textContent = error.message || "Could not save that memory.";
  }
});

document.getElementById("share").addEventListener("click", async () => {
  const url = window.location.href;
  const status = document.getElementById("share-note");
  try {
    if (navigator.share) await navigator.share({ title: "ODB SHADY 6.9", url });
    else { await navigator.clipboard.writeText(url); status.textContent = "Link copied"; }
  } catch (error) {
    if (error.name !== "AbortError") status.textContent = "Sharing is unavailable in this browser.";
  }
});
