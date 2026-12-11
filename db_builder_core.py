import os
import shutil
import subprocess
import time
import random
import string
import json
import re
import requests
from typing import Optional, Dict, Any, List

try:
    import yaml
except ImportError:
    yaml = None

from security import safe_join
from hermes_verifier import finalize_pipeline
from builder_core import write_log, run_cmd, new_image_tag, DOCKER_USER, BASE_WORKSPACE, K8S_NAMESPACE, HERMES_API_URL, HEADERS, FALLBACK_MODELS

def generate_db_password(length=12):
    chars = string.ascii_letters + string.digits
    return ''.join(random.choice(chars) for _ in range(length))

# --- HÀM TỰ ĐỘNG VÁ XUNG ĐỘT ESM & COMMONJS CHO REPO NODEJS BÊN THỨ BA ---
def auto_patch_nodejs_esm_conflicts(workspace_dir: str, app_name: str):
    """
    Tự động chuẩn hóa cú pháp 'export const/function' sang CommonJS (module.exports)
    nếu repository không khai báo 'type': 'module' trong package.json.
    """
    pkg_path = os.path.join(workspace_dir, "package.json")
    if not os.path.exists(pkg_path):
        return

    try:
        with open(pkg_path, "r", encoding="utf-8") as f:
            pkg_data = json.load(f)
            
        # Nếu project chạy chế độ CommonJS thuần
        if pkg_data.get("type") != "module":
            scan_dirs = [os.path.join(workspace_dir, "src"), workspace_dir]
            patched_files = set()

            for target_dir in scan_dirs:
                if not os.path.exists(target_dir):
                    continue
                for root, _, files in os.walk(target_dir):
                    if any(ign in root for ign in [".git", "node_modules", "dist", "build", "k8s"]):
                        continue
                    for file in files:
                        if file.endswith(".js"):
                            fpath = os.path.join(root, file)
                            if fpath in patched_files:
                                continue
                            try:
                                with open(fpath, "r", encoding="utf-8") as jf:
                                    content = jf.read()
                                
                                # Phát hiện từ khóa export const / let / var / function trong CommonJS
                                if re.search(r'^\s*export\s+(?:const|let|var|function|default)\s+', content, re.MULTILINE):
                                    write_log(app_name, f"   -> [Auto-Fix] Chuẩn hóa ESM sang CommonJS tại: {file}")
                                    
                                    # Lấy danh sách biến/hàm được export
                                    exported_vars = re.findall(r'^\s*export\s+(?:const|let|var|function)\s+([a-zA-Z0-9_$]+)', content, flags=re.MULTILINE)
                                    
                                    # Chuyển export const/function -> const/function
                                    content = re.sub(r'^\s*export\s+(const|let|var|function)\s+', r'\1 ', content, flags=re.MULTILINE)
                                    content = re.sub(r'^\s*export\s+default\s+', r'module.exports = ', content, flags=re.MULTILINE)
                                    
                                    if exported_vars and "module.exports" not in content:
                                        unique_vars = list(set(exported_vars))
                                        content += f"\n\nmodule.exports = {{\n  " + ",\n  ".join(unique_vars) + "\n};\n"
                                    
                                    with open(fpath, "w", encoding="utf-8") as jf:
                                        jf.write(content)
                                    patched_files.add(fpath)
                            except Exception:
                                pass
    except Exception as e:
        write_log(app_name, f"⚠️ Cảnh báo Auto-Patch Node.js: {e}")

# --- HÀM TỰ ĐỘNG NHẬN DIỆN CỔNG CHÍNH XÁC THEO MÃ NGUỒN ---
def detect_app_port(workspace_dir: str, ai_suggested_port: int = None) -> int:
    # 1. PHP (Laravel, Symfony, WordPress, v.v. - Nixpacks build Nginx/PHP-FPM lắng nghe cổng 80)
    if os.path.exists(os.path.join(workspace_dir, "composer.json")) or \
       os.path.exists(os.path.join(workspace_dir, "artisan")) or \
       os.path.exists(os.path.join(workspace_dir, "index.php")):
        return 80

    # 2. Java Spring Boot -> Mặc định 8080
    if os.path.exists(os.path.join(workspace_dir, "pom.xml")) or os.path.exists(os.path.join(workspace_dir, "build.gradle")):
        for root, _, files in os.walk(workspace_dir):
            for f in files:
                if f in ["application.properties", "application.yml", "application.yaml"]:
                    try:
                        with open(os.path.join(root, f), "r", encoding="utf-8") as pf:
                            m = re.search(r'(?:server\.port)\s*[:=]\s*(\d+)', pf.read())
                            if m:
                                return int(m.group(1))
                    except Exception:
                        pass
        return 8080

    # 3. NodeJS / Frontend SPA (React, Vite, Vue) / Express / NestJS
    pkg_path = os.path.join(workspace_dir, "package.json")
    if os.path.exists(pkg_path):
        try:
            with open(pkg_path, "r", encoding="utf-8") as f:
                pkg_data = json.load(f)
            deps = {**pkg_data.get("dependencies", {}), **pkg_data.get("devDependencies", {})}
            
            for env_name in [".env", ".env.local", ".env.production"]:
                env_file = os.path.join(workspace_dir, env_name)
                if os.path.exists(env_file):
                    with open(env_file, "r", encoding="utf-8") as ef:
                        m = re.search(r'^\s*PORT\s*=\s*(\d+)', ef.read(), re.MULTILINE)
                        if m:
                            return int(m.group(1))

            is_spa = any(k in deps for k in ["vite", "react", "vue", "@angular/core", "svelte"])
            has_node_server = any(k in deps for k in ["express", "@nestjs/core", "koa", "fastify", "socket.io"])
            
            if is_spa and not has_node_server:
                return 3000
            elif has_node_server:
                return 3000 if not ai_suggested_port else ai_suggested_port
        except Exception:
            pass

    # 4. Python
    if os.path.exists(os.path.join(workspace_dir, "requirements.txt")) or os.path.exists(os.path.join(workspace_dir, "Pipfile")):
        return 8000 if not ai_suggested_port else ai_suggested_port

    if ai_suggested_port and isinstance(ai_suggested_port, int) and ai_suggested_port > 0:
        return ai_suggested_port
        
    return 8080

# --- HÀM TRỘN CẤU HÌNH THÔNG MINH (BẢO TỒN DỮ LIỆU CỦA USER) ---
def merge_properties_content(orig_content: str, new_content: str) -> str:
    new_props = {}
    for line in new_content.splitlines():
        line_str = line.strip()
        if line_str and not line_str.startswith(('#', '!')):
            if '=' in line_str:
                k, v = line_str.split('=', 1)
                new_props[k.strip()] = v.strip()
            elif ':' in line_str:
                k, v = line_str.split(':', 1)
                new_props[k.strip()] = v.strip()
                
    if not new_props:
        return orig_content
        
    updated_lines = []
    seen_keys = set()
    for line in orig_content.splitlines():
        line_str = line.strip()
        if line_str and not line_str.startswith(('#', '!')):
            delimiter = '=' if '=' in line_str else (':' if ':' in line_str else None)
            if delimiter:
                k, _ = line_str.split(delimiter, 1)
                k = k.strip()
                if k in new_props:
                    updated_lines.append(f"{k}={new_props[k]}")
                    seen_keys.add(k)
                    continue
        updated_lines.append(line)
        
    for k, v in new_props.items():
        if k not in seen_keys:
            updated_lines.append(f"{k}={v}")
            
    return "\n".join(updated_lines) + "\n"

# --- HÀM TẠO DATABASE URL CHO MÃ NGUỒN MỞ ---
def build_database_url(db_info: dict) -> str:
    """Tạo chuỗi connection string DATABASE_URL cho mã nguồn mở"""
    db_type = db_info.get("type", "mysql").lower()
    user = db_info.get("user", "root")
    password = db_info.get("password", "")
    host = db_info.get("host", "localhost")
    port = db_info.get("port", 3306)
    db_name = db_info.get("db_name", "")

    if db_type in ["mysql", "mariadb"]:
        return f"mysql://{user}:{password}@{host}:{port}/{db_name}"
    elif db_type in ["postgresql", "postgres"]:
        return f"postgresql://{user}:{password}@{host}:{port}/{db_name}"
    elif db_type == "mongodb":
        return f"mongodb://{user}:{password}@{host}:{port}/{db_name}?authSource=admin"
    return ""

