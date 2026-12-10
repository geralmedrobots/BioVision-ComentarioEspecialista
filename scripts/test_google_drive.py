"""Ensaio interativo numa pasta nova, exclusivamente com dados sintéticos."""

import argparse
import hashlib
import io
import json
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload
from PIL import Image


def verificar(condicao, descricao):
    if not condicao:
        raise ValueError(descricao)
    print(f"[PASS] {descricao}")


def executar(caminho):
    fluxo = InstalledAppFlow.from_client_secrets_file(
        caminho, ["https://www.googleapis.com/auth/drive.file"], autogenerate_code_verifier=True
    )
    credenciais = fluxo.run_local_server(
        host="127.0.0.1",
        port=0,
        timeout_seconds=180,
        authorization_prompt_message=None,
        success_message="Autorização recebida. Pode regressar ao BioVision.",
    )
    verificar(credenciais.valid, "Autenticação Google OAuth")
    with build("drive", "v3", credentials=credenciais, cache_discovery=False) as drive:
        verificar(
            drive.about().get(fields="user(permissionId)").execute()["user"]["permissionId"],
            "Ligação ao Google Drive",
        )
        ficheiros = drive.files()
        pasta = ficheiros.create(
            body={"name": "BioVision_API_Test", "mimeType": "application/vnd.google-apps.folder"},
            fields="id",
        ).execute()["id"]
        verificar(pasta, "Criação da pasta de teste")

        def upload(conteudo, tipo):
            return MediaIoBaseUpload(io.BytesIO(conteudo), mimetype=tipo, resumable=True)

        def criar(nome, conteudo, tipo):
            return ficheiros.create(
                body={"name": nome, "parents": [pasta]},
                media_body=upload(conteudo, tipo),
                fields="id",
            ).execute()["id"]

        registo = criar("sintetico.json", b'{"rev":1}', "application/json")
        verificar(registo, "Criação do JSON")
        verificar(
            json.loads(ficheiros.get_media(fileId=registo).execute()) == {"rev": 1},
            "Leitura do JSON",
        )
        ficheiros.update(
            fileId=registo, media_body=upload(b'{"rev":2}', "application/json")
        ).execute()
        verificar(
            json.loads(ficheiros.get_media(fileId=registo).execute()) == {"rev": 2},
            "Atualização e releitura do JSON",
        )
        imagem = io.BytesIO()
        Image.new("RGB", (16, 16), "blue").save(imagem, "PNG")
        original = imagem.getvalue()
        foto = criar("sintetico.png", original, "image/png")
        verificar(foto, "Envio do PNG")
        copia = ficheiros.get_media(fileId=foto).execute()
        verificar(copia, "Transferência do PNG")
        meta = ficheiros.get(
            fileId=foto, fields="id,parents,size,mimeType,sha256Checksum"
        ).execute()
        digest = hashlib.sha256(original).hexdigest()
        verificar(
            meta["id"] == foto
            and meta["parents"] == [pasta]
            and meta["mimeType"] == "image/png"
            and int(meta["size"]) == len(original)
            and digest == meta["sha256Checksum"] == hashlib.sha256(copia).hexdigest(),
            "Integridade SHA-256 e metadados",
        )
    print("Ensaio da integração Google Drive concluído.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--credenciais", type=Path, required=True)
    try:
        executar(parser.parse_args().credenciais)
    except Exception as erro:
        raise SystemExit(f"Ensaio interrompido ({type(erro).__name__}).") from None
