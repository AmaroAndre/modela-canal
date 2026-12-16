"""Cofre de perfis: cada conta/canal tem sua pasta e seus dados trancados.

- A chave de cada perfil e protegida pelo Windows (DPAPI) com uma "senha
  interna" propria do perfil (entropia). Um perfil nao abre o arquivo do outro.
- Os dados (pesquisas, historico, canais salvos, analises, fotos diarias dos
  canais) ficam em dados.enc, criptografados com Fernet.
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import secrets
import shutil
import threading
import time

from cryptography.fernet import Fernet

# dados de cada pessoa ficam na pasta dela no Windows (AppData), nunca na pasta do programa
BASE = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "ModelaCanal")
PERFIS = os.path.join(BASE, "perfis")
os.makedirs(PERFIS, exist_ok=True)
_trava = threading.Lock()


# ---------------- DPAPI (protecao do Windows) ----------------
class _BLOB(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(b):
    buf = ctypes.create_string_buffer(b, len(b))
    return _BLOB(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _dpapi(dados, entropia, proteger):
    ent = (b"ModelaCanal:" + entropia)
    i, _a = _blob(dados)
    e, _b = _blob(ent)
    o = _BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if proteger else ctypes.windll.crypt32.CryptUnprotectData
    if proteger:
        ok = fn(ctypes.byref(i), None, ctypes.byref(e), None, None, 0x1, ctypes.byref(o))
    else:
        ok = fn(ctypes.byref(i), None, ctypes.byref(e), None, None, 0x1, ctypes.byref(o))
    if not ok:
        raise OSError("Nao foi possivel abrir o cofre deste perfil.")
    r = ctypes.string_at(o.pbData, o.cbData)
    ctypes.windll.kernel32.LocalFree(o.pbData)
    return r


def proteger(b, entropia=b"geral"):
    return _dpapi(b, entropia, True)


def abrir(b, entropia=b"geral"):
    return _dpapi(b, entropia, False)


# ---------------- configuracao geral (chave da API) ----------------
_CFG = os.path.join(BASE, "config.bin")


def ler_config():
    if not os.path.exists(_CFG):
        return {}
    with open(_CFG, "rb") as f:
        return json.loads(abrir(f.read()).decode("utf-8"))


def gravar_config(cfg):
    with open(_CFG, "wb") as f:
        f.write(proteger(json.dumps(cfg).encode("utf-8")))


# ---------------- perfis ----------------
def _pasta(pid):
    if not re.fullmatch(r"[a-z0-9_-]{4,40}", pid or ""):
        raise ValueError("Perfil invalido")
    return os.path.join(PERFIS, pid)


def _novo_id(nome):
    base = re.sub(r"[^a-z0-9]+", "-", nome.lower()).strip("-")[:24] or "perfil"
    return f"{base}-{secrets.token_hex(3)}"


def listar_perfis():
    out = []
    for pid in sorted(os.listdir(PERFIS)):
        meta = os.path.join(PERFIS, pid, "perfil.json")
        if os.path.exists(meta):
            with open(meta, encoding="utf-8") as f:
                out.append(json.load(f))
    return out


def criar_perfil(nome):
    nome = (nome or "").strip()[:60]
    if not nome:
        raise ValueError("Informe um nome para o perfil")
    pid = _novo_id(nome)
    p = _pasta(pid)
    os.makedirs(p)
    chave = Fernet.generate_key()
    with open(os.path.join(p, "chave.bin"), "wb") as f:
        f.write(proteger(chave, pid.encode()))
    meta = {"id": pid, "nome": nome, "criado": time.strftime("%Y-%m-%d %H:%M"),
            "canal": None, "foto": None, "google_conectado": False}
    with open(os.path.join(p, "perfil.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    Perfil(pid).gravar(_vazio())
    return meta


def atualizar_meta(pid, **campos):
    arq = os.path.join(_pasta(pid), "perfil.json")
    with _trava:
        with open(arq, encoding="utf-8") as f:
            meta = json.load(f)
        meta.update(campos)
        with open(arq, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
    return meta


def apagar_perfil(pid):
    shutil.rmtree(_pasta(pid))


def _vazio():
    return {"historico": [], "salvos": {}, "vigiados": {}, "analises": {},
            "fotos_canais": {}, "rankings": []}


class Perfil:
    """Acesso aos dados de UM perfil. Nunca le outra pasta."""

    def __init__(self, pid):
        self.pid = pid
        self.pasta = _pasta(pid)
        if not os.path.isdir(self.pasta):
            raise ValueError("Perfil nao encontrado")
        with open(os.path.join(self.pasta, "chave.bin"), "rb") as f:
            self._f = Fernet(abrir(f.read(), pid.encode()))

    def ler(self):
        arq = os.path.join(self.pasta, "dados.enc")
        if not os.path.exists(arq):
            return _vazio()
        with open(arq, "rb") as f:
            d = json.loads(self._f.decrypt(f.read()).decode("utf-8"))
        for k, v in _vazio().items():
            d.setdefault(k, v)
        return d

    def gravar(self, d):
        arq = os.path.join(self.pasta, "dados.enc")
        tmp = arq + ".tmp"
        with _trava:
            with open(tmp, "wb") as f:
                f.write(self._f.encrypt(json.dumps(d, ensure_ascii=False).encode("utf-8")))
            os.replace(tmp, arq)

    def guardar_segredo(self, nome, valor: bytes):
        with open(os.path.join(self.pasta, nome + ".bin"), "wb") as f:
            f.write(self._f.encrypt(valor))

    def ler_segredo(self, nome):
        arq = os.path.join(self.pasta, nome + ".bin")
        if not os.path.exists(arq):
            return None
        with open(arq, "rb") as f:
            return self._f.decrypt(f.read())
