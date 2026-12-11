
import os
import subprocess
import json
import requests
import shutil
import re
import time
from typing import Optional, Dict, Any, List
from dotenv import load_dotenv

import ai_credentials
import ai_sandbox
import byo_ai
import hermes_providers
import network_policy
import node_image_cleanup
import package_limits
import rollout_safety
from security import redact_secrets, safe_join

load_dotenv()

# ==========================================
# CẤU HÌNH HỆ THỐNG CỐ ĐỊNH
# ==========================================
K8S_NAMESPACE = "default"
DOCKER_USER = "tobi1008"
DOCKER_PASSWORD = os.getenv("DOCKER_PASSWORD")
BASE_WORKSPACE = "/opt/vibe-hosting/workspaces"
LOGS_DIR = "/opt/vibe-hosting/logs"

# ==========================================
# CẤU HÌNH AI ENGINES: ANTIGRAVITY (AGY), CLAUDE CODE & HERMES
# ==========================================
# Antigravity CLI đã gỡ Gemini 3.8 Flash (12/2026): gọi --model gemini-3.8-flash-* trả lỗi "invalid model selection".
# Engine "agy" dùng Gemini 4 Neon, model phản hồi nhanh nhất trong danh sách của CLI.
AGY_MODELS = [
    "gemini-4-neon-low",
    "gemini-4-neon-medium",
    "gemini-4-neon-high",
]
FALLBACK_MODELS = AGY_MODELS
# Gemini 4 Hydrogen (qua Antigravity CLI): engine "hydrogen". Thử medium trước, rồi high, low; lỗi hết thì lùi về Gemini 4 Neon
HYDROGEN_MODELS = [
    "gemini-4-hydrogen-medium",
    "gemini-4-hydrogen-high",
    "gemini-4-hydrogen-low",
]

CLAUDE_MODELS = [
    "opus",
    "sonnet",
    "haiku",
]

HERMES_API_URL = os.getenv("HERMES_API_URL", "http://127.0.0.1:8645/v1/chat/completions")
HEADERS = {
    "Content-Type": "application/json",
    "Authorization": f"Bearer {os.getenv('INTERNAL_BEARER_TOKEN', '')}"
}
# Dự phòng khi không đọc được danh mục của gateway. Model miễn phí trên gateway thay đổi liên tục
# (các model :free cũ đã bị gỡ hoặc hết hạn miễn phí 12/2026), nên danh sách thật lấy từ /v1/models.
HERMES_MODELS = [
    "stepfun/step-3.7-flash:free",
]
HERMES_MODELS_URL = os.getenv("HERMES_MODELS_URL", HERMES_API_URL.rsplit("/chat/completions", 1)[0] + "/models")
HERMES_CATALOG_TTL = 600
_hermes_catalog: Dict[str, Any] = {"at": 0.0, "all": [], "free": []}


def _is_free_chat_model(m: Dict[str, Any]) -> bool:
    pricing = m.get("pricing") or {}
    free = str(m.get("id", "")).endswith(":free") or (
        str(pricing.get("prompt")) in ("0", "0.0") and str(pricing.get("completion")) in ("0", "0.0"))
    outputs = (m.get("architecture") or {}).get("output_modalities") or ["text"]
    endpoints = m.get("endpoints")
    chat = endpoints is None or any(e.endswith("/chat/completions") for e in endpoints)
    return free and "text" in outputs and chat


def _fetch_hermes_catalog() -> Optional[Dict[str, List[str]]]:
    """Đọc danh mục model của Hermes gateway; None khi không gọi được"""
    try:
        resp = requests.get(HERMES_MODELS_URL, headers=HEADERS, timeout=10)
        data = resp.json().get("data") if resp.status_code == 200 else None
    except Exception:
        return None
    if not isinstance(data, list):
        return None
    ids = [m["id"] for m in data if isinstance(m, dict) and m.get("id")]
    return {"all": ids, "free": [m["id"] for m in data if isinstance(m, dict) and m.get("id") and _is_free_chat_model(m)]}


def hermes_catalog(force: bool = False) -> Dict[str, List[str]]:
    """{"all": mọi model gateway có, "free": model miễn phí dùng được để chat}; lưu đệm 10 phút"""
    if force or time.time() - _hermes_catalog["at"] > HERMES_CATALOG_TTL or not _hermes_catalog["free"]:
        fresh = _fetch_hermes_catalog()
        if fresh and fresh["free"]:
            _hermes_catalog.update(fresh, at=time.time())
    if _hermes_catalog["free"]:
        return {"all": list(_hermes_catalog["all"]), "free": list(_hermes_catalog["free"])}
    return {"all": list(HERMES_MODELS), "free": list(HERMES_MODELS)}


def hermes_free_models() -> List[str]:
    return hermes_catalog()["free"]

# Engine được phép viết cấu hình Nixpacks/K3s. Hermes không viết cấu hình mà đóng vai
# AI Agent kiểm tra tổng thể ở bước cuối pipeline (xem hermes_verifier.py)
CONFIG_AI_ENGINES = ("agy", "hydrogen", "claude")


def normalize_config_engine(provider: Optional[str]) -> str:
    p = (provider or "agy").strip()
    if ai_credentials.is_byo(p):
        return p  # "byo:<id>": key AI riêng của user (kiểm tra chủ sở hữu khi dùng)
    p = p.lower()
    if p in ["claude", "claude-code", "anthropic"]:
        return "claude"
    if p in ["hydrogen", "gemini-4-hydrogen"]:
        return "hydrogen"
    return "agy"


def run_byo_prompt(prompt: str, engine: str, app_name: str, owner_user_id: Optional[str], timeout: int) -> str:
    owner = owner_user_id or ai_credentials.app_owner(app_name)
    try:
        cred = ai_credentials.resolve(engine, owner)
    except ai_credentials.CredentialError as e:
        raise Exception(str(e))
    write_log(app_name, f"🔑 [AI] Dùng key riêng của user: {ai_credentials.display_name(cred)}")
    try:
        return byo_ai.complete(cred, prompt, timeout=timeout)
    except byo_ai.ByoAIError as e:
        raise Exception(str(e))


def parse_ai_json(raw_output: str) -> dict:
    """Bóc khối JSON trong câu trả lời của model (có thể nằm trong ```json ... ```)"""
    clean_text = re.sub(r'\x1b\[[0-9;]*[a-zA-Z]', '', raw_output or "")
    md_match = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', clean_text, re.DOTALL)
    if md_match:
        clean_json = md_match.group(1).strip()
    else:
        start_idx, end_idx = clean_text.find('{'), clean_text.rfind('}')
        clean_json = clean_text[start_idx:end_idx + 1] if 0 <= start_idx < end_idx else clean_text.strip()
    clean_json = re.sub(r'\\(?![/"\\bfnrtu])', r'\\\\', clean_json)
    return json.loads(clean_json)


