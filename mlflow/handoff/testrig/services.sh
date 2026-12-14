#!/bin/bash
# services.sh up|down                -> postgres:16 (pg, user/pass/db test) + redis:7 on network mymlflow-test
# services.sh pg <name>              -> ISOLATED postgres:16 on its own network mm-<name> (alias pg, test/test/test)
# services.sh pgdown <name>          -> remove that postgres + network
# services.sh conn <name>            -> w1-connectors integration services on network mm-<name>:
#                                       pg (postgres:16), mysql (mysql:8), mariadb (mariadb:11), mongo (mongo:7),
#                                       clickhouse (clickhouse-server:24.8), all with user test / password test / db test
#                                       env for the tests: TEST_PG_URL, TEST_MYSQL_URL, TEST_MARIADB_URL, TEST_MONGO_URL,
#                                       TEST_CLICKHOUSE_URL (see handoff/ledger/task-w1-connectors-report.md)
# services.sh conndown <name>        -> remove them + the network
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
conn) N=${2:?name}; docker network create "mm-$N" >/dev/null 2>&1
    for c in pg mysql mariadb mongo clickhouse; do docker rm -f "mm-$N-$c" >/dev/null 2>&1; done
    docker run -d --rm --name "mm-$N-pg" --network "mm-$N" --network-alias pg -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=test postgres:16 >/dev/null
    docker run -d --rm --name "mm-$N-mysql" --network "mm-$N" --network-alias mysql -e MYSQL_ROOT_PASSWORD=test -e MYSQL_DATABASE=test -e MYSQL_USER=test -e MYSQL_PASSWORD=test mysql:8 >/dev/null
    docker run -d --rm --name "mm-$N-mariadb" --network "mm-$N" --network-alias mariadb -e MARIADB_ROOT_PASSWORD=test -e MARIADB_DATABASE=test -e MARIADB_USER=test -e MARIADB_PASSWORD=test mariadb:11 >/dev/null
    docker run -d --rm --name "mm-$N-mongo" --network "mm-$N" --network-alias mongo mongo:7 >/dev/null
    docker run -d --rm --name "mm-$N-clickhouse" --network "mm-$N" --network-alias clickhouse -e CLICKHOUSE_DB=test -e CLICKHOUSE_USER=test -e CLICKHOUSE_PASSWORD=test -e CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT=1 clickhouse/clickhouse-server:24.8 >/dev/null
    for i in $(seq 1 90); do
      ok=1
      docker exec "mm-$N-pg" psql -U test -d test -tAc 'select 1' >/dev/null 2>&1 || ok=0
      docker exec "mm-$N-mysql" mysqladmin ping -h 127.0.0.1 -utest -ptest --silent >/dev/null 2>&1 || ok=0
      docker exec "mm-$N-mariadb" healthcheck.sh --connect --innodb_initialized >/dev/null 2>&1 || ok=0
      docker exec "mm-$N-mongo" mongosh --quiet --eval 'db.runCommand({ping:1}).ok' >/dev/null 2>&1 || ok=0
      docker exec "mm-$N-clickhouse" clickhouse-client --user test --password test -q 'select 1' >/dev/null 2>&1 || ok=0
      [ $ok = 1 ] && break; sleep 2; done
    echo "conn services up on network mm-$N (ok=$ok)";;
conndown) N=${2:?name}; for c in pg mysql mariadb mongo clickhouse; do docker rm -f "mm-$N-$c" >/dev/null 2>&1; done; docker network rm "mm-$N" >/dev/null 2>&1; echo "conn down mm-$N";;
*) echo "usage: services.sh up|down|pg <name>|pgdown <name>|conn <name>|conndown <name>"; exit 2;;
esac
