"""PAINEL DA PRODUCAO (12/12/2026, visual novo): uma linha por video, com capa, etapas e progresso.
So LE: nunca muda a situacao do tema. O Short e um video proprio na lista (usuario): Audio, Capa, Cenas e SEO sao do
tema, entao o que fica pronto no longo marca tambem no Short; Montagem e Conferencia sao de cada um.
"""
import os

import automatico
import canais
import producao
import temas

COMUNS = ("audio", "capa", "cenas", "seo")
ETAPAS = ("capa", "audio", "cenas", "montagem", "seo", "conferencia")
_CAPAS = {}  # (pasta 02_Capa, data) -> {"longo": arquivo, "short": arquivo}


def _pasta(t):
    p = t.get("pasta") or ""
    return p if p and os.path.isdir(p) else ""


def capas_do(t):
    import montar_video
    p = _pasta(t)
    d = producao._sub(p, "capa") if p else ""
    if not d or not os.path.isdir(d):
        return {}
    chave = (d, os.path.getmtime(d))
    if chave not in _CAPAS:
        out = {}
        for k, fn in (("longo", montar_video.capas_do_tema), ("short", montar_video.capas_em_pe)):
            try:
                a = fn(p)
                if a:
                    a = a[0] if os.path.isabs(a[0]) else os.path.join(d, a[0])
                    out[k] = {"arq": a, "v": int(os.path.getmtime(a))}
            except Exception:
                pass
        _CAPAS[chave] = out
    return _CAPAS[chave]


def arquivo_capa(canal, tid, fmt):
    c = capas_do(producao._tema(canal, tid)[1])
    return (c.get(fmt) or c.get("longo") or c["short"])["arq"]


def capas(canal):
    out = {}
    for t in temas.ler(canal)["temas"]:
        if t.get("situacao") in ("sugerido", "produzindo", "produzido"):
            c = capas_do(t)
            if c:
                out[t["id"]] = {k: v["v"] for k, v in c.items()}
    return out


def _feitas(t, curto):
    """Etapas prontas olhando os arquivos da pasta."""
    import montar_video
    p = _pasta(t)
    if not p:
        return set()
    ok = {k for k, e in (("audio", producao.EXT_AUDIO), ("cenas", producao.EXT_IMG + producao.EXT_VIDEO)) if producao._arqs(p, k, e)}
    ok |= {k for k in ("audio", "cenas", "seo") if producao._ler(p, k).get("pronto")}
    baixa = canais.ler_json(os.path.join(producao._sub(p, "cenas"), "cenas_baixadas.json"))
    if baixa and not baixa.get("completo"):
        ok.discard("cenas")  # so parte das cenas baixadas: ainda nao esta pronta (14/12/2026)
    if producao._ler(p, "seo").get("gerado_em"):
        ok.add("seo")
    c = capas_do(t)
    if c.get("longo") or (curto == "tema" and c.get("short")) or (not c and producao._arqs(p, "capa", producao.EXT_IMG)):
        ok.add("capa")
    try:
        if producao._arqs(p, "video_final", producao.EXT_VIDEO):
            if curto != "corte" and all(v["pronto"] for v in montar_video.videos_do_tema(p)):
                ok.add("montagem")
            if curto == "corte" and os.path.isfile(montar_video.saida_do_short(p)):
                ok.add("montagem")
    except Exception:
        pass
    return ok


