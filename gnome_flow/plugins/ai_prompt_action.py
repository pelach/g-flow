import json
import os
import subprocess
import urllib.request

MODE = "action"
CATEGORY = "text"
CATEGORY_TITLE = "Text & Data"
CATEGORY_ICON = "insert-text-symbolic"
TYPE = "ai_prompt"
LABEL = "Ask AI (ChatGPT / Gemini / Ollama)"
DESCRIPTION = "Send {context} with a prompt to an AI model and pass the response as {context}."

SCHEMA = [
    {
        "key": "provider",
        "type": "choice",
        "title": "AI Provider",
        "options": [
            ("openai", "OpenAI (ChatGPT)"),
            ("gemini", "Google Gemini"),
            ("ollama", "Local Ollama (http://localhost:11434)"),
        ],
        "default": "openai",
    },
    {
        "key": "model",
        "type": "entry",
        "title": "Model Name (e.g. gpt-4o-mini, gemini-2.5-flash, llama3.2)",
        "default": "gpt-4o-mini",
    },
    {
        "key": "api_key",
        "type": "entry",
        "title": "API Key (or leave empty to use env / keyring)",
        "default": "",
    },
    {
        "key": "prompt",
        "type": "entry",
        "title": "Instruction / Prompt (supports {context})",
        "default": "Summarize the following in 3 concise bullet points:\n\n{context}",
    },
]


def format_subtitle(params: dict) -> str:
    prov = params.get("provider", "openai")
    model = params.get("model", "").strip()
    prompt = params.get("prompt", "").strip().splitlines()[0][:45]
    return f"{prov} ({model}): {prompt}..." if prompt else f"{prov} ({model})"


def _resolve_api_key(provider: str, explicit_key: str) -> str:
    if explicit_key.strip():
        return explicit_key.strip()
    env_map = {"openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}
    env_name = env_map.get(provider, "")
    if env_name and os.environ.get(env_name):
        return os.environ[env_name].strip()
    # Opcionális kiolvasás GNOME Keyringből (secret-tool store --label="gnome-flow-openai" service gnome-flow provider openai)
    try:
        res = subprocess.run(
            ["secret-tool", "lookup", "service", "gnome-flow", "provider", provider],
            capture_output=True,
            text=True,
            timeout=2,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return ""


def run(params: dict, context: str = "") -> dict | bool:
    provider = params.get("provider", "openai")
    model = params.get("model", "").strip() or "gpt-4o-mini"
    prompt = params.get("prompt", "").strip()
    if not prompt:
        return False

    # Ha a user nem írt {context}-et a promptba, de van context, automatikusan hozzáfűzzük
    if context and context not in prompt:
        full_prompt = f"{prompt}\n\n{context}"
    else:
        full_prompt = prompt

    api_key = _resolve_api_key(provider, params.get("api_key", ""))

    try:
        if provider == "openai":
            if not api_key:
                print("[GNOME Flow] Ask AI: Missing OpenAI API key.")
                return {"abort": True}
            url = "https://api.openai.com/v1/chat/completions"
            payload = {
                "model": model,
                "messages": [{"role": "user", "content": full_prompt}],
            }
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            }
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                answer = data["choices"][0]["message"]["content"].strip()
                return {"context": answer}

        elif provider == "gemini":
            if not api_key:
                print("[GNOME Flow] Ask AI: Missing Gemini API key.")
                return {"abort": True}
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            payload = {"contents": [{"parts": [{"text": full_prompt}]}]}
            headers = {"Content-Type": "application/json"}
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                answer = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                return {"context": answer}

        elif provider == "ollama":
            url = "http://localhost:11434/api/generate"
            payload = {"model": model, "prompt": full_prompt, "stream": False}
            headers = {"Content-Type": "application/json"}
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                answer = data.get("response", "").strip()
                return {"context": answer}

    except Exception as e:
        print(f"[GNOME Flow] Ask AI ({provider}) error: {e}")
        return {"abort": True}

    return False