def get_agy_bin() -> str:
    """Tự động tìm kiếm đường dẫn tuyệt đối của binary agy trên máy chủ"""
    env_bin = os.getenv("AGY_BIN_PATH")
    if env_bin and os.path.exists(env_bin):
        return env_bin
    
    which_bin = shutil.which("agy")
    if which_bin:
        return which_bin

    candidate_paths = [
        "/usr/local/bin/agy",
        "/usr/bin/agy",
        "/root/.local/bin/agy",
        "/root/.gemini/bin/agy",
        "/root/.gemini/antigravity-cli/bin/agy",
        os.path.expanduser("~/.local/bin/agy"),
        os.path.expanduser("~/.gemini/bin/agy"),
        os.path.expanduser("~/.gemini/antigravity-cli/bin/agy"),
    ]
    for p in candidate_paths:
        if os.path.exists(p) and os.access(p, os.X_OK):
            return p
    return "agy"

def run_agy_prompt(prompt: str, app_name: str = "system", cwd: Optional[str] = None, timeout: int = 75, preferred_model: Optional[str] = None, models: Optional[List[str]] = None) -> str:
    """
    Thực thi prompt thông qua Antigravity CLI (agy) trực tiếp trên máy chủ.
    Thử lần lượt `models` (mặc định Gemini 4 Neon), rồi tới Neon nếu là chuỗi khác.
    """
    chain = list(models or AGY_MODELS) + [m for m in AGY_MODELS if models and m not in models]
    models_to_try = [preferred_model] if preferred_model and preferred_model in chain else []
    for m in chain:
        if m not in models_to_try:
            models_to_try.append(m)

    agy_bin = get_agy_bin()
    # Bổ sung PATH để service systemd luôn tìm thấy các thư mục bin phổ biến
    custom_env = os.environ.copy()
    extra_dirs = [
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        "/root/.local/bin",
        "/root/.gemini/bin",
        "/root/.gemini/antigravity-cli/bin",
        os.path.expanduser("~/.local/bin"),
        os.path.expanduser("~/.gemini/bin"),
    ]
    custom_env["PATH"] = ":".join(extra_dirs) + ":" + custom_env.get("PATH", "")

    # Bảo vệ chống lỗi Linux E2BIG / [Errno 7] Argument list too long
    safe_prompt = ai_sandbox.safe_prompt(prompt)  # nhắc model: không có công cụ
    if len(safe_prompt) > 70000:
        safe_prompt = safe_prompt[:70000] + "\n\n... [Nội dung prompt đã được rút gọn để đảm bảo an toàn bộ nhớ tham số Linux]"

    last_err = ""
    for model_name in models_to_try:
        try:
            write_log(app_name, f"🤖 [Antigravity AI] Đang gửi yêu cầu tới Model [{model_name}]...")
            cmd = [
                agy_bin,
                "-p", safe_prompt,
                "--model", model_name,
                *ai_sandbox.agy_flags()
            ]
            res = ai_sandbox.run(cmd, cwd=cwd, timeout=timeout, env=custom_env)
            if res.returncode == 0 and res.stdout.strip():
                write_log(app_name, f"✅ [Antigravity AI] Model [{model_name}] phản hồi thành công!")
                return res.stdout.strip()
            else:
                err_detail = res.stderr.strip() or f"Exit code {res.returncode}"
                write_log(app_name, f"⚠️ Model [{model_name}] gặp sự cố ({err_detail}). Đang chuyển model dự phòng...")
                last_err = err_detail
        except subprocess.TimeoutExpired:
            write_log(app_name, f"⚠️ Model [{model_name}] quá thời gian chờ ({timeout}s). Chuyển model dự phòng...")
            last_err = f"Timeout {timeout}s"
        except Exception as e:
            write_log(app_name, f"⚠️ Lỗi thực thi agy ({agy_bin}) với [{model_name}]: {str(e)}")
            last_err = str(e)

    # Thử phương án dự phòng mặc định (không truyền --model để dùng model mặc định của agy)
    try:
        write_log(app_name, "🤖 [Antigravity AI] Đang thử phương án gọi agy với cấu hình model mặc định...")
        cmd = [
            agy_bin,
            "-p", safe_prompt,
            *ai_sandbox.agy_flags()
        ]
        res = ai_sandbox.run(cmd, cwd=cwd, timeout=timeout, env=custom_env)
        if res.returncode == 0 and res.stdout.strip():
            write_log(app_name, "✅ [Antigravity AI] Model mặc định phản hồi thành công!")
            return res.stdout.strip()
    except Exception:
        pass

    raise Exception(f"Tất cả các Model Antigravity đều không phản hồi: {last_err}")

def run_agy_json(prompt: str, app_name: str = "system", cwd: Optional[str] = None, timeout: int = 75, preferred_model: Optional[str] = None, models: Optional[List[str]] = None) -> dict:
    """
    Gọi agy và bóc tách dữ liệu JSON an toàn từ kết quả trả về.
    """
    raw_output = run_agy_prompt(prompt, app_name=app_name, cwd=cwd, timeout=timeout, preferred_model=preferred_model, models=models)
    # Loại bỏ mã màu ANSI từ terminal nếu CLI xuất ra
    clean_text = re.sub(r'\x1b\[[0-9;]*[a-zA-Z]', '', raw_output)

    # Thử bóc tách khối ```json ... ```
    md_match = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', clean_text, re.DOTALL)
    if md_match:
        clean_json = md_match.group(1).strip()
    else:
        # Tìm khối { ... } ngoài cùng
        start_idx = clean_text.find('{')
        end_idx = clean_text.rfind('}')
        if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
            clean_json = clean_text[start_idx:end_idx+1].strip()
        else:
            clean_json = clean_text.strip()
            clean_json = re.sub(r"^`{1,3}(?:json)?\s*", "", clean_json, flags=re.IGNORECASE)
            clean_json = re.sub(r"\s*`{1,3}$", "", clean_json)

    clean_json = re.sub(r'\\(?![/"\\bfnrtu])', r'\\\\', clean_json)
    try:
        return json.loads(clean_json)
    except Exception as e:
        write_log(app_name, f"⚠️ [LỖI JSON AGY] Không thể parse JSON từ output của agy: {e}\nRaw Output: {raw_output[:300]}...")
        raise e