# --- HÀM TỰ ĐỘNG TIÊM CẤU HÌNH DATABASE VÀO FILE .ENV CHO REPO OPEN-SOURCE ---
def setup_opensource_env(workspace_dir: str, app_name: str, app_domain: str, db_info: dict) -> bool:
    """
    Tự động chuẩn bị và tiêm cấu hình Database vào file .env cho các dự án Open-Source chuẩn (Laravel, Node, Django,...).
    """
    env_file_path = os.path.join(workspace_dir, ".env")
    env_example_path = os.path.join(workspace_dir, ".env.example")

    if not os.path.exists(env_file_path) and os.path.exists(env_example_path):
        try:
            shutil.copyfile(env_example_path, env_file_path)
            write_log(app_name, "   -> [Auto-Config] Đã khởi tạo file .env từ .env.example")
        except Exception:
            pass

    if os.path.exists(env_file_path):
        try:
            db_type_val = db_info.get("type", "mysql").lower()
            db_conn = "pgsql" if db_type_val in ["postgresql", "postgres"] else ("mongodb" if db_type_val == "mongodb" else "mysql")
            db_url_val = build_database_url(db_info)

            with open(env_file_path, "r", encoding="utf-8", errors="ignore") as ef:
                env_lines = ef.read()

            replacements = {
                "DB_CONNECTION": db_conn,
                "DB_HOST": db_info.get("host", ""),
                "DB_PORT": str(db_info.get("port", 3306)),
                "DB_DATABASE": db_info.get("db_name", ""),
                "DB_USERNAME": db_info.get("user", ""),
                "DB_PASSWORD": db_info.get("password", ""),
                "DATABASE_URL": db_url_val,
                "APP_URL": f"https://{app_domain}"
            }

            for k, v in replacements.items():
                if not v:
                    continue
                if re.search(rf"^{k}\s*=", env_lines, re.MULTILINE):
                    env_lines = re.sub(rf"^{k}\s*=.*", f"{k}={v}", env_lines, flags=re.MULTILINE)
                else:
                    env_lines += f"\n{k}={v}"

            with open(env_file_path, "w", encoding="utf-8") as ef:
                ef.write(env_lines)
            write_log(app_name, f"   -> [Auto-Config .env] Đã cập nhật biến Database ({db_type_val.upper()}) vào file .env!")
            return True
        except Exception as e:
            write_log(app_name, f"   -> [Auto-Config .env Warning] {e}")
    return False

# --- HÀM GỌI AI ĐIỀU PHỐI (AGY HOẶC HERMES) ---
def call_hermes_ai(prompt_text: str, app_name: str, ai_provider: str = "agy", cwd: Optional[str] = None, timeout: int = 75) -> dict:
    from builder_core import call_ai_json
    return call_ai_json(prompt_text, app_name=app_name, cwd=cwd, timeout=timeout, ai_provider=ai_provider)

# --- THAM SỐ MYSQL/MARIADB THEO RAM CỦA GÓI ---
def db_container_memory_mi(app_name: str) -> int:
    """RAM (MiB) container database nhận được: phần chia đều của gói, app chưa có gói thì theo LimitRange (1Gi)"""
    try:
        import package_limits
        res = package_limits.get_resources(app_name)
        if res:
            return package_limits.memory_mi(package_limits.per_container(res, "db", True)["memory"])
        return package_limits.memory_mi(package_limits.DEFAULT_LIMIT_MEMORY)
    except Exception:
        return 1024


