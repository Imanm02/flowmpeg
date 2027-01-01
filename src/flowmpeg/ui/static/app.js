"use strict";

const token = document
  .querySelector('meta[name="flowmpeg-token"]')
  .getAttribute("content");

const state = {
  schema: null,
  selectedCategory: "all",
  selectedCommand: null,
  query: "",
  preview: null,
  previewRequest: null,
  formRevision: 0,
  selectedExample: null,
  favorites: new Set(),
  jobs: new Map(),
  jobsRequest: null,
  clearingJobs: false,
  readiness: null,
  pollTimer: null,
  fileBrowser: null,
  lastDirectory: null,
  presets: [],
  submission: null,
  preferencesEnabled: false,
  browserUnsavedPreferences: new Set(),
  browserPreferenceWarning: null,
  preferenceRevision: 0,
  preferenceWrites: Promise.resolve(),
};

const elements = {
  connection: document.querySelector("#connection-status"),
  stats: document.querySelectorAll("#surface-stats dd"),
  categoryList: document.querySelector("#category-list"),
  commandList: document.querySelector("#command-list"),
  search: document.querySelector("#command-search"),
  welcome: document.querySelector("#welcome-panel"),
  commandPanel: document.querySelector("#command-panel"),
  commandCategory: document.querySelector("#command-category"),
  commandTitle: document.querySelector("#command-title"),
  commandSummary: document.querySelector("#command-summary"),
  commandFacts: document.querySelector("#command-facts"),
  commandPreview: document.querySelector("#command-preview"),
  examplePanel: document.querySelector("#example-panel"),
  exampleList: document.querySelector("#example-list"),
  copyExample: document.querySelector("#copy-example"),
  form: document.querySelector("#command-form"),
  basicFields: document.querySelector("#basic-fields"),
  advancedFields: document.querySelector("#advanced-fields"),
  advancedSection: document.querySelector("#advanced-section"),
  previewButton: document.querySelector("#preview-button"),
  runButton: document.querySelector("#run-button"),
  cancelSubmission: document.querySelector("#cancel-submission"),
  copyCommand: document.querySelector("#copy-command"),
  formErrors: document.querySelector("#form-errors"),
  themeSelect: document.querySelector("#theme-select"),
  toastRegion: document.querySelector("#toast-region"),
  readinessCard: document.querySelector("#readiness-card"),
  readinessTitle: document.querySelector("#readiness-title"),
  readinessMessage: document.querySelector("#readiness-message"),
  ffmpegStatus: document.querySelector("#ffmpeg-status"),
  ffprobeStatus: document.querySelector("#ffprobe-status"),
  favoriteButton: document.querySelector("#favorite-button"),
  jobList: document.querySelector("#job-list"),
  clearJobs: document.querySelector("#clear-jobs"),
  fileDialog: document.querySelector("#file-dialog"),
  fileDialogTitle: document.querySelector("#file-dialog-title"),
  fileDialogClose: document.querySelector("#file-dialog-close"),
  fileParent: document.querySelector("#file-parent"),
  fileCurrentPath: document.querySelector("#file-current-path"),
  fileGo: document.querySelector("#file-go"),
  fileNewFolder: document.querySelector("#file-new-folder"),
  fileEntries: document.querySelector("#file-entries"),
  fileSelectionSummary: document.querySelector("#file-selection-summary"),
  fileCancel: document.querySelector("#file-cancel"),
  fileUsePath: document.querySelector("#file-use-path"),
  outputNameField: document.querySelector("#output-name-field"),
  outputFileName: document.querySelector("#output-file-name"),
  presetSelect: document.querySelector("#preset-select"),
  savePreset: document.querySelector("#save-preset"),
  deletePreset: document.querySelector("#delete-preset"),
  exportPresets: document.querySelector("#export-presets"),
  importPresets: document.querySelector("#import-presets"),
  presetFile: document.querySelector("#preset-file"),
  preferencesStatus: document.querySelector("#preferences-status"),
};

async function api(path, options = {}) {
  const method = options.method || "GET";
  const headers = new Headers(options.headers || {});
  if (method !== "GET") {
    headers.set("Content-Type", "application/json");
    headers.set("X-Flowmpeg-Token", token);
  }
  const response = await fetch(path, {...options, method, headers});
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.message || "The local request failed");
    error.status = response.status;
    error.data = data;
    throw error;
  }
  return data;
}

function visibleCommands() {
  const query = state.query.trim().toLowerCase();
  return state.schema.commands.filter((command) => {
    const matchesCategory =
      state.selectedCategory === "all" ||
      command.category === state.selectedCategory;
    const text = [
      command.name,
      command.summary,
      ...command.aliases,
      ...command.tags,
    ]
      .join(" ")
      .toLowerCase();
    return matchesCategory && (!query || text.includes(query));
  }).sort((first, second) => {
    const favoriteDifference =
      Number(state.favorites.has(second.name)) -
      Number(state.favorites.has(first.name));
    return favoriteDifference || first.name.localeCompare(second.name);
  });
}

function categoryButton(value, label, count) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "category-button";
  button.classList.toggle("selected", state.selectedCategory === value);
  button.setAttribute(
    "aria-pressed",
    String(state.selectedCategory === value),
  );
  button.textContent = `${label} ${count}`;
  button.addEventListener("click", () => {
    state.selectedCategory = value;
    renderNavigation();
  });
  return button;
}

