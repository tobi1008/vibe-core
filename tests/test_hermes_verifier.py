import json

import pytest

import builder_core
import hermes_verifier


def pod(name, reason=None, ready=False, restarts=0, phase="Running", last_reason=None):
    state = {"waiting": {"reason": reason, "message": f"{reason} detail"}} if reason else {"running": {}}
    cs = {"name": "app", "ready": ready, "restartCount": restarts, "state": state}
    if last_reason:
        cs["lastState"] = {"terminated": {"reason": last_reason, "exitCode": 1}}
    return {"metadata": {"name": name}, "status": {"phase": phase, "containerStatuses": [cs]}}


def not_ready_deployment(name):
    return {"spec": {"replicas": 1, "selector": {"matchLabels": {"app": name}}}, "status": {}}


def log_lines(paths, app):
    return [line for line in (paths.logs / f"{app}.log").read_text().splitlines() if line.strip()]


def test_healthy_pipeline_writes_success_lines_then_done(paths):
    ok = hermes_verifier.finalize_pipeline("shop", ["deployment/shop"], success_lines=["=== [HOÀN TẤT] ok ==="])
    assert ok
    lines = log_lines(paths, "shop")
    assert lines[-2:] == ["=== [HOÀN TẤT] ok ===", "DONE"]
    assert any("Hoạt động ổn định" in line for line in lines)
    report = json.loads((paths.logs / "shop.health.json").read_text())
    assert report["status"] == "healthy" and report["analyzed_by"] == "rule-based"


def test_crashloop_is_code_error_and_marks_error(paths, kube):
    kube.rollout_ok = False
    kube.workloads = {"deployment/shop": not_ready_deployment("shop")}
    kube.pods = {"app=shop": [pod("shop-1", "CrashLoopBackOff", restarts=4, last_reason="Error")]}
    kube.logs = "TypeError: Cannot read properties of undefined (reading 'DB_HOST')"

    ok = hermes_verifier.finalize_pipeline("shop", ["deployment/shop"], success_lines=["=== [HOÀN TẤT] ok ==="])
    assert not ok
    lines = log_lines(paths, "shop")
    assert lines[-1] == "ERROR"
    assert not any("[HOÀN TẤT]" in line for line in lines)  # FE không được hiểu nhầm là thành công
    report = hermes_verifier.load_report("shop")
    assert report["status"] == "code_error"
    assert report["workloads"][0]["pods"][0]["containers"][0]["restarts"] == 4
    assert ["logs", "shop-1", "--all-containers", "--previous", "--tail=60"] in kube.calls


@pytest.mark.parametrize("reason", ["ImagePullBackOff", "CreateContainerConfigError"])
def test_image_or_config_problem_is_k8s_config_error(paths, kube, reason):
    kube.rollout_ok = False
    kube.workloads = {"deployment/shop": not_ready_deployment("shop")}
    kube.pods = {"app=shop": [pod("shop-1", reason)]}
    report = hermes_verifier.verify_deployment("shop", ["deployment/shop"])
    assert report["status"] == "k8s_config_error" and not report["ready"]


def test_missing_workload_is_k8s_config_error(paths, kube):
    kube.rollout_ok = False
    kube.workloads = {"deployment/shop": None}
    report = hermes_verifier.verify_deployment("shop", ["deployment/shop"])
    assert report["status"] == "k8s_config_error"
    assert report["workloads"][0]["ready"] == "không tồn tại"


def test_pipeline_error_skips_rollout_wait(paths, kube):
    report = hermes_verifier.verify_deployment("shop", ["deployment/shop"], error="docker push failed: https://ghp_abcdefghijklmnopqrstuvwxyz@x")
    assert report["status"] == "pipeline_error" and not report["ready"]
    assert not any(c[0] == "rollout" for c in kube.calls)
    assert "ghp_" not in report["pipeline_error"]


