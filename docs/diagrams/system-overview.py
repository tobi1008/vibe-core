"""Sinh sơ đồ tổng quan hệ thống Vibe Hosting (SVG). Render PNG: rsvg-convert -z 2 system-overview.svg -o system-overview.png"""
import os
W, H = 1740, 840
F = "Helvetica, Arial, sans-serif"
out = []
def rect(x, y, w, h, fill, stroke, rx=10, sw=1.5, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')
def text(x, y, s, size=15, bold=False, color="#111", anchor="middle", italic=False):
    st = (' font-weight="bold"' if bold else "") + (' font-style="italic"' if italic else "")
    out.append(f'<text x="{x}" y="{y}" font-family="{F}" font-size="{size}" fill="{color}" text-anchor="{anchor}"{st}>{s}</text>')
def ellipse(cx, cy, rx, ry, fill, stroke, label, size=16):
    out.append(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>')
    text(cx, cy + 6, label, size, True)
def line(pts, color="#333333", dash=None, start=False, end=True, sw=1.4):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    p = " ".join(f"{x},{y}" for x, y in pts)
    m = (' marker-end="url(#a%s)"' % color[1:] if end else "") + (' marker-start="url(#s%s)"' % color[1:] if start else "")
    out.append(f'<polyline points="{p}" fill="none" stroke="{color}" stroke-width="{sw}"{d}{m}/>')
def box(x, y, w, h, lines, stroke):
    rect(x, y, w, h, "#ffffff", stroke, 7)
    n = len(lines); y0 = y + h / 2 - (n - 1) * 9 + 5
    for i, (s, size, bold) in enumerate(lines):
        text(x + w / 2, y0 + i * 19, s, size, bold)
def lane(x, w, title, sub, head, body, stroke, items, sw=1.5, bh=44, step=58):
    y, h = 140, 410
    rect(x, y, w, h, body, stroke, 12, sw)
    out.append(f'<path d="M{x},{y+40} L{x},{y+12} Q{x},{y} {x+12},{y} L{x+w-12},{y} Q{x+w},{y} {x+w},{y+12} L{x+w},{y+40} Z" fill="{head}" stroke="{stroke}" stroke-width="{sw}"/>')
    text(x + w / 2, y + 26, title, 18, True)
    text(x + w / 2, y + 62, sub, 12.5, color="#555", italic=True)
    for i, it in enumerate(items):
        lines = [(it, 15, False)] if isinstance(it, str) else it
        box(x + 16, y + 78 + i * step, w - 32, bh, lines, stroke)

COLORS = ["#333333", "#b85450", "#666666", "#3b6fb6", "#d79b00"]
defs = "".join(f'<marker id="a{c[1:]}" markerWidth="10" markerHeight="10" refX="9" refY="5" orient="auto"><path d="M0,1 L9,5 L0,9 Z" fill="{c}"/></marker>'
               f'<marker id="s{c[1:]}" markerWidth="10" markerHeight="10" refX="1" refY="5" orient="auto"><path d="M10,1 L1,5 L10,9 Z" fill="{c}"/></marker>' for c in COLORS)

# Lanes
lane(170, 270, "Giao diện Vibe Hosting", "Next.js · Vercel", "#dae8fc", "#f4f8fe", "#6c8ebf",
     ["Đăng nhập · GitHub", "Tạo dự án (6 kiểu)", "Log · phiên bản · rollback", "Sửa code · AI Debug", "Quản trị người dùng"])
lane(540, 280, "Vibe Core API", "FastAPI · máy chủ quản lý", "#e1d5e7", "#f9f5fb", "#9673a6",
     ["Luồng triển khai", "AI sinh cấu hình", "Build · push image", "CI/CD qua webhook", "Bảo mật · phân quyền"])
lane(920, 290, "Hermes Agent", "tác tử AI vận hành hệ thống", "#ffe6cc", "#fffaf1", "#d79b00",
     [[("Butler", 15, True), ("chat, AI Debug, xử lý lỗi", 13, False)],
      [("Verifier", 15, True), ("kiểm tra sau triển khai", 13, False)],
      [("Monitor", 15, True), ("giám sát · cảnh báo · báo cáo", 13, False)]], sw=2.6, bh=58, step=76)
lane(1540, 250, "Cụm K3s", "máy chủ chạy ứng dụng", "#d5e8d4", "#f5faf4", "#82b366",
     ["Ứng dụng (Pod)", "Cơ sở dữ liệu", "Ingress · HTTPS", "Cô lập · giới hạn gói"])

# Cổng duyệt của người dùng
R = "#b85450"
cx, cy = 1375, 300
out.append(f'<polygon points="{cx},{cy-62} {cx+88},{cy} {cx},{cy+62} {cx-88},{cy}" fill="#f8cecc" stroke="{R}" stroke-width="2.4"/>')
text(cx, cy - 6, "Người dùng", 15, True)
text(cx, cy + 14, "Duyệt?", 15, True)
text(cx, cy - 74, "qua web hoặc Telegram", 12.5, color=R, italic=True)
line([(cx, cy + 62), (cx, cy + 100)], R); text(cx, cy + 118, "Không → hủy, không thay đổi", 12, color=R, anchor="middle")

# External
ellipse(305, 62, 95, 30, "#f5f5f5", "#666", "Người dùng")
ellipse(680, 62, 85, 30, "#f5f5f5", "#666", "GitHub")
ellipse(1065, 62, 90, 30, "#e8f1fd", "#3b6fb6", "Telegram")
ellipse(1065, 790, 95, 30, "#f5f5f5", "#666", "Docker Hub")
rect(975, 590, 180, 62, "#eeeeee", "#777", 8, 1.5, "6,4")
text(1065, 616, "Hermes LLM", 16, True)
text(1065, 637, "bộ não · đổi được model", 12.5, color="#444")

G = "#555"
# Người dùng ⇄ giao diện, Telegram
line([(305, 92), (305, 138)], start=True); text(315, 120, "thao tác ⇄ kết quả", 12.5, anchor="start", color=G)
line([(305, 32), (305, 22), (1065, 22), (1065, 30)], "#3b6fb6", start=True); text(870, 15, "chat · bấm Duyệt", 12.5, color="#3b6fb6")
# GitHub ⇄ Core
line([(660, 92), (660, 138)]); text(652, 120, "push → webhook", 12.5, anchor="end", color=G)
line([(700, 138), (700, 92)]); text(708, 120, "clone · đẩy bản vá", 12.5, anchor="start", color=G)
# Telegram ⇄ Hermes
line([(1045, 94), (1045, 138)], "#3b6fb6"); text(1037, 120, "lệnh · Duyệt", 12.5, anchor="end", color="#3b6fb6")
line([(1085, 138), (1085, 94)], "#3b6fb6"); text(1093, 120, "cảnh báo · đề xuất", 12.5, anchor="start", color="#3b6fb6")
# Giao diện ⇄ Core
line([(440, 320), (538, 320)]); text(489, 310, "REST · API key", 12, color=G)
line([(538, 372), (440, 372)]); text(489, 392, "trạng thái · log", 12, color=G)
# Core ⇄ Hermes
line([(820, 300), (918, 300)]); text(869, 278, "sau deploy ·", 12, color=G); text(869, 292, "yêu cầu debug", 12, color=G)
line([(918, 352), (820, 352)]); text(869, 372, "kết quả ·", 12, color=G); text(869, 386, "đề xuất sửa", 12, color=G)
# Hermes → cổng duyệt → K3s
line([(1212, 300), (1285, 300)], R, sw=2); text(1248, 272, "đề xuất", 12, color=R); text(1248, 288, "thay đổi", 12, color=R)
line([(1463, 300), (1538, 300)], R, sw=2); text(1500, 272, "Có:", 12, color=R, bold=True); text(1500, 288, "thực thi", 12, color=R)
# K3s → Hermes
line([(1538, 470), (1212, 470)]); text(1375, 490, "trạng thái · log · sự kiện", 12, color=G)
# Hermes ⇄ LLM
line([(1065, 552), (1065, 588)], "#666666", dash="5,4", start=True); text(1075, 575, "hỏi ⇄ trả lời", 12, anchor="start", color="#666")
# Core → K3s, Docker Hub
line([(760, 552), (760, 700), (1615, 700), (1615, 552)]); text(1150, 690, "apply manifest · rolling update", 12.5, color=G)
line([(640, 552), (640, 790), (968, 790)]); text(800, 779, "build · push image", 12.5, color=G)
line([(1162, 790), (1715, 790), (1715, 552)]); text(1440, 779, "kéo image · chạy", 12.5, color=G)
# Chú thích
out.append(f'<line x1="180" y1="640" x2="230" y2="640" stroke="{R}" stroke-width="2"/>')
text(240, 645, "Thao tác thay đổi hệ thống (restart, rollback,", 13, color=R, anchor="start")
text(240, 664, "redeploy, áp bản sửa): chỉ chạy khi người dùng Duyệt", 13, color=R, anchor="start")
out.append('<line x1="180" y1="695" x2="230" y2="695" stroke="#3b6fb6" stroke-width="1.6"/>')
text(240, 700, "Kênh Telegram", 13, color="#3b6fb6", anchor="start")

svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="1650" height="{H}" viewBox="150 0 1650 {H}"><defs>{defs}</defs><rect x="150" width="1650" height="{H}" fill="#ffffff"/>' + "".join(out) + "</svg>"
here = os.path.dirname(os.path.abspath(__file__))
open(os.path.join(here, "system-overview.svg"), "w").write(svg)
