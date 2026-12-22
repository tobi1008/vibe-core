# Hình 3: ERD. Chạy: python3 hinh_3_erd.py && dot -Tsvg hinh_3_erd.dot | rsvg-convert -z 2 -b white -o ../hinh_3.png
ents = {
 "User": ["PK id : String", "username : String unique", "name, email : String?", "password : String bcrypt", 'role : String = "user"',
          "githubToken, githubRefreshToken : String?", "githubTokenExpiresAt : DateTime?", "githubUsername, githubAvatar : String?",
          "FK packageId → Package.id SetNull", "createdAt, updatedAt"],
 "Project": ["PK id : String", "app_name, repo_url, app_domain : String", 'status : String = "deploying"', 'arch_type : String? = "web_only"',
             "db_type : String?", "be_repo_url, fe_repo_url : String?", "be_domain, fe_domain : String?", "auto_cicd : Boolean = false",
             "FK userId → User.id Cascade", "createdAt, updatedAt"],
 "Package": ["PK id : String", "name : String unique", "description : String?", "maxProjects : Int = 3", "cpuMillicores : Int = 500",
             "memoryMi : Int = 512", "allowDatabase : Boolean = true", "dbStorageGi : Int = 1", "isDefault : Boolean = false", "createdAt, updatedAt"],
 "ActivityLog": ["PK id : String", "FK userId → User.id Cascade", "actorId : String?", "action : String", "target, detail : String?", "createdAt"],
 "AppAllocation": ["PK appName : String", "FK userId → User.id Cascade", "cpuMillicores : Int", "memoryMi : Int", "dbStorageGi : Int = 0", "parts : Int = 1", "updatedAt"],
}
esc = lambda x: x.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
def tbl(nid, title, rows, color="#e8e8e8", extra=""):
    r = "".join(f'<TR><TD ALIGN="LEFT">{esc(x)}</TD></TR>' for x in rows)
    return f'{nid} [label=<<TABLE BORDER="1" CELLBORDER="0" CELLSPACING="0" CELLPADDING="5" {extra}><TR><TD BGCOLOR="{color}"><B>{title}</B></TD></TR>{r}</TABLE>>];'
s = ['digraph ERD { rankdir=LR; nodesep=0.45; ranksep=1.0; node[shape=plain, fontname="Arial", fontsize=13];',
     'edge[fontname="Arial", fontsize=12, color="#444444", arrowsize=0.9, dir=both, arrowtail=tee, arrowhead=crow, taillabel="1", headlabel="n", labeldistance=1.8, labelangle=35];']
for n, r in ents.items(): s.append(tbl(n, n, r))
s.append(tbl("cfg", "apps_config.json – Vibe Core", ["key: app_name", "repo_url / be_repo_url / fe_repo_url", "deploy_type, db_type, ai_provider", "auto_cicd, primary_github_owner"], "#edf1fa", 'STYLE="dashed"'))
s += ["Package -> User;", "User -> Project;", "User -> ActivityLog;", "User -> AppAllocation;",
      'Project -> cfg [style=dashed, dir=none, taillabel="", headlabel="", label="app_name\\nliên kết logic"];',
      'Project:e -> AppAllocation:e [style=dashed, dir=none, constraint=false, labelangle=-35, taillabel="1", headlabel="0..1", label="app_name = appName\\nliên kết logic"];', "}"]
open("hinh_3_erd.dot", "w").write("\n".join(s))
