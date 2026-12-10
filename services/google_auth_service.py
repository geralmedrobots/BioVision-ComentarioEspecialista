"""Autorização de armazenamento Google por utilizador clínico e cliente OAuth."""

import hashlib
import json
from pathlib import Path

import keyring
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

AMBITO = "https://www.googleapis.com/auth/drive.file"


class GoogleAuthService:
    def __init__(self, caminho: Path, utilizador: str):
        config = json.loads(caminho.read_text(encoding="utf-8-sig"))["installed"]
        if (
            config["project_id"] != "biovision-cloud"
            or config["auth_uri"] != "https://accounts.google.com/o/oauth2/auth"
            or config["token_uri"] != "https://oauth2.googleapis.com/token"
            or not utilizador.strip()
        ):
            raise ValueError("Configuração de autorização inválida.")
        self.config = config
        self.chave = hashlib.sha256(
            json.dumps([config["client_id"], utilizador]).encode()
        ).hexdigest()

    def ligar(self, interativo=False):
        cofre = keyring.get_keyring()
        if type(cofre).__module__ not in {
            "keyring.backends.Windows",
            "keyring.backends.macOS",
            "keyring.backends.SecretService",
        }:
            raise RuntimeError("Selecione um cofre de credenciais do sistema operativo.")
        token = cofre.get_password("BioVision Drive", self.chave)
        credenciais = None
        if token:
            credenciais = Credentials(
                None,
                refresh_token=token,
                token_uri=self.config["token_uri"],
                client_id=self.config["client_id"],
                client_secret=self.config["client_secret"],
                scopes=[AMBITO],
            )
            try:
                credenciais.refresh(Request())
            except RefreshError as erro:
                if not any(
                    isinstance(arg, dict) and arg.get("error") == "invalid_grant"
                    for arg in erro.args
                ):
                    raise
                cofre.delete_password("BioVision Drive", self.chave)
                credenciais = None
        if credenciais is None:
            if not interativo:
                raise PermissionError("É necessário voltar a autorizar o Google Drive.")
            fluxo = InstalledAppFlow.from_client_config(
                {"installed": self.config}, [AMBITO], autogenerate_code_verifier=True
            )
            credenciais = fluxo.run_local_server(
                host="127.0.0.1",
                port=0,
                timeout_seconds=180,
                authorization_prompt_message=None,
                prompt="consent select_account",
                success_message="Pode regressar ao BioVision.",
            )
        if not credenciais.refresh_token:
            raise PermissionError("A Google não concedeu autorização persistente.")
        cofre.set_password("BioVision Drive", self.chave, credenciais.refresh_token)
        return build("drive", "v3", credentials=credenciais, cache_discovery=False)

    def desligar(self):
        if keyring.get_password("BioVision Drive", self.chave):
            keyring.delete_password("BioVision Drive", self.chave)
