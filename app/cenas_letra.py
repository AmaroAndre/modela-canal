"""Cenas pela LETRA (usuario, 09/12/2026): um grupo de cenas por musica, quantidade calculada pelo tempo do video para
nenhuma ficar parada demais, ou UMA cena so se o usuario marcar. As opcoes aparecem na etapa Cenas e valem por serie."""
import json
import math
import os
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor

import canais
import capas
import pastas

PADRAO = {"segundos": 15, "unica": False, "estilo": "", "nunca": "", "fonte": ""}  # fonte vazia = a do canal


def _arq(canal):
    return os.path.join(canais.pasta_do_canal(canal), "01_Identidade_Visual", "cenas_opcoes.json")


def _chave(canal, t):
    s = capas.serie_do_tema(capas.ler(canal), t)
    return s["id"] if s else "geral"


def _aprendido(canal):
    """Erros de imagem ja encontrados nos videos deste canal: nao repetir."""
    import erros
    p = canais.pasta_do_canal(canal)
    lst = erros.licoes_do_arquivo(os.path.join(p, "00_Ficha_do_Canal", "licoes.json")) if p else []
    return "não repetir estes erros já cometidos: " + " | ".join(lst) + "; " if lst else ""


def opcoes(canal, t):
    op = {**PADRAO, **(canais.ler_json(_arq(canal)) or {}).get(_chave(canal, t), {})}
    fonte = op["fonte"]
    if not fonte:
        try:
            import cenas_robo
            fonte = cenas_robo.fonte_do_canal(canal)
        except Exception:
            fonte = ""
    # cenas diferentes em branco: 24 em video, 48 nas outras (usuario, 09/12/2026); a montagem repete a sequencia
    op["automatico"] = 24 if fonte == "pexels_video" else 48
    return op


def salvar(canal, t, op):
    d = canais.ler_json(_arq(canal)) or {}
    try:
        seg = int(float(op.get("segundos") or PADRAO["segundos"]))
    except (TypeError, ValueError):
        raise ValueError("Escreva os segundos com número.")
    if seg < 3:
        raise ValueError("Use pelo menos 3 segundos por cena.")
    try:
        dif = max(0, int(float(op.get("diferentes") or 0)))
    except (TypeError, ValueError):
        raise ValueError("Escreva as cenas diferentes com número.")
    d[_chave(canal, t)] = {"diferentes": dif, "segundos": seg, "unica": bool(op.get("unica")), "estilo": str(op.get("estilo") or "").strip(),
                           "nunca": str(op.get("nunca") or "").strip(), "fonte": str(op.get("fonte") or "")}
    os.makedirs(os.path.dirname(_arq(canal)), exist_ok=True)
    canais.gravar_json(_arq(canal), d)


def _faixas(pasta):
    a = canais.ler_json(os.path.join(pasta, pastas.TEMA["audio"], "audio.json")) or {}
    return [f for f in a.get("faixas") or [] if f.get("letra")]


def duracao(pasta, rec):
    """Segundos do video: os audios gravados; sem eles, o tempo calculado das letras; sem letras, o da receita."""
    d = os.path.join(pasta, pastas.TEMA["audio"])
    arqs = [os.path.join(d, f) for f in (os.listdir(d) if os.path.isdir(d) else []) if f.lower().endswith((".mp3", ".wav", ".m4a"))]
    if arqs:
        try:
            import motor
            from concurrent.futures import ThreadPoolExecutor   # em paralelo: 24 arquivos medidos um a um levavam 6 s
            with ThreadPoolExecutor(max_workers=8) as ex:
                return sum(ex.map(lambda a: motor.medir(a)["dur"], arqs))
        except Exception:
            pass
    s = sum(float(f.get("estimado_s") or f.get("alvo_s") or 0) for f in _faixas(pasta))
    return s or float(rec.get("duracao_media_min") or 5) * 60


def quantidade(seg_total, op):
    if op["unica"]:
        return 1
    return max(1, min(math.ceil(seg_total / op["segundos"]), op.get("diferentes") or op.get("automatico") or 48))


def _norm(x):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFD", str(x or "")).encode("ascii", "ignore").decode().lower()).split())


