"""Use case, sơ đồ thành phần và sơ đồ triển khai (Hình 02-04).
Hình 01 (kiến trúc tổng thể, Hermes Agent ở trung tâm) sinh từ ../system-overview.py.

Chạy: python3 kien-truc.py && for f in 0[2-4]*.svg; do rsvg-convert -z 2 "$f" -o "${f%.svg}.png"; done
"""
import os
from boxlib import Canvas

HERE = os.path.dirname(os.path.abspath(__file__))


def out(name):
    return os.path.join(HERE, name)


RED, BLUE, GRAY = "#b85450", "#3b6fb6", "#777777"

# ===========================================================================
# 2. SƠ ĐỒ TRIỂN KHAI (UML Deployment Diagram)
# ===========================================================================
c = Canvas(1720, 900, "SƠ ĐỒ TRIỂN KHAI (UML DEPLOYMENT DIAGRAM)")
# client
c.node3d(40, 90, 250, 130, "Máy người dùng", "gray", "«device»")
c.box(60, 165, 210, 40, ["Trình duyệt web"], "gray", size=13.5)
# Vercel
c.node3d(40, 300, 250, 170, "Vercel", "blue", "«cloud»")
c.component(58, 375, 214, 76, ["Vibe Hosting FE", "Next.js 16"], "blue", "«artifact»")
c.node3d(40, 540, 250, 150, "Neon", "blue", "«cloud»")
c.cylinder(80, 610, 170, 64, ["PostgreSQL", "Prisma schema"])
c.arrow([(165, 220), (165, 300)], "HTTPS", lpos=(177, 265), lanchor="start")
c.arrow([(165, 470), (165, 540)], "TLS · Prisma", lpos=(177, 510), lanchor="start")

# nút quản lý
c.node3d(380, 90, 600, 640, "Nút quản lý (VPS Ubuntu)", "purple", "«node»")
c.raw('<rect x="400" y="160" width="560" height="200" rx="4" fill="#ffffff" stroke="#9673a6" stroke-dasharray="5,4"/>')
c.text(680, 180, "«execution environment» systemd · Python venv", 12, color="#666", italic=True)
c.component(420, 195, 250, 70, ["Vibe Core API", "vibe-api.service · :8080"], "purple", "«artifact»")
c.component(690, 195, 250, 70, ["Hermes Agent", "Butler · Verifier · Monitor"], "orange", "«artifact»")
c.box(420, 285, 520, 58, ["/opt/vibe-hosting", "apps_config.json · workspace · logs · báo cáo Hermes"], "purple", size=13)
c.component(400, 385, 270, 70, ["Docker Engine + Nixpacks", "build image"], "purple", "«execution env»")
c.component(690, 385, 270, 70, ["Hermes LLM (hermes-proxy)", "bộ não · 127.0.0.1:8645"], "orange", "«execution env»")
c.raw('<rect x="400" y="475" width="560" height="110" rx="4" fill="#fffaf1" stroke="#d79b00" stroke-dasharray="5,4"/>')
c.text(680, 495, "«sandbox» user vibe-ai (không token, KUBECONFIG=/dev/null)", 12, color="#8a5a00", italic=True)
c.component(420, 505, 250, 66, ["Antigravity CLI (agy)"], "orange", "«artifact»")
c.component(690, 505, 250, 66, ["Claude Code CLI"], "orange", "«artifact»")
c.component(400, 605, 270, 70, ["kubectl", "~/.kube/config (chỉ root đọc)"], "purple", "«artifact»")
c.component(690, 605, 270, 70, ["update.sh", "GitHub Actions SSH → restart"], "purple", "«script»")

# nút tính toán
c.node3d(1080, 90, 600, 640, "Nút tính toán (VPS Ubuntu)", "green", "«node»")
c.raw('<rect x="1100" y="160" width="560" height="550" rx="4" fill="#ffffff" stroke="#82b366" stroke-dasharray="5,4"/>')
c.text(1380, 180, "«execution environment» K3s single-node · UFW chỉ mở 6443 cho nút quản lý", 12, color="#666", italic=True)
c.component(1120, 195, 250, 66, ["K3s API Server", ":6443"], "green", "«component»")
c.component(1390, 195, 250, 66, ["Traefik Ingress", ":80 / :443"], "green", "«component»")
c.component(1120, 280, 250, 66, ["cert-manager", "ClusterIssuer letsencrypt-prod"], "green", "«component»")
c.component(1390, 280, 250, 66, ["LimitRange", "NetworkPolicy theo app"], "green", "«component»")
c.raw('<rect x="1120" y="370" width="520" height="320" rx="6" fill="#f5faf4" stroke="#82b366"/>')
c.text(1380, 392, "namespace default · mỗi ứng dụng", 13, True, color="#3d6b2c")
c.component(1140, 410, 230, 70, ["Pod <app>", "Deployment · image app"], "green", "«pod»")
c.component(1390, 410, 230, 70, ["Service <app>", "ClusterIP"], "green", "«service»")
c.component(1140, 500, 230, 70, ["Ingress <app>", "TLS <app>-tls"], "green", "«ingress»")
c.component(1390, 500, 230, 70, ["Pod <app>-db", "StatefulSet"], "green", "«pod»")
c.cylinder(1420, 590, 170, 70, ["PVC", "local-path"], "green")
c.component(1140, 590, 230, 70, ["Secret / ConfigMap", "regcred · env DB"], "green", "«config»")