def run_hermes_prompt(prompt: str, app_name: str = "system", timeout: int = 90, preferred_model: Optional[str] = None, max_models: Optional[int] = None) -> str:
    """
    Thực thi prompt thông qua Hermes API gateway (OpenAI-compatible HTTP endpoint).
    Tự động fallback giữa các mô hình trong HERMES_MODELS (tối đa max_models model nếu có).
    """
    # Model user chọn bằng /model thử trước (kể cả model trả phí nếu gateway có credit), rồi tới model miễn phí
    models_to_try = [preferred_model] if preferred_model and "/" in preferred_model else []
    for m in hermes_free_models():
        if m not in models_to_try:
            models_to_try.append(m)
    if max_models:
        models_to_try = models_to_try[:max_models]

    payload = {
        "messages": [
            {"role": "user", "content": prompt}
        ]
    }

    last_err = ""
    for model_name in models_to_try:
        payload["model"] = model_name
        try:
            write_log(app_name, f"🤖 [Hermes AI] Đang gửi yêu cầu tới Model [{model_name}]...")
            resp = requests.post(HERMES_API_URL, headers=HEADERS, json=payload, timeout=timeout)
            if resp.status_code == 200:
                write_log(app_name, f"✅ [Hermes AI] Model [{model_name}] phản hồi thành công!")
                return resp.json()['choices'][0]['message']['content'].strip()
            elif resp.status_code == 429:
                write_log(app_name, f"⚠️ Model [{model_name}] bị Rate Limit (429). Chuyển model dự phòng...")
                last_err = f"Rate Limit (429) trên {model_name}"
                continue
            else:
                err_text = resp.text[:120]
                write_log(app_name, f"⚠️ Model [{model_name}] trả về lỗi {resp.status_code} ({err_text}). Thử model tiếp theo...")
                last_err = f"HTTP {resp.status_code}: {err_text}"
                continue
        except subprocess.TimeoutExpired:
            write_log(app_name, f"⚠️ Model [{model_name}] quá thời gian chờ ({timeout}s). Chuyển model dự phòng...")
            last_err = f"Timeout {timeout}s"
            continue
        except Exception as e:
            write_log(app_name, f"⚠️ Lỗi kết nối Hermes [{model_name}]: {str(e)}. Thử model tiếp theo...")
            last_err = str(e)
            continue

    raise Exception(f"Tất cả các Model Hermes đều không phản hồi: {last_err}")

def run_hermes_provider_prompt(slug: str, model: Optional[str], prompt: str, app_name: str = "system",
                               timeout: int = 90) -> str:
    """Model user chọn bằng /model trên Telegram (provider của Hermes Agent). Nous đi qua Hermes proxy;
    nhà cung cấp khác gọi thẳng bằng thông tin đăng nhập của Hermes. Lỗi thì dùng model miễn phí của gateway."""
    if slug == hermes_providers.GATEWAY_PROVIDER or not model:
        return run_hermes_prompt(prompt, app_name=app_name, timeout=timeout, preferred_model=model)
    try:
        write_log(app_name, f"🤖 [Hermes AI] Đang gửi yêu cầu tới {slug} / {model}...")
        reply = hermes_providers.complete(slug, model, prompt, timeout=timeout).strip()
        write_log(app_name, f"✅ [Hermes AI] {slug} / {model} phản hồi thành công!")
        return reply
    except Exception as e:
        write_log(app_name, f"⚠️ [Hermes AI] {e}. Chuyển sang model miễn phí của Hermes gateway...")
        return run_hermes_prompt(prompt, app_name=app_name, timeout=timeout)


def run_hermes_json(prompt: str, app_name: str = "system", timeout: int = 90, preferred_model: Optional[str] = None, max_models: Optional[int] = None) -> dict:
    """
    Gọi Hermes API và bóc tách dữ liệu JSON an toàn từ kết quả trả về.
    """
    raw_output = run_hermes_prompt(prompt, app_name=app_name, timeout=timeout, preferred_model=preferred_model, max_models=max_models)
    json_match = re.search(r'\{.*\}', raw_output, re.DOTALL)
    if json_match:
        clean_json = json_match.group(0)
    else:
        clean_json = raw_output.strip()
        clean_json = re.sub(r"^`{1,3}(?:json)?\s*", "", clean_json, flags=re.IGNORECASE)
        clean_json = re.sub(r"\s*`{1,3}$", "", clean_json)

    clean_json = re.sub(r'\\(?![/"\\bfnrtu])', r'\\\\', clean_json)
    return json.loads(clean_json)

def get_claude_bin() -> str:
    """Tự động tìm kiếm đường dẫn tuyệt đối của binary claude trên máy chủ"""
    env_bin = os.getenv("CLAUDE_BIN_PATH")
    if env_bin and os.path.exists(env_bin):
        return env_bin
    
    which_bin = shutil.which("claude")
    if which_bin:
        return which_bin

    candidate_paths = [
        "/usr/local/bin/claude",
        "/usr/bin/claude",
        "/root/.local/bin/claude",
        "/root/.npm-global/bin/claude",
        os.path.expanduser("~/.local/bin/claude"),
        os.path.expanduser("~/.npm-global/bin/claude"),
    ]
    nvm_base = "/root/.nvm/versions/node"
    if os.path.exists(nvm_base):
        try:
            for v in os.listdir(nvm_base):
                p = os.path.join(nvm_base, v, "bin", "claude")
                if os.path.exists(p) and os.access(p, os.X_OK):
                    return p
        except Exception:
            pass

    for p in candidate_paths:
        if os.path.exists(p) and os.access(p, os.X_OK):
            return p
    return "claude"

