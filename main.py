import os
import json
import shutil
import re
import subprocess
import threading
from contextlib import asynccontextmanager
from typing import Dict, List, Optional
from fastapi import FastAPI, BackgroundTasks, Request, HTTPException, UploadFile, File, Form, Query, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from builder_core import deploy_app, delete_app, normalize_config_engine, BASE_WORKSPACE, K8S_NAMESPACE
from archive_builder_core import deploy_archive_app, deploy_archive_with_db, UPLOAD_DIR
from cicd_core import redeploy_app
from db_builder_core import deploy_app_with_db, deploy_fullstack_app, delete_app_db_resources
from monorepo_builder_core import deploy_monorepo_app
from hermes_verifier import verify_deployment, discover_workloads, load_report, revision_history
import builder_core
import docker_janitor
import package_limits
import ai_credentials
import app_scope
import dockerhub_cleanup
from fastapi.responses import JSONResponse
from security import require_api_key, require_upload_scope, UPLOAD_TOKEN_PATHS, MAX_UPLOAD_BYTES, validate_app_name, validate_repo_url, validate_domain, is_valid_domain, verify_github_signature, redact_secrets, safe_upload_filename
try:
    from cms_builder_core import deploy_cms_app
except Exception:
    deploy_cms_app = None
import requests

# Nạp router File Manager & Git an toàn
try:
    try:
        from file_manager_api import router as file_manager_router
    except ImportError:
        from file_manager_router import router as file_manager_router
except Exception as e:
    file_manager_router = None

# Nạp router Hermes Agent AI Debug an toàn (Bắt tất cả lỗi để không kéo sập API)
try:
    from hermes_agent_router import router as hermes_agent_router
except Exception as e:
    hermes_agent_router = None

# Nạp Hermes Butler (bot Telegram + giám sát tự động) an toàn, lỗi không kéo sập API
try:
    import telegram_api
except Exception as e:
    print(f"⚠️ Không nạp được Hermes Butler: {e}")
    telegram_api = None


_janitor_stop = threading.Event()


def _ensure_network_policies() -> None:
    import network_policy
    try:
        apps = list(json.load(open(CONFIG_DB_FILE, encoding="utf-8")).keys()) if os.path.exists(CONFIG_DB_FILE) else []
        result = network_policy.ensure_all(apps, K8S_NAMESPACE)
        builder_core.write_log("system", f"🔒 [MẠNG] NetworkPolicy: {result}")
    except Exception as e:
        builder_core.write_log("system", f"⚠️ [MẠNG] Không áp được NetworkPolicy: {e}")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Bot và giám sát chỉ chạy khi máy chủ có TELEGRAM_BOT_TOKEN
    if telegram_api:
        telegram_api.start_background_services()
    # Dọn Docker định kỳ và khi ổ đĩa sắp đầy (máy này build image cho mọi app)
    docker_janitor.start_background(_janitor_stop, builder_core.write_log)
    # Lưới an toàn: container không khai báo limits vẫn bị giới hạn (chạy nền, không chặn khởi động)
    if os.getenv("NAMESPACE_LIMIT_RANGE", "1") != "0":
        threading.Thread(target=package_limits.ensure_limit_range, args=(K8S_NAMESPACE,), daemon=True).start()
    # Cô lập mạng giữa các app: policy cho từng app trước, rồi mới bật chặn mặc định
    threading.Thread(target=_ensure_network_policies, daemon=True).start()
    yield
    _janitor_stop.set()
    if telegram_api:
        telegram_api.stop_background_services()


app = FastAPI(title="Vibe Hosting API", version="2.4.0", dependencies=[Depends(require_api_key)], lifespan=lifespan)


# Khai báo trước CORSMiddleware để CORS bọc ngoài: trình duyệt đọc được lỗi 413 thay vì báo lỗi mạng
@app.middleware("http")
async def limit_upload_size(request: Request, call_next):
    """Từ chối file nén quá lớn dựa vào Content-Length, trước khi đọc body"""
    if request.method == "POST" and request.url.path in UPLOAD_TOKEN_PATHS:
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > MAX_UPLOAD_BYTES:
            return JSONResponse(
                status_code=413,
                content={"detail": f"File tải lên vượt quá giới hạn {MAX_UPLOAD_BYTES // (1024 * 1024)} MB."},
            )
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://vibe.quyenlt.com"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

CONFIG_DB_FILE = "/opt/vibe-hosting/apps_config.json"
BACKUP_DIR = "/opt/vibe-hosting/backups"
LOG_DIR = "/opt/vibe-hosting/logs"
os.makedirs(BACKUP_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)

if file_manager_router:
    app.include_router(file_manager_router)

if hermes_agent_router:
    app.include_router(hermes_agent_router)

# Hermes Butler: API liên kết Telegram (bot và giám sát được khởi động trong lifespan)
if telegram_api:
    app.include_router(telegram_api.router)

# Key AI riêng của user (OpenAI / Anthropic / Gemini / OpenAI-compatible)
from ai_credentials_api import router as ai_credentials_router  # noqa: E402
app.include_router(ai_credentials_router)