function selectCommand(command) {
  state.selectedCommand = command;
  invalidatePreview();
  elements.welcome.hidden = true;
  elements.commandPanel.hidden = false;
  elements.commandCategory.textContent = command.category;
  elements.commandTitle.textContent = command.name
    .split("-")
    .map((word) => word[0].toUpperCase() + word.slice(1))
    .join(" ");
  elements.commandSummary.textContent = command.summary;
  elements.commandPreview.textContent =
    "Fill the required fields to preview the command.";
  elements.commandFacts.replaceChildren(
    factElement(`Input: ${command.inputKind}`),
    factElement(`Output: ${command.outputKind}`),
  );
  if (command.aliases.length) {
    elements.commandFacts.append(
      factElement(`Shortcuts: ${command.aliases.join(", ")}`),
    );
  }
  renderExamples(command);
  updateFavoriteButton();
  elements.runButton.disabled = command.name === "ui" || Boolean(state.submission);
  elements.runButton.title =
    command.name === "ui"
      ? "The interface is already running"
      : "Run this command on the current computer";
  renderForm(command);
  renderPresetOptions();
  history.replaceState(null, "", `#command=${encodeURIComponent(command.name)}`);
  renderNavigation();
  elements.commandPanel.scrollIntoView({behavior: "smooth", block: "start"});
}

function loadFavorites() {
  try {
    const values = JSON.parse(localStorage.getItem("flowmpeg-favorites") || "[]");
    if (Array.isArray(values)) {
      state.favorites = new Set(
        values.filter((value) => typeof value === "string"),
      );
    }
  } catch {
    state.favorites = new Set();
  }
}

function isPreset(value) {
  return Boolean(
    value &&
      typeof value.id === "string" &&
      typeof value.name === "string" &&
      typeof value.command === "string" &&
      value.values &&
      typeof value.values === "object" &&
      !Array.isArray(value.values),
  );
}

class PresetValidationError extends Error {}

function preferenceValues(presets = state.presets) {
  return {
    theme: elements.themeSelect.value,
    favorites: [...state.favorites].sort(),
    presets,
  };
}

async function validatePresetDocument(presets) {
  const body = JSON.stringify(preferenceValues(presets), (key, value) => {
    if (typeof value === "number" && !Number.isFinite(value)) {
      throw new PresetValidationError("Preset numbers must be finite.");
    }
    return value;
  });
  await api("/api/preferences/validate", {method: "POST", body});
}

async function checkPresetChange(presets) {
  const previous = JSON.stringify(preferenceValues());
  await validatePresetDocument(presets);
  if (JSON.stringify(preferenceValues()) !== previous) {
    throw new PresetValidationError("Preferences changed while checking presets. Try again.");
  }
}

function presetFailureReason(error) {
  if (error instanceof SyntaxError) {
    return "Use a valid JSON array of preset objects.";
  }
  return error instanceof PresetValidationError || [400, 413].includes(error.status)
    ? error.message
    : "The file or preferences could not be read or checked.";
}

function loadPresets() {
  try {
    const values = JSON.parse(localStorage.getItem("flowmpeg-presets") || "[]");
    state.presets = Array.isArray(values) ? values.filter(isPreset) : [];
  } catch {
    state.presets = [];
  }
}

function savePresets() {
  if (state.preferencesEnabled) {
    savePreferences();
    return null;
  }
  return saveBrowserPreference("flowmpeg-presets", JSON.stringify(state.presets));
}

function saveBrowserPreference(key, value) {
  try {
    localStorage.setItem(key, value);
    state.browserUnsavedPreferences.delete(key);
  } catch {
    state.browserUnsavedPreferences.add(key);
  }
  elements.preferencesStatus.textContent = state.browserUnsavedPreferences.size
    ? "Browser storage could not save some preferences. Unsaved changes work in this tab but may be lost on reload. Export presets to keep a copy."
    : state.browserPreferenceWarning || "Preferences saved in this browser.";
  return !state.browserUnsavedPreferences.has(key);
}

function savePreferences() {
  const revision = ++state.preferenceRevision;
  const body = JSON.stringify(preferenceValues());
  elements.preferencesStatus.textContent = "Saving local preferences...";
  state.preferenceWrites = state.preferenceWrites.then(async () => {
    await api("/api/preferences", {method: "POST", body});
    if (revision === state.preferenceRevision) {
      elements.preferencesStatus.textContent = "Preferences saved on this computer.";
    }
  }).catch((error) => {
    if (revision === state.preferenceRevision) {
      elements.preferencesStatus.textContent = `Preferences were not saved: ${error.message}`;
    }
  });
}

function renderPresetOptions() {
  elements.presetSelect.replaceChildren(
    new Option("Choose a saved preset", ""),
  );
  if (!state.selectedCommand) {
    return;
  }
  const presets = state.presets
    .filter((preset) => preset.command === state.selectedCommand.name)
    .sort((first, second) => first.name.localeCompare(second.name));
  for (const preset of presets) {
    elements.presetSelect.append(new Option(preset.name, preset.id));
  }
  elements.deletePreset.disabled = true;
}

elements.savePreset.addEventListener("click", async () => {
  if (!state.selectedCommand) {
    return;
  }
  const name = window.prompt("Preset name");
  if (!name?.trim()) {
    return;
  }
  const presets = [...state.presets, {
    id: `${Date.now()}-${Math.random().toString(36).slice(2)}`,
    name: name.trim(),
    command: state.selectedCommand.name,
    values: collectValues(),
  }];
  try {
    await checkPresetChange(presets);
  } catch (error) {
    showToast(`Preset was not added. ${presetFailureReason(error)}`);
    return;
  }
  state.presets = presets;
  const saved = savePresets();
  renderPresetOptions();
  showToast(state.preferencesEnabled
    ? "Preset added; saving local preferences."
    : saved ? "Preset saved in this browser." : "Preset added in this tab only. Export it before reloading.");
});

elements.presetSelect.addEventListener("change", () => {
  const preset = state.presets.find(
    (value) => value.id === elements.presetSelect.value,
  );
  elements.deletePreset.disabled = !preset;
  if (!preset) {
    return;
  }
  applyFormValues(preset.values);
  showToast("Preset loaded.");
});

