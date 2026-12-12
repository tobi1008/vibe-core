"""Sơ đồ lớp (UML class diagram) bằng Graphviz.

Trường dữ liệu lấy từ vibehosting/prisma/schema.prisma, apps_config.json (main.py), hermes_verifier.py,
hermes_agent_router.py. Phụ thuộc giữa mô-đun lấy từ các lệnh import thật trong repo vibe-core.
Chạy: python3 uml-graphviz.py
"""
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
PAL = {"blue": ("#dae8fc", "#6c8ebf"), "purple": ("#e1d5e7", "#9673a6"), "green": ("#d5e8d4", "#82b366"),
       "orange": ("#ffe6cc", "#d79b00"), "gray": ("#f5f5f5", "#666666"), "yellow": ("#fff2cc", "#d6b656")}


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def cls(name, attrs, ops=(), pal="blue", stereo=None):
    head, stroke = PAL[pal]
    st = f'<FONT POINT-SIZE="10" COLOR="#555555"><I>{esc(stereo)}</I></FONT><BR/>' if stereo else ""
    a = "<BR ALIGN=\"LEFT\"/>".join(esc(x) for x in attrs) + '<BR ALIGN="LEFT"/>'
    o = ("<BR ALIGN=\"LEFT\"/>".join(esc(x) for x in ops) + '<BR ALIGN="LEFT"/>') if ops else " "
    return (f'<<TABLE BORDER="1" CELLBORDER="1" CELLSPACING="0" CELLPADDING="5" COLOR="{stroke}">'
            f'<TR><TD BGCOLOR="{head}">{st}<B>{esc(name)}</B></TD></TR>'
            f'<TR><TD BGCOLOR="#ffffff" ALIGN="LEFT">{a}</TD></TR>'
            f'<TR><TD BGCOLOR="#ffffff" ALIGN="LEFT">{o}</TD></TR></TABLE>>')


def render(dot, name):
    path = os.path.join(HERE, name)
    with open(path + ".dot", "w", encoding="utf-8") as f:
        f.write(dot)
    subprocess.run(["dot", "-Tsvg", path + ".dot", "-o", path + ".svg"], check=True)
    subprocess.run(["rsvg-convert", "-z", "2", path + ".svg", "-o", path + ".png"], check=True)


FONT = 'fontname="Helvetica"'

