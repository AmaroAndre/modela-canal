"""REGRA V113 (08/12/2026, usuario): o mesmo video NUNCA leva duas vezes a mesma musica (mesmo nome ou mesma letra).
Mesmo nome = titulo igual sem "(1)", "_2" etc. Mesma letra = o que foi ouvido (transcricao guardada) quase igual.
Conferir uma montagem a mao: python repetidos.py <pasta_das_transcricoes> <audio1> <audio2> ...  (sai 1 se repetir)."""
import json
import os
import re
import sys
import unicodedata

LIMITE = 0.5  # trechos de 4 palavras em comum: mesma letra da ~90%; letras diferentes do mesmo tema, menos de 12%


def _sem_acento(t):
    return unicodedata.normalize("NFD", t).encode("ascii", "ignore").decode().lower()


def titulo_chave(arq):
    t = _sem_acento(os.path.splitext(os.path.basename(arq))[0])
    t = re.sub(r"(\s*\(\d+\)|[_ -]\d{1,2})+$", "", t)
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def ordem_versao(arq):
    """V115: a VERSAO 1 (nome sem "(1)", "_2" etc.) vem antes da 2 da mesma musica; assim e ela que entra no video."""
    base = os.path.splitext(os.path.basename(arq))[0]
    m = re.search(r"(\s*\(\d+\)|[_ -]\d{1,2})+$", base)
    return (titulo_chave(arq), 1 if m else 0, base.lower())


def _trechos(arq, pasta_cache):
    c = os.path.join(pasta_cache or "", "transcricao_" + os.path.splitext(os.path.basename(arq))[0] + ".json")
    try:
        with open(c, encoding="utf-8-sig") as f:
            d = json.load(f)
        if d.get("tam") and d["tam"] != os.path.getsize(arq):
            return set()
        p = re.findall(r"[a-z0-9]+", _sem_acento(" ".join(w["word"] for w in d["palavras"])))
    except (OSError, ValueError, KeyError):
        return set()
    return set(zip(p, p[1:], p[2:], p[3:]))


def separar(arqs, pasta_cache=None):
    """(sem repeticao, na mesma ordem; [(arquivo deixado de fora, igual a qual, motivo)])."""
    ficam, fora, vistos = [], [], []
    for a in arqs:
        nome, tr = titulo_chave(a), _trechos(a, pasta_cache)
        igual = None
        for b, n2, tr2 in vistos:
            if nome == n2:
                igual = (a, b, "mesmo nome")
            elif tr and tr2 and len(tr & tr2) / min(len(tr), len(tr2)) >= LIMITE:
                igual = (a, b, "mesma letra")
            if igual:
                break
        if igual:
            fora.append(igual)
        else:
            ficam.append(a)
            vistos.append((a, nome, tr))
    return ficam, fora


def texto(fora):
    return "; ".join(f"{os.path.basename(a)} = {os.path.basename(b)} ({m})" for a, b, m in fora)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    cache, lista = sys.argv[1], sys.argv[2:]
    sem = [os.path.basename(a) for a in lista if not _trechos(a, cache)]
    _, fora = separar(lista, cache)
    print("REPETIDOS: " + texto(fora) if fora else "Sem repeticao.")
    if sem:
        print("Letra NAO conferida (sem transcricao): " + ", ".join(sem))
    sys.exit(1 if fora or sem else 0)
