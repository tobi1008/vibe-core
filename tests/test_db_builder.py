"""Database nội bộ: MySQL chạy được ở gói Nhỏ và fallback trỏ cấu hình DB trong repo về Database trên K3s"""

import yaml

import db_builder_core as dbc
import package_limits as pl

INFO = {"host": "shop-db-svc", "port": 3306, "user": "shop", "password": "Pw123", "db_name": "shop_db", "type": "mysql"}


def _db_container(tmp_path, db_type="mysql"):
    strategy = dbc.get_db_strategy(db_type, "shop", "pw", str(tmp_path))
    dbc.generate_db_manifest("shop", "pw", str(tmp_path), strategy)
    docs = list(yaml.safe_load_all((tmp_path / "k8s" / "db.yaml").read_text()))
    return docs[1]["spec"]["template"]["spec"]["containers"][0]


def test_mysql_small_package_gets_low_memory_args(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RESOURCES_FILE", str(tmp_path / "res.json"))
    pl.save_resources("shop", {"cpu": "250m", "memory": "256Mi", "db_storage": "1Gi", "parts": 2})
    args = _db_container(tmp_path)["args"]
    assert "--performance-schema=OFF" in args
    assert "--innodb-buffer-pool-size=16M" in args
    assert "--max-connections=40" in args
    assert "--skip-mysqlx" in args
    assert "--authentication-policy=mysql_native_password" in args


def test_buffer_pool_scales_with_package(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RESOURCES_FILE", str(tmp_path / "res.json"))
    pl.save_resources("shop", {"cpu": "1000m", "memory": "2048Mi", "db_storage": "1Gi", "parts": 2})
    args = _db_container(tmp_path, "mariadb")["args"]
    assert "--innodb-buffer-pool-size=128M" in args
    assert "--skip-mysqlx" not in args
    assert not any(a.startswith("--authentication-policy") for a in args)


def test_redis_keeps_custom_command(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RESOURCES_FILE", str(tmp_path / "res.json"))
    c = _db_container(tmp_path, "redis")
    assert c["command"][0] == "redis-server" and "args" not in c


def test_patch_node_pool_but_keep_listen_address():
    src = ("const pool = mysql.createPool({\n  host: process.env.DB_HOST || 'localhost',\n"
           "  user: 'root',\n  password: '',\n  database: 'shopdb',\n});\napp.listen(3000, 'localhost');\n")
    out = dbc.patch_db_config_text(src, INFO)
    assert "|| 'shop-db-svc'" in out and "user: 'shop'" in out
    assert "password: 'Pw123'" in out and "database: 'shop_db'" in out
    assert "app.listen(3000, 'localhost')" in out


def test_patch_env_jdbc_and_sqlalchemy_url():
    env = dbc.patch_db_config_text("DB_HOST=localhost\nDB_USER=root\nDB_PASSWORD=\nDB_NAME=shop\nPORT=3000\n", INFO)
    assert env == "DB_HOST=shop-db-svc\nDB_USER=shop\nDB_PASSWORD=Pw123\nDB_NAME=shop_db\nPORT=3000\n"
    props = dbc.patch_db_config_text("spring.datasource.url=jdbc:mysql://localhost:3306/shop?useSSL=false\n"
                                     "spring.datasource.username=root\n", INFO)
    assert "jdbc:mysql://shop-db-svc:3306/shop_db?useSSL=false" in props and "username=shop" in props
    py = dbc.patch_db_config_text("URI = os.getenv('DATABASE_URL', 'mysql+pymysql://root:x@127.0.0.1:3306/f')\n", INFO)
    assert "mysql+pymysql://shop:Pw123@shop-db-svc:3306/shop_db" in py


def test_patch_leaves_unrelated_files(tmp_path, paths):
    (tmp_path / "server.js").write_text("app.listen(3000, 'localhost')\n")
    (tmp_path / "db.js").write_text("mysql.createConnection({host: '127.0.0.1', user: 'root'})\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "x.js").write_text("mysql.createConnection({host: 'localhost'})\n")
    changed = dbc.patch_repo_db_config(str(tmp_path), "shop", INFO)
    assert changed == ["db.js"]
    assert (tmp_path / "server.js").read_text() == "app.listen(3000, 'localhost')\n"


def test_deployment_exposes_common_db_env_names():
    manifest = yaml.safe_load(dbc.generate_standard_deployment("shop", "img:1", 3000, INFO))
    env = {e["name"]: e["value"] for e in manifest["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert env["MYSQL_HOST"] == "shop-db-svc" and env["DB_USERNAME"] == "shop"
    assert env["DATABASE_URL"] == "mysql://shop:Pw123@shop-db-svc:3306/shop_db"


# ---------- TC11: nạp file .sql ----------

import subprocess  # noqa: E402

import pytest  # noqa: E402

FAKE_PW = "FakePw0123456"


class FakeKube:
    """Giả lập kubectl: database nhận kết nối từ lần gọi thứ `ready_after`, lệnh nạp trả về import_rc/import_err"""

    def __init__(self, ready_after=1, import_rc=0, import_err="", tables="2"):
        self.ready_after, self.import_rc, self.import_err, self.tables = ready_after, import_rc, import_err, tables
        self.ready_calls = 0
        self.calls = []

    def __call__(self, cmd, **kwargs):
        self.calls.append(cmd)
        text = " ".join(cmd)
        if cmd[:2] == ["kubectl", "cp"]:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if "SELECT 1" in text:
            self.ready_calls += 1
            rc = 0 if self.ready_calls >= self.ready_after else 1
            return subprocess.CompletedProcess(cmd, rc, "", "" if rc == 0 else "ERROR 2003 (HY000): Can't connect")
        if "--force" in text:
            return subprocess.CompletedProcess(cmd, self.import_rc, "", self.import_err)
        if "information_schema.tables" in text:
            return subprocess.CompletedProcess(cmd, 0, self.tables + "\n", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")


@pytest.fixture
def sql_file(tmp_path):
    f = tmp_path / "dump.sql"
    f.write_text("CREATE DATABASE x;\nUSE x;\nCREATE TABLE t (id int);\nINSERT INTO t VALUES (1);\n")
    return str(f)


@pytest.fixture
def logged(monkeypatch):
    lines = []
    monkeypatch.setattr(dbc, "write_log", lambda app, msg: lines.append(msg))
    monkeypatch.setattr(dbc.time, "sleep", lambda s: None)
    return lines


def test_import_waits_until_mysql_accepts_tcp(monkeypatch, sql_file, logged):
    kube = FakeKube(ready_after=40)   # khoảng 2 phút với chu kỳ 3 giây, như MySQL 8 ở gói Nhỏ
    monkeypatch.setattr(dbc.subprocess, "run", kube)
    res = dbc.import_backup_to_db("mysql", "shop-db-0", FAKE_PW, "shop_db", "shop", sql_file, "shop")
    assert res == {"status": "success", "tables": 2}
    assert kube.ready_calls == 40
    assert any("--force" in " ".join(c) for c in kube.calls)
    assert any("Nạp dữ liệu backup thành công. Database hiện có 2 bảng." in m for m in logged)


def test_import_gives_up_with_clear_error_when_db_never_ready(monkeypatch, sql_file, logged):
    kube = FakeKube(ready_after=10**9)
    monkeypatch.setattr(dbc.subprocess, "run", kube)
    clock = iter(range(0, 10**6, 3))
    monkeypatch.setattr(dbc.time, "time", lambda: next(clock))
    res = dbc.import_backup_to_db("mysql", "shop-db-0", FAKE_PW, "shop_db", "shop", sql_file, "shop")
    assert res["status"] == "error"
    assert not any("--force" in " ".join(c) for c in kube.calls)   # không nạp vào database chưa sẵn sàng
    assert any("❌ [DB Backup]" in m and "chưa nhận kết nối" in m for m in logged)


def test_broken_sql_reports_errors_without_password(monkeypatch, sql_file, logged):
    err = ("mysql: [Warning] Using a password on the command line interface can be insecure.\n"
           "ERROR 1064 (42000) at line 5: You have an error in your SQL syntax\n"
           "ERROR 1146 (42S02) at line 7: Table 'shop_db.bang_khong_ton_tai' doesn't exist\n")
    kube = FakeKube(import_rc=1, import_err=err, tables="1")
    monkeypatch.setattr(dbc.subprocess, "run", kube)
    res = dbc.import_backup_to_db("mysql", "shop-db-0", FAKE_PW, "shop_db", "shop", sql_file, "shop")
    assert res == {"status": "partial", "errors": 2, "tables": 1}
    text = "\n".join(logged)
    assert "có 2 câu lệnh lỗi (mã thoát 1)" in text and "ERROR 1064 (42000) at line 5" in text
    assert FAKE_PW not in text
    # Mật khẩu chỉ nằm trong biến môi trường MYSQL_PWD, không nằm trong lệnh shell chạy trong Pod
    for c in kube.calls:
        if "sh" in c:
            assert FAKE_PW not in " ".join(c[c.index("sh"):])


def test_import_strips_use_and_create_database(monkeypatch, sql_file, logged):
    copied = {}
    kube = FakeKube()

    def run(cmd, **kw):
        if cmd[:2] == ["kubectl", "cp"]:
            copied["text"] = open(cmd[2]).read()
        return kube(cmd, **kw)
    monkeypatch.setattr(dbc.subprocess, "run", run)
    dbc.import_backup_to_db("mysql", "shop-db-0", FAKE_PW, "shop_db", "shop", sql_file, "shop")
    assert "CREATE DATABASE" not in copied["text"] and "USE x" not in copied["text"]
    assert "CREATE TABLE t" in copied["text"]


def test_missing_backup_file_is_skipped(logged):
    assert dbc.import_backup_to_db("mysql", "p", "pw", "d", "u", "/khong/ton/tai.sql", "shop") == {"status": "skipped"}
