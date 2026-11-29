"""Сценарий «под моим руководством»: сколько НПВ и метеопростоев сняли бы меры, принятые вовремя.

Правило для всех мер одно: мера включается через REACTION_DAYS суток после третьего случая причины —
к этому моменту повторяемость уже видна в суточных рапортах. Всё, что было раньше, остаётся как в факте.

Расчёт идёт по опубликованным витринам (reports/marts) и комментариям рапортов из базы.
Доли снижения и ставки — допущения, они собраны в начале файла и показаны в README.
Запуск: PYTHONPATH=src python src/volve/scenario.py
"""
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from volve import viz
from volve.viz import ACCENT, GREY, INK, LIGHT

ROOT = Path(__file__).resolve().parents[2]
MARTS = ROOT / "reports" / "marts"

# ---- Допущения ----
TRIGGER_N, REACTION_DAYS = 3, 30          # мера — через 30 суток после 3-го случая
PPR_SHARE = 0.2                           # ППР: 2 ч планового обслуживания на каждые 10 ч снятого ремонта
TIEBACK_AVOID = 0.5                       # колонна-надставка 10¾": доля повторных потерь, снятая разбором после F-12
IDLE_AVOID = {"ожидание материалов, персонала, судна": 0.7,   # завоз заранее
              "ожидание решений и согласований": 0.5}         # заранее согласованные решения на типовые развилки
WEATHER_AVOID = {"вывоз шлама на судно": 0.7,                 # запас ёмкостей под шлам, судно заранее
                 "крановые и грузовые работы": 0.5,           # грузы на борт до окна непогоды
                 "райзер (HP/добычной)": 0.3}                 # операции с райзером — только в окно по прогнозу
RANGE = (0.5, 1.5)                        # нижняя и верхняя оценка: доли снижения × 0,5 и × 1,5 (не выше 0,9)
RIG_DAY_USD = (230_000, 280_000)          # сутки СПБУ для сурового климата, Северное море, 2013: база и верх
PSV_DAY_USD = 23_000                      # сутки судна снабжения ≈ £15 000 × 1,56 $/£ (2013)
UNITS = ["трубный манипулятор и ключи", "верхний привод", "насосы и циркуляционная система",
         "ПВО, райзер и устьевое оборудование", "лебёдка и талевая система",
         "энергетика, гидравлика, системы управления", "краны и грузоподъёмные механизмы"]
WEATHER_RULES = [  # порядок важен: первое совпадение по комментарию рапорта
    ("вывоз шлама на судно", r"cuttings|iso ?tank|skip|back ?load|backload"),
    ("райзер (HP/добычной)", r"riser|hpdr"),
    ("перемещение станка", r"skid|cantilever"),
    ("крановые и грузовые работы", r"crane|vessel|boat|supply|cargo|lift|offload|anchor"),
    ("ветер на буровой: СПО и спуск", r"wind|knot|knop|pooh|rih|fumes|ice"),
]
MEASURES = ["ППР и разбор повторных отказов", "колонна-надставка 10¾\"", "организация: завоз и решения",
            "погода: планирование окон и логистики"]


def load():
    """Операции и события эксплуатационного бурения (строительство скважин) + комментарии рапортов."""
    ops = pd.read_csv(MARTS / "operations.csv", parse_dates=["t_start", "t_end"])
    ev = pd.read_csv(MARTS / "npt_events.csv", parse_dates=["start", "end"])
    con = duckdb.connect(str(ROOT / "data" / "processed" / "volve.duckdb"), read_only=True)
    comments = con.execute("SELECT wellbore, t_start, t_end, comment FROM ops_clean").df()
    con.close()
    ops = ops.merge(comments, on=["wellbore", "t_start", "t_end"], how="left")
    dev = ops[(ops.scope == "эксплуатационное бурение") & (ops.stage == "строительство")].copy()
    ev = ev[(ev.scope == "эксплуатационное бурение") & (ev.stage == "строительство")].copy()
    ev = ev.merge(dev[["event", "program"]].drop_duplicates("event"), on="event")
    return dev, ev