def db_memory_args(db_type: str, app_name: str) -> List[str]:
    """MySQL 8 cấu hình mặc định cần khoảng 400 MiB nên bị OOMKilled ở gói Nhỏ (128 MiB mỗi container).
    Tắt performance_schema, binlog, X Plugin và co buffer pool theo RAM thực có (1/8, từ 16M đến 512M)"""
    mem = db_container_memory_mi(app_name)
    pool = max(16, min(512, mem // 8))
    args = [
        "--performance-schema=OFF",
        f"--innodb-buffer-pool-size={pool}M",
        "--innodb-log-buffer-size=4M",
        "--key-buffer-size=4M",
        f"--max-connections={40 if mem <= 256 else 100}",
        "--table-open-cache=128",
        "--table-definition-cache=256",
        "--thread-cache-size=4",
        "--tmp-table-size=8M",
        "--max-heap-table-size=8M",
        "--skip-log-bin",
    ]
    if db_type == "mysql":
        # User của app dùng mysql_native_password: caching_sha2_password (mặc định MySQL 8) bắt client không TLS
        # phải xin khóa RSA, mysql2 bản mới từ chối nên backend Node không kết nối được sau mỗi lần DB khởi động lại
        args += ["--skip-mysqlx", "--innodb-redo-log-capacity=33554432",
                 "--authentication-policy=mysql_native_password"]
    return args

# --- BỘ ĐỊNH TUYẾN DATABASE ---
def get_db_strategy(db_type: str, app_name: str, db_password: str, workspace_dir: str):
    db_type = db_type.lower()
    app_user = app_name.replace("-", "_")[:16]
    
    if db_type == "mysql":
        return {
            "image": "mysql:8.0",
            "port": 3306,
            "db_name_env": "MYSQL_DATABASE",
            "db_pass_env": "MYSQL_PASSWORD",
            "db_user": app_user,
            "mount_path": "/var/lib/mysql",
            "extra_env": [
                {"name": "MYSQL_USER", "value": app_user},
                {"name": "MYSQL_ROOT_PASSWORD", "value": generate_db_password(16)}
            ],
            "args": db_memory_args("mysql", app_name),
            "connection_info": {"host": f"{app_name}-db-svc", "user": app_user, "port": 3306, "type": "mysql"}
        }
    elif db_type == "mariadb":
        return {
            "image": "mariadb:10.11",
            "port": 3306,
            "db_name_env": "MARIADB_DATABASE",
            "db_pass_env": "MARIADB_PASSWORD",
            "db_user": app_user,
            "mount_path": "/var/lib/mysql",
            "extra_env": [
                {"name": "MARIADB_USER", "value": app_user},
                {"name": "MARIADB_ROOT_PASSWORD", "value": generate_db_password(16)}
            ],
            "args": db_memory_args("mariadb", app_name),
            "connection_info": {"host": f"{app_name}-db-svc", "user": app_user, "port": 3306, "type": "mariadb"}
        }
    elif db_type == "postgresql":
        return {
            "image": "postgres:15",
            "port": 5432,
            "db_name_env": "POSTGRES_DB",
            "db_pass_env": "POSTGRES_PASSWORD",
            "db_user": app_user,
            "mount_path": "/var/lib/postgresql/data",
            "extra_env": [{"name": "POSTGRES_USER", "value": app_user}],
            "connection_info": {"host": f"{app_name}-db-svc", "user": app_user, "port": 5432, "type": "postgresql"}
        }
    elif db_type == "mongodb":
        return {
            "image": "mongo:6.0",
            "port": 27017,
            "db_name_env": "MONGO_INITDB_DATABASE",
            "db_pass_env": "MONGO_INITDB_ROOT_PASSWORD",
            "db_user": "root",
            "mount_path": "/data/db",
            "extra_env": [{"name": "MONGO_INITDB_ROOT_USERNAME", "value": "root"}],
            "connection_info": {"host": f"{app_name}-db-svc", "user": "root", "port": 27017, "type": "mongodb", "uri": f"mongodb://root:{{password}}@{app_name}-db-svc:27017/{app_name}_db?authSource=admin"}
        }
    elif db_type == "redis":
        return {
            "image": "redis:7.2",
            "port": 6379,
            "db_name_env": "REDIS_DB_DUMMY", 
            "db_pass_env": "REDIS_PASSWORD_DUMMY",
            "db_user": "default",
            "mount_path": "/data",
            "custom_command": ["redis-server", "--requirepass", db_password, "--appendonly", "yes"],
            "connection_info": {"host": f"{app_name}-db-svc", "user": "default", "port": 6379, "type": "redis"}
        }
    else:
        raise ValueError(f"Loại Database '{db_type}' chưa được hỗ trợ.")

def generate_db_manifest(app_name: str, db_password: str, workspace_dir: str, strategy: dict):
    db_name = f"{app_name}_db".replace("-", "_")
    env_vars_yaml = f"""
        - name: {strategy['db_pass_env']}
          value: "{db_password}"
        - name: {strategy['db_name_env']}
          value: "{db_name}"
    """
    if "extra_env" in strategy:
        for env in strategy["extra_env"]:
            env_vars_yaml += f"""
        - name: {env['name']}
          value: "{env['value']}"
"""
    command_yaml = ""
    if "custom_command" in strategy:
        cmd_list = [f'"{c}"' for c in strategy['custom_command']]
        command_yaml = f"        command: [{', '.join(cmd_list)}]"
    elif strategy.get("args"):
        command_yaml = f"        args: [{', '.join(json.dumps(a) for a in strategy['args'])}]"

    yaml_content = f"""apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: {app_name}-db-pvc
  namespace: {K8S_NAMESPACE}
  labels:
    app: {app_name}-db
spec:
  accessModes:
    - ReadWriteOnce
  resources:
    requests:
      storage: 1Gi
---
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: {app_name}-db
  namespace: {K8S_NAMESPACE}
  labels:
    app: {app_name}-db
spec:
  serviceName: "{app_name}-db-svc"
  replicas: 1
  selector:
    matchLabels:
      app: {app_name}-db
  template:
    metadata:
      labels:
        app: {app_name}-db
    spec:
      containers:
      - name: db-container
        image: {strategy['image']}
{command_yaml}
        env:{env_vars_yaml}
        ports:
        - containerPort: {strategy['port']}
        volumeMounts:
        - name: db-storage
          mountPath: {strategy['mount_path']}
      volumes:
      - name: db-storage
        persistentVolumeClaim:
          claimName: {app_name}-db-pvc
---
apiVersion: v1
kind: Service
metadata:
  name: {app_name}-db-svc
  namespace: {K8S_NAMESPACE}
  labels:
    app: {app_name}-db
spec:
  selector:
    app: {app_name}-db
  ports:
    - protocol: TCP
      port: {strategy['port']}
      targetPort: {strategy['port']}
"""
    k8s_dir = f"{workspace_dir}/k8s"
    os.makedirs(k8s_dir, exist_ok=True)
    with open(f"{k8s_dir}/db.yaml", "w", encoding="utf-8") as f:
        f.write(yaml_content)

# --- TEMPLATE CHUẨN KUBERNETES MANIFESTS ---
def generate_standard_deployment(app_name: str, image_tag: str, target_port: int, db_info: dict = None) -> str:
    env_lines = [
        f'        - name: PORT\n          value: "{target_port}"',
        f'        - name: SERVER_PORT\n          value: "{target_port}"',
    ]

    if db_info:
        db_type = db_info.get("type", "").lower()
        db_host = db_info.get("host", "")
        db_port = str(db_info.get("port", 3306))
        db_user = db_info.get("user", "")
        db_pass = db_info.get("password", "")
        db_name = db_info.get("db_name", "")

        env_lines.extend([
            f'        - name: DB_HOST\n          value: "{db_host}"',
            f'        - name: DB_PORT\n          value: "{db_port}"',
            f'        - name: DB_USER\n          value: "{db_user}"',
            f'        - name: DB_PASS\n          value: "{db_pass}"',
            f'        - name: DB_PASSWORD\n          value: "{db_pass}"',
            f'        - name: DB_NAME\n          value: "{db_name}"',
            f'        - name: DB_USERNAME\n          value: "{db_user}"',
            f'        - name: DB_DATABASE\n          value: "{db_name}"',
        ])
        db_url = build_database_url({**db_info, "type": db_type})
        if db_url:
            env_lines.append(f'        - name: DATABASE_URL\n          value: "{db_url}"')
        if db_type in ["mysql", "mariadb"]:
            for k, v in (("MYSQL_HOST", db_host), ("MYSQL_PORT", db_port), ("MYSQL_USER", db_user),
                         ("MYSQL_PASSWORD", db_pass), ("MYSQL_DATABASE", db_name)):
                env_lines.append(f'        - name: {k}\n          value: "{v}"')
        elif db_type == "postgresql":
            for k, v in (("PGHOST", db_host), ("PGPORT", db_port), ("PGUSER", db_user),
                         ("PGPASSWORD", db_pass), ("PGDATABASE", db_name)):
                env_lines.append(f'        - name: {k}\n          value: "{v}"')

        if db_type in ["mysql", "mariadb"]:
            jdbc_url = f"jdbc:mysql://{db_host}:{db_port}/{db_name}?createDatabaseIfNotExist=true&useSSL=false&allowPublicKeyRetrieval=true"
            env_lines.extend([
                f'        - name: DB_URL\n          value: "{jdbc_url}"',
                f'        - name: SPRING_DATASOURCE_URL\n          value: "{jdbc_url}"',
                f'        - name: SPRING_DATASOURCE_USERNAME\n          value: "{db_user}"',
                f'        - name: SPRING_DATASOURCE_PASSWORD\n          value: "{db_pass}"'
            ])
        elif db_type == "postgresql":
            jdbc_url = f"jdbc:postgresql://{db_host}:{db_port}/{db_name}"
            env_lines.extend([
                f'        - name: DB_URL\n          value: "{jdbc_url}"',
                f'        - name: SPRING_DATASOURCE_URL\n          value: "{jdbc_url}"',
                f'        - name: SPRING_DATASOURCE_USERNAME\n          value: "{db_user}"',
                f'        - name: SPRING_DATASOURCE_PASSWORD\n          value: "{db_pass}"'
            ])
        elif db_type == "mongodb":
            mongo_uri = db_info.get("uri", f"mongodb://{db_user}:{db_pass}@{db_host}:{db_port}/{db_name}?authSource=admin")
            env_lines.extend([
                f'        - name: MONGO_URI\n          value: "{mongo_uri}"',
                f'        - name: MONGODB_URI\n          value: "{mongo_uri}"',
                f'        - name: SPRING_DATA_MONGODB_URI\n          value: "{mongo_uri}"'
            ])

    env_yaml = "\n".join(env_lines)

    return f"""apiVersion: apps/v1
kind: Deployment
metadata:
  name: {app_name}
  namespace: {K8S_NAMESPACE}
  labels:
    app: {app_name}
spec:
  replicas: 1
  selector:
    matchLabels:
      app: {app_name}
  template:
    metadata:
      labels:
        app: {app_name}
    spec:
      imagePullSecrets:
      - name: regcred
      containers:
      - name: {app_name}
        image: {image_tag}
        imagePullPolicy: Always
        ports:
        - containerPort: {target_port}
        env:
{env_yaml}
"""

def generate_standard_service(app_name: str, target_port: int) -> str:
    return f"""apiVersion: v1
kind: Service
metadata:
  name: {app_name}-svc
  namespace: {K8S_NAMESPACE}
  labels:
    app: {app_name}
spec:
  selector:
    app: {app_name}
  ports:
    - protocol: TCP
      port: 80
      targetPort: {target_port}
"""

def generate_standard_ingress(app_name: str, app_domain: str) -> str:
    return f"""apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: {app_name}-ingress
  namespace: {K8S_NAMESPACE}
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt-prod
spec:
  tls:
  - hosts:
    - {app_domain}
    secretName: {app_name}-tls
  rules:
  - host: {app_domain}
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: {app_name}-svc
            port:
              number: 80
"""

# --- HÀM NẠP BACKUP DATABASE ---
DB_IMPORT_WAIT_SECONDS = int(os.getenv("DB_IMPORT_WAIT_SECONDS", "360"))
DB_IMPORT_POLL_SECONDS = 3
# Image MariaDB 11 chỉ còn lệnh "mariadb", image MySQL chỉ có "mysql"
_MYSQL_CLIENT = '"$(command -v mariadb || command -v mysql)"'


def _kubectl_exec(pod: str, argv: List[str], timeout: int, env: Optional[Dict[str, str]] = None) -> subprocess.CompletedProcess:
    """kubectl exec không qua shell của máy chủ. Mật khẩu đi qua biến môi trường trong Pod (env ...),
    không nằm trong chuỗi lệnh nên không lọt vào thông báo lỗi"""
    prefix = ["env"] + [f"{k}={v}" for k, v in (env or {}).items()] if env else []
    return subprocess.run(["kubectl", "exec", pod, "-n", K8S_NAMESPACE, "--"] + prefix + argv,
                          capture_output=True, text=True, timeout=timeout)


def _db_ready_argv(db_type: str, user: str, db_name: str) -> Optional[List[str]]:
    if db_type in ("mysql", "mariadb"):
        # Kết nối TCP: lúc khởi tạo, image MySQL/MariaDB chạy một server tạm chỉ nghe qua socket,
        # nên chỉ khi server thật đã chạy thì lệnh này mới thành công
        return ["sh", "-c", _MYSQL_CLIENT + ' -h 127.0.0.1 -u "$0" -e "SELECT 1" "$1"', user, db_name]
    if db_type == "postgresql":
        return ["psql", "-h", "127.0.0.1", "-U", user, "-d", db_name, "-c", "SELECT 1;"]
    if db_type == "mongodb":
        return ["mongosh", "--quiet", "--eval", "db.adminCommand('ping')"]
    return None


def _error_lines(stderr: str, limit: int = 6) -> List[str]:
    lines = [ln.strip() for ln in (stderr or "").splitlines()
             if ln.strip() and "Using a password on the command line" not in ln and not ln.startswith("mysql: [Warning]")]
    return lines[:limit]


def import_backup_to_db(db_type: str, db_pod_name: str, db_password: str, db_name: str, user: str, backup_file_path: str, app_name: str) -> Dict[str, Any]:
    """
    Nạp file backup vào database của app:
    1. Chờ database thật sự nhận kết nối TCP (MySQL 8 ở gói nhỏ có thể mất 2–3 phút khởi tạo lần đầu).
    2. Sao chép file vào Pod bằng kubectl cp rồi nạp tại chỗ (tránh lỗi stdin của kubectl exec).
    3. Câu lệnh SQL lỗi không làm dừng các câu sau (--force); số lỗi và nội dung lỗi được ghi vào log,
       mật khẩu không bao giờ xuất hiện trong log.
    Trả về {"status": "skipped" | "success" | "partial" | "error", ...} để luồng deploy ghi nhận.
    """
    if not backup_file_path or not os.path.exists(backup_file_path):
        return {"status": "skipped"}

    db_type_lower = db_type.lower()
    file_name = os.path.basename(backup_file_path)
    file_size_mb = os.path.getsize(backup_file_path) / (1024 * 1024)
    write_log(app_name, f"\n[DB Backup] Đang nạp dữ liệu từ file ({file_name} - {file_size_mb:.2f} MB) vào {db_type.upper()}...")
    pw_env = {"MYSQL_PWD": db_password} if db_type_lower in ("mysql", "mariadb") else {"PGPASSWORD": db_password} if db_type_lower == "postgresql" else None

    # Bước A: chờ database nhận kết nối
    write_log(app_name, f"[DB Backup] Đang chờ {db_type.upper()} nhận kết nối (tối đa {DB_IMPORT_WAIT_SECONDS} giây)...")
    ready_argv = _db_ready_argv(db_type_lower, user, db_name)
    ready = ready_argv is None
    started = time.time()
    while not ready and time.time() - started < DB_IMPORT_WAIT_SECONDS:
        try:
            if _kubectl_exec(db_pod_name, ready_argv, timeout=15, env=pw_env).returncode == 0:
                ready = True
                break
        except Exception:
            pass
        time.sleep(DB_IMPORT_POLL_SECONDS)
    waited = int(time.time() - started)
    if not ready:
        msg = f"{db_type.upper()} chưa nhận kết nối sau {waited} giây, không nạp file backup"
        write_log(app_name, f"❌ [DB Backup] {msg}. Database đang trống; hãy nạp lại file sau khi database chạy ổn định.")
        return {"status": "error", "message": msg}
    write_log(app_name, f"✅ [DB Backup] {db_type.upper()} đã nhận kết nối sau {waited} giây.")

    # Bước B: sao chép file vào Pod rồi nạp tại chỗ
    temp_target_in_pod = f"/tmp/restore_{int(time.time())}.sql"
    clean_local_path = None
    try:
        if db_type_lower in ["mysql", "mariadb"]:
            write_log(app_name, "[DB Backup] Chuẩn hóa mã lệnh SQL (lọc bỏ USE/CREATE DATABASE)...")
            clean_local_path = f"/tmp/{app_name}_clean_restore_{int(time.time())}.sql"
            with open(backup_file_path, "r", encoding="utf-8", errors="ignore") as fin, \
                 open(clean_local_path, "w", encoding="utf-8") as fout:
                for line in fin:
                    stripped = line.strip().upper()
                    if stripped.startswith("CREATE DATABASE") or stripped.startswith("USE "):
                        continue
                    fout.write(line)
            source_file = clean_local_path
            import_argv = ["sh", "-c", _MYSQL_CLIENT + ' -h 127.0.0.1 -u "$0" --force "$1" < "$2"',
                           user, db_name, temp_target_in_pod]
            count_argv = ["sh", "-c", _MYSQL_CLIENT + ' -h 127.0.0.1 -u "$0" -N -e '
                          '"SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()" "$1"', user, db_name]
        elif db_type_lower == "postgresql":
            source_file = backup_file_path
            import_argv = ["psql", "-h", "127.0.0.1", "-U", user, "-d", db_name, "-v", "ON_ERROR_STOP=0", "-f", temp_target_in_pod]
            count_argv = ["psql", "-h", "127.0.0.1", "-U", user, "-d", db_name, "-tAc",
                          "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='public'"]
        elif db_type_lower == "mongodb":
            source_file = backup_file_path
            import_argv = ["sh", "-c", 'mongorestore --username root --password "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --archive="$0" --gzip',
                           temp_target_in_pod]
            count_argv = None
        else:
            write_log(app_name, f"   -> Chưa hỗ trợ nạp tự động cho loại DB '{db_type}'.")
            return {"status": "skipped"}

        write_log(app_name, f"[DB Backup] Đang sao chép file backup ({os.path.getsize(source_file) / (1024*1024):.2f} MB) vào {db_pod_name}...")
        subprocess.run(["kubectl", "cp", source_file, f"{K8S_NAMESPACE}/{db_pod_name}:{temp_target_in_pod}"],
                       check=True, capture_output=True, text=True, timeout=180)

        write_log(app_name, f"[DB Backup] Đang thực thi nạp dữ liệu vào Database '{db_name}'...")
        res = _kubectl_exec(db_pod_name, import_argv, timeout=600, env=pw_env)
        errors = _error_lines(res.stderr, limit=1000)
        if db_type_lower == "postgresql":
            errors = [e for e in errors if "ERROR" in e]
        tables = None
        if count_argv:
            cnt = _kubectl_exec(db_pod_name, count_argv, timeout=30, env=pw_env)
            if cnt.returncode == 0 and cnt.stdout.strip().isdigit():
                tables = int(cnt.stdout.strip())
        table_note = f" Database hiện có {tables} bảng." if tables is not None else ""

        if res.returncode == 0 and not errors:
            write_log(app_name, f"   -> Nạp dữ liệu backup thành công.{table_note}")
            return {"status": "success", "tables": tables}
        write_log(app_name, f"⚠️ [DB Backup] File backup có {len(errors)} câu lệnh lỗi (mã thoát {res.returncode}); "
                            f"các câu lệnh hợp lệ khác vẫn được nạp.{table_note} Lỗi đầu tiên:")
        for line in errors[:6]:
            write_log(app_name, f"   {line[:300]}")
        return {"status": "partial", "errors": len(errors), "tables": tables}

    except subprocess.TimeoutExpired:
        write_log(app_name, "❌ [DB Backup] Quá thời gian chờ khi nạp file backup. Hệ thống tiếp tục các bước deploy...")
        return {"status": "error", "message": "timeout"}
    except subprocess.CalledProcessError as e:
        detail = "; ".join(_error_lines(e.stderr, limit=3)) or f"mã thoát {e.returncode}"
        write_log(app_name, f"❌ [DB Backup] Không sao chép được file backup vào Pod: {detail}")
        return {"status": "error", "message": detail}
    except Exception as e:
        write_log(app_name, f"❌ [DB Backup] Lỗi khi nạp file backup: {type(e).__name__}: {e}")
        return {"status": "error", "message": str(e)}
    finally:
        try:
            _kubectl_exec(db_pod_name, ["rm", "-f", temp_target_in_pod], timeout=15)
        except Exception:
            pass
        if clean_local_path and os.path.exists(clean_local_path):
            try:
                os.remove(clean_local_path)
            except Exception:
                pass

# --- AI VÁ MÃ NGUỒN CHO BACKEND ---
# --- VÁ CẤU HÌNH DATABASE VIẾT CỨNG TRONG REPO (KHÔNG CẦN AI) ---
_PATCH_SKIP_DIRS = {".git", "node_modules", "vendor", "venv", ".venv", "dist", "build", "target", "k8s", ".next", "__pycache__"}
_PATCH_EXTS = (".js", ".cjs", ".mjs", ".ts", ".py", ".php", ".properties", ".yml", ".yaml", ".json", ".env")
_DB_HINT = re.compile(r"mysql|mariadb|sequelize|knex|typeorm|postgres|\bpg\b|mongoose|mongodb|datasource|DB_HOST|createPool|createConnection|SQLALCHEMY", re.I)
_LOCAL_HOST = r"(?:localhost|127\.0\.0\.1)"
_URL_SCHEMES = {"mysql": "mysql", "mariadb": "mysql", "postgresql": "postgresql", "postgres": "postgresql", "mongodb": "mongodb"}


def _db_config_files(workspace_dir: str) -> List[str]:
    found = []
    for root, dirs, files in os.walk(workspace_dir):
        dirs[:] = [d for d in dirs if d not in _PATCH_SKIP_DIRS]
        for name in files:
            if name.startswith(".env") or name.endswith(_PATCH_EXTS):
                path = os.path.join(root, name)
                try:
                    if os.path.getsize(path) <= 200_000:
                        found.append(path)
                except OSError:
                    pass
    return found


def patch_db_config_text(text: str, db_info: dict) -> str:
    """Thay host localhost/127.0.0.1 cùng user, mật khẩu, tên database viết cứng trong file cấu hình
    bằng thông tin Database nội bộ trên K3s. Chỉ đụng tới chuỗi hằng, không đổi biểu thức đọc biến môi trường"""
    host, port = db_info["host"], str(db_info["port"])
    user, password, db_name = db_info["user"], db_info["password"], db_info["db_name"]
    db_type = db_info.get("type", "mysql").lower()
    scheme = _URL_SCHEMES.get(db_type, "mysql")
    if not re.search(_LOCAL_HOST, text):
        return text
    original = text

    # JDBC: jdbc:mysql://localhost:3306/shop
    jdbc_type = "postgresql" if scheme == "postgresql" else "mysql"
    text = re.sub(rf"jdbc:(?:mysql|mariadb|postgresql)://{_LOCAL_HOST}(?::\d+)?/[\w\-]*",
                  f"jdbc:{jdbc_type}://{host}:{port}/{db_name}", text)
    # URL kết nối: mysql://root:pw@localhost:3306/shop, mysql+pymysql://..., postgresql://...
    def _url(m):
        prefix = m.group(1)
        tail = m.group(2) or ""
        base = build_database_url({**db_info, "type": db_type})
        return prefix + base.split("://", 1)[1] + tail
    text = re.sub(rf"(?<!jdbc:)((?:{scheme}|mysql|mariadb|postgres|postgresql|mongodb)(?:\+\w+)?://)[^\s'\"`@/]*@?{_LOCAL_HOST}(?::\d+)?/[\w\-]*(\?[^\s'\"`]*)?",
                  _url, text)
    # Khóa host trong .env, .properties, .yml: DB_HOST=localhost, host: 127.0.0.1
    text = re.sub(rf"(?im)^([ \t]*[\w.\-]*(?:host|hostname|server)[ \t]*[=:][ \t]*['\"]?){_LOCAL_HOST}(['\"]?[ \t]*)$",
                  rf"\g<1>{host}\g<2>", text)
    # Chuỗi hằng trong mã nguồn: host: 'localhost', process.env.DB_HOST || 'localhost', getenv("MYSQL_HOST", "localhost").
    # Không thay 'localhost' ở chỗ khác (vd app.listen) để không đổi địa chỉ lắng nghe của web server
    text = re.sub(rf"((?<![\w.])['\"]?host(?:name)?['\"]?\s*[:=]\s*)(['\"]){_LOCAL_HOST}\2",
                  lambda m: f"{m.group(1)}{m.group(2)}{host}{m.group(2)}", text, flags=re.I)
    text = re.sub(rf"((?:DB|MYSQL|MARIADB|DATABASE|PG|POSTGRES|MONGO)\w*HOST\w*['\"]?\]?\s*(?:\|\||\?\?|,|\bor\b)\s*)(['\"]){_LOCAL_HOST}\2",
                  lambda m: f"{m.group(1)}{m.group(2)}{host}{m.group(2)}", text, flags=re.I)
    if text == original:
        return text
    # Cổng mặc định của loại DB khác (3306 <-> 5432) trong khóa port
    text = re.sub(r"(?i)(\bport\b['\"]?\s*[=:]\s*['\"]?)(3306|5432|27017)\b", rf"\g<1>{port}", text)
    # User, mật khẩu, tên DB viết cứng ngay trong file vừa vá host
    for keys, value in ((r"user|username|DB_USER|DB_USERNAME|MYSQL_USER", user),
                        (r"password|DB_PASS|DB_PASSWORD|MYSQL_PASSWORD", password),
                        (r"database|dbname|db_name|DB_NAME|DB_DATABASE|MYSQL_DATABASE", db_name)):
        # object literal / dict: user: 'root', "password": ""
        text = re.sub(rf"((?<![\w.])['\"]?(?:{keys})['\"]?\s*:\s*)(['\"])[^'\"\n]*\2",
                      lambda m, v=value: f"{m.group(1)}{m.group(2)}{v}{m.group(2)}", text)
        # .env / .properties: DB_USER=root
        text = re.sub(rf"(?im)^([ \t]*(?:[\w\-]+\.)*(?:{keys})[ \t]*(?:=[ \t]*|:[ \t]*(?=\S)))['\"]?[^'\"\n]*['\"]?[ \t]*$",
                      lambda m, v=value: f"{m.group(1)}{v}", text)
        # fallback trong mã: process.env.DB_USER || 'root', os.getenv("DB_USER", "root")
        text = re.sub(rf"(env(?:\.|\[['\"]|\(['\"]|\.get\(['\"])(?:{keys})(?:['\"]\]|['\"])?\s*(?:\|\||\?\?|,|or)\s*)(['\"])[^'\"\n]*\2",
                      lambda m, v=value: f"{m.group(1)}{m.group(2)}{v}{m.group(2)}", text, flags=re.I)
    return text


def patch_repo_db_config(workspace_dir: str, app_name: str, db_info: dict) -> List[str]:
    """Quét file cấu hình có dấu hiệu kết nối DB và vá về Database nội bộ; trả về danh sách file đã sửa"""
    changed = []
    for path in _db_config_files(workspace_dir):
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError):
            continue
        name = os.path.basename(path)
        is_cfg = name.startswith(".env") or name.endswith((".properties", ".yml", ".yaml"))
        if not is_cfg and not _DB_HINT.search(text):
            continue
        new_text = patch_db_config_text(text, db_info)
        if new_text != text:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new_text)
            changed.append(os.path.relpath(path, workspace_dir))
    for rel in changed:
        write_log(app_name, f"   -> [Auto-Config] Đã trỏ cấu hình Database trong {rel} về {db_info['host']}")
    return changed