def test_hermes_explains_failure(paths, kube, monkeypatch):
    kube.rollout_ok = False
    kube.workloads = {"deployment/shop": not_ready_deployment("shop")}
    kube.pods = {"app=shop": [pod("shop-1", "CrashLoopBackOff", restarts=2)]}
    prompts = []

    def fake_hermes(prompt, **kw):
        prompts.append((prompt, kw))
        return {
            "status": "k8s_config_error",
            "summary": "Container lắng nghe cổng 3000 nhưng Service trỏ 8080",
            "evidence": ["Server listening on 3000"],
            "suggestions": ["Đặt PORT=8080 hoặc sửa targetPort"],
        }

    monkeypatch.setattr(hermes_verifier, "HERMES_VERIFY_ENABLED", True)
    monkeypatch.setattr(hermes_verifier, "run_hermes_json", fake_hermes)
    hermes_verifier.finalize_pipeline("shop", ["deployment/shop"])

    report = hermes_verifier.load_report("shop")
    assert report["analyzed_by"] == "hermes" and report["status"] == "k8s_config_error"
    assert prompts[0][1]["max_models"] == hermes_verifier.HERMES_VERIFY_MAX_MODELS
    text = (paths.logs / "shop.log").read_text()
    assert "cổng 3000" in text and "Gợi ý      : - Đặt PORT=8080" in text


def test_hermes_cannot_mark_unready_app_as_healthy(paths, kube, monkeypatch):
    kube.rollout_ok = False
    kube.workloads = {"deployment/shop": not_ready_deployment("shop")}
    monkeypatch.setattr(hermes_verifier, "HERMES_VERIFY_ENABLED", True)
    monkeypatch.setattr(hermes_verifier, "run_hermes_json", lambda *a, **kw: {"status": "healthy", "summary": "ok"})
    assert not hermes_verifier.finalize_pipeline("shop", ["deployment/shop"])
    assert hermes_verifier.load_report("shop")["status"] == "starting"


def test_hermes_unavailable_falls_back_to_rules(paths, kube, monkeypatch):
    def down(*a, **kw):
        raise ConnectionError("gateway down")

    monkeypatch.setattr(hermes_verifier, "HERMES_VERIFY_ENABLED", True)
    monkeypatch.setattr(builder_core, "run_hermes_json", down)
    monkeypatch.setattr(hermes_verifier, "run_hermes_json", down)
    assert hermes_verifier.finalize_pipeline("shop", ["deployment/shop"])
    assert hermes_verifier.load_report("shop")["analyzed_by"] == "rule-based"