elements.deletePreset.addEventListener("click", () => {
  const id = elements.presetSelect.value;
  if (!id) {
    return;
  }
  state.presets = state.presets.filter((preset) => preset.id !== id);
  const saved = savePresets();
  renderPresetOptions();
  showToast(state.preferencesEnabled
    ? "Preset removed; saving local preferences."
    : saved ? "Preset deleted from this browser." : "Preset removed in this tab only; the stored copy may return on reload.");
});

elements.exportPresets.addEventListener("click", () => {
  const blob = new Blob([JSON.stringify(state.presets, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "flowmpeg-presets.json";
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
  showToast(`${state.presets.length} presets exported.`);
});

function presetCommandExists(preset) {
  return state.schema?.commands.some((command) => command.name === preset.command);
}

elements.importPresets.addEventListener("click", () => {
  elements.presetFile.value = "";
  elements.presetFile.click();
});

elements.presetFile.addEventListener("change", async () => {
  const file = elements.presetFile.files?.[0];
  if (!file) {
    return;
  }
  elements.importPresets.disabled = true;
  try {
    if (file.size > 1_048_576) {
      throw new PresetValidationError("Preset files cannot exceed 1 MiB.");
    }
    const parsed = JSON.parse(await file.text());
    if (!Array.isArray(parsed)) {
      throw new PresetValidationError("The preset file must contain a JSON array.");
    }
    await validatePresetDocument(parsed);
    const imported = parsed.filter(presetCommandExists);
    if (!imported.length) {
      throw new PresetValidationError("The file has no presets for commands in this version.");
    }
    const merged = new Map(state.presets.map((preset) => [preset.id, preset]));
    for (const preset of imported) {
      merged.set(preset.id, preset);
    }
    const presets = [...merged.values()];
    await checkPresetChange(presets);
    state.presets = presets;
    const saved = savePresets();
    renderPresetOptions();
    showToast(!state.preferencesEnabled && !saved
      ? `${imported.length} presets imported in this tab only; export before reloading.`
      : `${imported.length} presets imported.`);
  } catch (error) {
    showToast(`Preset file could not be imported. ${presetFailureReason(error)} Existing presets were kept.`);
  } finally {
    elements.importPresets.disabled = false;
  }
});

function applyFormValues(values) {
  const advancedOpen = elements.advancedSection.open;
  renderForm(state.selectedCommand);
  elements.advancedSection.open = advancedOpen;
  for (const field of state.selectedCommand.fields) {
    const control = elements.form.elements.namedItem(field.name);
    if (!control || !Object.prototype.hasOwnProperty.call(values, field.name)) {
      continue;
    }
    const value = values[field.name];
    const clear = elements.form.querySelector(
      `[data-clear-for="${field.name}"]`,
    );
    if (clear) {
      clear.checked = value === null;
      control.disabled = clear.checked;
    }
    if (field.kind === "boolean") {
      control.checked = Boolean(value);
    } else if (field.multiple && Array.isArray(value)) {
      control.value = value.join("\n");
    } else if (value !== null) {
      control.value = String(value);
    }
  }
  elements.form.dispatchEvent(new Event("input", {bubbles: true}));
}

function updateFavoriteButton() {
  const saved = state.favorites.has(state.selectedCommand?.name);
  elements.favoriteButton.textContent = saved
    ? "Remove favorite"
    : "Save favorite";
  elements.favoriteButton.setAttribute("aria-pressed", String(saved));
}

function renderExamples(command) {
  const examples = command.examples || [];
  state.selectedExample = examples[0] || null;
  elements.examplePanel.hidden = !examples.length;
  elements.copyExample.disabled = !examples.length;
  elements.exampleList.replaceChildren();
  for (const example of examples.slice(0, 3)) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "example-command";
    const code = document.createElement("code");
    code.textContent = example;
    button.append(code);
    button.addEventListener("click", () => {
      state.selectedExample = example;
      void copyText(example, "Example command copied.");
    });
    elements.exampleList.append(button);
  }
}

elements.favoriteButton.addEventListener("click", () => {
  if (!state.selectedCommand) {
    return;
  }
  const name = state.selectedCommand.name;
  const added = !state.favorites.has(name);
  if (added) {
    state.favorites.add(name);
  } else {
    state.favorites.delete(name);
  }
  if (state.preferencesEnabled) {
    savePreferences();
    showToast(added
      ? "Favorite added; saving local preferences."
      : "Favorite removed; saving local preferences.");
  } else {
    const saved = saveBrowserPreference("flowmpeg-favorites", JSON.stringify([...state.favorites].sort()));
    showToast(saved
      ? added ? "Favorite saved in this browser." : "Favorite removed from this browser."
      : added ? "Favorite added in this tab only." : "Favorite removed in this tab only; the stored copy may return on reload.");
  }
  updateFavoriteButton();
  renderNavigation();
});

function renderForm(command) {
  elements.form.reset();
  elements.basicFields.replaceChildren();
  elements.advancedFields.replaceChildren();
  for (const field of command.fields) {
    const control = renderField(field);
    const target = field.advanced
      ? elements.advancedFields
      : elements.basicFields;
    target.append(control);
  }
  elements.advancedSection.hidden = !command.fields.some(
    (field) => field.advanced,
  );
  elements.advancedSection.open = false;
}

function renderField(field) {
  if (field.kind === "boolean") {
    return renderBooleanField(field);
  }
  const wrapper = document.createElement("div");
  wrapper.className = "field";
  wrapper.classList.toggle("wide", field.multiple || field.pathRole !== "none");

  const label = document.createElement("label");
  label.className = "field-label";
  label.htmlFor = `field-${field.name}`;
  label.textContent = field.label;
  if (field.required) {
    const required = document.createElement("span");
    required.className = "required-mark";
    required.textContent = " required";
    label.append(required);
  }

  const control = createFieldControl(field);
  control.id = `field-${field.name}`;
  control.name = field.name;
  control.required = field.required;
  control.setAttribute("aria-describedby", `help-${field.name}`);

  const help = document.createElement("span");
  help.className = "field-help";
  help.id = `help-${field.name}`;
  help.textContent = field.help || pathHelp(field.pathRole);
  wrapper.append(label);
  if (field.pathRole !== "none") {
    const row = document.createElement("div");
    row.className = "path-control";
    const browse = document.createElement("button");
    browse.type = "button";
    browse.className = "secondary-button";
    browse.textContent = "Browse";
    browse.addEventListener("click", () => openFileDialog(field, control));
    row.append(control, browse);
    wrapper.append(row);
  } else {
    wrapper.append(control);
  }
  wrapper.append(help);

  if (field.clearFlags.length) {
    const clearLabel = document.createElement("label");
    clearLabel.className = "clear-field";
    const clear = document.createElement("input");
    clear.type = "checkbox";
    clear.dataset.clearFor = field.name;
    clear.addEventListener("change", () => {
      control.disabled = clear.checked;
    });
    const text = document.createElement("span");
    text.textContent = `Use ${field.clearFlags[0]} instead`;
    clearLabel.append(clear, text);
    wrapper.append(clearLabel);
  }
  return wrapper;
}

function renderBooleanField(field) {
  const label = document.createElement("label");
  label.className = "boolean-field";
  const input = document.createElement("input");
  input.type = "checkbox";
  input.name = field.name;
  input.checked = Boolean(field.default);
  const text = document.createElement("span");
  const title = document.createElement("strong");
  title.textContent = field.label;
  const help = document.createElement("small");
  help.className = "field-help";
  help.textContent = field.help;
  text.append(title, help);
  label.append(input, text);
  return label;
}

function createFieldControl(field) {
  if (field.multiple) {
    const textarea = document.createElement("textarea");
    textarea.rows = 3;
    textarea.placeholder = field.pathRole === "none"
      ? "One value per line"
      : "One literal path per line; spaces are kept";
    return textarea;
  }
  if (field.kind === "choice") {
    const select = document.createElement("select");
    if (!field.required && field.default === null) {
      select.append(new Option("Use command default", ""));
    }
    for (const choice of field.choices) {
      const option = new Option(choice, choice);
      option.selected = String(field.default) === choice;
      select.append(option);
    }
    return select;
  }
  const input = document.createElement("input");
  input.type = field.kind === "number" ? "number" : "text";
  if (field.kind === "number") {
    input.step = field.integer ? "1" : "any";
    if (field.minimum !== null) {
      input.min = String(field.minimum);
      input.dataset.exclusiveMinimum = String(field.exclusiveMinimum);
    }
  }
  if (field.default !== null) {
    input.value = String(field.default);
  }
  input.placeholder = pathPlaceholder(field.pathRole);
  return input;
}

function pathPlaceholder(role) {
  const placeholders = {
    "input-file": "Choose or enter an input path",
    "input-files": "Enter one input path per line",
    "input-directory": "Choose an input folder",
    "output-file": "Choose an output path",
    "output-directory": "Choose an output folder",
  };
  return placeholders[role] || "";
}

function pathHelp(role) {
  return role === "none" ? "" : "This path stays on your computer.";
}

async function openFileDialog(field, control) {
  state.fileBrowser = {
    field,
    control,
    listing: null,
    selected: new Set(),
    request: null,
  };
  elements.fileDialogTitle.textContent = field.label;
  elements.outputNameField.hidden = field.pathRole !== "output-file";
  elements.fileNewFolder.hidden = !field.pathRole.startsWith("output-");
  elements.outputFileName.value = "";
  elements.fileSelectionSummary.textContent = "Nothing selected";
  elements.fileDialog.showModal();
  await loadDirectory(state.lastDirectory);
}

async function loadDirectory(path) {
  const browser = state.fileBrowser;
  if (!browser || !elements.fileDialog.open) {
    return;
  }
  const request = {};
  browser.request = request;
  browser.listing = null;
  browser.selected.clear();
  elements.fileSelectionSummary.textContent = "Nothing selected";
  elements.fileUsePath.disabled = true;
  elements.fileNewFolder.disabled = true;
  elements.fileParent.disabled = true;
  elements.fileEntries.replaceChildren();
  const loading = document.createElement("p");
  loading.className = "empty-state";
  loading.textContent = "Loading local paths...";
  elements.fileEntries.append(loading);
  try {
    const listing = await api("/api/files", {
      method: "POST",
      body: JSON.stringify({path: path || null}),
    });
    if (state.fileBrowser !== browser || browser.request !== request || !elements.fileDialog.open) {
      return;
    }
    browser.listing = listing;
    state.lastDirectory = listing.path;
    elements.fileCurrentPath.value = listing.path;
    elements.fileParent.disabled = !listing.parent;
    elements.fileUsePath.disabled = false;
    elements.fileNewFolder.disabled = false;
    renderFileEntries();
  } catch (error) {
    if (state.fileBrowser !== browser || browser.request !== request || !elements.fileDialog.open) {
      return;
    }
    elements.fileEntries.replaceChildren();
    const message = document.createElement("p");
    message.className = "form-errors";
    message.textContent = error.message;
    elements.fileEntries.append(message);
  } finally {
    if (state.fileBrowser === browser && browser.request === request) {
      browser.request = null;
    }
  }
}

function renderFileEntries() {
  const browser = state.fileBrowser;
  elements.fileEntries.replaceChildren();
  if (!browser.listing.entries.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "This folder is empty.";
    elements.fileEntries.append(empty);
  }
  for (const entry of browser.listing.entries) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "file-entry";
    button.classList.toggle("selected", browser.selected.has(entry.path));
    button.setAttribute("role", "option");
    button.setAttribute("aria-selected", String(browser.selected.has(entry.path)));
    const name = document.createElement("span");
    name.textContent = entry.name;
    const detail = document.createElement("small");
    detail.textContent = entry.directory ? "Folder" : formatBytes(entry.size);
    button.append(name, detail);
    button.addEventListener("dblclick", () => {
      if (entry.directory) {
        loadDirectory(entry.path);
      }
    });
    button.addEventListener("click", () => toggleFileSelection(entry));
    elements.fileEntries.append(button);
  }
  if (browser.listing.truncated) {
    const warning = document.createElement("p");
    warning.className = "empty-state";
    warning.textContent = "This folder has more than 1000 entries. Only the first 1000 found by the system are considered, then sorted. Enter a full path for a file not shown here.";
    elements.fileEntries.append(warning);
  }
}

function toggleFileSelection(entry) {
  const browser = state.fileBrowser;
  const wantsDirectory = ["input-directory", "output-directory"].includes(
    browser.field.pathRole,
  );
  if (entry.directory !== wantsDirectory && browser.field.pathRole !== "input-files") {
    return;
  }
  if (entry.directory && browser.field.pathRole === "input-files") {
    loadDirectory(entry.path);
    return;
  }
  if (browser.field.pathRole === "input-files") {
    if (browser.selected.has(entry.path)) {
      browser.selected.delete(entry.path);
    } else {
      browser.selected.add(entry.path);
    }
  } else {
    browser.selected.clear();
    browser.selected.add(entry.path);
  }
  const count = browser.selected.size;
  elements.fileSelectionSummary.textContent = count
    ? `${count} path${count === 1 ? "" : "s"} selected`
    : "Nothing selected";
  renderFileEntries();
}

function formatBytes(value) {
  if (value === null) {
    return "File";
  }
  if (value < 1024) {
    return `${value} B`;
  }
  if (value < 1024 ** 2) {
    return `${(value / 1024).toFixed(1)} KiB`;
  }
  if (value < 1024 ** 3) {
    return `${(value / 1024 ** 2).toFixed(1)} MiB`;
  }
  return `${(value / 1024 ** 3).toFixed(1)} GiB`;
}

function closeFileDialog() {
  elements.fileDialog.close();
  state.fileBrowser = null;
}

elements.fileParent.addEventListener("click", () => {
  if (state.fileBrowser?.listing?.parent) {
    loadDirectory(state.fileBrowser.listing.parent);
  }
});
elements.fileGo.addEventListener("click", () => {
  loadDirectory(elements.fileCurrentPath.value.trim());
});
elements.fileNewFolder.addEventListener("click", async () => {
  const browser = state.fileBrowser;
  const listing = browser?.listing;
  if (!listing) {
    return;
  }
  const name = window.prompt("New folder name");
  if (name === null) {
    return;
  }
  try {
    await api("/api/directories", {
      method: "POST",
      body: JSON.stringify({
        parent: listing.path,
        name: name.trim(),
      }),
    });
    showToast("Folder created.");
    if (state.fileBrowser === browser && browser.listing === listing && elements.fileDialog.open) {
      await loadDirectory(listing.path);
    }
  } catch (error) {
    showToast(error.message);
  }
});
elements.fileCurrentPath.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    loadDirectory(elements.fileCurrentPath.value.trim());
  }
});
elements.fileDialogClose.addEventListener("click", closeFileDialog);
elements.fileCancel.addEventListener("click", closeFileDialog);
elements.fileDialog.addEventListener("cancel", () => {
  state.fileBrowser = null;
});
elements.fileUsePath.addEventListener("click", () => {
  const browser = state.fileBrowser;
  if (!browser?.listing) {
    return;
  }
  let paths = [...browser.selected];
  if (browser.field.pathRole === "output-file") {
    const name = elements.outputFileName.value.trim();
    if (!name || name.includes("/") || name.includes("\\")) {
      showToast("Enter a file name without folder separators.");
      elements.outputFileName.focus();
      return;
    }
    paths = [joinLocalPath(browser.listing.path, name)];
  }
  if (["input-directory", "output-directory"].includes(browser.field.pathRole)) {
    paths = paths.length ? paths : [browser.listing.path];
  }
  if (!paths.length) {
    showToast("Select a path first.");
    return;
  }
  browser.control.value = browser.field.multiple
    ? paths.join("\n")
    : paths[0];
  browser.control.dispatchEvent(new Event("input", {bubbles: true}));
  closeFileDialog();
});