def triggers(cases, key):
    """Момент включения меры по каждой причине: 3-й случай + время реакции."""
    c = cases.sort_values("start")
    third = c.groupby(key).start.apply(lambda s: s.iloc[TRIGGER_N - 1] if len(s) >= TRIGGER_N else pd.NaT)
    return third + pd.Timedelta(days=REACTION_DAYS)


def weather_cases(dev):
    """Метеопростои: причина ожидания по комментарию, эпизод — непрерывная серия по стволу и причине."""
    w = dev[dev.time_class == "weather"].sort_values("t_start").copy()
    text = w.comment.fillna("").str.lower()
    w["cause"] = "прочее, без деталей"
    for name, rx in reversed(WEATHER_RULES):
        w.loc[text.str.contains(rx), "cause"] = name
    gap = w.groupby(["wellbore", "cause"]).t_start.diff() > pd.Timedelta(hours=12)
    w["episode"] = gap.groupby([w.wellbore, w.cause]).cumsum()
    return (w.groupby(["wellbore", "cause", "episode"])
            .agg(start=("t_start", "min"), hours=("hours", "sum")).reset_index())


def tieback_events(dev):
    n = dev[dev.time_class == "npt"]
    hit = n[n.comment.str.contains("tie-?back|tieback", case=False, na=False)].event.unique()
    return set(hit)


def cases_table(dev, ev):
    """Все случаи потерь с мерой, которая к ним применима, и долей снижения. Каждый случай — в одной мере."""
    tb = tieback_events(dev)
    rig_h = dev.groupby("program").hours.sum()
    rows = []

    # 1. Колонна-надставка — отдельная сквозная проблема, забирает свои события первой
    e = ev[ev.event.isin(tb)].assign(cause="колонна-надставка 10¾\"", measure=MEASURES[1], share=TIEBACK_AVOID)
    rows.append(e)
    rest = ev[~ev.event.isin(tb)]

    # 2. Узлы станка: после включения меры НПВ узла падает до лучшего своего уровня (ч на 1000 ч станка)
    for unit in UNITS:
        u = rest[rest.npt_cause == unit]
        rate = u.groupby("program").hours.sum() / rig_h * 1000
        best = rate.min()
        share = (1 - best / rate).clip(lower=0).fillna(0)
        rows.append(u.assign(cause=unit, measure=MEASURES[0], share=u.program.map(share).to_numpy() * (1 - PPR_SHARE),
                             ppr_share=u.program.map(share).to_numpy() * PPR_SHARE))

    # 3. Организационные простои
    for cause, s in IDLE_AVOID.items():
        rows.append(rest[rest.npt_cause == cause].assign(cause=cause, measure=MEASURES[2], share=s))

    c = pd.concat(rows, ignore_index=True)
    c["time_class"] = "npt"
    # 4. Погода
    w = weather_cases(dev)
    w = w[w.cause.isin(WEATHER_AVOID)].assign(measure=MEASURES[3], time_class="weather")
    w["share"] = w.cause.map(WEATHER_AVOID)
    c = pd.concat([c, w], ignore_index=True)
    c["ppr_share"] = c.get("ppr_share", 0).fillna(0)

    trig = triggers(c, "cause")
    c["trigger"] = c.cause.map(trig)
    c["active"] = c.start >= c.trigger
    for name, k in zip(["low", "base", "high"], [RANGE[0], 1.0, RANGE[1]]):
        c[f"saved_{name}"] = np.where(c.active, c.hours * np.minimum(c.share * k, 0.9), 0.0)
    c["ppr_h"] = np.where(c.active, c.hours * c.ppr_share, 0.0)
    # судно снабжения на эпизод, где мера — привезти/вывезти заранее
    logistic = c.cause.isin(["вывоз шлама на судно", "крановые и грузовые работы",
                             "ожидание материалов, персонала, судна"])
    c["psv_days"] = np.where(c.active & logistic, 1, 0)
    return c


