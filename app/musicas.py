r"""MUSICAS DO VIDEO (06/12/2026, decisoes do usuario na sessao "um editor so").

Quem decide as musicas e o Modela (config do canal, video.musicas.modo):
  - "tema":      so as musicas do proprio tema (01_Audio) — o robo cria todas.
  - "completar": as do tema primeiro; o que faltar para o tamanho do video vem da BIBLIOTECA do canal
                 (05_Audios + musicas de temas ja montados).
Escolha inteligente (usuario): primeiro as NUNCA usadas; musica de video anterior so volta quando esgotar, e ai a usada
ha mais tempo / menos vezes; ordem embaralhada. No MESMO video nunca ha repeticao (repetidos.py, V113). Cada musica tem registro de uso (05_Audios\catalogo.json).
Tamanho: alvo = o que o usuario escreveu ou a duracao da modelagem (receita); cada video varia ate ±X% do alvo e
fica pelo menos Y min longe da duracao dos ultimos videos do canal (nunca dois com o mesmo tempo). O limite NUNCA
corta musica: a que passaria do limite nao entra.
A escolha fica guardada no tema (05_Montagem\musicas_escolhidas.json): a previa e o video saem iguais.
O uso so e registrado quando o video fica pronto (registrar_uso).
"""
import os
import random
import time

import canais
import motor
import producao
import repetidos

EXT_AUD = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")
TRANS = 2  # segundos de fusao entre duas musicas (o mesmo da montagem)
PADRAO = {"modo": "tema", "alvo_min": 0, "variar_pct": 15, "dif_min": 1}


def config(canal):
    return {**PADRAO, **((canais.config_canal(canal).get("video") or {}).get("musicas") or {})}


def _pasta_canal(canal):
    p = canais.pasta_do_canal(canal)
    if not p:
        raise ValueError("Canal sem pasta de trabalho.")
    return p


def _arq_catalogo(canal):
    return os.path.join(producao.pastas.sub(_pasta_canal(canal), "audios"), "catalogo.json")


def ler_catalogo(canal):
    d = canais.ler_json(_arq_catalogo(canal), {})
    d.setdefault("musicas", {})
    d.setdefault("videos", [])
    return d


def _rel(canal, arq):
    p = _pasta_canal(canal)
    try:
        r = os.path.relpath(arq, p)
        return r if not r.startswith("..") else arq
    except ValueError:
        return arq


def _abs(canal, rel):
    return rel if os.path.isabs(rel) else os.path.join(_pasta_canal(canal), rel)


def _dur(cat, canal, arq):
    """Duracao guardada no catalogo (mede so quando o arquivo e novo ou mudou)."""
    k = _rel(canal, arq)
    m = cat["musicas"].setdefault(k, {"usos": 0, "ultimo": "", "temas": []})
    st = os.stat(arq)
    marca = f"{st.st_size}-{int(st.st_mtime)}"
    if m.get("marca") != marca or not m.get("dur"):
        m["dur"], m["marca"] = motor.medir(arq)["dur"], marca
    return m["dur"]


def _varrer(pasta):
    out = []
    if pasta and os.path.isdir(pasta):
        for raiz, _, arqs in os.walk(pasta):
            out += [os.path.join(raiz, a) for a in arqs if a.lower().endswith(EXT_AUD) and not a.startswith(".")]
    return out


def pasta_extra(canal):
    """2a pasta de aproveitamento escolhida pelo usuario (06/12/2026), ou None."""
    p = (config(canal).get("pasta_extra") or "").strip()
    return p if p and os.path.isdir(p) else None


def biblioteca(canal):
    """Todas as musicas que o canal pode reaproveitar: 05_Audios (com subpastas) + a 2a pasta + as do catalogo."""
    achadas = _varrer(producao.pastas.sub(_pasta_canal(canal), "audios")) + _varrer(pasta_extra(canal))
    vistos = {os.path.normcase(os.path.abspath(a)) for a in achadas}
    for k in ler_catalogo(canal)["musicas"]:
        a = _abs(canal, k)
        if os.path.isfile(a) and os.path.normcase(os.path.abspath(a)) not in vistos:
            achadas.append(a)
            vistos.add(os.path.normcase(os.path.abspath(a)))
    return sorted(achadas)


def _total(durs):
    return sum(durs) - sum(min(TRANS, d / 2) for d in durs[1:]) if durs else 0.0