function joinLocalPath(folder, name) {
  const separator = folder.includes("\\") ? "\\" : "/";
  return folder.endsWith(separator) ? `${folder}${name}` : `${folder}${separator}${name}`;
}

function collectValues() {
  const values = {};
  for (const field of state.selectedCommand.fields) {
    const control = elements.form.elements.namedItem(field.name);
    if (!control) {
      continue;
    }
    const clear = elements.form.querySelector(
      `[data-clear-for="${field.name}"]`,
    );
    if (clear?.checked) {
      values[field.name] = null;
      continue;
    }
    if (field.kind === "boolean") {
      values[field.name] = control.checked;
      continue;
    }
    if (field.multiple) {
      const items = control.value
        .split(/\r?\n/)
        .map((value) => field.pathRole === "none" ? value.trim() : value)
        .filter(Boolean);
      if (items.length) {
        values[field.name] = items;
      }
      continue;
    }
    if (control.value === "") {
      continue;
    }
    values[field.name] =
      field.kind === "number" ? Number(control.value) : control.value;
  }
  return values;
}

function clearFormErrors() {
  elements.formErrors.hidden = true;
  elements.formErrors.replaceChildren();
  for (const control of elements.form.elements) {
    control.removeAttribute("aria-invalid");
  }
}

function showFormIssues(issues) {
  clearFormErrors();
  const list = document.createElement("ul");
  for (const issue of issues) {
    const item = document.createElement("li");
    item.textContent = issue.message;
    list.append(item);
    if (issue.field) {
      const control = elements.form.elements.namedItem(issue.field);
      control?.setAttribute("aria-invalid", "true");
    }
  }
  elements.formErrors.append(list);
  elements.formErrors.hidden = false;
}

