"""TC12: Deployment được bổ sung readinessProbe/preStop để cập nhật không gián đoạn"""
import json
import subprocess

import yaml

import rollout_safety as rs

MANIFEST = """apiVersion: apps/v1
kind: Deployment
metadata: {name: shop}
spec:
  replicas: 1
  selector: {matchLabels: {app: shop}}
  template:
    metadata: {labels: {app: shop}}
    spec:
      containers:
      - name: shop
        image: u/shop:1
        ports: [{containerPort: 3000}]
---
apiVersion: v1
kind: Service
metadata: {name: shop-svc}
spec:
  selector: {app: shop}
  ports: [{port: 80, targetPort: 3000}]
---
apiVersion: apps/v1
kind: StatefulSet
metadata: {name: shop-db}
spec:
  template:
    spec:
      containers:
      - name: db
        image: mysql:8.0
        ports: [{containerPort: 3306}]
"""


def _docs(text):
    return [d for d in yaml.safe_load_all(text) if d]


def test_deployment_gets_tcp_readiness_probe_and_prestop(tmp_path):
    f = tmp_path / "app.yaml"
    f.write_text(MANIFEST)
    assert rs.ensure_file(str(f)) is True
    dep, svc, db = _docs(f.read_text())
    c = dep["spec"]["template"]["spec"]["containers"][0]
    assert c["readinessProbe"]["tcpSocket"]["port"] == 3000
    assert c["lifecycle"]["preStop"]["exec"]["command"][-1].startswith("sleep")
    assert "readinessProbe" not in db["spec"]["template"]["spec"]["containers"][0]   # không đụng database
    assert rs.ensure_file(str(f)) is False   # chạy lại không đổi gì


def test_probe_uses_service_target_port_when_container_port_is_wrong(tmp_path):
    f = tmp_path / "app.yaml"
    f.write_text(MANIFEST.replace("targetPort: 3000", "targetPort: 8080"))
    rs.ensure_file(str(f))
    c = _docs(f.read_text())[0]["spec"]["template"]["spec"]["containers"][0]
    assert c["readinessProbe"]["tcpSocket"]["port"] == 8080


def test_existing_probe_is_kept(tmp_path):
    f = tmp_path / "app.yaml"
    f.write_text(MANIFEST.replace("ports: [{containerPort: 3000}]",
                                  "ports: [{containerPort: 3000}]\n        readinessProbe: {httpGet: {path: /health, port: 3000}}"))
    rs.ensure_file(str(f))
    c = _docs(f.read_text())[0]["spec"]["template"]["spec"]["containers"][0]
    assert c["readinessProbe"] == {"httpGet": {"path": "/health", "port": 3000}}


def test_container_without_port_is_left_alone(tmp_path):
    f = tmp_path / "worker.yaml"
    f.write_text(MANIFEST.split("---")[0].replace("        ports: [{containerPort: 3000}]\n", ""))
    assert rs.ensure_file(str(f)) is False


def test_broken_yaml_is_left_alone(tmp_path):
    f = tmp_path / "bad.yaml"
    f.write_text("kind: [")
    assert rs.ensure_file(str(f)) is False


def _kube(deploy, services):
    def run(cmd, **kw):
        if cmd[:3] == ["kubectl", "get", "deployment"]:
            return subprocess.CompletedProcess(cmd, 0, json.dumps(deploy), "")
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"items": services}), "")
    return run


def test_image_patch_adds_probe_for_running_deployment(monkeypatch):
    dep, svc, _ = _docs(MANIFEST)
    monkeypatch.setattr(rs.subprocess, "run", _kube(dep, [svc]))
    patch = rs.image_patch("shop", "u/shop:2")
    c = patch["spec"]["template"]["spec"]["containers"][0]
    assert c["name"] == "shop" and c["image"] == "u/shop:2"
    assert c["readinessProbe"]["tcpSocket"]["port"] == 3000 and "preStop" in c["lifecycle"]


def test_image_patch_is_none_when_already_hardened(monkeypatch):
    dep, svc, _ = _docs(MANIFEST)
    rs.harden_docs([dep, svc])
    monkeypatch.setattr(rs.subprocess, "run", _kube(dep, [svc]))
    assert rs.image_patch("shop", "u/shop:2") is None