def lista(canal, rodando=True, agora=None):
    """agora = {tema: (etapa, pct)}: etapa iniciada pelo BOTAO (fora do automatico), para piscar igual (14/12/2026)."""
    import agenda
    v = agenda.visao(canal)
    longo, corte = {}, {}
    for x in v["itens"]:
        if x.get("tema_id") and not x.get("youtube"):
            (corte if x.get("corte") else longo).setdefault(x["tema_id"], x)
    fila = {i["tema_id"]: i for i in automatico.ler(canal)["itens"] if i["status"] != "pronto" or i.get("postar_pendente")}
    ts = [t for t in temas.ler(canal)["temas"] if t.get("situacao") in ("sugerido", "produzindo") and not t.get("pendente")]
    ts.sort(key=lambda t: ((fila.get(t["id"]) or {}).get("status") != "rodando",
                           (longo.get(t["id"]) or {}).get("quando") or "9999"))
    so_short = v.get("principal") == "short"
    out = []
    for t in ts:
        it = fila.get(t["id"])
        c = capas_do(t)
        tem_corte = not so_short and not t.get("sem_short") and (t["id"] in corte or bool(it and "montagem_short" in it["etapas"]))
        for tipo in ("longo", "corte") if tem_corte else ("tema" if so_short else "longo",):
            feitas, etapas, parte = _feitas(t, tipo), [], 0.0
            for k in ETAPAS:
                chave = k + "_short" if tipo == "corte" and k not in COMUNS else k
                e = ((it or {}).get("etapas") or {}).get(chave) or {}
                st = e.get("status") or "espera"
                if st == "rodando" and not rodando:  # a fila foi interrompida: nada esta sendo feito agora
                    st = "espera"
                if k in feitas and st in ("espera", "manual"):
                    st = "ok"
                man = (agora or {}).get(t["id"])
                if man and man[0] == k and tipo != "corte":
                    st = "rodando"
                    parte += man[1] / 100
                elif st == "rodando":
                    parte += automatico.andamento_etapa(t["id"], chave) / 100
                etapas.append({"id": k, "st": st, "msg": e.get("msg") or ""})
            sts = [e["st"] for e in etapas]
            prontas = sum(s in ("ok", "aviso") for s in sts)
            sit = ("erro" if "erro" in sts else "prod" if "rodando" in sts else "vez" if rodando and it and it["status"] == "rodando" else
                   "voce" if it and it["status"] == "esperando" else
                   "auto" if it and it["status"] in ("espera", "rodando") else "comecado" if t["situacao"] == "produzindo" and prontas else "fila")
            x = (corte if tipo == "corte" else longo).get(t["id"]) or {}
            fmt = "longo" if tipo == "longo" else "short"
            out.append({"id": t["id"], "tipo": fmt, "corte": tipo == "corte", "auto": bool(it), "situacao": t["situacao"],
                        "titulo": (t.get("titulo_short") or "Short de: " + t["titulo"]) if tipo == "corte" else t["titulo"],
                        "quando": x.get("quando"), "atrasado": bool(x.get("atrasado")), "etapas": etapas, "sit": sit,
                        "pct": int(100 * (prontas + parte) / len(sts) + 1e-6), "capa": (c.get(fmt) or {}).get("v")})
    return out


def sem_capa(canal):
    """Temas da fila sem capa, na ordem da lista (de cima para baixo)."""
    import capas as modelos
    vistos, out = set(), []
    for x in lista(canal):
        if x["id"] not in vistos:
            vistos.add(x["id"])
            t = producao._tema(canal, x["id"])[1]
            c = capas_do(t)
            if any(("short" if f == "9:16" else "longo") not in c for f in modelos.tamanhos_do_tema(canal, t)):
                out.append(x["id"])
    return out


def gerar_capas(canal, avisar, criar=None, quantos=0):
    """🖼 Capas da fila, de cima para baixo, uma por vez. O tema continua na fila (nao passa a "em producao")."""
    criar = criar or automatico._capa
    if (canais.config_canal(canal).get("capa") or {}).get("criador") == "manual":
        raise ValueError("Neste canal as capas são postas por você. Para o robô criar, mude a preferência na aba Capa.")
    ids = sem_capa(canal)
    ids = ids[:quantos] if quantos else ids
    feitas, erros = 0, []
    try:
        for n, tid in enumerate(ids):
            t = producao._tema(canal, tid)[1]
            antes = t.get("situacao")
            rot = f"Capa {n + 1} de {len(ids)}: {t['titulo']}"
            av = lambda p, m, r=rot, b=n: avisar(int(100 * (b + p / 100) / len(ids)), f"{r} — {m}")
            av(1, "começando")
            try:
                criar(canal, tid, av)
                feitas += 1
            except Exception as e:
                erros.append(f"{t['titulo']}: {e}")
                import diario
                diario.erro("Capa da fila não saiu", e, tid)
                if len(erros) >= 2 and not feitas:
                    raise ValueError(f"As capas não estão saindo ({e}). Parei para você conferir o ChatGPT.")
            finally:
                if antes == "sugerido":
                    d, t2 = producao._tema(canal, tid)
                    if t2.get("situacao") == "produzindo":
                        t2["situacao"] = "sugerido"
                        t2.pop("produzindo_em", None)
                        temas.gravar(canal, d)
    finally:
        if criar is automatico._capa:
            automatico._fechar_janelas()
    return (f"{feitas} capa(s) pronta(s)" if ids else "Todos os vídeos da fila já têm capa") + \
        (f"; {len(erros)} não saíram: " + "; ".join(erros) if erros else "") + "."