def by_well(dev, c):
    wells = pd.read_csv(MARTS / "wells.csv", parse_dates=["start"])
    s = c.pivot_table(index="wellbore", columns="measure", values="saved_base", aggfunc="sum").reindex(columns=MEASURES)
    out = wells[["wellbore", "start", "program", "days", "npt_h", "wow_h"]].merge(s, on="wellbore", how="left").fillna(0)
    out["saved_h"] = out[MEASURES].sum(axis=1)
    out["scenario_npt_wow_h"] = out.npt_h + out.wow_h - out.saved_h
    return out


def totals(c):
    t = c.groupby("measure").agg(cases=("hours", "size"), fact_h=("hours", "sum"), active_h=("hours", lambda s: s[c.loc[s.index, "active"]].sum()),
                                 saved_low=("saved_low", "sum"), saved_base=("saved_base", "sum"), saved_high=("saved_high", "sum"),
                                 ppr_h=("ppr_h", "sum"), psv_days=("psv_days", "sum")).reindex(MEASURES)
    t.loc["итого"] = t.sum()
    hour_usd = RIG_DAY_USD[0] / 24
    t["saved_days"] = t.saved_base / 24
    t["net_usd_base"] = t.saved_base * hour_usd - t.psv_days * PSV_DAY_USD
    t["net_usd_low"] = t.saved_low * hour_usd - t.psv_days * PSV_DAY_USD
    t["net_usd_high"] = t.saved_high * RIG_DAY_USD[1] / 24 - t.psv_days * PSV_DAY_USD
    return t


def ppr_economics(c):
    """ППР против ремонта по узлам: сколько снято ремонта и сколько стоило обслуживание."""
    u = c[c.measure == MEASURES[0]]
    g = u.groupby("cause").agg(events=("hours", "size"), fact_h=("hours", "sum"), median_h=("hours", "median"),
                               saved_h=("saved_base", "sum"), ppr_h=("ppr_h", "sum"))
    g["net_usd"] = g.saved_h * RIG_DAY_USD[0] / 24
    return g.sort_values("saved_h", ascending=False)


def weather_economics(c):
    """Погода: часы ожидания станка против суток судна, по причинам ожидания."""
    w = c[c.measure.isin([MEASURES[3], MEASURES[2]])]
    g = w.groupby("cause").agg(episodes=("hours", "size"), fact_h=("hours", "sum"),
                               median_h=("hours", "median"), saved_h=("saved_base", "sum"), psv_days=("psv_days", "sum"))
    g["rig_usd"] = g.saved_h * RIG_DAY_USD[0] / 24
    g["psv_usd"] = g.psv_days * PSV_DAY_USD
    g["net_usd"] = g.rig_usd - g.psv_usd
    return g.sort_values("saved_h", ascending=False)


