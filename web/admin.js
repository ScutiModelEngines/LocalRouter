"use strict";

const $ = id => document.getElementById(id);
const storageKey = "localrouter-admin:" + location.pathname;
const navigation = [...$("nav").querySelectorAll("a")];
const pages = navigation.map(link => link.hash.slice(1));
const refreshButtons = [...document.querySelectorAll("[data-refresh]")];

let admin;
let setupNeeded = false;
let currentPage;

function node(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
}

function button(label, action, className) {
  const control = node("button", label, className);
  control.type = "button";
  control.addEventListener("click", action);
  return control;
}

function setMessage(id, text = "") {
  $(id).textContent = text;
}

function showError(target, error) {
  if (error.name !== "AbortError") target.textContent = error.message;
}

function saveSession(session) {
  try {
    if (session) sessionStorage.setItem(storageKey, session);
    else sessionStorage.removeItem(storageKey);
  } catch {
    // A browser blocking storage can still use this session until reload.
  }
}

function storedSession() {
  try {
    return sessionStorage.getItem(storageKey);
  } catch {
    return null;
  }
}

async function api(path, {method = "GET", body, session = admin, signal} = {}) {
  const headers = {};
  if (session) headers.Authorization = "Bearer " + session.token;
  let form;
  if (body instanceof FormData) {
    form = body;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    form = JSON.stringify(body);
  }
  const timeout = AbortSignal.timeout(method === "GET" ? 30000 : 120000);
  const response = await fetch("./admin/" + path, {
    method,
    headers,
    body: form,
    signal: AbortSignal.any([timeout, session?.controller.signal, signal].filter(Boolean)),
  });
  const data = await response.json().catch(() => null);
  session?.controller.signal.throwIfAborted();
  if (response.status === 401 && session === admin && session) {
    void showAuth("Your session ended. Sign in again.");
    throw new DOMException("Session ended", "AbortError");
  }
  if (!response.ok || data === null) {
    const error = new Error(typeof data?.detail === "string" ? data.detail : "Request failed (HTTP " + response.status + ").");
    error.status = response.status;
    throw error;
  }
  return data;
}

function bindForm(form, errorOutput, submit) {
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (form.hasAttribute("aria-busy")) return;
    const submitButton = form.querySelector('button[type="submit"]');
    const dialog = form.closest("dialog");
    const cancelButton = dialog?.querySelector("[data-cancel]");
    errorOutput.textContent = "";
    const wasDisabled = submitButton.disabled;
    form.setAttribute("aria-busy", "true");
    submitButton.disabled = true;
    if (cancelButton) cancelButton.disabled = true;
    try {
      await submit(form);
    } catch (error) {
      showError(errorOutput, error);
    } finally {
      form.removeAttribute("aria-busy");
      submitButton.disabled = wasDisabled;
      if (cancelButton) cancelButton.disabled = false;
    }
  });
}

for (const dialog of document.querySelectorAll("dialog")) {
  dialog.querySelector("[data-cancel]").onclick = () => dialog.close();
  dialog.addEventListener("cancel", event => {
    if (dialog.id !== "test-dialog" && dialog.querySelector("form[aria-busy]")) event.preventDefault();
  });
}

async function showAuth(notice = "", restore = false) {
  admin?.controller.abort();
  admin = undefined;
  if (!restore) saveSession(null);
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  releaseTestObjectUrls();
  $("worker-urls").replaceChildren();
  $("connection-form").reset();
  $("token-form").reset();
  $("settings-form").reset();
  $("remote-name").value = "";
  $("backend-list").replaceChildren();
  $("new-token").hidden = true;
  setMessage("token-value");
  setMessage("copy-status");
  for (const id of ["slot-list", "model-list", "connection-list", "token-list", "engine-list"]) $(id).replaceChildren();
  for (const id of ["auth-error", "auth-state-error", "token-form-error", "settings-saved", "session-error"]) setMessage(id);
  $("app").hidden = true;
  $("auth").hidden = false;
  $("auth-form").hidden = true;
  $("auth-form").reset();
  $("retry-auth").hidden = true;
  setMessage("auth-status", "Checking admin state...");
  try {
    const state = await api("state", {session: null});
    setupNeeded = state.setup_needed;
    const token = restore && !setupNeeded ? storedSession() : null;
    if (token) {
      const session = newSession(token);
      try {
        const slots = await api("slots", {session});
        startAdmin(session, slots);
        return;
      } catch (error) {
        if (error.status !== 401) throw error;
        saveSession(null);
      }
    }
    const {code, password} = $("auth-form").elements;
    $("setup-field").hidden = !setupNeeded;
    code.disabled = !setupNeeded;
    code.required = setupNeeded;
    password.autocomplete = setupNeeded ? "new-password" : "current-password";
    password.minLength = setupNeeded ? 8 : 0;
    password.placeholder = setupNeeded ? "At least 8 characters" : "Enter password";
    setMessage("auth-title", setupNeeded ? "Set up admin access" : "Sign in");
    setMessage("password-label", setupNeeded ? "New password" : "Password");
    setMessage("auth-submit", setupNeeded ? "Create password" : "Sign in");
    setMessage("auth-status", setupNeeded ? "Find the setup code in the router log." : notice);
    $("auth-form").hidden = false;
    (setupNeeded ? code : password).focus();
  } catch (error) {
    setMessage("auth-status");
    showError($("auth-state-error"), error);
    $("retry-auth").hidden = false;
    $("retry-auth").focus();
  }
}

