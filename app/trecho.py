"""Trecho do Short: audio leve, frases com tempo (refrao marcado) e dados da barra de tempo."""
import array
import difflib
import os
import re
import subprocess
import threading
import unicodedata

import canais
import enquadrar
import producao

base = enquadrar.base


def leve(pasta, arq):
    """mp3 pequeno do audio (o servico que ouve aceita ate 25 MB; WAV da geradora passa de 40 MB)."""
    d = os.path.join(producao.pastas.tema_sub(pasta, "montagem"), "_ouvir")
    os.makedirs(d, exist_ok=True)
    saida = os.path.join(d, os.path.splitext(os.path.basename(arq))[0] + f"_{os.path.getsize(arq)}.mp3")
    if not os.path.isfile(saida):
        tmp = saida[:-4] + f"_parcial{threading.get_ident()}.mp3"
        subprocess.run([base.FFMPEG, "-v", "error", "-y", "-i", arq, "-vn", "-ac", "1", "-b:a", "96k", tmp],
                       check=True, creationflags=base.SEM_JANELA)
        os.replace(tmp, saida)
    return saida


def _n(t):
    t = unicodedata.normalize("NFD", t.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", "", t).strip()


def _em_frases(palavras):
    """Junta as palavras em frases: quebra na pontuacao, na pausa e antes de frase muito longa."""
    out, atual = [], []
    for k, w in enumerate(palavras):
        atual.append(w)
        prox = palavras[k + 1] if k + 1 < len(palavras) else None
        pausa = prox["start"] - w["end"] if prox else 9
        maiuscula = bool(prox) and prox["word"].strip()[:1].isupper()
        if (w["word"].strip().endswith((".", "!", "?", ";")) or pausa > 0.7 or len(atual) >= 22
                or (len(atual) >= 14 and w["word"].strip().endswith(","))
                or (maiuscula and len(atual) >= 4 and (pausa > 0.2 or w["word"].strip().endswith(",")))):
            out.append({"i": round(atual[0]["start"], 1), "f": round(atual[-1]["end"], 1),
                        "t": " ".join(x["word"].strip() for x in atual)})
            atual = []
    return out


def marcar_refrao(frases):
    """Refrao = frase com 4 palavras seguidas que voltam em outra parte da musica (a quebra das frases varia)."""
    seqs = []
    for f in frases:
        p = _n(f["t"]).split()
        seqs.append({" ".join(p[k:k + 4]) for k in range(len(p) - 3)})
    conta = {}
    for s in seqs:
        for x in s:
            conta[x] = conta.get(x, 0) + 1
    return [{**f, "refrao": any(conta[x] > 1 for x in s)} for f, s in zip(frases, seqs)]


def frases(pasta, arq, transcrever):
    """Frases com tempo. Reaproveita o que ja foi ouvido (pela escolha ou pela montagem)."""
    cam_cache = producao._cache_transc(pasta)
    cache = canais.ler_json(cam_cache) or {}
    nome, tam = os.path.basename(arq), os.path.getsize(arq)
    chave = f"v2|{nome}|{tam}"
    if not cache.get(chave):
        m = canais.ler_json(os.path.join(producao.pastas.tema_sub(pasta, "montagem"),
                                         "transcricao_" + os.path.splitext(nome)[0] + ".json")) or {}
        if m.get("tam") == tam and m.get("palavras"):
            segs = _em_frases(m["palavras"])
        else:
            mp3 = leve(pasta, arq)
            with open(mp3, "rb") as fh:
                tr = transcrever(fh.read(), os.path.basename(mp3))
            segs = (_em_frases(tr["words"]) if tr.get("words") else
                    [{"i": round(s["start"], 1), "f": round(s["end"], 1), "t": s["text"].strip()}
                     for s in tr.get("segments") or []])
        cache = canais.ler_json(cam_cache) or {}
        cache[chave] = segs
        canais.gravar_json(cam_cache, cache)
    return marcar_refrao(cache[chave])


def partes_da_letra(letra):
    """[(nome da parte, [linhas])] a partir das marcas [Verso], [Refrão], [Fala]…"""
    out = []
    for ln in (letra or "").splitlines():
        ln = ln.strip()
        m = re.match(r"^\[(.+?)\]\s*(.*)$", ln)
        if m:
            out.append((m.group(1).strip(), []))
            ln = m.group(2)
        if ln:
            if not out:
                out.append(("Começo", []))
            out[-1][1].append(ln)
    return [(n, l) for n, l in out if l]


def casar_letra(letra, fr):
    """Marca em cada frase ouvida a parte da letra em que ela abre ou fecha. Devolve (frases, partes nao achadas)."""
    fr = [dict(f) for f in fr]
    ouvidas = [_n(f["t"]).split() for f in fr]
    pos, faltou, achadas = 0, [], []
    for nome, linhas in partes_da_letra(letra):
        alvo = _n(" ".join(linhas[:2])).split()[:8]
        melhor, onde = 0.0, None
        for k in range(pos, len(fr)):
            junto = (ouvidas[k] + (ouvidas[k + 1] if k + 1 < len(fr) else []))[:len(alvo)]
            nota = difflib.SequenceMatcher(None, alvo, junto, autojunk=False).ratio()
            if nota > melhor:
                melhor, onde = nota, k
        if onde is None or melhor < 0.55:
            faltou.append(nome)
            continue
        achadas.append((nome, onde))
        pos = onde + 1
    for j, (nome, k) in enumerate(achadas):
        ultimo = achadas[j + 1][1] - 1 if j + 1 < len(achadas) else len(fr) - 1
        n = _n(nome)
        tipo = "REFRÃO" if "refr" in n or "chorus" in n else "FALA" if "fala" in n or "spoken" in n or "orac" in n else ""
        fr[k]["abre_parte"] = tipo or nome
        for i in range(k, ultimo + 1):
            if tipo:
                fr[i]["parte"] = tipo
        if tipo == "REFRÃO":
            fr[k]["refrao"] = True
        fr[ultimo]["fecha_parte"] = tipo or nome
    return fr, faltou


def picos(arq, n=700):
    """Altura do som ao longo do audio (0 a 100), para desenhar a barra."""
    r = subprocess.run([base.FFMPEG, "-v", "error", "-i", arq, "-ac", "1", "-ar", "4000", "-f", "s16le", "-"],
                       capture_output=True, check=True, creationflags=base.SEM_JANELA)
    a = array.array("h")
    a.frombytes(r.stdout[:len(r.stdout) // 2 * 2])
    if not a:
        return [], 0
    passo = max(1, len(a) // n)
    p = [max(max(a[i:i + passo]), -min(a[i:i + passo])) for i in range(0, len(a), passo)]
    topo = max(p) or 1
    return [round(100 * x / topo) for x in p], len(a) / 4000


_FILA = threading.Lock()


def picos_guardados(pasta, arq):
    mp3 = leve(pasta, arq)
    cam = mp3[:-4] + ".picos.json"
    g = canais.ler_json(cam) or {}
    if not g.get("picos"):
        p, dur = picos(mp3)
        g = {"picos": p, "dur": dur}
        canais.gravar_json(cam, g)
    return g["picos"], g["dur"]


def preparar(pasta, arqs):
    """Em segundo plano: audio leve e desenho do som de cada musica, para a barra abrir sem espera."""
    def rodar():
        with _FILA:
            for a in arqs:
                try:
                    picos_guardados(pasta, a)
                except Exception:
                    pass
    if not _FILA.locked():
        threading.Thread(target=rodar, daemon=True).start()


def _arquivo(canal, tid, nome):
    pasta, _ = producao.pasta_tema(canal, tid)
    if nome not in producao._arqs(pasta, "audio", producao.EXT_AUDIO):
        raise ValueError("Escolha um áudio do tema.")
    return pasta, os.path.join(producao._sub(pasta, "audio"), nome)


def audio_inteiro(canal, tid, nome):
    pasta, arq = _arquivo(canal, tid, nome)
    return leve(pasta, arq)


def barra(canal, tid, nome, transcrever):
    pasta, arq = _arquivo(canal, tid, nome)
    p, dur = picos_guardados(pasta, arq)
    try:
        fr, aviso = frases(pasta, arq, transcrever), ""
    except Exception as e:  # sem internet ou sem chave: a barra funciona mesmo sem a letra
        fr, aviso = [], f"Não consegui ouvir a letra: {e}"
    return {"picos": p, "dur": round(dur, 1), "frases": fr, "aviso": aviso}


# ---------------- o robo escolhe o trecho do Short ----------------
# Criterio (usuario, 09/12/2026), para qualquer nicho e formato (cantado, falado, misto):
# 1) a 1a frase fala do tema do titulo (a dor ou a resposta a ela); 2) faz sentido sozinha; 3) prende (refrao, clamor,
# promessa, pergunta, afirmacao forte, em qualquer ponto do audio); 4) a voz entra cheia e o trecho nao e morto;
# 5) fecha uma ideia, sem cortar palavra. A IA julga o texto; o app julga o som e o corte.
LIGACAO = {"e", "mas", "porque", "pois", "que", "entao", "ou", "nem", "amem", "and", "but", "so", "because"}


def candidatos(fr, p, dur, mn, mx):
    """Um trecho para cada frase que pode abrir o Short, com o melhor fim e a saude do som (nada morto)."""
    if not fr or not p or not dur:
        return []
    media = sum(p) / len(p) or 1

    def som(a, b):
        i = int(a / dur * len(p))
        t = p[i:max(i + 1, int(b / dur * len(p)))]
        return sum(t) / len(t) / media if t else 0

    pausa = lambda k: fr[k + 1]["i"] - fr[k]["f"] if k + 1 < len(fr) else 9
    out = []
    for a, f in enumerate(fr):
        pal = _n(f["t"]).split()
        antes = f["i"] - fr[a - 1]["f"] if a else 9
        if not pal or pal[0] in LIGACAO or (a and antes < 0.5 and not f["t"][:1].isupper()):
            continue  # comeco no meio de uma ideia
        ini = max(0.0, f["i"] - min(0.25, antes / 2))
        melhor = None
        for b in range(a, len(fr)):
            fim = min(dur, fr[b]["f"] + min(0.5, max(0.0, pausa(b)) / 2))
            d = fim - ini
            if d > mx:
                break
            if d < mn:
                continue
            fala = sum(x["f"] - x["i"] for x in fr[a:b + 1]) / d
            buraco = max([fr[k + 1]["i"] - fr[k]["f"] for k in range(a, b)] or [0])
            abre, corpo = som(f["i"], f["i"] + 3), som(ini, fim)
            morto = 3 * (abre < 0.7) + 2 * (corpo < 0.8) + 2 * (fala < 0.45) + 2 * (buraco > 6)
            segue = b + 1 < len(fr) and (fr[b + 1]["t"][:1].islower() or (len(fr[b]["t"].split()) <= 2 and pausa(b) < 1.0))
            corte = 2 * min(1.0, pausa(b)) + 0.5 * fr[b]["t"].rstrip().endswith((".", "!", "?")) - 3 * segue
            nota = corte + min(abre, 1.3) + min(corpo, 1.3) - morto
            # pontos exatos da letra: entrar numa fala ou refrao e sair no fim de uma parte (de preferencia o refrao)
            nota += 1.0 * (f.get("abre_parte") in ("FALA", "REFRÃO")) + 1.0 * bool(fr[b].get("fecha_parte")) \
                + 0.8 * (fr[b].get("fecha_parte") == "REFRÃO")
            if not melhor or nota > melhor["nota"]:
                melhor = {"a": a, "inicio": round(ini, 1), "fim": round(fim, 1), "nota": round(nota, 2), "morto": morto,
                          "primeira_frase": f["t"], "ultima_frase": fr[b]["t"], "refrao": f["refrao"],
                          "abertura": " / ".join(x["t"] for x in fr[a:min(a + 3, b + 1)])}
        if melhor:
            out.append(melhor)
    return out


PEDIDO_LER = """Você é um editor de Shorts. Procure nos áudios abaixo os melhores PONTOS DE ENTRADA para um Short.
TEMA / TÍTULO DO VÍDEO: {tema}
O QUE O PÚBLICO BUSCA (pode estar vazio): {publico}

Quem passa o dedo no celular decide em 3 segundos. A PRIMEIRA frase do Short precisa:
- falar do tema do título (a dor que ele cita ou a resposta a essa dor);
- fazer sentido sozinha, sem depender do que veio antes;
- prender: refrão, clamor, promessa, pergunta, ordem direta ao ouvinte ou afirmação forte. Pode ser cantada ou falada e
  pode estar em qualquer ponto do áudio, não só no começo.
Descrição solta de cenário, saudação, introdução e frase de ligação são fracas.

Só pode escolher linhas que têm código (A1, B7...); as com "-" são só contexto.
{blocos}

Escolha até {n} códigos, os mais fortes, com notas honestas de 0 a 10. Responda SÓ em JSON:
{{"escolhas": [{{"codigo": "A1", "tema": 0, "gancho": 0, "sozinha": 0, "motivo": "frase curta"}}]}}"""

PEDIDO_FINAL = """TEMA / TÍTULO DO VÍDEO: {tema}
Abaixo, as primeiras frases de cada trecho finalista de Short:
{lista}

Escolha como um editor experiente trabalhando sozinho, e ordene do que mais faz parar de rolar a tela ao que menos faz:
1º lugar para a primeira frase que NOMEIA a dor ou o desejo específico do título (não só o assunto geral) e, de
preferência, já traz a resposta na mesma frase; depois frases fortes ligadas ao título; por último frases genéricas
que serviriam para qualquer vídeo. Responda SÓ em JSON:
{{"ordem": [número, número, número], "por_que": "1 ou 2 frases sobre o primeiro"}}"""


def do_titulo(tema, frases_por):
    """Devolve a funcao que mede quanto a abertura cita o titulo (palavra rara nos audios, como a dor, vale mais)."""
    raiz = lambda t: {x[:5] for x in _n(t).split() if len(x) > 3}
    todas = [raiz(f["t"]) for fr in frases_por.values() for f in fr]
    alvo = raiz(tema)
    peso = {x: 1 - min(1.0, 8 * sum(x in f for f in todas) / (len(todas) or 1)) for x in alvo
            if any(x in f for f in todas)}
    return lambda texto: sum(peso.get(x, 0) for x in raiz(texto))


def escolher(por_musica, frases_por, tema, publico, chat_json, aviso=""):
    """Devolve (ate 3 opcoes de musicas diferentes, explicacao). por_musica = {arquivo: candidatos}."""
    codigos, blocos = {}, []
    cita = do_titulo(tema, frases_por)
    for k, (arq, cs) in enumerate(por_musica.items()):
        letra = chr(65 + k % 26) * (1 + k // 26)
        validos = {c["a"]: c for c in cs if c["morto"] < 5}
        linhas = []
        for i, f in enumerate(frases_por.get(arq) or []):
            cod = f"{letra}{i + 1}" if i in validos else "-"
            if i in validos:
                codigos[cod] = {**validos[i], "arquivo": arq, "cita": cita(validos[i]["primeira_frase"])}
            marca = "REFRÃO" if f['refrao'] else f.get("parte", "")
            linhas.append(f"{cod} {'(' + marca + ') ' if marca else ''}{f['t']}")
        if validos:
            blocos.append(f"### Áudio {letra}\n" + "\n".join(linhas))
    if not codigos:
        return [], "Nenhum trecho com som e fala suficientes."
    lotes, atual = [], []
    for b in blocos:  # em partes, para caber no limite das IAs gratuitas
        if atual and sum(map(len, atual)) + len(b) > 9000:
            lotes.append(atual)
            atual = []
        atual.append(b)
    lotes.append(atual)
    achados, erro = {}, ""
    for lote in lotes:
        try:
            r = chat_json(PEDIDO_LER.format(tema=tema, publico=publico, blocos="\n\n".join(lote), n=5))
            for e in r.get("escolhas") or []:
                c = codigos.get(str(e.get("codigo", "")).strip().upper())
                if c:
                    nota = lambda x: min(10.0, max(0.0, float(e.get(x) or 0)))
                    pontos = 0.5 * nota("tema") + 0.35 * nota("gancho") + 0.15 * nota("sozinha") - c["morto"] + 0.3 * c["nota"] + 2 * c["cita"]
                    achados[(c["arquivo"], c["a"])] = {**c, "pontos": pontos, "tema": nota("tema"),
                                                       "motivo": str(e.get("motivo") or "")}
        except Exception as e:
            erro = str(e)[:160]
    ordenados = sorted(achados.values(), key=lambda x: -x["pontos"])
    if not ordenados:  # sem IA: so da para julgar o som e o refrao; avisa para a pessoa conferir
        ordenados = sorted(codigos.values(), key=lambda x: -(x["nota"] + 1.5 * x["refrao"]))
        return _variadas(ordenados), f"⚠ A IA não respondeu, então NÃO conferi o tema: só som e refrão. Ouça antes. ({erro})"
    final = _variadas(ordenados, 7, 1)
    # quem cita o titulo logo na 1a frase sempre disputa a final, mesmo que a primeira leitura tenha deixado passar
    for c in _variadas(sorted((c for c in codigos.values() if c["cita"] > 0.3 and not c["morto"]),
                              key=lambda x: -(x["cita"] * 3 + x["nota"] + x["refrao"])), 8, 1):
        if all((x["arquivo"], x["a"]) != (c["arquivo"], c["a"]) for x in final):
            final.append(c)
    por_que = final[0].get("motivo", "")
    try:
        lista = "\n".join(f"{k + 1}. {c['abertura']}" for k, c in enumerate(final))
        r = chat_json(PEDIDO_FINAL.format(tema=tema, lista=lista))
        ordem = []
        for n in r.get("ordem") or []:
            if 0 < int(n) <= len(final) and int(n) - 1 not in ordem:
                ordem.append(int(n) - 1)
        if ordem:
            por_que = r.get("por_que") or por_que
            final = [final[i] for i in ordem] + [c for i, c in enumerate(final) if i not in ordem]
    except Exception:
        pass
    if final[0].get("tema", 10) < 5:
        por_que = "⚠ Nenhum trecho fala claramente do título; este é o mais próximo. " + por_que
    if erro:
        por_que += " (A IA falhou em parte das músicas.)"
    return _variadas(final), por_que


def _variadas(lista, n=3, por_musica=1):
    out = []
    for c in lista:
        mesmos = [x for x in out if x["arquivo"] == c["arquivo"]]
        if len(mesmos) < por_musica and all(abs(x["inicio"] - c["inicio"]) > 20 for x in mesmos):
            out.append(c)
        if len(out) == n:
            break
    return out
