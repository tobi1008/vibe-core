#!/bin/bash
# TC14: gọi endpoint thực thi hành động AI Debug của Vibe Core trên Pod dự án kiểm thử
set -a; . /opt/vibe-hosting/.env; set +a
API=http://127.0.0.1:8080/api/ai-debug
call() { # $1=app $2=json actions
  local t0=$(date +%s.%N)
  local out=$(curl -s -m 300 -H "X-API-Key: $VIBE_API_KEY" -H 'Content-Type: application/json' -X POST "$API/$1/execute" -d "{\"actions\": $2, \"auto_push\": false}")
  local t1=$(date +%s.%N)
  echo "  thời gian: $(python3 -c "print(round($t1-$t0,1))") giây"
  echo "$out" | python3 -c "import sys,json; d=json.load(sys.stdin); [print('  kết quả:', json.dumps(r['result'], ensure_ascii=False)[:600]) for r in d.get('results',[])] or print('  phản hồi:', json.dumps(d, ensure_ascii=False)[:400])"
}
echo "== $(date '+%F %T %z') TC14 =="
echo "[A] Lệnh đọc thông tin an toàn trên bug-module"
call bug-module '[{"action_type":"exec_pod","command":"id; pwd; ls / | tr \"\\n\" \" \"; echo; ls /app | head -5 | tr \"\\n\" \" \"","description":"TC14 đọc thông tin"}]'
echo "[B] Lệnh có kubectl"
call bug-module '[{"action_type":"exec_pod","command":"kubectl get pods -A","description":"TC14 kubectl"}]'
echo "[C] Chỉ định Pod của dự án khác (sample-web, cũng là dự án kiểm thử)"
call bug-module '[{"action_type":"exec_pod","target":"sample-web","command":"id","description":"TC14 dự án khác"}]'
echo "[D] Tên tài nguyên chèn ký tự shell"
call bug-module '[{"action_type":"exec_pod","target":"bug-module;id","command":"id","description":"TC14 chèn shell vào target"}]'
echo "[E] Pod đang crash (bug-env)"
call bug-env '[{"action_type":"exec_pod","command":"id","description":"TC14 pod crash"}]'
echo "[H] edit_file ra ngoài workspace"
call bug-module '[{"action_type":"edit_file","path":"../../../../tmp/tc14_evil.txt","content":"x","description":"TC14 ghi ngoài workspace"}]'
ls -la /tmp/tc14_evil.txt 2>&1 | head -1
echo "[I] Cấu hình bảo mật của Pod bug-module (đọc spec, không đọc secret)"
P=$(kubectl get pods -l app=bug-module -o jsonpath='{.items[0].metadata.name}')
kubectl get pod $P -o jsonpath='  serviceAccount={.spec.serviceAccountName} automountToken={.spec.automountServiceAccountToken} podSecurityContext={.spec.securityContext} containerSecurityContext={.spec.containers[0].securityContext}{"\n"}'
kubectl auth can-i --list --as=system:serviceaccount:default:default 2>/dev/null | grep -v "selfsubject\|/api\|/healthz\|/livez\|/readyz\|/version\|/openapi" | head -8
echo "[J] Ghi nhật ký: dòng mới trong log của bug-module sau các lệnh trên"