$("retry-auth").onclick = () => showAuth("", true);
bindForm($("auth-form"), $("auth-error"), async form => {
  const {code, password} = form.elements;
  code.removeAttribute("aria-invalid");
  password.removeAttribute("aria-invalid");
  const body = {password: password.value};
  if (setupNeeded) body.code = code.value.trim();
  try {
    const {session} = await api(setupNeeded ? "setup" : "login", {method: "POST", body, session: null});
    form.reset();
    startAdmin(newSession(session));
  } catch (error) {
    if (setupNeeded && error.status === 409) {
      await showAuth(error.message);
      return;
    }
    if (!setupNeeded && error.status === 401) password.setAttribute("aria-invalid", "true");
    if (setupNeeded && error.message === "Wrong setup code") code.setAttribute("aria-invalid", "true");
    throw error;
  }
});

$("sign-out").onclick = async () => {
  const session = admin;
  const control = $("sign-out");
  control.disabled = true;
  setMessage("session-error");
  try {
    await api("logout", {method: "POST", session});
    if (admin === session) await showAuth();
  } catch (error) {
    showError($("session-error"), error);
  } finally {
    control.disabled = false;
  }
};

function newSession(token) {
  return {
    token,
    controller: new AbortController(),
    versions: new Map(),
    models: null,
    connections: null,
    watchingDownload: false,
    startingDownload: false,
    progressReady: false,
  };
}

function startAdmin(session, initialSlots) {
  admin = session;
  saveSession(session.token);
  $("auth").hidden = true;
  $("app").hidden = false;
  $("download-meter").hidden = true;
  setMessage("download-error");
  setMessage("download-status");
  setMessage("hardware");
  setMessage("health");
  for (const name of ["slots", "models", "connections", "tokens", "settings", "engines"]) setMessage(name + "-error");
  $("settings-form").querySelector('button[type="submit"]').disabled = true;
  currentPage = undefined;
  navigate(true);

  if (initialSlots) renderSlots(initialSlots);
  else void refresh("slots");
  for (const name of ["models", "connections", "tokens", "settings", "engines"]) void refresh(name);
  void watchDownload();
  void refreshHealth(session);
}

async function refreshHealth(session) {
  try {
    const response = await fetch("./health", {signal: AbortSignal.any([AbortSignal.timeout(6000), session.controller.signal])});
    if (session !== admin) return;
    $("health").dataset.up = String(response.ok);
    setMessage("health", response.ok ? "Router online" : "Router unavailable");
  } catch {
    if (session !== admin) return;
    $("health").dataset.up = "false";
    setMessage("health", "Router unavailable");
  }
}

function navigate(focus) {
  const hash = location.hash.slice(1);
  const next = pages.includes(hash) ? hash : "slots";
  if (currentPage === next) return;
  currentPage = next;
  for (const link of navigation) {
    const active = link.hash === "#" + next;
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
    $(link.hash.slice(1)).hidden = !active;
  }
  const heading = $(next + "-title");
  setMessage("breadcrumb", heading.textContent);
  $("content").scrollTop = 0;
  if (focus) heading.focus({preventScroll: true});
}

window.addEventListener("hashchange", () => { if (admin) navigate(true); });
$("toggle-nav").onclick = () => {
  const collapsed = $("app").classList.toggle("collapsed");
  $("toggle-nav").setAttribute("aria-expanded", String(!collapsed));
  $("toggle-nav").setAttribute("aria-label", collapsed ? "Expand navigation" : "Collapse navigation");
};
for (const link of navigation) link.title = link.textContent.trim();

const themes = ["System", "Light", "Dark"];
const themeStorageKey = "localrouter-theme";
let theme = themes.indexOf(savedTheme() ?? "System");

function savedTheme() {
  try {
    const value = localStorage.getItem(themeStorageKey);
    return value && themes.includes(value) ? value : null;
  } catch {
    // storage blocked: theme lasts until reload
    return null;
  }
}

function applyTheme(name) {
  if (name === "System") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.dataset.theme = name;
}

function setThemeName(element, name) {
  element.textContent = "Theme: " + name;
}

function persistTheme(name) {
  try {
    localStorage.setItem(themeStorageKey, name);
  } catch {
    // storage blocked: theme lasts until reload
  }
}

function cycleTheme() {
  theme = (theme + 1) % themes.length;
  const name = themes[theme];
  applyTheme(name);
  persistTheme(name);
  setThemeName($("theme"), name);
  setThemeName($("theme-app"), name);
  setThemeName($("theme-mobile"), name);
}

applyTheme(themes[theme]);
setThemeName($("theme"), themes[theme]);
setThemeName($("theme-app"), themes[theme]);
$("theme").onclick = cycleTheme;
$("theme-app").onclick = cycleTheme;
setThemeName($("theme-mobile"), themes[theme]);
$("theme-mobile").onclick = cycleTheme;