# ---- Карта рисков ----
CATEGORY = {
    "ремонт бурового оборудования": "оборудование", "отказ оборудования сервисов": "оборудование",
    "авария": "геология и технология", "осложнение": "геология и технология", "брак": "технология и качество",
    "простой": "организация", "инцидент": "ПБОТОС", "погода": "погода",
}
MEASURE_TEXT = {
    "трубный манипулятор и ключи": ("буровой подрядчик", "реестр повторных отказов, ППР по наработке, ЗИП на борту"),
    "верхний привод": ("буровой подрядчик", "ППР в окна непогоды, приёмка после простоя станка"),
    "насосы и циркуляционная система": ("буровой подрядчик", "ППР клапанов и поршней по наработке, резервный насос"),
    "ПВО, райзер и устьевое оборудование": ("буровой подрядчик", "опрессовка и осмотр по графику, ЗИП уплотнений"),
    "лебёдка и талевая система": ("буровой подрядчик", "осмотр тормозов и каната по наработке"),
    "энергетика, гидравлика, системы управления": ("буровой подрядчик", "ППР гидравлики, проверка систем управления"),
    "краны и грузоподъёмные механизмы": ("буровой подрядчик", "ППР кранов вне окон погрузки"),
    "ловильные работы": ("супервайзер, технолог", "анализ прихватов и слома, КНБК и режимы по опыту соседних скважин"),
    "прихват": ("супервайзер, технолог", "контроль затяжек и очистки ствола, план действий при прихвате"),
    "крепление: негерметичность, недоспуск, повторный спуск": ("технолог, сервис крепления", "разбор после F-12, чек-лист спуска надставки, шаблонирование"),
    "оборудование крепления и заканчивания": ("сервис крепления", "входной контроль, проверка на берегу, ЗИП"),
    "ГИС и канатная техника": ("геофизический подрядчик", "дублирующий прибор на борту, проверка перед спуском"),
    "телесистема, ВЗД и РУС": ("сервис наклонно-направленного бурения", "резервная компоновка, отбор по наработке"),
    "ожидание решений и согласований": ("руководитель проекта", "дерево решений на типовые развилки до начала скважины"),
    "ожидание материалов, персонала, судна": ("логистика", "завоз за окно до операции, график судов"),
    "ОЗЦ": ("технолог", "рецептуры с меньшим временем ОЗЦ, совмещение работ"),
    "ГНВП": ("супервайзер", "прогноз давлений, учебные тревоги, готовность ПВО"),
    "затяжки, посадки, проработки": ("технолог", "очистка ствола, параметры промывки"),
    "травма, падение предметов, остановка по безопасности": ("руководитель проекта", "проверка инструмента на высоте, разбор происшествий"),
    "обслуживание и осмотры вне графика": ("буровой подрядчик", "перевести в график ППР"),
    "узел не указан": ("буровой подрядчик", "требовать узел в рапорте"),
    "райзер (HP/добычной)": ("руководитель проекта", "операции с райзером — только в окно по прогнозу, остальное — пока ждём"),
    "вывоз шлама на судно": ("логистика", "запас ёмкостей под шлам, судно под вывоз заранее"),
    "крановые и грузовые работы": ("логистика", "грузы на борт до непогоды"),
    "ветер на буровой: СПО и спуск": ("супервайзер", "ограничения по ветру соблюдать; заранее планировать работы без крана"),
    "перемещение станка": ("буровой подрядчик", "перемещение — только в окно по прогнозу"),
    "прочее, без деталей": ("супервайзер", "указывать в рапорте, чего ждём"),
}


def _score(x, edges):
    return int(np.searchsorted(edges, x, side="right")) + 1


def risk_register(c, n_wells):
    """Полная карта рисков: категория, вероятность и последствия 1–5, ответственный, мера, остаточный риск."""
    rm = pd.read_csv(MARTS / "risk_map.csv")
    weather = c.attrs["weather_all"]
    rows = rm.rename(columns={"npt_cause": "cause"})[["npt_kind", "cause", "wells", "hours", "p50", "p90", "probability"]]
    wa = weather.groupby(["cause", "wellbore"]).hours.sum().reset_index()
    wg = wa.groupby("cause").agg(wells=("wellbore", "nunique"), hours=("hours", "sum"), p50=("hours", "median"),
                                 p90=("hours", lambda s: s.quantile(0.9))).reset_index()
    wg["npt_kind"], wg["probability"] = "погода", wg.wells / n_wells
    r = pd.concat([rows, wg], ignore_index=True)
    r = r[r.hours >= 10].copy()
    r["category"] = r.npt_kind.map(CATEGORY)
    r["expected_h"] = r.hours / n_wells
    r["P"] = r.probability.apply(lambda p: _score(p, [0.1, 0.3, 0.5, 0.7]))
    r["C"] = r.p90.apply(lambda h: _score(h, [5, 15, 40, 100]))
    r["score"] = r.P * r.C
    r["owner"] = r.cause.map(lambda k: MEASURE_TEXT.get(k, ("—", "—"))[0])
    r["measure"] = r.cause.map(lambda k: MEASURE_TEXT.get(k, ("—", "—"))[1])
    # остаточный риск: доля снижения после включения меры (база), где мера есть
    act = c[c.active].groupby("cause")[["saved_base", "hours"]].sum()
    red = act.saved_base / act.hours
    r["reduction"] = r.cause.map(red).fillna(0)
    r["C_after"] = (r.p90 * (1 - r.reduction)).apply(lambda h: _score(h, [5, 15, 40, 100]))
    r["score_after"] = r.P * r.C_after
    return r.sort_values(["score", "expected_h"], ascending=False)


