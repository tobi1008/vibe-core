"""Biểu đồ use case tổng quát (Hình 3.1 của khóa luận).

Chạy: python3 use-case.py && rsvg-convert -z 2 -b white 07-use-case-tong-quat.svg -o 07-use-case-tong-quat.png
"""
import os
from boxlib import Canvas

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1120, 860
c = Canvas(W, H)
LINE = "#444"


def line(x1, y1, x2, y2, color=LINE):
    c.raw(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="1.2"/>')


def actor(x, y, name):
    c.raw(f'<circle cx="{x}" cy="{y}" r="10" fill="white" stroke="#222" stroke-width="1.6"/>')
    for a in ((x, y + 10, x, y + 36), (x - 16, y + 19, x + 16, y + 19), (x, y + 36, x - 13, y + 56), (x, y + 36, x + 13, y + 56)):
        line(*a, color="#222")
    c.text(x, y + 76, name, 15, True, halo=True)


def uc(x, y, name, rx=140, dash=False):
    d = ' stroke-dasharray="6,4"' if dash else ""
    c.raw(f'<ellipse cx="{x}" cy="{y}" rx="{rx}" ry="19" fill="white" stroke="#222" stroke-width="1.4"{d}/>')
    c.text(x, y + 5, name, 14)


c.raw(f'<rect x="150" y="12" width="790" height="{H - 24}" rx="12" fill="#fcfcfc" stroke="#222" stroke-width="1.6"/>')
c.text(545, 38, "Hệ thống Vibe Hosting", 17, True)

LX, RX, USER, EXT = 325, 775, (65, 330), 1035
left = ["UC01 Đăng ký / Đăng nhập", "UC08 Theo dõi log", "UC10 Lịch sử và rollback", "UC13 Xóa ứng dụng",
        "UC18 Gắn key AI riêng", "UC21 Tài nguyên và tên miền", "UC03 Triển khai repo đơn", "UC04 Triển khai kèm CSDL",
        "UC05 Fullstack / monorepo", "UC06 Triển khai CMS", "UC07 Triển khai từ tệp nén", "UC12 AI Debug",
        "UC14 Quản lý người dùng", "UC15 Đăng nhập thay", "UC17 Quản lý gói hosting"]
Y = {n[:4]: 78 + i * 50 + (20 if i > 11 else 0) for i, n in enumerate(left)}
right = {"UC02": (75, "UC02 Liên kết GitHub"), "UC09": (125, "UC09 Bật, tắt CI/CD"), "UC11": (175, "UC11 Sửa mã và push GitHub"),
         "UC16": (225, "UC16 Tự build lại khi push"), "UC19": (715, "UC19 Chat với Hermes"), "UC20": (775, "UC20 Giám sát và cảnh báo")}

ux, uy = USER[0] + 22, USER[1] + 19
for n in left[:12]:
    line(ux, uy, LX - 140, Y[n[:4]])
# Người dùng nối tới các use case bên phải, đi qua khe giữa hai cột
for k, (y, _) in right.items():
    if k == "UC16":
        continue
    slot = {"UC02": 53, "UC09": 103, "UC11": 153, "UC19": 653, "UC20": 663}[k]
    c.raw(f'<polyline points="{ux},{uy} {LX - 150},{slot} {LX + 150},{slot} {RX - 140},{y}" fill="none" stroke="{LINE}" stroke-width="1.2"/>')
for n in left[12:]:
    line(USER[0] + 22, 749, LX - 140, Y[n[:4]])
for k in ("UC02", "UC09", "UC11", "UC16"):
    line(RX + 140, right[k][0], EXT - 22, 159)
for k in ("UC19", "UC20"):
    line(RX + 140, right[k][0], EXT - 22, 749)

# «include» Chọn AI Engine: mọi hình thức triển khai và AI Debug
EY = Y["UC05"] + 25
for k in ("UC03", "UC04", "UC05", "UC06", "UC07", "UC12"):
    c.arrow([(LX + 140, Y[k]), (RX - 112, EY + (Y[k] - EY) * 0.12)], dash="6,4")
    f = 0.42
    lx, ly = LX + 140 + (RX - 112 - LX - 140) * f, Y[k] + (EY - Y[k]) * f * 0.92
    c.text(lx, ly - 3, "«include»", 12, halo=True)
uc(RX, EY, "Chọn AI Engine", rx=110, dash=True)

for n in left:
    uc(LX, Y[n[:4]], n)
for y, n in right.values():
    uc(RX, y, n)

# Quản trị viên kế thừa Người dùng (generalization)
gx = USER[0]
line(gx, 716, gx, USER[1] + 100)
c.raw(f'<polygon points="{gx},{USER[1] + 84} {gx - 9},{USER[1] + 101} {gx + 9},{USER[1] + 101}" fill="white" stroke="#222" stroke-width="1.4"/>')
actor(*USER, "Người dùng")
actor(gx, 730, "Quản trị viên")
actor(EXT, 140, "GitHub")
actor(EXT, 730, "Telegram")
c.save(os.path.join(HERE, "07-use-case-tong-quat.svg"))
