from __future__ import annotations

import calendar
import unicodedata
from datetime import date, timedelta
from pathlib import Path

import pandas as pd


MEAL_NAMES = {
    "desjejum": "Desjejum",
    "almoco": "Almoco",
    "janta": "Janta",
}
MEAL_ORDER = ("Desjejum", "Almoco", "Janta")
NO_SCORE_CATEGORIES = {"salada_1", "salada_2", "salada_3"}
SOY_SPECIFICATIONS = {"pts moida", "pts em cubos", "massa com pts"}
WEEKDAYS = ("seg", "ter", "qua", "qui", "sex", "sab", "dom")

COTA_MENSAL_PRODUTO_CARNE = {
    "file de merluza": (1, 1),
    "coxao duro": (2, 1),
    "miolo de alcatra": (4, 4),
    "lagarto": (1, 1),
    "patinho": (3, 2),
    "coxao mole": (2, 2),
    "coxa e sobrecoxa": (2, 2),
    "frango industrializado": (2, 1),
    "peito": (2, 2),
    "lombo": (2, 2),
    "bisteca": (1, 1),
    "pernil": (2, 1),
    "linguica": (1, 1),
    "hamburguer": (1, 1),
}

COTA_MENSAL_ESPECIFICACAO = {
    "pts moida": (8, 5),
    "pts em cubos": (4, 3),
    "ovo cozido": (1, 1),
    "omelete": (1, 1),
    "ovo frito": (2, 2),
    "legume gratinado": (3, 3),
    "legume com queijo": (1, 1),
    "legume": (2, 2),
    "leguminosa": (2, 2),
    "massa com queijo": (1, 1),
    "massa com pts": (1, 1),
}

COTA_MENSAL_COMPOSICAO = {
    "farinha de mandioca": (2, 2),
    "vegetal c": (4, 4),
    "vegetal a folhoso": (2, 2),
    "vegetal nao folhoso": (7, 6),
    "creme espessado": (3, 2),
    "massas": (4, 3),
    "farinha de milho e fuba": (2, 2),
    "farinha de trigo": (2, 1),
}

MISSING_RULE_COLUMNS = (
    "preparo",
    "fritura",
    "a_base_de_ovos",
    "grao_em_conserva",
    "creme_maionese",
    "vegetal",
)


def normalize(value: object) -> str:
    if pd.isna(value):
        return ""
    text = unicodedata.normalize("NFKD", str(value))
    return "".join(char for char in text if not unicodedata.combining(char)).casefold().strip()


def load_catalog(path: str | Path) -> pd.DataFrame:
    catalog = pd.read_excel(path)
    required = {
        "item",
        "categoria",
        "P",
        "especificacao",
        "produto",
        "composicao",
        "embutido",
    }
    missing = sorted(required - set(catalog.columns))
    if missing:
        raise ValueError(f"Colunas obrigatórias ausentes no catálogo: {missing}")
    if catalog["item"].isna().any():
        raise ValueError("O catálogo contém item sem nome.")
    if catalog["item"].map(normalize).duplicated().any():
        raise ValueError("O catálogo contém nomes de item duplicados.")

    catalog = catalog.copy()
    catalog["_item_key"] = catalog["item"].map(normalize)
    for column in catalog.columns:
        if column not in {"item", "_item_key"}:
            catalog[f"_{column}_key"] = catalog[column].map(normalize)
    catalog["P"] = pd.to_numeric(catalog["P"], errors="coerce")
    if catalog["P"].isna().any():
        raise ValueError("A coluna P contém valores ausentes ou não numéricos.")
    return catalog