async function refresh(name, session = admin) {
  if (!session || session !== admin) return;
  const version = (session.versions.get(name) || 0) + 1;
  session.versions.set(name, version);
  const control = refreshButtons.find(action => action.dataset.refresh === name);
  if (control) control.disabled = true;
  const errorOutput = $(name + "-error");
  errorOutput.textContent = "";
  try {
    const data = name === "settings"
      ? await Promise.all([api(name, {session}), api("engines", {session})])
      : await api(name, {session});
    if (session !== admin || session.versions.get(name) !== version) return;
    render[name](data, session);
  } catch (error) {
    if (session === admin && session.versions.get(name) === version) showError(errorOutput, error);
  } finally {
    if (session === admin && session.versions.get(name) === version && control) control.disabled = false;
  }
}

for (const control of refreshButtons) {
  control.onclick = () => {
    void refresh(control.dataset.refresh);
    if (control.dataset.refresh === "models" && !admin.startingDownload) void watchDownload();
    if (control.dataset.refresh === "engines") {
      if ($("settings-form").querySelector('button[type="submit"]').disabled && !$("settings-form").hasAttribute("aria-busy")) void refresh("settings");
      void refreshHealth(admin);
    }
  };
}

function replaceRecords(id, rows, empty) {
  const target = $(id);
  const hadFocus = target.contains(document.activeElement);
  target.replaceChildren(...(rows.length ? rows : [node("p", empty, "muted")]));
  if (hadFocus) $(currentPage + "-title").focus({preventScroll: true});
}

function record(title, description, actions = []) {
  const details = node("div");
  details.append(node("h3", title));
  if (description) details.append(node("p", description, "muted"));
  const row = node("article", undefined, "record record-row");
  row.append(details);
  if (actions.length) {
    const controls = node("div", undefined, "actions");
    controls.append(...actions);
    row.append(controls);
  }
  return row;
}

function confirmAction(dialogId, title, message, label, action, after) {
  const dialog = $(dialogId);
  const form = dialog.querySelector("form");
  const submit = form.querySelector('button[type="submit"]');
  const error = form.querySelector(".error");
  form.onsubmit = async event => {
    event.preventDefault();
    if (submit.disabled) return;
    const cancel = form.querySelector("[data-cancel]");
    error.textContent = "";
    form.setAttribute("aria-busy", "true");
    submit.disabled = true;
    cancel.disabled = true;
    try {
      await action();
      dialog.close();
      await after();
    } catch (failure) {
      showError(error, failure);
    } finally {
      form.removeAttribute("aria-busy");
      submit.disabled = false;
      cancel.disabled = false;
    }
  };
  setMessage(dialogId === "clear-dialog" ? "clear-title" : "delete-title", title);
  setMessage(dialogId === "clear-dialog" ? "clear-message" : "delete-message", message);
  submit.textContent = label;
  error.textContent = "";
  dialog.showModal();
}

function renderSlots(rows, session = admin) {
  session.slots = rows;
  replaceRecords("slot-list", rows.map(row => {
    const title = row.name[0].toUpperCase() + row.name.slice(1);
    const backends = row.backends.map(ref => ref.kind === "local" ? "Local" :
      admin.connections?.find(connection => connection.id === ref.connection_id)?.name || "Connection " + ref.connection_id);
    const details = row.model
      ? [row.model, row.quant, row.engine, backends.join(" → "), row.active ? "Active" : "Inactive"].filter(Boolean).join(" · ")
      : "Empty";
    const edit = button("Configure", () => {
      if (admin.models && admin.connections) openSlot(row);
      else setMessage("slots-error", "Load Models and Connections before configuring this slot.");
    });
    edit.setAttribute("aria-label", "Configure " + row.name + " slot");
    const actions = [edit];
    if (row.model || row.backends.length) {
      const clear = button("Clear", () => confirmAction(
        "clear-dialog", "Clear slot?", "Clear the " + row.name + " slot and unload its local model?",
        "Clear slot", () => api("slots/" + encodeURIComponent(row.name), {method: "DELETE"}), () => refresh("slots"),
      ), "danger");
      clear.setAttribute("aria-label", "Clear " + row.name + " slot");
      actions.push(clear);
      if (row.model && row.active && row.name !== "video" && row.name !== "music") {
        const test = button("Test", () => openTestDialog(row));
        test.setAttribute("aria-label", "Test " + row.name + " slot");
        actions.push(test);
      }
    }
    return record(title, details, actions);
  }), "No slots available.");
}

const modelSelect = $("slot-model");
const buildSelect = $("slot-build");
const engineSelect = $("slot-engine");
const backendSelect = $("backend-choice");
let slotDraft;
let connectionId;

function fillOptions(select, placeholder, entries, current = select.value) {
  select.replaceChildren(new Option(placeholder, ""), ...entries.map(([value, label]) => new Option(label, value)));
  select.value = entries.some(([value]) => value === current) ? current : "";
}