def alvo_do_video(canal, vid, cfg, cat, irmaos=()):
    """Segundos do video: alvo (usuario ou modelagem) variado ±pct, longe dos ultimos videos do canal e dos outros
    videos do mesmo tema (1 por capa). vid = 'T01' (1a capa) ou 'T01#2', 'T01#3'..."""
    base = float(cfg.get("alvo_min") or 0)
    if not base:
        import modelo
        try:
            base = float(modelo.receita(canal).get("duracao_media_min") or 0)
        except (TypeError, ValueError):
            base = 0
    if not base:
        return 0, 0
    base *= 60
    pct, dif = float(cfg.get("variar_pct") or 0) / 100, float(cfg.get("dif_min") or 0) * 60
    outros = [v["dur"] for v in cat["videos"][-10:] if _vid(v) != vid and v.get("dur")] + [x for x in irmaos if x]
    rnd = random.Random(f"{canal}|{vid}")
    alvo = base
    for _ in range(200):
        alvo = base * (1 + rnd.uniform(-pct, pct))
        if all(abs(alvo - o) >= dif for o in outros):
            break
    return round(alvo), round(base)


def _vid(v):
    return v.get("video") or v.get("tema")

def _ordem_inteligente(cands, cat, canal, rnd):
    """Nunca usadas (embaralhadas) e depois as usadas: a usada ha mais tempo e menos vezes primeiro."""
    novas, usadas = [], []
    for a in cands:
        m = cat["musicas"].get(_rel(canal, a)) or {}
        (usadas if m.get("usos") else novas).append((a, m))
    rnd.shuffle(novas)
    rnd.shuffle(usadas)
    usadas.sort(key=lambda x: (x[1].get("ultimo") or "", x[1].get("usos") or 0))
    return [a for a, _ in novas + usadas]


def _arq_escolha(pasta_tema, capa_i=0):
    return os.path.join(producao.pastas.tema_sub(pasta_tema, "montagem"),
                        "musicas_escolhidas" + (f"_{capa_i + 1}" if capa_i else "") + ".json")


def _irmaos(pasta_tema, capa_i):
    """Escolhas ja guardadas dos outros videos do mesmo tema (1 por capa)."""
    d = producao.pastas.tema_sub(pasta_tema, "montagem")
    meu = os.path.basename(_arq_escolha(pasta_tema, capa_i))
    return [canais.ler_json(os.path.join(d, f), {}) for f in sorted(os.listdir(d))
            if f.startswith("musicas_escolhidas") and f.endswith(".json") and f != meu]


def escolher(canal, tid, refazer=False, capa_i=0):
    """Lista de musicas (caminhos, na ordem) do video da capa capa_i do tema + resumo. Guarda a escolha no tema.
    Videos irmaos (outras capas do mesmo tema): cada um abre com outra musica do tema, tem tempo proprio e evita as
    musicas da biblioteca que os irmaos ja usaram."""
    pasta, _ = producao.pasta_tema(canal, tid)
    d_aud = producao.pastas.tema_sub(pasta, "audio")
    do_tema = sorted((os.path.join(d_aud, f) for f in os.listdir(d_aud)
                     if f.lower().endswith(EXT_AUD) and not f.startswith(".")), key=repetidos.ordem_versao) if os.path.isdir(d_aud) else []
    if capa_i and do_tema:
        r = capa_i % len(do_tema)
        do_tema = do_tema[r:] + do_tema[:r]  # cada video abre com uma musica diferente
    cfg = config(canal)
    cache = producao.pastas.tema_sub(pasta, "montagem")  # transcricoes: para achar a mesma letra
    arq_e = _arq_escolha(pasta, capa_i)
    salvo = canais.ler_json(arq_e, {})
    if (not refazer and salvo.get("lista") and salvo.get("modo") == cfg["modo"]
            and all(os.path.isfile(_abs(canal, a)) for a in salvo["lista"])
            and sorted(_rel(canal, a) for a in do_tema) == sorted(salvo.get("do_tema") or [])
            and not repetidos.separar([_abs(canal, a) for a in salvo["lista"]], cache)[1]):
        return {**salvo, "lista": [_abs(canal, a) for a in salvo["lista"]]}
    irm = _irmaos(pasta, capa_i)
    usadas_irmaos = {_rel(canal, _abs(canal, a)) for x in irm for a in x.get("lista") or []}
    vid = tid if not capa_i else f"{tid}#{capa_i + 1}"
    cat = ler_catalogo(canal)
    alvo, base = alvo_do_video(canal, vid, cfg, cat, [x.get("total_s") for x in irm])
    lista, extra, durs = [], [], []
    unicas, fora = repetidos.separar(do_tema, cache)
    if cfg["modo"] == "tema" and capa_i and alvo:  # irmao so com as musicas do tema: tempo proprio pelo alvo
        for a in unicas:
            da = _dur(cat, canal, a)
            if not lista or _total(durs + [da]) <= alvo:
                lista.append(a)
                durs.append(da)
    else:
        lista = list(unicas)
        durs = [_dur(cat, canal, a) for a in unicas]
    if cfg["modo"] == "completar" and alvo:
        meus = {os.path.normcase(os.path.abspath(a)) for a in do_tema}
        cands = [a for a in biblioteca(canal) if os.path.normcase(os.path.abspath(a)) not in meus]
        rnd = random.Random(f"{canal}|{vid}|{time.time() if refazer else 0}")
        ordem = _ordem_inteligente(cands, cat, canal, rnd)
        ordem = [a for a in ordem if _rel(canal, a) not in usadas_irmaos] + [a for a in ordem if _rel(canal, a) in usadas_irmaos]
        for a in ordem:
            if _total(durs) >= alvo:
                break
            da = _dur(cat, canal, a)
            if da and _total(durs + [da]) <= alvo and not repetidos.separar(lista + extra + [a], cache)[1]:  # sem cortar nem repetir
                durs.append(da)
                extra.append(a)
        rnd.shuffle(extra)
        lista += extra
    canais.gravar_json(_arq_catalogo(canal), cat)  # guarda as duracoes medidas
    out = {"modo": cfg["modo"], "capa": capa_i + 1, "alvo_s": alvo, "base_s": base,
           "total_s": round(_total([_dur(cat, canal, a) for a in lista])),
           "do_tema": [_rel(canal, a) for a in do_tema], "lista": [_rel(canal, a) for a in lista],
           "da_biblioteca": len(extra), "escolhido_em": time.strftime("%d/%m/%Y %H:%M")}
    mm = lambda s: f"{int(s) // 60}:{int(s) % 60:02d}"
    if cfg["modo"] == "completar" and alvo and out["total_s"] < alvo * (1 - float(cfg["variar_pct"]) / 100):
        out["aviso"] = (f"Faltam músicas: o vídeo ficou com {mm(out['total_s'])} e o alvo era {mm(alvo)}. "
                        "Coloque mais músicas em 05_Audios.")
    if fora:
        out["aviso"] = ((out.get("aviso") or "") + f" Fora para não repetir no vídeo: {repetidos.texto(fora)}.").strip()
    dif = float(cfg.get("dif_min") or 0) * 60
    igual = next((x for x in irm if x.get("total_s") and abs(x["total_s"] - out["total_s"]) < max(dif, 1)), None)
    if igual:
        out["aviso"] = ((out.get("aviso") or "") + f" Este vídeo ({mm(out['total_s'])}) tem quase o mesmo tempo do vídeo da "
                        f"capa {igual.get('capa', 1)}: use \"Completar com a biblioteca\" ou ponha mais músicas no tema.").strip()
    canais.gravar_json(arq_e, out)
    return {**out, "lista": [_abs(canal, a) for a in lista]}

