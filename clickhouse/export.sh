#!/usr/bin/env bash
# Выполняет запросы из clickhouse/02_queries.sql и сохраняет каждый в reports/datalens/<имя>.csv.
#   CLICKHOUSE=/путь/к/clickhouse ./clickhouse/export.sh
set -euo pipefail
cd "$(dirname "$0")/.."
CH="${CLICKHOUSE:-clickhouse}"
OUT=reports/datalens
mkdir -p "$OUT"
python3 - "$CH" "$OUT" <<'PY'
import re, subprocess, sys
ch, out = sys.argv[1], sys.argv[2]
text = open("clickhouse/02_queries.sql", encoding="utf-8").read()
for block in re.split(r"\n(?=-- @name:)", text):
    m = re.search(r"-- @name: (\w+)", block)
    if not m:
        continue
    name, sql = m.group(1), block.strip().rstrip(";")
    res = subprocess.run([ch, "local", "--path", "data/clickhouse", "--query",
                          sql + "\nFORMAT CSVWithNames"], capture_output=True, text=True, check=True)
    open(f"{out}/{name}.csv", "w", encoding="utf-8").write(res.stdout)
    print(f"{name}: {res.stdout.count(chr(10)) - 1} строк")
PY