function openSlot(row) {
  const models = admin.models.filter(model => model.slot === row.name);
  const hadLocal = row.backends.some(ref => ref.kind === "local");
  const newLocal = !row.backends.length && models.length > 0;
  slotDraft = {
    name: row.name,
    models,
    backends: newLocal ? [{kind: "local"}] : row.backends.map(ref => ({...ref})),
  };
  setMessage("slot-title", "Configure " + row.name + " slot");
  setMessage("slot-error");
  $("remote-name").value = row.model || "";
  fillOptions(modelSelect, "Choose a model", models.map(model => [model.name, model.title]), row.model);
  buildSelect.value = "";
  engineSelect.value = "";
  renderBuildChoices(row.quant, row.engine);
  renderBackends();
  const firstField = hasLocal() ? modelSelect : $("remote-name");
  modelSelect.toggleAttribute("autofocus", firstField === modelSelect);
  $("remote-name").toggleAttribute("autofocus", firstField !== modelSelect);
  $("slot-dialog").showModal();
}

function hasLocal() {
  return slotDraft.backends.some(ref => ref.kind === "local");
}

function unavailableReasons(build) {
  const reasons = [];
  if (!build.downloaded) {
    reasons.push("Not downloaded");
    if (!build.install_ok && build.install_reason) reasons.push(build.install_reason);
  }
  if (!build.activate_ok) reasons.push(build.activate_reason || "Hardware blocks activation");
  return reasons;
}

function renderBuildChoices(quant = buildSelect.value, engine = engineSelect.value) {
  const builds = slotDraft.models.find(model => model.name === modelSelect.value)?.builds || [];
  const usable = builds.filter(build => build.downloaded && build.activate_ok);
  const quants = [...new Set(usable.map(build => build.quant))];
  fillOptions(buildSelect, "Choose a build", quants.map(name => [name, name]), quant);
  const engines = usable.filter(build => build.quant === buildSelect.value);
  fillOptions(engineSelect, "Choose an engine", engines.map(build => [build.engine, build.engine]), engine);
  buildSelect.disabled = !quants.length;
  engineSelect.disabled = !engines.length;
  const notes = builds.flatMap(build => {
    const details = [...unavailableReasons(build), build.warning].filter(Boolean);
    return details.length ? [node("li", build.quant + " / " + build.engine + " · " + details.join(" · "))] : [];
  });
  if (!slotDraft.models.length) notes.push(node("li", "No catalog models for this slot."));
  if (modelSelect.value && !builds.length) notes.push(node("li", "This model has no catalog builds."));
  $("blocked-builds").replaceChildren(...notes);
}

modelSelect.onchange = () => renderBuildChoices("", "");
buildSelect.onchange = () => renderBuildChoices(buildSelect.value, "");

function renderBackends(focusIndex, focusAction) {
  const local = hasLocal();
  $("catalog-fields").hidden = !local;
  $("remote-field").hidden = local;
  for (const select of [modelSelect, buildSelect, engineSelect]) select.required = local;
  $("remote-name").required = !local;

  const available = admin.connections.map(row => [String(row.id), row.name]);
  if (!local && slotDraft.models.length) available.unshift(["local", "Local"]);
  fillOptions(backendSelect, available.length ? "Choose a backend" : "No more backends available", available);
  backendSelect.disabled = !available.length;
  $("add-backend").disabled = !backendSelect.value;

  const rows = slotDraft.backends.map((ref, index, refs) => {
    const row = node("li");
    const name = ref.kind === "local" ? "Local" :
      admin.connections.find(item => item.id === ref.connection_id)?.name || "Connection " + ref.connection_id + " (unavailable)";
    row.append(node("p", name));
    if (ref.kind === "connection") {
      const label = node("label", "Remote model (optional)");
      const input = node("input");
      input.type = "text";
      input.placeholder = "Use the slot model name";
      input.value = ref.remote_model || "";
      input.oninput = () => { ref.remote_model = input.value; };
      label.append(input);
      row.append(label);
    }

    const controls = node("div", undefined, "actions");
    const up = button("Move up", () => moveBackend(index, -1));
    const down = button("Move down", () => moveBackend(index, 1));
    const remove = button("Remove", () => {
      const model = modelSelect.value;
      refs.splice(index, 1);
      if (ref.kind === "local" && !$("remote-name").value) $("remote-name").value = model;
      renderBackends(Math.min(index, refs.length - 1), 2);
    });
    up.disabled = index === 0;
    down.disabled = index === refs.length - 1;
    for (const control of [up, down, remove]) {
      control.setAttribute("aria-label", control.textContent + " backend " + (index + 1) + ", " + name);
      controls.append(control);
    }
    row.append(controls);
    return row;
  });
  $("backend-list").replaceChildren(...rows);

  if (focusIndex !== undefined) {
    const controls = rows[focusIndex]?.querySelectorAll("button");
    const target = controls?.[focusAction];
    if (target && !target.disabled) target.focus();
    else if (controls) [...controls].find(control => !control.disabled).focus();
    else if (!backendSelect.disabled) backendSelect.focus();
    else $("remote-name").focus();
  }
}