def minutagem(musica):
    """Texto '00:00 Nome' de cada musica (para a descricao/capitulos). musica = itens da montagem (arq, dur, trans)."""
    linhas, t = [], 0.0
    for i, m in enumerate(musica):
        if i:
            t -= min(m.get("trans", 0), m["dur"] / 2)
        s = int(round(t))
        hh, mm, ss = s // 3600, s % 3600 // 60, s % 60
        nome = os.path.splitext(os.path.basename(m["arq"]))[0].replace("_", " ").strip()
        linhas.append((f"{hh}:{mm:02d}:{ss:02d}" if hh else f"{mm:02d}:{ss:02d}") + " " + nome)
        t += m["dur"]
    return "\n".join(linhas)


def registrar_uso(canal, tid, musica, dur_video, capa_i=0):
    """Video pronto: cada musica usada ganha +1 uso e a data; o video entra na lista (para nao repetir o tempo)."""
    cat = ler_catalogo(canal)
    agora = time.strftime("%Y-%m-%d %H:%M")
    for m in musica:
        k = _rel(canal, m["arq"])
        e = cat["musicas"].setdefault(k, {"usos": 0, "ultimo": "", "temas": []})
        vid = tid if not capa_i else f"{tid}#{capa_i + 1}"
        if vid not in e.get("temas", []):  # montar o mesmo video de novo nao conta como uso novo
            e["usos"] = int(e.get("usos") or 0) + 1
            e["temas"] = (e.get("temas") or []) + [vid]
        e["ultimo"], e["dur"] = agora, e.get("dur") or m["dur"]
    vid = tid if not capa_i else f"{tid}#{capa_i + 1}"
    cat["videos"] = [v for v in cat["videos"] if _vid(v) != vid] + [{"tema": tid, "video": vid, "dur": round(dur_video), "em": agora}]
    canais.gravar_json(_arq_catalogo(canal), cat)