def _blocos(faixas, n, titulo):
    """Reparte as n cenas entre as musicas, pelo tempo de cada uma. Menos cenas que musicas: um bloco so."""
    if not faixas or n < len(faixas):
        return [{"titulo": titulo, "letra": "\n\n".join(f["letra"] for f in faixas)[:5000], "n": n}]
    pesos = [float(f.get("estimado_s") or f.get("alvo_s") or 1) for f in faixas]
    q = [max(1, int(n * p / sum(pesos))) for p in pesos]
    i = 0
    while sum(q) < n:
        q[i % len(q)] += 1
        i += 1
    while sum(q) > n:
        q[q.index(max(q))] -= 1
    # blocos de no maximo 16 cenas (a resposta da IA gratis nao corta no meio)
    out = []
    for f, k in zip(faixas, q):
        while k:
            out.append({"titulo": f.get("titulo") or titulo, "letra": f["letra"], "n": min(16, k)})
            k -= min(16, k)
    return out


ESPERA_LIMITE_S = 35


def gerar(canal, pasta, t, rec, chat_json, avisar=lambda p, m: None):
    op = opcoes(canal, t)
    n = quantidade(duracao(pasta, rec), op)
    blocos = _blocos(_faixas(pasta), n, t["titulo"])
    estilo = op["estilo"] or " ".join(str(rec.get(k) or "") for k in ("video_cenas", "video_estilo", "video_variar"))

    def um(i):
        b = blocos[i]
        pedido = (
            f"TEMA DO VÍDEO: {t['titulo']}\n{('CENÁRIO DESTE TEMA (obrigatório em todas as cenas): ' + t['cenario_tema'] + chr(10)) if t.get('cenario_tema') else ''}"
            f"MÚSICA: {b['titulo']}\nLETRA:\n{b['letra']}\n\nESTILO DAS CENAS: {estilo}\n"
            f"PROIBIDO (vale mais que tudo): {op['nunca'] or 'nada além do básico'}; {_aprendido(canal)}nunca texto, letras ou marca d'água.\n\n"
            f"Crie exatamente {b['n']} cena(s) 16:9 para esta parte (bloco {i + 1} de {len(blocos)} do vídeo; varie lugares e "
            "enquadramentos em relação aos outros blocos). Cada cena ilustra um verso REAL da letra, na ordem em que é cantado. "
            "O \"prompt\" é em inglês, com 45 a 70 palavras: assunto principal, primeiro plano, fundo, hora e luz, cores, "
            "lente/enquadramento. Alterne plano aberto e fechado. Responda SÓ em JSON: {\"cenas\": [{\"trecho\": \"verso "
            "copiado da letra\", \"prompt\": \"...\", \"busca\": \"2 a 4 palavras em inglês para banco de imagens\", "
            "\"movimento\": \"zoom lento para dentro ou para fora\"}]}")
        erro = None
        for vez in range(5):
            try:
                r = chat_json(pedido)
                c = [x for x in r.get("cenas") or [] if x.get("prompt")]
                if c:
                    return c[:b["n"]]
            except Exception as e:
                erro = e
                cheio = re.search(r"limite de uso|429|sobrecarregado", str(e), re.I)  # limite por minuto: passa sozinho
                if vez >= 1 and not cheio:
                    break
                if cheio and vez < 4:
                    time.sleep(ESPERA_LIMITE_S)
                continue
            if vez >= 1:
                break
        raise ValueError(f"A IA não escreveu as cenas de \"{b['titulo']}\". {erro or ''} Clique em Gerar de novo.")

    avisar(5, f"Escrevendo {n} cena(s) pela letra…")
    with ThreadPoolExecutor(max_workers=3) as ex:
        partes = list(ex.map(um, range(len(blocos))))
    cenas = []
    for b, parte in zip(blocos, partes):
        letra = f" {_norm(b['letra'])} "
        for c in parte:
            verso = _norm(c.get("trecho"))
            prompt = str(c["prompt"]).strip().rstrip(".") + ". 16:9. No text, no letters, no watermark."
            if op["nunca"]:
                prompt += " Never include: " + op["nunca"]
            cenas.append({"n": len(cenas) + 1, "fase": "desenvolvimento", "musica": b["titulo"], "prompt": prompt,
                          "busca": str(c.get("busca") or ""), "movimento": str(c.get("movimento") or "zoom lento"),
                          # so mostra o verso se ele existir mesmo na letra (nada inventado)
                          "trecho": f"{b['titulo']}: {c['trecho']}" if verso and f" {verso} " in letra else b["titulo"]})
    cenas[0]["fase"] = "abertura"
    if len(cenas) > 1:
        cenas[-1]["fase"] = "encerramento"
    aviso = f"A IA entregou {len(cenas)} de {n}; as cenas se repetem para completar o tempo." if len(cenas) < n else ""
    return {"cenas": cenas, "pedidas": n, "opcoes_usadas": op, "aviso": aviso,
            "legenda": "cena única no vídeo inteiro" if op["unica"] else f"troca a cada {op['segundos']} s"}