function moveBackend(index, delta) {
  const backends = slotDraft.backends;
  const next = index + delta;
  [backends[index], backends[next]] = [backends[next], backends[index]];
  renderBackends(next, delta < 0 ? 0 : 1);
}

backendSelect.onchange = () => { $("add-backend").disabled = !backendSelect.value; };
$("add-backend").onclick = () => {
  const value = backendSelect.value;
  if (!value) return;
  slotDraft.backends.push(value === "local" ? {kind: "local"} : {kind: "connection", connection_id: Number(value)});
  backendSelect.value = "";
  renderBackends(slotDraft.backends.length - 1, 2);
};

bindForm($("slot-form"), $("slot-error"), async () => {
  if (!slotDraft.backends.length) throw new Error("Add at least one backend.");
  const local = hasLocal();
  const model = local ? modelSelect.value : $("remote-name").value.trim();
  if (!model) throw new Error("Enter a slot model name.");
  if (local && (!buildSelect.value || !engineSelect.value)) throw new Error("Choose a downloaded build and engine.");
  const body = {
    model,
    quant: local ? buildSelect.value : null,
    engine: local ? engineSelect.value : null,
    backends: slotDraft.backends.map(ref => ref.kind === "local" ? {kind: "local"} : {
      kind: "connection", connection_id: ref.connection_id, remote_model: ref.remote_model?.trim() || "",
    }),
  };
  const session = admin;
  try {
    await api("slots/" + encodeURIComponent(slotDraft.name), {method: "PUT", body, session});
    $("slot-dialog").close();
  } finally {
    // A failed engine load can still leave the new slot configuration saved.
    void refresh("slots", session);
  }
});

let testObjectUrls = [];

function releaseTestObjectUrls() {
  for (const url of testObjectUrls) URL.revokeObjectURL(url);
  testObjectUrls = [];
}

function base64ToBlob(base64, mediaType) {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return new Blob([bytes], {type: mediaType});
}

function openTestDialog(row) {
  const dialog = $("test-dialog");
  const session = admin;
  const form = $("test-form");
  form.reset();
  const inputs = $("test-inputs");
  inputs.replaceChildren();
  setMessage("test-title", "Test " + row.name + " slot");
  setMessage("test-error");
  $("test-reply").hidden = true;
  setMessage("test-backend");
  setMessage("test-time");
  setMessage("test-text");
  $("test-audio").removeAttribute("src");
  $("test-image").removeAttribute("src");
  releaseTestObjectUrls();

  const slotName = row.name;
  const text = node("textarea");
  text.rows = 3;
  text.required = true;
  const voice = node("input");
  voice.name = "voice";
  voice.required = true;
  voice.placeholder = "Voice supported by this backend";
  const file = node("input");
  file.type = "file";
  file.required = true;

  const textLabel = node("label", undefined);
  textLabel.append(node("span", "Text"), text);
  const voiceLabel = node("label", undefined);
  voiceLabel.append(node("span", "Voice"), voice);
  const fileLabel = node("label", undefined);
  fileLabel.append(node("span", "File"), file);

  const isText = ["chat", "decision", "cleanup", "embedding", "image", "rerank"].includes(slotName);
  const isSpeech = slotName === "speech";
  const isFile = slotName === "transcription" || slotName === "ocr";

  if (isText || isSpeech) {
    text.placeholder = slotName === "decision" ? "Paste a JSON object" : slotName === "rerank" ? "Enter query" : "Enter text";
    inputs.append(textLabel);
    if (slotName === "rerank") {
      const docs = node("textarea");
      docs.name = "documents";
      docs.rows = 5;
      docs.required = true;
      docs.placeholder = "Enter documents, one per line";
      const docsLabel = node("label", undefined);
      docsLabel.append(node("span", "Documents"), docs);
      inputs.append(docsLabel);
    }
    if (isSpeech) inputs.append(voiceLabel);
  }
  if (isFile) {
    file.accept = slotName === "transcription" ? "audio/*" : "image/*";
    fileLabel.append(node("p", slotName === "transcription" ? "Upload an audio file." : "Upload an image file.", "muted"));
    inputs.append(fileLabel);
  }

  const firstField = inputs.querySelector("textarea, input");
  if (firstField) firstField.toggleAttribute("autofocus", true);

  let controller;
  $("test-cancel").onclick = () => {
    if (controller) controller.abort();
    $("test-dialog").close();
  };

  const submitTest = async event => {
    event.preventDefault();
    if (form.hasAttribute("aria-busy")) return;
    const submit = $("test-submit");
    const error = $("test-error");
    error.textContent = "";
    form.setAttribute("aria-busy", "true");
    submit.disabled = true;
    controller = new AbortController();
    const {signal} = controller;
    $("test-reply").hidden = true;
    $("test-audio").removeAttribute("src");
    $("test-image").removeAttribute("src");
    releaseTestObjectUrls();
    const data = new FormData();
    if (text.value) data.append("text", text.value);
    const docs = form.querySelector('textarea[name="documents"]');
    if (docs && docs.value) data.append("documents", docs.value);
    if (voice.value) data.append("voice", voice.value);
    if (file.files.length) data.append("file", file.files[0]);
    try {
      const result = await api("slots/" + encodeURIComponent(slotName) + "/test", {
        method: "POST", body: data, session, signal,
      });
      if (signal.aborted || !dialog.open || session !== admin || form.onsubmit !== submitTest) return;
      setMessage("test-backend", "Backend: " + result.backend);
      setMessage("test-time", result.ms + " ms");
      let text = result.text;
      if (result.media_type === "application/json" && typeof text === "string") {
        try { text = JSON.stringify(JSON.parse(text), null, 2); } catch { /* keep raw */ }
      }
      setMessage("test-text", text ?? "");
      $("test-text").hidden = typeof text !== "string";
      $("test-audio").hidden = !result.audio_base64;
      $("test-image").hidden = !result.image_base64;
      for (const [id, encoded, type] of [
        ["test-audio", result.audio_base64, result.media_type],
        ["test-image", result.image_base64, "image/png"],
      ]) {
        if (!encoded) continue;
        const url = URL.createObjectURL(base64ToBlob(encoded, type));
        testObjectUrls.push(url);
        $(id).src = url;
      }
      $("test-reply").hidden = false;
    } catch (failure) {
      if (dialog.open && form.onsubmit === submitTest && session === admin) showError(error, failure);
    } finally {
      if (form.onsubmit === submitTest) {
        form.removeAttribute("aria-busy");
        submit.disabled = false;
      }
    }
  };
  form.onsubmit = submitTest;
  form.removeAttribute("aria-busy");
  $("test-submit").disabled = false;
  dialog.showModal();
  dialog.addEventListener("close", () => {
    controller?.abort();
    if (form.onsubmit !== submitTest) return;
    form.onsubmit = null;
    $("test-cancel").onclick = () => $("test-dialog").close();
    releaseTestObjectUrls();
    $("test-reply").hidden = true;
    inputs.replaceChildren();
    setMessage("test-error");
    setMessage("test-backend");
    setMessage("test-time");
    setMessage("test-text");
    $("test-audio").removeAttribute("src");
    $("test-image").removeAttribute("src");
  }, {once: true});
}