# ---------------- anotacoes das musicas (06/12/2026, pedido do usuario) ----------------
# O app le a pasta UMA vez: titulo, estilo, voz, clima e idioma de cada musica ficam guardados em
# 05_Audios\anotacoes_musicas.json. Na proxima leitura so analisa musica cujo TITULO ainda nao esta anotado.
# Ouvir = quem o usuario escolheu no seletor 'Anotar a pasta de musicas' (padrao Gemini gratis; plano B so gratis). Sem chave ou limite do dia: guarda o que sabe (titulo,
# duracao, etiquetas do arquivo) e marca "falta ouvir"; na proxima leitura tenta so essas.
PEDIDO_OUVIR = """Ouça este trecho de música e responda SÓ em JSON, em português do Brasil, curto:
{"estilo": "gênero e jeito (ex.: worship acústico, pop gospel, hino)", "voz": "ex.: feminina solo, masculina solo, dueto, coral, instrumental (sem voz)",
 "clima": "ex.: calmo, alegre, intenso", "idioma": "idioma da letra ou 'sem letra'", "andamento": "lento, médio ou rápido"}"""


def _arq_anot(canal):
    return os.path.join(producao.pastas.sub(_pasta_canal(canal), "audios"), "anotacoes_musicas.json")


titulo_chave = repetidos.titulo_chave


def ler_anotacoes(canal):
    return canais.ler_json(_arq_anot(canal), {"musicas": {}})


def _etiquetas(arq):
    """Titulo/artista/genero/comentario gravados no proprio arquivo (gratis, sem IA)."""
    import json as _j
    import subprocess
    import base
    r = subprocess.run([base.FFPROBE, "-v", "error", "-show_entries", "format=duration:format_tags", "-of", "json", arq],
                       capture_output=True, encoding="utf-8", errors="replace", creationflags=base.SEM_JANELA)
    f = (_j.loads(r.stdout or "{}").get("format") or {})
    tg = {k.lower(): v for k, v in (f.get("tags") or {}).items()}
    return {"dur": round(float(f.get("duration") or 0), 1),
            "etiquetas": {k: tg[k][:300] for k in ("title", "artist", "album", "genre", "comment") if tg.get(k)}}


def _trecho_wav(arq, dur, seg=40):
    import subprocess
    import base
    ini = max(0.0, dur / 2 - seg / 2) if dur > seg else 0
    r = subprocess.run([base.FFMPEG, "-v", "error", "-ss", f"{ini:.1f}", "-t", str(seg), "-i", arq, "-ac", "1", "-ar", "16000",
                        "-f", "wav", "-"], capture_output=True, creationflags=base.SEM_JANELA)
    return r.stdout


def ler_pasta(canal, avisar=lambda p, m: None, ouvir=None):
    """Anota as musicas da biblioteca (05_Audios + 2a pasta). So analisa titulo novo (ou que ficou 'falta ouvir')."""
    if ouvir is None:
        import ia
        ouvir = ia.ouvir_json_anotar
    an = ler_anotacoes(canal)
    M = an.setdefault("musicas", {})
    arqs = biblioteca(canal)
    novos = [a for a in arqs if titulo_chave(a) not in M or (M[titulo_chave(a)].get("falta_ouvir") and ouvir)]
    vistos, feitos, parou = set(), 0, ""
    for i, a in enumerate(novos):
        k = titulo_chave(a)
        if k in vistos:  # mesma musica em duas pastas: anota uma vez
            continue
        vistos.add(k)
        avisar(5 + int(90 * i / max(1, len(novos))), f"Lendo {i + 1} de {len(novos)}: {os.path.basename(a)}")
        e = {**M.get(k, {}), "titulo": os.path.splitext(os.path.basename(a))[0], "arq": a, **_etiquetas(a),
             "anotado_em": time.strftime("%d/%m/%Y %H:%M")}
        if not parou:
            try:
                r = ouvir(_trecho_wav(a, e["dur"]), PEDIDO_OUVIR) or {}
                e.update({x: str(r.get(x) or "")[:120] for x in ("estilo", "voz", "clima", "idioma", "andamento")})
                e["falta_ouvir"] = False
            except Exception as ex:  # sem chave / limite do dia: para de ouvir, continua anotando o resto
                parou = str(ex)
        if parou and e.get("falta_ouvir") is not False:
            e["falta_ouvir"] = True
        M[k] = e
        feitos += 1
        canais.gravar_json(_arq_anot(canal), an)  # grava a cada musica: se fechar o app, nao perde o que ja leu
    an["lida_em"] = time.strftime("%d/%m/%Y %H:%M")
    canais.gravar_json(_arq_anot(canal), an)
    faltam = sum(1 for v in M.values() if v.get("falta_ouvir"))
    msg = (f"{len(arqs)} músicas na biblioteca; {feitos} novas anotadas, {len(arqs) - len(novos)} já estavam anotadas."
           + (f" {faltam} ficaram sem ouvir ({parou})." if faltam else ""))
    avisar(100, msg)
    return {"total": len(arqs), "novas": feitos, "faltam_ouvir": faltam, "msg": msg}


def anotacao(canal, arq):
    return ler_anotacoes(canal)["musicas"].get(titulo_chave(arq))
