import hashlib
import hmac
import json
import subprocess

import pytest

import main
import security


class Recorder:
    """Thay thế các hàm chạy nền (deploy/redeploy) để không đụng tới git/docker/kubectl"""

    def __init__(self):
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))


@pytest.fixture
def rec(monkeypatch):
    recorders = {}
    for name in ("deploy_app", "deploy_app_with_db", "deploy_fullstack_app", "deploy_monorepo_app",
                 "deploy_archive_app", "deploy_archive_with_db", "deploy_cms_app", "redeploy_app",
                 "purge_app_workspace_and_configs"):
        r = Recorder()
        monkeypatch.setattr(main, name, r)
        recorders[name] = r
    return recorders


# ---------- Xác thực ----------

def test_missing_api_key_is_rejected(paths):
    from fastapi.testclient import TestClient
    with TestClient(main.app) as c:
        assert c.get("/api/ai-providers").status_code == 401
        assert c.get("/api/ai-providers", headers={"X-API-Key": "wrong"}).status_code == 401


def test_server_without_api_key_returns_503(paths, monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(security, "VIBE_API_KEY", "")
    with TestClient(main.app) as c:
        assert c.get("/api/ai-providers", headers={"X-API-Key": ""}).status_code == 503


def test_valid_api_key(client):
    res = client.get("/api/ai-providers")
    assert res.status_code == 200
    body = res.json()
    assert [p["id"] for p in body["providers"]] == ["agy", "hydrogen", "claude"]
    assert body["verifier"]["id"] == "hermes"


@pytest.mark.parametrize("raw,expected", [("hermes", "agy"), (None, "agy"), (" Claude-Code ", "claude"), ("AGY", "agy")])
def test_config_engine_is_agy_or_claude(client, rec, raw, expected):
    payload = {"repo_url": "https://github.com/u/r", "app_name": "shop", "app_domain": "a.com"}
    if raw is not None:
        payload["ai_provider"] = raw
    client.post("/api/deploy", json=payload)
    assert rec["deploy_app"].calls[0][0][3] == expected


def test_invalid_app_name_in_path_rejected(client):
    assert client.get("/api/logs/Bad_Name").status_code == 400
    assert client.get("/api/apps/a;id/config").status_code == 400


# ---------- Deploy ----------

def test_deploy_schedules_build_and_saves_config(client, rec, no_github, paths):
    res = client.post("/api/deploy", json={
        "repo_url": "https://github.com/u/shop.git",
        "app_name": "shop",
        "app_domain": "shop.example.com",
        "github_token": "ghp_abcdefghijklmnopqrstuvwxyz",
        "ai_provider": " Claude ",
    })
    assert res.status_code == 200, res.text
    args, _ = rec["deploy_app"].calls[0]
    assert args == ("https://ghp_abcdefghijklmnopqrstuvwxyz@github.com/u/shop.git", "shop", "shop.example.com", "claude")

    cfg = json.loads(paths.config.read_text())["shop"]
    assert cfg["repo_url"] == "https://github.com/u/shop.git"
    assert cfg["primary_github_owner"] == "tester"
    assert cfg["has_token"] is True
    assert "ghp_" not in paths.config.read_text()
    assert (paths.logs / "shop.log").exists()


@pytest.mark.parametrize("payload", [
    {"repo_url": "http://github.com/u/r", "app_name": "shop", "app_domain": "a.com"},
    {"repo_url": "https://github.com/u/r", "app_name": "Shop!", "app_domain": "a.com"},
])
def test_deploy_rejects_invalid_input(client, rec, payload):
    assert client.post("/api/deploy", json=payload).status_code == 400
    assert rec["deploy_app"].calls == []


# ---------- D1: app_domain được ghép vào Ingress YAML nên phải là hostname hợp lệ ----------

BAD_DOMAINS = [
    "a.com\n---\nkind: ClusterRoleBinding",   # chèn thêm tài liệu YAML
    "a.com\n",                                 # xuống dòng ở cuối
    "shop example.com",                        # khoảng trắng
    "shop.example.com/admin",                  # dấu gạch chéo
    "shop.example.com:8080",                   # dấu hai chấm
    "{host: evil.com}",                        # đoạn YAML dạng flow
    "'shop.example.com'",                      # dấu nháy
    "-shop.example.com",                       # nhãn bắt đầu bằng '-'
    "shop-.example.com",                       # nhãn kết thúc bằng '-'
    "shop..example.com",                       # nhãn rỗng
    "shop_1.example.com",                      # gạch dưới
    "*.example.com",                           # wildcard
    "localhost",                               # không có đuôi tên miền
    "shop.example.123",                        # đuôi toàn số
    "a" * 64 + ".example.com",                 # nhãn dài hơn 63 ký tự
    "",                                        # rỗng
]
GOOD_DOMAINS = [
    ("shop.vibe.quyenlt.com", "shop.vibe.quyenlt.com"),
    ("api-shop.vibe.quyenlt.com", "api-shop.vibe.quyenlt.com"),
    ("  Shop.Example.COM ", "shop.example.com"),   # bỏ khoảng trắng hai đầu và đưa về chữ thường
    ("a.io", "a.io"),
    ("x1.y2.example.vn", "x1.y2.example.vn"),
]


@pytest.mark.parametrize("value", BAD_DOMAINS)
def test_validate_domain_rejects_malicious_values(value):
    assert security.is_valid_domain(value) is False
    with pytest.raises(main.HTTPException) as e:
        security.validate_domain(value)
    assert e.value.status_code == 400


@pytest.mark.parametrize("value,expected", GOOD_DOMAINS)
def test_validate_domain_accepts_and_normalizes(value, expected):
    assert security.validate_domain(value) == expected


def test_optional_domain_may_be_empty():
    assert security.validate_domain("", "fe_domain", required=False) == ""
    assert security.validate_domain(None, "fe_domain", required=False) == ""


@pytest.mark.parametrize("value", BAD_DOMAINS)
def test_deploy_rejects_malformed_domain(client, rec, value):
    res = client.post("/api/deploy", json={"repo_url": "https://github.com/u/r", "app_name": "shop", "app_domain": value})
    assert res.status_code == 400
    assert rec["deploy_app"].calls == []


def test_every_deploy_endpoint_rejects_yaml_injection(client, rec):
    bad = "a.com\n---\nkind: ClusterRoleBinding"
    zip_file = {"archive_file": ("src.zip", b"PK\x03\x04", "application/zip")}
    cases = [
        ("/api/deploy-open-source", {"json": {"repo_url": "", "app_name": "blog", "app_domain": bad}}),
        ("/api/deploy-with-db", {"data": {"repo_url": "https://github.com/u/r", "app_name": "dbapp",
                                          "app_domain": bad, "db_type": "mysql"}}),
        ("/api/deploy-archive", {"data": {"app_name": "zipapp", "app_domain": bad}, "files": zip_file}),
        ("/api/deploy-archive-with-db", {"data": {"app_name": "zipdb", "app_domain": bad, "db_type": "mysql"},
                                         "files": zip_file}),
        ("/api/deploy-fullstack", {"data": {"app_name": "fs", "be_repo_url": "https://github.com/u/b", "be_domain": bad,
                                            "fe_repo_url": "https://github.com/u/f", "fe_domain": "fs.example.com",
                                            "db_type": "mysql"}}),
        ("/api/deploy-fullstack", {"data": {"app_name": "fs", "be_repo_url": "https://github.com/u/b",
                                            "be_domain": "api-fs.example.com", "fe_repo_url": "https://github.com/u/f",
                                            "fe_domain": bad, "db_type": "mysql"}}),
        ("/api/deploy-monorepo", {"json": {"repo_url": "https://github.com/u/m", "app_name": "mono", "be_domain": bad}}),
        ("/api/deploy-monorepo", {"json": {"repo_url": "https://github.com/u/m", "app_name": "mono",
                                           "be_domain": "api.mono.com", "fe_domain": bad}}),
    ]
    for url, kwargs in cases:
        res = client.post(url, **kwargs)
        assert res.status_code == 400, (url, res.status_code, res.text)
    assert all(r.calls == [] for r in rec.values())


def test_deploy_stores_normalized_domain(client, rec, no_github, paths):
    res = client.post("/api/deploy", json={"repo_url": "https://github.com/u/r", "app_name": "shop",
                                           "app_domain": " Shop.Example.com "})
    assert res.status_code == 200, res.text
    assert rec["deploy_app"].calls[0][0][2] == "shop.example.com"
    assert json.loads(paths.config.read_text())["shop"]["app_domain"] == "shop.example.com"


def test_domain_check_rejects_trailing_newline(client):
    assert client.post("/api/domains/check", json={"domains": ["a.com\n"]}).status_code == 400


def test_deploy_open_source_defaults_to_wordpress(client, rec, no_github, paths):
    res = client.post("/api/deploy-open-source", json={
        "repo_url": "", "app_name": "blog", "app_domain": "blog.example.com",
    })
    assert res.status_code == 200
    args, _ = rec["deploy_cms_app"].calls[0]
    assert args[0] == "https://github.com/WordPress/WordPress.git"
    assert args[5] == "wordpress"


def test_deploy_archive_sanitizes_upload_name(client, rec, paths):
    res = client.post(
        "/api/deploy-archive",
        data={"app_name": "zipapp", "app_domain": "z.example.com"},
        files={"archive_file": ("../../evil name.zip", b"PK\x03\x04", "application/zip")},
    )
    assert res.status_code == 200, res.text
    saved = paths.uploads / "zipapp_evil_name.zip"
    assert saved.read_bytes() == b"PK\x03\x04"
    args, _ = rec["deploy_archive_app"].calls[0]
    assert args[0] == str(saved)


def _archive_upload(c, app_name="zipapp", headers=None):
    return c.post(
        "/api/deploy-archive",
        data={"app_name": app_name, "app_domain": "z.example.com"},
        files={"archive_file": ("src.zip", b"PK\x03\x04", "application/zip")},
        headers=headers or {},
    )


def test_archive_upload_with_browser_token(paths, rec):
    """Trình duyệt upload thẳng bằng token ngắn hạn, không có API Key"""
    from fastapi.testclient import TestClient
    token = security.create_upload_token("zipapp")
    with TestClient(main.app) as c:
        assert _archive_upload(c, headers={"X-Upload-Token": token}).status_code == 200
        # Token gắn với app_name: không dùng để deploy app khác
        assert _archive_upload(c, app_name="other", headers={"X-Upload-Token": token}).status_code == 403
    assert len(rec["deploy_archive_app"].calls) == 1


def _flip_last_char(token: str) -> str:
    """Đổi ký tự cuối sang ký tự KHÁC (thay cứng bằng "0" sẽ không đổi gì khi ký tự cuối vốn là "0")"""
    return token[:-1] + ("1" if token[-1] == "0" else "0")


@pytest.mark.parametrize("token_of", [
    lambda: security.create_upload_token("zipapp", ttl=-5),           # hết hạn
    lambda: security.create_upload_token("zipapp", ttl=24 * 3600),    # hạn quá dài
    lambda: _flip_last_char(security.create_upload_token("zipapp")),  # sai chữ ký
    lambda: "zipapp.9999999999",                                      # sai định dạng
])
def test_archive_upload_rejects_bad_token(paths, rec, token_of):
    from fastapi.testclient import TestClient
    with TestClient(main.app) as c:
        assert _archive_upload(c, headers={"X-Upload-Token": token_of()}).status_code == 401
    assert rec["deploy_archive_app"].calls == []


def test_upload_token_only_works_on_archive_endpoints(paths):
    from fastapi.testclient import TestClient
    token = security.create_upload_token("zipapp")
    with TestClient(main.app) as c:
        assert c.get("/api/ai-providers", headers={"X-Upload-Token": token}).status_code == 401


def test_archive_upload_too_large_is_rejected_before_reading(client, rec, monkeypatch):
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 10)
    res = _archive_upload(client)
    assert res.status_code == 413
    assert rec["deploy_archive_app"].calls == []