def analyze_and_fix_backend(workspace_dir: str, app_name: str, app_domain: str, db_info: dict, ai_provider: str = "agy"):
    write_log(app_name, f"[AI ({ai_provider.upper()})] Đang phân tích mã nguồn Backend và cấu hình kết nối DB...")

    # 0. Tự động nhận diện và vá cấu hình WordPress (wp-config.php / wp-config-sample.php)
    wp_config_path = os.path.join(workspace_dir, "wp-config.php")
    wp_sample_path = os.path.join(workspace_dir, "wp-config-sample.php")
    target_wp = wp_config_path if os.path.exists(wp_config_path) else (wp_sample_path if os.path.exists(wp_sample_path) else None)
    if target_wp:
        try:
            with open(target_wp, "r", encoding="utf-8", errors="ignore") as f:
                wp_text = f.read()
            host_str = f"{db_info['host']}:{db_info['port']}"
            wp_text = re.sub(r"define\s*\(\s*['\"]DB_NAME['\"]\s*,\s*['\"][^'\"]*['\"]\s*\);", f"define( 'DB_NAME', '{db_info['db_name']}' );", wp_text)
            wp_text = re.sub(r"define\s*\(\s*['\"]DB_USER['\"]\s*,\s*['\"][^'\"]*['\"]\s*\);", f"define( 'DB_USER', '{db_info['user']}' );", wp_text)
            wp_text = re.sub(r"define\s*\(\s*['\"]DB_PASSWORD['\"]\s*,\s*['\"][^'\"]*['\"]\s*\);", f"define( 'DB_PASSWORD', '{db_info['password']}' );", wp_text)
            wp_text = re.sub(r"define\s*\(\s*['\"]DB_HOST['\"]\s*,\s*['\"][^'\"]*['\"]\s*\);", f"define( 'DB_HOST', '{host_str}' );", wp_text)
            with open(wp_config_path, "w", encoding="utf-8") as f:
                f.write(wp_text)
            write_log(app_name, "   -> [Auto-Patch WordPress] Đã tự động cấu hình Database vào wp-config.php thành công!")
        except Exception as e:
            write_log(app_name, f"   -> [Auto-Patch WordPress Warning] {e}")

    # Chuẩn bị file .env từ .env.example nếu chưa có
    env_file = os.path.join(workspace_dir, ".env")
    env_example = os.path.join(workspace_dir, ".env.example")
    if not os.path.exists(env_file) and os.path.exists(env_example):
        try:
            shutil.copyfile(env_example, env_file)
        except Exception:
            pass

    code_context = ""
    for root, dirs, files in os.walk(workspace_dir):
        if any(ignored in root for ignored in [".git", "node_modules", "venv", "vendor", "target", "k8s"]):
            continue
        for file in files:
            if file in [
                "pom.xml", "build.gradle", "package.json", "requirements.txt", "Pipfile", "composer.json",
                "application.properties", "application.yml", "application.yaml", ".env", ".env.example",
                "database.php", "wp-config.php", "wp-config-sample.php"
            ]:
                try:
                    with open(os.path.join(root, file), "r", encoding="utf-8") as f:
                        code_context += f"\n\n--- File: {file} ---\n" + f.read()[:2000]
                except Exception:
                    pass

    prompt = f"""
Bạn là Kỹ sư DevOps AI.
Nhiệm vụ: Phân tích Backend và cấu hình kết nối Database {db_info['type'].upper()}.
Tên dự án: {app_name}
Domain: {app_domain}

[THÔNG TIN DATABASE NỘI BỘ]
Loại DB: {db_info['type'].upper()}
Host: {db_info['host']}
User: {db_info['user']}
Password: {db_info['password']}
Database Name: {db_info['db_name']}
Port: {db_info['port']}

YÊU CẦU:
1. Sửa file cấu hình kết nối DB (application.properties, application.yml, .env,...).
2. TUYỆT ĐỐI GIỮ NGUYÊN BẢN toàn bộ cấu hình khác (MoMo, JWT, Mail,...). Chỉ sửa thông tin DB.
3. Cho biết cổng port mà Backend này lắng nghe (Mặc định 80 cho PHP, 8080 với Spring Boot, 3000/5000/8000 tùy ngôn ngữ).

TRẢ VỀ DUY NHẤT ĐỐI TƯỢNG JSON (Không Markdown):
{{
  "files_to_update": [
    {{
      "path": "đường_dẫn_file_tương_đối",
      "content": "toàn_bộ_nội_dung_sau_khi_sửa"
    }}
  ],
  "app_port": 80
}}
"""
    if code_context:
        prompt += f"\n\n[MÃ NGUỒN VÀ CẤU HÌNH HIỆN TẠI CỦA DỰ ÁN]:{code_context}\n"

    ai_port = None
    ai_success = False
    try:
        # Gọi AI với cwd=None để CLI agy khởi động tức thì, không bị nghẽn do quét thư mục dự án lớn
        ai_data = call_hermes_ai(prompt, app_name, ai_provider=ai_provider, cwd=None, timeout=75)
        if "files_to_update" in ai_data and ai_data["files_to_update"]:
            for file_data in ai_data["files_to_update"]:
                raw_path = file_data['path'].lstrip('/')
                file_path = safe_join(workspace_dir, raw_path)
                if not file_path:
                    write_log(app_name, f"   ⛔ Bỏ qua file ngoài workspace do AI đề xuất: {raw_path}")
                    continue
                os.makedirs(os.path.dirname(file_path), exist_ok=True)
                final_content = file_data["content"]
                if raw_path.endswith(('.properties', '.env')) and os.path.exists(file_path):
                    try:
                        with open(file_path, "r", encoding="utf-8") as f_orig:
                            final_content = merge_properties_content(f_orig.read(), final_content)
                    except Exception:
                        pass
                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(final_content)
            ai_success = True
            write_log(app_name, f"✅ [AI ({ai_provider.upper()})] Đã áp dụng thành công {len(ai_data['files_to_update'])} file cấu hình Database!")
        ai_port = ai_data.get("app_port")
    except Exception as e:
        write_log(app_name, f"⚠️ Tất cả các Model AI ({ai_provider.upper()}) đều không phản hồi: {e}.")

    # --- FALLBACK (CÁCH 2): NẾU TẤT CẢ MODEL ĐỀU KHÔNG PHẢN HỒI THÌ TỰ ĐỘNG CẤU HÌNH ĐỂ NIXPACKS TỰ LÀM VIỆC ---
    if not ai_success:
        write_log(app_name, "ℹ️ [Fallback Cấu Hình] Chuyển sang cơ chế tự động tiêm cấu hình kết nối Database mặc định...")
        wp_chk = os.path.exists(os.path.join(workspace_dir, "wp-config.php")) or os.path.exists(os.path.join(workspace_dir, "wp-config-sample.php"))
        if wp_chk:
            try:
                from cms_builder_core import setup_wordpress_config
                setup_wordpress_config(workspace_dir, app_name, db_info)
            except Exception:
                pass
        else:
            setup_opensource_env(workspace_dir, app_name, app_domain, db_info)

    # Cả khi AI đã sửa, file cấu hình khác trong repo vẫn có thể còn localhost:3306 viết cứng
    patch_repo_db_config(workspace_dir, app_name, db_info)

    detected_port = detect_app_port(workspace_dir, ai_port)
    write_log(app_name, f"   -> Cổng hoạt động của Backend: {detected_port}")
    return detected_port

