from unittest.mock import Mock

import pytest

from services.google_drive_repository import DriveRepository


def test_paginacao_preserva_identificadores_com_nomes_duplicados():
    api = Mock()
    api.files.return_value.list.return_value.execute.side_effect = [
        {"files": [{"id": "a", "name": "foto.png"}], "nextPageToken": "p"},
        {"files": [{"id": "b", "name": "foto.png"}]},
    ]
    assert [item["id"] for item in DriveRepository(api).listar("pasta")] == ["a", "b"]
    assert api.files.return_value.list.call_args.kwargs["pageToken"] == "p"


def test_listagem_incompleta():
    api = Mock()
    api.files.return_value.list.return_value.execute.return_value = {"incompleteSearch": True}
    with pytest.raises(OSError):
        list(DriveRepository(api).listar("pasta"))


def test_rejeita_transferencia_acima_do_limite():
    api = Mock()
    with pytest.raises(ValueError):
        DriveRepository(api).ler({"size": "12"}, 10)
    api.files.return_value.get_media.assert_not_called()


@pytest.mark.parametrize("corrompido", [False, True])
def test_transferencia_verificada(corrompido):
    import hashlib
    from unittest.mock import patch

    api = Mock()
    repo = DriveRepository(api)
    meta = {"id": "id", "size": "3", "sha256Checksum": hashlib.sha256(b"abc").hexdigest()}
    api.files.return_value.get.return_value.execute.return_value = meta
    assert repo.metadados("id") == meta

    def transferir(destino, pedido, chunksize):
        destino.write(b"xyz" if corrompido else b"abc")
        return Mock(next_chunk=Mock(return_value=(None, True)))

    with patch("googleapiclient.http.MediaIoBaseDownload", side_effect=transferir):
        if corrompido:
            with pytest.raises(ValueError):
                repo.ler(meta, 3)
        else:
            assert repo.ler(meta, 3) == b"abc"
