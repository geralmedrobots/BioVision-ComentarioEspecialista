from unittest.mock import Mock, patch

import pytest

from controllers.drive_startup import credenciais_do_projeto, ligar_no_arranque


def test_selecao_sem_ambiguidade(tmp_path, monkeypatch):
    monkeypatch.delenv("BIOVISION_GOOGLE_CREDENTIALS", raising=False)
    assert credenciais_do_projeto(tmp_path) is None
    cred = tmp_path / "client_secret_teste.json"
    cred.touch()
    assert credenciais_do_projeto(tmp_path) == cred
    (tmp_path / "client_secret_outro.json").touch()
    assert credenciais_do_projeto(tmp_path) is None
    monkeypatch.setenv("BIOVISION_GOOGLE_CREDENTIALS", str(cred))
    assert credenciais_do_projeto(tmp_path) == cred


@pytest.mark.parametrize("disponivel", [True, False])
def test_arranque_assincrono(tmp_path, monkeypatch, disponivel):
    from unittest.mock import MagicMock

    monkeypatch.setenv("BIOVISION_GOOGLE_CREDENTIALS", str(tmp_path / "config"))
    janela = Mock()
    janela.title.return_value = "BioVision"
    with (
        patch("controllers.drive_startup.Thread") as thread,
        patch("services.google_auth_service.GoogleAuthService") as auth,
    ):
        drive = MagicMock()
        auth.return_value.ligar.return_value.__enter__.return_value = drive
        if disponivel:
            drive.about.return_value.get.return_value.execute.return_value = {
                "user": {"permissionId": "sintetico"}
            }
        else:
            auth.return_value.ligar.side_effect = OSError
        ligar_no_arranque(janela, "teste", tmp_path)
        auth.assert_not_called()
        verificar = janela.after.call_args.args[1]
        verificar()
        thread.call_args.kwargs["target"]()
        verificar()
        estado = "Ligado" if disponivel else "Desligado"
        janela.title.assert_called_with(f"BioVision · Google Drive — {estado}")