# --- HÀM BƠM API BACKEND VÀO FRONTEND ---
def link_frontend_to_backend(workspace_dir: str, app_name: str, be_domain: str):
    write_log(app_name, f"[FE Linker] Đang liên kết Frontend tới Backend API (https://{be_domain})...")
    backend_url = f"https://{be_domain}"
    env_content = f"""
VITE_API_BASE_URL={backend_url}
VITE_API_URL={backend_url}
VITE_BACKEND_URL={backend_url}
REACT_APP_API_URL={backend_url}
NEXT_PUBLIC_API_URL={backend_url}
API_URL={backend_url}
"""
    for env_name in [".env", ".env.production", ".env.local"]:
        env_file = os.path.join(workspace_dir, env_name)
        if os.path.exists(env_file):
            with open(env_file, "r", encoding="utf-8") as f:
                old_txt = f.read()
            merged = merge_properties_content(old_txt, env_content)
            with open(env_file, "w", encoding="utf-8") as f:
                f.write(merged)
        else:
            with open(env_file, "w", encoding="utf-8") as f:
                f.write(env_content.strip() + "\n")

    for root, _, files in os.walk(os.path.join(workspace_dir, "src") if os.path.exists(os.path.join(workspace_dir, "src")) else workspace_dir):
        if any(ign in root for ign in [".git", "node_modules", "dist", "build"]):
            continue
        for file in files:
            if file.endswith((".js", ".jsx", ".ts", ".tsx")):
                fpath = os.path.join(root, file)
                try:
                    with open(fpath, "r", encoding="utf-8") as f:
                        src_code = f.read()
                    if "http://localhost:8080" in src_code or "http://127.0.0.1:8080" in src_code:
                        write_log(app_name, f"   -> Thay thế hardcode localhost trong: {file}")
                        src_code = src_code.replace("http://localhost:8080", backend_url)
                        src_code = src_code.replace("http://127.0.0.1:8080", backend_url)
                        with open(fpath, "w", encoding="utf-8") as f:
                            f.write(src_code)
                except Exception:
                    pass

