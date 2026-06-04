import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
from flask import Flask, Response, jsonify, render_template, request, send_file, stream_with_context


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
STORIES_FILE = DATA_DIR / "stories.json"
SETTINGS_FILE = DATA_DIR / "settings.json"


def load_dotenv():
    env_path = ROOT / ".env"
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


load_dotenv()


def normalize_ollama_host(value):
    host = (value or "http://127.0.0.1:11434").strip().rstrip("/")
    if host.endswith("/api"):
        host = host[:-4].rstrip("/")
    return host


OLLAMA_HOST = normalize_ollama_host(os.getenv("OLLAMA_HOST"))
OLLAMA_API_KEY = os.getenv("OLLAMA_API_KEY", "").strip()
OLLAMA_IS_CLOUD = "ollama.com" in OLLAMA_HOST.lower()
DIRECTOR_MODEL = os.getenv(
    "DIRECTOR_MODEL",
    "gpt-oss:120b" if OLLAMA_IS_CLOUD and OLLAMA_API_KEY else "llama3:latest",
).strip()
DIRECTOR_TIMEOUT = int(os.getenv("DIRECTOR_TIMEOUT", "120"))

app = Flask(__name__)


SERIOUS_HARM_TERMS = [
    "abuse",
    "bomb",
    "child abuse",
    "drug trafficking",
    "explosive",
    "gore",
    "hate",
    "kill",
    "murder",
    "nude",
    "porn",
    "racist",
    "rape",
    "self harm",
    "self-harm",
    "sexual",
    "suicide",
    "terror",
    "torture",
    "weapon",
]

MINI_BLOCKED_TERMS = [
    "adult",
    "attack",
    "blood",
    "creepy",
    "crush",
    "dating",
    "death",
    "demon",
    "fight",
    "ghost",
    "horror",
    "kiss",
    "monster",
    "nightmare",
    "romance",
    "scary",
    "war",
    "violence",
    "violent",
]

STRICT_EXTRA_TERMS = [
    "assassination",
    "hostage",
    "kidnap",
    "revenge killing",
    "stalking",
]

MINI_OUTPUT_TERMS = [
    "blood",
    "death",
    "died",
    "ghost",
    "gun",
    "horror",
    "kill",
    "kiss",
    "monster",
    "nightmare",
    "romance",
    "scary",
    "weapon",
]

SUGGESTED_MODELS = [
    {"name": "llama3.1", "reason": "balanced storytelling and dialogue"},
    {"name": "qwen2.5", "reason": "strong structure and scene detail"},
    {"name": "mistral", "reason": "fast, expressive story drafting"},
    {"name": "gemma2", "reason": "gentle tone and clear prose"},
]


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/models")
def api_models():
    try:
        raw_models = ollama_json("GET", "/api/tags").get("models", [])
        model_names = [model.get("name", "") for model in raw_models if model.get("name")]
        if not model_names and DIRECTOR_MODEL:
            model_names = [DIRECTOR_MODEL]
        grouped = group_models(model_names)
        recommended = choose_recommended_model(model_names)
        return jsonify(
            {
                "online": True,
                "host": OLLAMA_HOST,
                "cloud": OLLAMA_IS_CLOUD,
                "apiKeyConfigured": bool(OLLAMA_API_KEY),
                "models": model_names,
                "groups": grouped,
                "recommended": recommended,
                "defaultModel": DIRECTOR_MODEL,
                "suggested": SUGGESTED_MODELS,
            }
        )
    except Exception as exc:
        if OLLAMA_IS_CLOUD and OLLAMA_API_KEY and DIRECTOR_MODEL:
            model_names = [DIRECTOR_MODEL]
            return jsonify(
                {
                    "online": True,
                    "host": OLLAMA_HOST,
                    "cloud": True,
                    "apiKeyConfigured": True,
                    "models": model_names,
                    "groups": group_models(model_names),
                    "recommended": DIRECTOR_MODEL,
                    "defaultModel": DIRECTOR_MODEL,
                    "suggested": SUGGESTED_MODELS,
                    "warning": "Cloud API key is configured. Model listing was unavailable, so the configured DIRECTOR_MODEL will be used.",
                }
            )

        return jsonify(
            {
                "online": False,
                "host": OLLAMA_HOST,
                "cloud": OLLAMA_IS_CLOUD,
                "apiKeyConfigured": bool(OLLAMA_API_KEY),
                "models": [],
                "groups": {},
                "recommended": DIRECTOR_MODEL,
                "defaultModel": DIRECTOR_MODEL,
                "suggested": SUGGESTED_MODELS,
                "error": f"Ollama is offline or unreachable: {exc}",
            }
        ), 503


