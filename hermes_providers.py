"""
Các nhà cung cấp model mà Hermes Agent trên VPS đã đăng nhập (Nous Portal, Anthropic, CommandCode...).

Danh sách lấy đúng như lệnh /model của Hermes CLI: gọi hàm list_picker_providers() của Hermes bằng
Python của Hermes (HERMES_PYTHON). Thông tin xác thực của từng nhà cung cấp cũng do Hermes tự phân giải
(resolve_runtime_provider: key trong .env của Hermes, OAuth của Nous...).

Vibe Core chỉ dùng thông tin đó để gửi MỘT lời gọi HTTP (byo_ai.complete): model không có công cụ nào chạy
trên máy chủ, khác với khi chạy Hermes Agent đầy đủ. Key không bao giờ được ghi log hay trả ra ngoài.
Nous Portal đi qua Hermes proxy (HERMES_API_URL) như cũ nên không cần phân giải key.
"""

import json
import os
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional

import byo_ai

HERMES_DIR = os.getenv("HERMES_AGENT_DIR", "/usr/local/lib/hermes-agent")
HERMES_PYTHON = os.getenv("HERMES_PYTHON", os.path.join(HERMES_DIR, "venv", "bin", "python"))
CACHE_FILE = "/opt/vibe-hosting/hermes_providers.json"
PROVIDERS_TTL = 600
CREDENTIALS_TTL = 300
BRIDGE_TIMEOUT = 120
GATEWAY_PROVIDER = "nous"  # đi qua Hermes proxy

# Chạy bằng stdin (python -) để Hermes không tự khởi động lại trình thông dịch; tham số truyền qua biến môi trường
_BRIDGE = r'''
import json, os, sys
mode = os.environ["VIBE_HB_MODE"]
if mode == "providers":
    from hermes_cli.model_switch_providers import list_picker_providers
    rows = []
    for p in list_picker_providers():
        models = [str(m) for m in p.get("models") or []]
        rows.append({"slug": p.get("slug"), "name": p.get("name") or p.get("slug"), "models": models,
                     "total": p.get("total_models") or len(models), "is_current": bool(p.get("is_current"))})
    print(json.dumps(rows))
else:
    from hermes_cli.runtime_provider import resolve_runtime_provider
    r = resolve_runtime_provider(requested=os.environ["VIBE_HB_SLUG"], target_model=os.environ.get("VIBE_HB_MODEL") or None)
    print(json.dumps({k: r.get(k) for k in ("provider", "base_url", "api_mode", "api_key")}))
'''

_lock = threading.Lock()
_providers: Dict[str, Any] = {"at": 0.0, "rows": []}
_credentials: Dict[str, Dict[str, Any]] = {}


class HermesProviderError(RuntimeError):
    pass


def _run_bridge(env: Dict[str, str]) -> Any:
    if not os.path.exists(HERMES_PYTHON):
        raise HermesProviderError(f"Không tìm thấy Python của Hermes ({HERMES_PYTHON}).")
    try:
        proc = subprocess.run([HERMES_PYTHON, "-"], input=_BRIDGE, capture_output=True, text=True,
                              timeout=BRIDGE_TIMEOUT, cwd=HERMES_DIR, env={**os.environ, **env})
    except subprocess.TimeoutExpired:
        raise HermesProviderError("Hermes phản hồi quá lâu khi đọc danh sách nhà cung cấp.")
    lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip()]
    if proc.returncode != 0 or not lines:
        err = (proc.stderr or "").strip().splitlines()
        raise HermesProviderError(f"Hermes báo lỗi: {err[-1][:200] if err else 'không có kết quả'}")
    try:
        return json.loads(lines[-1])
    except ValueError:
        raise HermesProviderError("Hermes trả về dữ liệu không đọc được.")


def _load_disk_cache() -> List[Dict[str, Any]]:
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def list_providers(force: bool = False) -> List[Dict[str, Any]]:
    """[{slug, name, models, total, is_current}] giống picker /model của Hermes; lưu đệm 10 phút"""
    with _lock:
        if not force and _providers["rows"] and time.time() - _providers["at"] < PROVIDERS_TTL:
            return _providers["rows"]
    try:
        rows = [r for r in _run_bridge({"VIBE_HB_MODE": "providers"}) if r.get("slug") and r.get("models")]
        rows.sort(key=lambda r: not r.get("is_current"))  # như Hermes CLI: nhà cung cấp mặc định lên đầu
    except HermesProviderError:
        rows = _providers["rows"] or _load_disk_cache()  # Hermes lỗi: dùng danh sách lần trước
        if not rows:
            raise
        return rows
    with _lock:
        _providers.update(at=time.time(), rows=rows)
    try:
        os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)  # chỉ tên model, không có key
    except OSError:
        pass
    return rows


def find_provider(slug: str) -> Optional[Dict[str, Any]]:
    return next((p for p in list_providers() if p["slug"] == slug), None)


def find_model(model: str, prefer: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Tìm nhà cung cấp có model (ưu tiên nhà cung cấp `prefer`); hỗ trợ cú pháp provider:model"""
    providers = list_providers()
    if ":" in model and model.split(":", 1)[0] in {p["slug"] for p in providers}:
        slug, name = model.split(":", 1)
        p = next(p for p in providers if p["slug"] == slug)
        return p if name in p["models"] else None
    ordered = sorted(providers, key=lambda p: p["slug"] != prefer)
    return next((p for p in ordered if model in p["models"]), None)


def _resolve(slug: str, model: str) -> Dict[str, Any]:
    cached = _credentials.get(slug)
    if cached and time.time() - cached["at"] < CREDENTIALS_TTL:
        return cached
    r = _run_bridge({"VIBE_HB_MODE": "resolve", "VIBE_HB_SLUG": slug, "VIBE_HB_MODEL": model})
    if not r.get("api_key") or not r.get("base_url"):
        raise HermesProviderError(f"Hermes chưa có thông tin đăng nhập cho nhà cung cấp {slug}.")
    r["at"] = time.time()
    _credentials[slug] = r
    return r


def complete(slug: str, model: str, prompt: str, timeout: int = 90) -> str:
    """Một lời gọi HTTP tới model của nhà cung cấp `slug` bằng thông tin đăng nhập của Hermes (không công cụ)"""
    r = _resolve(slug, model)
    anthropic = r.get("api_mode") == "anthropic_messages"
    cred = {"provider": "anthropic" if anthropic else "openai_compatible", "api_key": r["api_key"],
            "model": model, "base_url": r["base_url"]}
    try:
        return byo_ai.complete(cred, prompt, timeout=timeout)
    except byo_ai.ByoAIError as e:
        if "401" in str(e) or "403" in str(e):
            _credentials.pop(slug, None)  # key/OAuth có thể vừa đổi: lần sau phân giải lại
        raise HermesProviderError(f"{slug}/{model}: {e}")
