const state = {
  section: "director",
  activeMode: "director",
  model: "",
  latestStory: "",
  latestMeta: null,
  dataLink: false,
  director: { story: "", conversation: [] },
  mini: { story: "", conversation: [] },
  settings: {
    temperature: 0.72,
    length: "medium",
    textSize: "m",
    reduceMotion: false,
    strict: false
  }
};

const els = {
  navButtons: document.querySelectorAll(".nav-button"),
  screens: {
    director: document.getElementById("directorScreen"),
    mini: document.getElementById("miniScreen"),
    storytelling: document.getElementById("storytellingScreen"),
    settings: document.getElementById("settingsScreen")
  },
  forms: document.querySelectorAll(".director-form"),
  directorPrompt: document.getElementById("directorPrompt"),
  directorUpdate: document.getElementById("directorUpdate"),
  miniPrompt: document.getElementById("miniPrompt"),
  miniUpdate: document.getElementById("miniUpdate"),
  directorOutput: document.getElementById("directorOutput"),
  miniOutput: document.getElementById("miniOutput"),
  directorStatus: document.getElementById("directorStatus"),
  miniStatus: document.getElementById("miniStatus"),
  readerOutput: document.getElementById("readerOutput"),
  storyPicker: document.getElementById("storyPicker"),
  modelSelect: document.getElementById("modelSelect"),
  modelStatus: document.getElementById("modelStatus"),
  modelHint: document.getElementById("modelHint"),
  refreshModels: document.getElementById("refreshModels"),
  temperature: document.getElementById("temperature"),
  temperatureValue: document.getElementById("temperatureValue"),
  storyLength: document.getElementById("storyLength"),
  reduceMotion: document.getElementById("reduceMotion"),
  strictMode: document.getElementById("strictMode"),
  dataLinkButton: document.getElementById("dataLinkButton"),
  dataLinkStatus: document.getElementById("dataLinkStatus"),
  libraryList: document.getElementById("libraryList"),
  clearLibrary: document.getElementById("clearLibrary"),
  textSizeButtons: document.querySelectorAll("[data-text-size]"),
  chipButtons: document.querySelectorAll("[data-chip]"),
  updateButtons: document.querySelectorAll("[data-update]")
};

init();

function init() {
  els.navButtons.forEach((button) => {
    button.addEventListener("click", () => showSection(button.dataset.section));
  });

  els.forms.forEach((form) => {
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      generateStory(form.dataset.mode, false);
    });
  });

  els.updateButtons.forEach((button) => {
    button.addEventListener("click", () => generateStory(button.dataset.update, true));
  });

  els.chipButtons.forEach((button) => {
    button.addEventListener("click", () => {
      const mode = closestMode(button);
      promptEl(mode).value = button.dataset.chip;
      promptEl(mode).focus();
    });
  });

  els.refreshModels.addEventListener("click", loadModels);
  els.modelSelect.addEventListener("change", () => {
    state.model = els.modelSelect.value;
  });
  els.temperature.addEventListener("input", () => {
    state.settings.temperature = Number(els.temperature.value);
    els.temperatureValue.textContent = state.settings.temperature.toFixed(2);
  });
  els.storyLength.addEventListener("change", () => {
    state.settings.length = els.storyLength.value;
  });
  els.reduceMotion.addEventListener("change", () => {
    state.settings.reduceMotion = els.reduceMotion.checked;
    document.body.classList.toggle("reduce-motion", state.settings.reduceMotion);
  });
  els.strictMode.addEventListener("change", () => {
    state.settings.strict = els.strictMode.checked;
  });
  els.textSizeButtons.forEach((button) => {
    button.addEventListener("click", () => setTextSize(button.dataset.textSize));
  });
  els.dataLinkButton.addEventListener("click", toggleDataLink);
  els.storyPicker.addEventListener("change", readSelectedStory);
  els.clearLibrary.addEventListener("click", clearLibrary);

  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    els.reduceMotion.checked = true;
    els.reduceMotion.dispatchEvent(new Event("change"));
  }

  loadModels();
  loadDataLink();
  loadLibrary();
}

function showSection(section) {
  state.section = section;
  if (section === "director" || section === "mini") {
    state.activeMode = section;
    document.body.dataset.mode = section;
  }

  els.navButtons.forEach((button) => {
    button.classList.toggle("active", button.dataset.section === section);
  });
  Object.entries(els.screens).forEach(([name, screen]) => {
    screen.classList.toggle("active", name === section);
  });
}