# ===========================================================================
# SƠ ĐỒ LỚP
# ===========================================================================
dot = f"""digraph G {{
graph [{FONT} rankdir=TB newrank=true nodesep=0.5 ranksep=0.7 bgcolor="white" label=<<B>SƠ ĐỒ LỚP (UML CLASS DIAGRAM) CỦA VIBE HOSTING</B>> labelloc=t fontsize=20 pad=0.4];
node [{FONT} shape=plaintext fontsize=12];
edge [{FONT} fontsize=11 color="#333333" arrowhead=none];

subgraph cluster_fe {{ label=<<B>Dữ liệu Frontend · PostgreSQL (Prisma)</B>> style="rounded,filled" fillcolor="#f4f8fe" color="#6c8ebf" fontsize=14;
Package [label={cls("Package", ["+ id: String", "+ name: String", "+ maxProjects: Int", "+ cpuMillicores: Int", "+ memoryMi: Int", "+ allowDatabase: Boolean", "+ dbStorageGi: Int", "+ isDefault: Boolean"], ["+ ganChoUser()"], "blue", "«entity»")}];
User [label={cls("User", ["+ id: String", "+ username: String", "+ email: String", "+ role: String  (user | admin)", "+ githubUsername: String", "- githubToken: String", "+ packageId: String"], ["+ dangNhap()", "+ lienKetGitHub()"], "blue", "«entity»")}];
Project [label={cls("Project", ["+ id: String", "+ app_name: String", "+ repo_url: String", "+ app_domain: String", "+ status: String", "+ arch_type: String", "+ db_type: String", "+ be_domain / fe_domain: String", "+ auto_cicd: Boolean"], ["+ trienKhai()", "+ rollback()", "+ xoa()"], "blue", "«entity»")}];
AppAllocation [label={cls("AppAllocation", ["+ appName: String", "+ cpuMillicores: Int", "+ memoryMi: Int", "+ dbStorageGi: Int", "+ parts: Int"], ["+ chiaTaiNguyen()"], "blue", "«entity»")}];
ActivityLog [label={cls("ActivityLog", ["+ id: String", "+ actorId: String", "+ action: String", "+ target: String", "+ createdAt: DateTime"], [], "blue", "«entity»")}];
}}

subgraph cluster_be {{ label=<<B>Dữ liệu Vibe Core · /opt/vibe-hosting</B>> style="rounded,filled" fillcolor="#f9f5fb" color="#9673a6" fontsize=14;
AppConfig [label={cls("AppConfig", ["+ app_name: String", "+ repo_url: String", "+ app_domain: String", "+ auto_cicd: Boolean", "+ ai_provider: String", "+ primary_github_owner: String", "+ has_token: Boolean", "+ db_type: String"], ["+ save_app_config()", "+ get_app_config()"], "purple", "«apps_config.json»")}];
HealthReport [label={cls("HealthReport", ["+ app_name: String", "+ ready: Boolean", "+ status: String", "+ summary: String", "+ evidence: List", "+ suggestions: List", "+ analyzed_by: String", "+ checked_at: String"], ["+ verify_deployment()", "+ format_report()"], "orange", "«Hermes Verifier»")}];
RemediationAction [label={cls("RemediationAction", ["+ action_type: String", "+ target: String", "+ file_path: String", "+ content / diff: String", "+ command: String", "+ manifest: String", "+ description: String"], ["+ execute_remediation_action()"], "orange", "«AI Debug»")}];
}}

subgraph cluster_k8s {{ label=<<B>Tài nguyên K3s của mỗi ứng dụng</B>> style="rounded,filled" fillcolor="#f5faf4" color="#82b366" fontsize=14;
Ingress [label={cls("Ingress", ["+ host: String", "+ tls: <app>-tls", "+ clusterIssuer: letsencrypt-prod"], ["+ dinhTuyenHTTPS()"], "green")}];
Service [label={cls("Service", ["+ name: String", "+ type: ClusterIP", "+ port / targetPort: Integer"], ["+ phanPhoiLuuLuong()"], "green")}];
Deployment [label={cls("Deployment", ["+ name: <app> | <app>-be | <app>-fe", "+ image: <user>/<app>:<tag>", "+ replicas: 1", "+ revisionHistoryLimit: 2", "+ readinessProbe, preStop"], ["+ rolloutUpdate()", "+ rolloutUndo()"], "green")}];
StatefulSet [label={cls("StatefulSet", ["+ name: <app>-db", "+ image: mysql | postgres | mongo | redis"], ["+ napFileSql()"], "green")}];
Pod [label={cls("Pod", ["+ name: String", "+ phase: String", "+ ready: Boolean", "+ restartCount: Integer"], ["+ startContainer()"], "green")}];
PVC [label={cls("PersistentVolumeClaim", ["+ storage: <dbStorageGi>Gi", "+ storageClass: local-path"], ["+ bindVolume()"], "green")}];
}}

User -> Package [taillabel="0..*" headlabel="0..1" label="  dùng gói"];
User -> Project [arrowtail=diamond dir=back taillabel="1" headlabel="0..*" label="  sở hữu"];
User -> AppAllocation [taillabel="1" headlabel="0..*"];
User -> ActivityLog [arrowtail=diamond dir=back taillabel="1" headlabel="0..*"];
Project -> AppAllocation [taillabel="1" headlabel="1" label="  app_name" style=dashed];
Project -> AppConfig [taillabel="1" headlabel="1" label="  app_name" style=dashed];
AppConfig -> HealthReport [taillabel="1" headlabel="0..1" label="  báo cáo gần nhất"];
HealthReport -> RemediationAction [taillabel="" headlabel="0..*" label="  AI Debug đề xuất" style=dashed arrowhead=open];
Project -> Ingress [taillabel="1" headlabel="1..2"];
Ingress -> Service [taillabel="1" headlabel="1" label="  định tuyến"];
Service -> Pod [taillabel="1" headlabel="1..*" label="  phân phối"];
Project -> Deployment [arrowtail=diamond dir=back taillabel="1" headlabel="1..2"];
Project -> StatefulSet [arrowtail=diamond dir=back taillabel="1" headlabel="0..1"];
Deployment -> Pod [taillabel="1" headlabel="1..*" label="  quản lý bản sao"];
StatefulSet -> Pod [taillabel="1" headlabel="1"];
StatefulSet -> PVC [taillabel="1" headlabel="1" label="  gắn ổ"];
{{rank=same; Project; AppConfig;}}
{{rank=same; AppAllocation; ActivityLog; Package;}}
}}"""
render(dot, "05-so-do-lop")

print("ok")
