"""Sinh các sơ đồ tuần tự UML của khóa luận Vibe Hosting (theo code vibe-core và vibehosting-FE).

Chạy: python3 sequences.py && for f in seq-*.svg; do rsvg-convert -z 2 "$f" -o "${f%.svg}.png"; done
"""
import os
from seqlib import Seq

HERE = os.path.dirname(os.path.abspath(__file__))


def out(name):
    return os.path.join(HERE, name)


# ---------------------------------------------------------------------------
# 1. Triển khai repo đơn: POST /api/deploy -> deploy_app (builder_core) -> finalize_pipeline
# ---------------------------------------------------------------------------
s = Seq("SƠ ĐỒ TUẦN TỰ UML: TRIỂN KHAI ỨNG DỤNG TỪ REPO GITHUB", [
    ("u", "Người dùng", "actor"),
    ("fe", "Giao diện Web\n(Next.js)", "fe"),
    ("api", "Vibe Core API\n(FastAPI)", "be"),
    ("bd", "Builder\n(deploy_app)", "be"),
    ("gh", "GitHub", "ext"),
    ("ai", "AI Engine\n(Antigravity / Claude\n/ Gemini Hydrogen)", "ai"),
    ("dh", "Docker Hub", "ext"),
    ("k3s", "K3s API Server", "k8s"),
    ("vf", "Hermes Agent\n(Verifier)", "ai"),
], col_w=165)
s.msg("u", "fe", "Nhập repo, tên app, tên miền, AI")
s.self_msg("fe", "Kiểm tra quyền, tên app, gói tài nguyên")
s.msg("fe", "api", "POST /api/deploy (X-API-Key)")
s.activate("api")
s.self_msg("api", "Kiểm tra tên app, tên miền, URL repo")
s.msg("api", "bd", "Chạy nền deploy_app()", async_=True)
s.ret("api", "fe", "200: đang triển khai")
s.deactivate("api")
s.ret("fe", "u", "Mở trang log triển khai")
s.activate("bd")
s.msg("bd", "gh", "git clone repo")
s.ret("gh", "bd", "Mã nguồn")
s.self_msg("bd", "Vá localhost → 0.0.0.0, đọc cấu trúc dự án")
s.frag_begin("loop", "tối đa 3 lần, đến khi build thành công", "bd", "ai")
s.msg("bd", "ai", "Prompt: mã nguồn (+ log lỗi build lần trước)")
s.ret("ai", "bd", "JSON: nixpacks.toml, deployment/service/ingress, auto_patches")
s.self_msg("bd", "Ghi cấu hình, áp bản vá trong workspace")
s.self_msg("bd", "nixpacks build image <user>/<app>:<tag>")
s.frag_end()
s.msg("bd", "dh", "docker push image")
s.ret("dh", "bd", "Đẩy thành công")
s.msg("bd", "k3s", "kubectl apply deployment, service, ingress")
s.ret("k3s", "bd", "Tài nguyên đã tạo / cập nhật")
s.msg("bd", "vf", "finalize_pipeline(app, workloads)")
s.activate("vf")
s.msg("vf", "k3s", "Chờ rollout, lấy trạng thái Pod, sự kiện, log")
s.ret("k3s", "vf", "Trạng thái workload")
s.msg("vf", "ai", "Hỏi Hermes LLM: phân tích nguyên nhân")
s.ret("ai", "vf", "Tóm tắt, gợi ý")
s.frag_begin("alt", "Pod mới Ready", "bd", "vf")
s.ret("vf", "bd", "Báo cáo healthy → ghi DONE vào log")
s.frag_else("Pod chưa Ready hoặc pipeline lỗi")
s.ret("vf", "bd", "Báo cáo lỗi → ghi ERROR vào log")
s.frag_end()
s.deactivate("vf")
s.deactivate("bd")
s.frag_begin("loop", "mỗi vài giây đến khi gặp DONE / ERROR", "u", "api")
s.msg("fe", "api", "GET /api/logs/{app}")
s.ret("api", "fe", "Log triển khai + báo cáo Hermes")
s.frag_end()
s.ret("fe", "u", "Hiện kết quả và https://<tên miền>")
s.save(out("seq-01-trien-khai-repo.svg"))

