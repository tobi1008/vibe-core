"""
Hermes Verifier - AI Agent ở bước cuối của mọi pipeline Deploy / CI-CD.

Agy / Claude Code chịu trách nhiệm viết cấu hình (Nixpacks, K3s). Hermes chỉ đứng ngoài QUAN SÁT:
- Chờ các workload K3s (Deployment / StatefulSet) rollout xong
- Thu thập trạng thái Pod, Event, log container và log build
- Nhờ Hermes đánh giá: deploy đã thành công chưa, nếu lỗi thì lỗi ở tầng nào (code, cấu hình K3s, build)
- In báo cáo vào log build cho người dùng và lưu bản JSON tại {LOGS_DIR}/{app_name}.health.json

Hermes không thực thi bất kỳ thay đổi nào. Kết luận DONE / ERROR dựa trên trạng thái thực tế của K3s,
Hermes chỉ giải thích nguyên nhân và gợi ý cách sửa.
"""

import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

import app_scope
import builder_core
import docker_janitor
from builder_core import K8S_NAMESPACE, run_hermes_json
from security import redact_secrets

JANITOR_LOG = docker_janitor.LOG_NAME

# Image Next.js/Node có thể vài trăm MB tới hơn 1GB, lần đầu K3s kéo image mất vài phút
ROLLOUT_TIMEOUT = int(os.getenv("VERIFY_ROLLOUT_TIMEOUT", "600"))
ROLLOUT_POLL_SECONDS = 15
# Pod không có readinessProbe được coi là Ready ngay khi container vừa chạy, kể cả khi vài giây sau
# lệnh start lỗi (vd "npx: command not found"). Theo dõi thêm một lúc rồi mới kết luận ổn định.
# Pod phải chạy liên tục STABILITY_SECONDS không crash mới được coi là ổn định. App crash chậm
# (nạp dữ liệu lớn, chờ DB) có thể chết sau 30-40s khi máy chủ tải cao, nên 20s cố định là không đủ.
# App crash rồi tự hồi phục (chờ MySQL khởi tạo) được theo dõi tới STABILITY_MAX_SECONDS.
STABILITY_SECONDS = int(os.getenv("VERIFY_STABILITY_SECONDS", "45"))
STABILITY_MAX_SECONDS = int(os.getenv("VERIFY_STABILITY_MAX_SECONDS", "180"))
STABILITY_POLL_SECONDS = 5
HERMES_VERIFY_ENABLED = os.getenv("HERMES_VERIFY", "1") != "0"
HERMES_VERIFY_TIMEOUT = int(os.getenv("HERMES_VERIFY_TIMEOUT", "45"))
HERMES_VERIFY_MAX_MODELS = 3

STATUS_LABELS = {
    "healthy": "✅ Hoạt động ổn định",
    "starting": "⏳ Pod chưa sẵn sàng (đang kéo image / khởi động)",
    "pipeline_error": "❌ Lỗi trong quá trình build / triển khai",
    "build_error": "❌ Lỗi build mã nguồn",
    "code_error": "❌ Lỗi mã nguồn (container crash khi chạy)",
    "k8s_config_error": "❌ Lỗi cấu hình K3s (Pod không thể khởi động)",
    "unknown": "❔ Chưa xác định",
}

# Lý do waiting cho thấy K3s không tạo/chạy được container (image, secret, env, volume...)
K8S_CONFIG_REASONS = {
    "ImagePullBackOff", "ErrImagePull", "InvalidImageName", "ErrImageNeverPull",
    "CreateContainerConfigError", "CreateContainerError",
}
# Container đã chạy nhưng tự thoát => thường do mã nguồn hoặc biến môi trường của ứng dụng
APP_CRASH_REASONS = {"CrashLoopBackOff", "Error", "OOMKilled", "RunContainerError"}
# Gặp các lý do này thì chờ thêm cũng vô ích => dừng chờ rollout sớm
FAIL_FAST_REASONS = K8S_CONFIG_REASONS | {"CrashLoopBackOff", "RunContainerError"}

