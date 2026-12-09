"""Validação dos dados clínicos e das anotações do BioVision."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from math import isfinite
from typing import Any

FIELD_KEYS = {
    "data": "data",
    "hora": "hora",
    "sexo": "sexo",
    "idade": "idade",
    "patologias": "patologias",
    "localizacao": "localizacao",
    "tipo_ferida": "tipo_ferida",
    "id_ferida": "id_ferida",
    "tipo_aposito": "tipo_aposito",
    "momento_captura": "momento de captura",
    "desbridamento": "desbridamento",
    "tempo_ferida": "tempo de ferida",
    "comentario": "comentario",
}

CHOICES = {
    "sexo": {"Feminino", "Masculino"},
    "tipo_ferida": {
        "Pressão",
        "Arterial",
        "Venosa",
        "Mista",
        "Diabética",
        "Cirúrgica",
        "Traumática",
        "Tumoral",
        "Outras",
    },
    "tipo_aposito": {
        "Clorohexidina",
        "Mel",
        "Iodopovidona",
        "Prata",
        "Cloreto de Dialquil Carbamoil",
    },
    "momento_captura": {
        "Antes da limpeza",
        "Após limpeza",
        "Após desbridamento",
    },
    "desbridamento": {"Não", "Autolítico", "Mecânico", "Cirúrgico", "Enzimático"},
    "tempo_ferida": {">6 semanas", "Desconhecido"},
    "patologias": {
        "Nenhuma",
        "Patologias metabólicas",
        "Doenças cardiovasculares",
        "Doenças vasculares periféricas",
        "Doenças respiratórias",
        "Doenças neurológicas",
        "Doenças infeciosas e imunológicas",
        "Doenças renais e hepáticas",
        "Fatores iatrogénicos e terapêuticos",
        "Fatores sistémicos",
        "Fatores comportamentais",
        "Fatores contextuais",
    },
}

ROI_JSON_KEYS = {
    "background": "roi tecido intacto",
    "wound": "roi da ferida",
    "necrotic": "roi tecido necrotico",
    "infected": "roi infetado",
    "healthy": "roi tecido sao",
}
ROI_IMAGE_SIZE = (1280, 720)


class ValidationError(ValueError):
    """Dados inválidos submetidos no formulário clínico."""


def validate_clinical_data(
    values: Mapping[str, Any],
    allowed_locations: Sequence[str],
) -> dict[str, Any]:
    """Valida os campos editáveis sem alterar os nomes do JSON existente."""
    missing: list[str] = []
    for field in (
        "data",
        "hora",
        "sexo",
        "idade",
        "localizacao",
        "tipo_ferida",
        "id_ferida",
        "tipo_aposito",
        "momento_captura",
        "desbridamento",
        "tempo_ferida",
    ):
        value = values.get(field)
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(field)
    if missing:
        raise ValidationError("Campos obrigatórios em falta: " + ", ".join(missing))

    date_value = str(values["data"]).strip()
    time_value = str(values["hora"]).strip()
    try:
        parsed_date = datetime.strptime(date_value, "%d/%m/%Y")
    except ValueError as exc:
        raise ValidationError("A data deve estar no formato dd/mm/aaaa.") from exc
    if parsed_date.strftime("%d/%m/%Y") != date_value:
        raise ValidationError("A data deve estar no formato dd/mm/aaaa.")
    try:
        parsed_time = datetime.strptime(time_value, "%H:%M")
    except ValueError as exc:
        raise ValidationError("A hora deve estar no formato hh:mm.") from exc
    if parsed_time.strftime("%H:%M") != time_value:
        raise ValidationError("A hora deve estar no formato hh:mm.")

    age_value = values["idade"]
    if isinstance(age_value, bool):
        raise ValidationError("A idade deve ser um número inteiro entre 0 e 120.")
    try:
        age = int(age_value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("A idade deve ser um número inteiro entre 0 e 120.") from exc
    if str(age) != str(age_value).strip() or not 0 <= age <= 120:
        raise ValidationError("A idade deve ser um número inteiro entre 0 e 120.")

    result: dict[str, Any] = {
        "data": date_value,
        "hora": time_value,
        "idade": age,
    }
    for field, choices in CHOICES.items():
        if field == "patologias":
            continue
        value = str(values[field]).strip()
        if value not in choices:
            raise ValidationError(f"Valor inválido para o campo {field}.")
        result[field] = value

    wound_id = str(values["id_ferida"]).strip()
    if not wound_id or any(ord(char) < 32 for char in wound_id):
        raise ValidationError("O identificador da ferida não é válido.")
    result["id_ferida"] = wound_id

    locations = values["localizacao"]
    if not isinstance(locations, (list, tuple)) or not locations:
        raise ValidationError("Selecione pelo menos uma localização anatómica.")
    if any(not isinstance(item, str) or item not in allowed_locations for item in locations):
        raise ValidationError("Foi selecionada uma localização anatómica inválida.")
    result["localizacao"] = list(dict.fromkeys(locations))

    pathologies = values.get("patologias", "")
    if not isinstance(pathologies, str):
        raise ValidationError("O campo de patologias tem um tipo inválido.")
    pathologies = pathologies.strip()
    if pathologies and pathologies not in CHOICES["patologias"]:
        raise ValidationError("Valor inválido para o campo patologias.")
    result["patologias"] = pathologies

    comment = values.get("comentario", "")
    if not isinstance(comment, str):
        raise ValidationError("O comentário tem um tipo inválido.")
    result["comentario"] = comment
    return {FIELD_KEYS[field]: value for field, value in result.items()}


def validate_roi_points(points: Any, category: str) -> list[int | float]:
    """Valida a lista plana de coordenadas usada pelos JSON existentes."""
    if category not in ROI_JSON_KEYS:
        raise ValidationError(f"Categoria ROI desconhecida: {category}.")
    if not isinstance(points, (list, tuple)):
        raise ValidationError(f"As coordenadas da ROI {category} devem ser uma lista.")
    if not points:
        return []
    if len(points) < 6 or len(points) % 2:
        raise ValidationError(f"A ROI {category} deve conter pelo menos três pares de coordenadas.")
    validated: list[int | float] = []
    for index, coordinate in enumerate(points):
        if isinstance(coordinate, bool) or not isinstance(coordinate, (int, float)):
            raise ValidationError(f"A ROI {category} contém coordenadas inválidas.")
        if not isfinite(coordinate):
            raise ValidationError(f"A ROI {category} contém coordenadas não finitas.")
        limit = ROI_IMAGE_SIZE[index % 2]
        if not 0 <= coordinate < limit:
            raise ValidationError(f"A ROI {category} contém coordenadas fora da imagem.")
        validated.append(coordinate)
    return validated