# ---------------------------------------------------------------------------
# 2. CI/CD khi push code: webhook GitHub -> redeploy_app (cicd_core) -> rolling update
# ---------------------------------------------------------------------------
s = Seq("SƠ ĐỒ TUẦN TỰ UML: CI/CD TỰ ĐỘNG KHI LẬP TRÌNH VIÊN PUSH CODE", [
    ("dev", "Lập trình viên", "actor"),
    ("gh", "GitHub", "ext"),
    ("api", "Vibe Core API\n(webhook)", "be"),
    ("ci", "CI/CD Core\n(redeploy_app)", "be"),
    ("dh", "Docker Hub", "ext"),
    ("k3s", "K3s API Server", "k8s"),
    ("dep", "Deployment", "k8s"),
    ("pod", "Pod phiên bản mới", "k8s"),
    ("vf", "Hermes Agent\n(Verifier)", "ai"),
], col_w=160)
s.msg("dev", "gh", "git push lên nhánh main")
s.msg("gh", "api", "POST /api/webhooks/github/{app}")
s.activate("api")
s.self_msg("api", "Xác minh chữ ký X-Hub-Signature-256")
s.frag_begin("alt", "chữ ký sai hoặc Auto CI/CD tắt", "gh", "api")
s.ret("api", "gh", "401 / ignored")
s.frag_else("hợp lệ")
s.msg("api", "ci", "Chạy nền redeploy_app(app, branch, repo)", async_=True)
s.ret("api", "gh", "200: pipeline đã kích hoạt")
s.frag_end()
s.deactivate("api")
s.activate("ci")
s.self_msg("ci", "Chặn push từ repo không thuộc chủ app")
s.self_msg("ci", "Chọn phần cần build lại (repo đơn / BE / FE)")
s.msg("ci", "gh", "git fetch + reset --hard origin/<nhánh>")
s.ret("gh", "ci", "Mã nguồn mới")
s.self_msg("ci", "nixpacks build image tag mới (timestamp)")
s.msg("ci", "dh", "docker push image mới")
s.ret("dh", "ci", "Đẩy thành công")
s.msg("ci", "k3s", "kubectl set image (bổ sung readinessProbe nếu thiếu)")
s.msg("k3s", "dep", "Cập nhật template Deployment")
s.msg("dep", "pod", "Rolling update: tạo Pod mới")
s.ret("pod", "dep", "readinessProbe đạt → Ready")
s.ret("dep", "k3s", "Gỡ Pod cũ, lưu lượng sang Pod mới")
s.msg("ci", "vf", "finalize_pipeline()")
s.msg("vf", "k3s", "rollout status, trạng thái Pod, sự kiện")
s.ret("k3s", "vf", "Kết quả rollout")
s.ret("vf", "ci", "Ghi DONE hoặc ERROR + báo cáo kiểm tra")
s.deactivate("ci")
s.note("ci", "k3s", "Nếu bản mới lỗi, người dùng bấm Rollback trên web:\nPOST /api/apps/{app}/rollback → kubectl rollout undo về revision trước.")
s.save(out("seq-02-cicd-push.svg"))

# ---------------------------------------------------------------------------
# 3. AI Debug: analyze -> người dùng duyệt -> execute -> (tuỳ chọn) push bản vá lên GitHub
# ---------------------------------------------------------------------------
s = Seq("SƠ ĐỒ TUẦN TỰ UML: AI DEBUG CHẨN ĐOÁN VÀ SỬA LỖI CÓ DUYỆT", [
    ("u", "Người dùng", "actor"),
    ("fe", "Giao diện Web\n(tab AI Debug)", "fe"),
    ("api", "Vibe Core\n(AI Debug Router)", "be"),
    ("k3s", "K3s API Server", "k8s"),
    ("ai", "AI Engine\n(Antigravity / Claude\n/ Gemini Hydrogen)", "ai"),
    ("sc", "App Scope\n(kiểm tra phạm vi)", "be"),
    ("gh", "GitHub", "ext"),
], col_w=175)
s.msg("u", "fe", "Bấm Phân tích lỗi (kèm ghi chú)")
s.self_msg("fe", "requireAppAccess: đúng chủ app")
s.msg("fe", "api", "POST /api/ai-debug/analyze")
s.activate("api")
s.msg("api", "k3s", "Lấy trạng thái Pod, sự kiện, log (lọc theo app)")
s.ret("k3s", "api", "Ngữ cảnh lỗi")
s.self_msg("api", "Đọc file nghi lỗi trong workspace, log build")
s.msg("api", "ai", "Prompt chẩn đoán (1 lần gọi, trả JSON)")
s.ret("ai", "api", "diagnosis, root_cause, actions[]")
s.ret("api", "fe", "Chẩn đoán + danh sách hành động đề xuất")
s.deactivate("api")
s.ret("fe", "u", "Hiện nguyên nhân và các hành động chờ duyệt")
s.frag_begin("opt", "người dùng bấm Duyệt", "u", "gh")
s.msg("u", "fe", "Chọn và duyệt hành động")
s.msg("fe", "api", "POST /api/ai-debug/{app}/execute")
s.activate("api")
s.frag_begin("loop", "mỗi hành động (theo thứ tự ưu tiên)", "api", "sc")
s.msg("api", "sc", "Kiểm tra tài nguyên / manifest đúng app")
s.ret("sc", "api", "Cho phép hoặc từ chối")
s.msg("api", "k3s", "edit_file / restart / scale / apply / exec_pod")
s.ret("k3s", "api", "Kết quả (ghi nhật ký kiểm toán)")
s.frag_end()
s.frag_begin("opt", "có sửa file và bật tự push", "api", "gh")
s.msg("api", "gh", "git commit + push bản vá lên repo người dùng")
s.ret("gh", "api", "Đã lưu bản vá")
s.frag_end()
s.ret("api", "fe", "Kết quả từng hành động")
s.deactivate("api")
s.frag_end()
s.ret("fe", "u", "Hiện kết quả, có thể chạy lại Hermes Check")
s.save(out("seq-03-ai-debug.svg"))