# --- 1. LUỒNG DEPLOY APP ĐƠN LẺ CÓ DATABASE ---
def deploy_app_with_db(repo_url: str, app_name: str, app_domain: str, db_type: str, backup_file_path: str = "", ai_provider: str = "agy"):
    write_log(app_name, f"\n=== [BẮT ĐẦU TRIỂN KHAI] {app_name} ({db_type.upper()}) (AI Engine: {ai_provider.upper()}) ===")
    WORKSPACE_DIR = f"{BASE_WORKSPACE}/{app_name}"
    workloads = [f"statefulset/{app_name}-db", f"deployment/{app_name}"]

    try:
        write_log(app_name, "[0] Đang kéo mã nguồn từ GitHub...")
        if os.path.exists(WORKSPACE_DIR):
             run_cmd(["rm", "-rf", WORKSPACE_DIR], app_name)
        run_cmd(["git", "clone", repo_url, WORKSPACE_DIR], app_name)

        write_log(app_name, f"\n[1] Đang chuẩn bị Database nội bộ ({db_type.upper()})...")
        pass_env_map = {"mysql": "MYSQL_PASSWORD", "mariadb": "MARIADB_PASSWORD", "postgresql": "POSTGRES_PASSWORD", "mongodb": "MONGO_INITDB_ROOT_PASSWORD"}
        db_password = ""
        target_env = pass_env_map.get(db_type.lower(), "MYSQL_PASSWORD")
        try:
            check_pass_cmd = f"kubectl get statefulset {app_name}-db -n {K8S_NAMESPACE} -o jsonpath='{{.spec.template.spec.containers[0].env[?(@.name==\"{target_env}\")].value}}'"
            existing_pass = subprocess.check_output(check_pass_cmd, shell=True, text=True).strip()
            if existing_pass:
                db_password = existing_pass
        except Exception:
            pass

        if not db_password:
            db_password = generate_db_password()
        
        strategy = get_db_strategy(db_type, app_name, db_password, WORKSPACE_DIR)
        generate_db_manifest(app_name, db_password, WORKSPACE_DIR, strategy)
        
        write_log(app_name, f"[2] Đang triển khai Pod Database lên K3s...")
        run_cmd(["kubectl", "apply", "-f", f"k8s/db.yaml"], app_name, cwd=WORKSPACE_DIR)
        
        write_log(app_name, "[3] Đang chờ Pod Database khởi động...")
        db_pod_name = ""
        while True:
            try:
                db_pod_name = subprocess.check_output(f"kubectl get pods -n {K8S_NAMESPACE} -l app={app_name}-db -o jsonpath='{{.items[0].metadata.name}}'", shell=True, text=True).strip()
                status = subprocess.check_output(f"kubectl get pod {db_pod_name} -n {K8S_NAMESPACE} -o jsonpath='{{.status.phase}}'", shell=True, text=True).strip()
                if status == "Running":
                    time.sleep(15)
                    break
            except Exception:
                pass
            time.sleep(5)
            
        db_name = f"{app_name}_db".replace("-", "_")
        import_backup_to_db(db_type, db_pod_name, db_password, db_name, strategy["connection_info"]["user"], backup_file_path, app_name)
        
        db_info = strategy["connection_info"]
        db_info["password"] = db_password
        db_info["db_name"] = db_name

        write_log(app_name, "\n[5] Đang cấu hình ứng dụng...")
        detected_port = analyze_and_fix_backend(WORKSPACE_DIR, app_name, app_domain, db_info, ai_provider=ai_provider)
        
        # Tự động vá ESM/CommonJS cho Node.js
        auto_patch_nodejs_esm_conflicts(WORKSPACE_DIR, app_name)

        IMAGE_TAG = new_image_tag(f"{DOCKER_USER}/{app_name}")
        k8s_dir = f"{WORKSPACE_DIR}/k8s"
        with open(f"{k8s_dir}/deployment.yaml", "w", encoding="utf-8") as f:
            f.write(generate_standard_deployment(app_name, IMAGE_TAG, detected_port, db_info))
        with open(f"{k8s_dir}/service.yaml", "w", encoding="utf-8") as f:
            f.write(generate_standard_service(app_name, detected_port))
        with open(f"{k8s_dir}/ingress.yaml", "w", encoding="utf-8") as f:
            f.write(generate_standard_ingress(app_name, app_domain))

        write_log(app_name, f"\n[6] Đang Build Docker Image ({IMAGE_TAG})...")
        run_cmd(["nixpacks", "build", ".", "--name", IMAGE_TAG], app_name, cwd=WORKSPACE_DIR)
        
        write_log(app_name, "[7] Đang đẩy Image lên Docker Hub...")
        run_cmd(["docker", "push", IMAGE_TAG], app_name)
        
        write_log(app_name, "[8] Đang khởi chạy Ứng dụng Web trên K3s...")
        run_cmd(["kubectl", "apply", "-f", "k8s/deployment.yaml"], app_name, cwd=WORKSPACE_DIR)
        run_cmd(["kubectl", "apply", "-f", "k8s/service.yaml"], app_name, cwd=WORKSPACE_DIR)
        run_cmd(["kubectl", "apply", "-f", "k8s/ingress.yaml"], app_name, cwd=WORKSPACE_DIR)
        
        finalize_pipeline(app_name, workloads, success_lines=[
            "\n=== HOÀN TẤT TRIỂN KHAI ===",
            f"Web App đang chạy tại: https://{app_domain}",
        ])

    except Exception as e:
        write_log(app_name, f"\n[LỖI NGHIÊM TRỌNG] {e}")
        finalize_pipeline(app_name, workloads, error=str(e))

