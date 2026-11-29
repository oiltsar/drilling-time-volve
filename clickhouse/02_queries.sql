-- Запросы ClickHouse для дашборда НПВ Volve.
-- Каждый запрос сохраняется в reports/datalens/<имя>.csv (см. clickhouse/export.sh)
-- и служит источником данных для Yandex DataLens.
-- НПВ, % = часы НПВ / все часы операций (календарное время по рапортам).

-- @name: balance — баланс времени по направлениям бурения
SELECT
    scope                                                        AS direction,
    uniqExact(wellbore)                                          AS wellbores,
    round(sum(hours))                                            AS hours_total,
    round(sumIf(hours, time_class = 'productive'))               AS hours_productive,
    round(sumIf(hours, time_class = 'npt'))                      AS hours_npt,
    round(sumIf(hours, time_class = 'weather'))                  AS hours_weather,
    round(100 * sumIf(hours, time_class = 'npt') / sum(hours), 1)     AS npt_pct,
    round(100 * sumIf(hours, time_class = 'weather') / sum(hours), 1) AS weather_pct,
    round(24 * sumIf(hours, time_class = 'npt') / sum(hours), 1)      AS npt_h_per_day
FROM volve.operations
GROUP BY scope
ORDER BY scope;

-- @name: npt_by_kind — НПВ по видам (ремонт, простой, брак, авария, осложнение, инцидент)
SELECT
    scope                                                                   AS direction,
    npt_kind,
    round(sum(hours), 1)                                                    AS hours_npt,
    round(100 * sum(hours) / sum(sum(hours)) OVER (PARTITION BY scope), 1)  AS share_of_npt_pct
FROM volve.operations
WHERE time_class = 'npt'
GROUP BY scope, npt_kind
ORDER BY scope, hours_npt DESC;

-- @name: pareto_causes — причины НПВ эксплуатационного бурения: Парето с накопленной долей
SELECT
    npt_kind,
    npt_cause,
    round(hours, 1)                                                          AS hours_npt,
    round(100 * hours / sum(hours) OVER (), 1)                               AS share_pct,
    round(100 * sum(hours) OVER (ORDER BY hours DESC ROWS UNBOUNDED PRECEDING)
              / sum(hours) OVER (), 1)                                       AS cumulative_pct
FROM
(
    SELECT npt_kind, npt_cause, sum(hours) AS hours
    FROM volve.operations
    WHERE time_class = 'npt' AND scope = 'эксплуатационное бурение'
    GROUP BY npt_kind, npt_cause
)
ORDER BY hours_npt DESC;

-- @name: quarterly — динамика НПВ и метео по кварталам (эксплуатационное бурение)
SELECT
    toStartOfQuarter(t_start)                                          AS quarter,
    round(sum(hours))                                                  AS hours_total,
    round(100 * sumIf(hours, time_class = 'npt') / sum(hours), 1)      AS npt_pct,
    round(100 * sumIf(hours, time_class = 'weather') / sum(hours), 1)  AS weather_pct
FROM volve.operations
WHERE scope = 'эксплуатационное бурение'
GROUP BY quarter
HAVING hours_total >= 200          -- кварталы с малым объёмом работ дают случайные проценты
ORDER BY quarter;

-- @name: wells — скважины: срок, НПВ и место в рейтинге
SELECT
    wellbore,
    scope                                                          AS direction,
    min(t_start)                                                   AS first_operation,
    round(sum(hours) / 24, 1)                                      AS days,
    max(md)                                                        AS max_md_m,
    round(sumIf(hours, time_class = 'npt'))                        AS hours_npt,
    round(100 * sumIf(hours, time_class = 'npt') / sum(hours), 1)  AS npt_pct,
    rank() OVER (PARTITION BY scope ORDER BY npt_pct DESC)         AS npt_rank
FROM volve.operations
GROUP BY wellbore, scope
ORDER BY scope, npt_rank;

-- @name: repeats — повторяемость: сколько раз случалось и сколько длилось событие НПВ
SELECT
    npt_kind,
    npt_cause,
    count()                                     AS events,
    uniqExact(wellbore)                         AS wellbores,
    round(sum(hours), 1)                        AS hours_npt,
    round(quantileExact(0.5)(hours), 1)         AS median_h,
    round(quantileExact(0.9)(hours), 1)         AS p90_h
FROM volve.npt_events
WHERE scope = 'эксплуатационное бурение'
GROUP BY npt_kind, npt_cause
HAVING events >= 5
ORDER BY hours_npt DESC;