# ---------------------------------------------------------------------------
# 4. Hermes Butler qua Telegram: hỏi đáp, hành động thay đổi hệ thống phải bấm Duyệt
# ---------------------------------------------------------------------------
s = Seq("SƠ ĐỒ TUẦN TỰ UML: HERMES AGENT (BUTLER) XỬ LÝ YÊU CẦU QUA TELEGRAM", [
    ("u", "Người dùng", "actor"),
    ("tg", "Telegram", "ext"),
    ("bt", "Hermes Agent\n(Butler)", "ai"),
    ("fe", "Frontend\n(danh bạ chủ app)", "fe"),
    ("llm", "Hermes LLM\n(bộ não)", "ai"),
    ("tl", "Hermes Tools", "ai"),
    ("k3s", "K3s API Server", "k8s"),
], col_w=175)
s.msg("u", "tg", "Nhắn: \"app shop bị lỗi, xem giúp\"")
s.msg("bt", "tg", "getUpdates (long polling)")
s.ret("tg", "bt", "Tin nhắn mới")
s.msg("bt", "fe", "GET /api/internal/telegram/directory")
s.ret("fe", "bt", "User liên kết + các app được sở hữu")
s.frag_begin("loop", "mỗi bước của tác tử, đến khi có câu trả lời", "bt", "k3s")
s.msg("bt", "llm", "Prompt: lịch sử chat + kết quả các bước trước")
s.ret("llm", "bt", "Quyết định JSON: gọi tool hoặc trả lời")
s.frag_begin("alt", "tool chỉ đọc (status, logs, events)", "bt", "k3s")
s.msg("bt", "tl", "Gọi tool trong phạm vi app của user")
s.msg("tl", "k3s", "kubectl get / logs")
s.ret("k3s", "tl", "Dữ liệu")
s.ret("tl", "bt", "Kết quả tool")
s.frag_else("tool thay đổi hệ thống (restart, rollback, redeploy)")
s.self_msg("bt", "Không chạy ngay: tạo yêu cầu duyệt, dừng vòng lặp")
s.frag_end()
s.frag_end()
s.msg("bt", "tg", "sendMessage: câu trả lời / đề xuất kèm nút Duyệt, Bỏ qua")
s.ret("tg", "u", "Hiện kết quả hoặc yêu cầu duyệt")
s.frag_begin("opt", "người dùng bấm Duyệt (trong 30 phút)", "u", "k3s")
s.msg("u", "tg", "Bấm Duyệt")
s.msg("bt", "tg", "getUpdates")
s.ret("tg", "bt", "callback_query")
s.msg("bt", "tl", "Thực thi hành động đã duyệt")
s.msg("tl", "k3s", "kubectl rollout restart / undo")
s.ret("k3s", "tl", "Kết quả")
s.ret("tl", "bt", "Kết quả tool")
s.msg("bt", "tg", "sendMessage: báo kết quả")
s.ret("tg", "u", "Nhận kết quả")
s.frag_end()
s.save(out("seq-04-hermes-butler.svg"))
print("ok")