function invalidatePreview() {
  state.formRevision += 1;
  state.previewRequest = null;
  state.preview = null;
  elements.copyCommand.disabled = true;
  elements.previewButton.disabled = false;
  clearFormErrors();
}

async function requestPreview() {
  if (!state.selectedCommand || state.previewRequest) {
    return;
  }
  const request = {};
  state.previewRequest = request;
  state.preview = null;
  clearFormErrors();
  elements.copyCommand.disabled = true;
  elements.previewButton.disabled = true;
  elements.commandPreview.textContent = "Building command preview...";
  try {
    const preview = await api("/api/preview", {
      method: "POST",
      body: JSON.stringify({
        command: state.selectedCommand.name,
        values: collectValues(),
      }),
    });
    if (state.previewRequest !== request) {
      return;
    }
    state.preview = preview;
    elements.commandPreview.textContent = preview.display;
    elements.copyCommand.disabled = false;
  } catch (error) {
    if (state.previewRequest !== request) {
      return;
    }
    state.preview = null;
    elements.copyCommand.disabled = true;
    elements.commandPreview.textContent = "The command needs attention.";
    if (error.data?.issues) {
      showFormIssues(error.data.issues);
    } else {
      showFormIssues([{message: error.message, field: null}]);
    }
  } finally {
    if (state.previewRequest === request) {
      state.previewRequest = null;
      elements.previewButton.disabled = false;
    }
  }
}

