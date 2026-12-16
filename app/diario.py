r"""DIARIO DO APP (10/12/2026): o que o app fez, quando comecou, quando terminou e por que parou.

Um arquivo so, em portugues: Canais\diario_do_app.txt. Linhas com mais de 7 dias saem sozinhas.
O botao "Limpar historico" esvazia na hora. Escrever no diario nunca pode derrubar a producao.
"""
import datetime
import os
import threading
import traceback

import canais

DIAS = 7
_trava = threading.Lock()
_limpo_em = {"dia": None}


def _arq():
    return os.path.join(canais.BASE, "diario_do_app.txt")


def _novas(linhas, agora):
    """Tira o que tem mais de 7 dias (linha sem data acompanha a anterior)."""
    limite, guardar, out = agora - datetime.timedelta(days=DIAS), False, []
    for ln in linhas:
        try:
            guardar = datetime.datetime.strptime(ln[:19], "%d/%m/%Y %H:%M:%S") >= limite
        except ValueError:
            pass
        if guardar:
            out.append(ln)
    return out


def limpar_antigos(agora=None):
    agora = agora or datetime.datetime.now()
    with _trava:
        try:
            with open(_arq(), encoding="utf-8") as f:
                linhas = f.readlines()
            tmp = _arq() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.writelines(_novas(linhas, agora))
            os.replace(tmp, _arq())
        except OSError:
            pass


def anotar(texto, tema="", agora=None):
    agora = agora or datetime.datetime.now()
    try:
        if _limpo_em["dia"] != agora.date():  # uma vez por dia basta
            _limpo_em["dia"] = agora.date()
            limpar_antigos(agora)
        linha = agora.strftime("%d/%m/%Y %H:%M:%S") + " | " + (f"{tema} | " if tema else "") + " ".join(str(texto).split())
        with _trava:
            os.makedirs(os.path.dirname(_arq()), exist_ok=True)
            with open(_arq(), "a", encoding="utf-8") as f:
                f.write(linha + "\n")
    except Exception:
        pass


def erro(texto, e, tema=""):
    """Erro com o ponto do programa onde aconteceu (o detalhe tecnico fica no idioma do sistema)."""
    onde = ""
    try:
        p = traceback.extract_tb(e.__traceback__)
        onde = " > ".join(f"{os.path.basename(x.filename)}:{x.lineno} {x.name}" for x in p[-4:])
    except Exception:
        pass
    anotar(f"ERRO: {texto}: {e}" + (f" [detalhe técnico: {type(e).__name__} em {onde}]" if onde else ""), tema)


def ler(n=300):
    try:
        with open(_arq(), encoding="utf-8") as f:
            return [x.rstrip("\n") for x in f.readlines()[-n:]]
    except OSError:
        return []


def limpar():
    with _trava:
        try:
            open(_arq(), "w", encoding="utf-8").close()
        except OSError:
            pass
    anotar("Histórico limpo por você.")