# ---- Графики ----
SHORT = {"трубный манипулятор и ключи": "манипулятор", "энергетика, гидравлика, системы управления": "энергетика",
         "ПВО, райзер и устьевое оборудование": "ПВО и устье", "насосы и циркуляционная система": "насосы",
         "оборудование крепления и заканчивания": "оборуд. крепления", "ветер на буровой: СПО и спуск": "ветер: СПО",
         "ГИС и канатная техника": "ГИС", "лебёдка и талевая система": "лебёдка", "ожидание решений и согласований": "ожидание решений",
         "ожидание материалов, персонала, судна": "ожидание материалов", "телесистема, ВЗД и РУС": "телесистема",
         "крановые и грузовые работы": "погода: грузы", "травма, падение предметов, остановка по безопасности": "инциденты",
         "краны и грузоподъёмные механизмы": "краны", "крепление: негерметичность, недоспуск, повторный спуск": "брак крепления",
         "вывоз шлама на судно": "погода: шлам", "обслуживание и осмотры вне графика": "внеплановые осмотры",
         "затяжки, посадки, проработки": "затяжки", "райзер (HP/добычной)": "погода: райзер", "прочее, без деталей": "погода: прочее",
         "перемещение станка": "погода: перемещение", "утечки и уплотнения": "утечки"}
STEP_LABEL = ["факт", "ППР и разбор\nотказов", "надставка\n10¾\"", "завоз\nи решения", "погода:\nокна и логистика", "сценарий"]