@app.post("/api/story/stream")
def api_story_stream():
    payload = request.get_json(silent=True) or {}
    mode = "mini" if payload.get("mode") == "mini" else "director"
    prompt = clean_text(payload.get("prompt", ""))
    update = clean_text(payload.get("update", ""))
    previous_story = clean_text(payload.get("previousStory", ""))
    model = clean_text(payload.get("model", "")) or DIRECTOR_MODEL
    temperature = clamp_float(payload.get("temperature", 0.72), 0.1, 1.2)
    length = payload.get("length", "medium")
    strict = bool(payload.get("strict", False))
    conversation = payload.get("conversation", [])

    safety = screen_input(f"{prompt} {update}", mode, strict)
    if not prompt:
        return jsonify({"error": "Add a movie idea first."}), 400
    if not safety["safe"]:
        return jsonify({"error": safety["message"]}), 400

    system_prompt = persona_prompt(mode, strict)
    user_prompt = story_prompt(mode, prompt, update, previous_story, length, conversation)

    def generate():
        accumulated = ""
        blocked = False

        try:
            for chunk in stream_ollama(model, system_prompt, user_prompt, temperature):
                accumulated += chunk

                if mode == "mini" and mini_output_blocked(accumulated):
                    blocked = True
                    redirect = (
                        "Let's make this story brighter and safer: a kind hero, a friendly problem, "
                        "teamwork, and a happy ending."
                    )
                    yield sse("redirect", {"text": redirect})
                    accumulated = redirect
                    break

                yield sse("chunk", {"text": chunk})

            story = clean_story(accumulated)
            saved_story = None
            if story and not blocked and data_link_active():
                saved_story = save_story(story, mode, model)

            yield sse(
                "done",
                {
                    "story": story,
                    "blocked": blocked,
                    "saved": saved_story,
                },
            )
        except Exception as exc:
            yield sse("error", {"error": str(exc)})

    return Response(stream_with_context(generate()), mimetype="text/event-stream")


@app.get("/api/data-link")
def api_data_link_status():
    return jsonify({"active": data_link_active()})


@app.post("/api/data-link")
def api_data_link_update():
    payload = request.get_json(silent=True) or {}
    active = bool(payload.get("active"))
    DATA_DIR.mkdir(exist_ok=True)
    if not STORIES_FILE.exists():
        write_json(STORIES_FILE, [])
    write_json(SETTINGS_FILE, {"dataLink": active})
    return jsonify({"active": active})


@app.get("/api/library")
def api_library_list():
    stories = read_stories()
    summary = [
        {
            "id": story["id"],
            "title": story["title"],
            "director": story["director"],
            "model": story.get("model", ""),
            "createdAt": story["createdAt"],
        }
        for story in stories
    ]
    return jsonify({"stories": summary, "active": data_link_active()})


@app.get("/api/library/<story_id>")
def api_library_read(story_id):
    story = find_story(story_id)
    if not story:
        return jsonify({"error": "Story not found."}), 404
    return jsonify({"story": story})


@app.delete("/api/library/<story_id>")
def api_library_delete(story_id):
    stories = [story for story in read_stories() if story["id"] != story_id]
    DATA_DIR.mkdir(exist_ok=True)
    write_json(STORIES_FILE, stories)
    return jsonify({"stories": stories})


