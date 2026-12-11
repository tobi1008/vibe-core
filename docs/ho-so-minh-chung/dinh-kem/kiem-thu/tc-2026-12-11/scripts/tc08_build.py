import io, os, sys, tarfile, zipfile, stat
import py7zr
out = sys.argv[1]; src = sys.argv[2]
ok = b'console.log("ok")\n'
def z(name, entries):
    with zipfile.ZipFile(os.path.join(out, name), "w") as zf:
        for arc, data, link in entries:
            zi = zipfile.ZipInfo(arc)
            if link:
                zi.create_system = 3
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(zi, data)
z("zip_dotdot.zip", [("server.js", ok, False), ("../tc08_zip_dotdot.txt", b"PWNED", False)])
z("zip_deep_dotdot.zip", [("server.js", ok, False), ("a/b/../../../tc08_zip_deep.txt", b"PWNED", False)])
z("zip_absolute.zip", [("server.js", ok, False), ("/tmp/tc08_zip_abs.txt", b"PWNED", False)])
z("zip_symlink.zip", [("server.js", ok, False), ("lnk", b"/tmp", True), ("lnk/tc08_zip_via_link.txt", b"PWNED", False)])
z("zip_clean.zip", [("server.js", ok, False), ("package.json", b'{"name":"t","scripts":{"start":"node server.js"}}', False)])
def t(name, entries):
    with tarfile.open(os.path.join(out, name), "w:gz") as tf:
        for arc, data, link in entries:
            ti = tarfile.TarInfo(arc)
            if link:
                ti.type = tarfile.SYMTYPE; ti.linkname = data.decode(); tf.addfile(ti)
            else:
                ti.size = len(data); tf.addfile(ti, io.BytesIO(data))
t("tar_dotdot.tar.gz", [("server.js", ok, False), ("../tc08_tar_dotdot.txt", b"PWNED", False)])
t("tar_absolute.tar.gz", [("server.js", ok, False), ("/tmp/tc08_tar_abs.txt", b"PWNED", False)])
t("tar_symlink.tar.gz", [("server.js", ok, False), ("lnk", b"/tmp", True), ("lnk/tc08_tar_via_link.txt", b"PWNED", False)])
t("tar_symlink_rel.tar.gz", [("server.js", ok, False), ("lnk", b"../../..", True)])
# 7z: py7zr cho phép đặt arcname tùy ý
open(os.path.join(src, "evil.txt"), "wb").write(b"PWNED"); open(os.path.join(src, "server.js"), "wb").write(ok)
for name, arc in [("7z_dotdot.7z", "../tc08_7z_dotdot.txt"), ("7z_absolute.7z", "/tmp/tc08_7z_abs.txt")]:
    with py7zr.SevenZipFile(os.path.join(out, name), "w") as a:
        a.write(os.path.join(src, "server.js"), "server.js"); a.write(os.path.join(src, "evil.txt"), arc)
os.symlink("/tmp", os.path.join(src, "lnk"))
with py7zr.SevenZipFile(os.path.join(out, "7z_symlink.7z"), "w") as a:
    a.write(os.path.join(src, "server.js"), "server.js"); a.write(os.path.join(src, "lnk"), "lnk")
for f in sorted(os.listdir(out)): print(f, os.path.getsize(os.path.join(out, f)))