def test_deploy_with_db_saves_backup(client, rec, no_github, paths):
    res = client.post(
        "/api/deploy-with-db",
        data={"repo_url": "https://github.com/u/r", "app_name": "dbapp",
              "app_domain": "d.example.com", "db_type": "mysql"},
        files={"backup_file": ("dump.sql", b"CREATE TABLE t(id int);", "application/sql")},
    )
    assert res.status_code == 200, res.text
    assert (paths.backups / "dbapp_dump.sql").exists()
    args, _ = rec["deploy_app_with_db"].calls[0]
    assert args[3] == "mysql" and args[4].endswith("dbapp_dump.sql")


# ---------- Logs / config ----------

def test_logs_waiting_when_missing(client):
    assert client.get("/api/logs/nothing").json()["status"] == "waiting"


def test_logs_are_redacted(client, paths):
    (paths.logs / "shop.log").write_text("git clone https://ghp_abcdefghijklmnopqrstuvwxyz@github.com/u/r\n")
    logs = client.get("/api/logs/shop").json()["logs"]
    assert "ghp_" not in logs and "***@github.com" in logs


def test_toggle_auto_cicd(client, paths):
    main.save_app_config("shop", {"repo_url": "https://github.com/u/shop.git"})
    assert client.post("/api/apps/shop/config", json={"auto_cicd": False}).status_code == 200
    assert client.get("/api/apps/shop/config").json()["data"]["auto_cicd"] is False


