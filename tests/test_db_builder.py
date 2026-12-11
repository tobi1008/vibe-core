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
