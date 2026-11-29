#!/usr/bin/env bash
# Загружает витрины в локальную базу ClickHouse (clickhouse-local, без сервера).
#   CLICKHOUSE=/путь/к/clickhouse ./clickhouse/load.sh
set -euo pipefail
cd "$(dirname "$0")/.."
CH="${CLICKHOUSE:-clickhouse}"
DB=data/clickhouse
rm -rf "$DB"
"$CH" local --path "$DB" --multiquery < clickhouse/01_schema.sql
"$CH" local --path "$DB" --query "
  INSERT INTO volve.operations
  SELECT * REPLACE (toUInt8(campaign) AS campaign, ifNull(npt_kind, '') AS npt_kind, ifNull(npt_cause, '') AS npt_cause, ifNull(npt_owner, '') AS npt_owner, ifNull(npt_source, '') AS npt_source)
  FROM file('reports/marts/operations.csv', CSVWithNames)
  SETTINGS use_structure_from_insertion_table_in_table_functions = 0"
"$CH" local --path "$DB" --query "
  INSERT INTO volve.npt_events
  SELECT * REPLACE (toUInt32(event) AS event)
  FROM file('reports/marts/npt_events.csv', CSVWithNames)
  SETTINGS use_structure_from_insertion_table_in_table_functions = 0"
"$CH" local --path "$DB" --query "
  SELECT 'operations', count() FROM volve.operations
  UNION ALL SELECT 'npt_events', count() FROM volve.npt_events"
