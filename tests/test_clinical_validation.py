import unittest

from services.clinical_validation import (
    ValidationError,
    validate_clinical_data,
    validate_roi_points,
)


def valid_form():
    return {
        "data": "02/12/2026",
        "hora": "16:11",
        "sexo": "Feminino",
        "idade": "42",
        "patologias": "",
        "localizacao": ["Ombro direito"],
        "tipo_ferida": "Pressão",
        "id_ferida": "W-123",
        "tipo_aposito": "Mel",
        "momento_captura": "Após desbridamento",
        "desbridamento": "Mecânico",
        "tempo_ferida": ">6 semanas",
        "comentario": "Nota clínica\n",
    }


class ClinicalValidationTests(unittest.TestCase):
    def test_maps_editable_form_values_to_legacy_json_keys(self):
        validated = validate_clinical_data(valid_form(), ["Ombro direito"])
        self.assertEqual(validated["momento de captura"], "Após desbridamento")
        self.assertEqual(validated["tipo_aposito"], "Mel")
        self.assertEqual(validated["idade"], 42)
        self.assertEqual(validated["comentario"], "Nota clínica\n")

    def test_rejects_invalid_date_and_time(self):
        form = valid_form()
        form["data"] = "31/02/2026"
        with self.assertRaises(ValidationError):
            validate_clinical_data(form, ["Ombro direito"])

        form = valid_form()
        form["hora"] = "25:61"
        with self.assertRaises(ValidationError):
            validate_clinical_data(form, ["Ombro direito"])

    def test_rejects_out_of_range_age_and_unknown_location(self):
        form = valid_form()
        form["idade"] = "121"
        with self.assertRaises(ValidationError):
            validate_clinical_data(form, ["Ombro direito"])

    def test_rejects_missing_required_field_and_invalid_selection(self):
        form = valid_form()
        del form["id_ferida"]
        with self.assertRaises(ValidationError):
            validate_clinical_data(form, ["Ombro direito"])

        form = valid_form()
        form["momento_captura"] = "Momento inválido"
        with self.assertRaises(ValidationError):
            validate_clinical_data(form, ["Ombro direito"])

    def test_rejects_malformed_identifier_and_optional_selection(self):
        form = valid_form()
        form["id_ferida"] = "ID\ninválido"
        with self.assertRaises(ValidationError):
            validate_clinical_data(form, ["Ombro direito"])

        form = valid_form()
        form["patologias"] = "Valor não previsto"
        with self.assertRaises(ValidationError):
            validate_clinical_data(form, ["Ombro direito"])

        form = valid_form()
        form["localizacao"] = ["Localização desconhecida"]
        with self.assertRaises(ValidationError):
            validate_clinical_data(form, ["Ombro direito"])

    def test_optional_pathologies_and_comment_are_accepted(self):
        form = valid_form()
        form["patologias"] = ""
        form["comentario"] = ""
        result = validate_clinical_data(form, ["Ombro direito"])
        self.assertEqual(result["patologias"], "")
        self.assertEqual(result["comentario"], "")

    def test_empty_roi_is_valid_and_invalid_polygon_is_rejected(self):
        self.assertEqual(validate_roi_points([], "wound"), [])
        self.assertEqual(
            validate_roi_points([1, 2, 3, 4, 5, 6], "wound"),
            [1, 2, 3, 4, 5, 6],
        )
        with self.assertRaises(ValidationError):
            validate_roi_points([1, 2, 3, 4], "wound")
        with self.assertRaises(ValidationError):
            validate_roi_points([1, float("nan"), 3, 4, 5, 6], "wound")
        with self.assertRaises(ValidationError):
            validate_roi_points([1280, 0, 3, 4, 5, 6], "wound")

    def test_rejects_noncanonical_dates_times_and_age_types(self):
        for field, value in (
            ("data", "2/12/2026"),
            ("hora", "6:11"),
            ("idade", True),
            ("idade", "not-a-number"),
            ("idade", None),
            ("idade", "042"),
        ):
            with self.subTest(field=field, value=value):
                form = valid_form()
                form[field] = value
                with self.assertRaises(ValidationError):
                    validate_clinical_data(form, ["Ombro direito"])

    def test_rejects_empty_or_nonstring_optional_and_location_values(self):
        invalid_forms = []
        form = valid_form()
        form["localizacao"] = []
        invalid_forms.append(form)
        form = valid_form()
        form["localizacao"] = [42]
        invalid_forms.append(form)
        form = valid_form()
        form["patologias"] = 42
        invalid_forms.append(form)
        form = valid_form()
        form["comentario"] = 42
        invalid_forms.append(form)
        for invalid_form in invalid_forms:
            with self.subTest(form=invalid_form):
                with self.assertRaises(ValidationError):
                    validate_clinical_data(invalid_form, ["Ombro direito"])

    def test_roi_validation_rejects_unknown_category_and_nonlist(self):
        with self.assertRaises(ValidationError):
            validate_roi_points([], "unknown")
        with self.assertRaises(ValidationError):
            validate_roi_points("1,2,3", "wound")
        with self.assertRaises(ValidationError):
            validate_roi_points([1, 2, 3, 4, 5, True], "wound")


if __name__ == "__main__":
    unittest.main()
