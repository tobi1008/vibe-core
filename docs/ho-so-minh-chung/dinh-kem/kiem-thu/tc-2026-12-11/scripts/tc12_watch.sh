#!/bin/bash
# Theo dõi Pod frontend của sample-notes mỗi giây: tên, phase, ready, thời điểm tạo
O=/root/tc/tc12_pods.log; : > $O
end=$(( $(date +%s) + ${1:-900} ))
while [ $(date +%s) -lt $end ]; do
  printf "%s " "$(date '+%F %T')" >> $O
  kubectl get pods -l app=sample-notes-fe -o jsonpath='{range .items[*]}{.metadata.name}|{.status.phase}|{.status.containerStatuses[0].ready}|{.metadata.deletionTimestamp} {end}' >> $O 2>/dev/null
  echo >> $O
  sleep 1
done