def load_menu(path: str | Path) -> pd.DataFrame:
    menu = pd.read_csv(path, encoding="utf-8-sig")
    required = {"data", "refeicao", "item"}
    missing = sorted(required - set(menu.columns))
    if missing:
        raise ValueError(f"Colunas obrigatórias ausentes no CSV do cardápio: {missing}")
    if menu.empty:
        raise ValueError("O CSV do cardápio está vazio; preencha-o antes de avaliar.")

    menu = menu.copy()
    menu["data"] = pd.to_datetime(menu["data"], errors="raise").dt.date
    meal_keys = menu["refeicao"].map(normalize)
    invalid_meals = sorted(set(meal_keys) - set(MEAL_NAMES))
    if invalid_meals:
        raise ValueError(
            "Refeições inválidas: "
            f"{invalid_meals}. Use Desjejum, Almoco ou Janta."
        )
    menu["refeicao"] = meal_keys.map(MEAL_NAMES)
    menu["_item_key"] = menu["item"].map(normalize)
    if menu[["data", "refeicao", "_item_key"]].duplicated().any():
        raise ValueError("O CSV repete o mesmo item na mesma data e refeição.")
    return menu


def load_temporal_factors(path: str | Path) -> dict[tuple[str, str], float]:
    factors = pd.read_csv(path, encoding="utf-8-sig")
    required = {"dia_semana", "refeicao", "F"}
    missing = sorted(required - set(factors.columns))
    if missing:
        raise ValueError(f"Colunas obrigatórias ausentes nos fatores temporais: {missing}")
    factors = factors.copy()
    factors["dia_semana"] = factors["dia_semana"].map(normalize)
    factors["refeicao"] = factors["refeicao"].map(normalize).map(MEAL_NAMES)
    factors["F"] = pd.to_numeric(factors["F"], errors="coerce")
    if factors[["dia_semana", "refeicao", "F"]].isna().any().any():
        raise ValueError("Há valores inválidos nos fatores temporais.")
    if factors.duplicated(["dia_semana", "refeicao"]).any():
        raise ValueError("Há fatores temporais duplicados.")
    result = {
        (row.dia_semana, row.refeicao): float(row.F)
        for row in factors.itertuples(index=False)
    }
    expected = {
        (weekday, meal)
        for weekday in WEEKDAYS[:5]
        for meal in ("Almoco", "Janta")
    }
    expected.add(("sab", "Almoco"))
    if set(result) != expected:
        raise ValueError(
            "O arquivo de fatores precisa ter exatamente almoço e jantar "
            "para seg, ter, qua, qui, sex e sab."
        )
    if any(value <= 0 for value in result.values()):
        raise ValueError("Todos os fatores F precisam ser positivos.")
    return result


def catalog_diagnostics(catalog: pd.DataFrame) -> dict[str, object]:
    missing_columns = [column for column in MISSING_RULE_COLUMNS if column not in catalog]
    missing_values = {
        column: int(catalog[column].isna().sum())
        for column in MISSING_RULE_COLUMNS
        if column in catalog and catalog[column].isna().any()
    }
    scored = catalog[~catalog["_categoria_key"].isin(NO_SCORE_CATEGORIES)]
    return {
        "itens": len(catalog),
        "colunas_de_regra_ausentes": missing_columns,
        "valores_ausentes_em_atributos_de_regra": missing_values,
        "valores_distintos_de_P_por_categoria": {
            category: int(group["P"].nunique())
            for category, group in scored.groupby("_categoria_key")
        },
        "P_e_constante_nas_categorias_com_score": bool(
            all(group["P"].nunique() == 1 for _, group in scored.groupby("_categoria_key"))
        ),
    }


def _served_meals(day: date) -> list[str]:
    if day.weekday() == 6:
        return []
    if day.weekday() == 5:
        return ["Desjejum", "Almoco"]
    return ["Desjejum", "Almoco", "Janta"]


def _weekdays_present(year: int, month: int) -> set[date]:
    last_day = calendar.monthrange(year, month)[1]
    return {date(year, month, day) for day in range(1, last_day + 1)}