elements.previewButton.addEventListener("click", requestPreview);
elements.form.addEventListener("input", () => {
  invalidatePreview();
  elements.commandPreview.textContent = "The form changed. Preview it again.";
});
elements.form.addEventListener("submit", (event) => {
  event.preventDefault();
  startJob();
});

async function startJob() {
  if (!state.selectedCommand || elements.runButton.disabled || state.submission) {
    return;
  }
  const values = collectValues();
  if (!confirmSensitiveJob(state.selectedCommand.name, values)) {
    return;
  }
  clearFormErrors();
  const submission = {
    command: state.selectedCommand.name,
    formRevision: state.formRevision,
    cancelRequested: false,
  };
  state.submission = submission;
  elements.cancelSubmission.hidden = false;
  elements.cancelSubmission.disabled = false;
  elements.cancelSubmission.textContent = "Cancel submission";
  elements.runButton.disabled = true;
  elements.runButton.textContent = "Starting...";
  try {
    const job = await api("/api/jobs", {
      method: "POST",
      body: JSON.stringify({
        command: submission.command,
        values,
      }),
    });
    invalidateJobList();
    storeJobSnapshot(job);
    renderJobs();
    if (submission.cancelRequested) {
      await cancelJob(job.id, elements.cancelSubmission);
    } else {
      showToast("Local job started.");
    }
    scheduleJobPoll();
  } catch (error) {
    const issues = error.data?.issues || [{message: error.message, field: null}];
    const currentForm = state.selectedCommand?.name === submission.command &&
      state.formRevision === submission.formRevision;
    const fieldIssues = currentForm ? issues.filter((issue) => issue.field) : [];
    const otherIssues = currentForm ? issues.filter((issue) => !issue.field) : issues;
    if (fieldIssues.length) {
      showFormIssues(fieldIssues);
    }
    if (otherIssues.length) {
      const message = otherIssues.map((issue) => issue.message).join(" ");
      showToast(`Could not start ${submission.command}: ${message}`);
    }
  } finally {
    state.submission = null;
    elements.cancelSubmission.hidden = true;
    elements.runButton.disabled = state.selectedCommand?.name === "ui";
    elements.runButton.textContent = "Run locally";
  }
}

elements.cancelSubmission.addEventListener("click", () => {
  if (!state.submission) {
    return;
  }
  state.submission.cancelRequested = true;
  elements.cancelSubmission.disabled = true;
  elements.cancelSubmission.textContent = "Cancelling...";
});

function confirmSensitiveJob(command, values) {
  if (command === "setup" && values.install) {
    return window.confirm(
      "This will run a system package manager on this computer. Continue?",
    );
  }
  if (values.overwrite) {
    return window.confirm(
      "Overwrite is enabled. Existing output at the selected path may be replaced. Continue?",
    );
  }
  return true;
}

function renderJobs() {
  elements.jobList.replaceChildren();
  const jobs = [...state.jobs.values()].sort(
    (first, second) => second.createdAt - first.createdAt,
  );
  if (!jobs.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "No job records yet.";
    elements.jobList.append(empty);
    elements.clearJobs.disabled = true;
    return;
  }
  elements.clearJobs.disabled = state.clearingJobs || !jobs.some((job) =>
    ["succeeded", "failed", "cancelled", "interrupted"].includes(job.status),
  );
  for (const job of jobs) {
    const card = document.createElement("article");
    card.className = "job-card";
    card.dataset.status = job.status;
    const header = document.createElement("header");
    const status = document.createElement("span");
    status.className = "job-status";
    status.textContent = job.status;
    const command = document.createElement("code");
    command.textContent = job.display;
    header.append(status, command);
    card.append(header);
    const timing = document.createElement("p");
    timing.className = "job-timing";
    timing.textContent = jobTiming(job);
    card.append(timing);
    if (job.output) {
      const output = document.createElement("pre");
      output.className = "job-output";
      output.textContent = job.output;
      output.tabIndex = 0;
      card.append(output);
    }
    const actions = document.createElement("div");
    actions.className = "job-actions";
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "quiet-button";
    copy.textContent = "Copy command";
    copy.addEventListener("click", () => {
      void copyText(job.display, "Job command copied.");
    });
    actions.append(copy);
    if (job.output) {
      const copyOutput = document.createElement("button");
      copyOutput.type = "button";
      copyOutput.className = "quiet-button";
      copyOutput.textContent = "Copy output";
      copyOutput.addEventListener("click", () => {
        void copyText(job.output, "Job output copied.");
      });
      actions.append(copyOutput);
    }
    if (["queued", "running"].includes(job.status)) {
      const cancel = document.createElement("button");
      cancel.type = "button";
      cancel.className = "quiet-button";
      cancel.textContent = "Cancel job";
      cancel.addEventListener("click", () => cancelJob(job.id, cancel));
      actions.append(cancel);
    }
    card.append(actions);
    elements.jobList.append(card);
  }
}