# ngoài
c.ellipse(240, 820, 100, 30, ["GitHub"])
c.ellipse(560, 820, 100, 30, ["Telegram API"], "blue")
c.ellipse(880, 820, 140, 30, ["LLM bên ngoài của Hermes"])
c.ellipse(1200, 820, 110, 30, ["Docker Hub"])
c.ellipse(1520, 820, 120, 30, ["Let's Encrypt"])

c.arrow([(290, 413), (380, 413)], "HTTPS REST\nX-API-Key", lpos=(335, 388))
c.arrow([(985, 230), (1080, 230)], "kubectl\nHTTPS :6443", RED, lpos=(1032, 205))
c.arrow([(290, 155), (335, 155), (335, 70), (1530, 70), (1530, 90)], "HTTPS tới tên miền ứng dụng (Traefik)", lpos=(930, 63))
c.arrow([(240, 790), (240, 760), (500, 760), (500, 730)], "webhook · git", start=True, lpos=(370, 752))
c.arrow([(560, 790), (560, 730)], "long polling", BLUE, start=True, lpos=(572, 765), lanchor="start")
c.arrow([(880, 790), (880, 730)], "HTTPS", start=True, lpos=(868, 765), lanchor="end")
c.arrow([(965, 730), (965, 765), (1150, 765), (1150, 790)], "docker push", lpos=(1058, 757))
c.arrow([(1250, 790), (1250, 730)], "pull image", lpos=(1262, 765), lanchor="start")
c.arrow([(1520, 790), (1520, 730)], "ACME", start=True, lpos=(1532, 765), lanchor="start")
c.save(out("04-so-do-trien-khai.svg"))

# ===========================================================================
# 3. SƠ ĐỒ THÀNH PHẦN (UML Component Diagram): Hermes Agent là tầng trung tâm; phụ thuộc chính theo import thật
# ===========================================================================
c = Canvas(1420, 1000, "SƠ ĐỒ THÀNH PHẦN (UML COMPONENT DIAGRAM) CỦA HỆ THỐNG")
R = {1: 160, 2: 280, 3: 420, 4: 540}  # đỉnh hộp theo hàng, cao 70
c.raw('<rect x="205" y="62" width="1190" height="800" rx="12" fill="none" stroke="#9673a6" stroke-width="1.6"/>')
c.text(225, 86, "«subsystem» Vibe Core (FastAPI) · nút quản lý", 15, True, color="#5b3f6b", anchor="start")
c.group(220, 105, 250, 545, "Tầng tiếp nhận", "purple")
c.group(520, 105, 270, 545, "Tầng triển khai tự động", "purple")
c.group(840, 105, 270, 545, "Hermes Agent", "orange", sw=2.8)
c.group(220, 690, 1160, 155, "Tầng tiện ích dùng chung", "gray")
c.component(30, R[1], 160, 70, ["Vibe Hosting FE", "Next.js API routes"], "blue")
for row, ls in [(1, ["main.py", "REST API · webhook"]), (2, ["hermes_agent_router", "AI Debug · AI Agent"]),
                (3, ["file_manager_api", "sửa mã trực tuyến"])]:
    c.component(236, R[row], 218, 70, ls, "purple")
for row, ls in [(1, ["db/archive/monorepo/cms", "_builder_core"]), (2, ["builder_core", "deploy_app · AI sinh cấu hình"]),
                (3, ["cicd_core", "redeploy_app · rolling"]), (4, ["ai_agent_session", "AI Agent trên bản sao"])]:
    c.component(536, R[row], 238, 70, ls, "purple", size=13)
for row, ls in [(1, ["hermes_monitor", "giám sát · cảnh báo"]), (2, ["hermes_tools", "tool đọc / tool cần duyệt"]),
                (3, ["hermes_verifier", "kiểm tra sau triển khai"]), (4, ["hermes_butler", "chat · debug · xử lý lỗi"])]:
    c.component(856, R[row], 238, 70, ls, "orange")