@app.get("/api/ai-providers")
def get_ai_providers():
    """
    Trả về các AI Engine của hệ thống:
    - providers: engine viết cấu hình Nixpacks / K3s (Antigravity, Claude Code)
    - verifier : Hermes Agent kiểm tra tổng thể ở bước cuối pipeline
    """
    from builder_core import AGY_MODELS, CLAUDE_MODELS, HYDROGEN_MODELS, hermes_free_models
    return {
        "status": "success",
        "default": "agy",
        "providers": [
            {
                "id": "agy",
                "name": "Google Antigravity (Gemini 4 Neon)",
                "badge": "Khuyên dùng - Nhanh (5-15s)",
                "description": "Viết cấu hình Nixpacks & K3s bằng CLI trực tiếp trên VPS, tự động dự phòng 3 tầng Gemini 4 Neon (Low / Medium / High)",
                "models": AGY_MODELS
            },
            {
                "id": "hydrogen",
                "name": "Gemini 4 Hydrogen (Antigravity)",
                "badge": "Model mới - Mạnh",
                "description": "Dùng Gemini 4 Hydrogen qua Antigravity CLI trên VPS (Medium, dự phòng High/Low, rồi Gemini 4 Neon)",
                "models": HYDROGEN_MODELS
            },
            {
                "id": "claude",
                "name": "Claude Code (Anthropic Opus/Sonnet)",
                "badge": "Trí tuệ cao cấp (Opus 5.5)",
                "description": "Viết cấu hình Nixpacks & K3s bằng Claude Code CLI trên VPS với Opus 5.5, Sonnet 5.5, Haiku 5.5",
                "models": CLAUDE_MODELS
            }
        ],
        "verifier": {
            "id": "hermes",
            "name": "Hermes Agent (Open-Source LLMs)",
            "badge": "Kiểm tra sau triển khai",
            "description": "Tự động chạy ở bước cuối mỗi lần Deploy / CI-CD: kiểm tra Pod, sự kiện K3s và log để kết luận ứng dụng chạy ổn định hay lỗi ở mã nguồn / cấu hình K3s",
            "models": hermes_free_models()
        }
    }

@app.get("/api/open-source-templates")
def get_open_source_templates():
    """Trả về danh mục CMS và các ứng dụng mã nguồn mở hỗ trợ cài đặt Clean Database 1-click"""
    return {
        "status": "success",
        "templates": [
            {
                "id": "wordpress",
                "name": "WordPress (Official)",
                "category": "CMS & Blog",
                "default_repo": "https://github.com/WordPress/WordPress.git",
                "default_db": "mysql",
                "description": "Cài đặt WordPress nguyên bản từ GitHub chính thức, tự sinh 8 Salt keys, kích hoạt SSL Traefik reverse proxy và cấp phát MySQL trắng sạch.",
                "badge": "1-Click Setup"
            },
            {
                "id": "laravel",
                "name": "Laravel Starter",
                "category": "PHP Framework",
                "default_repo": "https://github.com/laravel/laravel.git",
                "default_db": "mysql",
                "description": "Khởi tạo Laravel sạch, tự động sao chép .env.example và tiêm cấu hình DB_HOST, DB_DATABASE, DB_USERNAME, APP_URL.",
                "badge": "Auto .env"
            },
            {
                "id": "ghost",
                "name": "Ghost CMS",
                "category": "Publishing Platform",
                "default_repo": "https://github.com/TryGhost/Ghost.git",
                "default_db": "mysql",
                "description": "Nền tảng blog xuất bản hiện đại viết bằng Node.js với MySQL.",
                "badge": "Node.js"
            },
            {
                "id": "custom",
                "name": "Custom Open-Source Repo",
                "category": "Tùy biến GitHub",
                "default_repo": "",
                "default_db": "mysql",
                "description": "Triển khai bất kỳ repository GitHub mã nguồn mở nào với Database trắng hoàn toàn (MySQL, PostgreSQL, MongoDB, MariaDB) không cần file backup.",
                "badge": "Clean DB"
            }
        ]
    }