function openOptionsDialog(modelName, quant, engine) {
  const dialog = $("options-dialog");
  const form = $("options-form");
  const submit = form.querySelector('button[type="submit"]');
  const container = $("options-fields");
  const helpPopover = $("help-popover");
  const errorOutput = $("options-error");
  const session = admin;
  const controller = new AbortController();
  const {signal} = controller;
  const isCurrent = () => dialog.open && form.onsubmit === submitOptions && session === admin && !signal.aborted;
  const path = "models/" + encodeURIComponent(modelName) + "/options";
  container.replaceChildren();
  helpPopover.hidePopover();
  helpPopover.textContent = "";
  setMessage("options-title", "Speed settings · " + modelName + " · " + quant + " / " + engine);
  setMessage("options-error");
  submit.disabled = true;
  form.removeAttribute("aria-busy");

  const submitOptions = async event => {
    event.preventDefault();
    if (submit.disabled) return;
    setMessage("options-error");
    form.setAttribute("aria-busy", "true");
    submit.disabled = true;
    try {
      const values = Object.fromEntries([...container.querySelectorAll("input[name]")]
        .filter(input => input.value !== "").map(input => [input.name, Number(input.value)]));
      await api(path, {method: "PUT", body: {engine, values}, session, signal});
      if (isCurrent()) dialog.close();
    } catch (failure) {
      if (isCurrent()) showError(errorOutput, failure);
    } finally {
      if (isCurrent()) {
        form.removeAttribute("aria-busy");
        submit.disabled = false;
      }
    }
  };
  form.onsubmit = submitOptions;
  dialog.showModal();
  dialog.addEventListener("close", () => {
    controller.abort();
    if (form.onsubmit !== submitOptions) return;
    form.onsubmit = null;
    helpPopover.hidePopover();
    helpPopover.textContent = "";
    container.replaceChildren();
  }, {once: true});

  api(path + "?engine=" + encodeURIComponent(engine), {session, signal}).then(({fields, values}) => {
    if (!isCurrent()) return;
    for (const field of fields) {
      const input = node("input");
      input.type = "number";
      input.name = field.key;
      input.min = String(field.min);
      input.max = String(field.max);
      input.value = values[field.key] == null ? "" : String(values[field.key]);
      input.placeholder = "Default";
      const label = node("label", field.label);
      label.append(input);
      const row = node("div", undefined, "option-field");
      row.append(label);
      if (field.help) {
        const help = button("?", () => {
          helpPopover.textContent = field.help;
          helpPopover.togglePopover();
        });
        help.setAttribute("aria-label", "Help: " + field.label);
        help.setAttribute("aria-controls", "help-popover");
        row.append(help);
      }
      container.append(row);
    }
    submit.disabled = !fields.length;
    if (document.activeElement === dialog.querySelector("[data-cancel]")) container.querySelector("input")?.focus();
  }).catch(error => {
    if (isCurrent()) showError(errorOutput, error);
  });
}

