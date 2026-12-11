"""
Cập nhật không gián đoạn (TC12): Pod mới chỉ nhận traffic khi web server đã nghe cổng,
Pod cũ chờ vài giây sau khi bị gỡ khỏi Service rồi mới tắt.

Không có readinessProbe thì K3s coi Pod mới là Ready ngay khi container vừa chạy, Pod cũ bị tắt luôn,
trong khi server trong Pod mới chưa nghe cổng: đo ngày 11/12/2026 có 12/530 yêu cầu lỗi 502/timeout
trong khoảng 2,4 giây chuyển Pod.
"""
import json
import os
import subprocess
from typing import Any, Dict, List, Optional

import yaml

K8S_NAMESPACE = "default"
PRESTOP_SECONDS = 5


def readiness_probe(port: int) -> Dict[str, Any]:
    return {"tcpSocket": {"port": port}, "initialDelaySeconds": 1, "periodSeconds": 2,
            "timeoutSeconds": 2, "successThreshold": 1, "failureThreshold": 3}


def prestop_hook() -> Dict[str, Any]:
    # Image không có sh thì hook lỗi và K3s vẫn tắt Pod bình thường, không ảnh hưởng triển khai
    return {"preStop": {"exec": {"command": ["sh", "-c", f"sleep {PRESTOP_SECONDS}"]}}}


def _first_port(container: Dict[str, Any]) -> Optional[int]:
    for p in container.get("ports") or []:
        port = p.get("containerPort") if isinstance(p, dict) else None
        if isinstance(port, int) and 0 < port < 65536:
            return port
    return None


def _service_port(pod_labels: Dict[str, Any], services: List[Dict[str, Any]]) -> Optional[int]:
    """Cổng thật mà traffic đi vào: targetPort (số) của Service chọn đúng Pod này. containerPort chỉ là khai báo,
    nếu AI ghi sai mà Service vẫn trỏ đúng cổng thì probe theo containerPort sẽ làm app đang chạy bị gỡ khỏi Service"""
    for svc in services:
        spec = svc.get("spec") or {}
        selector = spec.get("selector") or {}
        if not selector or any(pod_labels.get(k) != v for k, v in selector.items()):
            continue
        for p in spec.get("ports") or []:
            tp = p.get("targetPort", p.get("port")) if isinstance(p, dict) else None
            if isinstance(tp, int) and 0 < tp < 65536:
                return tp
    return None


def _harden_container(container: Dict[str, Any], service_port: Optional[int] = None) -> bool:
    changed = False
    port = service_port or _first_port(container)
    if port and not container.get("readinessProbe"):
        container["readinessProbe"] = readiness_probe(port)
        changed = True
    if port and not (container.get("lifecycle") or {}).get("preStop"):
        container.setdefault("lifecycle", {}).update(prestop_hook())
        changed = True
    return changed


def harden_docs(docs: List[Any]) -> bool:
    """Bổ sung readinessProbe và preStop cho container web/backend của các Deployment (không đụng database)"""
    changed = False
    services = [d for d in docs if isinstance(d, dict) and d.get("kind") == "Service"]
    for doc in docs:
        if not isinstance(doc, dict) or doc.get("kind") != "Deployment":
            continue
        template = (doc.get("spec") or {}).get("template") or {}
        labels = (template.get("metadata") or {}).get("labels") or {}
        pod = template.get("spec") or {}
        containers = [c for c in pod.get("containers") or [] if isinstance(c, dict)]
        for i, c in enumerate(containers):
            # Service chỉ cho biết cổng của container chính (container đầu tiên)
            if _harden_container(c, _service_port(labels, services) if i == 0 else None):
                changed = True
    return changed


def ensure_file(path: str) -> bool:
    if not os.path.isfile(path):
        return False
    try:
        with open(path, "r", encoding="utf-8") as f:
            docs = [d for d in yaml.safe_load_all(f.read()) if d is not None]
    except (yaml.YAMLError, OSError):
        return False
    if not harden_docs(docs):
        return False
    with open(path, "w", encoding="utf-8") as f:
        f.write(yaml.safe_dump_all(docs, sort_keys=False, allow_unicode=True))
    return True


def image_patch(deploy_name: str, new_image: str, namespace: str = K8S_NAMESPACE) -> Optional[Dict[str, Any]]:
    """Patch đổi image kèm readinessProbe/preStop cho Deployment đang chạy chưa có chúng (app tạo trước bản vá này).
    Trả về None nếu Deployment đã đủ hoặc không đọc được, khi đó dùng `kubectl set image` như cũ."""
    try:
        res = subprocess.run(["kubectl", "get", "deployment", deploy_name, "-n", namespace, "-o", "json"],
                             capture_output=True, text=True, timeout=20)
        if res.returncode != 0:
            return None
        template = json.loads(res.stdout)["spec"]["template"]
        containers = template["spec"]["containers"]
        labels = (template.get("metadata") or {}).get("labels") or {}
        svc = subprocess.run(["kubectl", "get", "service", "-n", namespace, "-o", "json"],
                             capture_output=True, text=True, timeout=20)
        services = json.loads(svc.stdout).get("items", []) if svc.returncode == 0 else []
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None
    if not containers:
        return None
    c0 = dict(containers[0])
    if not _harden_container(c0, _service_port(labels, services)):
        return None
    entry = {"name": c0["name"], "image": new_image, "readinessProbe": c0["readinessProbe"]}
    if c0.get("lifecycle"):
        entry["lifecycle"] = c0["lifecycle"]
    return {"spec": {"template": {"spec": {"containers": [entry]}}}}