async function cancelJob(jobId, button) {
  button.disabled = true;
  button.textContent = "Cancelling...";
  try {
    const job = await api(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: "POST",
    });
    invalidateJobList();
    storeJobSnapshot(job);
    renderJobs();
    scheduleJobPoll();
  } catch (error) {
    showToast(error.message);
    button.disabled = false;
    button.textContent = "Cancel job";
  }
}

elements.clearJobs.addEventListener("click", async () => {
  if (state.clearingJobs) {
    return;
  }
  const finishedIds = new Set(
    [...state.jobs.values()]
      .filter((job) => isFinishedJob(job))
      .map((job) => job.id),
  );
  state.clearingJobs = true;
  elements.clearJobs.disabled = true;
  invalidateJobList();
  scheduleJobPoll();
  try {
    const result = await api("/api/jobs/clear", {method: "POST"});
    invalidateJobList();
    for (const jobId of finishedIds) {
      const job = state.jobs.get(jobId);
      if (job && isFinishedJob(job)) {
        state.jobs.delete(jobId);
      }
    }
    showToast(`${result.cleared} finished job records cleared.`);
    void loadJobs();
  } catch (error) {
    showToast(error.message);
  } finally {
    state.clearingJobs = false;
    renderJobs();
    scheduleJobPoll();
  }
});

function isFinishedJob(job) {
  return ["succeeded", "failed", "cancelled", "interrupted"].includes(job.status);
}

function invalidateJobList() {
  state.jobsRequest = null;
  window.clearTimeout(state.pollTimer);
}

function storeJobSnapshot(job) {
  const previous = state.jobs.get(job.id);
  if (previous && isFinishedJob(previous) && !isFinishedJob(job)) {
    return;
  }
  state.jobs.set(job.id, job);
}

function jobTiming(job) {
  if (job.status === "interrupted") {
    return "Interrupted before this UI started; not restarted.";
  }
  const started = job.startedAt || job.createdAt;
  const ended = job.finishedAt || Date.now() / 1000;
  const seconds = Math.max(0, ended - started);
  const duration = seconds < 60
    ? `${seconds.toFixed(1)} seconds`
    : `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`;
  return job.finishedAt ? `Finished in ${duration}` : `Elapsed ${duration}`;
}

function scheduleJobPoll() {
  window.clearTimeout(state.pollTimer);
  const active = [...state.jobs.values()].some((job) =>
    ["queued", "running"].includes(job.status),
  );
  if (active) {
    state.pollTimer = window.setTimeout(loadJobs, 750);
  }
}

async function loadJobs() {
  const request = {};
  state.jobsRequest = request;
  window.clearTimeout(state.pollTimer);
  const knownIds = new Set(state.jobs.keys());
  try {
    const data = await api("/api/jobs");
    if (state.jobsRequest !== request) {
      return;
    }
    if (data.historyWarning && state.historyWarning !== data.historyWarning) {
      state.historyWarning = data.historyWarning;
      showToast(data.historyWarning);
    }
    for (const job of data.jobs) {
      knownIds.delete(job.id);
      const previous = state.jobs.get(job.id);
      storeJobSnapshot(job);
      if (
        previous &&
        previous.status !== job.status &&
        ["succeeded", "failed", "cancelled"].includes(job.status)
      ) {
        showToast(`Job ${job.status}.`);
      }
    }
    for (const jobId of knownIds) {
      state.jobs.delete(jobId);
    }
    renderJobs();
  } catch (error) {
    if (state.jobsRequest === request) {
      showToast(error.message);
    }
  } finally {
    if (state.jobsRequest === request) {
      state.jobsRequest = null;
      scheduleJobPoll();
    }
  }
}

function showToast(message) {
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.textContent = message;
  elements.toastRegion.append(toast);
  window.setTimeout(() => toast.remove(), 3500);
}

async function copyText(text, successMessage) {
  try {
    await navigator.clipboard.writeText(text);
    showToast(successMessage);
  } catch {
    showToast("The browser could not copy the command.");
  }
}

elements.copyCommand.addEventListener("click", () => {
  if (!state.preview) {
    return;
  }
  void copyText(state.preview.display, "Command copied to the clipboard.");
});

elements.copyExample.addEventListener("click", () => {
  if (!state.selectedExample) {
    return;
  }
  void copyText(state.selectedExample, "Example command copied.");
});

function applyTheme(theme) {
  if (theme === "system") {
    document.documentElement.removeAttribute("data-theme");
  } else {
    document.documentElement.dataset.theme = theme;
  }
}

elements.themeSelect.disabled = true;
applyTheme(elements.themeSelect.value);
elements.themeSelect.addEventListener("change", () => {
  const theme = elements.themeSelect.value;
  if (state.preferencesEnabled) {
    savePreferences();
  } else {
    saveBrowserPreference("flowmpeg-theme", theme);
  }
  applyTheme(theme);
});

document.addEventListener("keydown", (event) => {
  if (event.defaultPrevented || document.querySelector("dialog[open]")) {
    return;
  }
  const editing = ["INPUT", "TEXTAREA", "SELECT"].includes(
    document.activeElement?.tagName,
  );
  if (event.key === "/" && !editing) {
    event.preventDefault();
    elements.search.focus();
    return;
  }
  if (event.key === "Escape" && document.activeElement === elements.search) {
    elements.search.value = "";
    state.query = "";
    renderNavigation();
    return;
  }
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
    event.preventDefault();
    if (!elements.runButton.disabled) {
      elements.form.requestSubmit();
    } else {
      requestPreview();
    }
  }
});

