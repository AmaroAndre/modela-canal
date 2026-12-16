r"""Base do motor de video (veio do Automatc Editor, 06/12/2026) dentro do Modela Canal: pastas, leitura/gravacao de JSON e onde estao o ffmpeg e o ffprobe.

Dados do app (configuracao): %LOCALAPPDATA%\AutomatcEditor
Trabalho do usuario (projetos, lotes, videos): Documentos\AutomatcEditor\<Canal>\
Canais: os mesmos do Modela Canal (Documentos\Canais\<Canal>\00_Ficha_do_Canal\canal.json) + "Geral".
O app e UNIVERSAL: nenhum padrao de canal do DIRETOR IA vem embutido.
"""
import ctypes
import json
import os
import time
import re
import shutil
import sys
import threading
import unicodedata

CONGELADO = getattr(sys, "frozen", False)
DADOS = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "ModelaCanal")
os.makedirs(DADOS, exist_ok=True)


def _documentos():
    try:
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Documents")


DOCS = os.environ.get("AUTOMATC_EDITOR_DOCS") or _documentos()
TRABALHO = os.path.join(DOCS, "AutomatcEditor")
CANAIS_MODELA = os.environ.get("MODELA_CANAIS") or os.path.join(DOCS, "Canais")

EXT_IMG = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
EXT_VID = (".mp4", ".mov", ".mkv", ".webm", ".m4v")
EXT_AUD = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")
EXT_MIDIA = EXT_IMG + EXT_VID + EXT_AUD

_trava = threading.Lock()


def tipo(arq):
    e = os.path.splitext(arq)[1].lower()
    return "imagem" if e in EXT_IMG else "video" if e in EXT_VID else "audio" if e in EXT_AUD else None


def ler_json(arq, padrao=None):
    try:
        with open(arq, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {} if padrao is None else padrao


def gravar_json(arq, d):
    os.makedirs(os.path.dirname(arq), exist_ok=True)
    tmp = arq + ".tmp"
    with _trava:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        # 09/12/2026: o OneDrive/antivirus segura o arquivo por instantes (WinError 5): tenta de novo e, por fim, copia por cima
        for i in range(12):
            try:
                os.replace(tmp, arq)
                break
            except PermissionError:
                if i == 11:
                    shutil.copyfile(tmp, arq)
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
                else:
                    time.sleep(0.4)
    return d


def nome_pasta(s):
    """Sem acento e sem espaco (regra do usuario)."""
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", s).strip("_")
    return re.sub(r"_+", "_", s)[:60] or "Sem_nome"


def _achar(nome):
    """ffmpeg/ffprobe: primeiro o que vem dentro do app (pasta ffmpeg ao lado do programa), depois o do PC."""
    aqui = os.path.dirname(sys.executable if CONGELADO else os.path.dirname(os.path.abspath(__file__)))
    for p in (os.path.join(aqui, "ffmpeg", nome + ".exe"), os.path.join(getattr(sys, "_MEIPASS", aqui), "ffmpeg", nome + ".exe")):
        if os.path.exists(p):
            return p
    return shutil.which(nome) or nome


FFMPEG = _achar("ffmpeg")
FFPROBE = _achar("ffprobe")
FONTE = next((f for f in (r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arial.ttf")
              if os.path.exists(f)), None)
SEM_JANELA = 0x08000000 if os.name == "nt" else 0