async function loadModels() {
  setModelStatus("Checking Ollama", false);
  els.modelHint.textContent = "Detecting Ollama models...";

  try {
    const data = await getJson("/api/models");
    renderModelOptions(data.groups, data.recommended);
    state.model = data.recommended;
    els.modelSelect.value = data.recommended;
    setModelStatus(data.cloud ? "Cloud ready" : "Ollama online", false);
    els.modelHint.textContent = data.warning || `Recommended for storytelling: ${data.recommended}`;
  } catch (error) {
    setModelStatus("Ollama offline", true);
    els.modelSelect.innerHTML = "";
    els.modelHint.textContent = "Set OLLAMA_HOST and OLLAMA_API_KEY for cloud, or start local Ollama and pull a model such as llama3.1, qwen2.5, mistral, or gemma2.";
  }
}

function renderModelOptions(groups, recommended) {
  els.modelSelect.innerHTML = "";
  Object.entries(groups).forEach(([group, models]) => {
    const optgroup = document.createElement("optgroup");
    optgroup.label = group;
    models.forEach((model) => {
      const option = document.createElement("option");
      option.value = model;
      option.textContent = model === recommended ? `★ ${model}` : model;
      optgroup.appendChild(option);
    });
    els.modelSelect.appendChild(optgroup);
  });
}

async function loadDataLink() {
  const data = await getJson("/api/data-link");
  state.dataLink = data.active;
  renderDataLink();
}

async function toggleDataLink() {
  const data = await postJson("/api/data-link", { active: !state.dataLink });
  state.dataLink = data.active;
  renderDataLink();
  await loadLibrary();
}

function renderDataLink() {
  els.dataLinkButton.textContent = state.dataLink ? "Deactivate data link" : "Activate data link";
  els.dataLinkStatus.textContent = state.dataLink
    ? "Data link is on. New stories will save to data/stories.json."
    : "Data link is off.";
}

async function loadLibrary() {
  const data = await getJson("/api/library");
  renderLibrary(data.stories);
  renderStoryPicker(data.stories);
}

function renderLibrary(stories) {
  els.libraryList.innerHTML = "";
  if (!stories.length) {
    els.libraryList.innerHTML = `<p class="empty-copy">No saved stories yet.</p>`;
    return;
  }

  stories.forEach((story) => {
    const row = document.createElement("div");
    row.className = "library-item";

    const info = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = story.title;
    const meta = document.createElement("span");
    meta.textContent = `${story.director} · ${formatDate(story.createdAt)}`;
    info.append(title, meta);

    const actions = document.createElement("div");
    actions.className = "library-actions";
    const read = document.createElement("button");
    read.type = "button";
    read.textContent = "Read";
    read.addEventListener("click", () => readStory(story.id));
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Delete";
    remove.addEventListener("click", () => deleteStory(story.id));
    actions.append(read, remove);

    row.append(info, actions);
    els.libraryList.appendChild(row);
  });
}

function renderStoryPicker(stories) {
  const selected = els.storyPicker.value;
  els.storyPicker.innerHTML = `<option value="">Latest story</option>`;
  stories.forEach((story) => {
    const option = document.createElement("option");
    option.value = story.id;
    option.textContent = `${story.title} (${story.director})`;
    els.storyPicker.appendChild(option);
  });
  els.storyPicker.value = selected;
}

async function readSelectedStory() {
  if (!els.storyPicker.value) {
    renderReader(state.latestStory || "Generate a story, or choose one from your saved library.");
    return;
  }
  await readStory(els.storyPicker.value);
}

async function readStory(id) {
  const data = await getJson(`/api/library/${id}`);
  state.latestStory = data.story.story;
  state.latestMeta = data.story;
  renderReader(data.story.story);
  showSection("storytelling");
}

async function deleteStory(id) {
  await fetch(`/api/library/${id}`, { method: "DELETE" });
  await loadLibrary();
}

async function clearLibrary() {
  await postJson("/api/library/clear", {});
  await loadLibrary();
}