def _h(x):
    """Целые часы с округлением половины вверх: 4 782,5 → 4 783, чтобы подписи водопада сходились."""
    from decimal import Decimal, ROUND_HALF_UP
    n = int(Decimal(str(x)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return f"{n:,}".replace(",", "\u202f")


def fig_waterfall(t, fact_npt, fact_wow):
    fig, ax = plt.subplots(figsize=(9, 4.4))
    start = fact_npt + fact_wow
    level = start
    ax.bar(0, start, color=GREY, width=0.6)
    ax.text(0, start + 60, f"{_h(start)} ч", ha="center", fontsize=9, fontweight="bold", color=INK)
    for i, m in enumerate(MEASURES, 1):
        v = t.loc[m, "saved_base"]
        level -= v
        ax.bar(i, v, bottom=level, color=ACCENT, width=0.6)
        ax.text(i, level + v + 60, f"−{_h(v)} ч", ha="center", fontsize=9, color=INK)
    n = len(MEASURES) + 1
    ax.bar(n, level, color=GREY, width=0.6)
    ax.text(n, level + 60, f"{_h(level)} ч", ha="center", fontsize=9, fontweight="bold", color=INK)
    ax.set_xticks(range(n + 1), STEP_LABEL, fontsize=8)
    ax.set_yticks([])
    ax.set_ylim(0, start * 1.1)
    saved = start - level
    ax.set_title(f"Меры, принятые вовремя, сняли бы {_h(saved)} ч из {_h(start)} ч НПВ и погоды — {saved / 24:.0f} суток станка")
    return fig


def fig_wells(w):
    w = w.sort_values("start")
    fig, ax = plt.subplots(figsize=(9, 5.2))
    y = np.arange(len(w))[::-1]
    ax.barh(y, w.npt_h + w.wow_h, color=LIGHT, height=0.7, label="снято мерами")
    ax.barh(y, w.scenario_npt_wow_h, color=GREY, height=0.7, label="осталось бы: НПВ + погода")
    top = w.saved_h.nlargest(2).index
    for yi, (i, row) in zip(y, w.iterrows()):
        if row.saved_h >= 1:
            ax.text(row.npt_h + row.wow_h + 8, yi, f"−{row.saved_h:.0f} ч", va="center", fontsize=8,
                    color=ACCENT if i in top else INK, fontweight="bold" if i in top else "normal")
    ax.set_yticks(y, w.wellbore.str.replace("15/9-", ""), fontsize=8)
    ax.set_xlabel("часы НПВ и метеопростоя на скважину")
    ax.legend(loc="lower right", fontsize=8, frameon=False)
    names = " и ".join(w.loc[top].sort_values("start").wellbore.str.replace("15/9-", ""))
    ax.set_title(f"Больше всего сняли бы на {names}: в начале каждой программы, когда отказы только начали повторяться",
                 fontsize=10)
    return fig


def fig_matrix(r):
    fig, ax = plt.subplots(figsize=(9, 6.5))
    for p in range(1, 6):
        for k in range(1, 6):
            s = p * k
            ax.add_patch(plt.Rectangle((k - 0.5, p - 0.5), 1, 1, facecolor="#f6dccb" if s >= 15 else "#eeeeea" if s >= 8 else "#f7f7f5",
                                       edgecolor="white", linewidth=2, zorder=0))
    for (p, k), grp in r.groupby(["P", "C"]):
        names = [SHORT.get(n, n) for n in grp.sort_values("expected_h", ascending=False).cause]
        hot = p * k >= 15
        label = "\n".join(names)
        ax.text(k, p, label, ha="center", va="center", fontsize=7.5, color=ACCENT if hot else INK,
                fontweight="bold" if hot else "normal", linespacing=1.3)
    ax.set_xlim(0.5, 5.5), ax.set_ylim(0.5, 5.5)
    ax.set_xticks(range(1, 6), ["<5 ч", "5–15 ч", "15–40 ч", "40–100 ч", ">100 ч"])
    ax.set_yticks(range(1, 6), ["<10%", "10–30%", "30–50%", "50–70%", "≥70%"])
    ax.tick_params(length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    ax.set_xlabel("последствия: P90 потерь на скважине, где риск случился")
    ax.set_ylabel("вероятность: доля скважин")
    ax.set_title("Красная зона — узлы станка, ПВО, ловильные работы и райзер в непогоду", fontsize=11)
    return fig


def main():
    viz.setup()
    dev, ev = load()
    c = cases_table(dev, ev)
    weather_all = weather_cases(dev)
    c.attrs["weather_all"] = weather_all
    wells = by_well(dev, c)
    t = totals(c)
    risk = risk_register(c, len(wells))

    c.drop(columns=[x for x in c.columns if x in ("comment",)]).to_csv(MARTS / "scenario_cases.csv", index=False)
    wells.to_csv(MARTS / "scenario_wells.csv", index=False)
    t.to_csv(MARTS / "scenario_totals.csv")
    ppr_economics(c).to_csv(MARTS / "scenario_ppr.csv")
    weather_economics(c).to_csv(MARTS / "scenario_weather.csv")
    risk.to_csv(MARTS / "risk_register.csv", index=False)
    weather_all.groupby("cause").hours.agg(["size", "sum"]).to_csv(MARTS / "weather_causes.csv")

    viz.save(fig_waterfall(t, wells.npt_h.sum(), wells.wow_h.sum()), "10_scenario.png")
    viz.save(fig_wells(wells), "11_scenario_wells.png")
    viz.save(fig_matrix(risk), "12_risk_matrix.png")

    pd.set_option("display.width", 220)
    print(t.round(1))
    print(wells.round(1))
    print(ppr_economics(c).round(1))
    print(weather_economics(c).round(0))
    print(risk[["category", "cause", "P", "C", "score", "C_after", "score_after", "expected_h"]].round(1).to_string())


if __name__ == "__main__":
    main()