def test_toggle_auto_cicd_does_not_create_ghost_app(client, paths):
    """Bật/tắt CI/CD cho app chưa triển khai (hoặc đã xóa) không được tạo dòng cấu hình mới"""
    assert client.post("/api/apps/ghost/config", json={"auto_cicd": False}).status_code == 404
    assert not main.app_config_exists("ghost")


def test_delete_schedules_purge(client, rec):
    assert client.delete("/api/apps/shop").status_code == 200
    assert rec["purge_app_workspace_and_configs"].calls == [(("shop",), {})]


def test_manual_redeploy_defaults(client, rec):
    assert client.post("/api/apps/shop/redeploy").status_code == 200
    _, kwargs = rec["redeploy_app"].calls[0]
    assert kwargs == {"app_name": "shop", "branch": "main", "triggered_repo_url": None,
                      "pull_git": True, "target_component": None}


# ---------- Webhook ----------

HOOK_SECRET = "hook"


@pytest.fixture
def hook_secret(monkeypatch):
    monkeypatch.setattr(security, "GITHUB_WEBHOOK_SECRET", HOOK_SECRET)


def _push(client, body: dict, secret: str = HOOK_SECRET):
    raw = json.dumps(body).encode()
    headers = {"Content-Type": "application/json", "X-API-Key": ""}
    if secret:
        headers["X-Hub-Signature-256"] = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post("/api/webhooks/github/shop", content=raw, headers=headers)


