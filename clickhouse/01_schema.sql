-- ClickHouse: таблицы для кейса НПВ Volve.
-- Источник — витрины reports/marts/*.csv, которые собирает `make report`.
CREATE DATABASE IF NOT EXISTS volve;

-- Операции из суточных рапортов (одна строка = одна операция).
CREATE TABLE IF NOT EXISTS volve.operations
(
    wellbore       LowCardinality(String),
    scope          LowCardinality(String),   -- разведочное / эксплуатационное бурение
    rig_ru         LowCardinality(String),
    program        LowCardinality(String),
    stage          LowCardinality(String),
    campaign       UInt8,
    t_start        DateTime,
    t_end          DateTime,
    hours          Float64,
    md             Nullable(Float64),        -- глубина по стволу, м
    hole_in        Nullable(Float64),        -- диаметр долота, дюймы
    activity_group LowCardinality(String),
    activity       LowCardinality(String),
    state_detail   LowCardinality(String),
    time_class     LowCardinality(String),   -- productive / npt / weather
    event          Nullable(Float64),
    npt_kind       LowCardinality(String),   -- вид НПВ
    npt_cause      LowCardinality(String),   -- причина НПВ
    npt_owner      LowCardinality(String),
    npt_source     LowCardinality(String)
)
ENGINE = MergeTree
ORDER BY (wellbore, t_start);

-- События НПВ: подряд идущие операции НПВ одного вида склеены в одно событие.
CREATE TABLE IF NOT EXISTS volve.npt_events
(
    event     UInt32,
    wellbore  LowCardinality(String),
    scope     LowCardinality(String),
    stage     LowCardinality(String),
    start     DateTime,
    end       DateTime,
    hours     Float64,
    hole_in   Nullable(Float64),
    npt_kind  LowCardinality(String),
    npt_cause LowCardinality(String)
)
ENGINE = MergeTree
ORDER BY (wellbore, start);