elements.commandList.addEventListener("keydown", (event) => {
  if (!['ArrowDown', 'ArrowUp'].includes(event.key)) {
    return;
  }
  const buttons = [...elements.commandList.querySelectorAll(".command-card")];
  const current = buttons.indexOf(document.activeElement);
  if (current < 0) {
    return;
  }
  event.preventDefault();
  const direction = event.key === "ArrowDown" ? 1 : -1;
  const next = (current + direction + buttons.length) % buttons.length;
  buttons[next].focus();
});

function factElement(text) {
  const fact = document.createElement("span");
  fact.className = "fact";
  fact.textContent = text;
  return fact;
}

function renderNavigation() {
  elements.categoryList.replaceChildren();
  elements.commandList.replaceChildren();
  elements.categoryList.append(
    categoryButton("all", "All", state.schema.commands.length),
  );
  for (const category of state.schema.categories) {
    const count = state.schema.commands.filter(
      (command) => command.category === category,
    ).length;
    const label = category[0].toUpperCase() + category.slice(1);
    elements.categoryList.append(categoryButton(category, label, count));
  }

  const commands = visibleCommands();
  if (!commands.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "No commands match this search.";
    elements.commandList.append(empty);
    return;
  }
  for (const command of commands) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "command-card";
    button.classList.toggle(
      "selected",
      state.selectedCommand?.name === command.name,
    );
    button.setAttribute(
      "aria-pressed",
      String(state.selectedCommand?.name === command.name),
    );
    const name = document.createElement("strong");
    name.textContent = command.name;
    const summary = document.createElement("small");
    summary.textContent = command.summary;
    button.append(name, summary);
    button.addEventListener("click", () => selectCommand(command));
    elements.commandList.append(button);
  }
}

elements.search.addEventListener("input", (event) => {
  state.query = event.target.value;
  renderNavigation();
});

document.querySelectorAll("[data-command]").forEach((button) => {
  button.addEventListener("click", () => {
    const command = state.schema?.commands.find(
      (item) => item.name === button.dataset.command,
    );
    if (!command) {
      showToast("This command is not available in the installed version.");
      return;
    }
    selectCommand(command);
  });
});

function toolStatusText(tool) {
  if (tool.ready) {
    return `${tool.name}: ready`;
  }
  return `${tool.name}: ${tool.state.replace("-", " ")}`;
}

function updateToolPill(element, tool) {
  element.textContent = toolStatusText(tool);
  element.classList.toggle("ready", Boolean(tool.ready));
  element.classList.toggle("attention", !tool.ready);
  element.title = [tool.version, tool.path, tool.reason]
    .filter(Boolean)
    .join("\n");
}

function renderReadiness(readiness) {
  state.readiness = readiness;
  elements.readinessCard.classList.toggle("ready", readiness.ready);
  elements.readinessCard.classList.toggle("attention", !readiness.ready);
  updateToolPill(elements.ffmpegStatus, readiness.ffmpeg);
  updateToolPill(elements.ffprobeStatus, readiness.ffprobe);
  if (readiness.ready) {
    elements.readinessTitle.textContent = "Ready for local media work";
    elements.readinessMessage.textContent =
      "Flowmpeg found FFmpeg and FFprobe. Commands can run from this browser.";
    return;
  }
  const missing = [readiness.ffmpeg, readiness.ffprobe]
    .filter((tool) => tool.state === "missing")
    .map((tool) => tool.name)
    .join(" and ");
  if (missing) {
    elements.readinessTitle.textContent = "Setup needed";
    elements.readinessMessage.textContent =
      `${missing} not found. Open setup options or run flowmpeg setup.`;
    return;
  }
  elements.readinessTitle.textContent = "Tool check needs attention";
  elements.readinessMessage.textContent =
    "Flowmpeg found the tools, but one version check did not finish cleanly.";
}

async function boot() {
  try {
    const [health, schema, readiness, preferences] = await Promise.all([
      api("/api/health"),
      api("/api/schema"),
      api("/api/readiness"),
      api("/api/preferences"),
    ]);
    state.schema = schema;
    state.preferencesEnabled = preferences.enabled;
    if (preferences.enabled) {
      state.favorites = new Set(preferences.values.favorites);
      state.presets = preferences.values.presets.filter(isPreset);
      elements.themeSelect.value = preferences.values.theme;
      applyTheme(preferences.values.theme);
      elements.preferencesStatus.textContent = "Local preferences file enabled.";
    } else {
      state.browserPreferenceWarning = preferences.warning;
      loadFavorites();
      loadPresets();
      try {
        const savedTheme = localStorage.getItem("flowmpeg-theme");
        if (["system", "light", "dark"].includes(savedTheme)) {
          elements.themeSelect.value = savedTheme;
        }
      } catch {
        // The current theme still works when browser storage is unavailable.
      }
      applyTheme(elements.themeSelect.value);
      elements.preferencesStatus.textContent = preferences.warning || "Browser storage only, local preferences file is disabled.";
    }
    elements.themeSelect.disabled = false;
    elements.connection.textContent = `Ready, version ${health.version}`;
    elements.connection.classList.add("ready");
    elements.stats[0].textContent = String(schema.commands.length);
    elements.stats[1].textContent = String(schema.categories.length);
    elements.stats[2].textContent = readiness.ready ? "Ready" : "Setup";
    renderReadiness(readiness);
    renderNavigation();
    const selectedName = new URLSearchParams(location.hash.slice(1)).get(
      "command",
    );
    const selected = schema.commands.find(
      (command) =>
        command.name === selectedName || command.aliases.includes(selectedName),
    );
    if (selected) {
      selectCommand(selected);
    }
    await loadJobs();
  } catch (error) {
    elements.connection.textContent = "Connection failed";
    elements.connection.title = error.message;
  }
}

boot();