def evaluate_menu(
    catalog: pd.DataFrame,
    menu: pd.DataFrame,
    year: int,
    month: int,
    temporal_factors: dict[tuple[str, str], float] | None = None,
) -> dict[str, object]:
    if not 1 <= month <= 12:
        raise ValueError("Mês deve estar entre 1 e 12.")
    month_days = _weekdays_present(year, month)
    first_day, last_day = min(month_days), max(month_days)
    if (menu["data"] > last_day).any():
        raise ValueError("O CSV contém datas posteriores ao mês avaliado.")

    menu = menu.copy()
    if "_item_key" not in menu:
        menu["_item_key"] = menu["item"].map(normalize)
    catalog_by_item = catalog.set_index("_item_key", drop=False)
    menu["categoria"] = menu["_item_key"].map(catalog_by_item["_categoria_key"])
    unknown = menu[menu["categoria"].isna()]
    if not unknown.empty:
        names = sorted(unknown["item"].astype(str).unique())
        raise ValueError(f"Itens do CSV ausentes no catálogo: {names}")
    menu["P"] = menu["_item_key"].map(catalog_by_item["P"])
    for column in catalog.columns:
        if column.startswith("_") or column in menu:
            continue
        menu[column] = menu["_item_key"].map(catalog_by_item[column])
    for column in catalog.columns:
        if column.startswith("_") and column.endswith("_key") and column != "_item_key":
            menu[column] = menu["_item_key"].map(catalog_by_item[column])

    findings: list[dict[str, str]] = []
    unverified: set[str] = set()

    def report(rule: str, day: date, meal: str, item: str, detail: str) -> None:
        findings.append(
            {
                "regra": rule,
                "data": day.isoformat(),
                "refeicao": meal,
                "item": item,
                "detalhe": detail,
            }
        )

    target_menu = menu[menu["data"].isin(month_days)].copy()
    month_menu = target_menu
    categories = sorted(catalog["_categoria_key"].dropna().unique())

    for day in sorted(month_days):
        day_rows = target_menu[target_menu["data"] == day]
        expected_meals = _served_meals(day)
        actual_meals = set(day_rows["refeicao"])
        for meal in sorted(set(expected_meals) - actual_meals):
            report("E1-E3", day, meal, "", "Refeição esperada ausente.")
        for meal in sorted(actual_meals - set(expected_meals)):
            report("E1-E3", day, meal, "", "Refeição não prevista para este dia.")

        for meal in expected_meals:
            slot = day_rows[day_rows["refeicao"] == meal]
            expected_categories = (
                ["sobremesa_2"] if meal == "Desjejum" else categories
            )
            for category in expected_categories:
                count = int((slot["categoria"] == category).sum())
                if count != 1:
                    report(
                        "E1-E3",
                        day,
                        meal,
                        "",
                        f"Categoria {category}: esperado 1 item, encontrado {count}.",
                    )
            unexpected = sorted(set(slot["categoria"]) - set(expected_categories))
            for category in unexpected:
                report(
                    "E1-E3",
                    day,
                    meal,
                    "",
                    f"Categoria {category} não é permitida nesta refeição.",
                )

    needs_history = False
    for offset in range(1, 7):
        history_day = first_day - timedelta(days=offset)
        if history_day.weekday() == 6:
            continue
        history_rows = menu[menu["data"] == history_day]
        if history_rows.empty:
            needs_history = True
            break
        expected_history_meals = _served_meals(history_day)
        if set(history_rows["refeicao"]) != set(expected_history_meals):
            needs_history = True
            break
        for meal in expected_history_meals:
            slot = history_rows[history_rows["refeicao"] == meal]
            expected_categories = (
                ["sobremesa_2"] if meal == "Desjejum" else categories
            )
            if any(
                int((slot["categoria"] == category).sum()) != 1
                for category in expected_categories
            ) or not set(slot["categoria"]).issubset(expected_categories):
                needs_history = True
                break
        if needs_history:
            break
    if needs_history:
        unverified.add(
            "Regras móveis de 7 dias: inclua no CSV o histórico completo dos "
            "seis dias anteriores ao início do mês."
        )

    def window_rows(day: date, meal: str | None = None) -> pd.DataFrame:
        start = day - timedelta(days=6)
        selected = menu[(menu["data"] >= start) & (menu["data"] <= day)]
        if meal is not None:
            selected = selected[selected["refeicao"] == meal]
        return selected

    # Não repetição semanal/móvel das categorias com metadados disponíveis.
    for rule, category, meal_filter in [
        ("PP1", "prato_principal_1", None),
        ("OP1", "prato_principal_2", None),
        ("G1", "guarnicao", None),
        ("SO1", "sobremesa_1", None),
        ("1S1", "salada_1", None),
        ("2S1", "salada_2", "Almoco"),
        ("2S1", "salada_2", "Janta"),
        ("SO2", "sobremesa_2", "Almoco"),
        ("SO2", "sobremesa_2", "Janta"),
        ("SO4", "sobremesa_2", "Desjejum"),
    ]:
        candidates = catalog[catalog["_categoria_key"] == category]
        if rule == "1S1":
            candidates = candidates[
                ~candidates["_item_key"].isin({"alface", "chicoria", "almeirao"})
            ]
        for item_key in candidates["_item_key"]:
            display_name = str(catalog_by_item.loc[item_key, "item"])
            for day in sorted(month_days):
                rows = window_rows(day, meal_filter)
                count = int(
                    ((rows["_item_key"] == item_key) & (rows["categoria"] == category)).sum()
                )
                if count > 1:
                    report(rule, day, meal_filter or "Almoco/Janta", display_name,
                           f"Item aparece {count} vezes na janela móvel de 7 dias.")

    if "grao_em_conserva" in catalog:
        grain_items = set(
            catalog.loc[
                pd.to_numeric(catalog["grao_em_conserva"], errors="coerce") == 1,
                "_item_key",
            ]
        )
        for item_key in catalog.loc[
            catalog["_categoria_key"] == "salada_3", "_item_key"
        ]:
            if item_key in grain_items:
                continue
            display_name = str(catalog_by_item.loc[item_key, "item"])
            for meal in ("Almoco", "Janta"):
                for day in sorted(month_days):
                    count = int(
                        (
                            (window_rows(day, meal)["_item_key"] == item_key)
                            & (window_rows(day, meal)["categoria"] == "salada_3")
                        ).sum()
                    )
                    if count > 1:
                        report("3S1", day, meal, display_name,
                               f"Item aparece {count} vezes na janela móvel de 7 dias.")
        for meal, rule in (("Almoco", "3S2"), ("Janta", "3S3")):
            for day in sorted(month_days):
                rows = window_rows(day, meal)
                count = int(
                    (
                        rows["_item_key"].isin(grain_items)
                        & (rows["categoria"] == "salada_3")
                    ).sum()
                )
                if count > 2:
                    report(rule, day, meal, "",
                           f"Grãos em conserva aparecem {count} vezes; máximo 2.")
    else:
        unverified.add("3S1/3S2/3S3: falta a coluna grao_em_conserva.")
    if "a_base_de_ovos" not in catalog:
        unverified.add("OP2/OP3: falta a coluna a_base_de_ovos.")
    if "vegetal" not in catalog:
        unverified.add("O1: falta a coluna vegetal.")
    if "fritura" not in catalog:
        unverified.add("O3: falta a coluna fritura.")
    if "creme_maionese" not in catalog:
        unverified.add("FF4/FF5: falta a coluna creme_maionese.")
    if "vegetal" in catalog:
        vegetable_items = set(
            catalog.loc[catalog["_vegetal_key"] != "", "_item_key"]
        )
        for day in sorted(month_days):
            for meal in ("Almoco", "Janta"):
                slot = target_menu[
                    (target_menu["data"] == day)
                    & (target_menu["refeicao"] == meal)
                    & target_menu["categoria"].isin(
                        {"salada_1", "salada_2", "salada_3", "guarnicao"}
                    )
                ]
                collisions = slot[
                    slot["_item_key"].isin(vegetable_items)
                ].groupby("_vegetal_key")["_item_key"].nunique()
                for vegetable, count in collisions[collisions > 1].items():
                    report("O1", day, meal, vegetable,
                           "Vegetal da salada também foi usado na guarnição.")

    # Frequência de alface e frequências fixas de chicória/almeirão.
    for meal in ("Almoco", "Janta"):
        for day in sorted(month_days):
            rows = window_rows(day, meal)
            count = int((rows["_item_key"] == "alface").sum())
            if count > 2:
                report("1S2/1S3", day, meal, "alface",
                       f"Alface aparece {count} vezes na janela móvel; máximo 2.")
    first_weekday = first_day.weekday()
    for offset in range((7 - first_weekday) % 7, len(month_days), 7):
        week_start = first_day + timedelta(days=offset)
        week = [week_start + timedelta(days=i) for i in range(7)]
        if not all(day in month_days for day in week):
            continue
        week_rows = target_menu[target_menu["data"].isin(week)]
        for item_key in ("chicoria", "almeirao"):
            for meal in ("Almoco", "Janta"):
                count = int(
                    ((week_rows["_item_key"] == item_key)
                     & (week_rows["refeicao"] == meal)).sum()
                )
                if count != 1:
                    report("FF1-FF3b", week_start, meal, item_key,
                           f"Esperado 1 por semana completa, encontrado {count}.")

    # Restrições de prato principal: tipo de carne, embutidos, soja e produto.
    for day in sorted(month_days):
        day_rows = target_menu[target_menu["data"] == day]
        lunch = day_rows[day_rows["refeicao"] == "Almoco"]
        dinner = day_rows[day_rows["refeicao"] == "Janta"]
        pp1_lunch = lunch[lunch["categoria"] == "prato_principal_1"]
        pp1_dinner = dinner[dinner["categoria"] == "prato_principal_1"]
        if not pp1_lunch.empty and not pp1_dinner.empty:
            spec_lunch = set(pp1_lunch["_especificacao_key"]) - {""}
            spec_dinner = set(pp1_dinner["_especificacao_key"]) - {""}
            for specification in sorted(spec_lunch & spec_dinner):
                report("PP2T", day, "Almoco/Janta", "",
                       f"Tipo de prato principal repetido: {specification}.")

        soy_count = int(
            day_rows[
                (day_rows["categoria"] == "prato_principal_2")
                & day_rows["_especificacao_key"].isin(SOY_SPECIFICATIONS)
            ].shape[0]
        )
        if soy_count > 1:
            report("OP4", day, "Almoco/Janta", "",
                   "Opções à base de soja aparecem mais de uma vez no dia.")

        pp2_products = set(
            day_rows.loc[
                day_rows["categoria"] == "prato_principal_2", "_produto_key"
            ]
        ) - {""}
        other_products = set(
            day_rows.loc[
                day_rows["categoria"] != "prato_principal_2", "_produto_key"
            ]
        ) - {""}
        for product in sorted(pp2_products & other_products):
            report("O2", day, "Almoco/Janta", "",
                   f"Produto do prato principal 2 também aparece em outra categoria: {product}.")

        # S4: a mesma salada não aparece nas duas refeições do mesmo dia.
        lunch_salads = set(
            lunch.loc[lunch["categoria"].str.startswith("salada_"), "_item_key"]
        )
        dinner_salads = set(
            dinner.loc[dinner["categoria"].str.startswith("salada_"), "_item_key"]
        )
        for item_key in sorted(lunch_salads & dinner_salads):
            report("S4", day, "Almoco/Janta", str(catalog_by_item.loc[item_key, "item"]),
                   "A mesma salada aparece no almoço e no jantar.")

        # SO3: sobremesa_2 não pode aparecer mais de uma vez no mesmo dia.
        fruit_rows = day_rows[day_rows["categoria"] == "sobremesa_2"]
        for item_key, count in fruit_rows["_item_key"].value_counts().items():
            if count > 1:
                report("SO3", day, "Desjejum/Almoco/Janta",
                       str(catalog_by_item.loc[item_key, "item"]),
                       "A mesma fruta aparece mais de uma vez no dia.")

        if "a_base_de_ovos" in catalog:
            egg_items = set(
                catalog.loc[
                    pd.to_numeric(catalog["a_base_de_ovos"], errors="coerce") == 1,
                    "_item_key",
                ]
            )
            for meal, rule in (("Almoco", "OP2"), ("Janta", "OP3")):
                count = int(
                    (
                        (window_rows(day, meal)["_item_key"].isin(egg_items))
                        & (window_rows(day, meal)["categoria"] == "prato_principal_2")
                    ).sum()
                )
                if count > 2:
                    report(rule, day, meal, "",
                           f"Opções com ovos aparecem {count} vezes; máximo 2.")

    # PP6: especificação da janta não repete no almoço do dia seguinte.
    for day in sorted(month_days):
        previous_dinner = menu[
            (menu["data"] == day - timedelta(days=1))
            & (menu["refeicao"] == "Janta")
            & (menu["categoria"] == "prato_principal_1")
        ]
        today_lunch = target_menu[
            (target_menu["data"] == day)
            & (target_menu["refeicao"] == "Almoco")
            & (target_menu["categoria"] == "prato_principal_1")
        ]
        for specification in sorted(
            (set(previous_dinner["_especificacao_key"]) - {""})
            & (set(today_lunch["_especificacao_key"]) - {""})
        ):
            report("PP6", day, "Almoco", "",
                   f"Especificação repetida após a janta anterior: {specification}.")

    # PP4/PP5: embutidos ficam em apenas uma das refeições por janela de 7 dias.
    if "embutido" in catalog:
        embutido_items = set(
            catalog.loc[pd.to_numeric(catalog["embutido"], errors="coerce") == 1, "_item_key"]
        )
        for day in sorted(month_days):
            rows = window_rows(day)
            selected = rows[
                rows["_item_key"].isin(embutido_items)
                & (rows["categoria"] == "prato_principal_1")
            ]
            used_meals = set(selected["refeicao"])
            if {"Almoco", "Janta"}.issubset(used_meals):
                report("PP4/PP5", day, "Almoco/Janta", "",
                       "Há embutido no almoço e no jantar na janela móvel de 7 dias.")

    # O3 e FF4/FF5 dependem de atributos que não existem no catálogo antigo.
    if "fritura" in catalog:
        fried_items = set(
            catalog.loc[
                pd.to_numeric(catalog["fritura"], errors="coerce") == 1,
                "_item_key",
            ]
        )
        fried_count = int(month_menu["_item_key"].isin(fried_items).sum())
        if fried_count > 4:
            report("O3", last_day, "", "",
                   f"Itens fritos aparecem {fried_count} vezes; máximo 4 no mês.")

    if "creme_maionese" in catalog:
        mayonnaise_items = set(
            catalog.loc[
                pd.to_numeric(catalog["creme_maionese"], errors="coerce") == 1,
                "_item_key",
            ]
        )
        for meal in ("Almoco", "Janta"):
            count = int(
                (
                    month_menu["_item_key"].isin(mayonnaise_items)
                    & (month_menu["refeicao"] == meal)
                ).sum()
            )
            if count != 2:
                report("FF4/FF5", last_day, meal, "",
                       f"Esperado 2 saladas com maionese; encontrado {count}.")

    # T06, T07 e T08: cotas mensais implementadas no modelo de referência.
    for product, (lunch_limit, dinner_limit) in COTA_MENSAL_PRODUTO_CARNE.items():
        if not (
            (catalog["_categoria_key"] == "prato_principal_1")
            & (catalog["_produto_key"] == product)
        ).any():
            continue
        group = month_menu[
            (month_menu["categoria"] == "prato_principal_1")
            & (month_menu["_produto_key"] == product)
        ]
        if len(group) < 1:
            report("T06min", first_day, "", product,
                   "O produto precisa aparecer ao menos uma vez no mês.")
        for meal, limit in (("Almoco", lunch_limit), ("Janta", dinner_limit)):
            count = int((group["refeicao"] == meal).sum())
            if count > limit:
                report("T06max", last_day, meal, product,
                       f"Limite {limit}; encontrado {count}.")

    for specification, (lunch_quota, dinner_limit) in COTA_MENSAL_ESPECIFICACAO.items():
        if not (
            (catalog["_categoria_key"] == "prato_principal_2")
            & (catalog["_especificacao_key"] == specification)
        ).any():
            continue
        group = month_menu[
            (month_menu["categoria"] == "prato_principal_2")
            & (month_menu["_especificacao_key"] == specification)
        ]
        lunch_count = int((group["refeicao"] == "Almoco").sum())
        dinner_count = int((group["refeicao"] == "Janta").sum())
        if lunch_count != lunch_quota:
            report("T07", last_day, "Almoco", specification,
                   f"Esperado {lunch_quota}; encontrado {lunch_count}.")
        if dinner_count > dinner_limit:
            report("T07", last_day, "Janta", specification,
                   f"Limite {dinner_limit}; encontrado {dinner_count}.")

    for composition, (lunch_quota, dinner_limit) in COTA_MENSAL_COMPOSICAO.items():
        if not (
            (catalog["_categoria_key"] == "guarnicao")
            & (catalog["_composicao_key"] == composition)
        ).any():
            continue
        group = month_menu[
            (month_menu["categoria"] == "guarnicao")
            & (month_menu["_composicao_key"] == composition)
        ]
        lunch_count = int((group["refeicao"] == "Almoco").sum())
        dinner_count = int((group["refeicao"] == "Janta").sum())
        if lunch_count != lunch_quota:
            report("T08", last_day, "Almoco", composition,
                   f"Esperado {lunch_quota}; encontrado {lunch_count}.")
        if dinner_count > dinner_limit:
            report("T08", last_day, "Janta", composition,
                   f"Limite {dinner_limit}; encontrado {dinner_count}.")

    # PEN1/PEN2/PEN3 e BON1/P*F: componentes da função objetivo.
    scored_rows = month_menu[
        ~month_menu["categoria"].isin(NO_SCORE_CATEGORIES)
    ].copy()
    factors_available = temporal_factors is not None
    if factors_available:
        scored_rows["_F"] = [
            1.0 if meal == "Desjejum"
            else temporal_factors[(WEEKDAYS[day.weekday()], meal)]
            for day, meal in zip(scored_rows["data"], scored_rows["refeicao"])
        ]
    else:
        scored_rows["_F"] = 1.0
        unverified.add(
            "P×F: fatores temporais ausentes; o componente mostrado usa F=1 "
            "e é apenas uma aproximação."
        )
    preference = float((scored_rows["P"] * scored_rows["_F"]).sum())

    penalty_2 = 0.0
    penalty_3 = 0.0
    bonus_1 = 0.0
    penalty_1 = 0.0
    for day in sorted(month_days):
        for meal in ("Almoco", "Janta"):
            slot = month_menu[
                (month_menu["data"] == day) & (month_menu["refeicao"] == meal)
            ]
            pp1 = slot[slot["categoria"] == "prato_principal_1"]
            pp2 = slot[slot["categoria"] == "prato_principal_2"]
            if len(pp1) == 1 and len(pp2) == 1:
                excess = float(pp2.iloc[0]["P"] - pp1.iloc[0]["P"] - 1.0)
                penalty_2 += max(0.0, excess)
                if (
                    "preparo" in catalog
                    and pd.notna(pp1.iloc[0].get("preparo"))
                    and normalize(pp1.iloc[0].get("preparo"))
                    == normalize(pp2.iloc[0].get("preparo"))
                ):
                    bonus_1 += 5.0

    repeated = month_menu[
        month_menu["categoria"].isin({"prato_principal_1", "prato_principal_2"})
    ]
    for _, row in repeated.iterrows():
        later = row["data"] + timedelta(days=7)
        if (
            later in month_days
            and ((repeated["data"] == later)
                 & (repeated["refeicao"] == row["refeicao"])
                 & (repeated["_item_key"] == row["_item_key"])).any()
        ):
            penalty_3 += 6.0

    # PEN1 needs complete preparation labels; otherwise it is not guessed.
    if "preparo" not in catalog or catalog["preparo"].isna().all():
        unverified.add("PEN1/BON1: falta a classificação culinária preparo.")
    else:
        slots = [
            (day, meal)
            for day in sorted(month_days)
            for meal in ("Almoco", "Janta")
            if meal in _served_meals(day)
        ]
        for slot_index, (day, meal) in enumerate(slots):
            slot = month_menu[
                (month_menu["data"] == day) & (month_menu["refeicao"] == meal)
            ]
            prep_counts = slot["_preparo_key"].replace("", pd.NA).dropna().value_counts()
            for prep, count in prep_counts.items():
                pp1_count = int(
                    (
                        (slot["_preparo_key"] == prep)
                        & (slot["categoria"] == "prato_principal_1")
                    ).sum()
                )
                pp2_count = int(
                    (
                        (slot["_preparo_key"] == prep)
                        & (slot["categoria"] == "prato_principal_2")
                    ).sum()
                )
                matching_bonus = int(pp1_count == 1 and pp2_count == 1)
                penalty_1 += 50.0 * max(0, int(count) - 1 - matching_bonus)
            for distance in range(1, 5):
                next_index = slot_index + distance
                if next_index >= len(slots):
                    break
                next_day, next_meal = slots[next_index]
                next_slot = month_menu[
                    (month_menu["data"] == next_day)
                    & (month_menu["refeicao"] == next_meal)
                ]
                current_preps = set(slot["_preparo_key"]) - {""}
                next_preps = set(next_slot["_preparo_key"]) - {""}
                penalty_1 += 25.0 / distance * len(current_preps & next_preps)

    objective_partial = preference + bonus_1 - penalty_1 - penalty_2 - penalty_3
    diagnostics = catalog_diagnostics(catalog)
    p_varies = not diagnostics["P_e_constante_nas_categorias_com_score"]
    if not p_varies:
        unverified.add(
            "Preferência: P é constante dentro das categorias com score; "
            "não há diferenciação de popularidade no catálogo."
        )

    complete_objective_inputs = (
        p_varies
        and factors_available
        and "preparo" in catalog
        and catalog["preparo"].notna().any()
    )
    required_rule_columns_present = (
        not diagnostics["colunas_de_regra_ausentes"]
        and not diagnostics["valores_ausentes_em_atributos_de_regra"]
    )
    complete_score = complete_objective_inputs and required_rule_columns_present
    score_100 = None
    if complete_score:
        score_upper_bound = 0.0
        for day in sorted(month_days):
            for meal in _served_meals(day):
                slot_factor = (
                    1.0 if meal == "Desjejum"
                    else temporal_factors[(WEEKDAYS[day.weekday()], meal)]
                )
                expected_categories = ["sobremesa_2"] if meal == "Desjejum" else categories
                for category in expected_categories:
                    if category in NO_SCORE_CATEGORIES:
                        continue
                    category_items = catalog[catalog["_categoria_key"] == category]
                    if not category_items.empty:
                        score_upper_bound += float(category_items["P"].max()) * slot_factor
                if meal != "Desjejum":
                    score_upper_bound += 5.0
        if score_upper_bound > 0:
            score_100 = max(0.0, min(100.0, 100.0 * objective_partial / score_upper_bound))

    preference_index = None
    if not scored_rows.empty:
        preference_index = max(
            0.0,
            min(100.0, 100.0 * (float(scored_rows["P"].mean()) - 1.0) / 9.0),
        )

    violations = pd.DataFrame(
        findings, columns=["regra", "data", "refeicao", "item", "detalhe"]
    )
    return {
        "violations": violations,
        "unverified": sorted(unverified),
        "catalog_diagnostics": diagnostics,
        "components": {
            "preferencia_PxF": preference,
            "bonus_BON1": bonus_1,
            "penalidade_PEN1": penalty_1,
            "penalidade_PEN2": penalty_2,
            "penalidade_PEN3": penalty_3,
            "objetivo_parcial": objective_partial,
            "indice_preferencia_0_100": preference_index,
            "nota_objetivo_0_100": score_100,
            "nota_objetivo_completa": complete_score,
        },
        "status": "incompleto" if unverified else (
            "com violações" if not violations.empty else "sem violações"
        ),
    }