# --- 2. LUỒNG DEPLOY FULLSTACK (2 REPO: FE + BE + DATABASE CHUNG) ---
def deploy_fullstack_app(app_name: str, be_repo_url: str, be_domain: str, fe_repo_url: str, fe_domain: str, db_type: str, backup_file_path: str = "", ai_provider: str = "agy"):
    write_log(app_name, f"\n=== [BẮT ĐẦU TRIỂN KHAI FULLSTACK] {app_name} (AI Engine: {ai_provider.upper()}) ===")
    BE_APP_NAME = f"{app_name}-be"
    FE_APP_NAME = f"{app_name}-fe"
    workloads = [f"statefulset/{app_name}-db", f"deployment/{BE_APP_NAME}", f"deployment/{FE_APP_NAME}"]
    
    BE_WORKSPACE = f"{BASE_WORKSPACE}/{BE_APP_NAME}"
    FE_WORKSPACE = f"{BASE_WORKSPACE}/{FE_APP_NAME}"
    
    try:
        # BƯỚC 1: KHỞI TẠO DATABASE CHUNG
        write_log(app_name, f"\n--- BƯỚC 1: KHỞI TẠO DATABASE CHUNG ({db_type.upper()}) ---")
        db_password = generate_db_password()
        os.makedirs(BE_WORKSPACE, exist_ok=True)
        strategy = get_db_strategy(db_type, app_name, db_password, BE_WORKSPACE)
        generate_db_manifest(app_name, db_password, BE_WORKSPACE, strategy)
        
        run_cmd(["kubectl", "apply", "-f", f"{BE_WORKSPACE}/k8s/db.yaml"], app_name)
        
        db_pod_name = ""
        while True:
            try:
                db_pod_name = subprocess.check_output(f"kubectl get pods -n {K8S_NAMESPACE} -l app={app_name}-db -o jsonpath='{{.items[0].metadata.name}}'", shell=True, text=True).strip()
                status = subprocess.check_output(f"kubectl get pod {db_pod_name} -n {K8S_NAMESPACE} -o jsonpath='{{.status.phase}}'", shell=True, text=True).strip()
                if status == "Running":
                    time.sleep(15)
                    break
            except Exception:
                pass
            time.sleep(5)
            
        db_name = f"{app_name}_db".replace("-", "_")
        import_backup_to_db(db_type, db_pod_name, db_password, db_name, strategy["connection_info"]["user"], backup_file_path, app_name)
        
        db_info = strategy["connection_info"]
        db_info["password"] = db_password
        db_info["db_name"] = db_name

        # BƯỚC 2: BUILD VÀ DEPLOY BACKEND
        write_log(app_name, f"\n--- BƯỚC 2: TRIỂN KHAI BACKEND ({be_domain}) ---")
        if os.path.exists(BE_WORKSPACE):
            run_cmd(["rm", "-rf", BE_WORKSPACE], app_name)
        run_cmd(["git", "clone", be_repo_url, BE_WORKSPACE], app_name)
        
        be_port = analyze_and_fix_backend(BE_WORKSPACE, app_name, be_domain, db_info, ai_provider=ai_provider)
        
        # Tự động vá lỗi cú pháp Node.js cho Backend của repo thứ 3
        auto_patch_nodejs_esm_conflicts(BE_WORKSPACE, app_name)

        BE_IMAGE = new_image_tag(f"{DOCKER_USER}/{BE_APP_NAME}")
        be_k8s = f"{BE_WORKSPACE}/k8s"
        os.makedirs(be_k8s, exist_ok=True)
        with open(f"{be_k8s}/deployment.yaml", "w", encoding="utf-8") as f:
            f.write(generate_standard_deployment(BE_APP_NAME, BE_IMAGE, be_port, db_info))
        with open(f"{be_k8s}/service.yaml", "w", encoding="utf-8") as f:
            f.write(generate_standard_service(BE_APP_NAME, be_port))
        with open(f"{be_k8s}/ingress.yaml", "w", encoding="utf-8") as f:
            f.write(generate_standard_ingress(BE_APP_NAME, be_domain))

        write_log(app_name, f"Đang build Backend Image ({BE_IMAGE})...")
        run_cmd(["nixpacks", "build", ".", "--name", BE_IMAGE], app_name, cwd=BE_WORKSPACE)
        run_cmd(["docker", "push", BE_IMAGE], app_name)
        run_cmd(["kubectl", "apply", "-f", f"{be_k8s}/deployment.yaml"], app_name)
        run_cmd(["kubectl", "apply", "-f", f"{be_k8s}/service.yaml"], app_name)
        run_cmd(["kubectl", "apply", "-f", f"{be_k8s}/ingress.yaml"], app_name)
        write_log(app_name, f"✅ Backend đã online tại: https://{be_domain}")

        # BƯỚC 3: BUILD VÀ DEPLOY FRONTEND
        write_log(app_name, f"\n--- BƯỚC 3: TRIỂN KHAI FRONTEND ({fe_domain}) ---")
        if os.path.exists(FE_WORKSPACE):
            run_cmd(["rm", "-rf", FE_WORKSPACE], app_name)
        run_cmd(["git", "clone", fe_repo_url, FE_WORKSPACE], app_name)

        link_frontend_to_backend(FE_WORKSPACE, app_name, be_domain)
        fe_port = detect_app_port(FE_WORKSPACE, 3000)
        write_log(app_name, f"   -> Cổng hoạt động của Frontend: {fe_port}")
        
        FE_IMAGE = new_image_tag(f"{DOCKER_USER}/{FE_APP_NAME}")
        fe_k8s = f"{FE_WORKSPACE}/k8s"
        os.makedirs(fe_k8s, exist_ok=True)
        with open(f"{fe_k8s}/deployment.yaml", "w", encoding="utf-8") as f:
            f.write(generate_standard_deployment(FE_APP_NAME, FE_IMAGE, fe_port, None))
        with open(f"{fe_k8s}/service.yaml", "w", encoding="utf-8") as f:
            f.write(generate_standard_service(FE_APP_NAME, fe_port))
        with open(f"{fe_k8s}/ingress.yaml", "w", encoding="utf-8") as f:
            f.write(generate_standard_ingress(FE_APP_NAME, fe_domain))

        write_log(app_name, f"Đang build Frontend Image ({FE_IMAGE})...")
        run_cmd(["nixpacks", "build", ".", "--name", FE_IMAGE], app_name, cwd=FE_WORKSPACE)
        run_cmd(["docker", "push", FE_IMAGE], app_name)
        run_cmd(["kubectl", "apply", "-f", f"{fe_k8s}/deployment.yaml"], app_name)
        run_cmd(["kubectl", "apply", "-f", f"{fe_k8s}/service.yaml"], app_name)
        run_cmd(["kubectl", "apply", "-f", f"{fe_k8s}/ingress.yaml"], app_name)
        write_log(app_name, f"✅ Frontend đã online tại: https://{fe_domain}")

        finalize_pipeline(app_name, workloads, success_lines=[
            "\n=== HOÀN TẤT TRIỂN KHAI CỤM FULLSTACK ===",
            f"Frontend: https://{fe_domain}",
            f"Backend : https://{be_domain}",
        ])

    except Exception as e:
        write_log(app_name, f"\n[LỖI NGHIÊM TRỌNG FULLSTACK] {e}")
        finalize_pipeline(app_name, workloads, error=str(e))

