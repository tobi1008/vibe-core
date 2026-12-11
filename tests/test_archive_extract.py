"""TC08: file nén chứa đường dẫn độc không được ghi ra ngoài thư mục dự án"""
import io
import os
import stat
import tarfile
import zipfile

import pytest

import archive_builder_core as abc

OK = b'console.log("ok")\n'


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(abc, "write_log", lambda app, msg: None)


def _zip(path, entries):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return str(path)


def _tar(path, entries):
    with tarfile.open(path, "w:gz") as tf:
        for name, data, link in entries:
            ti = tarfile.TarInfo(name)
            if link:
                ti.type = tarfile.SYMTYPE
                ti.linkname = link
                tf.addfile(ti)
            else:
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
    return str(path)


@pytest.mark.parametrize("evil", ["../evil.txt", "a/b/../../../evil.txt", "/tmp/tc08_evil_abs.txt"])
def test_zip_with_traversal_is_rejected_entirely(tmp_path, evil):
    arc = _zip(tmp_path / "src.zip", [("server.js", OK), (evil, b"PWNED")])
    out = tmp_path / "ws" / "extract"
    with pytest.raises(Exception, match="Path Traversal"):
        abc.extract_archive(arc, str(out), "t")
    assert list(out.iterdir()) == []          # không giải nén file nào, kể cả file hợp lệ
    assert not (tmp_path / "ws" / "evil.txt").exists()
    assert not os.path.exists("/tmp/tc08_evil_abs.txt")


@pytest.mark.parametrize("entries", [
    [("server.js", OK, None), ("../evil.txt", b"PWNED", None)],
    [("server.js", OK, None), ("/tmp/tc08_evil_abs.txt", b"PWNED", None)],
    [("server.js", OK, None), ("lnk", b"", "/tmp")],
    [("server.js", OK, None), ("lnk", b"", "../../..")],
])
def test_tar_with_traversal_or_outside_link_is_rejected(tmp_path, entries):
    arc = _tar(tmp_path / "src.tar.gz", entries)
    out = tmp_path / "ws" / "extract"
    with pytest.raises(Exception):
        abc.extract_archive(arc, str(out), "t")
    assert not (tmp_path / "ws" / "evil.txt").exists()
    assert not os.path.lexists(out / "lnk")


def test_link_outside_project_is_rejected_and_extract_removed(tmp_path):
    """Mô phỏng kết quả của 7z/rar: giải nén ra một symlink trỏ tới file ngoài dự án"""
    victim = tmp_path / "victim.js"
    victim.write_text('module.exports = { host: "127.0.0.1" }\n')
    out = tmp_path / "ws"
    out.mkdir()
    (out / "server.js").write_bytes(OK)
    os.symlink(victim, out / "app.js")
    with pytest.raises(Exception, match="liên kết tượng trưng"):
        abc.reject_links_outside(str(out))
    assert not out.exists()
    assert victim.read_text() == 'module.exports = { host: "127.0.0.1" }\n'


def test_link_inside_project_is_kept(tmp_path):
    out = tmp_path / "ws"
    (out / "node_modules" / "pkg").mkdir(parents=True)
    (out / "node_modules" / "pkg" / "cli.js").write_bytes(OK)
    (out / "node_modules" / ".bin").mkdir()
    os.symlink("../pkg/cli.js", out / "node_modules" / ".bin" / "pkg")
    abc.reject_links_outside(str(out))
    assert os.path.islink(out / "node_modules" / ".bin" / "pkg")


def test_7z_symlink_is_rejected_by_extract_archive(tmp_path, monkeypatch):
    """Đi qua đúng nhánh .7z của extract_archive; công cụ giải nén được thay bằng hàm tạo symlink"""
    victim = tmp_path / "victim.js"
    victim.write_text('const h = "127.0.0.1"\n')

    def fake_7z(archive, extract_dir, app):
        os.makedirs(extract_dir, exist_ok=True)
        open(os.path.join(extract_dir, "server.js"), "wb").write(OK)
        os.symlink(victim, os.path.join(extract_dir, "app.js"))

    monkeypatch.setattr(abc, "extract_7z", fake_7z)
    arc = tmp_path / "src.7z"
    arc.write_bytes(b"7z")
    with pytest.raises(Exception, match="liên kết tượng trưng"):
        abc.extract_archive(str(arc), str(tmp_path / "ws"), "t")
    assert victim.read_text() == 'const h = "127.0.0.1"\n'


def test_auto_heal_does_not_write_through_symlink(tmp_path):
    victim = tmp_path / "victim.js"
    victim.write_text('const h = "127.0.0.1"\n')
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "server.js").write_text('app.listen(3000, "127.0.0.1")\n')
    os.symlink(victim, ws / "app.js")
    abc.auto_heal_network_bindings(str(ws), "t")
    assert victim.read_text() == 'const h = "127.0.0.1"\n'
    assert '"0.0.0.0"' in (ws / "server.js").read_text()


def test_clean_zip_extracts_and_flattens(tmp_path):
    arc = _zip(tmp_path / "src.zip", [("repo-main/server.js", OK), ("repo-main/package.json", b"{}")])
    out = tmp_path / "ws"
    abc.extract_archive(arc, str(out), "t")
    assert sorted(p.name for p in out.iterdir()) == ["package.json", "server.js"]
