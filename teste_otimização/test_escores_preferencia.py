from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd

from avaliador_cardapio import apply_preference_scores, evaluate_menu, load_menu
from gerar_escores_dml import normalize_category_scores


class PreferenceScoreTests(unittest.TestCase):
    def setUp(self):
        self.catalog = pd.DataFrame(
            {
                "item": ["Frango", "Arroz"],
                "categoria": ["prato_principal_1", "guarnicao"],
                "P": [1.0, 1.0],
                "_item_key": ["frango", "arroz"],
                "_categoria_key": ["prato_principal_1", "guarnicao"],
            }
        )
        self.scores = pd.DataFrame(
            {
                "area": ["area1", "area1", "area2", "area2"],
                "categoria": [
                    "prato_principal_1",
                    "guarnicao",
                    "prato_principal_1",
                    "guarnicao",
                ],
                "item": ["Frango", "Arroz", "Frango", "Arroz"],
                "grupo_dml": ["frango", "", "frango", ""],
                "coeficiente_dml": [0.4, None, 0.2, None],
                "P": [10.0, 5.5, 1.0, 5.5],
                "origem_preferencia": [
                    "dml",
                    "imputado_neutro",
                    "dml",
                    "imputado_neutro",
                ],
                "_categoria_key": [
                    "prato_principal_1",
                    "guarnicao",
                    "prato_principal_1",
                    "guarnicao",
                ],
                "_item_key": ["frango", "arroz", "frango", "arroz"],
            }
        )

    def test_area_specific_scores_and_neutral_imputation_are_applied(self):
        area1 = apply_preference_scores(self.catalog, self.scores, "area1")
        area2 = apply_preference_scores(self.catalog, self.scores, "area2")

        self.assertEqual(area1["P"].tolist(), [10.0, 5.5])
        self.assertEqual(area1["origem_preferencia"].tolist(), ["dml", "imputado_neutro"])
        self.assertEqual(area2["P"].tolist(), [1.0, 5.5])

    def test_missing_item_score_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Faltam escores DML"):
            apply_preference_scores(
                self.catalog.iloc[:1],
                self.scores[self.scores["area"] == "area2"].iloc[:0],
                "area2",
            )

    def test_dml_coefficients_are_scaled_within_category(self):
        coefficients = pd.DataFrame(
            {
                "categoria": ["x", "x", "x", "y"],
                "coeficiente_dml": [-2.0, 0.0, 2.0, 4.0],
            }
        )
        scores = normalize_category_scores(coefficients)

        self.assertEqual(scores["P"].tolist(), [1.0, 5.5, 10.0, 5.5])

    def test_evaluation_returns_item_scores_and_reports_neutral_values(self):
        catalog = self.catalog.copy()
        catalog["P"] = [10.0, 5.5]
        catalog["origem_preferencia"] = ["dml", "imputado_neutro"]
        catalog["coeficiente_dml"] = [0.4, None]
        catalog["grupo_dml"] = ["frango", ""]
        for column in ("_especificacao_key", "_composicao_key", "_produto_key"):
            catalog[column] = ""
        menu = pd.DataFrame(
            [
                {"data": date(2026, 5, 4), "refeicao": "Almoco", "item": "Frango"},
                {"data": date(2026, 5, 4), "refeicao": "Almoco", "item": "Arroz"},
            ]
        )

        result = evaluate_menu(catalog, menu, 2026, 5)

        self.assertEqual(result["components"]["preferencia_P"], 15.5)
        self.assertEqual(result["components"]["itens_com_escore_DML"], 1)
        self.assertEqual(result["components"]["itens_com_escore_imputado"], 1)
        self.assertEqual(result["preference_scores"]["P"].sum(), 15.5)
        self.assertTrue(
            any("P=5.5 neutro" in message for message in result["unverified"])
        )

    def test_breakfast_rows_are_ignored_even_when_unknown_to_catalog(self):
        catalog = self.catalog.copy()
        catalog["P"] = [10.0, 5.5]
        catalog["origem_preferencia"] = ["dml", "imputado_neutro"]
        catalog["coeficiente_dml"] = [0.4, None]
        catalog["grupo_dml"] = ["frango", ""]
        for column in ("_especificacao_key", "_composicao_key", "_produto_key"):
            catalog[column] = ""
        menu = pd.DataFrame(
            [
                {
                    "data": date(2026, 5, 4),
                    "refeicao": "Café da manhã",
                    "item": "Item de café sem catálogo",
                },
                {"data": date(2026, 5, 4), "refeicao": "Almoco", "item": "Frango"},
                {"data": date(2026, 5, 4), "refeicao": "Almoco", "item": "Arroz"},
            ]
        )

        result = evaluate_menu(catalog, menu, 2026, 5)

        self.assertEqual(result["components"]["preferencia_P"], 15.5)
        self.assertNotIn("Desjejum", result["preference_scores"]["refeicao"].tolist())
        self.assertNotIn("Desjejum", result["violations"]["refeicao"].tolist())

    def test_load_menu_discards_breakfast_rows(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "menu.csv"
            path.write_text(
                "data,refeicao,item\n"
                "2026-05-04,Café da manhã,Item fora do catálogo\n"
                "2026-05-04,Almoco,Frango\n",
                encoding="utf-8",
            )

            menu = load_menu(path)

        self.assertEqual(len(menu), 1)
        self.assertEqual(menu.iloc[0]["refeicao"], "Almoco")


if __name__ == "__main__":
    unittest.main()