function describeHardware(hardware) {
  if (!hardware) return "Hardware data unavailable.";
  const parts = [];
  if (hardware.cpu_cores != null) parts.push(hardware.cpu_cores + " CPU cores");
  if (hardware.arch) parts.push(hardware.arch);
  if (hardware.ram_total_mb != null) parts.push(hardware.ram_total_mb + " MB RAM");
  if (hardware.disk_free_mb != null) parts.push(hardware.disk_free_mb + " MB free disk");
  if (hardware.gpu) parts.push(hardware.gpu.name + " · " + hardware.gpu.vram_total_mb + " MB VRAM");
  return parts.join(" · ") || "Hardware data unavailable.";
}

function renderModels({models, hardware}, session) {
  session.models = models;
  setMessage("hardware", describeHardware(hardware));
  const expanded = new Set([...$("model-list").querySelectorAll("details[open]")].map(row => row.dataset.model));
  const rows = models.map(model => {
    const details = node("details", undefined, "record");
    details.dataset.model = model.name;
    details.open = expanded.has(model.name);
    const installed = model.builds.filter(build => build.downloaded).length;
    details.append(node("summary", model.title + " · " + model.slot + " · " + installed + " downloaded"));
    const builds = node("div", undefined, "builds");
    for (const build of model.builds) {
      const name = build.quant + " / " + build.engine;
      const choice = {quant: build.quant, engine: build.engine};
      const path = "models/" + encodeURIComponent(model.name);
      const action = build.downloaded ? button("Delete build", () => confirmAction(
        "delete-dialog", "Delete build?", "Delete " + model.title + " (" + name + ")?",
        "Delete build", () => api(path + "/delete", {method: "POST", body: choice}), () => refresh("models"),
      ), "danger") : button("Download", () => startDownload(path, choice, model.title + " · " + name), "primary");
      action.dataset.buildAction = "";
      action.dataset.blocked = String(!build.downloaded && !build.install_ok);
      action.setAttribute("aria-label", action.textContent + " " + model.title + " " + name);
      const information = [
        build.downloaded ? "Downloaded" : "Not downloaded",
        build.file_mb ? build.file_mb + " MB" : "",
        !build.downloaded && !build.install_ok ? build.install_reason || "Hardware blocks download" : "",
        !build.activate_ok ? build.activate_reason || "Hardware blocks activation" : "",
        build.warning,
        build.note,
      ].filter(Boolean).join(" · ");
      const actions = [action];
      if (build.has_options) {
        const speed = button("Speed", () => openOptionsDialog(model.name, build.quant, build.engine));
        speed.setAttribute("aria-label", "Speed settings for " + model.title + " " + name);
        actions.push(speed);
      }
      builds.append(record(name, information, actions));
    }
    if (!model.builds.length) builds.append(node("p", "No catalog builds.", "muted"));
    details.append(builds);
    return details;
  });
  replaceRecords("model-list", rows, "No catalog models.");
  updateBuildActions(session);
}

function updateBuildActions(session) {
  if (session !== admin) return;
  const busy = !session.progressReady || session.watchingDownload || session.startingDownload;
  for (const control of $("model-list").querySelectorAll("[data-build-action]")) {
    control.disabled = busy || control.dataset.blocked === "true";
  }
}

async function startDownload(path, choice, label) {
  const session = admin;
  if (!session || session.watchingDownload || session.startingDownload) return;
  session.startingDownload = true;
  updateBuildActions(session);
  setMessage("download-error");
  setMessage("download-status", "Starting download for " + label + "...");
  try {
    await api(path + "/download", {method: "POST", body: choice, session});
    void watchDownload(true);
  } catch (error) {
    if (session !== admin) return;
    showError($("download-error"), error);
    setMessage("download-status");
    void watchDownload(false, true);
  } finally {
    session.startingDownload = false;
    updateBuildActions(session);
  }
}

function formatBytes(bytes) {
  return (bytes / (1024 * 1024)).toLocaleString(undefined, {maximumFractionDigits: 1}) + " MiB";
}

