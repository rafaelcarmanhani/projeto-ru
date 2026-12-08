from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from avaliador_cardapio import load_catalog, normalize


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "previsao" / "data"
CATALOG_PATH = Path(__file__).with_name("catalogo_itens.xlsx")
GROUPING_PATH = (
    DATA_DIR / "data_treatment_completo" / "dados_brutos" / "agrupamento_cardapio.xlsx"
)
OUTPUT_PATH = Path(__file__).with_name("escores_preferencia_dml.csv")

CATEGORIES = {
    "prato_principal_1": "carnes",
    "prato_principal_2": "vegetariano",
    "guarnicao": "guarnicao",
    "sobremesa_1": "sobremesa doce",
}
ONE_HOT_COLUMNS = (
    "mes",
    "dia_semana",
    "dia_mes",
    "prato_principal_1",
    "prato_principal_2",
    "guarnicao",
    "sobremesa_1",
)


def _column_by_normalized_name(data: pd.DataFrame, name: str) -> str:
    columns = {normalize(column): column for column in data.columns}
    try:
        return columns[name]
    except KeyError as error:
        raise ValueError(f"Coluna {name!r} ausente nos dados históricos.") from error


def prepare_area_data(area: str) -> tuple[pd.DataFrame, dict[str, str]]:
    data = pd.read_csv(DATA_DIR / f"data{area}.csv")
    category_columns = {
        category: _column_by_normalized_name(data, category)
        for category in CATEGORIES
    }
    year_column = _column_by_normalized_name(data, "ano")
    month_column = _column_by_normalized_name(data, "mes")
    day_column = _column_by_normalized_name(data, "dia_mes")
    date_filter = ~(
        (data[year_column] == 2023)
        & (data[month_column] == 10)
        & (data[day_column] == 11)
    )
    data = data[date_filter].copy()

    if area == "area1":
        meal_column = _column_by_normalized_name(data, "refeicao")
        total_column = _column_by_normalized_name(data, "total")
        data = data[data[meal_column] != "cafe da manha"].copy()
        side_column = category_columns["guarnicao"]
        data = data[data[side_column].map(normalize) != normalize("Erro de leitura")]
        data = data.dropna()
        data = data[data[total_column] != 0]

    for column in category_columns.values():
        data = data.groupby(column).filter(lambda group: len(group) >= 5)

    one_hot_columns = [
        _column_by_normalized_name(data, column)
        for column in ONE_HOT_COLUMNS
    ]
    if area == "area1":
        one_hot_columns.append(_column_by_normalized_name(data, "refeicao"))
    return pd.get_dummies(data, columns=one_hot_columns), category_columns


def fit_dml_coefficients(
    data: pd.DataFrame,
    category_columns: dict[str, str],
) -> pd.DataFrame:
    from doubleml import DoubleMLData
    from doubleml.plm import DoubleMLPLR
    from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor

    target_column = _column_by_normalized_name(data, "total")
    rows = []
    for category in CATEGORIES:
        treatment_prefix = f"{category_columns[category]}_"
        treatment_columns = [
            column
            for column in data.columns
            if column.startswith(treatment_prefix)
        ]
        if not treatment_columns:
            raise ValueError(f"Nenhum tratamento DML encontrado para {category}.")
        feature_columns = [
            column
            for column in data.columns
            if column not in treatment_columns and column != target_column
        ]
        model = DoubleMLPLR(
            DoubleMLData(
                data,
                y_col=target_column,
                d_cols=treatment_columns,
                x_cols=feature_columns,
            ),
            ml_m=RandomForestClassifier(n_estimators=50, random_state=0),
            ml_l=RandomForestRegressor(n_estimators=50, random_state=0),
            n_folds=3,
        )
        model.fit()
        for treatment, coefficient in zip(treatment_columns, model.coef):
            rows.append(
                {
                    "categoria": category,
                    "grupo_dml": normalize(
                        treatment[len(treatment_prefix):]
                    ),
                    "coeficiente_dml": float(coefficient),
                }
            )
    return pd.DataFrame(rows)


def normalize_category_scores(coefficients: pd.DataFrame) -> pd.DataFrame:
    result = coefficients.copy()
    result["P"] = 5.5
    for _, indices in result.groupby("categoria").groups.items():
        values = result.loc[indices, "coeficiente_dml"]
        minimum, maximum = float(values.min()), float(values.max())
        if maximum > minimum:
            result.loc[indices, "P"] = (
                1.0 + 9.0 * (values - minimum) / (maximum - minimum)
            )
    return result


def _alias_to_dml_group() -> dict[tuple[str, str], str]:
    workbook = pd.ExcelFile(GROUPING_PATH)
    sheets = {normalize(sheet): sheet for sheet in workbook.sheet_names}
    aliases = {}
    for category, sheet_name in CATEGORIES.items():
        sheet = sheets[normalize(sheet_name)]
        groups = pd.read_excel(workbook, sheet_name=sheet, header=None)
        for _, row in groups.iterrows():
            values = [normalize(value) for value in row if pd.notna(value)]
            if values:
                for alias in values:
                    aliases[(category, alias)] = values[0]
    return aliases


def scores_for_area(area: str, catalog: pd.DataFrame) -> pd.DataFrame:
    np.random.seed(42)
    prepared_data, category_columns = prepare_area_data(area)
    coefficients = normalize_category_scores(
        fit_dml_coefficients(prepared_data, category_columns)
    )
    coefficient_lookup = {
        (row.categoria, row.grupo_dml): (
            float(row.coeficiente_dml),
            float(row.P),
        )
        for row in coefficients.itertuples(index=False)
    }
    aliases = _alias_to_dml_group()
    rows = []
    for _, item in catalog.iterrows():
        category = item["_categoria_key"]
        item_key = item["_item_key"]
        group = aliases.get((category, item_key), item_key)
        estimate = coefficient_lookup.get((category, group))
        coefficient, score = estimate if estimate is not None else (None, 5.5)
        rows.append(
            {
                "area": area,
                "categoria": item["categoria"],
                "item": item["item"],
                "grupo_dml": group if estimate is not None else "",
                "coeficiente_dml": coefficient,
                "P": score,
                "origem_preferencia": (
                    "dml" if estimate is not None else "imputado_neutro"
                ),
            }
        )
    return pd.DataFrame(rows)


def main() -> None:
    catalog = load_catalog(CATALOG_PATH)
    scores = pd.concat(
        [scores_for_area(area, catalog) for area in ("area1", "area2")],
        ignore_index=True,
    )
    scores.to_csv(OUTPUT_PATH, index=False, encoding="utf-8-sig")
    for area, group in scores.groupby("area"):
        counts = group["origem_preferencia"].value_counts()
        print(
            f"{area}: {counts.get('dml', 0)} escores DML; "
            f"{counts.get('imputado_neutro', 0)} imputações neutras."
        )
    print(f"Escores salvos em {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