PUSH = {"ref": "refs/heads/main", "repository": {"clone_url": "https://github.com/u/shop.git"}}


def test_webhook_requires_valid_signature(client, rec, monkeypatch):
    monkeypatch.setattr(security, "GITHUB_WEBHOOK_SECRET", "hook")
    assert _push(client, PUSH, secret="").status_code == 401
    assert _push(client, PUSH, secret="wrong").status_code == 401
    assert rec["redeploy_app"].calls == []

    res = _push(client, PUSH, secret="hook")
    assert res.status_code == 200 and res.json()["status"] == "success"
    args, _ = rec["redeploy_app"].calls[0]
    assert args == ("shop", "main", "https://github.com/u/shop.git")


def test_webhook_rejected_when_secret_not_configured(client, rec):
    assert _push(client, PUSH).status_code == 401
    assert rec["redeploy_app"].calls == []


def test_webhook_ignored_when_auto_cicd_off(client, rec, hook_secret):
    main.save_app_config("shop", {"auto_cicd": False})
    assert _push(client, PUSH).json()["status"] == "ignored"
    assert rec["redeploy_app"].calls == []


def test_webhook_rejects_bad_json(client, rec, hook_secret):
    sig = "sha256=" + hmac.new(HOOK_SECRET.encode(), b"not json", hashlib.sha256).hexdigest()
    res = client.post("/api/webhooks/github/shop", content=b"not json",
                      headers={"X-API-Key": "", "X-Hub-Signature-256": sig})
    assert res.status_code == 400


def test_webhook_branch_with_slash(client, rec, hook_secret):
    _push(client, {**PUSH, "ref": "refs/heads/feature/login"})
    args, _ = rec["redeploy_app"].calls[0]
    assert args[1] == "feature/login"


def test_webhook_ignores_tag_push(client, rec, hook_secret):
    _push(client, {**PUSH, "ref": "refs/tags/v1.0"})
    assert rec["redeploy_app"].calls == []


# ---------- Rollback / history (giả lập kubectl) ----------

def test_rollback_builds_expected_command(client, monkeypatch):
    seen = []

    def fake_run(cmd, **kwargs):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="rolled back", stderr="")

    monkeypatch.setattr(main.subprocess, "run", fake_run)
    res = client.post("/api/apps/shop/rollback", json={"component": "be", "revision": 3})
    assert res.json()["status"] == "success"
    assert seen[0] == "kubectl rollout undo deployment/shop-be --to-revision=3 -n default"


def rs(revision, ready, desired=1, hash_="h", created="2026-10-30T10:00:00Z", image="tobi1008/shop:latest"):
    return {
        "metadata": {"annotations": {"deployment.kubernetes.io/revision": str(revision)},
                     "labels": {"pod-template-hash": hash_}, "creationTimestamp": created},
        "spec": {"replicas": desired, "template": {"spec": {"containers": [{"image": image}]}}},
        "status": {"readyReplicas": ready},
    }