def run_claude_prompt(prompt: str, app_name: str = "system", cwd: Optional[str] = None, timeout: int = 90, preferred_model: Optional[str] = None) -> str:
    """
    Thực thi prompt thông qua Claude Code CLI (claude -p) trực tiếp trên máy chủ.
    Tự động fallback giữa các model Claude (Opus 5.5, Sonnet 5.5, Haiku 5.5).
    """
    models_to_try = [preferred_model] if preferred_model and preferred_model in CLAUDE_MODELS else []
    for m in CLAUDE_MODELS:
        if m not in models_to_try:
            models_to_try.append(m)

    claude_bin = get_claude_bin()
    custom_env = os.environ.copy()
    custom_env["HOME"] = custom_env.get("HOME", "/root")
    extra_dirs = [
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        "/root/.local/bin",
        "/root/.npm-global/bin",
        os.path.expanduser("~/.local/bin"),
        os.path.expanduser("~/.npm-global/bin"),
    ]
    nvm_base = "/root/.nvm/versions/node"
    if os.path.exists(nvm_base):
        try:
            for v in os.listdir(nvm_base):
                extra_dirs.append(os.path.join(nvm_base, v, "bin"))
        except Exception:
            pass
    custom_env["PATH"] = ":".join(extra_dirs) + ":" + custom_env.get("PATH", "")

    safe_prompt = ai_sandbox.safe_prompt(prompt)  # nhắc model: không có công cụ
    if len(safe_prompt) > 70000:
        safe_prompt = safe_prompt[:70000] + "\n\n... [Nội dung prompt đã được rút gọn để đảm bảo an toàn bộ nhớ tham số Linux]"

    last_err = ""
    for model_name in models_to_try:
        try:
            write_log(app_name, f"🤖 [Claude Code AI] Đang gửi yêu cầu tới Model [{model_name}]...")
            cmd = [
                claude_bin,
                "-p", safe_prompt,
                "--model", model_name,
                *ai_sandbox.CLAUDE_SAFE_FLAGS
            ]
            res = ai_sandbox.run(cmd, cwd=cwd, timeout=timeout, env=custom_env)

            if res.returncode == 0 and res.stdout.strip():
                write_log(app_name, f"✅ [Claude Code AI] Model [{model_name}] phản hồi thành công!")
                return res.stdout.strip()
            else:
                err_detail = res.stderr.strip() or f"Exit code {res.returncode}"
                write_log(app_name, f"⚠️ Model [{model_name}] gặp sự cố ({err_detail}). Đang chuyển model dự phòng...")
                last_err = err_detail
        except subprocess.TimeoutExpired:
            write_log(app_name, f"⚠️ Model [{model_name}] quá thời gian chờ ({timeout}s). Chuyển model dự phòng...")
            last_err = f"Timeout {timeout}s"
        except Exception as e:
            write_log(app_name, f"⚠️ Lỗi thực thi claude ({claude_bin}) với [{model_name}]: {str(e)}")
            last_err = str(e)

    try:
        write_log(app_name, "🤖 [Claude Code AI] Đang thử phương án gọi claude với cấu hình mặc định...")
        cmd = [claude_bin, "-p", safe_prompt, *ai_sandbox.CLAUDE_SAFE_FLAGS]
        res = ai_sandbox.run(cmd, cwd=cwd, timeout=timeout, env=custom_env)
        if res.returncode == 0 and res.stdout.strip():
            write_log(app_name, "✅ [Claude Code AI] Cấu hình mặc định phản hồi thành công!")
            return res.stdout.strip()
    except Exception:
        pass

    raise Exception(f"Tất cả các Model Claude Code đều không phản hồi: {last_err}")

def run_claude_json(prompt: str, app_name: str = "system", cwd: Optional[str] = None, timeout: int = 90, preferred_model: Optional[str] = None) -> dict:
    """
    Gọi Claude Code CLI và bóc tách dữ liệu JSON an toàn từ kết quả trả về.
    """
    raw_output = run_claude_prompt(prompt, app_name=app_name, cwd=cwd, timeout=timeout, preferred_model=preferred_model)
    clean_text = re.sub(r'\x1b\[[0-9;]*[a-zA-Z]', '', raw_output)

    md_match = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', clean_text, re.DOTALL)
    if md_match:
        clean_json = md_match.group(1).strip()
    else:
        start_idx = clean_text.find('{')
        end_idx = clean_text.rfind('}')
        if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
            clean_json = clean_text[start_idx:end_idx+1].strip()
        else:
            clean_json = clean_text.strip()
            clean_json = re.sub(r"^`{1,3}(?:json)?\s*", "", clean_json, flags=re.IGNORECASE)
            clean_json = re.sub(r"\s*`{1,3}$", "", clean_json)

    clean_json = re.sub(r'\\(?![/"\\bfnrtu])', r'\\\\', clean_json)
    try:
        return json.loads(clean_json)
    except Exception as e:
        write_log(app_name, f"⚠️ [LỖI JSON CLAUDE] Không thể parse JSON từ output của Claude Code: {e}\nRaw Output: {raw_output[:300]}...")
        raise e

def call_ai_json(
    prompt: str,
    app_name: str = "system",
    cwd: Optional[str] = None,
    timeout: Optional[int] = None,
    preferred_model: Optional[str] = None,
    ai_provider: str = "agy",
    owner_user_id: Optional[str] = None
) -> dict:
    """
    Bộ điều phối AI Engine hợp nhất:
    - 'agy': Google Antigravity CLI (Gemini 4 Neon)
    - 'claude': Anthropic Claude Code CLI (Opus 5.5 / Sonnet 5.5 / Haiku 5.5)
    - 'hermes': Hermes SRE Agent (Open-source LLMs qua API Gateway)
    - 'byo:<id>': API key riêng của user (OpenAI / Anthropic / Gemini / OpenAI-compatible)
    """
    if ai_credentials.is_byo(ai_provider):
        return parse_ai_json(run_byo_prompt(prompt, ai_provider, app_name, owner_user_id, timeout or 120))
    if (ai_provider or "").startswith("hermes:"):
        return parse_ai_json(run_hermes_provider_prompt(ai_provider.split(":", 1)[1], preferred_model, prompt,
                                                        app_name, timeout or 90))
    provider = (ai_provider or "agy").lower().strip()
    if provider in ["claude", "claude-code", "anthropic"]:
        to = timeout or 90
        return run_claude_json(prompt, app_name=app_name, cwd=cwd, timeout=to, preferred_model=preferred_model)
    elif provider == "hermes":
        to = timeout or 90
        return run_hermes_json(prompt, app_name=app_name, timeout=to, preferred_model=preferred_model)
    elif provider == "hydrogen":
        to = timeout or 120
        return run_agy_json(prompt, app_name=app_name, cwd=cwd, timeout=to, preferred_model=preferred_model, models=HYDROGEN_MODELS)
    else:
        to = timeout or 75
        return run_agy_json(prompt, app_name=app_name, cwd=cwd, timeout=to, preferred_model=preferred_model)

def call_ai_prompt(
    prompt: str,
    app_name: str = "system",
    cwd: Optional[str] = None,
    timeout: Optional[int] = None,
    preferred_model: Optional[str] = None,
    ai_provider: str = "agy",
    owner_user_id: Optional[str] = None
) -> str:
    """
    Bộ điều phối AI dạng Text/Chat tự do:
    - 'agy': Google Antigravity CLI
    - 'claude': Anthropic Claude Code CLI
    - 'hermes': Hermes SRE Agent
    - 'byo:<id>': API key riêng của user
    """
    if ai_credentials.is_byo(ai_provider):
        return run_byo_prompt(prompt, ai_provider, app_name, owner_user_id, timeout or 120)
    if (ai_provider or "").startswith("hermes:"):
        return run_hermes_provider_prompt(ai_provider.split(":", 1)[1], preferred_model, prompt, app_name, timeout or 90)
    provider = (ai_provider or "agy").lower().strip()
    if provider in ["claude", "claude-code", "anthropic"]:
        to = timeout or 90
        return run_claude_prompt(prompt, app_name=app_name, cwd=cwd, timeout=to, preferred_model=preferred_model)
    elif provider == "hermes":
        to = timeout or 90
        return run_hermes_prompt(prompt, app_name=app_name, timeout=to, preferred_model=preferred_model)
    elif provider == "hydrogen":
        to = timeout or 120
        return run_agy_prompt(prompt, app_name=app_name, cwd=cwd, timeout=to, preferred_model=preferred_model, models=HYDROGEN_MODELS)
    else:
        to = timeout or 75
        return run_agy_prompt(prompt, app_name=app_name, cwd=cwd, timeout=to, preferred_model=preferred_model)