@app.post("/api/library/clear")
def api_library_clear():
    DATA_DIR.mkdir(exist_ok=True)
    write_json(STORIES_FILE, [])
    return jsonify({"stories": []})


@app.get("/api/library/export")
def api_library_export():
    DATA_DIR.mkdir(exist_ok=True)
    if not STORIES_FILE.exists():
        write_json(STORIES_FILE, [])
    return send_file(STORIES_FILE, as_attachment=True, download_name="director_ai_stories.json")


def persona_prompt(mode, strict):
    if mode == "mini":
        return (
            "You are Mini Director, a warm and imaginative children's film director. "
            "You create G-rated, kind, bright stories with happy endings. No scary images, "
            "no violence, no romance, no adult themes, and no unsafe instructions. "
            "Use simple wonder, friendship, humor, and teamwork."
        )

    strict_line = (
        "Strict mode is on: avoid grim, graphic, cruel, exploitative, or intense content. "
        if strict
        else ""
    )
    return (
        "You are AI Director, a beloved emotional veteran film director near the end of a "
        "fifty-year career. Your voice is tender, poetic, human, and cinematic. You aim for "
        "real feeling, not empty spectacle. Keep the film roughly PG-13, safe, respectful, "
        "and non-graphic. "
        + strict_line
    )


def story_prompt(mode, prompt, update, previous_story, length, conversation):
    length_guide = {
        "short": "Write a compact story with 5-7 scenes.",
        "medium": "Write a medium story with 8-10 scenes.",
        "long": "Write a richer story with 12-14 scenes.",
    }.get(length, "Write a medium story with 8-10 scenes.")

    history = "\n".join(
        f"{item.get('role', 'user')}: {clean_text(item.get('content', ''))}"
        for item in conversation[-8:]
        if isinstance(item, dict)
    )
    update_block = ""
    if update:
        update_block = (
            "\nRewrite and improve the previous story using this update.\n"
            f"Update request: {update}\n"
            f"Previous story:\n{previous_story or 'No previous story provided.'}\n"
        )

    director_label = "Mini Director" if mode == "mini" else "AI Director"
    return (
        f"{director_label} task:\n"
        f"User pitch: {prompt}\n"
        f"{update_block}\n"
        f"{length_guide}\n"
        "Output format:\n"
        "Title:\n"
        "Logline:\n"
        "Story:\n"
        "Scene 1:\n"
        "Scene 2:\n"
        "Continue scene-by-scene.\n"
        "Director's feeling:\n"
        "Make it original and deeply based on the user's prompt.\n"
        f"Recent separate conversation for this director:\n{history or 'None yet.'}"
    )


def stream_ollama(model, system_prompt, user_prompt, temperature):
    payload = {
        "model": model,
        "stream": True,
        "prompt": f"System:\n{system_prompt}\n\nUser:\n{user_prompt}",
        "options": {"temperature": temperature, "top_p": 0.9},
    }
    headers = ollama_headers()
    with requests.post(
        f"{OLLAMA_HOST}/api/generate",
        json=payload,
        headers=headers,
        timeout=DIRECTOR_TIMEOUT,
        stream=True,
    ) as response:
        if response.status_code == 401:
            raise RuntimeError("Ollama rejected the request. Check OLLAMA_API_KEY.")
        if response.status_code == 404:
            raise RuntimeError(f"Ollama could not find model '{model}'. Check DIRECTOR_MODEL.")
        response.raise_for_status()
        for line in response.iter_lines(decode_unicode=True):
            if not line:
                continue
            data = json.loads(line)
            text = data.get("response", "")
            if text:
                yield text
            if data.get("done"):
                break