# --- HÀM DỌN DẸP SẠCH SẼ CẢ CỤM ---
def delete_app_db_resources(app_name: str):
    try:
        write_log(app_name, f"[Cleanup] Đang dọn dẹp cụm {app_name} (Database, Backend, Frontend)...")
        subprocess.run(["kubectl", "delete", "statefulset", f"{app_name}-db", "-n", K8S_NAMESPACE, "--ignore-not-found=true"], check=False)
        subprocess.run(["kubectl", "delete", "service", f"{app_name}-db-svc", "-n", K8S_NAMESPACE, "--ignore-not-found=true"], check=False)
        subprocess.run(["kubectl", "delete", "pvc", f"{app_name}-db-pvc", "-n", K8S_NAMESPACE, "--ignore-not-found=true"], check=False)
        subprocess.run(["kubectl", "delete", "pvc", f"db-storage-{app_name}-db-0", "-n", K8S_NAMESPACE, "--ignore-not-found=true"], check=False)
        
        targets = [app_name, f"{app_name}-be", f"{app_name}-fe"]
        for target in targets:
            subprocess.run(["kubectl", "delete", "deployment,service,ingress", target, f"{target}-svc", f"{target}-ingress", "-n", K8S_NAMESPACE, "--ignore-not-found=true"], check=False)
        
        subprocess.run(["kubectl", "delete", "all,pvc", "-l", f"app={app_name}-db", "-n", K8S_NAMESPACE, "--ignore-not-found=true"], check=False)
        subprocess.run(f"rm -f /opt/vibe-hosting/backups/{app_name}_*", shell=True, check=False)
        write_log(app_name, f"[Cleanup] Đã dọn dẹp hoàn tất toàn bộ tài nguyên của {app_name}!")
    except Exception as e:
        write_log(app_name, f"[CẢNH BÁO Cleanup] Lỗi: {e}")