def new_image_tag(image_repo: str) -> str:
    """
    Tag image theo thời điểm build (giống CI/CD) thay cho :latest, để mỗi revision trên K3s
    trỏ tới đúng một image => Rollback đưa đúng bản code cũ trở lại.
    """
    return f"{image_repo}:{int(time.time())}"


# Có một trong các file này => dự án có runtime/bước build riêng, không phải web tĩnh thuần
_NON_STATIC_MARKERS = (
    "package.json", "requirements.txt", "pyproject.toml", "Pipfile", "composer.json", "go.mod",
    "pom.xml", "build.gradle", "Gemfile", "Cargo.toml", "Dockerfile", "main.py", "app.py",
    "index.php", "deno.json",
)

STATIC_SITE_NIXPACKS_TOML = "# Web tĩnh: dùng provider staticfile của Nixpacks (nginx, mặc định cổng 80), không ghi đè lệnh start\n"


def is_static_site(workspace_dir: str) -> bool:
    """Web tĩnh thuần: có index.html ở gốc và không có file cấu hình của runtime nào"""
    return os.path.isfile(os.path.join(workspace_dir, "index.html")) and not any(
        os.path.exists(os.path.join(workspace_dir, m)) for m in _NON_STATIC_MARKERS
    )


def resolve_nixpacks_toml(workspace_dir: str, ai_toml: str, app_name: str) -> str:
    """
    Nixpacks dựng web tĩnh bằng image chỉ có nginx (không có Node/Python). Nếu giữ lệnh start do AI
    sinh (vd `npx serve`), container crash ngay với "npx: command not found" => web tĩnh luôn dùng cấu hình cố định.
    """
    if is_static_site(workspace_dir):
        write_log(app_name, "🗂️ [STATIC] Phát hiện web tĩnh (index.html, không có runtime): phục vụ bằng nginx của Nixpacks, bỏ qua lệnh start do AI sinh.")
        return STATIC_SITE_NIXPACKS_TOML
    return ai_toml


def write_log(app_name, message):
    message = redact_secrets(str(message))
    os.makedirs(LOGS_DIR, exist_ok=True)
    with open(f"{LOGS_DIR}/{app_name}.log", "a", encoding="utf-8") as f:
        f.write(message + "\n")
    print(message)

def run_cmd(cmd, app_name, cwd=None):
    try:
        # Mọi manifest (AI sinh hoặc viết sẵn) đều được ghi đè giới hạn của gói hosting trước khi apply
        target = package_limits.apply_target(cmd, cwd)
        if target and package_limits.enforce_file(app_name, target):
            write_log(app_name, f"📦 [GÓI HOSTING] Áp giới hạn tài nguyên của gói vào {os.path.basename(target)}")
        if target and rollout_safety.ensure_file(target):
            write_log(app_name, f"🩺 [ROLLOUT] Bổ sung readinessProbe/preStop vào {os.path.basename(target)} để cập nhật không gián đoạn")
        # Cô lập mạng: policy cho phép các thành phần của chính app gọi nhau phải có TRƯỚC khi Pod chạy
        if target and not network_policy.ensure_app(app_name, K8S_NAMESPACE) and network_policy.enabled():
            write_log(app_name, "⚠️ [MẠNG] Không tạo được NetworkPolicy cho app, thành phần của app có thể không gọi được nhau.")
        write_log(app_name, f"> Chạy lệnh: {' '.join(cmd)}")
        result = subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True)
        if result.stdout:
            write_log(app_name, result.stdout)
        return result.stdout
    except subprocess.CalledProcessError as e:
        error_msg = f"\n[LỖI LỆNH] {' '.join(cmd)}\nChi tiết lỗi: {describe_cmd_failure(e)}"
        write_log(app_name, error_msg)
        raise Exception(error_msg)


# Dòng tiến trình docker push/pull ("4c134b02cb7e: Waiting") không giúp ích gì khi đọc lỗi
_LAYER_PROGRESS_LINE = re.compile(r"^\s*[0-9a-f]{12}: ")


def describe_cmd_failure(e: subprocess.CalledProcessError, max_lines: int = 15) -> str:
    """
    Một số lệnh (vd docker push) in lỗi ra stdout, stderr rỗng => log chỉ còn "Chi tiết lỗi:" trống.
    Luôn kèm mã thoát, stderr và các dòng cuối của stdout (bỏ dòng tiến trình layer).
    """
    parts = [f"exit code {e.returncode}"]
    if e.returncode < 0:
        parts[0] += f" (tiến trình bị dừng bởi tín hiệu {-e.returncode}, có thể do thiếu RAM hoặc bị kill)"
    stderr = (e.stderr or "").strip()
    if stderr:
        parts.append(stderr)
    stdout_lines = [line for line in (e.stdout or "").splitlines() if line.strip() and not _LAYER_PROGRESS_LINE.match(line)]
    if stdout_lines:
        parts.append("[stdout]\n" + "\n".join(stdout_lines[-max_lines:]))
    return "\n".join(parts)