for i, ls in enumerate([["app_scope", "network_policy"], ["package_limits", "giới hạn theo gói"], ["rollout_safety", "readiness · preStop"],
                        ["security", "API key · chữ ký"], ["telegram_client", "user_directory"], ["docker_janitor", "dọn image, cache"],
                        ["hermes_providers", "ai_sandbox · byo_ai"]]):
    c.component(232 + i * 163, 750, 155, 70, ls, "orange" if i == 6 else "gray", size=12)
c.component(1180, R[1], 200, 70, ["Docker Hub · GitHub"], "gray")
c.component(1180, R[3], 200, 70, ["K3s API Server", "kubectl"], "green")
c.component(1180, R[4], 200, 70, ["Telegram", "Bot API"], "blue")
c.component(1000, 900, 240, 70, ["Hermes LLM", "bộ não · đổi được model"], "orange")
c.component(1260, 900, 140, 70, ["AI CLI", "agy · Claude"], "yellow", size=12.5)

c.arrow([(190, 195), (236, 195)], "REST", lpos=(213, 186))
# main.py -> builders, builder_core, cicd_core
c.arrow([(454, 195), (536, 195)], dash="6,4")
c.arrow([(490, 195), (490, 310), (536, 310)], dash="6,4")
c.arrow([(490, 310), (490, 445), (536, 445)], dash="6,4")
# router -> cicd_core, ai_agent_session
c.arrow([(454, 330), (505, 330), (505, 465), (536, 465)], dash="6,4")
c.arrow([(505, 465), (505, 575), (536, 575)], dash="6,4")
# trong tầng triển khai
c.arrow([(655, 230), (655, 280)], dash="6,4")
c.arrow([(655, 420), (655, 350)], dash="6,4")
# triển khai -> Hermes Verifier (finalize_pipeline)
c.arrow([(774, 455), (856, 455)], "finalize", dash="6,4", lpos=(815, 446))
c.arrow([(774, 205), (810, 205), (810, 440), (856, 440)], dash="6,4")
# tools -> cicd (redeploy/rollback)
# trong Hermes Agent
c.arrow([(975, 230), (975, 280)], dash="6,4")
c.arrow([(975, 420), (975, 350)], dash="6,4")
c.arrow([(1094, 575), (1102, 575), (1102, 315), (1094, 315)], dash="6,4")
# Hermes Agent ra ngoài
c.arrow([(1094, 455), (1180, 455)], "kubectl", RED, lpos=(1137, 446))
c.arrow([(1094, 300), (1140, 300), (1140, 435), (1180, 435)], "", RED)
c.arrow([(1094, 585), (1180, 585)], "chat · duyệt", BLUE, start=True, lpos=(1137, 576))
c.arrow([(765, 160), (765, 94), (1280, 94), (1280, 160)], "git clone/fetch · docker push", RED, lpos=(1020, 88))
c.text(1280, 515, "builder_core, cicd_core", 12, color="#555", italic=True)
c.text(1280, 531, "cũng gọi kubectl apply", 12, color="#555", italic=True)
# tầng tiện ích
for x in (345, 655, 975):
    c.arrow([(x, 650), (x, 690)], "«use»", dash="6,4", lpos=(x + 10, 674), lanchor="start")
c.arrow([(1210, 820), (1210, 870), (1120, 870), (1120, 900)], "hỏi ⇄ trả lời", lpos=(1100, 885), lanchor="end", start=True)
c.arrow([(1290, 820), (1290, 900)], "", start=True)
c.text(500, 900, "Hermes Agent: vòng lặp tác tử (quan sát K3s → hỏi Hermes LLM → gọi tool),", 12.5, color="#8a5a00", italic=True)
c.text(500, 918, "hành động thay đổi hệ thống chỉ chạy khi người dùng bấm Duyệt.", 12.5, color="#8a5a00", italic=True)
c.text(500, 950, "Mũi tên nét đứt: phụ thuộc «use» chính, lấy từ lệnh import trong mã nguồn (tên mô-đun = tên file .py)",
       12, color="#555", italic=True)
c.save(out("03-so-do-thanh-phan.svg"))

# ===========================================================================
# 4. BIỂU ĐỒ USE CASE TỔNG QUÁT
# ===========================================================================
def actor(c, x, y, name):
    c.raw(f'<circle cx="{x}" cy="{y}" r="13" fill="#fff" stroke="#333" stroke-width="1.6"/>'
          f'<line x1="{x}" y1="{y+13}" x2="{x}" y2="{y+45}" stroke="#333" stroke-width="1.6"/>'
          f'<line x1="{x-20}" y1="{y+24}" x2="{x+20}" y2="{y+24}" stroke="#333" stroke-width="1.6"/>'
          f'<line x1="{x}" y1="{y+45}" x2="{x-16}" y2="{y+68}" stroke="#333" stroke-width="1.6"/>'
          f'<line x1="{x}" y1="{y+45}" x2="{x+16}" y2="{y+68}" stroke="#333" stroke-width="1.6"/>')
    for i, s in enumerate(name.split("\n")):
        c.text(x, y + 90 + i * 17, s, 14, True)


