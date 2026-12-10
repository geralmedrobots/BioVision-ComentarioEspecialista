"""Ligação automática ao Drive após o arranque da sessão clínica."""

import os
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread


def credenciais_do_projeto(pasta):
    configurado = os.environ.get("BIOVISION_GOOGLE_CREDENTIALS")
    if configurado:
        return Path(configurado)
    candidatos = list(pasta.glob("client_secret_*.json"))
    return candidatos[0] if len(candidatos) == 1 else None


def ligar_no_arranque(janela, utilizador, pasta):
    caminho = credenciais_do_projeto(pasta)
    if caminho is None:
        return
    titulo = janela.title()
    resultado = SimpleQueue()

    def ligar():
        try:
            from services.google_auth_service import GoogleAuthService

            with GoogleAuthService(caminho, utilizador).ligar(interativo=True) as drive:
                conta = drive.about().get(fields="user(permissionId)").execute()
                ligado = bool(conta["user"]["permissionId"])
        except Exception:
            ligado = False
        resultado.put(ligado)

    def verificar():
        try:
            ligado = resultado.get_nowait()
        except Empty:
            janela.after(250, verificar)
            return
        estado = "Ligado" if ligado else "Desligado"
        janela.title(f"{titulo} · Google Drive — {estado}")

    janela.title(f"{titulo} · A ligar ao Google Drive")
    Thread(target=ligar, name="BioVision-Drive", daemon=True).start()
    janela.after(250, verificar)