def deploy_app(repo_url: str, app_name: str, app_domain: str, ai_provider: str = "agy"):
    os.makedirs(LOGS_DIR, exist_ok=True)
    with open(f"{LOGS_DIR}/{app_name}.log", "w", encoding="utf-8") as f:
        f.write(f"=== [BẮT ĐẦU DEPLOY] {app_name} (AI Engine: {ai_provider.upper()}) ===\n")

    from hermes_verifier import finalize_pipeline

    IMAGE_TAG = new_image_tag(f"{DOCKER_USER}/{app_name}")
    WORKSPACE_DIR = f"{BASE_WORKSPACE}/{app_name}"
    workloads = [f"deployment/{app_name}"]

    os.makedirs(BASE_WORKSPACE, exist_ok=True)
    if os.path.exists(WORKSPACE_DIR):
        shutil.rmtree(WORKSPACE_DIR)

    try:
        write_log(app_name, f"[1] Đang clone repo: {repo_url}...")
        run_cmd(["git", "clone", repo_url, WORKSPACE_DIR], app_name)

        # ==================================================
        # HỆ THỐNG PYTHON TỰ ĐỘNG VÁ LỖI IP (THAY THẾ AI LƯỜI BIẾNG)
        # ==================================================
        write_log(app_name, "[1.5] [AUTO-HEAL] Đang tự động quét và sửa lỗi IP nội bộ (localhost -> 0.0.0.0)...")
        for root, dirs, files in os.walk(WORKSPACE_DIR):
            if ".git" in root or "node_modules" in root or "venv" in root:
                continue
            for file in files:
                if file.endswith((".js", ".ts", ".py", ".json")):
                    filepath = os.path.join(root, file)
                    try:
                        with open(filepath, "r", encoding="utf-8") as f:
                            content = f.read()

                        modified = False
                        if "127.0.0.1" in content:
                            content = content.replace("127.0.0.1", "0.0.0.0")
                            modified = True
                        if "'localhost'" in content:
                            content = content.replace("'localhost'", "'0.0.0.0'")
                            modified = True
                        if '"localhost"' in content:
                            content = content.replace('"localhost"', '"0.0.0.0"')
                            modified = True

                        if modified:
                            with open(filepath, "w", encoding="utf-8") as f:
                                f.write(content)
                            write_log(app_name, f" 🛠️ [PYTHON] Đã vá IP 0.0.0.0 thành công trong file: {file}")
                    except Exception:
                        pass
        # ==================================================

        write_log(app_name, "[2] Đang quét cấu trúc mã nguồn...")
        try:
            tree_output = run_cmd(["tree", "-L", "3", "-I", "node_modules|.git|venv|vendor|dist|build|target|wp-includes|wp-admin|.cache", WORKSPACE_DIR], app_name)
        except Exception:
            tree_output = "Không thể chạy lệnh tree. Tiếp tục phân tích các file cốt lõi."

        if len(tree_output) > 8000:
            tree_output = tree_output[:8000] + "\n... [Cắt bớt danh sách file vì quá dài]"
        code_context = tree_output

        core_files = [
            "package.json", "requirements.txt", "composer.json", "go.mod", "pom.xml",
            "app.py", "main.py", "index.js", "server.js",
            "vite.config.js", "vite.config.ts", "wp-config.php", "wp-config-sample.php"
        ]

        for config_file in core_files:
            file_path = os.path.join(WORKSPACE_DIR, config_file)
            if os.path.exists(file_path):
                try:
                    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                        code_context += f"\n\n--- Nội dung {config_file} ---\n" + f.read(4000)
                except Exception:
                    pass

        # Giới hạn tổng dung lượng code_context tối đa 30KB
        if len(code_context) > 30000:
            code_context = code_context[:30000] + "\n... [Đã cắt ngắn bối cảnh mã nguồn]"

        MAX_RETRIES = 3
        build_error = ""

        for attempt in range(1, MAX_RETRIES + 1):
            write_log(app_name, f"\n[3] (Lần thử {attempt}/{MAX_RETRIES}) Bắt đầu gọi AI phân tích mã nguồn...")

            system_prompt = f"""
Bạn là AI DevOps Agent cho Vibe Hosting. Đọc mã nguồn, sửa các lỗi cơ bản và sinh cấu hình.
You must respond with valid JSON only. No markdown code blocks.
TUYỆT ĐỐI KHÔNG SỬ DỤNG BẤT KỲ TOOL NÀO (NO TOOL CALLS). KHÔNG ĐƯỢC PHẢN HỒI BẰNG VĂN BẢN THƯỜNG.

BẮT BUỘC trả về JSON theo cấu trúc:
{{
  "nixpacks_toml": "nội dung file nixpacks.toml",
  "k3s_deployment": "nội dung file deployment.yaml",
  "k3s_service": "nội dung file service.yaml",
  "k3s_ingress": "nội dung file ingress.yaml",
  "auto_patches": [
    {{
      "file_name": "tên file cần sửa",
      "new_content": "nội dung mới sau khi sửa"
    }}
  ],
  "user_action_required": ""
}}

QUY ĐỊNH AUTO-PATCH (CỰC KỲ QUAN TRỌNG):
- NẾU dự án dùng Vite (có vite.config.js hoặc vite.config.ts), BẮT BUỘC phải viết lại file cấu hình đó, thêm thuộc tính `server: {{ allowedHosts: true }}` và `preview: {{ allowedHosts: true }}` vào cấu hình defineConfig.
- TUYỆT ĐỐI CẤM dùng `auto_patches` để thay đổi các file code logic chính (như server.ts, index.js, app.py, main.py). Cấm tuyệt đối việc sinh ra code mẫu (Hello World) làm mất logic gốc của người dùng. Hệ thống đã tự động vá lỗi IP rồi.

QUY ĐỊNH NIXPACKS_TOML (CỰC KỲ QUAN TRỌNG):
- TUYỆT ĐỐI KHÔNG tự tạo các block `[phases.setup]` hoặc `[phases.install]`. Hãy để Nixpacks tự nhận diện môi trường!
- CHỈ tạo block `[start]` chứa biến `cmd`.
- NẾU LÀ DỰ ÁN NODE.JS (React/Vite/Next): BẮT BUỘC thêm block:
  [variables]
  NIXPACKS_NODE_VERSION = "20"
  NIXPACKS_INSTALL_CMD = "npm install"
  CI = "false"
- NẾU LÀ DỰ ÁN PYTHON: TUYỆT ĐỐI KHÔNG thêm block `[variables]`. Hãy để trống phần này để Nixpacks tự xử lý pip và venv!
- NẾU LÀ WEB TĨNH (chỉ có index.html, css, js, ảnh; không có package.json): KHÔNG dùng `npx`/`node`/`python` để chạy. Hệ thống tự phục vụ bằng nginx ở cổng 80, nên `containerPort` và `targetPort` BẮT BUỘC là 80.

QUY ĐỊNH K3S YAML (CẤM TỰ CHẾ TÊN & CẤM DÙNG NGINX):
- `metadata.name` BẮT BUỘC là `{app_name}`.
- Deployment: BẮT BUỘC cấu hình `replicas: 1` dưới thẻ `spec:` (của deployment) để tiết kiệm tài nguyên.
- Deployment: BẮT BUỘC cấu hình `revisionHistoryLimit: 2` dưới thẻ `spec:` (của deployment) để giảm rác ổ cứng.
- Deployment: `image` BẮT BUỘC PHẢI LÀ: `{IMAGE_TAG}`.
- Deployment: BẮT BUỘC khối `imagePullSecrets: [{{name: regcred}}]` phải nằm trực tiếp dưới `spec.template.spec` (tức là ngang hàng với chữ `containers`).
- Ingress: Trỏ `{app_domain}` về Service `{app_name}`.
  + Dùng ĐÚNG 3 annotations của Traefik:
    cert-manager.io/cluster-issuer: "letsencrypt-prod"
    traefik.ingress.kubernetes.io/router.entrypoints: "websecure"
    traefik.ingress.kubernetes.io/router.tls: "true"
  + BẮT BUỘC khối `tls` PHẢI ĐÚNG ĐỊNH DẠNG MẢNG CỦA YAML (Chú ý khoảng trắng và dấu gạch ngang -):
    spec:
      tls:
      - hosts:
        - {app_domain}
        secretName: {app_name}-tls

QUY ĐỊNH "user_action_required" (CỰC KỲ QUAN TRỌNG):
- "user_action_required" BẮT BUỘC PHẢI LÀ CHUỖI RỖNG "" nếu bạn có thể sinh ra cấu hình nixpacks_toml và k3s_deployment.
- TUYỆT ĐỐI KHÔNG giải thích những gì bạn đã làm, KHÔNG đưa ra lời khuyên hoặc hướng dẫn triển khai vào trường này.
- CHỈ ĐƯỢC điền vào "user_action_required" khi và chỉ khi mã nguồn bị lỗi nghiêm trọng không thể chạy được hoặc thiếu file cốt lõi. Nếu đã sinh đủ YAML, trường này BẮT BUỘC LÀ "".
"""
            full_prompt = f"{system_prompt}\n\nĐây là mã nguồn:\n{code_context}"
            if build_error:
                full_prompt += f"\n\n[CẢNH BÁO TỪ HỆ THỐNG]: Lần Build trước thất bại với log:\n{build_error}\n\nHãy sửa nixpacks.toml hoặc mã nguồn cho đúng, BẮT BUỘC CHỈ TRẢ VỀ JSON!"

            try:
                write_log(app_name, f"🤖 [AI Engine: {ai_provider.upper()}] Đang phân tích mã nguồn và sinh cấu hình...")
                config_json = call_ai_json(full_prompt, app_name=app_name, cwd=WORKSPACE_DIR, timeout=90, ai_provider=ai_provider)
            except Exception as e:
                write_log(app_name, f"⚠️ [LỖI AI/JSON ({ai_provider.upper()})] {e}. Đang yêu cầu AI thử lại...")
                build_error = f"Lỗi phân tích cú pháp JSON: {e}"
                if attempt == MAX_RETRIES:
                    raise Exception(f"AI ({ai_provider.upper()}) liên tục sinh lỗi sau {MAX_RETRIES} lần thử: {e}")
                continue

            user_action = config_json.get("user_action_required", "").strip()
            k3s_dep = config_json.get("k3s_deployment", "").strip()
            nix_toml = config_json.get("nixpacks_toml", "").strip()

            if user_action and (not k3s_dep or not nix_toml):
                write_log(app_name, f"\n❌ [CẢNH BÁO TỪ HỆ THỐNG AI]\nPhát hiện lỗi mã nguồn cần bạn tự can thiệp:\n----------------------------------------\n{user_action}\n----------------------------------------\n-> VUI LÒNG SỬA MÃ NGUỒN VÀ DEPLOY LẠI!")
                raise Exception("Hệ thống dừng lại để chờ người dùng sửa mã nguồn.")
            elif user_action:
                write_log(app_name, f"💡 [AI GHI CHÚ]: {user_action}")

            patches = config_json.get("auto_patches", [])
            for patch in patches:
                f_name = patch.get("file_name")
                f_content = patch.get("new_content")
                if f_name and f_content:
                    patch_path = safe_join(WORKSPACE_DIR, f_name)
                    if not patch_path:
                        write_log(app_name, f" ⛔ [AUTO-HEAL] Bỏ qua bản vá ngoài workspace: {f_name}")
                        continue
                    write_log(app_name, f" 🛠️ [AUTO-HEAL] AI đang tự động vá lỗi file cấu hình: {f_name}...")
                    os.makedirs(os.path.dirname(patch_path), exist_ok=True)
                    with open(patch_path, "w", encoding="utf-8") as pf:
                        pf.write(f_content)

            write_log(app_name, "[4] Đang lưu cấu hình K3s & Nixpacks...")
            with open(f"{WORKSPACE_DIR}/nixpacks.toml", "w") as f:
                f.write(resolve_nixpacks_toml(WORKSPACE_DIR, config_json.get("nixpacks_toml", ""), app_name))

            k8s_dir = os.path.join(WORKSPACE_DIR, "k8s")
            os.makedirs(k8s_dir, exist_ok=True)

            deployment_yaml = config_json.get("k3s_deployment", "")
            deployment_yaml = re.sub(r'image:\s*.*', f'image: {IMAGE_TAG}', deployment_yaml)

            with open(f"{k8s_dir}/deployment.yaml", "w") as f:
                f.write(deployment_yaml)
            with open(f"{k8s_dir}/service.yaml", "w") as f:
                f.write(config_json.get("k3s_service", ""))
            with open(f"{k8s_dir}/ingress.yaml", "w") as f:
                f.write(config_json.get("k3s_ingress", ""))

            write_log(app_name, f"[5] Bắt đầu build Docker image ({IMAGE_TAG})...")
            try:
                run_cmd(["nixpacks", "build", ".", "--name", IMAGE_TAG], app_name, cwd=WORKSPACE_DIR)
                break
            except Exception as e:
                build_error = str(e)
                if attempt == MAX_RETRIES:
                    raise Exception(f"Đã nỗ lực 3 lần nhưng Build thất bại. Lỗi: {build_error}")
                write_log(app_name, f"\n[!] Build thất bại. Yêu cầu AI phân tích log lỗi để tìm hướng khắc phục...")

        write_log(app_name, f"[6] Đang đẩy Image lên Docker Hub ({DOCKER_USER})...")
        run_cmd(["docker", "push", IMAGE_TAG], app_name)

        write_log(app_name, "[7] Yêu cầu K3s triển khai ứng dụng (Kèm tên miền & SSL)...")
        run_cmd(["kubectl", "apply", "-f", "k8s/deployment.yaml"], app_name, cwd=WORKSPACE_DIR)
        run_cmd(["kubectl", "apply", "-f", "k8s/service.yaml"], app_name, cwd=WORKSPACE_DIR)
        run_cmd(["kubectl", "apply", "-f", "k8s/ingress.yaml"], app_name, cwd=WORKSPACE_DIR)

        finalize_pipeline(app_name, workloads, success_lines=[f"=== [HOÀN TẤT] Ứng dụng đã online tại https://{app_domain} ==="])

    except Exception as e:
        write_log(app_name, f"\n[LỖI QUY TRÌNH DEPLOY] {e}")
        finalize_pipeline(app_name, workloads, error=str(e))