# Kết luận Hermes được phép đưa ra: build/pipeline chỉ hợp lệ khi pipeline thực sự báo lỗi
ALLOWED_AI_STATUS_ON_ERROR = {"build_error", "pipeline_error", "k8s_config_error", "code_error"}
ALLOWED_AI_STATUS_AFTER_APPLY = {"code_error", "k8s_config_error", "starting"}

# Dòng tiến trình docker push/pull ("4c134b02cb7e: Waiting") chỉ gây nhiễu cho Hermes
_LAYER_PROGRESS_LINE = re.compile(r"^\s*[0-9a-f]{12}: ")


def _kubectl(args: List[str], timeout: int = 30) -> subprocess.CompletedProcess:
    cmd = ["kubectl", *args, "-n", K8S_NAMESPACE]
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


def report_path(app_name: str) -> str:
    return os.path.join(builder_core.LOGS_DIR, f"{app_name}.health.json")


def revisions_path(app_name: str) -> str:
    return os.path.join(builder_core.LOGS_DIR, f"{app_name}.revisions.json")


def load_revision_verdicts(app_name: str) -> Dict[str, Dict[str, Any]]:
    """Kết luận của Hermes cho từng revision: {"deployment/x": {"3": {"ready": bool, "status": ...}}}"""
    try:
        with open(revisions_path(app_name), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def record_revision_verdicts(app_name: str, snapshot: List[Dict[str, Any]], rollout: Dict[str, Any], status: str):
    data = load_revision_verdicts(app_name)
    for w in snapshot:
        if not w.get("revision"):
            continue
        ready = rollout.get(w["workload"], {}).get("ready", False)
        data.setdefault(w["workload"], {})[w["revision"]] = {
            "ready": ready,
            "status": "healthy" if ready else status,
            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
    try:
        with open(revisions_path(app_name), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def load_report(app_name: str) -> Optional[Dict[str, Any]]:
    try:
        with open(report_path(app_name), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def discover_workloads(app_name: str) -> List[str]:
    """Tìm các workload của app đang có trên K3s (dùng khi kiểm tra lại theo yêu cầu)"""
    candidates = {app_name, f"{app_name}-be", f"{app_name}-fe", f"{app_name}-db"}
    res = _kubectl(["get", "deployment,statefulset", "-o", "name"])
    found = []
    for line in res.stdout.splitlines():
        kind, _, name = line.strip().partition("/")
        if name in candidates:
            found.append(f"{kind.split('.')[0]}/{name}")
    # StatefulSet (DB) trước để chờ DB sẵn sàng rồi mới tới app
    return sorted(found, key=lambda w: not w.startswith("statefulset/"))


def blocking_reasons(info: Dict[str, Any]) -> set:
    """Các lỗi chắc chắn khiến Pod không thể Ready (không phải trạng thái đang khởi động)"""
    if not info["found"]:
        return {"NotFound"}
    return {
        c["reason"]
        for p in info.get("pods", [])
        for c in p["containers"]
        if c.get("state") == "waiting" and c.get("reason") in FAIL_FAST_REASONS
    }


def wait_for_rollout(workload: str) -> Dict[str, Any]:
    """
    Chờ rollout hoàn tất. Pod còn ContainerCreating (đang kéo image) thì chờ tiếp tới ROLLOUT_TIMEOUT,
    gặp lỗi chắc chắn (ImagePullBackOff, CrashLoopBackOff, không tồn tại...) thì dừng ngay.
    """
    deadline = time.time() + ROLLOUT_TIMEOUT
    while True:
        step = max(1, min(ROLLOUT_POLL_SECONDS, int(deadline - time.time())))
        res = _kubectl(["rollout", "status", workload, f"--timeout={step}s"], timeout=step + 15)
        if res.returncode == 0:
            reasons = wait_for_stability(workload)
            if reasons:
                return {"ready": False, "message": f"Pod Ready rồi nhưng không ổn định: {', '.join(sorted(reasons))}"}
            return {"ready": True, "message": res.stdout.strip()[-300:]}

        reasons = blocking_reasons(collect_workload(workload, with_logs=False))
        if reasons:
            return {"ready": False, "message": f"Dừng chờ vì: {', '.join(sorted(reasons))}"}
        if time.time() >= deadline:
            return {"ready": False, "message": f"Hết {ROLLOUT_TIMEOUT}s mà Pod vẫn chưa Ready. {res.stderr.strip()[-200:]}"}


def _live_pods(info: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Bỏ qua Pod của phiên bản cũ đang bị xoá sau rollout"""
    return [p for p in info.get("pods", []) if not p.get("terminating")]


def wait_for_stability(workload: str) -> set:
    """
    Sau khi rollout báo thành công, theo dõi Pod mỗi STABILITY_POLL_SECONDS giây.
    Ổn định = mọi container Running, Ready và giữ nguyên số lần restart liên tục STABILITY_SECONDS.
    Crash thì đếm lại từ đầu; quá STABILITY_MAX_SECONDS mà chưa ổn định => trả về lý do.
    Thời gian tính bằng tổng số giây đã chờ để test thay được _sleep.
    """
    if STABILITY_SECONDS <= 0:
        return set()
    before = collect_workload(workload, with_logs=False)
    baseline = {(p["name"], c["name"]): c["restarts"] for p in _live_pods(before) for c in p["containers"]}
    if not _crashing(before) and _min_uptime(before) >= STABILITY_SECONDS:
        return set()  # Pod đã chạy liên tục đủ lâu (vd. workload kiểm tra sau trong cùng app)
    last_restarts = dict(baseline)
    waited = 0
    healthy_for = 0
    restarted = False
    while True:
        poll = min(STABILITY_POLL_SECONDS, STABILITY_SECONDS)
        _sleep(poll)
        waited += poll

        after = collect_workload(workload, with_logs=False)
        if not after["found"]:
            return {"NotFound"}
        reasons = set()
        restarted_now = False
        for p in _live_pods(after):
            for c in p["containers"]:
                key = (p["name"], c["name"])
                if c.get("state") in ("waiting", "terminated") and c.get("reason") in APP_CRASH_REASONS | FAIL_FAST_REASONS:
                    reasons.add(c["reason"])
                if c["restarts"] > last_restarts.get(key, baseline.get(key, 0)):
                    restarted_now = True
                last_restarts[key] = c["restarts"]
        if after["ready_replicas"] < (after["replicas"] or 1):
            reasons.add("NotReady")
        restarted = restarted or restarted_now

        if reasons or restarted_now:
            healthy_for = 0
        else:
            healthy_for += poll
            if max(healthy_for, _min_uptime(after)) >= STABILITY_SECONDS:
                return set()
        if waited >= STABILITY_MAX_SECONDS:
            return reasons | ({"Restarted"} if restarted else set()) or {"NotStable"}


def _crashing(info: Dict[str, Any]) -> bool:
    if not info.get("found") or info.get("ready_replicas", 0) < (info.get("replicas") or 1):
        return True
    return any(c.get("state") != "running" or not c.get("ready") for p in _live_pods(info) for c in p["containers"])


def _min_uptime(info: Dict[str, Any]) -> float:
    """Số giây ngắn nhất mà các container đã chạy liên tục, 0 nếu thiếu startedAt"""
    uptimes = []
    now = datetime.now(timezone.utc)
    for p in _live_pods(info):
        for c in p["containers"]:
            try:
                started = datetime.fromisoformat(c["started_at"].replace("Z", "+00:00"))
            except (KeyError, AttributeError, ValueError):
                return 0
            uptimes.append(max(0.0, (now - started).total_seconds()))
    return min(uptimes) if uptimes else 0


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _container_states(pod: Dict[str, Any]) -> List[Dict[str, Any]]:
    states = []
    for cs in pod.get("status", {}).get("containerStatuses", []) or []:
        state = cs.get("state", {}) or {}
        last = (cs.get("lastState", {}) or {}).get("terminated") or {}
        entry = {
            "name": cs.get("name"),
            "ready": bool(cs.get("ready")),
            "restarts": cs.get("restartCount", 0),
        }
        if "waiting" in state:
            entry["state"] = "waiting"
            entry["reason"] = state["waiting"].get("reason", "")
            entry["message"] = (state["waiting"].get("message") or "")[:300]
        elif "terminated" in state:
            entry["state"] = "terminated"
            entry["reason"] = state["terminated"].get("reason", "")
            entry["exit_code"] = state["terminated"].get("exitCode")
        else:
            entry["state"] = "running"
            started_at = (state.get("running") or {}).get("startedAt")
            if started_at:
                entry["started_at"] = started_at
        if last:
            entry["last_terminated"] = {"reason": last.get("reason"), "exit_code": last.get("exitCode")}
        states.append(entry)
    return states


def collect_workload(workload: str, with_logs: bool = True) -> Dict[str, Any]:
    info: Dict[str, Any] = {"workload": workload, "found": False}
    res = _kubectl(["get", workload, "-o", "json"])
    if res.returncode != 0:
        info["error"] = res.stderr.strip()[:300]
        return info
    try:
        obj = json.loads(res.stdout)
    except Exception:
        info["error"] = "Không đọc được JSON từ kubectl"
        return info

    info["found"] = True
    info["revision"] = (obj.get("metadata", {}).get("annotations", {}) or {}).get("deployment.kubernetes.io/revision")
    info["replicas"] = obj.get("spec", {}).get("replicas", 1)
    info["ready_replicas"] = obj.get("status", {}).get("readyReplicas", 0) or 0
    labels = obj.get("spec", {}).get("selector", {}).get("matchLabels", {}) or {}
    selector = ",".join(f"{k}={v}" for k, v in labels.items())
    info["selector"] = selector

    pods = []
    if selector:
        pod_res = _kubectl(["get", "pods", "-l", selector, "-o", "json"])
        try:
            items = json.loads(pod_res.stdout).get("items", []) if pod_res.returncode == 0 else []
        except Exception:
            items = []
        for pod in items:
            pods.append({
                "name": pod.get("metadata", {}).get("name"),
                "template_hash": (pod.get("metadata", {}).get("labels", {}) or {}).get("pod-template-hash"),
                "phase": pod.get("status", {}).get("phase"),
                "terminating": bool(pod.get("metadata", {}).get("deletionTimestamp")),
                "conditions": [
                    {"type": c.get("type"), "status": c.get("status"), "reason": c.get("reason"), "message": (c.get("message") or "")[:200]}
                    for c in pod.get("status", {}).get("conditions", []) or []
                    if c.get("status") != "True"
                ],
                "containers": _container_states(pod),
            })
    info["pods"] = pods

    # Log của Pod có vấn đề (hoặc Pod đầu tiên) để Hermes đọc được stack trace
    target = next((p for p in pods if any(not c["ready"] for c in p["containers"])), pods[0] if pods else None)
    if target and with_logs:
        logs = _kubectl(["logs", target["name"], "--all-containers", "--tail=60"]).stdout
        if any(c["restarts"] for c in target["containers"]):
            prev = _kubectl(["logs", target["name"], "--all-containers", "--previous", "--tail=60"]).stdout
            if prev:
                logs = f"{logs}\n[LOG LẦN CRASH TRƯỚC]\n{prev}"
        info["pod_logs"] = redact_secrets(logs.strip())[-4000:]
    return info


def collect_events(names: List[str]) -> str:
    """Sự kiện K3s của các workload trong `names` (so khớp đúng tên đối tượng, không theo chuỗi con
    để app "blog" không lấy nhầm sự kiện của app "personal-blog")"""
    res = _kubectl(["get", "events", "--sort-by=.lastTimestamp"])
    kept = {line for n in names for line in app_scope.filter_events(n, res.stdout).splitlines()}
    lines = [line for line in res.stdout.splitlines() if line in kept]
    return "\n".join(lines[-20:])


def read_build_log_tail(app_name: str, max_lines: int = 80) -> str:
    try:
        with open(os.path.join(builder_core.LOGS_DIR, f"{app_name}.log"), "r", encoding="utf-8") as f:
            lines = [line for line in f.readlines() if not _LAYER_PROGRESS_LINE.match(line)]
        return "".join(lines[-max_lines:])
    except Exception:
        return ""


def classify(snapshot: List[Dict[str, Any]], error: Optional[str]) -> str:
    """Phân loại sơ bộ không cần AI, dùng làm kết luận dự phòng khi Hermes không phản hồi"""
    if error:
        return "pipeline_error"
    if not snapshot:
        return "unknown"
    if any(not w["found"] for w in snapshot):
        return "k8s_config_error"
    reasons = set()
    unscheduled = False
    for w in snapshot:
        for p in w.get("pods", []):
            for c in p["containers"]:
                if c.get("reason"):
                    reasons.add(c["reason"])
                if (c.get("last_terminated") or {}).get("reason"):
                    reasons.add(c["last_terminated"]["reason"])
            if p["phase"] == "Pending" and not p["containers"]:
                unscheduled = True
    if reasons & K8S_CONFIG_REASONS or unscheduled:
        return "k8s_config_error"
    if reasons & APP_CRASH_REASONS:
        return "code_error"
    if all(w["ready_replicas"] >= (w["replicas"] or 1) for w in snapshot):
        return "healthy"
    return "starting"


def ask_hermes(app_name: str, snapshot: List[Dict[str, Any]], events: str, build_log: str,
               error: Optional[str], ready: bool, fallback_status: str) -> Optional[Dict[str, Any]]:
    allowed = ALLOWED_AI_STATUS_ON_ERROR if error else ALLOWED_AI_STATUS_AFTER_APPLY | {"healthy"}
    prompt = f"""
Bạn là Hermes - AI Agent kiểm tra tổng thể (read-only) của nền tảng Vibe Hosting (K3s + Nixpacks).
Cấu hình đã được AI khác viết và áp dụng. Nhiệm vụ của bạn CHỈ LÀ QUAN SÁT VÀ ĐÁNH GIÁ, không đề xuất lệnh để hệ thống tự chạy.

Hãy trả lời: ứng dụng "{app_name}" đã triển khai thành công chưa? Nếu chưa, lỗi nằm ở tầng nào.
Chỉ được chọn "status" trong danh sách sau: {", ".join(sorted(allowed))}
- "build_error": lỗi khi build image (cài thư viện, compile, nixpacks)
- "pipeline_error": lỗi hạ tầng của pipeline (git clone, docker push, kubectl apply...)
- "code_error": container đã chạy nhưng crash do mã nguồn / thiếu biến môi trường của ứng dụng
- "k8s_config_error": cấu hình K3s khiến Pod không start (image không kéo được, port, probe, secret, volume, tài nguyên)
- "starting": Pod đang ContainerCreating / PodInitializing (đang kéo image, khởi động) và CHƯA có dấu hiệu lỗi nào. Đây KHÔNG phải lỗi.
- "healthy": mọi Pod đã Ready

{"Pipeline báo lỗi ở trên, hãy xác định nguyên nhân từ log build." if error else "Image ĐÃ build và push thành công, manifest đã apply thành công. Tuyệt đối không kết luận lỗi build. Chỉ đánh giá trạng thái Pod."}
Chỉ dựa vào bằng chứng có trong dữ liệu bên dưới, không suy đoán.

[KẾT QUẢ KIỂM TRA TỰ ĐỘNG]
Lỗi pipeline: {error or "Không có"}
Rollout sẵn sàng: {ready}
Phân loại sơ bộ: {fallback_status}

[TRẠNG THÁI WORKLOAD / POD]
{json.dumps(snapshot, ensure_ascii=False, indent=1)[:9000]}

[SỰ KIỆN K3S GẦN NHẤT]
{events or "Không có"}

[CUỐI LOG BUILD]
{build_log[-4000:] or "Không có"}

BẮT BUỘC chỉ trả về JSON thuần, viết bằng tiếng Việt:
{{
  "status": "một trong: {" | ".join(sorted(allowed))}",
  "summary": "Kết luận 1-2 câu cho người dùng",
  "evidence": ["Dòng log / trạng thái cụ thể chứng minh kết luận"],
  "suggestions": ["Việc người dùng nên làm để sửa (để trống nếu healthy)"]
}}
"""
    try:
        return run_hermes_json(prompt, app_name="system", timeout=HERMES_VERIFY_TIMEOUT, max_models=HERMES_VERIFY_MAX_MODELS)
    except Exception as e:
        print(f"⚠️ [HERMES VERIFIER] Hermes không phản hồi: {e}", flush=True)
        return None


def verify_deployment(app_name: str, workloads: List[str], error: Optional[str] = None,
                      log: Optional[Callable[[str, str], None]] = None) -> Dict[str, Any]:
    """
    Kiểm tra tổng thể sau khi pipeline kết thúc. Nếu truyền `log`, báo cáo được in vào log build.
    Không bao giờ raise: lỗi khi kiểm tra chỉ làm báo cáo kém chi tiết hơn.
    """
    started = time.time()
    if log:
        log(app_name, "\n🩺 [HERMES VERIFIER] Đang kiểm tra tổng thể trạng thái ứng dụng trên K3s...")

    rollout = {}
    if not error:
        for w in workloads:
            rollout[w] = wait_for_rollout(w)
    ready = bool(workloads) and not error and all(r["ready"] for r in rollout.values())

    snapshot = [collect_workload(w) for w in workloads]
    events = collect_events([w.split("/")[-1] for w in workloads] or [app_name])
    build_log = read_build_log_tail(app_name)
    fallback_status = classify(snapshot, error)

    ai = ask_hermes(app_name, snapshot, events, build_log, error, ready, fallback_status) if HERMES_VERIFY_ENABLED else None

    # Trạng thái thực tế của K3s là căn cứ cuối cùng, Hermes chỉ được tinh chỉnh tầng lỗi khi chưa Ready
    status = fallback_status
    if ready:
        status = "healthy"
    elif ai and ai.get("status") in (ALLOWED_AI_STATUS_ON_ERROR if error else ALLOWED_AI_STATUS_AFTER_APPLY):
        status = ai["status"]
    elif status == "healthy":
        status = "starting"

    report = {
        "app_name": app_name,
        "ready": ready,
        "status": status,
        "status_label": STATUS_LABELS[status],
        "summary": (ai or {}).get("summary") or STATUS_LABELS[status],
        "evidence": [str(x) for x in (ai or {}).get("evidence", []) or []][:6],
        "suggestions": [str(x) for x in (ai or {}).get("suggestions", []) or []][:6],
        "analyzed_by": "hermes" if ai else "rule-based",
        "pipeline_error": redact_secrets(error) if error else None,
        "note": old_version_note(snapshot) if error else None,
        "workloads": [
            {
                "workload": w["workload"],
                "found": w["found"],
                "ready": f"{w.get('ready_replicas', 0)}/{w.get('replicas', 0)}" if w["found"] else "không tồn tại",
                "rollout": rollout.get(w["workload"], {}).get("message", ""),
                "pods": w.get("pods", []),
            }
            for w in snapshot
        ],
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "duration_seconds": round(time.time() - started, 1),
    }

    try:
        with open(report_path(app_name), "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
    except Exception:
        pass

    # Khi pipeline lỗi trước bước apply, revision đang có trên K3s là bản cũ => không gán kết luận cho nó
    if not error:
        record_revision_verdicts(app_name, snapshot, rollout, status)

    if log:
        log(app_name, format_report(report))
    return report


def revision_history(app_name: str, deployment: str) -> Optional[List[Dict[str, Any]]]:
    """
    Lịch sử revision của một Deployment, lấy từ ReplicaSet thật trên K3s (thời gian tạo, image, Pod Ready)
    kết hợp với kết luận Hermes đã ghi lại. Trả về None nếu Deployment không tồn tại.
    state: running (đang chạy ổn định) | starting | failed | previous (bản cũ)
    """
    info = collect_workload(f"deployment/{deployment}", with_logs=False)
    if not info["found"]:
        return None

    rs_res = _kubectl(["get", "rs", "-l", info.get("selector", ""), "-o", "json"])
    try:
        replicasets = json.loads(rs_res.stdout).get("items", []) if rs_res.returncode == 0 else []
    except Exception:
        replicasets = []

    verdicts = load_revision_verdicts(app_name).get(f"deployment/{deployment}", {})
    history = []
    for rs in replicasets:
        meta = rs.get("metadata", {})
        annotations = meta.get("annotations", {}) or {}
        revision = annotations.get("deployment.kubernetes.io/revision")
        if not revision or not revision.isdigit():
            continue
        desired = rs.get("spec", {}).get("replicas", 0) or 0
        ready = rs.get("status", {}).get("readyReplicas", 0) or 0
        containers = rs.get("spec", {}).get("template", {}).get("spec", {}).get("containers", []) or [{}]
        template_hash = (meta.get("labels", {}) or {}).get("pod-template-hash")
        verdict = verdicts.get(revision)
        verdict_failed = bool(verdict) and not verdict.get("ready") and verdict.get("status") not in ("starting", "unknown")
        is_current = revision == info.get("revision")

        if is_current:
            # Trạng thái thực tế đang chạy luôn được ưu tiên hơn kết luận cũ
            pods = [p for p in info.get("pods", []) if p.get("template_hash") == template_hash]
            if desired > 0 and ready >= desired:
                state = "running"
            elif verdict_failed or blocking_reasons({"found": True, "pods": pods}):
                state = "failed"
            else:
                state = "starting"
        else:
            state = "failed" if verdict_failed else "previous"

        history.append({
            "revision": int(revision),
            "cause": annotations.get("kubernetes.io/change-cause") or "Bản cập nhật tự động (CI/CD / Image Update)",
            "created_at": meta.get("creationTimestamp"),
            "image": containers[0].get("image"),
            "replicas": desired,
            "ready_replicas": ready,
            "is_current": is_current,
            "state": state,
            "verdict": verdict,
        })

    history.sort(key=lambda h: h["revision"], reverse=True)
    return history


def old_version_note(snapshot: List[Dict[str, Any]]) -> Optional[str]:
    """
    Pipeline lỗi trước khi bản mới lên K3s nhưng Deployment cũ vẫn Ready => web vẫn truy cập được.
    Nói rõ để người dùng không hiểu nhầm "1/1 Ready" là bản vừa build.
    """
    running = [w for w in snapshot if w.get("found") and w.get("ready_replicas", 0) > 0]
    if not running:
        return None
    revisions = ", ".join(
        f"{w['workload']} revision {w['revision']}" if w.get("revision") else w["workload"] for w in running
    )
    return f"Ứng dụng vẫn truy cập được vì K3s giữ nguyên phiên bản trước đó ({revisions}). Bản vừa build chưa được triển khai."


def format_report(report: Dict[str, Any]) -> str:
    lines = [
        "🩺 [HERMES VERIFIER] Kết quả kiểm tra tổng thể",
        f"   Trạng thái : {report['status_label']}",
    ]
    old_version = " — phiên bản cũ" if report.get("note") else ""
    for w in report["workloads"]:
        lines.append(f"   Workload   : {w['workload']} ({w['ready']} Ready{old_version})")
    if report.get("note"):
        lines.append(f"   Lưu ý      : {report['note']}")
    lines.append(f"   Đánh giá   : {report['summary']}")
    for e in report["evidence"]:
        lines.append(f"   Bằng chứng : - {e}")
    for s in report["suggestions"]:
        lines.append(f"   Gợi ý      : - {s}")
    lines.append(f"   (Phân tích bởi: {report['analyzed_by']}, {report['duration_seconds']}s)")
    return "\n".join(lines)


def finalize_pipeline(app_name: str, workloads: List[str], error: Optional[str] = None,
                      success_lines: Optional[List[str]] = None,
                      log: Optional[Callable[[str, str], None]] = None) -> bool:
    """
    Bước cuối của mọi pipeline: chạy Hermes Verifier rồi mới ghi dấu kết thúc cho Frontend.
    Dòng hoàn tất (success_lines) + DONE chỉ được ghi khi Pod thực sự Ready, ngược lại ghi ERROR.
    """
    log = log or builder_core.write_log
    try:
        ok = verify_deployment(app_name, workloads, error=error, log=log)["ready"]
    except Exception as e:
        log(app_name, f"⚠️ [HERMES VERIFIER] Không thể kiểm tra trạng thái: {e}")
        ok = error is None

    if ok:
        for line in success_lines or []:
            log(app_name, line)
        log(app_name, "DONE")
    else:
        log(app_name, f"=== [THẤT BẠI] {app_name} chưa chạy ổn định, xem báo cáo Hermes ở trên ===")
        log(app_name, "ERROR")
    # Dọn build cache/image cũ chạy nền, ghi log riêng để không chen vào log triển khai sau dấu DONE/ERROR
    docker_janitor.cleanup_async(
        app_name, lambda app, msg: builder_core.write_log(JANITOR_LOG, f"[{app}] {msg}"))
    return ok
