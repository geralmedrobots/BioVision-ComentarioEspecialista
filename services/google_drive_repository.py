"""Leitura paginada e verificação de objetos autorizados pelo Google Drive."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from typing import Any

CAMPOS = "id,name,mimeType,parents,size,sha256Checksum,version,trashed"


class DriveRepository:
    def __init__(self, servico: Any):
        self.ficheiros = servico.files()

    def listar(self, pasta: str) -> Iterator[dict]:
        literal = pasta.replace("\\", "\\\\").replace("'", "\\'")
        pagina = None
        while True:
            resposta = self.ficheiros.list(
                q=f"'{literal}' in parents and trashed = false",
                fields=f"nextPageToken,incompleteSearch,files({CAMPOS})",
                pageToken=pagina,
                pageSize=100,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            ).execute(num_retries=3)
            if resposta.get("incompleteSearch"):
                raise OSError("A pesquisa no Google Drive ficou incompleta.")
            yield from resposta["files"]
            pagina = resposta.get("nextPageToken")
            if not pagina:
                break

    def metadados(self, identificador: str) -> dict:
        return self.ficheiros.get(
            fileId=identificador, fields=CAMPOS, supportsAllDrives=True
        ).execute(num_retries=3)

    def ler(self, meta: dict, limite: int) -> bytes:
        if meta.get("trashed") or int(meta["size"]) > limite or not meta.get("sha256Checksum"):
            raise ValueError("O ficheiro excede o limite ou não permite verificar a integridade.")
        from io import BytesIO

        from googleapiclient.http import MediaIoBaseDownload

        pedido = self.ficheiros.get_media(fileId=meta["id"], supportsAllDrives=True)
        destino = BytesIO()
        transferencia = MediaIoBaseDownload(destino, pedido, chunksize=256 * 1024)
        completo = False
        while not completo:
            _, completo = transferencia.next_chunk(num_retries=3)
            if destino.tell() > limite:
                raise ValueError("Transferência acima do limite.")
        dados = destino.getvalue()
        if (
            len(dados) != int(meta["size"])
            or hashlib.sha256(dados).hexdigest() != meta["sha256Checksum"]
        ):
            raise ValueError("A integridade do ficheiro não foi confirmada.")
        return dados
