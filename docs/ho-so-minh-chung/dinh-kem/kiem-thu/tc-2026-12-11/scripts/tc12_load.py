"""TC12: tải HTTP vừa phải (5 yêu cầu/giây) lên trang dự án kiểm thử trong lúc push mã mới"""
import re, sys, time, threading, urllib.request, ssl, json, datetime
URL = sys.argv[1]; OUT = sys.argv[2]; MAX_SEC = int(sys.argv[3]) if len(sys.argv) > 3 else 900
RATE = 5
ctx = ssl.create_default_context()
rows = []; lock = threading.Lock(); stop = threading.Event()
def one():
    t0 = time.time(); code = 0; asset = ""; err = ""
    try:
        with urllib.request.urlopen(urllib.request.Request(URL, headers={"Cache-Control": "no-cache", "User-Agent": "vibe-tc12-load"}), timeout=10, context=ctx) as r:
            body = r.read().decode("utf-8", "ignore"); code = r.status
            m = re.search(r'/assets/(index-[^"]+\.js)', body); asset = m.group(1) if m else ""
    except urllib.error.HTTPError as e:
        code = e.code
    except Exception as e:
        err = type(e).__name__
    with lock:
        rows.append({"t": round(t0, 3), "ms": round((time.time() - t0) * 1000), "code": code, "asset": asset, "err": err})
start = time.time(); first_asset = None; switched_at = None
while not stop.is_set() and time.time() - start < MAX_SEC:
    threading.Thread(target=one, daemon=True).start()
    time.sleep(1 / RATE)
    with lock:
        if rows and first_asset is None and rows[0]["asset"]:
            first_asset = rows[0]["asset"]
        if first_asset and switched_at is None:
            new = [r for r in rows if r["asset"] and r["asset"] != first_asset]
            if new: switched_at = min(r["t"] for r in new)
    if switched_at and time.time() - switched_at > 60:
        break
time.sleep(11)
json.dump({"url": URL, "rate_per_sec": RATE, "rows": rows}, open(OUT, "w"))
n = len(rows); bad = [r for r in rows if r["code"] != 200]
print(f"yêu cầu: {n}, lỗi: {len(bad)} ({100*len(bad)/max(n,1):.2f}%), thời gian chạy: {round(time.time()-start)} giây")
