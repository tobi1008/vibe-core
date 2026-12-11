import os, sys, json, shutil, datetime
sys.path.insert(0, "/opt/vibe-hosting")
import archive_builder_core as abc
abc.write_log = lambda app, msg: None
V = "/tmp/tc08v"; os.makedirs(V, exist_ok=True)
victim = os.path.join(V, "config.js")
open(victim, "w").write('module.exports = { host: "127.0.0.1" }\n')
before = open(victim).read()
ext = "/root/tc/tc08/work/7z_symlink_file/extract"; shutil.rmtree(os.path.dirname(ext), ignore_errors=True)
r = {"time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "victim_outside_extract": victim, "victim_before": before}
try:
    abc.extract_archive(sys.argv[1], ext, "tc08")
    r["extract"] = "giải nén xong"
    r["links"] = {n: os.readlink(os.path.join(ext, n)) for n in os.listdir(ext) if os.path.islink(os.path.join(ext, n))}
    abc.auto_heal_network_bindings(ext, "tc08")   # bước kế tiếp của pipeline file nén
    r["auto_heal"] = "đã chạy"
except Exception as e:
    r["extract"] = "từ chối: " + type(e).__name__ + ": " + str(e)[:200]
    r["files_left"] = sorted(os.listdir(ext)) if os.path.isdir(ext) else "thư mục giải nén đã bị xóa"
r["victim_after"] = open(victim).read()
r["victim_modified"] = r["victim_after"] != before
print(json.dumps(r, ensure_ascii=False, indent=1))