async function generateStory(mode, isUpdate) {
  const prompt = promptEl(mode).value.trim();
  const update = updateEl(mode).value.trim();
  const previousStory = state[mode].story;

  if (!prompt) {
    setModeStatus(mode, "Add a prompt", true);
    return;
  }

  if (isUpdate && !previousStory) {
    setModeStatus(mode, "Create first", true);
    return;
  }

  const output = outputEl(mode);
  state[mode].story = "";
  output.textContent = "";
  output.classList.add("streaming");
  setModeStatus(mode, isUpdate ? "Rewriting" : "Streaming");
  renderReader("");
  showSection(mode);

  const body = {
    mode,
    prompt,
    update: isUpdate ? update : "",
    previousStory,
    model: state.model,
    temperature: state.settings.temperature,
    length: state.settings.length,
    strict: state.settings.strict,
    conversation: state[mode].conversation
  };

  try {
    await streamStory(body, {
      onChunk(text) {
        state[mode].story += text;
        output.textContent += text;
        renderReader(output.textContent);
      },
      onRedirect(text) {
        state[mode].story = text;
        output.textContent = text;
        renderReader(text);
      },
      async onDone(data) {
        const story = data.story || output.textContent;
        state[mode].story = story;
        state.latestStory = story;
        state.latestMeta = data.saved || { director: mode === "mini" ? "Mini Director" : "AI Director" };
        state[mode].conversation.push({ role: "user", content: isUpdate ? update : prompt });
        state[mode].conversation.push({ role: "assistant", content: story });
        output.textContent = story;
        renderReader(story);
        output.classList.remove("streaming");
        setModeStatus(mode, data.blocked ? "Redirected" : "Story ready", data.blocked);
        if (data.saved) {
          await loadLibrary();
        }
      },
      onError(message) {
        output.classList.remove("streaming");
        output.textContent = message;
        renderReader(message);
        setModeStatus(mode, "Blocked", true);
      }
    });
  } catch (error) {
    output.classList.remove("streaming");
    output.textContent = error.message;
    renderReader(error.message);
    setModeStatus(mode, "Error", true);
  }
}

async function streamStory(body, handlers) {
  const response = await fetch("/api/story/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  });

  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error || "The story could not be generated.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const events = buffer.split("\n\n");
    buffer = events.pop();
    events.forEach((eventText) => handleSseEvent(eventText, handlers));
  }

  if (buffer.trim()) {
    handleSseEvent(buffer, handlers);
  }
}

function handleSseEvent(eventText, handlers) {
  const lines = eventText.split("\n");
  const event = lines.find((line) => line.startsWith("event:"))?.slice(6).trim();
  const dataLine = lines.find((line) => line.startsWith("data:"));
  if (!event || !dataLine) return;
  const data = JSON.parse(dataLine.slice(5));

  if (event === "chunk") handlers.onChunk(data.text || "");
  if (event === "redirect") handlers.onRedirect(data.text || "");
  if (event === "done") handlers.onDone(data);
  if (event === "error") handlers.onError(data.error || "The model stopped responding.");
}

function renderReader(text) {
  els.readerOutput.textContent = text || "Generate a story, or choose one from your saved library.";
}

function promptEl(mode) {
  return mode === "mini" ? els.miniPrompt : els.directorPrompt;
}

function updateEl(mode) {
  return mode === "mini" ? els.miniUpdate : els.directorUpdate;
}

function outputEl(mode) {
  return mode === "mini" ? els.miniOutput : els.directorOutput;
}

function setModeStatus(mode, text, warning = false) {
  const status = mode === "mini" ? els.miniStatus : els.directorStatus;
  status.textContent = text;
  status.classList.toggle("warning", warning);
}

function setModelStatus(text, warning) {
  els.modelStatus.textContent = text;
  els.modelStatus.classList.toggle("warning", warning);
}

function setTextSize(size) {
  state.settings.textSize = size;
  document.body.dataset.textSize = size;
  els.textSizeButtons.forEach((button) => {
    button.classList.toggle("active", button.dataset.textSize === size);
  });
}

function closestMode(button) {
  return button.closest(".director-form").dataset.mode;
}

async function getJson(url) {
  const response = await fetch(url);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || "Request failed.");
  }
  return data;
}

async function postJson(url, body) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || "Request failed.");
  }
  return data;
}

function formatDate(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "Unknown date";
  }
  return date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}