def deployment(revision, ready=1):
    return {"metadata": {"annotations": {"deployment.kubernetes.io/revision": str(revision)}},
            "spec": {"replicas": 1, "selector": {"matchLabels": {"app": "shop"}}},
            "status": {"readyReplicas": ready}}


def test_history_uses_real_replicasets(client, kube):
    kube.workloads = {"deployment/shop": deployment(2)}
    kube.replicasets = [rs(1, 0, desired=0, hash_="a", created="2026-10-29T08:00:00Z"),
                        rs(2, 1, hash_="b", created="2026-10-30T09:00:00Z", image="tobi1008/shop:1761800000")]
    history = client.get("/api/apps/shop/history").json()["history"]
    assert [(h["revision"], h["state"], h["is_current"]) for h in history] == [(2, "running", True), (1, "previous", False)]
    assert history[0]["created_at"] == "2026-10-30T09:00:00Z"
    assert history[0]["image"] == "tobi1008/shop:1761800000"


def test_history_current_revision_crashing_is_failed(client, kube):
    kube.workloads = {"deployment/shop": deployment(2, ready=0)}
    kube.replicasets = [rs(1, 0, desired=0, hash_="a"), rs(2, 0, hash_="b")]
    crashing = {"metadata": {"name": "shop-b-1", "labels": {"pod-template-hash": "b"}},
                "status": {"phase": "Running", "containerStatuses": [
                    {"name": "shop", "ready": False, "restartCount": 3, "state": {"waiting": {"reason": "CrashLoopBackOff"}}}]}}
    kube.pods = {"app=shop": [crashing]}
    history = client.get("/api/apps/shop/history").json()["history"]
    assert history[0]["state"] == "failed"


def test_history_marks_revision_hermes_found_failed(client, kube, paths):
    # Revision 2 từng deploy lỗi (Hermes ghi nhận), sau đó đã rollback về bản 3 (= nội dung bản 1)
    (paths.logs / "shop.revisions.json").write_text(json.dumps(
        {"deployment/shop": {"2": {"ready": False, "status": "code_error"}}}))
    kube.workloads = {"deployment/shop": deployment(3)}
    kube.replicasets = [rs(2, 0, desired=0, hash_="b"), rs(3, 1, hash_="a")]
    history = client.get("/api/apps/shop/history").json()["history"]
    assert [(h["revision"], h["state"]) for h in history] == [(3, "running"), (2, "failed")]


def test_history_starting_pod_is_not_running(client, kube):
    kube.workloads = {"deployment/shop": deployment(1, ready=0)}
    kube.replicasets = [rs(1, 0, hash_="a")]
    assert client.get("/api/apps/shop/history").json()["history"][0]["state"] == "starting"


def test_history_missing_deployment_404(client, kube):
    kube.workloads = {"deployment/shop": None}
    assert client.get("/api/apps/shop/history").status_code == 404


# ---------- Hermes Verifier endpoints ----------

def test_health_report_none_then_available(client, paths):
    assert client.get("/api/apps/shop/health-report").json()["status"] == "none"
    (paths.logs / "shop.health.json").write_text(json.dumps({"status": "healthy", "ready": True}))
    assert client.get("/api/apps/shop/health-report").json()["report"]["status"] == "healthy"


def test_verify_endpoint_discovers_workloads(client, kube, paths):
    kube.workloads = {"deployment.apps/shop": {}, "statefulset.apps/shop-db": {}, "deployment.apps/other": {}}
    res = client.post("/api/apps/shop/verify")
    assert res.json()["workloads"] == ["statefulset/shop-db", "deployment/shop"]


def test_verify_endpoint_404_without_workloads(client):
    assert client.post("/api/apps/shop/verify").status_code == 404


def test_purge_deletes_dockerhub_repos_and_all_config_variants(paths, monkeypatch):
    import builder_core
    paths.config.write_text(json.dumps({"shop": {}, "shop-be": {}, "shop-fe": {}, "shop-monorepo": {}, "other": {}}))
    deleted = []
    monkeypatch.setattr(main, "delete_app_db_resources", lambda name: None)
    monkeypatch.setattr(builder_core.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 0, "", ""))
    monkeypatch.setattr(builder_core, "delete_dockerhub_repos", lambda app, repos: deleted.append((app, repos)))
    main.purge_app_workspace_and_configs("shop")
    assert deleted == [("shop", ["shop", "shop-be", "shop-fe"])]
    assert json.loads(paths.config.read_text()) == {"other": {}}