async function watchDownload(accepted = false, keepError = false) {
  const session = admin;
  if (!session || session.watchingDownload) return;
  session.watchingDownload = true;
  updateBuildActions(session);
  let completed = false;
  try {
    while (session === admin) {
      try {
        const {active, label, done, total, running, error} = await api("progress", {session});
        session.progressReady = true;
        $("download-meter").hidden = !active || !running;
        if (error || !keepError) setMessage("download-error", error || "");
        if (!running) {
          completed = accepted;
          if (accepted) setMessage("download-status", error ? "Download failed." : "Download complete.");
          break;
        }
        accepted = true;
        keepError = false;
        const bar = $("download-progress");
        if (total > 0) {
          bar.max = total;
          bar.value = done;
        } else {
          bar.removeAttribute("value");
        }
        const status = "Downloading " + (label || "model weights");
        if ($("download-status").textContent !== status) setMessage("download-status", status);
        setMessage("download-bytes", formatBytes(done) + (total > 0 ? " / " + formatBytes(total) : ""));
      } catch (error) {
        if (session !== admin || error.name === "AbortError") break;
        setMessage("download-error", "Could not read download progress. Retrying...");
      }
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
    if (completed) await refresh("models", session);
  } finally {
    session.watchingDownload = false;
    updateBuildActions(session);
  }
}

function openConnection(row) {
  connectionId = row?.id;
  const form = $("connection-form");
  form.reset();
  form.elements.name.value = row?.name || "";
  form.elements.url.value = row?.url || "";
  $("token-hint").hidden = !row?.has_token;
  setMessage("connection-title", row ? "Edit connection" : "Add connection");
  setMessage("connection-error");
  $("connection-dialog").showModal();
}

$("add-connection").onclick = () => openConnection();
$("connection-dialog").addEventListener("close", event => {
  if (!event.currentTarget.open) $("connection-form").elements.token.value = "";
});
bindForm($("connection-form"), $("connection-error"), async form => {
  const body = {name: form.elements.name.value.trim(), url: form.elements.url.value.trim()};
  const token = form.elements.token.value;
  if (token) body.token = token;
  const editing = connectionId !== undefined;
  const session = admin;
  await api(editing ? "connections/" + connectionId : "connections", {
    method: editing ? "PUT" : "POST", body, session,
  });
  $("connection-dialog").close();
  void refresh("connections", session);
});

function renderConnections(rows, session) {
  session.connections = rows;
  replaceRecords("connection-list", rows.map(row => record(
    row.name, row.url + " · " + (row.has_token ? "Token stored" : "No token"), [
      button("Edit", () => openConnection(row)),
      button("Delete", () => confirmAction(
        "delete-dialog", "Delete connection?", "Delete " + row.name + "?", "Delete connection",
        () => api("connections/" + row.id, {method: "DELETE"}), () => refresh("connections"),
      ), "danger"),
    ],
  )), "No connections. Add a connection to use a remote backend.");
  if (session.slots) renderSlots(session.slots);
}

function formatDate(value) {
  if (!value) return "Never";
  const date = new Date(typeof value === "number" ? value * 1000 : value);
  return Number.isNaN(date.valueOf()) ? String(value) : date.toLocaleString();
}

function renderTokens(rows) {
  replaceRecords("token-list", rows.map(row => record(
    row.name, "Created " + formatDate(row.created_at) + " · Last used " + formatDate(row.last_used_at), [
      button("Revoke", () => confirmAction(
        "delete-dialog", "Revoke token?", "Revoke the token for " + row.name + "?", "Revoke token",
        () => api("tokens/" + row.id, {method: "DELETE"}), () => refresh("tokens"),
      ), "danger"),
    ],
  )), "No access tokens.");
}

bindForm($("token-form"), $("token-form-error"), async form => {
  const session = admin;
  const result = await api("tokens", {method: "POST", body: {name: form.elements.name.value.trim()}, session});
  setMessage("token-value", result.token);
  setMessage("copy-status");
  $("new-token").hidden = false;
  form.reset();
  void refresh("tokens", session);
});

$("copy-token").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("token-value").textContent);
    setMessage("copy-status", "Copied.");
  } catch {
    setMessage("copy-status", "Select the token text and copy it.");
  }
};

function renderEngines(rows) {
  const records = rows.flatMap(row => Array.isArray(row.workers)
    ? row.workers.map(worker => record("Worker: " + worker.name, worker.healthy ? "Healthy" : "Not running"))
    : [record(row.name, row.healthy ? "Healthy" : "Unavailable")]);
  replaceRecords("engine-list", records, "No engines registered.");
}

function renderSettings([settings, engines]) {
  const form = $("settings-form");
  const ollama = form.elements.url;
  ollama.value = settings.ollama_url || "";
  const container = $("worker-urls");
  container.replaceChildren();
  const workerKeys = new Set(engines.flatMap(engine => (engine.workers ?? []).map(worker => "worker_url_" + worker.name)));
  for (const key of Object.keys(settings)) {
    if (key.startsWith("worker_url_")) workerKeys.add(key);
  }
  for (const key of [...workerKeys].sort()) {
    const service = key.slice("worker_url_".length);
    const input = node("input");
    input.type = "url";
    input.name = key;
    input.placeholder = "http://worker-" + service + ":8000";
    input.value = settings[key] || "";
    input.autocomplete = "off";
    const label = node("label", undefined);
    label.append(node("span", service + " worker URL"), input);
    container.append(label);
  }
  form.querySelector('button[type="submit"]').disabled = false;
}

bindForm($("settings-form"), $("settings-error"), async form => {
  setMessage("settings-saved");
  const session = admin;
  const body = {ollama_url: form.elements.url.value.trim()};
  for (const input of $("worker-urls").querySelectorAll("input[name]")) {
    body[input.name] = input.value.trim();
  }
  await api("settings", {method: "PUT", body, session});
  setMessage("settings-saved", "Settings saved.");
  void refresh("engines", session);
});

const render = {
  slots: renderSlots,
  models: renderModels,
  connections: renderConnections,
  tokens: renderTokens,
  settings: renderSettings,
  engines: renderEngines,
};

void showAuth("", true);
