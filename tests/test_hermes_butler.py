"""
Kiểm thử Hermes Butler (bot Telegram), bộ công cụ, liên kết tài khoản và Hermes Monitor.
Không gọi Telegram, frontend hay LLM thật: các điểm gọi ra ngoài đều được giả lập.
"""

import json
import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

import hermes_butler
import hermes_monitor
import hermes_prefs
import hermes_tools
import main
import telegram_client
import telegram_links
import user_directory
from conftest import API_KEY

DIRECTORY = {
    "users": {
        "u-alice": {"id": "u-alice", "username": "alice", "role": "user"},
        "u-bob": {"id": "u-bob", "username": "bob", "role": "user"},
        "u-admin": {"id": "u-admin", "username": "admin", "role": "admin"},
    },
    "projects": [
        {"app_name": "shop", "userId": "u-alice"},
        {"app_name": "blog", "userId": "u-bob"},
    ],
}


class SyncExecutor:
    def submit(self, fn, *args, **kwargs):
        fn(*args, **kwargs)


@pytest.fixture
def env(tmp_path, monkeypatch, paths):
    """Liên kết lưu ở thư mục tạm, danh bạ người dùng giả, tin Telegram gửi vào danh sách `sent`"""
    monkeypatch.setattr(telegram_links, "LINKS_FILE", str(tmp_path / "links.json"))
    monkeypatch.setattr(hermes_monitor, "STATE_FILE", str(tmp_path / "monitor.json"))
    monkeypatch.setattr(telegram_client, "CONFIG_FILE", str(tmp_path / "telegram_config.json"))
    monkeypatch.setattr(telegram_client, "STATUS_FILE", str(tmp_path / "butler_status.json"))
    monkeypatch.setattr(user_directory, "get_directory", lambda force=False: DIRECTORY)
    monkeypatch.setattr(hermes_tools, "all_app_names", lambda: ["blog", "shop"])
    monkeypatch.setattr(hermes_tools, "app_domains", lambda app: [f"{app}.vibe.quyenlt.com"])
    sent = []
    monkeypatch.setattr(telegram_client, "send_message",
                        lambda chat_id, text, reply_markup=None: sent.append((chat_id, text, reply_markup)))
    monkeypatch.setattr(telegram_client, "send_chat_action", lambda *a, **k: None)
    monkeypatch.setattr(telegram_client, "answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(telegram_client, "clear_keyboard", lambda *a, **k: None)
    monkeypatch.setattr(telegram_client, "set_my_commands", lambda *a, **k: None)
    hermes_butler._approvals.clear()
    bot = hermes_butler.Butler()
    bot.executor = SyncExecutor()
    bot.watchers = SyncExecutor()
    return {"sent": sent, "bot": bot, "tmp": tmp_path}


def link(chat_id: int, user_id: str) -> None:
    code = telegram_links.create_link_code(user_id, user_id)["code"]
    assert telegram_links.consume_link_code(code, chat_id, "tg")


def private_message(chat_id: int, text: str) -> dict:
    return {"chat": {"id": chat_id, "type": "private"}, "from": {"username": "tg"}, "text": text}


# ─────────────────────────── Liên kết tài khoản ───────────────────────────

def test_link_code_is_single_use(env):
    code = telegram_links.create_link_code("u-alice", "alice")["code"]
    assert telegram_links.consume_link_code(code, 111, "alice_tg")["user_id"] == "u-alice"
    assert telegram_links.consume_link_code(code, 222, "other") is None
    assert telegram_links.get_link(111)["user_id"] == "u-alice"
    assert telegram_links.get_link(222) is None


def test_link_code_expires(env, monkeypatch):
    code = telegram_links.create_link_code("u-alice")["code"]
    real_time = time.time
    monkeypatch.setattr(telegram_links.time, "time", lambda: real_time() + telegram_links.LINK_CODE_TTL + 1)
    assert telegram_links.consume_link_code(code, 111) is None


def test_new_code_invalidates_previous_code(env):
    old = telegram_links.create_link_code("u-alice")["code"]
    new = telegram_links.create_link_code("u-alice")["code"]
    assert telegram_links.consume_link_code(old, 111) is None
    assert telegram_links.consume_link_code(new, 111) is not None


def test_unlink_user_removes_all_chats(env):
    link(111, "u-alice")
    link(112, "u-alice")
    link(222, "u-bob")
    assert telegram_links.unlink_user("u-alice") == 2
    assert telegram_links.chats_for_user("u-alice") == []
    assert telegram_links.chats_for_user("u-bob") == [222]


# ─────────────────────────── Quyền sở hữu ───────────────────────────

def test_owner_can_access_own_app_and_components(env):
    assert user_directory.can_access("u-alice", "shop")
    assert user_directory.can_access("u-alice", "shop-be")
    assert not user_directory.can_access("u-alice", "blog")


def test_admin_can_access_every_app(env):
    assert user_directory.can_access("u-admin", "blog")
    assert hermes_tools.visible_apps("u-admin") == ["blog", "shop"]
    assert hermes_tools.visible_apps("u-alice") == ["shop"]


def test_unknown_user_has_no_access(env):
    assert not user_directory.can_access("u-ghost", "shop")


def test_directory_down_means_no_access(env, monkeypatch):
    def down(force=False):
        raise user_directory.DirectoryUnavailable("frontend lỗi")
    monkeypatch.setattr(user_directory, "get_directory", down)
    assert not user_directory.can_access("u-admin", "shop")


def test_directory_fetch_retries_transient_5xx(monkeypatch):
    calls = []

    class Resp:
        def __init__(self, code):
            self.status_code = code

        def json(self):
            return {"users": [{"id": "u1"}], "projects": [{"app_name": "shop", "userId": "u1"}]}
    codes = [500, 503, 200]
    monkeypatch.setenv("VIBE_API_KEY", "k")
    monkeypatch.setattr(user_directory, "RETRY_DELAY", 0)
    monkeypatch.setattr(user_directory.requests, "get", lambda *a, **k: calls.append(1) or Resp(codes.pop(0)))
    assert user_directory._fetch()["projects"][0]["app_name"] == "shop" and len(calls) == 3
    codes[:] = [500, 500, 500]
    with pytest.raises(user_directory.DirectoryUnavailable, match="HTTP 500 \\(đã thử 3 lần\\)"):
        user_directory._fetch()
    codes[:] = [401]
    with pytest.raises(user_directory.DirectoryUnavailable, match="HTTP 401"):
        user_directory._fetch()


@pytest.mark.parametrize("app", ["blog", "../etc", "Shop App", "", None])
def test_check_access_rejects_foreign_or_invalid_app(env, app):
    with pytest.raises(hermes_tools.ToolError):
        hermes_tools.check_access("u-alice", app)


# ─────────────────────────── Vòng lặp tác tử ───────────────────────────

def scripted_llm(*responses):
    queue = list(responses)
    prompts = []

    def llm(prompt):
        prompts.append(prompt)
        return queue.pop(0)
    llm.prompts = prompts
    return llm


def test_parse_decision_handles_fences_and_plain_text():
    assert hermes_butler.parse_decision('```json\n{"tool": "app_status", "args": {"app": "shop"}}\n```')["tool"] == "app_status"
    assert hermes_butler.parse_decision("App đang chạy bình thường.") == {"reply": "App đang chạy bình thường."}
    assert hermes_butler.parse_decision('{"tool": "list_apps"}')["args"] == {}


def test_agent_runs_read_tool_then_replies(env, monkeypatch):
    calls = []
    monkeypatch.setitem(hermes_tools.TOOLS["app_status"], "fn", lambda uid, args: calls.append(args) or "shop: 0/1 Ready, CrashLoopBackOff")
    llm = scripted_llm('{"tool": "app_status", "args": {"app": "shop"}}', '{"reply": "shop đang crash."}')
    result = hermes_butler.run_agent(111, "u-alice", [], "shop sao rồi?", llm=llm)
    assert result == {"reply": "shop đang crash.", "approvals": []}
    assert calls == [{"app": "shop"}]
    assert "CrashLoopBackOff" in llm.prompts[1]


def test_agent_never_executes_mutating_tool_directly(env, monkeypatch):
    executed = []
    monkeypatch.setitem(hermes_tools.TOOLS["restart_app"], "fn", lambda uid, args: executed.append(args) or "ok")
    llm = scripted_llm('{"tool": "restart_app", "args": {"app": "shop"}, "reason": "Pod treo."}')
    result = hermes_butler.run_agent(111, "u-alice", [], "khởi động lại shop", llm=llm)
    assert executed == []
    assert len(result["approvals"]) == 1
    assert result["approvals"][0]["tool"] == "restart_app"
    assert "Pod treo." in result["reply"]


def test_agent_cannot_request_action_on_foreign_app(env):
    llm = scripted_llm('{"tool": "restart_app", "args": {"app": "blog"}}', '{"reply": "Bạn không có quyền với blog."}')
    result = hermes_butler.run_agent(111, "u-alice", [], "restart blog", llm=llm)
    assert result["approvals"] == []
    assert "không có quyền" in llm.prompts[1]


def test_agent_reports_unknown_tool_back_to_llm(env):
    llm = scripted_llm('{"tool": "rm_rf", "args": {}}', '{"reply": "Xin lỗi."}')
    result = hermes_butler.run_agent(111, "u-alice", [], "xóa hết", llm=llm)
    assert result["reply"] == "Xin lỗi."
    assert "không có công cụ này" in llm.prompts[1]


def test_agent_stops_after_max_steps(env, monkeypatch):
    monkeypatch.setitem(hermes_tools.TOOLS["list_apps"], "fn", lambda uid, args: "shop")
    llm = scripted_llm(*['{"tool": "list_apps", "args": {}}'] * hermes_butler.MAX_STEPS)
    result = hermes_butler.run_agent(111, "u-alice", [], "?", llm=llm)
    assert "chưa đi đến kết luận" in result["reply"]
    assert len(llm.prompts) == hermes_butler.MAX_STEPS


def test_agent_handles_llm_outage(env):
    def broken(prompt):
        raise Exception("Tất cả các Model Hermes đều không phản hồi")
    result = hermes_butler.run_agent(111, "u-alice", [], "hello", llm=broken)
    assert "không phản hồi" in result["reply"]


def test_diagnose_turns_each_action_into_an_approval(env, monkeypatch):
    monkeypatch.setattr(hermes_tools, "diagnose", lambda uid, args: {
        "app": "shop", "diagnosis": "Thiếu DB_HOST", "root_cause": "DB_CONFIG",
        "actions": [{"action_type": "set_env", "env_vars": {"DB_HOST": "shop-db-svc"}, "description": "Bơm DB_HOST"},
                    {"action_type": "restart_deployment", "target": "shop", "description": "Khởi động lại"}],
    })
    llm = scripted_llm('{"tool": "diagnose", "args": {"app": "shop"}}')
    result = hermes_butler.run_agent(111, "u-alice", [], "shop lỗi DB", llm=llm)
    assert [a["tool"] for a in result["approvals"]] == ["apply_fix", "apply_fix"]
    assert "Thiếu DB_HOST" in result["reply"]
    # Giá trị thường được hiện để người duyệt biết mình duyệt gì
    assert "DB_HOST=shop-db-svc" in result["approvals"][0]["description"]


# ─────────────────────────── Bot: tin nhắn và nút duyệt ───────────────────────────

def test_unlinked_chat_gets_instructions(env):
    env["bot"].handle_message(private_message(999, "app của tôi sao rồi"))
    assert env["sent"][-1][1] == hermes_butler.NOT_LINKED_TEXT


def test_group_chat_is_ignored(env):
    env["bot"].handle_message({"chat": {"id": -5, "type": "group"}, "text": "/start abc"})
    assert env["sent"] == []


def test_start_with_code_links_chat(env):
    code = telegram_links.create_link_code("u-alice", "alice")["code"]
    env["bot"].handle_message(private_message(111, f"/start {code}"))
    assert telegram_links.get_link(111)["user_id"] == "u-alice"
    assert "Đã liên kết" in env["sent"][-1][1]


def test_start_with_bad_code(env):
    env["bot"].handle_message(private_message(111, "/start saima"))
    assert telegram_links.get_link(111) is None
    assert "không đúng hoặc đã hết hạn" in env["sent"][-1][1]


def test_status_command_runs_tool_for_owner_only(env, monkeypatch):
    link(111, "u-alice")
    monkeypatch.setattr(hermes_tools.hermes_verifier, "discover_workloads", lambda app: [])
    env["bot"].handle_message(private_message(111, "/status shop"))
    assert "Không có Deployment" in env["sent"][-1][1]
    env["bot"].handle_message(private_message(111, "/status blog"))
    assert "không có quyền" in env["sent"][-1][1]


def callback(chat_id: int, data: str) -> dict:
    return {"id": "cb1", "data": data, "message": {"message_id": 7, "chat": {"id": chat_id}}}


def test_approve_executes_action_once(env, monkeypatch):
    link(111, "u-alice")
    executed = []
    monkeypatch.setitem(hermes_tools.TOOLS["restart_app"], "fn", lambda uid, args: executed.append((uid, args)) or "Đã khởi động lại shop.")
    approval = hermes_butler.create_approval(111, "u-alice", "restart_app", {"app": "shop"})
    env["bot"].handle_callback(callback(111, f"ap:{approval['id']}"))
    env["bot"].handle_callback(callback(111, f"ap:{approval['id']}"))
    assert executed == [("u-alice", {"app": "shop"})]
    assert "không còn hiệu lực" in env["sent"][-1][1]


def test_other_chat_cannot_approve(env, monkeypatch):
    link(111, "u-alice")
    link(222, "u-bob")
    executed = []
    monkeypatch.setitem(hermes_tools.TOOLS["restart_app"], "fn", lambda uid, args: executed.append(args) or "ok")
    approval = hermes_butler.create_approval(111, "u-alice", "restart_app", {"app": "shop"})
    env["bot"].handle_callback(callback(222, f"ap:{approval['id']}"))
    assert executed == []
    assert "không phải người nhận" in env["sent"][-1][1]


def test_reject_does_not_execute(env, monkeypatch):
    link(111, "u-alice")
    executed = []
    monkeypatch.setitem(hermes_tools.TOOLS["restart_app"], "fn", lambda uid, args: executed.append(args) or "ok")
    approval = hermes_butler.create_approval(111, "u-alice", "restart_app", {"app": "shop"})
    env["bot"].handle_callback(callback(111, f"rj:{approval['id']}"))
    assert executed == []
    assert "Đã bỏ qua" in env["sent"][-1][1]


def test_approval_rechecks_ownership_at_execution(env, monkeypatch):
    """Quyền bị thu hồi sau khi đề xuất ⇒ bấm Duyệt cũng không thực thi"""
    link(111, "u-alice")
    approval = hermes_butler.create_approval(111, "u-alice", "restart_app", {"app": "shop"})
    no_projects = {"users": DIRECTORY["users"], "projects": []}
    monkeypatch.setattr(user_directory, "get_directory", lambda force=False: no_projects)
    env["bot"].handle_callback(callback(111, f"ap:{approval['id']}"))
    assert "không có quyền" in env["sent"][-1][1]


def test_expired_approval_is_rejected(env, monkeypatch):
    link(111, "u-alice")
    approval = hermes_butler.create_approval(111, "u-alice", "restart_app", {"app": "shop"})
    approval["created_at"] -= hermes_butler.APPROVAL_TTL + 1
    env["bot"].handle_callback(callback(111, f"ap:{approval['id']}"))
    assert "quá 30 phút" in env["sent"][-1][1]


def test_apply_fix_cannot_be_called_by_llm():
    assert hermes_tools.get_tool("apply_fix") is None
    assert hermes_tools.get_tool("apply_fix", include_internal=True) is not None


def test_split_long_message():
    parts = telegram_client.split_message("dòng\n" * 2000, limit=500)
    assert len(parts) > 1
    assert all(len(p) <= 520 for p in parts)
    assert parts[-1].endswith(f"({len(parts)}/{len(parts)})")


# ─────────────────────────── /model: chọn model của Hermes gateway ───────────────────────────

CATALOG = {"all": ["stepfun/step-3.7-flash:free", "acme/chat-mini:free", "z-ai/glm-5.4"],
           "free": ["stepfun/step-3.7-flash:free", "acme/chat-mini:free"]}


PROVIDERS = [
    {"slug": "nous", "name": "Nous Portal", "models": ["stepfun/step-3.7-flash:free", "z-ai/glm-5.4"], "total": 2},
    {"slug": "anthropic", "name": "Anthropic", "models": [f"claude-{i}" for i in range(10)], "total": 10},
]


@pytest.fixture
def picker(env, monkeypatch):
    link(111, "u-alice")
    monkeypatch.setattr(hermes_butler.builder_core, "hermes_catalog", lambda force=False: CATALOG)
    monkeypatch.setattr(hermes_butler.hermes_providers, "list_providers", lambda force=False: PROVIDERS)
    edits = []
    monkeypatch.setattr(telegram_client, "edit_message",
                        lambda chat_id, message_id, text, reply_markup=None: edits.append((text, reply_markup)))
    return edits


def buttons(markup):
    return [b for row in markup["inline_keyboard"] for b in row]


def test_model_picker_like_hermes_cli(env, picker):
    """/model hiện nhà cung cấp như Hermes CLI, chọn nhà cung cấp rồi chọn model (có phân trang)"""
    env["bot"].handle_message(private_message(111, "/model"))
    _, text, markup = env["sent"][-1]
    assert text.startswith("⚙ Model Picker") and "tự động" in text
    assert [b["text"] for b in buttons(markup)][:2] == ["Nous Portal (2 models)", "Anthropic (10 models)"]
    env["bot"].handle_callback(callback(111, "hp:1"))
    text, markup = picker[-1]
    labels = [b["callback_data"] for b in buttons(markup)]
    assert "trang 1/2" in text and labels[:8] == [f"hs:1:{i}" for i in range(8)] and "hg:1:1" in labels
    env["bot"].handle_callback(callback(111, "hg:1:1"))
    assert [b["callback_data"] for b in buttons(picker[-1][1])][:2] == ["hs:1:8", "hs:1:9"]
    env["bot"].handle_callback(callback(111, "hs:1:9"))
    assert hermes_prefs.get_hermes_provider("u-alice") == "anthropic" and hermes_prefs.get_hermes_model("u-alice") == "claude-9"
    assert hermes_prefs.provider_for("u-alice") == "hermes:anthropic"
    assert "claude-9 on Anthropic" in picker[-1][0]
    env["bot"].handle_message(private_message(111, "/model"))
    assert "Anthropic (10 models)  ← đang dùng" in [b["text"] for b in buttons(env["sent"][-1][2])]


def test_model_command_with_name_and_auto(env, picker):
    hermes_prefs.set_engine("u-alice", "claude")
    env["bot"].handle_message(private_message(111, "/model claude-3"))
    assert hermes_prefs.get_engine("u-alice") == "hermes" and hermes_prefs.get_hermes_provider("u-alice") == "anthropic"
    env["bot"].handle_message(private_message(111, "/model z-ai/glm-5.4"))
    assert hermes_prefs.get_hermes_provider("u-alice") == "nous" and hermes_prefs.provider_for("u-alice") is None
    assert "trả phí" in env["sent"][-1][1]
    env["bot"].handle_message(private_message(111, "/model glm-9"))
    assert "không có model 'glm-9'" in env["sent"][-1][1] and hermes_prefs.get_hermes_model("u-alice") == "z-ai/glm-5.4"
    env["bot"].handle_message(private_message(111, "/model auto"))
    assert hermes_prefs.get_hermes_model("u-alice") is None and hermes_prefs.get_hermes_provider("u-alice") is None


def test_model_menu_falls_back_to_gateway_when_hermes_unreadable(env, monkeypatch):
    link(111, "u-alice")
    monkeypatch.setattr(hermes_butler.builder_core, "hermes_catalog", lambda force=False: CATALOG)

    def broken(force=False):
        raise hermes_butler.hermes_providers.HermesProviderError("không tìm thấy Python của Hermes")
    monkeypatch.setattr(hermes_butler.hermes_providers, "list_providers", broken)
    env["bot"].handle_message(private_message(111, "/model"))
    _, text, markup = env["sent"][-1]
    assert "2 model miễn phí" in text and [b["callback_data"] for b in buttons(markup)] == ["hm:auto", "hm:0", "hm:1"]
    env["bot"].handle_callback(callback(111, "hm:1"))
    assert hermes_prefs.get_hermes_model("u-alice") == "acme/chat-mini:free"


def test_provider_model_is_used_for_chat(env, monkeypatch):
    calls = []
    monkeypatch.setattr(hermes_butler.builder_core, "call_ai_prompt",
                        lambda prompt, **kw: calls.append((kw["ai_provider"], kw["preferred_model"])) or "{}")
    hermes_prefs.set_hermes_model("u-alice", "claude-9", "anthropic")
    hermes_butler.llm_for("u-alice")("xin chào")
    assert calls == [("hermes:anthropic", "claude-9")]


def test_chosen_hermes_model_is_used_for_chat(env, monkeypatch):
    calls = []
    monkeypatch.setattr(hermes_butler.builder_core, "run_hermes_prompt",
                        lambda prompt, **kw: calls.append(kw["preferred_model"]) or '{"reply": "ok"}')
    hermes_prefs.set_hermes_model("u-alice", "acme/chat-mini:free")
    hermes_butler.llm_for("u-alice")("xin chào")
    hermes_prefs.set_hermes_model("u-alice", None)
    hermes_butler.llm_for("u-alice")("xin chào")
    assert calls == ["acme/chat-mini:free", None]


# ─────────────────────────── Hermes Monitor ───────────────────────────

def test_alert_only_after_consecutive_failures_and_once(env):
    mon = hermes_monitor.Monitor()
    bad = {"level": "bad", "detail": "deployment/shop: CrashLoopBackOff"}
    assert mon.update_check("shop", "pod:deployment/shop", bad) == []
    events = mon.update_check("shop", "pod:deployment/shop", bad)
    assert [e["type"] for e in events] == ["alert"]
    assert mon.update_check("shop", "pod:deployment/shop", bad) == []
    events = mon.update_check("shop", "pod:deployment/shop", {"level": "ok", "detail": "1/1 Ready"})
    assert [e["type"] for e in events] == ["recovered"]


def test_single_failure_then_recovery_is_silent(env):
    mon = hermes_monitor.Monitor()
    mon.update_check("shop", "http:shop", {"level": "bad", "detail": "HTTP 502"})
    assert mon.update_check("shop", "http:shop", {"level": "ok", "detail": "HTTP 200"}) == []


def test_restart_increase_is_reported(env):
    mon = hermes_monitor.Monitor()
    mon.update_check("shop", "pod:deployment/shop", {"level": "ok", "detail": "1/1 Ready", "restarts": 1})
    events = mon.update_check("shop", "pod:deployment/shop", {"level": "ok", "detail": "1/1 Ready", "restarts": 3})
    assert events[0]["type"] == "restart"
    assert "2 lần" in events[0]["detail"]


def test_evaluate_workload_levels():
    crashing = {"workload": "deployment/shop", "found": True, "replicas": 1, "ready_replicas": 0,
                "pods": [{"phase": "Running", "containers": [{"ready": False, "state": "waiting", "reason": "CrashLoopBackOff", "restarts": 4}]}]}
    starting = {"workload": "deployment/shop", "found": True, "replicas": 1, "ready_replicas": 0,
                "pods": [{"phase": "Pending", "containers": [{"ready": False, "state": "waiting", "reason": "ContainerCreating", "restarts": 0}]}]}
    healthy = {"workload": "deployment/shop", "found": True, "replicas": 1, "ready_replicas": 1,
               "pods": [{"phase": "Running", "containers": [{"ready": True, "state": "running", "restarts": 0}]}]}
    assert hermes_monitor.evaluate_workload(crashing)["level"] == "bad"
    assert hermes_monitor.evaluate_workload(starting)["level"] == "warn"
    assert hermes_monitor.evaluate_workload(healthy)["level"] == "ok"


def test_alert_recipients_owner_only_vps_admin_only(env):
    link(111, "u-alice")
    link(222, "u-bob")
    link(333, "u-admin")
    assert hermes_monitor.Monitor.recipients("shop") == [111]
    assert hermes_monitor.Monitor.recipients("blog") == [222]
    assert hermes_monitor.Monitor.recipients("vps") == [333]
    # App không có chủ trên web: báo admin để dọn
    assert hermes_monitor.Monitor.recipients("ghost") == [333]


def test_notify_sends_diagnose_button_for_app_alerts(env):
    link(111, "u-alice")
    mon = hermes_monitor.Monitor()
    mon.notify([{"type": "alert", "scope": "shop", "level": "bad", "detail": "HTTP 502"}])
    chat_id, text, markup = env["sent"][-1]
    assert chat_id == 111 and "HTTP 502" in text
    assert markup["inline_keyboard"][0][0]["callback_data"] == "dg:shop"


def test_alert_is_retried_when_recipients_unknown(env, monkeypatch):
    """Frontend lỗi lúc gửi: cảnh báo không được mất, lượt sau phải báo lại"""
    link(111, "u-alice")
    mon = hermes_monitor.Monitor()
    bad = {"level": "bad", "detail": "https://shop.example.com: không phân giải được tên miền"}
    mon.update_check("shop", "http:shop", bad)
    events = mon.update_check("shop", "http:shop", bad)

    def down(force=False):
        raise user_directory.DirectoryUnavailable("Frontend trả về HTTP 500")
    working = user_directory.get_directory
    monkeypatch.setattr(user_directory, "get_directory", down)
    assert mon.notify(events) == events and env["sent"] == []
    monkeypatch.setattr(user_directory, "get_directory", working)
    events = mon.update_check("shop", "http:shop", bad)
    assert [e["type"] for e in events] == ["alert"]
    assert mon.notify(events) == [] and env["sent"][-1][0] == 111
    assert mon.update_check("shop", "http:shop", bad) == []  # đã gửi được thì không báo lặp


def test_recovery_is_retried_when_send_fails(env, monkeypatch):
    link(111, "u-alice")
    mon = hermes_monitor.Monitor()
    bad, ok = {"level": "bad", "detail": "HTTP 502"}, {"level": "ok", "detail": "HTTP 200"}
    mon.update_check("shop", "http:shop", bad)
    mon.notify(mon.update_check("shop", "http:shop", bad))
    events = mon.update_check("shop", "http:shop", ok)

    def boom(*a, **k):
        raise RuntimeError("Telegram lỗi")
    working = hermes_monitor.tg.send_message
    monkeypatch.setattr(hermes_monitor.tg, "send_message", boom)
    assert mon.notify(events) == events
    monkeypatch.setattr(hermes_monitor.tg, "send_message", working)
    events = mon.update_check("shop", "http:shop", ok)
    assert [e["type"] for e in events] == ["recovered"]


def test_alert_without_linked_owner_is_not_retried(env):
    mon = hermes_monitor.Monitor()
    bad = {"level": "bad", "detail": "HTTP 502"}
    mon.update_check("shop", "http:shop", bad)
    assert mon.notify(mon.update_check("shop", "http:shop", bad)) == []
    assert mon.update_check("shop", "http:shop", bad) == []


def test_check_once_skips_app_being_deployed(env, monkeypatch):
    checked = []
    monkeypatch.setattr(hermes_monitor, "recently_deploying", lambda app: app == "shop")
    monkeypatch.setattr(hermes_monitor, "check_app", lambda app: checked.append(app) or {})
    monkeypatch.setattr(hermes_monitor, "check_manager_node", lambda: {})
    monkeypatch.setattr(hermes_monitor, "check_k3s_nodes", lambda: {})
    hermes_monitor.Monitor().check_once()
    assert checked == ["blog"]


def test_daily_report_once_per_day(env):
    link(111, "u-alice")
    mon = hermes_monitor.Monitor()
    morning = datetime(2026, 11, 27, 8, 5, tzinfo=hermes_monitor.TZ)
    assert not mon.daily_report_due(datetime(2026, 11, 27, 7, 0, tzinfo=hermes_monitor.TZ))
    assert mon.daily_report_due(morning)
    mon.state["daily_sent"] = {"111": "2026-11-27"}
    assert not mon.daily_report_due(morning)


def test_daily_report_retries_chat_that_failed(env, monkeypatch):
    """Sáng 03/12 frontend trả HTTP 500 nên báo cáo không gửi được và bị bỏ luôn cả ngày"""
    link(111, "u-alice")
    link(222, "u-bob")
    mon = hermes_monitor.Monitor()
    real = mon.daily_report_for

    def flaky(user_id):
        if user_id == "u-bob":
            raise user_directory.DirectoryUnavailable("Frontend trả về HTTP 500")
        return real(user_id)
    monkeypatch.setattr(mon, "daily_report_for", flaky)
    mon.send_daily_reports()
    assert [m[0] for m in env["sent"]] == [111]
    assert mon.daily_report_due(datetime.now(hermes_monitor.TZ).replace(hour=9))
    monkeypatch.setattr(mon, "daily_report_for", real)
    mon.send_daily_reports()
    assert [m[0] for m in env["sent"]] == [111, 222]  # chỉ gửi lại cho chat bị lỗi
    assert not mon.daily_report_due(datetime.now(hermes_monitor.TZ).replace(hour=9))


def test_daily_report_content_per_user(env):
    mon = hermes_monitor.Monitor()
    mon.latest = {"shop": {"pod:deployment/shop": {"level": "bad", "detail": "deployment/shop: CrashLoopBackOff"}},
                  "blog": {"pod:deployment/blog": {"level": "ok", "detail": "1/1 Ready"}},
                  "vps": {"vps:manager:disk": {"level": "ok", "detail": "Nút quản lý – ổ đĩa 40%"}}}
    alice = mon.daily_report_for("u-alice")
    assert "🔴 shop" in alice and "blog" not in alice and "ổ đĩa" not in alice
    admin = mon.daily_report_for("u-admin")
    assert "shop" not in admin and "blog" not in admin and "ổ đĩa 40%" in admin
    assert "0 ứng dụng" in admin


# ─────────────────────────── API liên kết ───────────────────────────

@pytest.fixture
def client():
    return TestClient(main.app)


def test_link_code_api_requires_bot_configured(env, client, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    res = client.post("/api/telegram/link-code", json={"user_id": "u-alice"}, headers={"X-API-Key": API_KEY})
    assert res.status_code == 503


def test_link_code_api_returns_deep_link(env, client, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:fake")
    monkeypatch.setenv("TELEGRAM_BOT_USERNAME", "vibe_hermes_bot")
    res = client.post("/api/telegram/link-code", json={"user_id": "u-alice", "username": "alice"}, headers={"X-API-Key": API_KEY})
    body = res.json()
    assert res.status_code == 200
    assert body["link"] == f"https://t.me/vibe_hermes_bot?start={body['code']}"
    status = client.get("/api/telegram/status", params={"user_id": "u-alice"}, headers={"X-API-Key": API_KEY}).json()
    assert status["linked"] is False


def test_link_api_requires_api_key(env, client):
    assert client.get("/api/telegram/status", params={"user_id": "u-alice"}).status_code == 401


def test_unlink_api(env, client):
    link(111, "u-alice")
    res = client.delete("/api/telegram/link", params={"user_id": "u-alice"}, headers={"X-API-Key": API_KEY})
    assert res.json()["removed"] == 1
    assert telegram_links.get_link(111) is None


GOOD_TOKEN = "123456789:AAH" + "x" * 32


def test_config_rejects_malformed_token(env, client, monkeypatch):
    called = []
    monkeypatch.setattr(telegram_client, "get_me", lambda token=None: called.append(token))
    res = client.put("/api/telegram/config", json={"token": "abc"}, headers={"X-API-Key": API_KEY})
    assert res.status_code == 400 and called == []


def test_config_rejects_token_telegram_refuses(env, client, monkeypatch):
    def refuse(token=None):
        raise RuntimeError(f"Telegram getMe lỗi: Unauthorized (url .../bot{token}/getMe)")
    monkeypatch.setattr(telegram_client, "get_me", refuse)
    res = client.put("/api/telegram/config", json={"token": GOOD_TOKEN}, headers={"X-API-Key": API_KEY})
    assert res.status_code == 400
    assert GOOD_TOKEN not in res.text
    assert not (env["tmp"] / "telegram_config.json").exists()


def test_config_saves_valid_token_and_masks_it(env, client, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_BOT_USERNAME", raising=False)
    monkeypatch.setattr(telegram_client, "get_me",
                        lambda token=None: {"is_bot": True, "username": "vibe_hermes_bot"})
    res = client.put("/api/telegram/config", json={"token": f"  {GOOD_TOKEN} "}, headers={"X-API-Key": API_KEY})
    body = res.json()
    assert res.status_code == 200
    assert body["configured"] and body["source"] == "web" and body["bot_username"] == "vibe_hermes_bot"
    assert GOOD_TOKEN not in res.text and body["token_hint"].startswith("123456789:AAH…")
    assert telegram_client.bot_token() == GOOD_TOKEN
    assert oct((env["tmp"] / "telegram_config.json").stat().st_mode & 0o777) == "0o600"

    link_res = client.post("/api/telegram/link-code", json={"user_id": "u-alice"}, headers={"X-API-Key": API_KEY})
    assert link_res.json()["link"].startswith("https://t.me/vibe_hermes_bot?start=")

    res = client.delete("/api/telegram/config", headers={"X-API-Key": API_KEY})
    assert res.json()["removed"] is True and res.json()["configured"] is False


def test_web_token_takes_priority_over_env(env, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "111:env")
    assert telegram_client.token_source() == "env"
    telegram_client.save_config(GOOD_TOKEN, "web_bot")
    assert telegram_client.bot_token() == GOOD_TOKEN and telegram_client.token_source() == "web"


def test_runtime_status_goes_stale(env, monkeypatch):
    telegram_client.write_runtime_status(running=True)
    assert telegram_client.runtime_status()["running"] is True
    real_time = time.time
    monkeypatch.setattr(telegram_client.time, "time", lambda: real_time() + 600)
    assert telegram_client.runtime_status()["running"] is False


def test_poll_waits_without_token_then_follows_new_token(env, monkeypatch):
    """Không có token thì chờ; admin nhập token thì bắt đầu nhận tin mà không cần khởi động lại"""
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    calls = []

    class FakeStop:
        def __init__(self):
            self.n = 0

        def is_set(self):
            return self.n >= 3

        def wait(self, _seconds):
            self.n += 1
            if self.n == 1:
                telegram_client.save_config(GOOD_TOKEN, "bot")

    stop = FakeStop()

    def fake_updates(offset, poll_timeout=50):
        calls.append(offset)
        stop.n += 1
        return []

    monkeypatch.setattr(telegram_client, "get_updates", fake_updates)
    env["bot"].poll_forever(stop)
    assert calls == [None, None]
    assert telegram_client.runtime_status()["running"] is True


def test_links_file_is_valid_json(env):
    link(111, "u-alice")
    data = json.loads((env["tmp"] / "links.json").read_text(encoding="utf-8"))
    assert "111" in data["chats"]


# ─────────────────────────── Công cụ K3s (giả lập kubectl) ───────────────────────────

class FakeProc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


@pytest.fixture
def kubectl(monkeypatch):
    calls = []
    responses = {}

    def fake(args, timeout=60):
        calls.append(args)
        return responses.get(args[0], FakeProc())
    monkeypatch.setattr(hermes_tools, "_kubectl", fake)
    return {"calls": calls, "responses": responses}


def deployments(monkeypatch, names):
    monkeypatch.setattr(hermes_tools.hermes_verifier, "discover_workloads",
                        lambda app: [f"deployment/{n}" for n in names])


def test_target_deployment_rules(env, monkeypatch):
    deployments(monkeypatch, ["shop-be", "shop-fe"])
    assert hermes_tools.target_deployment("shop", "fe") == "shop-fe"
    with pytest.raises(hermes_tools.ToolError, match="nhiều thành phần"):
        hermes_tools.target_deployment("shop", None)
    deployments(monkeypatch, ["shop"])
    assert hermes_tools.target_deployment("shop", None) == "shop"
    with pytest.raises(hermes_tools.ToolError, match="Không có Deployment 'shop-be'"):
        hermes_tools.target_deployment("shop", "be")


def test_invalid_component_rejected(env, monkeypatch):
    deployments(monkeypatch, ["shop"])
    with pytest.raises(hermes_tools.ToolError, match="component"):
        hermes_tools.run_tool("u-alice", "runtime_logs", {"app": "shop", "component": "db; rm -rf /"})


def test_rollback_builds_kubectl_args(env, monkeypatch, kubectl):
    deployments(monkeypatch, ["shop"])
    assert "revision 3" in hermes_tools.run_tool("u-alice", "rollback_app", {"app": "shop", "revision": 3})
    assert kubectl["calls"][-1] == ["rollout", "undo", "deployment/shop", "--to-revision=3"]
    hermes_tools.run_tool("u-alice", "rollback_app", {"app": "shop"})
    assert kubectl["calls"][-1] == ["rollout", "undo", "deployment/shop"]


def test_restart_failure_is_reported(env, monkeypatch, kubectl):
    deployments(monkeypatch, ["shop"])
    kubectl["responses"]["rollout"] = FakeProc(1, stderr="deployments.apps \"shop\" not found")
    with pytest.raises(hermes_tools.ToolError, match="not found"):
        hermes_tools.run_tool("u-alice", "restart_app", {"app": "shop"})


def test_runtime_logs_clamps_lines_and_adds_previous_crash(env, monkeypatch, kubectl):
    deployments(monkeypatch, ["shop"])
    kubectl["responses"]["logs"] = FakeProc(0, stdout="Error: listen EADDRINUSE token=ghp_abcdefghijklmnopqrstuvwxyz0123456789")
    out = hermes_tools.run_tool("u-alice", "runtime_logs", {"app": "shop", "lines": 99999})
    assert "--tail=300" in kubectl["calls"][0]
    assert "LOG LẦN CRASH TRƯỚC" in out
    assert "ghp_abcdefghijklmnopqrstuvwxyz0123456789" not in out


def test_app_status_summarizes_pods(env, monkeypatch):
    deployments(monkeypatch, ["shop"])
    monkeypatch.setattr(hermes_tools.hermes_verifier, "collect_workload", lambda w, with_logs=True: {
        "workload": w, "found": True, "replicas": 1, "ready_replicas": 0, "revision": "4",
        "pods": [{"name": "shop-abc", "phase": "Running", "containers": [
            {"name": "shop", "state": "waiting", "reason": "CrashLoopBackOff", "restarts": 5,
             "last_terminated": {"reason": "Error", "exit_code": 1}}]}]})
    out = hermes_tools.run_tool("u-alice", "app_status", {"app": "shop"})
    assert "0/1 Ready" in out and "CrashLoopBackOff" in out and "restart 5 lần" in out


def test_http_check_reports_errors(env, monkeypatch):
    def boom(*a, **k):
        raise hermes_tools.requests.ConnectionError("down")
    monkeypatch.setattr(hermes_tools.requests, "get", boom)
    monkeypatch.setattr(hermes_tools, "cert_days_left", lambda d, t=10: 5.0)
    out = hermes_tools.run_tool("u-alice", "http_check", {"app": "shop"})
    assert "Không truy cập được" in out and "còn 5.0 ngày" in out


def test_redeploy_runs_in_background(env, monkeypatch):
    started = []
    monkeypatch.setattr(hermes_tools.cicd_core, "get_active_app_config", lambda app: {"branch": "dev"})
    monkeypatch.setattr(hermes_tools.cicd_core, "redeploy_app", lambda **kw: started.append(kw))
    out = hermes_tools.run_tool("u-alice", "redeploy_app", {"app": "shop"})
    time.sleep(0.05)
    assert "nhánh dev" in out
    assert started == [{"app_name": "shop", "branch": "dev", "pull_git": True, "target_component": None}]


def test_describe_rollback_and_set_env_hide_values():
    assert hermes_tools.describe_action("rollback_app", {"app": "shop", "revision": 2}) == "Rollback shop về revision 2"
    desc = hermes_tools.describe_action("apply_fix", {"app": "shop", "action": {
        "action_type": "set_env", "env_vars": {"JWT_SECRET": "super-secret"}, "description": "Bơm JWT"}})
    assert "JWT_SECRET=(ẩn, 12 ký tự)" in desc and "super-secret" not in desc


# ─────────────────────────── Giới hạn phạm vi theo app ───────────────────────────

import app_scope  # noqa: E402
import hermes_agent_router  # noqa: E402
from hermes_agent_router import RemediationAction  # noqa: E402


def test_scope_names_are_exact_not_prefix():
    assert app_scope.owns_resource("blog", "blog-be")
    assert app_scope.owns_resource("blog", "blog-ingress") and app_scope.owns_resource("blog", "blog-db-pvc")
    assert not app_scope.owns_resource("blog", "personal-blog-be")
    assert not app_scope.owns_resource("blog", "blog-shop")
    assert not app_scope.owns_resource("3tshop", "tttn-3tshop")
    # Pod/ReplicaSet sinh tự động
    assert app_scope.owns_object("blog", "blog-be-7d9fbc6c5d-x2k4p")
    assert app_scope.owns_object("blog", "blog-db-0")
    assert not app_scope.owns_object("blog", "blog-shop-7d9fbc6c5d-x2k4p")
    assert not app_scope.owns_object("blog", "personal-blog-7d9fbc6c5d-x2k4p")


def test_filter_events_and_tables_keep_only_own_app():
    events = (
        "LAST SEEN   TYPE      REASON    OBJECT                               MESSAGE\n"
        "1m          Warning   BackOff   pod/blog-be-7d9fbc6c5d-x2k4p         Back-off restarting\n"
        "2m          Warning   Failed    pod/personal-blog-7d9fbc6c5d-abcde   Error\n"
        "3m          Normal    Pulled    pod/blog-shop-6c8f9d7b5c-zzzzz       ok\n"
    )
    out = app_scope.filter_events("blog", events)
    assert "blog-be-7d9fbc6c5d-x2k4p" in out and "personal-blog" not in out and "blog-shop" not in out
    table = "NAME           CLASS\nblog-ingress   traefik\nshop-ingress   traefik\n"
    assert app_scope.filter_table("blog", table) == "NAME           CLASS\nblog-ingress   traefik"


def _run(*args, **kwargs):
    return __import__("subprocess").CompletedProcess(args, 0, "", "")


def test_remediation_cannot_target_other_app(monkeypatch):
    calls = []
    monkeypatch.setattr(hermes_agent_router.subprocess, "check_output",
                        lambda cmd, **k: "blog-be personal-blog-be shop-be")
    monkeypatch.setattr(hermes_agent_router.subprocess, "run", lambda cmd, **k: calls.append(cmd) or _run())
    monkeypatch.setattr(hermes_agent_router, "write_log", lambda *a, **k: None)
    for action in (
        RemediationAction(action_type="set_env", target="personal-blog-be", env_vars={"A": "1"}, description="x"),
        RemediationAction(action_type="restart_deployment", target="shop-be", description="x"),
    ):
        res = hermes_agent_router.execute_remediation_action("blog", action)
        assert res["status"] == "error" and "Từ chối" in res["message"]
    assert calls == []
    # Đúng app thì vẫn chạy
    res = hermes_agent_router.execute_remediation_action(
        "blog", RemediationAction(action_type="set_env", target="blog-be", env_vars={"A": "1"}, description="x"))
    assert res["status"] == "success" and "deployment/blog-be" in calls[0]


def test_fuzzy_match_never_picks_other_app(monkeypatch):
    monkeypatch.setattr(hermes_agent_router.subprocess, "check_output",
                        lambda cmd, **k: "personal-blog-be tttn-3tshop-be")
    assert hermes_agent_router.find_actual_k8s_resource("deployment", "blog-be", "blog") is None
    assert hermes_agent_router.find_actual_k8s_resource("deployment", "3tshop-be", "3tshop") is None


MANIFEST_OK = """
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: blog-ingress
spec:
  tls:
  - hosts: [blog.vibe.quyenlt.com]
    secretName: blog-tls
  rules:
  - host: blog.vibe.quyenlt.com
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: blog-svc
            port: {number: 80}
"""


@pytest.mark.parametrize("manifest, reason", [
    ("kind: ClusterRoleBinding\nmetadata: {name: blog}\n", "ClusterRoleBinding"),
    ("kind: Namespace\nmetadata: {name: blog}\n", "Namespace"),
    ("kind: Deployment\nmetadata: {name: shop}\n", "không thuộc"),
    ("kind: Service\nmetadata: {name: blog-svc, namespace: kube-system}\n", "namespace"),
    ("kind: Service\nmetadata: {name: blog-svc}\nspec: {type: NodePort}\n", "ClusterIP"),
    ("kind: Service\nmetadata: {name: blog-svc}\nspec: {selector: {app: shop}}\n", "app='shop'"),
    (MANIFEST_OK.replace("host: blog.vibe", "host: shop.vibe"), "shop.vibe.quyenlt.com"),
    (MANIFEST_OK.replace("name: blog-svc", "name: shop-svc"), "shop-svc"),
    ("kind: Deployment\nmetadata: {name: blog}\nspec:\n  template:\n    spec:\n"
     "      volumes: [{name: root, hostPath: {path: /}}]\n", "hostPath"),
    ("kind: Deployment\nmetadata: {name: blog}\nspec:\n  template:\n    spec:\n"
     "      containers: [{name: x, image: x, securityContext: {privileged: true}}]\n", "privileged"),
    ("kind: Deployment\nmetadata: {name: blog}\nspec:\n  template:\n    spec:\n      hostNetwork: true\n", "hostNetwork"),
    ("kind: Deployment\nmetadata: {name: blog}\nspec:\n  template:\n    spec:\n"
     "      containers: [{name: x, image: x, env: [{name: P, valueFrom: {secretKeyRef: {name: shop-secret, key: p}}}]}]\n",
     "shop-secret"),
])
def test_manifest_outside_app_is_rejected(manifest, reason):
    with pytest.raises(app_scope.ScopeError, match=reason):
        app_scope.validate_manifest("blog", manifest, "default", ["blog.vibe.quyenlt.com"])


def test_manifest_inside_app_is_allowed():
    assert app_scope.validate_manifest("blog", MANIFEST_OK, "default", ["blog.vibe.quyenlt.com"]) == 1


def test_apply_manifest_rejected_before_kubectl(monkeypatch):
    calls = []
    monkeypatch.setattr(hermes_agent_router.subprocess, "run", lambda cmd, **k: calls.append(cmd) or _run())
    monkeypatch.setattr(hermes_agent_router, "write_log", lambda *a, **k: None)
    monkeypatch.setattr(hermes_tools, "app_domains", lambda app: ["blog.vibe.quyenlt.com"])
    res = hermes_agent_router.execute_remediation_action("blog", RemediationAction(
        action_type="apply_manifest", content="kind: ClusterRole\nmetadata: {name: blog}\n", description="x"))
    assert res["status"] == "error" and calls == []


def test_telegram_never_offers_apply_manifest(env, monkeypatch):
    monkeypatch.setattr(hermes_tools, "diagnose", lambda uid, args: {
        "app": "shop", "diagnosis": "Ingress sai", "root_cause": "INGRESS",
        "actions": [{"action_type": "apply_manifest", "content": "kind: Ingress", "description": "Sửa ingress"},
                    {"action_type": "restart_deployment", "target": "shop", "description": "Khởi động lại"}],
    })
    llm = scripted_llm('{"tool": "diagnose", "args": {"app": "shop"}}')
    result = hermes_butler.run_agent(111, "u-alice", [], "shop lỗi", llm=llm)
    assert [a["args"]["action"]["action_type"] for a in result["approvals"]] == ["restart_deployment"]
    assert "apply_manifest" in result["reply"]
    with pytest.raises(hermes_tools.ToolError):
        hermes_tools.run_tool("u-alice", "apply_fix", {"app": "shop", "action": {
            "action_type": "apply_manifest", "content": "kind: Ingress", "description": "x"}}, include_internal=True)


# ─────────────────────────── Không bịa thao tác ───────────────────────────

def test_prompt_forbids_claiming_actions_without_tool_results(env):
    prompt = hermes_butler.build_prompt("u-alice", [], "xóa giúp mấy app test", [])
    assert "KHÔNG có công cụ xóa ứng dụng" in prompt
    assert hermes_butler.WEB_URL in prompt


def test_approval_outcome_is_recorded_in_history(env, monkeypatch):
    link(111, "u-alice")
    monkeypatch.setitem(hermes_tools.TOOLS["restart_app"], "fn", lambda uid, args: "Đã khởi động lại shop.")
    approval = hermes_butler.create_approval(111, "u-alice", "restart_app", {"app": "shop"})
    env["bot"].handle_callback(callback(111, f"ap:{approval['id']}"))
    rejected = hermes_butler.create_approval(111, "u-alice", "rollback_app", {"app": "shop"})
    env["bot"].handle_callback(callback(111, f"rj:{rejected['id']}"))
    notes = [h["content"] for h in env["bot"].history[111]]
    assert notes[0].startswith("[Hệ thống] Đã thực hiện thành công: Khởi động lại shop")
    assert notes[1].startswith("[Hệ thống] Người dùng bỏ qua, KHÔNG thực hiện: Rollback shop")
    assert "[Hệ thống]" in hermes_butler.build_prompt("u-alice", env["bot"].history[111], "rồi sao", [])


def test_list_apps_flags_apps_without_owner_for_admin(env, monkeypatch):
    monkeypatch.setattr(hermes_tools, "all_app_names", lambda: ["blog", "old-test", "shop"])
    out = hermes_tools.run_tool("u-admin", "list_apps", {})
    assert "- old-test (old-test.vibe.quyenlt.com) ⚠️ không có chủ trên web" in out
    assert "- shop (shop.vibe.quyenlt.com) · của @alice\n" in out and "1 app không còn project" in out
    assert "không có chủ" not in hermes_tools.run_tool("u-alice", "list_apps", {})


# ─────────────────────────── Lệnh nhanh ───────────────────────────

def test_help_lists_every_menu_command():
    for command, _ in hermes_butler.BOT_COMMANDS:
        assert f"/{command}" in hermes_butler.HELP_TEXT


def test_every_menu_command_is_handled(env, monkeypatch):
    link(111, "u-alice")
    monkeypatch.setattr(env["bot"], "converse", lambda *a: None)
    monkeypatch.setattr(env["bot"], "_direct_tool", lambda *a: None)
    monkeypatch.setattr(env["bot"], "_propose_action", lambda *a: None)
    for command, _ in hermes_butler.BOT_COMMANDS:
        if command == "unlink":
            continue
        env["sent"].clear()
        env["bot"].handle_message(private_message(111, f"/{command} shop"))
        assert not any("không hỗ trợ" in m[1] for m in env["sent"]), command


def test_read_command_passes_component(env, monkeypatch):
    link(111, "u-alice")
    calls = []
    monkeypatch.setattr(env["bot"], "_direct_tool", lambda chat, uid, tool, args: calls.append((tool, args)))
    env["bot"].handle_message(private_message(111, "/logs shop be"))
    env["bot"].handle_message(private_message(111, "/check shop"))
    assert calls == [("runtime_logs", {"app": "shop", "component": "be"}), ("http_check", {"app": "shop"})]
    env["bot"].handle_message(private_message(111, "/logs"))
    assert "Cú pháp: /logs <tên app> [be|fe]" in env["sent"][-1][1]


def test_action_command_asks_for_approval_without_running(env, monkeypatch):
    link(111, "u-alice")
    executed = []
    monkeypatch.setitem(hermes_tools.TOOLS["restart_app"], "fn", lambda uid, args: executed.append(args) or "ok")
    env["bot"].handle_message(private_message(111, "/restart shop"))
    assert executed == []
    assert env["sent"][-1][1] == "🔧 Đề xuất: Khởi động lại shop" and env["sent"][-1][2] is not None


def test_action_command_checks_access_and_args(env):
    link(111, "u-alice")
    env["bot"].handle_message(private_message(111, "/restart blog"))
    assert "không có quyền" in env["sent"][-1][1] and env["sent"][-1][2] is None
    env["bot"].handle_message(private_message(111, "/rollback shop abc"))
    assert "revision phải là số" in env["sent"][-1][1]
    env["bot"].handle_message(private_message(111, "/restart shop xyz"))
    assert "component" in env["sent"][-1][1]


def test_debug_command_asks_hermes_to_diagnose(env, monkeypatch):
    link(111, "u-alice")
    asked = []
    monkeypatch.setattr(env["bot"], "converse", lambda chat, uid, text: asked.append(text))
    env["bot"].handle_message(private_message(111, "/debug shop trang chủ báo 502"))
    assert "diagnose" in asked[0] and "shop" in asked[0] and "trang chủ báo 502" in asked[0]


# ─────────────────────────── Gửi thử báo cáo hằng ngày ───────────────────────────

FRESH = {"shop": {"pod:deployment/shop": {"level": "ok", "detail": "1/1 Ready"}},
         "vps": {"vps:manager:disk": {"level": "ok", "detail": "Nút quản lý – ổ đĩa 40%"}}}


def test_test_report_goes_only_to_requester_and_keeps_schedule(env, monkeypatch):
    link(111, "u-admin")
    link(222, "u-alice")
    monkeypatch.setattr(hermes_monitor, "collect_latest", lambda apps: FRESH)
    mon = hermes_monitor.Monitor()
    mon.state["daily_sent"] = {"111": "2026-11-26"}
    assert mon.send_test_report("u-admin") == 1
    assert [m[0] for m in env["sent"]] == [111]
    assert env["sent"][0][1].startswith("🧪 Gửi thử") and "📋 Báo cáo hằng ngày" in env["sent"][0][1]
    assert "shop" not in env["sent"][0][1] and "ổ đĩa 40%" in env["sent"][0][1]
    assert mon.state["daily_sent"] == {"111": "2026-11-26"} and mon.latest == {}


def test_test_report_api(env, client, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:fake")
    monkeypatch.setattr(hermes_monitor, "collect_latest", lambda apps: FRESH)
    headers = {"X-API-Key": API_KEY}
    res = client.post("/api/telegram/daily-report/test", json={"user_id": "u-admin"}, headers=headers)
    assert res.status_code == 400 and "chưa liên kết" in res.json()["detail"]
    link(111, "u-admin")
    res = client.post("/api/telegram/daily-report/test", json={"user_id": "u-admin"}, headers=headers)
    assert res.json() == {"status": "success", "sent": 1}
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    assert client.post("/api/telegram/daily-report/test", json={"user_id": "u-admin"}, headers=headers).status_code == 503


def test_admin_report_has_own_and_orphan_apps_only(env, monkeypatch):
    monkeypatch.setattr(hermes_tools, "all_app_names", lambda: ["blog", "ghost", "shop"])
    directory = {**DIRECTORY, "projects": DIRECTORY["projects"] + [{"app_name": "mine", "userId": "u-admin"}]}
    monkeypatch.setattr(user_directory, "get_directory", lambda force=False: directory)
    assert hermes_monitor.Monitor.report_apps("u-admin") == ["ghost", "mine"]
    assert hermes_monitor.Monitor.report_apps("u-alice") == ["shop"]


def test_goi_command_replies_with_package_and_permissions(env):
    link(111, "u-alice")
    env["bot"].handle_message(private_message(111, "/goi"))
    text = env["sent"][-1][1]
    assert "📦 Gói hosting" in text and "KHÔNG được làm" in text and "ứng dụng của người dùng khác" in text
    assert "/goi" in hermes_butler.HELP_TEXT and ("goi", "Gói hosting, giới hạn và quyền của Hermes") in hermes_butler.BOT_COMMANDS


def test_admin_apps_list_shows_owner_and_ingress_domains(env, monkeypatch):
    monkeypatch.setattr(hermes_tools, "app_domains", lambda app: [f"{app}.vibe.quyenlt.com"])
    out = hermes_tools.run_tool("u-admin", "list_apps", {})
    assert "- blog (blog.vibe.quyenlt.com) · của @bob" in out and "- shop (shop.vibe.quyenlt.com) · của @alice" in out
    alice = hermes_tools.run_tool("u-alice", "list_apps", {})
    assert "của @" not in alice


def test_domains_fall_back_to_ingress_hosts(monkeypatch):
    import subprocess as sp
    monkeypatch.setattr(hermes_tools, "load_all_configs", lambda: {"shop": {"repo_url": "x"}})
    ingresses = {"items": [
        {"metadata": {"name": "shop"}, "spec": {"rules": [{"host": "Shop.Example.com"}]}},
        {"metadata": {"name": "shopping"}, "spec": {"rules": [{"host": "other.com"}]}},
    ]}
    monkeypatch.setattr(hermes_tools.subprocess, "run",
                        lambda cmd, **k: sp.CompletedProcess(cmd, 0, stdout=__import__("json").dumps(ingresses), stderr=""))
    assert hermes_tools.app_domains("shop") == ["shop.example.com"]


# ─────────────────────────── AI Debug chế độ Agent qua Telegram ───────────────────────────

DONE_SESSION = {
    "id": "a1b2c3d4e5f60718", "app": "shop", "status": "done", "engine": "hydrogen", "user_id": "u-alice",
    "reply": "Đã sửa PORT trong [server.ts](file:///home/vibe-ai/jobs/x/project/server.ts) và thêm probe.",
    "changes": [
        {"path": "server.ts", "status": "modified", "kind": "code", "diff": "-a\n+b"},
        {"path": "k8s/deployment.yaml", "status": "modified", "kind": "k8s", "diff": "+probe"},
        {"path": "k8s/evil.yaml", "status": "added", "kind": "k8s", "diff": "+hostPath", "blocked": "Không cho phép hostPath."},
    ],
}


@pytest.fixture
def agent_env(env, monkeypatch):
    import ai_agent_session
    started, applied = [], []

    def fake_start(user_id, args):
        app = hermes_tools.check_access(user_id, args.get("app"))
        started.append({**args, "app": app, "engine": hermes_tools.normalize_agent_engine(args.get("engine"))})
        return {"id": DONE_SESSION["id"], "app": app, "engine": started[-1]["engine"]}
    monkeypatch.setattr(hermes_tools, "start_ai_debug", fake_start)
    monkeypatch.setattr(ai_agent_session, "load_session", lambda sid: dict(DONE_SESSION))
    monkeypatch.setattr(ai_agent_session, "apply_session",
                        lambda sid, app, paths, rebuild, execute: applied.append((sid, app, paths)) or
                        {"results": [{"path": p, "status": "success"} for p in paths], "rebuild": {"status": "success"}})
    monkeypatch.setattr(hermes_butler, "AGENT_POLL_SECONDS", 0)
    return {**env, "started": started, "applied": applied}


def test_natural_language_ai_debug_with_hydrogen_then_apply(agent_env):
    link(111, "u-alice")
    replies = iter(['{"tool": "ai_debug", "args": {"app": "shop", "engine": "hydrogen", "request": "sửa lỗi port"}}'])
    result = hermes_butler.run_agent(111, "u-alice", [], "dùng AI Debug với Gemini 4 Hydrogen sửa lỗi port của shop",
                                     llm=lambda p: next(replies))
    assert result["agent_session"] == DONE_SESSION["id"] and "Gemini 4 Hydrogen" in result["reply"]
    assert agent_env["started"][0]["engine"] == "hydrogen"

    agent_env["bot"].watch_agent_session(111, "u-alice", DONE_SESSION["id"])
    texts = [t for _, t, _ in agent_env["sent"]]
    result_msg = next(t for t in texts if t.startswith("🧠 Kết quả AI Debug cho shop"))
    assert "file://" not in result_msg and "server.ts (sửa)" in result_msg and "⛔ Không cho phép hostPath" in result_msg
    approval = next(a for a in hermes_butler._approvals.values() if a["tool"] == "apply_agent")
    assert approval["args"]["paths"] == ["server.ts", "k8s/deployment.yaml"]  # file bị chặn không có trong danh sách áp dụng

    agent_env["bot"].handle_callback(callback(111, f"ap:{approval['id']}"))
    assert agent_env["applied"] == [(DONE_SESSION["id"], "shop", ["server.ts", "k8s/deployment.yaml"])]
    assert "Đã áp dụng thay đổi AI Debug cho shop" in agent_env["sent"][-1][1]


def test_aidebug_command_parses_engine_and_request(agent_env):
    link(111, "u-alice")
    agent_env["bot"].handle_message(private_message(111, "/aidebug shop claude trang chủ lỗi 500"))
    assert agent_env["started"][-1] == {"app": "shop", "engine": "claude", "request": "trang chủ lỗi 500"}
    agent_env["bot"].handle_message(private_message(111, "/aidebug shop sửa CORS"))
    assert agent_env["started"][-1]["engine"] == "hydrogen" and agent_env["started"][-1]["request"] == "sửa CORS"


def test_aidebug_denied_on_other_users_app(agent_env):
    link(111, "u-alice")
    agent_env["bot"].handle_message(private_message(111, "/aidebug blog hydrogen xem lỗi"))
    assert agent_env["started"] == [] and "không có quyền" in agent_env["sent"][-1][1]


def test_diff_button_sends_diffs(agent_env):
    link(111, "u-alice")
    agent_env["bot"].handle_callback(callback(111, f"df:{DONE_SESSION['id']}"))
    texts = [t for _, t, _ in agent_env["sent"]]
    assert any(t.startswith("📄 server.ts") and "+b" in t for t in texts)


def test_agent_engine_names():
    assert hermes_tools.normalize_agent_engine("Gemini 4 Hydrogen") == "hydrogen"
    assert hermes_tools.normalize_agent_engine("antigravity") == "agy"
    assert hermes_tools.normalize_agent_engine("") == "hydrogen"
    with pytest.raises(hermes_tools.ToolError):
        hermes_tools.normalize_agent_engine("gpt-9")
    assert "/aidebug" in hermes_butler.HELP_TEXT and "ai_debug" in hermes_tools.describe_tools()


def test_start_ai_debug_wires_real_session(env, monkeypatch, tmp_path):
    import ai_agent_session
    import hermes_agent_router
    monkeypatch.setattr(hermes_agent_router, "resolve_workspace", lambda app, comp="be": str(tmp_path))
    monkeypatch.setattr(hermes_agent_router, "collect_debug_context", lambda app, comp="be": {"pod_runtime_logs": "x"})
    calls = []
    monkeypatch.setattr(ai_agent_session, "start_session",
                        lambda *a, **k: calls.append(a) or {"id": "f" * 16, "app": a[0], "engine": a[3]})
    s = hermes_tools.start_ai_debug("u-alice", {"app": "shop", "request": "sửa lỗi", "engine": "Claude Code"})
    app, comp, request, engine, user_id, workspace = calls[0][:6]
    assert (app, comp, request, engine, user_id, workspace) == ("shop", "be", "sửa lỗi", "claude", "u-alice", str(tmp_path))
    assert s["engine"] == "claude"


# ─────────────────────────── /ai: chọn model cho Hermes ───────────────────────────

def test_ai_menu_and_switch_to_hydrogen(env, monkeypatch):
    import hermes_prefs
    link(111, "u-alice")
    assert hermes_prefs.get_engine("u-alice") == "hermes"
    env["bot"].handle_message(private_message(111, "/ai"))
    _, text, markup = env["sent"][-1]
    buttons = [b["callback_data"] for row in markup["inline_keyboard"] for b in row]
    assert "Hermes đang dùng: Hermes (model miễn phí" in text
    assert buttons == ["ai:hermes", "ai:agy", "ai:hydrogen", "ai:claude"]  # chưa có key riêng nên không có nút key

    env["bot"].handle_callback(callback(111, "ai:hydrogen"))
    assert hermes_prefs.get_engine("u-alice") == "hydrogen"
    assert "Gemini 4 Hydrogen" in env["sent"][-1][1]

    used = []
    monkeypatch.setattr(hermes_butler.builder_core, "call_ai_prompt",
                        lambda prompt, **k: used.append((prompt, k)) or '{"reply": "xin chào"}')
    result = hermes_butler.run_agent(111, "u-alice", [], "bạn dùng model gì?")
    assert result["reply"] == "xin chào"
    prompt, kwargs = used[-1]
    assert kwargs["ai_provider"] == "hydrogen" and "Bạn đang chạy bằng model: Gemini 4 Hydrogen" in prompt


def test_ai_key_option_needs_a_key(env):
    import hermes_prefs
    link(111, "u-alice")
    env["bot"].handle_callback(callback(111, "ai:key"))
    assert "chưa gắn key" in env["sent"][-1][1] and hermes_prefs.get_engine("u-alice") == "hermes"
    env["bot"].handle_callback(callback(111, "ai:gpt9"))
    assert "không hợp lệ" in env["sent"][-1][1]


def test_diagnose_follows_chosen_model(env, monkeypatch):
    import hermes_agent_router
    import hermes_prefs
    hermes_prefs.set_engine("u-alice", "claude")
    seen = {}
    monkeypatch.setattr(hermes_agent_router, "collect_debug_context", lambda app, comp="be": {})
    monkeypatch.setattr(hermes_agent_router, "query_hermes_diagnostics",
                        lambda ctx, **k: seen.update(k) or {"diagnosis": "ok", "actions": []})
    hermes_tools.diagnose("u-alice", {"app": "shop"})
    assert seen["ai_provider"] == "claude"
    assert "Claude Code (đổi bằng /ai)" in hermes_tools.package_text("u-alice")


def test_every_remediation_action_is_audited(monkeypatch):
    """TC14: lệnh AI Debug chạy trong Pod, kể cả bị từ chối, đều được ghi vào log của app"""
    logged = []
    monkeypatch.setattr(hermes_agent_router, "write_log", lambda app, msg: logged.append((app, msg)))
    monkeypatch.setattr(hermes_agent_router.subprocess, "check_output", lambda cmd, **k: "blog-be shop-be")
    monkeypatch.setattr(hermes_agent_router.subprocess, "run",
                        lambda cmd, **k: __import__("subprocess").CompletedProcess(cmd, 0, "uid=0(root)", ""))
    ok = hermes_agent_router.execute_remediation_action(
        "blog", RemediationAction(action_type="exec_pod", command="id;  pwd", description="x"))
    assert ok["status"] == "success"
    denied = hermes_agent_router.execute_remediation_action(
        "blog", RemediationAction(action_type="exec_pod", command="kubectl get pods -A", description="x"))
    assert denied["status"] == "error"
    other = hermes_agent_router.execute_remediation_action(
        "blog", RemediationAction(action_type="exec_pod", target="shop-be", command="id", description="x"))
    assert other["status"] == "error"
    env = hermes_agent_router.execute_remediation_action(
        "blog", RemediationAction(action_type="set_env", target="blog-be", env_vars={"JWT_SECRET": "s3cr3t"}, description="x"))
    audit = [m for app, m in logged if app == "blog" and "🧾 [AI Debug]" in m]
    assert len(audit) == 4
    assert "exec_pod lệnh `id; pwd` → thành công" in audit[0]
    assert "kubectl get pods -A" in audit[1] and "→ lỗi" in audit[1]
    assert "trên shop-be → từ chối" in audit[2]
    assert "biến JWT_SECRET" in audit[3] and "s3cr3t" not in audit[3] and env["status"] == "success"


def test_exec_pod_runs_under_timeout_wrapper(monkeypatch):
    """TC14: lệnh exec_pod chạy dưới giới hạn thời gian ngay trong Pod, hết giờ thì báo lỗi và tiến trình bị dừng"""
    calls = []
    monkeypatch.setattr(hermes_agent_router, "write_log", lambda *a, **k: None)
    monkeypatch.setattr(hermes_agent_router.subprocess, "check_output", lambda cmd, **k: "blog-be-7d9fbc6c5d-x2k4p")

    def run(cmd, **k):
        calls.append(cmd)
        if "exec" in cmd and "sleep 999" in cmd:
            return __import__("subprocess").CompletedProcess(cmd, 137, "", "__vibe_exec_timeout__\n")
        return __import__("subprocess").CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(hermes_agent_router.subprocess, "run", run)
    res = hermes_agent_router.execute_remediation_action(
        "blog", RemediationAction(action_type="exec_pod", command="sleep 999", description="x"))
    exec_cmd = calls[-1]
    assert exec_cmd[-5:] == ["sh", "-c", hermes_agent_router.EXEC_POD_WRAPPER, "sh", "sleep 999"]
    assert res["status"] == "error" and "tiến trình đã bị dừng" in res["message"]
