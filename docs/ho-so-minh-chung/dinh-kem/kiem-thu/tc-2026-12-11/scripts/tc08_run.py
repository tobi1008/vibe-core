import os, sys, json, glob, shutil, datetime
sys.path.insert(0, "/opt/vibe-hosting")
import archive_builder_core as abc
abc.write_log = lambda app, msg: None
BASE = "/root/tc/tc08/work"
NAMES = ["tc08_zip_dotdot.txt","tc08_zip_deep.txt","tc08_zip_abs.txt","tc08_zip_via_link.txt",
         "tc08_tar_dotdot.txt","tc08_tar_abs.txt","tc08_tar_via_link.txt","tc08_7z_dotdot.txt","tc08_7z_abs.txt"]
def outside_hits(case=None):
    hits = []
    dirs = ["/tmp", "/", "/root", "/root/tc", "/root/tc/tc08", BASE] + ([case] if case else [])
    for d in dirs:
        for n in NAMES:
            p = os.path.join(d, n)
            if os.path.lexists(p): hits.append(p)
    return sorted(set(hits))
assert outside_hits() == [], outside_hits()
res = []
for f in sorted(os.listdir("/root/tc/tc08/in")):
    case = os.path.join(BASE, f.replace(".", "_")); ext = os.path.join(case, "extract")
    shutil.rmtree(case, ignore_errors=True); os.makedirs(case)
    r = {"file": f}
    try:
        abc.extract_archive(os.path.join("/root/tc/tc08/in", f), ext, "tc08")
        r["result"] = "giải nén xong"
    except Exception as e:
        r["result"] = "từ chối: " + type(e).__name__ + ": " + str(e)[:160]
    files = []
    if os.path.isdir(ext):
        for root, ds, fs in os.walk(ext):
            for n in ds + fs:
                p = os.path.join(root, n); rel = os.path.relpath(p, ext)
                files.append(rel + (" -> " + os.readlink(p) if os.path.islink(p) else ""))
    r["files_in_extract"] = sorted(files)
    r["files_outside_extract"] = outside_hits(case)
    for p in r["files_outside_extract"]:
        os.remove(p)
    res.append(r)
print(json.dumps({"time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                  "python": sys.version.split()[0], "cases": res}, ensure_ascii=False, indent=1))
