# Hình 1: biểu đồ use case tổng quát. Chạy: python3 hinh_1_usecase.py && rsvg-convert -z 2.5 -b white hinh_1.svg -o ../hinh_1.png
W, H = 1720, 1070
F = 'font-family="Arial, Helvetica, sans-serif"'
out = []
def text(x, y, s, size=16, anchor="middle", extra=""):
    out.append(f'<text x="{x}" y="{y}" {F} font-size="{size}" text-anchor="{anchor}" dominant-baseline="middle" {extra}>{s}</text>')
def ell(cx, cy, s, rx=205, dashed=False):
    d = ' stroke-dasharray="7,5"' if dashed else ''
    out.append(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="21" fill="#fff" stroke="#222" stroke-width="1.4"{d}/>'); text(cx, cy+1, s)
def line(x1, y1, x2, y2, dashed=False, arrow=False):
    d = ' stroke-dasharray="7,5"' if dashed else ''
    a = ' marker-end="url(#a)"' if arrow else ''
    out.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#444" stroke-width="1.3"{d}{a}/>')
def actor(x, y, name):
    s = 'stroke="#222" stroke-width="2" fill="none"'
    out.append(f'<circle cx="{x}" cy="{y-38}" r="11" {s}/><line x1="{x}" y1="{y-27}" x2="{x}" y2="{y+5}" {s}/>'
               f'<line x1="{x-18}" y1="{y-14}" x2="{x+18}" y2="{y-14}" {s}/><line x1="{x}" y1="{y+5}" x2="{x-15}" y2="{y+30}" {s}/>'
               f'<line x1="{x}" y1="{y+5}" x2="{x+15}" y2="{y+30}" {s}/>')
    text(x, y+50, name, 17)

out.append('<rect x="250" y="20" width="1200" height="1035" rx="18" fill="none" stroke="#222" stroke-width="1.6"/>')
text(850, 46, "Hệ thống Vibe Hosting", 19)
A = ["UC01 Đăng ký / Đăng nhập", "UC02 Liên kết GitHub", "UC03 Triển khai repo đơn", "UC04 Triển khai kèm CSDL",
     "UC05 Fullstack / monorepo", "UC06 Triển khai CMS", "UC07 Triển khai từ tệp nén", "UC08 Theo dõi log",
     "UC09 Bật, tắt CI/CD", "UC10 Lịch sử và rollback", "UC11 Sửa mã và push GitHub", "UC12 AI Debug",
     "UC13 Xóa ứng dụng", "UC18 Gắn key AI riêng", "UC21 Theo dõi tài nguyên và tên miền",
     "UC19 Chat với Hermes qua Telegram", "UC20 Giám sát và cảnh báo"]
AX, BX = 560, 1170
ay = {s[:4]: 95 + i*57 for i, s in enumerate(A)}
ux, uy = 110, 530
for s in A:
    y = ay[s[:4]]
    line(ux+22, uy-14, AX-205, y)
for s in A: ell(AX, ay[s[:4]], s)
# include / extend
ENG = (BX, 250)
ell(*ENG, "Chọn AI Engine", rx=130, dashed=True)
line(AX+205, ay["UC03"], ENG[0]-131, ENG[1]-4, dashed=True, arrow=True); text(905, 205, "«include»", 13)
line(AX+205, ay["UC12"], ENG[0]-110, ENG[1]+15, dashed=True, arrow=True); text(965, 470, "«include»", 13)
out.append(f'<path d="M {AX+190} {ay["UC04"]-8} C {AX+300} {ay["UC04"]}, {AX+300} {ay["UC03"]}, {AX+200} {ay["UC03"]+8}" fill="none" stroke="#444" stroke-width="1.3" stroke-dasharray="7,5" marker-end="url(#a)"/>')
text(AX+300, ay["UC03"]+30, "«extend»", 13, "start")
# GitHub
ell(BX, 470, "UC16 Tự build lại khi push"); actor(1620, 470, "GitHub"); line(BX+205, 470, 1595, 470-14)
# Admin
for i, s in enumerate(["UC14 Quản lý người dùng", "UC15 Đăng nhập thay", "UC17 Quản lý gói hosting"]):
    y = 640 + i*75; ell(BX, y, s); line(BX+205, y, 1595, 715-14)
actor(1620, 715, "Quản trị viên")
# Telegram
actor(1620, 960, "Telegram")
line(AX+205, ay["UC19"], 1595, 946); line(AX+205, ay["UC20"], 1595, 946)
actor(ux, uy, "Người dùng")
svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
       '<defs><marker id="a" markerWidth="12" markerHeight="10" refX="11" refY="5" orient="auto"><path d="M0,0 L12,5 L0,10 z" fill="#444"/></marker></defs>'
       + "".join(out) + '</svg>')
open("hinh_1.svg", "w").write(svg)