def test_verifier_crash_does_not_break_pipeline(paths, monkeypatch):
    def broken(*a, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(hermes_verifier, "verify_deployment", broken)
    assert hermes_verifier.finalize_pipeline("shop", ["deployment/shop"])
    assert log_lines(paths, "shop")[-1] == "DONE"


def test_waits_while_image_is_being_pulled(paths, kube, monkeypatch):
    # Tình huống thực tế (app "profile"): Pod ContainerCreating lâu vì đang kéo image lớn, sau đó Ready
    monkeypatch.setattr(hermes_verifier, "ROLLOUT_TIMEOUT", 600)
    kube.rollout_ok = [False, False, True]
    kube.pods = {"app=shop": [pod("shop-1", "ContainerCreating")]}
    assert hermes_verifier.finalize_pipeline("shop", ["deployment/shop"])
    assert sum(1 for c in kube.calls if c[0] == "rollout") == 3
    assert log_lines(paths, "shop")[-1] == "DONE"


@pytest.mark.parametrize("reason", ["ImagePullBackOff", "CrashLoopBackOff", "CreateContainerConfigError"])
def test_stops_waiting_on_definite_failure(paths, kube, monkeypatch, reason):
    monkeypatch.setattr(hermes_verifier, "ROLLOUT_TIMEOUT", 600)
    kube.rollout_ok = False
    kube.workloads = {"deployment/shop": not_ready_deployment("shop")}
    kube.pods = {"app=shop": [pod("shop-1", reason)]}
    report = hermes_verifier.verify_deployment("shop", ["deployment/shop"])
    assert sum(1 for c in kube.calls if c[0] == "rollout") == 1
    assert reason in report["workloads"][0]["rollout"]


def test_container_creating_after_timeout_is_starting_not_error(paths, kube):
    kube.rollout_ok = False
    kube.workloads = {"deployment/shop": not_ready_deployment("shop")}
    kube.pods = {"app=shop": [pod("shop-1", "ContainerCreating", phase="Pending")]}
    report = hermes_verifier.verify_deployment("shop", ["deployment/shop"])
    assert report["status"] == "starting"


def test_hermes_cannot_blame_build_when_build_succeeded(paths, kube, monkeypatch):
    kube.rollout_ok = False
    kube.workloads = {"deployment/shop": not_ready_deployment("shop")}
    kube.pods = {"app=shop": [pod("shop-1", "ContainerCreating", phase="Pending")]}
    prompts = []

    def hermes(prompt, **kw):
        prompts.append(prompt)
        return {"status": "build_error", "summary": "Image build lỗi"}

    monkeypatch.setattr(hermes_verifier, "HERMES_VERIFY_ENABLED", True)
    monkeypatch.setattr(hermes_verifier, "run_hermes_json", hermes)
    report = hermes_verifier.verify_deployment("shop", ["deployment/shop"])
    assert report["status"] == "starting"
    assert "build_error" not in prompts[0].split("Chỉ được chọn")[1].splitlines()[0]


def test_docker_layer_progress_is_stripped_from_build_log(paths):
    (paths.logs / "shop.log").write_text(
        "[6] Đang đẩy Image lên Docker Hub\n"
        + "4c134b02cb7e: Waiting\n" * 300
        + "latest: digest: sha256:abc size: 856\n"
    )
    tail = hermes_verifier.read_build_log_tail("shop")
    assert "Waiting" not in tail and "digest: sha256:abc" in tail


def test_verdict_recorded_for_new_revision_only(paths, kube):
    kube.workloads = {"deployment/shop": {
        "metadata": {"annotations": {"deployment.kubernetes.io/revision": "4"}},
        "spec": {"replicas": 1, "selector": {"matchLabels": {"app": "shop"}}}, "status": {}}}
    kube.rollout_ok = False
    kube.pods = {"app=shop": [pod("shop-1", "CrashLoopBackOff", restarts=2)]}
    hermes_verifier.verify_deployment("shop", ["deployment/shop"])
    assert hermes_verifier.load_revision_verdicts("shop")["deployment/shop"]["4"]["status"] == "code_error"

    # Build lỗi trước khi apply => revision 4 trên K3s vẫn là bản cũ, không được gán lỗi lần này
    hermes_verifier.verify_deployment("shop", ["deployment/shop"], error="nixpacks build failed")
    assert hermes_verifier.load_revision_verdicts("shop")["deployment/shop"]["4"]["status"] == "code_error"


def test_pod_that_crashes_right_after_ready_is_not_healthy(paths, kube, monkeypatch):
    # Tình huống thực tế (app "nutkin"): không có readinessProbe nên rollout báo xong ngay,
    # vài giây sau lệnh start lỗi "npx: command not found" => CrashLoopBackOff
    kube.pods = {"app=nutkin": [pod("nutkin-1", ready=True)]}

    def pod_crashes(seconds):
        kube.workloads = {"deployment/nutkin": not_ready_deployment("nutkin")}
        kube.pods = {"app=nutkin": [pod("nutkin-1", "CrashLoopBackOff", restarts=1, last_reason="Error")]}
    monkeypatch.setattr(hermes_verifier, "_sleep", pod_crashes)
    kube.logs = "/bin/bash: line 1: npx: command not found"

    ok = hermes_verifier.finalize_pipeline("nutkin", ["deployment/nutkin"], success_lines=["=== [HOÀN TẤT] ok ==="])
    assert not ok
    assert log_lines(paths, "nutkin")[-1] == "ERROR"
    report = hermes_verifier.load_report("nutkin")
    assert report["status"] == "code_error"
    assert "không ổn định" in report["workloads"][0]["rollout"]


def test_old_pods_terminating_after_rollout_do_not_count(paths, kube, monkeypatch):
    old = pod("shop-old", ready=False)
    old["metadata"]["deletionTimestamp"] = "2026-11-10T12:00:00Z"
    old["status"]["containerStatuses"][0]["state"] = {"terminated": {"reason": "Error", "exitCode": 143}}
    kube.pods = {"app=shop": [pod("shop-new", ready=True), old]}
    assert hermes_verifier.finalize_pipeline("shop", ["deployment/shop"])


def test_pipeline_error_with_old_version_still_running_says_so(paths, kube):
    kube.workloads = {"deployment/shop": {
        "metadata": {"annotations": {"deployment.kubernetes.io/revision": "4"}},
        "spec": {"replicas": 1, "selector": {"matchLabels": {"app": "shop"}}},
        "status": {"readyReplicas": 1},
    }}
    ok = hermes_verifier.finalize_pipeline("shop", ["deployment/shop"], error="docker push failed")
    assert not ok
    report = json.loads((paths.logs / "shop.health.json").read_text())
    assert "phiên bản trước đó" in report["note"] and "revision 4" in report["note"]
    lines = log_lines(paths, "shop")
    assert any("1/1 Ready — phiên bản cũ" in line for line in lines)
    assert lines[-1] == "ERROR"


def test_no_old_version_note_when_nothing_is_running(paths, kube):
    kube.workloads = {"deployment/shop": None}
    report = hermes_verifier.verify_deployment("shop", ["deployment/shop"], error="git clone failed")
    assert report["note"] is None


def test_healthy_deploy_has_no_old_version_note(paths, kube):
    report = hermes_verifier.verify_deployment("shop", ["deployment/shop"])
    assert report["note"] is None


def _poll_script(kube, app, timeline):
    """timeline[i] = danh sách Pod sau lần chờ thứ i; hết timeline thì giữ trạng thái cuối"""
    calls = {"n": 0}

    def fake_sleep(seconds):
        i = min(calls["n"], len(timeline) - 1)
        calls["n"] += 1
        pods = timeline[i]
        kube.pods = {f"app={app}": pods}
        ready = all(c["ready"] for p in pods for c in p["status"]["containerStatuses"])
        kube.workloads = {f"deployment/{app}": {
            "spec": {"replicas": 1, "selector": {"matchLabels": {"app": app}}},
            "status": {"readyReplicas": 1 if ready else 0}}}
    return fake_sleep, calls


def test_pod_that_crashes_after_30s_is_not_healthy(paths, kube, monkeypatch):
    # Tình huống thực tế (bug-oom): Node nạp 640 MiB, máy chủ tải cao nên ~40s sau khi Ready mới bị OOMKilled
    kube.pods = {"app=oom": [pod("oom-1", ready=True)]}
    healthy = [pod("oom-1", ready=True)]
    crashed = [pod("oom-1", "CrashLoopBackOff", restarts=1, last_reason="OOMKilled")]
    fake_sleep, _ = _poll_script(kube, "oom", [healthy] * 7 + [crashed])
    monkeypatch.setattr(hermes_verifier, "_sleep", fake_sleep)

    ok = hermes_verifier.finalize_pipeline("oom", ["deployment/oom"], success_lines=["=== [HOÀN TẤT] ok ==="])
    assert not ok
    assert log_lines(paths, "oom")[-1] == "ERROR"
    assert "không ổn định" in hermes_verifier.load_report("oom")["workloads"][0]["rollout"]


def test_pod_that_recovers_after_restarts_is_healthy(paths, kube, monkeypatch):
    # Tình huống thực tế (sample-api): backend crash vài lần trong lúc MySQL khởi tạo lần đầu rồi chạy ổn định
    kube.pods = {"app=api": [pod("api-1", ready=True)]}
    timeline = [[pod("api-1", "CrashLoopBackOff", restarts=n)] for n in (1, 2, 3)] + [[pod("api-1", ready=True, restarts=3)]]
    fake_sleep, calls = _poll_script(kube, "api", timeline)
    monkeypatch.setattr(hermes_verifier, "_sleep", fake_sleep)

    assert hermes_verifier.finalize_pipeline("api", ["deployment/api"])
    assert log_lines(paths, "api")[-1] == "DONE"
    # 3 lần crash + 9 lần x 5s chạy liên tục mới đủ 45s
    assert calls["n"] == 3 + hermes_verifier.STABILITY_SECONDS // hermes_verifier.STABILITY_POLL_SECONDS


def test_pod_running_long_enough_needs_no_extra_wait(paths, kube, monkeypatch):
    # Workload kiểm tra sau trong app fullstack: Pod đã chạy đủ lâu trong lúc chờ workload trước
    p = pod("db-0", ready=True)
    p["status"]["containerStatuses"][0]["state"] = {"running": {"startedAt": "2020-01-01T00:00:00Z"}}
    kube.pods = {"app=db": [p]}
    kube.workloads = {"deployment/db": {"spec": {"replicas": 1, "selector": {"matchLabels": {"app": "db"}}},
                                        "status": {"readyReplicas": 1}}}

    def no_sleep(seconds):
        raise AssertionError("không được chờ thêm")
    monkeypatch.setattr(hermes_verifier, "_sleep", no_sleep)
    assert hermes_verifier.wait_for_stability("deployment/db") == set()