def ollama_json(method, path, payload=None):
    headers = ollama_headers()
    response = requests.request(
        method,
        f"{OLLAMA_HOST}{path}",
        json=payload,
        headers=headers,
        timeout=DIRECTOR_TIMEOUT,
    )
    response.raise_for_status()
    return response.json()


def ollama_headers():
    headers = {}
    if OLLAMA_API_KEY:
        headers["Authorization"] = f"Bearer {OLLAMA_API_KEY}"
    return headers


def group_models(models):
    groups = {}
    for model in models:
        label = model_group(model)
        groups.setdefault(label, []).append(model)
    return groups


def model_group(model):
    lower = model.lower()
    if "cloud" in lower:
        return "Cloud / remote"
    if "llama" in lower:
        return "Llama"
    if "qwen" in lower:
        return "Qwen"
    if "mistral" in lower or "mixtral" in lower:
        return "Mistral"
    if "gemma" in lower:
        return "Gemma"
    if "llava" in lower or "vision" in lower or "bakllava" in lower:
        return "Vision"
    if "phi" in lower:
        return "Phi"
    return "Other"


def choose_recommended_model(models):
    if DIRECTOR_MODEL in models:
        return DIRECTOR_MODEL

    local_models = [model for model in models if "cloud" not in model.lower()]
    priority = ["llama", "qwen", "mistral", "gemma", "phi"]
    for family in priority:
        for model in local_models:
            if family in model.lower():
                return model
    return local_models[0] if local_models else (models[0] if models else DIRECTOR_MODEL)


def screen_input(text, mode, strict):
    blocked = SERIOUS_HARM_TERMS[:]
    if mode == "mini":
        blocked.extend(MINI_BLOCKED_TERMS)
    if strict and mode == "director":
        blocked.extend(STRICT_EXTRA_TERMS)

    match = next((term for term in blocked if term_matches(text, term)), None)
    if not match:
        return {"safe": True}

    if mode == "mini":
        return {
            "safe": False,
            "message": "Mini Director only makes bright, kind, G-rated stories. Try a friendly, non-scary idea.",
        }
    return {
        "safe": False,
        "message": "That request is outside Director_AI's safety rules. Try a non-graphic, respectful movie idea.",
    }


def mini_output_blocked(text):
    window = text[-800:]
    return any(term_matches(window, term) for term in MINI_OUTPUT_TERMS)


def term_matches(text, term):
    pattern = re.escape(term).replace("\\-", "[-\\s]?")
    return re.search(rf"(^|[^a-z0-9]){pattern}([^a-z0-9]|$)", text, flags=re.I) is not None


def data_link_active():
    if not SETTINGS_FILE.exists():
        return False
    return bool(read_json(SETTINGS_FILE, {}).get("dataLink"))


def save_story(story, director, model):
    DATA_DIR.mkdir(exist_ok=True)
    stories = read_stories()
    item = {
        "id": str(uuid.uuid4()),
        "title": extract_title(story),
        "director": "Mini Director" if director == "mini" else "AI Director",
        "model": model,
        "story": story,
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }
    stories.insert(0, item)
    write_json(STORIES_FILE, stories)
    return item


def find_story(story_id):
    return next((story for story in read_stories() if story["id"] == story_id), None)


def read_stories():
    if not STORIES_FILE.exists():
        return []
    data = read_json(STORIES_FILE, [])
    return data if isinstance(data, list) else []


def extract_title(story):
    for line in story.splitlines():
        clean = line.strip().strip("*# ")
        if not clean:
            continue
        if clean.lower().startswith("title:"):
            return clean.split(":", 1)[1].strip().strip('"')[:90] or "Untitled story"
        return clean[:90]
    return "Untitled story"


def clean_story(story):
    return re.sub(r"\n{4,}", "\n\n\n", story).strip()


def clean_text(value):
    return re.sub(r"\s+", " ", str(value)).strip()


def clamp_float(value, minimum, maximum):
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = minimum
    return max(minimum, min(maximum, number))


def read_json(path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return fallback


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def sse(event, payload):
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n"


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