c = Canvas(1500, 1010, "BIỂU ĐỒ USE CASE TỔNG QUÁT CỦA VIBE HOSTING")
c.raw('<rect x="270" y="70" width="960" height="910" rx="12" fill="#fbfbfb" stroke="#555" stroke-width="1.6"/>')
c.text(750, 98, "Hệ thống Vibe Hosting", 16, True)
UC = {}


def uc(key, cx, cy, label, pal="purple", rx=150):
    head, stroke = {"purple": ("#f3ecf6", "#9673a6"), "orange": ("#fff3e0", "#d79b00"),
                    "green": ("#eef7ec", "#82b366"), "blue": ("#eaf2fc", "#6c8ebf")}[pal]
    c.raw(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="27" fill="{head}" stroke="{stroke}" stroke-width="1.5"/>')
    c.lines(cx, cy, label.split("\n"), 13)
    UC[key] = (cx, cy, rx)


# cột trái: người dùng
uc("login", 470, 150, "Đăng nhập, liên kết GitHub", "blue")
uc("deploy", 470, 235, "Tạo dự án và triển khai")
uc("log", 470, 320, "Theo dõi log triển khai")
uc("cicd", 470, 405, "Bật / tắt CI/CD tự động")
uc("hist", 470, 490, "Xem lịch sử, rollback")
uc("edit", 470, 575, "Sửa mã trực tuyến")
uc("debug", 470, 660, "AI Debug: chẩn đoán, sửa lỗi", "orange")
uc("check", 470, 745, "Xem báo cáo Hermes Check", "orange")
uc("tg", 470, 830, "Chat Hermes qua Telegram", "orange")
uc("del", 470, 915, "Xóa ứng dụng")
# cột phải: mở rộng + admin
uc("db", 860, 175, "Triển khai kèm database", rx=140)
uc("fs", 860, 245, "Fullstack 2 repo / monorepo", rx=140)
uc("cms", 860, 315, "CMS mã nguồn mở / tệp nén", rx=140)
uc("autofix", 860, 405, "AI tự sửa lỗi build", "orange", rx=140)
uc("verify", 860, 490, "Kiểm tra sau triển khai", "orange", rx=140)
uc("approve", 860, 660, "Duyệt hành động AI đề xuất", "orange", rx=140)
uc("users", 1030, 770, "Quản lý người dùng", "green", rx=125)
uc("pkg", 1030, 845, "Quản lý gói hosting", "green", rx=125)
uc("act", 1030, 920, "Xem nhật ký, tài nguyên", "green", rx=125)
uc("ci_run", 860, 575, "Build lại khi có push", rx=140)

actor(c, 140, 420, "Người dùng")
actor(c, 1360, 800, "Quản trị viên")
actor(c, 1360, 470, "GitHub")


def link(a_xy, key, dash=None, label=None, side="left"):
    cx, cy, rx = UC[key]
    x = cx - rx if side == "left" else cx + rx
    c.arrow([a_xy, (x, cy)], label, dash=dash, end=False, sw=1.2)


for k in ["login", "deploy", "log", "cicd", "hist", "edit", "debug", "check", "tg", "del"]:
    link((160, 450), k)
for k in ["users", "pkg", "act"]:
    link((1340, 830), k, side="right")
link((1340, 500), "ci_run", side="right")
c.text(1360, 920, "(có mọi quyền", 12, color="#555", italic=True)
c.text(1360, 937, "của Người dùng)", 12, color="#555", italic=True)


def rel(a, b, label):  # <<extend>> / <<include>> nét đứt, mũi tên mở
    ax, ay, arx = UC[a]
    bx, by, brx = UC[b]
    x1 = ax + arx if bx > ax else ax - arx
    x2 = bx - brx if bx > ax else bx + brx
    c.raw(f'<line x1="{x1}" y1="{ay}" x2="{x2}" y2="{by}" stroke="#333" stroke-width="1.2" stroke-dasharray="6,4" marker-end="url(#open)"/>')
    c.text((x1 + x2) / 2, (ay + by) / 2 - 5, label, 11.5, color="#444", halo=True)


rel("db", "deploy", "«extend»")
rel("fs", "deploy", "«extend»")
rel("cms", "deploy", "«extend»")
rel("deploy", "autofix", "«include»")
rel("deploy", "verify", "«include»")
rel("ci_run", "verify", "«include»")
rel("cicd", "ci_run", "«extend»")
rel("approve", "debug", "«extend»")
c.save(out("02-bieu-do-use-case.svg"))
print("ok")
