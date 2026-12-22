"""Hình 4.3 và 4.5 bản chèn vào khóa luận: ít cột, chữ từ 8,5pt trở lên khi in A4 rộng 453pt.

Chạy: python3 sequences_kl.py && for f in kl/seq-0[12]*.svg; do rsvg-convert -z 2.4 "$f" -o "${f%.svg}.png"; done
"""
import os
import re
from seqlib import Seq

os.chdir(os.path.dirname(os.path.abspath(__file__)))
FS=17
a=Seq("",[("u","Người dùng","actor"),("fe","Giao diện\nWeb","fe"),("api","Vibe Core\nAPI","be"),("bd","Builder","be"),("gh","GitHub","ext"),("ai","AI Engine","ai")],col_w=138,top=20,fs=FS,hs=16,step=29,lead=76,tail=16)
s=a
s.msg("u","fe","Nhập repo, tên app")
s.self_msg("fe","Kiểm tra quyền, tên app, gói tài nguyên")
s.msg("fe","api","POST /api/deploy")
s.activate("api")
s.self_msg("api","Kiểm tra tên app, tên miền, URL repo")
s.msg("api","bd","Chạy nền",async_=True)
s.ret("api","fe","200: đã nhận")
s.deactivate("api")
s.activate("bd")
s.msg("bd","gh","git clone")
s.ret("gh","bd","Mã nguồn")
s.self_msg("bd","Vá localhost → 0.0.0.0, đọc cấu trúc")
s.frag_begin("loop","tối đa 3 lần, đến khi build thành công","bd","ai")
s.msg("bd","ai","Mã nguồn (+ log lỗi lần trước)")
s.ret("ai","bd","Cấu hình, manifest, bản vá")
s.self_msg("bd","Áp bản vá, nixpacks build")
s.frag_end()
s.deactivate("bd")
n=s.n
s.save("p43a.svg")
s=Seq("",[("u","Người dùng","actor"),("fe","Giao diện\nWeb","fe"),("bd","Vibe Core\n(Builder)","be"),("dh","Docker Hub","ext"),("k3s","K3s API\nServer","k8s"),("vf","Hermes\nVerifier","ai"),("ll","Hermes\nLLM","ai")],col_w=115,top=20,fs=FS,hs=16,step=29,lead=76,tail=16)
s.n=n
s.activate("bd")
s.msg("bd","dh","docker push")
s.msg("bd","k3s","kubectl apply manifest")
s.msg("bd","vf","finalize_pipeline(app, workloads)")
s.activate("vf")
s.msg("vf","k3s","Chờ rollout")
s.ret("k3s","vf","Pod, log")
s.msg("vf","ll","Hỏi LLM")
s.ret("ll","vf","Giải thích")
s.frag_begin("alt","mọi Pod Ready, ổn định 45 giây","bd","vf")
s.ret("vf","bd","Báo cáo healthy → ghi DONE")
s.frag_else("Pod chưa Ready hoặc pipeline lỗi")
s.ret("vf","bd","Báo cáo lỗi → ghi ERROR")
s.frag_end()
s.deactivate("vf"); s.deactivate("bd")
s.frag_begin("loop","đến DONE / ERROR","fe","bd")
s.msg("fe","bd","GET /api/logs")
s.ret("bd","fe","Log, báo cáo")
s.frag_end()
s.ret("fe","u","Kết quả, URL")
s.save("p43b.svg")
s=Seq("",[("dev","Lập trình viên","actor"),("gh","GitHub","ext"),("api","Vibe Core\nAPI","be"),("ci","CI/CD Core","be"),("dh","Docker Hub","ext"),("k3s","K3s API\nServer","k8s"),("vf","Hermes\nVerifier","ai")],col_w=118,top=20,fs=FS,hs=16,step=29,lead=76,tail=16)
s.msg("dev","gh","git push")
s.msg("gh","api","POST webhook")
s.activate("api")
s.self_msg("api","Xác minh chữ ký X-Hub-Signature-256")
s.frag_begin("alt","sai chữ ký hoặc tắt CI/CD","gh","api")
s.ret("api","gh","401 / ignored")
s.frag_else("hợp lệ")
s.msg("api","ci","Chạy nền",async_=True)
s.ret("api","gh","200: đã nhận")
s.frag_end()
s.deactivate("api")
s.activate("ci")
s.self_msg("ci","Đối chiếu repo, chọn phần build lại")
s.msg("ci","gh","git fetch, reset --hard")
s.ret("gh","ci","Mã nguồn mới")
s.self_msg("ci","nixpacks build, tag theo thời điểm")
s.msg("ci","dh","docker push")
s.msg("ci","k3s","set image, readinessProbe")
s.self_msg("k3s","Rolling update")
s.msg("ci","vf","finalize_pipeline()")
s.msg("vf","k3s","Chờ rollout")
s.ret("k3s","vf","Pod, sự kiện")
s.ret("vf","ci","Báo cáo → ghi DONE hoặc ERROR")
s.deactivate("ci")
s.note("ci","k3s","Bản mới lỗi: người dùng bấm Rollback trên web\n→ kubectl rollout undo về revision trước")
s.save("kl/seq-02-cicd-push.svg")


def inner(f):
    x=open(f,encoding="utf-8").read(); w,h=map(float,re.search(r'width="([\d.]+)" height="([\d.]+)"',x).groups())
    return w,h,x[x.index(">")+1:x.rindex("</svg>")]
w1,h1,a=inner("p43a.svg"); w2,h2,b=inner("p43b.svg"); W=max(w1,w2); lab=30
T='<text x="12" y="%d" font-family="Helvetica, Arial, sans-serif" font-size="17" font-weight="bold">%s</text>'
H=h1+h2+2*lab
open("kl/seq-01-trien-khai-repo.svg","w",encoding="utf-8").write(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}"><rect width="{W}" height="{H}" fill="#fff"/>'+T%(20,"(a) Tiếp nhận yêu cầu, sinh cấu hình và build")+f'<g transform="translate(0,{lab})">{a}</g>'+T%(lab+h1+20,"(b) Triển khai và Hermes Verifier kiểm tra")+f'<g transform="translate(0,{2*lab+h1})">{b}</g></svg>')
print(W,H,"cao khi rộng 453pt:",H*453/W)

os.remove("p43a.svg")
os.remove("p43b.svg")
