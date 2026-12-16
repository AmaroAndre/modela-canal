"""Relatorio de erros de cada video montado (foto + momento + trecho) e o que o app aprende com eles.
10/12/2026, pedido do usuario."""
import os
import re
import subprocess

import base
import pastas

MAX_LICOES = 30


def _arq(pasta):
    return os.path.join(pastas.tema_sub(pasta, "montagem"), "erros.json")


def pasta_fotos(pasta):
    return os.path.join(pastas.tema_sub(pasta, "montagem"), "erros")


def arq_licoes(pasta):
    """Licoes do canal: <canal>/00_Ficha_do_Canal/licoes.json (o tema fica em <canal>/03_Temas/<tema>)."""
    return os.path.join(os.path.dirname(os.path.dirname(pasta.rstrip("\\/"))), "00_Ficha_do_Canal", "licoes.json")


def licoes_do_arquivo(arq):
    return base.ler_json(arq, {}).get("imagem") or []


def gravar_licoes(arq, lista):
    lst = [x.strip()[:160] for x in lista if x.strip()][-MAX_LICOES:]
    os.makedirs(os.path.dirname(arq), exist_ok=True)
    base.gravar_json(arq, {"imagem": lst})
    return lst


def mmss(s):
    return f"{int(s) // 60}:{int(s) % 60:02d}"


def _foto(video, t, saida):
    os.makedirs(os.path.dirname(saida), exist_ok=True)
    subprocess.run([base.FFMPEG, "-y", "-v", "error", "-ss", f"{max(0, t):.2f}", "-i", video, "-frames:v", "1",
                    "-vf", "scale=480:-2", saida], capture_output=True, creationflags=base.SEM_JANELA)
    return os.path.basename(saida) if os.path.isfile(saida) else None


def corte_do_short(palavras, ini, fim):
    """O trecho comeca ou termina no meio de uma frase? Devolve [(segundo_no_video, texto)]."""
    out = []
    dentro = [w for w in palavras if ini <= w["start"] < fim]
    depois = [w for w in palavras if w["start"] >= fim - 0.05]
    if dentro and depois and depois[0]["start"] - dentro[-1]["end"] < 0.7 and not dentro[-1]["word"].strip().endswith((".", "!", "?")):
        trecho = " ".join(w["word"].strip() for w in dentro[-5:])
        resto = " ".join(w["word"].strip() for w in depois[:4])
        out.append((fim - ini - 0.5, f"O Short termina no meio da frase: \"{trecho}\" (continua: \"{resto}\")"))
    antes = [w for w in palavras if w["start"] < ini]
    if antes and antes[-1]["end"] > ini + 0.15:
        out.append((0.3, f"O Short começa no meio de uma palavra: \"{antes[-1]['word'].strip()}\""))
    return out


def registrar(pasta, p, video, problemas, notas, tempos):
    """Monta os itens do video, tira as fotos, grava e aprende. Devolve os itens."""
    import conferencia
    nome = os.path.basename(video)
    raiz = os.path.splitext(nome)[0]
    musicas, inicio, t0 = p.get("musica") or [], {}, 0.0
    for m in musicas:
        inicio.setdefault(os.path.basename(m["arq"]), t0 - float(m.get("corte") or 0))
        t0 += float(m.get("dur") or 0)
    itens, licoes, bloquear = [], [], []

    def item(tipo, texto, t=None):
        i = {"tipo": tipo, "texto": texto, "momento": mmss(t) if t is not None else "", "foto": None}
        if t is not None:
            i["foto"] = _foto(video, t, os.path.join(pasta_fotos(pasta), f"{raiz}_{len(itens) + 1}.jpg"))
        itens.append(i)

    for x in problemas:
        m = re.match(r"\s*cena (\d+)\s*:\s*(.*)", x, re.I)
        if m and 0 < int(m.group(1)) <= len(tempos):
            item("imagem", f"Cena {m.group(1)}: {m.group(2)}", tempos[int(m.group(1)) - 1])
            licoes.append(m.group(2))
        else:
            item("geral", x)
    for n in notas:
        m = re.match(r"(.*?): fora da letra em (\d+) s, NÃO vai para a tela: \"(.*)\"$", n)
        if not m or len(m.group(3).split()) < 3:  # palavrinha solta nao vira item
            continue
        t = inicio.get(m.group(1))
        item("corrigido", f"O transcritor escreveu \"{m.group(3)}\" (não está na letra de {m.group(1)}). Não foi para a tela.",
             t + int(m.group(2)) if t is not None else None)
        if len(m.group(3).split()) <= 8 and len(m.group(3)) < 90:
            bloquear.append(m.group(3))
    if p.get("formato") == "9:16" and musicas and musicas[0].get("corte") is not None:
        m = musicas[0]
        cache = os.path.join(pastas.tema_sub(pasta, "montagem"),
                             "transcricao_" + os.path.splitext(os.path.basename(m["arq"]))[0] + ".json")
        palavras = base.ler_json(cache, {}).get("palavras") or []
        for t, texto in corte_do_short(palavras, float(m["corte"]), float(m["corte"]) + float(m.get("dur") or 0)):
            item("corte", texto, t)

    d = base.ler_json(_arq(pasta), {})
    d[nome] = itens
    base.gravar_json(_arq(pasta), d)
    if licoes:
        atual = licoes_do_arquivo(arq_licoes(pasta))
        gravar_licoes(arq_licoes(pasta), atual + [x for x in dict.fromkeys(licoes) if x not in atual])
    if bloquear:
        atual = conferencia.bloqueio()
        novas = [x.strip(" .,!?") for x in dict.fromkeys(bloquear)]
        if any(x not in atual for x in novas):
            conferencia.gravar_bloqueio(atual + [x for x in novas if x not in atual])
    return itens


def ler(pasta):
    return [{"video": k, **i} for k, v in base.ler_json(_arq(pasta), {}).items() for i in v]