def get_app_config(app_name: str) -> dict:
    if not os.path.exists(CONFIG_DB_FILE):
        return {"auto_cicd": True}
    with open(CONFIG_DB_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get(app_name, {"auto_cicd": True})

def save_app_config(app_name: str, config: dict):
    data = {}
    if os.path.exists(CONFIG_DB_FILE):
        with open(CONFIG_DB_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    current = data.get(app_name, {})
    current.update(config)
    data[app_name] = current
    with open(CONFIG_DB_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def resolve_github_owner_from_token(token: Optional[str]) -> Optional[str]:
    """Tự động xác thực Token với GitHub để lấy username chính chủ"""
    if not token or not token.strip():
        return None
    try:
        res = requests.get(
            "https://api.github.com/user",
            headers={"Authorization": f"token {token.strip()}"},
            timeout=8
        )
        if res.status_code == 200:
            return res.json().get("login")
    except Exception:
        pass
    return None

def prepare_repo_url(url: str, token: Optional[str]) -> str:
    if token and "github.com" in url and "@" not in url:
        return url.replace("https://", f"https://{token}@")
    return url

class DeployRequest(BaseModel):
    repo_url: str
    app_name: str
    app_domain: str
    github_token: Optional[str] = None
    ai_provider: Optional[str] = "agy"

class AppConfigUpdate(BaseModel):
    auto_cicd: bool

class SyncRepoRequest(BaseModel):
    github_token: Optional[str] = None
    be_repo_url: Optional[str] = None
    fe_repo_url: Optional[str] = None
    repo_url: Optional[str] = None

class RedeployRequest(BaseModel):
    branch: Optional[str] = "main"
    target_component: Optional[str] = None
    pull_git: Optional[bool] = True
    triggered_repo_url: Optional[str] = None

class MonorepoDeployRequest(BaseModel):
    repo_url: str
    app_name: str
    be_domain: str
    fe_domain: Optional[str] = None
    db_type: Optional[str] = "mysql"
    github_token: Optional[str] = None
    ai_provider: Optional[str] = "agy"

class OpenSourceDeployRequest(BaseModel):
    repo_url: str
    app_name: str
    app_domain: str
    db_type: Optional[str] = "mysql"
    github_token: Optional[str] = None
    ai_provider: Optional[str] = "agy"
    cms_type: Optional[str] = None

class RollbackRequest(BaseModel):
    component: Optional[str] = None  # "be", "fe", hoặc None (cho app single repo)
    revision: Optional[int] = 0      # Truyền 0 để tự động lùi về 1 phiên bản liền trước

@app.post("/api/deploy")
async def trigger_deploy(req: DeployRequest, background_tasks: BackgroundTasks):
    validate_app_name(req.app_name)
    req.app_domain = validate_domain(req.app_domain)
    validate_repo_url(req.repo_url)
    final_url = prepare_repo_url(req.repo_url, req.github_token)
    owner = resolve_github_owner_from_token(req.github_token)
    ai_engine = normalize_config_engine(req.ai_provider)
    require_ai_engine_owner(req.app_name, ai_engine)

    with open(f"{LOG_DIR}/{req.app_name}.log", "w", encoding="utf-8") as f:
        f.write(f"🚀 [INIT] Bắt đầu quy trình Deploy Web: {req.app_name} ({req.app_domain}) - AI: {ai_engine.upper()}...\n")
    
    save_app_config(req.app_name, {
        "auto_cicd": True,
        "repo_url": req.repo_url,
        "app_domain": req.app_domain,
        "primary_github_owner": owner,
        "has_token": bool(req.github_token),
        "ai_provider": ai_engine
    })
    background_tasks.add_task(deploy_app, final_url, req.app_name, req.app_domain, ai_engine)
    return {"status": "success", "message": f"Hệ thống đang tiến hành Deploy {req.app_name} (AI: {ai_engine.upper()})."}

@app.post("/api/deploy-open-source")
async def trigger_deploy_open_source(req: OpenSourceDeployRequest, background_tasks: BackgroundTasks):
    """
    API Triển khai CMS hoặc bất kỳ repo mã nguồn mở nào với Clean Database (DB Trắng)
    Không yêu cầu người dùng nạp file backup SQL.
    """
    validate_app_name(req.app_name)
    req.app_domain = validate_domain(req.app_domain)
    require_database_allowed(req.app_name, req.db_type or "mysql")
    target_repo = (req.repo_url or "").strip()
    cms_type = (req.cms_type or "").strip().lower()

    if not target_repo or target_repo.lower() in ["wordpress", "wp", "default"]:
        final_url = "https://github.com/WordPress/WordPress.git"
        detected_cms = "wordpress"
    else:
        validate_repo_url(target_repo)
        final_url = prepare_repo_url(target_repo, req.github_token)
        detected_cms = cms_type if cms_type else "custom"

    owner = resolve_github_owner_from_token(req.github_token)
    ai_engine = normalize_config_engine(req.ai_provider)
    require_ai_engine_owner(req.app_name, ai_engine)
    db_type = (req.db_type or "mysql").lower().strip()

    with open(f"{LOG_DIR}/{req.app_name}.log", "w", encoding="utf-8") as f:
        f.write(f"🚀 [INIT] Bắt đầu quy trình Deploy CMS/Open-Source ({detected_cms.upper()}): {req.app_name} ({req.app_domain}) - Clean DB ({db_type.upper()}) - AI: {ai_engine.upper()}...\n")

    save_app_config(req.app_name, {
        "auto_cicd": True,
        "deploy_type": "open_source_clean_db",
        "cms_type": detected_cms,
        "app_domain": req.app_domain,
        "repo_url": redact_secrets(final_url),
        "db_type": db_type,
        "primary_github_owner": owner,
        "has_token": bool(req.github_token),
        "ai_provider": ai_engine
    })

    if not deploy_cms_app:
        return {"status": "error", "message": "CMS Builder module chưa sẵn sàng hoặc bị thiếu trên máy chủ."}

    background_tasks.add_task(
        deploy_cms_app,
        final_url,
        req.app_name,
        req.app_domain,
        db_type,
        ai_engine,
        detected_cms
    )

    return {
        "status": "success",
        "message": f"Hệ thống đang tiến hành triển khai CMS/Mã nguồn mở {req.app_name} với Clean Database ({db_type.upper()}) (AI: {ai_engine.upper()})."
    }

@app.post("/api/deploy-with-db")
async def trigger_deploy_db(
    background_tasks: BackgroundTasks,
    repo_url: str = Form(...),
    app_name: str = Form(...),
    app_domain: str = Form(...),
    db_type: str = Form(...),
    github_token: Optional[str] = Form(None),
    backup_file: Optional[UploadFile] = File(None),
    ai_provider: Optional[str] = Form("agy")
):
    validate_app_name(app_name)
    app_domain = validate_domain(app_domain)
    require_database_allowed(app_name, db_type)
    validate_repo_url(repo_url)
    final_url = prepare_repo_url(repo_url, github_token)
    owner = resolve_github_owner_from_token(github_token)
    ai_engine = normalize_config_engine(ai_provider)
    require_ai_engine_owner(app_name, ai_engine)
    saved_backup_path = ""
    if backup_file and backup_file.filename:
        safe_filename = safe_upload_filename(backup_file.filename)
        saved_backup_path = f"{BACKUP_DIR}/{app_name}_{safe_filename}"
        try:
            with open(saved_backup_path, "wb") as buffer:
                shutil.copyfileobj(backup_file.file, buffer)
        except Exception as e:
            return {"status": "error", "message": f"Lỗi lưu file DB: {str(e)}"}
        finally:
            backup_file.file.close()

    with open(f"{LOG_DIR}/{app_name}.log", "w", encoding="utf-8") as f:
        f.write(f"🚀 [INIT] Bắt đầu quy trình Deploy có Database: {app_name} ({db_type.upper()}) - AI: {ai_engine.upper()}...\n")

    save_app_config(app_name, {
        "auto_cicd": True,
        "repo_url": repo_url,
        "app_domain": app_domain,
        "db_type": db_type,
        "primary_github_owner": owner,
        "has_token": bool(github_token),
        "ai_provider": ai_engine
    })
    background_tasks.add_task(deploy_app_with_db, final_url, app_name, app_domain, db_type, saved_backup_path, ai_engine)
    return {"status": "success", "message": f"Đã tiếp nhận yêu cầu cấp phát {db_type.upper()} cho {app_name} (AI: {ai_engine.upper()})."}

@app.post("/api/deploy-archive")
async def trigger_deploy_archive(
    request: Request,
    background_tasks: BackgroundTasks,
    archive_file: UploadFile = File(...),
    app_name: str = Form(...),
    app_domain: str = Form(...),
    ai_provider: Optional[str] = Form("agy")
):
    validate_app_name(app_name)
    app_domain = validate_domain(app_domain)
    require_upload_scope(request, app_name)
    safe_filename = safe_upload_filename(archive_file.filename)
    saved_archive_path = f"{UPLOAD_DIR}/{app_name}_{safe_filename}"
    ai_engine = normalize_config_engine(ai_provider)
    require_ai_engine_owner(app_name, ai_engine)
    try:
        with open(saved_archive_path, "wb") as buffer:
            shutil.copyfileobj(archive_file.file, buffer)
    except Exception as e:
        return {"status": "error", "message": f"Lỗi lưu file nén tải lên: {str(e)}"}
    finally:
        archive_file.file.close()

    with open(f"{LOG_DIR}/{app_name}.log", "w", encoding="utf-8") as f:
        f.write(f"🚀 [INIT] Bắt đầu quy trình Deploy từ file nén: {app_name} ({safe_filename}) - AI: {ai_engine.upper()}...\n")

    save_app_config(app_name, {
        "auto_cicd": False,
        "deploy_type": "archive",
        "archive_filename": safe_filename,
        "app_domain": app_domain,
        "ai_provider": ai_engine
    })

    background_tasks.add_task(deploy_archive_app, saved_archive_path, app_name, app_domain, ai_engine)
    return {
        "status": "success",
        "message": f"Hệ thống đã nhận file nén [{safe_filename}] và đang tiến hành giải nén & triển khai {app_name} (AI: {ai_engine.upper()})."
    }

@app.post("/api/deploy-archive-with-db")
async def trigger_deploy_archive_with_db(
    request: Request,
    background_tasks: BackgroundTasks,
    archive_file: UploadFile = File(...),
    app_name: str = Form(...),
    app_domain: str = Form(...),
    db_type: str = Form(...),
    backup_file: Optional[UploadFile] = File(None),
    ai_provider: Optional[str] = Form("agy")
):
    validate_app_name(app_name)
    app_domain = validate_domain(app_domain)
    require_database_allowed(app_name, db_type)
    require_upload_scope(request, app_name)
    safe_filename = safe_upload_filename(archive_file.filename)
    saved_archive_path = f"{UPLOAD_DIR}/{app_name}_{safe_filename}"
    ai_engine = normalize_config_engine(ai_provider)
    require_ai_engine_owner(app_name, ai_engine)
    try:
        with open(saved_archive_path, "wb") as buffer:
            shutil.copyfileobj(archive_file.file, buffer)
    except Exception as e:
        return {"status": "error", "message": f"Lỗi lưu file nén tải lên: {str(e)}"}
    finally:
        archive_file.file.close()

    saved_backup_path = ""
    if backup_file and backup_file.filename:
        safe_backup_name = safe_upload_filename(backup_file.filename)
        saved_backup_path = f"{BACKUP_DIR}/{app_name}_{safe_backup_name}"
        try:
            with open(saved_backup_path, "wb") as buffer:
                shutil.copyfileobj(backup_file.file, buffer)
        except Exception as e:
            return {"status": "error", "message": f"Lỗi lưu file DB backup: {str(e)}"}
        finally:
            backup_file.file.close()

    with open(f"{LOG_DIR}/{app_name}.log", "w", encoding="utf-8") as f:
        f.write(f"🚀 [INIT] Bắt đầu quy trình Deploy file nén có Database: {app_name} ({db_type.upper()}) - AI: {ai_engine.upper()}...\n")

    save_app_config(app_name, {
        "auto_cicd": False,
        "deploy_type": "archive_with_db",
        "db_type": db_type,
        "archive_filename": safe_filename,
        "app_domain": app_domain,
        "ai_provider": ai_engine
    })

    background_tasks.add_task(
        deploy_archive_with_db,
        saved_archive_path,
        app_name,
        app_domain,
        db_type,
        saved_backup_path,
        ai_engine
    )
    return {
        "status": "success",
        "message": f"Đã tiếp nhận file nén và yêu cầu cấp phát {db_type.upper()} cho {app_name} (AI: {ai_engine.upper()})."
    }

@app.post("/api/deploy-fullstack")
async def trigger_deploy_fullstack(
    background_tasks: BackgroundTasks,
    app_name: str = Form(...),
    be_repo_url: str = Form(...),
    be_domain: str = Form(...),
    fe_repo_url: str = Form(...),
    fe_domain: str = Form(...),
    db_type: str = Form(...),
    github_token: Optional[str] = Form(None),
    backup_file: Optional[UploadFile] = File(None),
    ai_provider: Optional[str] = Form("agy")
):
    validate_app_name(app_name)
    be_domain = validate_domain(be_domain, "be_domain")
    fe_domain = validate_domain(fe_domain, "fe_domain")
    require_database_allowed(app_name, db_type)
    validate_repo_url(be_repo_url)
    validate_repo_url(fe_repo_url)
    final_be_url = prepare_repo_url(be_repo_url, github_token)
    final_fe_url = prepare_repo_url(fe_repo_url, github_token)
    owner = resolve_github_owner_from_token(github_token)
    ai_engine = normalize_config_engine(ai_provider)
    require_ai_engine_owner(app_name, ai_engine)

    saved_backup_path = ""
    if backup_file and backup_file.filename:
        safe_filename = safe_upload_filename(backup_file.filename)
        saved_backup_path = f"{BACKUP_DIR}/{app_name}_{safe_filename}"
        try:
            with open(saved_backup_path, "wb") as buffer:
                shutil.copyfileobj(backup_file.file, buffer)
        except Exception as e:
            return {"status": "error", "message": f"Lỗi lưu file backup: {str(e)}"}
        finally:
            backup_file.file.close()

    with open(f"{LOG_DIR}/{app_name}.log", "w", encoding="utf-8") as f:
        f.write(f"🚀 [INIT] Đã tiếp nhận yêu cầu triển khai Fullstack (2 Repos): {app_name} - AI: {ai_engine.upper()}\n"
                f"   - Frontend: {fe_domain} ({fe_repo_url})\n"
                f"   - Backend : {be_domain} ({be_repo_url})\n"
                f"   - Database: {db_type.upper()}\n"
                f"---------------------------------------------------\n")

    save_app_config(app_name, {
        "auto_cicd": True,
        "be_repo_url": be_repo_url,
        "fe_repo_url": fe_repo_url,
        "be_domain": be_domain,
        "fe_domain": fe_domain,
        "db_type": db_type,
        "primary_github_owner": owner,
        "has_token": bool(github_token),
        "ai_provider": ai_engine
    })
    background_tasks.add_task(
        deploy_fullstack_app,
        app_name, final_be_url, be_domain, final_fe_url, fe_domain, db_type, saved_backup_path, ai_engine
    )
    return {
        "status": "success",
        "message": f"Bắt đầu khởi chạy cụm Fullstack {app_name} (FE: {fe_domain} | BE: {be_domain})."
    }

@app.post("/api/deploy-monorepo")
async def trigger_deploy_monorepo(req: MonorepoDeployRequest, background_tasks: BackgroundTasks):
    validate_app_name(req.app_name)
    req.be_domain = validate_domain(req.be_domain, "be_domain")
    req.fe_domain = validate_domain(req.fe_domain, "fe_domain", required=False) or None
    require_database_allowed(req.app_name, req.db_type)
    validate_repo_url(req.repo_url)
    final_url = prepare_repo_url(req.repo_url, req.github_token)
    owner = resolve_github_owner_from_token(req.github_token)

    ai_engine = normalize_config_engine(req.ai_provider)
    require_ai_engine_owner(req.app_name, ai_engine)
    with open(f"{LOG_DIR}/{req.app_name}.log", "w", encoding="utf-8") as f:
        f.write(f"🚀 [INIT] Tiếp nhận Monorepo Open Source: {req.app_name} (AI: {ai_engine.upper()})\n"
                f"   - Repository : {req.repo_url}\n"
                f"   - Backend API: {req.be_domain}\n"
                f"   - Frontend UI: {req.fe_domain if req.fe_domain else 'None'}\n"
                f"   - Database   : {req.db_type.upper()} (Auto-Schema / Empty)\n"
                f"   - AI Engine  : {ai_engine.upper()}\n"
                f"---------------------------------------------------\n")

    save_app_config(req.app_name, {
        "auto_cicd": True,
        "repo_url": req.repo_url,
        "be_domain": req.be_domain,
        "fe_domain": req.fe_domain or None,
        "primary_github_owner": owner,
        "has_token": bool(req.github_token),
        "ai_provider": ai_engine
    })
    background_tasks.add_task(
        deploy_monorepo_app,
        final_url, req.app_name, req.be_domain, req.fe_domain or "", req.db_type, ai_engine
    )
    return {
        "status": "success",
        "message": f"Đã tiếp nhận Monorepo {req.app_name} (AI: {ai_engine.upper()}). Hệ thống đang tự động nhận diện và triển khai."
    }

@app.post("/api/apps/{app_name}/sync-repo")
async def sync_app_repo(app_name: str, req: SyncRepoRequest):
    """API giúp giao diện Web đồng bộ hoặc đổi link repo mới bất kỳ lúc nào mà không cần chạm VPS"""
    owner = resolve_github_owner_from_token(req.github_token)
    updates = {}
    if owner:
        updates["primary_github_owner"] = owner
    if req.be_repo_url:
        updates["be_repo_url"] = validate_repo_url(req.be_repo_url)
    if req.fe_repo_url:
        updates["fe_repo_url"] = validate_repo_url(req.fe_repo_url)
    if req.repo_url:
        updates["repo_url"] = validate_repo_url(req.repo_url)

    save_app_config(app_name, updates)
    return {
        "status": "success",
        "message": f"Đã cập nhật cấu hình mã nguồn cho {app_name}",
        "config": get_app_config(app_name)
    }

def purge_app_workspace_and_configs(app_name: str):
    """
    Dọn dẹp triệt để 100% các biến thể thư mục Workspace, file cấu hình và logs:
    - Hỗ trợ Fullstack 2-repo: {app_name}-be, {app_name}-fe
    - Hỗ trợ Monorepo: {app_name}-monorepo
    - Hỗ trợ Single repo: {app_name}
    - Dọn dẹp apps_config.json và file log
    """
    # 1. Dọn dẹp tài nguyên Kubernetes và Database
    try:
        delete_app_db_resources(app_name)
    except Exception:
        pass

    try:
        delete_app(app_name)
    except Exception:
        pass

    # 2. Xóa sạch mọi thư mục Workspace liên quan
    candidate_dirs = [
        os.path.join(BASE_WORKSPACE, app_name),
        os.path.join(BASE_WORKSPACE, f"{app_name}-be"),
        os.path.join(BASE_WORKSPACE, f"{app_name}-fe"),
        os.path.join(BASE_WORKSPACE, f"{app_name}-monorepo"),
    ]

    for target_ws in candidate_dirs:
        if os.path.exists(target_ws):
            try:
                shutil.rmtree(target_ws, ignore_errors=True)
            except Exception:
                pass
            if os.path.exists(target_ws):
                subprocess.run(["rm", "-rf", target_ws], check=False)

    # 3. Xóa cấu hình của app trong apps_config.json
    try:
        if os.path.exists(CONFIG_DB_FILE):
            with open(CONFIG_DB_FILE, "r", encoding="utf-8") as f:
                cfg_data = json.load(f)
            # Gồm cả biến thể fullstack / monorepo, nếu sót lại sẽ khiến dọn rác Docker Hub tưởng app vẫn còn
            keys = [k for k in (app_name, f"{app_name}-be", f"{app_name}-fe", f"{app_name}-monorepo") if k in cfg_data]
            if keys:
                for k in keys:
                    del cfg_data[k]
                with open(CONFIG_DB_FILE, "w", encoding="utf-8") as f:
                    json.dump(cfg_data, f, indent=2, ensure_ascii=False)
    except Exception:
        pass

    # Giới hạn tài nguyên theo gói hosting của app
    try:
        package_limits.forget(app_name)
        ai_credentials.forget_app(app_name)
    except Exception:
        pass

    # 4. Xóa log build cũ để chuẩn bị môi trường sạch
    try:
        for log_path in (f"{LOG_DIR}/{app_name}.log", f"{LOG_DIR}/{app_name}.health.json", f"{LOG_DIR}/{app_name}.revisions.json"):
            if os.path.exists(log_path):
                os.remove(log_path)
    except Exception:
        pass

@app.delete("/api/apps/{app_name}")
async def remove_app(app_name: str, background_tasks: BackgroundTasks):
    background_tasks.add_task(purge_app_workspace_and_configs, app_name)
    return {
        "status": "success",
        "message": f"Hệ thống đang tiến hành dọn dẹp sạch toàn bộ tài nguyên (BE, FE, Database, Workspaces) của {app_name}."
    }

@app.get("/api/logs/{app_name}")
async def get_build_logs(app_name: str):
    log_path = f"{LOG_DIR}/{app_name}.log"
    if not os.path.exists(log_path):
        return {
            "status": "waiting",
            "logs": f"⏳ [INIT] Hệ thống đang chuẩn bị môi trường cho {app_name}..."
        }
    try:
        with open(log_path, "r", encoding="utf-8") as f:
            content = f.read()
        return {
            "status": "success",
            "logs": redact_secrets(content) if content.strip() else f"⏳ Đang khởi tạo tiến trình cho {app_name}..."
        }
    except Exception as e:
        return {"status": "waiting", "logs": f"⏳ Đang cập nhật log... ({str(e)})"}

@app.get("/api/pod-logs/{app_name}")
def get_pod_runtime_logs(app_name: str, component: Optional[str] = Query(None), lines: int = Query(200, ge=10, le=2000)):
    try:
        target_name = f"{app_name}-{component}" if component in ["be", "fe"] else app_name
        check_cmd = f"kubectl get pods -n {K8S_NAMESPACE} -l 'app in ({target_name}, {app_name})' -o jsonpath='{{.items[*].metadata.name}}'"
        pod_names = subprocess.check_output(check_cmd, shell=True, text=True).strip()

        if not pod_names:
            return {"status": "warning", "logs": "Chưa tìm thấy Pod đang chạy cho ứng dụng này."}

        target_pod = pod_names.split()[0]
        result = subprocess.run(["kubectl", "logs", target_pod, "-n", K8S_NAMESPACE, f"--tail={lines}"], capture_output=True, text=True)
        pod_output = result.stdout

        if not pod_output and result.stderr:
            prev_result = subprocess.run(["kubectl", "logs", target_pod, "-n", K8S_NAMESPACE, "--previous", f"--tail={lines}"], capture_output=True, text=True)
            pod_output = f"[LOG TỪ LẦN CRASH TRƯỚC ĐÓ]:\n{prev_result.stdout}" if prev_result.stdout else result.stderr

        return {
            "status": "success",
            "pod_name": target_pod,
            "logs": pod_output if pod_output else "Container đang chạy nhưng chưa sinh thêm log mới."
        }
    except Exception as e:
        return {"status": "error", "message": f"Không thể lấy log: {str(e)}"}

@app.get("/api/apps/{app_name}/config")
async def read_config(app_name: str):
    return {"status": "success", "data": get_app_config(app_name)}

def app_config_exists(app_name: str) -> bool:
    if not os.path.exists(CONFIG_DB_FILE):
        return False
    with open(CONFIG_DB_FILE, "r", encoding="utf-8") as f:
        return app_name in json.load(f)


@app.post("/api/apps/{app_name}/config")
async def update_config(app_name: str, req: AppConfigUpdate):
    # Chỉ sửa app đã triển khai: trước đây gọi với tên lạ là tự sinh một dòng cấu hình "ma"
    # (chỉ có auto_cicd), làm app đã xóa vẫn hiện trong danh sách của Hermes
    if not app_config_exists(app_name):
        raise HTTPException(status_code=404, detail=f"Không có ứng dụng {app_name} trên Vibe Core.")
    save_app_config(app_name, {"auto_cicd": req.auto_cicd})
    return {"status": "success", "message": f"Đã {'bật' if req.auto_cicd else 'tắt'} Auto CI/CD cho {app_name}"}

class UsageRequest(BaseModel):
    apps: List[str] = []
    include_nodes: bool = False


@app.post("/api/usage")
def get_usage(req: UsageRequest):
    """Tài nguyên đang dùng của các app (CPU, RAM, database, ổ tạm) cho trang Usage.
    Frontend chỉ gửi app của user đang đăng nhập (admin: mọi app, kèm tài nguyên node)"""
    import usage
    apps = []
    for a in req.apps[:200]:
        validate_app_name(a)
        apps.append(a)
    try:
        return usage.apps_usage(apps, include_nodes=req.include_nodes)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Không đọc được số liệu từ K3s: {str(e)[:200]}")


class DomainCheckRequest(BaseModel):
    domains: List[str] = []


@app.post("/api/domains/check")
def check_domains(req: DomainCheckRequest):
    """Gọi HTTPS tới các tên miền của user: mã trả về, thời gian phản hồi, số ngày còn lại của chứng chỉ"""
    from concurrent.futures import ThreadPoolExecutor
    from hermes_tools import probe_domain
    domains = []
    for d in req.domains[:50]:
        d = str(d).strip(" ").lower()
        if not is_valid_domain(d):
            raise HTTPException(status_code=400, detail=f"Tên miền không hợp lệ: {d[:80]}")
        if d not in domains:
            domains.append(d)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda d: probe_domain(d, timeout=8), domains))
    return {"status": "success", "results": results}


class AppOwner(BaseModel):
    user_id: str


@app.post("/api/apps/{app_name}/owner")
async def register_owner(app_name: str, req: AppOwner):
    """Frontend đăng ký chủ app trước mỗi lần triển khai: key AI riêng (byo:<id>) chỉ dùng được cho app
    khi key thuộc đúng chủ này. Không lấy user_id từ trình duyệt"""
    validate_app_name(app_name)
    if not req.user_id.strip():
        raise HTTPException(status_code=400, detail="Thiếu user_id.")
    ai_credentials.register_app_owner(app_name, req.user_id.strip())
    return {"status": "success"}


def require_ai_engine_owner(app_name: str, ai_engine: str) -> None:
    """Engine "byo:<id>" chỉ hợp lệ khi key thuộc chủ app đã đăng ký"""
    if not ai_credentials.is_byo(ai_engine):
        return
    try:
        ai_credentials.resolve(ai_engine, ai_credentials.app_owner(app_name))
    except ai_credentials.CredentialError as e:
        raise HTTPException(status_code=403, detail=str(e))


class AppResources(BaseModel):
    cpu: str          # tổng CPU đã phân bổ cho app
    memory: str       # tổng RAM đã phân bổ cho app
    db_storage: str = "1Gi"
    allow_database: bool = True
    parts: int = 1    # số workload của app (web/backend/frontend/database), chia đều CPU/RAM


@app.post("/api/apps/{app_name}/resources")
async def update_resources(app_name: str, req: AppResources):
    """Frontend gửi giới hạn của gói hosting trước mỗi lần triển khai và khi admin đổi gói của user.
    Lưu lại để mọi lần apply manifest sau đó đều bị ghi đè đúng giới hạn, và áp ngay cho app đang chạy"""
    validate_app_name(app_name)
    try:
        saved = package_limits.save_resources(app_name, req.model_dump())
    except package_limits.LimitsError as e:
        raise HTTPException(status_code=400, detail=str(e))
    updated = package_limits.apply_to_running(app_name, K8S_NAMESPACE, sorted(app_scope.workload_names(app_name)))
    return {"status": "success", "resources": saved, "updated": updated}


def require_database_allowed(app_name: str, db_type: Optional[str]) -> None:
    """Gói hosting không có database thì từ chối mọi luồng tạo database (kể cả upload file nén từ trình duyệt)"""
    if package_limits.wants_database(db_type) and not package_limits.database_allowed(app_name):
        raise HTTPException(status_code=403, detail="Gói hosting của bạn không bao gồm database.")


@app.post("/api/apps/{app_name}/redeploy")
async def manual_redeploy(
    app_name: str,
    background_tasks: BackgroundTasks,
    req: Optional[RedeployRequest] = None
):
    branch = req.branch if req and req.branch else "main"
    target_comp = req.target_component if req else None
    pull_git = req.pull_git if req and req.pull_git is not None else True
    triggered_url = req.triggered_repo_url if req else None

    background_tasks.add_task(
        redeploy_app,
        app_name=app_name,
        branch=branch,
        triggered_repo_url=triggered_url,
        pull_git=pull_git,
        target_component=target_comp
    )
    return {"status": "success", "message": f"Đã kích hoạt Rebuild cho {app_name} (Nhánh: {branch})."}

@app.post("/api/webhooks/github/{app_name}")
async def github_webhook(app_name: str, request: Request, background_tasks: BackgroundTasks):
    body = await request.body()
    if not verify_github_signature(body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=401, detail="Chữ ký Webhook không hợp lệ")

    try:
        payload = json.loads(body)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    app_config = get_app_config(app_name)
    if not app_config.get("auto_cicd", True):
        return {"status": "ignored", "message": "Auto CI/CD đang tắt."}

    if "commits" in payload or "ref" in payload:
        ref = payload.get("ref") or "refs/heads/main"
        if not ref.startswith("refs/heads/"):
            return {"status": "ignored", "message": "Chỉ build lại khi push lên nhánh, bỏ qua tag."}
        branch = ref[len("refs/heads/"):]

        # Trích xuất URL của kho lưu trữ vừa push để CI/CD nhận diện đúng component cần build
        repo_info = payload.get("repository", {})
        triggered_repo_url = repo_info.get("clone_url") or repo_info.get("html_url") or ""

        background_tasks.add_task(redeploy_app, app_name, branch, triggered_repo_url)
        return {"status": "success", "message": f"CI/CD Pipeline đã kích hoạt cho [{app_name}]"}

    return {"status": "ignored", "message": "Không có push code mới."}

@app.get("/api/apps/{app_name}/health-report")
def get_health_report(app_name: str):
    """Báo cáo kiểm tra tổng thể gần nhất của Hermes Verifier"""
    report = load_report(app_name)
    if not report:
        return {"status": "none", "message": f"Chưa có báo cáo kiểm tra cho {app_name}."}
    return {"status": "success", "report": report}


@app.post("/api/apps/{app_name}/verify")
def trigger_health_check(app_name: str, background_tasks: BackgroundTasks):
    """Yêu cầu Hermes kiểm tra lại ứng dụng đang chạy (không ghi vào log build, xem kết quả qua /health-report)"""
    workloads = discover_workloads(app_name)
    if not workloads:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy Deployment/StatefulSet nào của {app_name} trên K3s.")
    background_tasks.add_task(verify_deployment, app_name, workloads)
    return {"status": "success", "message": f"Hermes đang kiểm tra {len(workloads)} workload của {app_name}.", "workloads": workloads}


class DockerHubCleanupRequest(BaseModel):
    repos: List[str] = []
    tags: Dict[str, List[str]] = {}


@app.get("/api/dockerhub/cleanup")
def preview_dockerhub_cleanup():
    """Xem trước các repo mồ côi và tag cũ trên Docker Hub sẽ bị xóa (không xóa gì)"""
    try:
        return {"status": "success", "plan": dockerhub_cleanup.build_plan()}
    except dockerhub_cleanup.CleanupError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/dockerhub/cleanup")
def run_dockerhub_cleanup(payload: DockerHubCleanupRequest):
    """Xóa các mục đã chọn từ bản xem trước; mục không còn trong kế hoạch hiện tại sẽ bị từ chối"""
    try:
        return {"status": "success", "result": dockerhub_cleanup.execute(payload.repos, payload.tags)}
    except dockerhub_cleanup.CleanupError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.get("/api/apps/{app_name}/history")
def get_app_rollout_history(app_name: str, component: Optional[str] = Query(None)):
    """Lịch sử các phiên bản Deploy (ReplicaSet) kèm trạng thái thật: đang chạy / lỗi / đang khởi động / bản cũ"""
    target_deploy = f"{app_name}-{component}" if component in ["be", "fe"] else app_name
    history = revision_history(app_name, target_deploy)
    if history is None:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy Deployment '{target_deploy}' hoặc chưa có lịch sử.")
    return {
        "status": "success",
        "app_name": app_name,
        "target": target_deploy,
        "history": history
    }

@app.post("/api/apps/{app_name}/rollback")
def trigger_app_rollback(app_name: str, req: RollbackRequest):
    """API Kích hoạt Rollback về phiên bản cũ"""
    target_deploy = f"{app_name}-{req.component}" if req.component in ["be", "fe"] else app_name
    
    try:
        # Lệnh rollback. Nếu revision = 0, K8s tự lùi về bản gần nhất.
        if req.revision and req.revision > 0:
            rollback_cmd = f"kubectl rollout undo deployment/{target_deploy} --to-revision={req.revision} -n {K8S_NAMESPACE}"
            msg = f"Đã khôi phục {target_deploy} về Phiên bản {req.revision}!"
        else:
            rollback_cmd = f"kubectl rollout undo deployment/{target_deploy} -n {K8S_NAMESPACE}"
            msg = f"Đã khôi phục {target_deploy} về phiên bản ổn định ngay trước đó!"

        # Chạy lệnh
        result = subprocess.run(rollback_cmd, shell=True, capture_output=True, text=True)
        
        if result.returncode == 0:
            return {"status": "success", "message": msg, "output": result.stdout.strip()}
        else:
            return {"status": "error", "message": f"Rollback thất bại: {result.stderr.strip()}"}

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi hệ thống khi rollback: {str(e)}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8080, reload=True)
