#!/bin/bash
# services.sh up|down                -> postgres:16 (pg, user/pass/db test) + redis:7 on network mymlflow-test
# services.sh pg <name>              -> ISOLATED postgres:16 on its own network mm-<name> (alias pg, test/test/test)
# services.sh pgdown <name>          -> remove that postgres + network
case "$1" in
up) docker network create mymlflow-test >/dev/null 2>&1
    docker run -d --rm --name mymlflow-test-pg --network mymlflow-test --network-alias pg -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=test postgres:16 >/dev/null
    docker run -d --rm --name mymlflow-test-redis --network mymlflow-test --network-alias redis redis:7 >/dev/null
    until docker exec mymlflow-test-pg pg_isready -U test >/dev/null 2>&1; do sleep 1; done; echo up;;
down) docker rm -f mymlflow-test-pg mymlflow-test-redis >/dev/null 2>&1; docker network rm mymlflow-test >/dev/null 2>&1; echo down;;
pg) N=${2:?name}; docker network create "mm-$N" >/dev/null 2>&1
    docker rm -f "mm-$N-pg" >/dev/null 2>&1
    docker run -d --rm --name "mm-$N-pg" --network "mm-$N" --network-alias pg -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=test postgres:16 >/dev/null
    # the official image restarts postgres once after init: wait for a real query twice in a row
    ok=0; for i in $(seq 1 60); do
      if docker exec "mm-$N-pg" psql -U test -d test -tAc 'select 1' >/dev/null 2>&1; then ok=$((ok+1)); [ $ok -ge 3 ] && break; else ok=0; fi; sleep 1; done
    echo "pg up on network mm-$N";;
pgdown) N=${2:?name}; docker rm -f "mm-$N-pg" >/dev/null 2>&1; docker network rm "mm-$N" >/dev/null 2>&1; echo "pg down mm-$N";;
*) echo "usage: services.sh up|down|pg <name>|pgdown <name>"; exit 2;;
esac
