"""ARQUIVOS GRANDES FORA DO ONEDRIVE (15/12/2026, usuario).

Audios ficam em Musicas, capas e cenas em Imagens (pasta LOCAL ~\\Pictures: a "Imagens" do Windows deste PC esta no
OneDrive) e videos prontos em Videos, sempre em <Canal>\\<Tema>. A pasta do tema continua em C:\\Modela_Trabalho e as
subpastas 01_Audio, 02_Capa, 03_Cenas e 06_Video_Final sao JUNCOES para esses lugares: o resto do app nao muda.
"""
import hashlib
import os
import shutil

import pastas

CASA = os.environ.get("MODELA_MIDIA") or os.path.expanduser("~")
LEVES = (".json", ".txt", ".md", ".srt", ".ass")
EXT_IMG = (".jpg", ".jpeg", ".png", ".webp")


def destinos(nome_canal, nome_audio, nome_tema):
    """Para onde vai cada subpasta pesada do tema."""
    fotos = os.path.join(CASA, "Pictures", nome_canal, nome_tema)
    return {"audio": os.path.join(CASA, "Music", nome_canal, nome_audio),
            "capa": os.path.join(fotos, "capa"),
            "cenas": os.path.join(fotos, "cenas"),
            "video_final": os.path.join(CASA, "Videos", nome_canal, nome_tema)}


def ligada(p):
    """A subpasta ja e uma juncao?"""
    try:
        os.readlink(p)
        return True
    except (OSError, ValueError):
        return False


def _md5(arq):
    h = hashlib.md5()
    with open(arq, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _copiar_conferido(a, b):
    os.makedirs(os.path.dirname(b), exist_ok=True)
    for _ in range(3):
        shutil.copy2(a, b)
        if os.path.getsize(a) == os.path.getsize(b) and _md5(a) == _md5(b):
            return
    raise RuntimeError(f"a cópia de {os.path.basename(a)} não conferiu; o original foi mantido")


def _mover_para(origem, destino):
    """Leva o conteudo de origem para destino: copia e confere TUDO e so entao apaga a origem.
    Arquivo diferente com o mesmo nome no destino e guardado como <nome>_anterior."""
    arqs = [os.path.join(r, f) for r, _, fs in os.walk(origem) for f in fs]
    for a in arqs:
        b = os.path.join(destino, os.path.relpath(a, origem))
        if os.path.isfile(b):
            if os.path.getsize(a) == os.path.getsize(b) and _md5(a) == _md5(b):
                continue
            base, ext = os.path.splitext(b)
            i, velho = 1, f"{base}_anterior{ext}"
            while os.path.exists(velho):
                i, velho = i + 1, f"{base}_anterior{i + 1}{ext}"
            os.rename(b, velho)
        _copiar_conferido(a, b)
    shutil.rmtree(origem)


def ligar(pasta_tema, nome_canal, nome_audio, mover=False):
    """Faz das subpastas pesadas juncoes para Musicas/Imagens/Videos. Subpasta que ja tem arquivo so e levada quando
    mover=True. Juncao que ja existe fica como esta."""
    for k, destino in destinos(nome_canal, nome_audio, os.path.basename(pasta_tema)).items():
        p = os.path.join(pasta_tema, pastas.TEMA[k])
        if ligada(p):
            os.makedirs(p, exist_ok=True)
            continue
        cheia = os.path.isdir(p) and any(fs for _, _, fs in os.walk(p))
        if cheia and not mover:
            continue
        os.makedirs(destino, exist_ok=True)
        if cheia:
            _mover_para(p, destino)
        elif os.path.isdir(p):
            shutil.rmtree(p)  # so tem pastas vazias
        os.makedirs(os.path.dirname(p), exist_ok=True)
        import _winapi
        _winapi.CreateJunction(destino, p)


def copiar_leves(pasta_tema, destino):
    """Para o OneDrive vao so os textos, registros e a capa (nada de audio, cena ou video)."""
    capa = os.path.join(pasta_tema, pastas.TEMA["capa"])
    for r, _, fs in os.walk(pasta_tema):
        for f in fs:
            a = os.path.join(r, f)
            na_capa = os.path.dirname(a) == capa and f.lower().endswith(EXT_IMG)
            if f.lower().endswith(LEVES) or na_capa:
                _copiar_conferido(a, os.path.join(destino, os.path.relpath(a, pasta_tema)))