DOCKER_HUB_API = "https://hub.docker.com/v2"


def image_repositories(app_name: str) -> list:
    """Repository image của một app: single repo dùng <app>, fullstack / monorepo dùng thêm <app>-be, <app>-fe"""
    return [app_name, f"{app_name}-be", f"{app_name}-fe"]


_DOCKER_HUB_REGISTRY_KEYS = ("https://index.docker.io/v1/", "index.docker.io", "docker.io", "https://docker.io")


def docker_login_credentials() -> Optional[tuple]:
    """
    Thông tin `docker login` sẵn có trên máy chủ (dùng khi chưa đặt DOCKER_PASSWORD):
    đọc auth base64 trong ~/.docker/config.json, hoặc hỏi credential helper (credsStore / credHelpers).
    Trả về (username, secret) hoặc None.
    """
    config_dir = os.getenv("DOCKER_CONFIG") or os.path.expanduser("~/.docker")
    try:
        with open(os.path.join(config_dir, "config.json"), "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        return None

    import base64
    auths = cfg.get("auths", {}) or {}
    for key in _DOCKER_HUB_REGISTRY_KEYS:
        auth = (auths.get(key) or {}).get("auth")
        if auth:
            try:
                user, _, secret = base64.b64decode(auth).decode().partition(":")
            except Exception:
                continue
            if user and secret:
                return user, secret

    helpers = cfg.get("credHelpers", {}) or {}
    for key in _DOCKER_HUB_REGISTRY_KEYS:
        helper = helpers.get(key) or cfg.get("credsStore")
        if not helper:
            continue
        try:
            res = subprocess.run([f"docker-credential-{helper}", "get"], input=key, capture_output=True, text=True, timeout=10)
            data = json.loads(res.stdout) if res.returncode == 0 else {}
        except Exception:
            continue
        if data.get("Username") and data.get("Secret"):
            return data["Username"], data["Secret"]
    return None


def dockerhub_credentials() -> Optional[tuple]:
    """DOCKER_PASSWORD (ưu tiên) hoặc thông tin `docker login` trên máy chủ"""
    if DOCKER_PASSWORD:
        return DOCKER_USER, DOCKER_PASSWORD
    return docker_login_credentials()


def dockerhub_token() -> Optional[str]:
    """
    Lấy access token Docker Hub. Token cần quyền Delete thì mới xóa được repo / tag.
    Thử API mới (/auth/token) trước, rồi API cũ (/users/login) cho tài khoản chưa chuyển.
    """
    creds = dockerhub_credentials()
    if not creds:
        return None
    user, secret = creds
    attempts = [
        (f"{DOCKER_HUB_API}/auth/token", {"identifier": user, "secret": secret}, "access_token"),
        (f"{DOCKER_HUB_API}/users/login/", {"username": user, "password": secret}, "token"),
    ]
    for url, body, field in attempts:
        resp = requests.post(url, json=body, timeout=20)
        if resp.status_code == 200 and resp.json().get(field):
            return resp.json()[field]
    return None


def delete_dockerhub_repos(app_name: str, repos: list) -> Dict[str, str]:
    """
    Xóa các repository image của app trên Docker Hub, ghi rõ kết quả từng repo vào log.
    Trả về {repo: "deleted" | "not_found" | "error: ..."}; không bao giờ raise.
    """
    if not dockerhub_credentials():
        write_log(app_name, "⚠️ [DOCKER HUB] Chưa có DOCKER_PASSWORD và máy chủ chưa docker login, không thể xóa image trên Docker Hub. Hãy xóa thủ công.")
        return {repo: "error: thiếu thông tin đăng nhập Docker Hub" for repo in repos}
    try:
        token = dockerhub_token()
    except Exception as e:
        token = None
        write_log(app_name, f"⚠️ [DOCKER HUB] Không kết nối được Docker Hub: {e}")
    if not token:
        write_log(app_name, f"⚠️ [DOCKER HUB] Đăng nhập Docker Hub thất bại (sai DOCKER_PASSWORD / thông tin docker login). Hãy xóa thủ công: {', '.join(f'{DOCKER_USER}/{r}' for r in repos)}")
        return {repo: "error: đăng nhập thất bại" for repo in repos}

    results = {}
    for repo in repos:
        try:
            resp = requests.delete(f"{DOCKER_HUB_API}/repositories/{DOCKER_USER}/{repo}/",
                                   headers={"Authorization": f"Bearer {token}"}, timeout=20)
        except Exception as e:
            results[repo] = f"error: {e}"
            write_log(app_name, f"⚠️ [DOCKER HUB] Lỗi khi xóa {DOCKER_USER}/{repo}: {e}")
            continue
        if resp.status_code in (200, 202, 204):
            results[repo] = "deleted"
            write_log(app_name, f"🗑️ [DOCKER HUB] Đã xóa repository {DOCKER_USER}/{repo}")
        elif resp.status_code == 404:
            results[repo] = "not_found"
        else:
            results[repo] = f"error: HTTP {resp.status_code}"
            hint = " — token không có quyền Delete" if resp.status_code in (401, 403) else ""
            write_log(app_name, f"⚠️ [DOCKER HUB] Không xóa được {DOCKER_USER}/{repo}: HTTP {resp.status_code}{hint} {resp.text[:150]}")
    return results


def delete_app(app_name: str):
    write_log(app_name, f"\n=== [BẮT ĐẦU XÓA DỰ ÁN] {app_name} ===")
    try:
        write_log(app_name, f"[1] Đang ra lệnh K3s xóa tài nguyên (Async)...")
        subprocess.run(["kubectl", "delete", "all,ingress,secret", "-l", f"app={app_name}", "--ignore-not-found=true", "--wait=false"], check=False)
        subprocess.run(["kubectl", "delete", "deployment,svc,ingress", app_name, "--ignore-not-found=true", "--wait=false"], check=False)
    except Exception as e:
        write_log(app_name, f"Lỗi phụ khi xóa K3s (bỏ qua): {e}")

    repos = image_repositories(app_name)
    try:
        write_log(app_name, f"[2] Đang xóa Local Docker Image...")
        # Mỗi lần build có một tag riêng => xóa mọi tag của các repository image của app
        local_tags = []
        for repo in repos:
            listed = subprocess.run(
                ["docker", "images", "--format", "{{.Repository}}:{{.Tag}}", f"{DOCKER_USER}/{repo}"],
                capture_output=True, text=True, check=False
            )
            local_tags += [t for t in listed.stdout.split() if t.strip()]
        if local_tags:
            subprocess.run(["docker", "rmi", "-f", *local_tags], check=False, capture_output=True)
    except Exception as e:
        write_log(app_name, f"⚠️ Lỗi phụ khi xóa image local (bỏ qua): {e}")

    write_log(app_name, f"[3] Đang gọi API Docker Hub để xóa kho chứa...")
    delete_dockerhub_repos(app_name, repos)

    try:
        network_policy.delete_app(app_name, K8S_NAMESPACE)
    except Exception as e:
        write_log(app_name, f"⚠️ Không xóa được NetworkPolicy của app (bỏ qua): {e}")

    write_log(app_name, f"[4] Đang xóa image của app trên các node K3s...")
    node_image_cleanup.cleanup_app_images(app_name, repos, DOCKER_USER, K8S_NAMESPACE, write_log)

    try:
        write_log(app_name, f"[5] Đang dọn dẹp mã nguồn trên VPS...")
        shutil.rmtree(f"{BASE_WORKSPACE}/{app_name}", ignore_errors=True)
        write_log(app_name, f"=== [HOÀN TẤT XÓA] {app_name} ===")
        write_log(app_name, "DELETED")
    except Exception: pass
