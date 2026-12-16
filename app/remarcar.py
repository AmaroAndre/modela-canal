"""Mudar o dia e o horario de video JA PROGRAMADO no YouTube (14/12/2026, usuario): mexeu no video, mexeu no Short e no post.
Tudo o que esta ligado ao mesmo video anda junto e guarda a mesma distancia de tempo entre um e outro.
Mexeu so no Short: anda so ele, e nunca para antes do video a que esta ligado. Short sem vinculo: qualquer data futura.
- vinculados: so le; e o que o aviso da tela mostra antes de a pessoa confirmar.
- mudar: troca as datas no YouTube (longo e Short). Se um falhar, devolve os outros para a data de antes.
- post: muda a data do post da Comunidade pelo robo (sem apagar). Falhou = fica pendente e o vigia do app tenta de novo.
Video que ja foi ao ar nunca muda."""
import os
import re
from datetime import datetime

import agenda
import postar
import producao
import temas

ErroPostar = postar.ErroPostar


def _hora(pub):
    return datetime.fromisoformat(pub.replace("Z", "+00:00")).astimezone(postar.BRASILIA).replace(tzinfo=None)


def _iso(q):
    return q.isoformat(timespec="minutes")


def _segundos(dur):
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", dur or "")
    return sum(int(x or 0) * k for x, k in zip(m.groups(), (3600, 60, 1))) if m else 0


def _registros(canal):
    """[(tema, o que o app enviou dele)] so dos temas que ja tem algo no YouTube."""
    out = [(t, producao.postagem(t.get("pasta"))) for t in temas.ler(canal)["temas"]]
    return [(t, p) for t, p in out if p["longo"] or p["short"]]


def vinculados(yt, canal, vid):
    regs = _registros(canal)
    t, p = next(((t, p) for t, p in regs if vid in (p["longo"], p["short"])), (None, None))
    ids = list(dict.fromkeys([vid] + ([x for x in (p["longo"], p["short"]) if x] if p else []) + [v["id"] for v in agenda.ler(canal)["youtube"]]))
    inf = {}
    for i in range(0, len(ids), 50):
        for v in yt.get("videos", part="snippet,status,contentDetails", id=",".join(ids[i:i + 50])).get("items") or []:
            s = v.get("status") or {}
            inf[v["id"]] = {"id": v["id"], "titulo": v["snippet"]["title"], "canal": v["snippet"].get("channelId"), "status": s,
                            "descricao": v["snippet"].get("description") or "",
                            "curto": 0 < _segundos((v.get("contentDetails") or {}).get("duration")) <= agenda.CURTO,
                            "quando": _iso(_hora(s["publishAt"])) if s.get("publishAt") and s.get("privacyStatus") != "public" else None}
    eu = inf.get(vid)
    if not eu:
        raise ErroPostar("Não achei este vídeo no YouTube. Clique em Ler programados do YouTube.")
    if eu["canal"] != canal:
        raise ErroPostar("Este vídeo é de outro canal. Nada foi mudado.")
    if not eu["quando"]:
        raise ErroPostar("Este vídeo já foi ao ar: a data não muda mais.")
    dono = {x for _, q in regs for x in (q["longo"], q["short"]) if x}
    cita = lambda v: [x["id"] for x in inf.values() if not x["curto"] and x["id"] != v["id"] and x["id"] in v["descricao"]]
    if eu["curto"]:  # o Short anda sozinho; o limite e a data do video dele
        longo = p["longo"] if p else (cita(eu) + [None])[0] if len(cita(eu)) == 1 else None
        dele = inf.get(longo) or {}
        minimo = dele.get("quando")
        if longo and not minimo and dele.get("status", {}).get("privacyStatus") != "public" and t:  # subiu e falta programar
            minimo = next((x["quando"] for x in agenda.visao(canal)["itens"] if x.get("tema_id") == t["id"] and x.get("quando")
                           and not x.get("corte") and x["formato"] == "longo"), None)
        return {"video": vid, "longo": longo, "tema": t["id"] if t else None, "post": None, "itens": [eu], "no_ar": [],
                "so_short": True, "minimo": minimo, "do_video": dele.get("titulo") or ""}
    if p:
        longo = p["longo"]
        grupo = [x for x in (p["longo"], p["short"]) if x in inf]
    else:
        # programado fora do app: o Short aponta para o longo na descricao (so vale quando cita UM longo)
        longo = vid
        grupo = [vid]
    if longo == vid:
        grupo += [x["id"] for x in inf.values() if x["curto"] and x["id"] not in dono and x["id"] not in grupo and cita(x) == [longo]]
    grupo = list(dict.fromkeys([vid] + grupo))
    itens = sorted((inf[i] for i in grupo if inf[i]["quando"]), key=lambda x: x["quando"])
    post = None
    if longo and inf.get(longo, {}).get("quando"):
        feito = (postar.ler(t["pasta"]).get("manuais") or {}).get("post") or postar.ler(t["pasta"]).get("post_mudar") if t else None
        post = "sim" if feito else "depois" if t else "procurar"
    return {"video": vid, "longo": longo, "tema": t["id"] if t else None, "post": post, "itens": itens,
            "no_ar": [inf[i]["titulo"] for i in grupo if not inf[i]["quando"]]}


