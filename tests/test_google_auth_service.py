import json
from unittest.mock import Mock, patch

import pytest

from services.google_auth_service import GoogleAuthService


def test_rejeita_destino_de_tokens_invalido(tmp_path):
    caminho = tmp_path / "cliente.json"
    caminho.write_text(json.dumps({"installed": {"project_id": "outro"}}))
    with pytest.raises(ValueError):
        GoogleAuthService(caminho, "especialista")


def test_sem_token_pede_consentimento_sem_abrir_navegador(tmp_path):
    caminho = tmp_path / "cliente.json"
    caminho.write_text(
        json.dumps(
            {
                "installed": {
                    "project_id": "biovision-cloud",
                    "client_id": "sintetico",
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                }
            }
        )
    )
    servico = GoogleAuthService(caminho, "especialista")
    outro = GoogleAuthService(caminho, "revisor")
    assert servico.chave != outro.chave
    cofre = type("Cofre", (), {"__module__": "keyring.backends.Windows"})()
    cofre.get_password = Mock(return_value=None)
    with patch("services.google_auth_service.keyring.get_keyring", return_value=cofre):
        with pytest.raises(PermissionError):
            servico.ligar()


def test_restauro_e_primeiro_consentimento(tmp_path):
    caminho = tmp_path / "cliente.json"
    caminho.write_text(
        json.dumps(
            {
                "installed": {
                    "project_id": "biovision-cloud",
                    "client_id": "teste",
                    "client_secret": "sintetico",
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                }
            }
        )
    )
    servico = GoogleAuthService(caminho, "especialista")
    cofre = type("Cofre", (), {"__module__": "keyring.backends.Windows"})()
    cofre.get_password = Mock(side_effect=[None, "sintetico"])
    cofre.set_password = Mock()
    with (
        patch("services.google_auth_service.keyring.get_keyring", return_value=cofre),
        patch("services.google_auth_service.InstalledAppFlow") as fluxo,
        patch("services.google_auth_service.Credentials") as cred,
        patch("services.google_auth_service.build") as construir,
    ):
        fluxo.from_client_config.return_value.run_local_server.return_value.refresh_token = (
            "sintetico"
        )
        assert servico.ligar(interativo=True) == construir.return_value
        assert servico.ligar() == construir.return_value
        cred.return_value.refresh.assert_called_once()
        assert cofre.set_password.call_count == 2


def test_desligar_elimina_credencial_local():
    servico = GoogleAuthService.__new__(GoogleAuthService)
    servico.chave = "chave-sintetica"
    with patch("services.google_auth_service.keyring") as cofre:
        cofre.get_password.return_value = "sintetico"
        servico.desligar()
        cofre.delete_password.assert_called_once_with("BioVision Drive", "chave-sintetica")