def novas_datas(g, quando, agora=None):
    agora = agora or datetime.now()
    try:
        q = datetime.fromisoformat(str(quando)[:16])
    except ValueError:
        raise ErroPostar("Escolha o dia e o horário.")
    dif = q - datetime.fromisoformat(next(x["quando"] for x in g["itens"] if x["id"] == g["video"]))
    novo = {x["id"]: datetime.fromisoformat(x["quando"]) + dif for x in g["itens"]}
    if g.get("minimo") and q < datetime.fromisoformat(g["minimo"]):
        raise ErroPostar(f"Este Short está ligado a um vídeo que vai ao ar em {datetime.fromisoformat(g['minimo']):%d/%m às %H:%M}: "
                         "ele só pode ir ao ar nessa hora ou depois.")
    for x in g["itens"]:
        if novo[x["id"]] <= agora:
            if x["id"] == g["video"]:
                raise ErroPostar("Esse dia e horário já passaram. Escolha um que ainda vai chegar.")
            raise ErroPostar(f"Com essa data, o {'Short' if x['curto'] else 'vídeo longo'} ligado a ele cairia em {novo[x['id']]:%d/%m às %H:%M}, "
                             "que já passou. Escolha uma data mais para a frente.")
    return novo


def mudar(yt, canal, ident, quando, modo=None, avisar=lambda p, m: None):
    """ident = video programado, ou tema ainda nao enviado quando a agenda vai ser realocada. Muda no YouTube tudo o que precisa
    (ou nada: um falhou, todos voltam) e so depois grava a agenda. Devolve os grupos [{video, itens, post...}] que mudaram."""
    p = agenda.plano(canal, ident, quando)
    if p["conflitos"] and not modo:
        raise ErroPostar("Já existe outro vídeo nesta data.")
    alvos = [(p["x"], p["q"])] if p["x"].get("youtube") else []
    alvos += p["mudam"] if modo == "realocar" else []
    grupos, ordem, vistos = [], [], set()
    for i, q in alvos:
        if not i.get("youtube") or i["video"] in vistos:
            continue
        g = vinculados(yt, canal, i["video"])
        novo = novas_datas(g, _iso(q))
        g["mudou"] = [x for x in g["itens"] if _iso(novo[x["id"]]) != x["quando"] and x["id"] not in vistos]
        vistos |= {x["id"] for x in g["itens"]}
        ordem += [(x, novo[x["id"]]) for x in g["mudou"]]
        if g["mudou"]:
            grupos.append((g, novo))
    if not ordem and p["x"].get("youtube"):
        return []
    feitos = []
    try:
        for n, (x, q) in enumerate(ordem):
            avisar(5 + int(30 * n / len(ordem)), f"Mudando a data no YouTube… ({n + 1} de {len(ordem)})")
            feitos.append(x)
            yt.remarcar(x["id"], x["status"], q.replace(tzinfo=postar.BRASILIA))
    except BaseException as e:  # um falhou ou a pessoa cancelou: todos voltam, ninguem fica fora de par
        presos = []
        for x in feitos:
            try:
                yt.remarcar(x["id"], x["status"], datetime.fromisoformat(x["quando"]).replace(tzinfo=postar.BRASILIA))
            except Exception:
                presos.append(x["titulo"])
        fim = "Confira no Studio a data de: " + "; ".join(presos) if presos else "Tudo continua na data de antes."
        if not isinstance(e, Exception) or (type(e).__name__ == "Cancelado" and not presos):
            raise
        raise ErroPostar(f"O YouTube não aceitou a mudança ({e}). {fim}")
    extras = {}
    for g, novo in grupos:
        for x in g["itens"]:
            x["de"], x["quando"] = x["quando"], _iso(novo[x["id"]])
            extras[x["id"]] = x["quando"]
        _anotar(canal, g)
    agenda.gravar_plano(canal, p, modo, extras)
    return [g for g, _ in grupos]


def _anotar(canal, g):
    """O registro do tema acompanha, e o post fica marcado para andar junto."""
    if not g["tema"]:
        return
    d = temas.ler(canal)
    t = next(t for t in d["temas"] if t["id"] == g["tema"])
    e = postar.ler(t["pasta"])
    por = {x["id"]: x for x in g["itens"]}
    for k in ("longo", "short"):
        x = por.get((e.get(k) or {}).get("id"))
        if x:
            e["quando_" + k] = x["quando"]
    x = por.get(g["longo"])
    if x and g["post"] == "sim":
        velho = e.get("post_mudar") or {}
        e["post_mudar"] = {"de": velho.get("de") or x["de"], "para": x["quando"]}
        if velho.get("alvo"):  # a mudanca anterior pode ja ter sido gravada no YouTube
            e["post_mudar"]["antes"] = [velho["para"], velho["alvo"]]
        e.setdefault("manuais", {})["post"] = False
        e.setdefault("pendentes", {})["post"] = "mudar a data do post"
    postar._gravar(t["pasta"], e)
    if x and t.get("agendado_para"):
        t["agendado_para"] = x["quando"]
        temas.gravar(canal, d)


def post(yt, canal, g, avisar=lambda p, m: None, rodar=None):
    """Devolve o erro ("" = o post mudou, ou nao ha post para mudar)."""
    x = next((x for x in g["itens"] if x["id"] == g["longo"]), None)
    if not x or not x.get("de") or x["de"] == x["quando"] or g["post"] not in ("sim", "procurar"):
        return ""
    if g["tema"]:
        return postar.robo_studio(yt, canal, g["tema"], avisar, rodar).get("post", "")
    import canais
    import pastas
    import studio_robo
    dados = {"canal": canal, "canal_nome": (canais.ficha(canal) or {}).get("nome", ""), "longo": g["longo"], "short": None,
             "post_quando": x["quando"], "post_mudar": {"de": x["de"], "para": x["quando"], "opcional": True},
             "fotos": os.path.join(pastas.sub(canais.pasta_do_canal(canal), "agenda"), "fotos_do_post")}
    feitos = {k: True for k, _ in studio_robo.PASSOS if k != "post"}
    return (rodar or studio_robo.rodar)(dados, feitos, avisar).get("post", "")
