"""AGENDA do canal ativo (Fase 3). Fica em <pasta do canal>\\04_Agenda\\agenda.json.

Regras (plano 4.2, 4.2a, 4.2b, 4.3):
- Ritmo: "modelo" (o ritmo lido do canal modelo, se existir) ou "meu" (N por dia / dias da semana + horarios, cada
  horario Longo ou Short). Pelo menos 1 horario Longo, a nao ser canal so de Shorts.
- Longo puxa o proximo tema da lista. Short = corte do ultimo longo antes dele (nao gasta tema). Canal so de Shorts:
  cada Short puxa um tema.
- Videos ja PROGRAMADOS no YouTube (privados com data de publicacao futura) entram fixos ("📌"), nao mudam, e os temas
  seguintes sao encaixados depois deles. Titulo parecido com um tema -> o tema fica ligado a esse video.
- Arrastar um tema reorganiza a agenda inteira (ver mudar). Automatica ligada: tema nao produzido a tempo passa sozinho
  para o proximo horario. Desligada: sem arrastar, nenhuma data muda sozinha.
- Tema em producao nao muda de data sozinho. Tema PRODUZIDO (video final pronto) fica no lugar dele, marcado
  "produzido", para o ritmo nao se perder (plano 4.3/4.4). 1 mes sempre cheio: mostra quantos horarios dos proximos 30 dias ficaram
  sem tema (os temas automaticos a partir dos campeoes do modelo dependem do canal modelo e da chave de IA).
"""
import os
import re
import secrets
from datetime import date, datetime, timedelta

import canais
import pastas
import temas

DIAS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
HORIZONTE = 30
CURTO = 180  # ate 3 min = Short


def _arq(canal):
    p = canais.pasta_do_canal(canal)
    if not p:
        raise ValueError("Este canal não tem a pasta de trabalho.")
    return os.path.join(pastas.sub(p, "agenda"), "agenda.json")


def ler(canal):
    d = canais.ler_json(_arq(canal))
    d.setdefault("automatico", True)
    d.setdefault("itens", [])
    d.setdefault("youtube", [])
    d.setdefault("usar", "modelo" if (d.get("ritmo") or {}).get("longos") or (d.get("ritmo") or {}).get("shorts") else "meu")
    d.setdefault("meu_ritmo", {"modo": "dia", "dias": [0, 1, 2, 3, 4, 5, 6],
                               "horarios": [{"hora": "17:00", "formato": "longo"}]})
    return d


def gravar(canal, d):
    canais.gravar_json(_arq(canal), d)
    return d


def _dt(it):
    return datetime.fromisoformat(f"{it['data']}T{it['hora']}")


def _put(it, dt):
    it["data"], it["hora"] = dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M")


# ---------------- ritmo -> horarios de cada dia ----------------
def _dias_do_horario(m, h):
    """Dias da semana em que este horario vale (12/12/2026, usuario: cada horario pode ter os seus dias). Ritmo salvo
    antes disso nao tem dias no horario: valem os dias gerais."""
    if m.get("modo") != "semana":
        return list(range(7))
    return h["dias"] if h.get("dias") is not None else (m.get("dias") or [])


def _horarios_do_dia(d, dia):
    """Lista de (hora, formato) para a data 'dia', no ritmo em uso."""
    w = dia.weekday()
    if d["usar"] == "meu":
        m = d["meu_ritmo"]
        return sorted((h["hora"], h["formato"]) for h in m.get("horarios") or [] if w in _dias_do_horario(m, h))
    r = d.get("ritmo") or {}
    out = []
    for fm, pad in (("longo", r.get("longos")), ("short", r.get("shorts"))):
        if pad and w in (pad.get("dias") or []):
            hs = (pad.get("horas") or {}).get(str(w)) or [pad.get("hora_geral")]
            out += [(h, fm) for h in ([hs] if isinstance(hs, str) else hs) if h]
    return sorted(out)


def texto_ritmo(d):
    if d["usar"] == "meu":
        m = d["meu_ritmo"]
        grupos = {}  # dias iguais ficam juntos: "seg, ter — 🎬 10:00 · sáb — 🎬 08:00"
        for h in sorted(m["horarios"], key=lambda x: x["hora"]):
            grupos.setdefault(tuple(sorted(_dias_do_horario(m, h))), []).append(f"{'🎬' if h['formato'] == 'longo' else '📱'} {h['hora']}")
        nome = lambda ds: "todos os dias" if len(ds) == 7 else ", ".join(DIAS[i] for i in ds)
        return "Meu ritmo: " + " | ".join(f"{nome(ds)} — {' · '.join(hs)}" for ds, hs in sorted(grupos.items()))
    r = d.get("ritmo") or {}
    return ("Ritmo do canal modelo: " + r["texto"]) if r.get("texto") else "Ritmo do canal modelo: ainda não lido"


def _slots(d, inicio, fim):
    dia = inicio.date()
    while dia <= fim.date():
        for h, fm in _horarios_do_dia(d, dia):
            hh, mm = map(int, h.split(":"))
            dt = datetime(dia.year, dia.month, dia.day, hh, mm)
            if inicio < dt <= fim:
                yield dt, fm
        dia += timedelta(days=1)


def _ocupadas(d, reg, fm, pf):
    """14/12/2026 (Faithful: 2 videos no domingo 20): cada video ja programado no YouTube gasta UMA vaga do dia dele, a mais
    perto da hora dele, mesmo que a hora do ritmo tenha mudado depois. Antes so contava a menos de 2 h. Devolve dt -> bool."""
    import producao
    marcados = {}
    juntos = set(d.get("juntos") or [])  # a pessoa quis 2 videos na mesma data: este nao tira a vaga do outro
    if fm == pf:  # o que o app ja postou conta tambem no dia em que vai ao ar (o YouTube so lista os futuros)
        for t in reg["temas"]:
            p = producao.postagem(t.get("pasta"))
            if t["id"] in juntos or p["longo"] in juntos:
                continue
            if p["longo"] and p["quando"]:
                marcados[p["longo"]] = datetime.fromisoformat(p["quando"])
            elif _data_fixa(t) and t.get("situacao") in ("sugerido", "produzindo", "produzido") \
                    and t["id"] not in {v.get("tema_id") for v in d["youtube"]}:
                marcados["fixa" + t["id"]] = _data_fixa(t)  # data escolhida pela pessoa: num dia do ritmo, gasta a vaga desse dia
    marcados.update({v["id"]: datetime.fromisoformat(v["quando"]) for v in d["youtube"] if v["formato"] == fm
                     and v["id"] not in juntos and v.get("tema_id") not in juntos})
    gastas = set()
    for q in sorted(marcados.values()):
        dia = [datetime.combine(q.date(), datetime.strptime(h, "%H:%M").time()) for h, f in _horarios_do_dia(d, q.date()) if f == fm]
        dia = [x for x in dia if x not in gastas]
        if dia:
            gastas.add(min(dia, key=lambda x: abs(x - q)))
    return lambda dt: dt in gastas or any(abs((q - dt).total_seconds()) < 2 * 3600 for q in marcados.values())


# ---------------- montar a agenda ----------------
def _data_fixa(t):
    """14/12/2026, usuario: excecao por data especial (ex.: 31/12). O tema com "data_fixa" vai ao ar nesse dia, mesmo fora dos
    dias do ritmo, sem gastar vaga nem empurrar os outros. Passou o dia sem ir ao ar: volta a ser um tema comum da fila."""
    try:
        q = datetime.fromisoformat(t.get("data_fixa") or "")
    except ValueError:
        return None
    return q if q.date() >= datetime.now().date() else None


def _principal(d):
    hs = d["meu_ritmo"]["horarios"] if d["usar"] == "meu" else []
    if d["usar"] == "meu":
        return "longo" if any(h["formato"] == "longo" for h in hs) else "short"
    r = d.get("ritmo") or {}
    return "longo" if r.get("longos") else "short"


def _ligar_programados(d, reg):
    """Video programado com titulo parecido com um tema -> o tema fica ligado a ele (nao ganha outro horario)."""
    abertos = [t for t in reg["temas"] if t.get("situacao") in ("sugerido", "produzindo", "produzido") and t.get("origem") != "teste"]
    import producao
    por_id = {}  # o numero do video enviado pelo app e certeza; o titulo do YouTube pode ser outro (SEO)
    for t in abertos:
        p = producao.postagem(t.get("pasta"))
        por_id.update({p[k]: t["id"] for k in ("longo", "short") if p[k]})
    for v in d["youtube"]:
        if v["id"] in por_id:
            v["tema_id"] = por_id[v["id"]]
        if v.get("tema_id"):
            continue
        melhor = max(((temas.parecido(v["titulo"], t["titulo"]), t) for t in abertos), key=lambda x: x[0], default=(0, None))
        if melhor[1] and melhor[0] >= 0.7:
            v["tema_id"] = melhor[1]["id"]


def _programados_pelo_app(d, reg, agora, pf):
    """13/12/2026: video que o app acabou de programar ja conta como programado, sem esperar a leitura do YouTube. Antes
    ele continuava ocupando a proxima vaga e a tela mostrava os outros um horario para a frente. Nao grava nada."""
    import producao
    tem = {v["id"] for v in d["youtube"]}
    for t in reg["temas"]:
        if t.get("situacao") != "produzido":
            continue
        p = producao.postagem(t.get("pasta"))
        if p["longo"] and p["longo"] not in tem and p["quando"] and datetime.fromisoformat(p["quando"]) > agora:
            d["youtube"] = d["youtube"] + [{"id": p["longo"], "titulo": t["titulo"], "quando": p["quando"], "formato": pf, "tema_id": t["id"]}]


def visao(canal, agora=None):
    """Agenda pronta para a tela (calcula as datas sem gravar nada que o usuario nao mudou)."""
    agora = agora or datetime.now().replace(second=0, microsecond=0)
    d, reg = ler(canal), temas.ler(canal)
    _ligar_programados(d, reg)
    pf = _principal(d)
    _programados_pelo_app(d, reg, agora, pf)
    fim = datetime.combine(date.today() + timedelta(days=HORIZONTE), datetime.max.time())
    inicio = agora
    yt = [dict(v, quando_dt=datetime.fromisoformat(v["quando"])) for v in d["youtube"]
          if datetime.fromisoformat(v["quando"]) > agora]
    ligados = {v.get("tema_id") for v in yt if v.get("tema_id") and v["formato"] == pf}  # so o Short no YouTube nao esconde o longo (15/12/2026)
    import producao  # programado pelo app e a hora passou: ja esta no ar, nunca e "atrasado" (12/12/2026)
    for t in reg["temas"]:
        if t.get("situacao") == "produzido":
            q = producao.postagem(t.get("pasta"))["quando"]
            if q and datetime.fromisoformat(q) <= agora:
                ligados.add(t["id"])

    cheia = {fm: _ocupadas(d, reg, fm, pf) for fm in ("longo", "short")}

    puladas = set(d.get("puladas") or [])  # vaga de um video que a pessoa mudou de data: fica vazia, ninguem sobe

    def bloqueado(dt, fm):
        return cheia[fm](dt) or (fm == pf and dt.isoformat(timespec="minutes") in puladas)

    janela = [(dt, fm) for dt, fm in _slots(d, inicio, inicio + timedelta(days=370)) if fm == pf and not bloqueado(dt, fm)]
    por_tema = {it["tema_id"]: it for it in d["itens"] if it.get("formato") == pf}
    fila = [t for t in reg["temas"] if t.get("situacao") in ("sugerido", "produzindo", "produzido") and t["id"] not in ligados
            and not t.get("pendente") and t.get("origem") != "teste"]  # tema de TESTE nunca entra na agenda (11/12/2026)
    livres = janela[:max(sum(1 for x, _ in janela if x <= fim), len(fila))]  # 13/12/2026: adiou a fila, nenhum tema some da agenda
    def _fixo(t):
        it = por_tema.get(t["id"])
        if it and it.get("data") and _dt(it) >= agora and bloqueado(_dt(it), pf):
            return False  # a vaga dele ja e de um video programado: vai para a proxima livre
        return it and it.get("data") and (it.get("manual") or t["situacao"] in ("produzindo", "produzido") or not d["automatico"])
    # horario ja marcado por um tema (manual, em producao ou produzido) nunca e oferecido como livre a outro tema
    especiais = [t for t in fila if _data_fixa(t)]
    fila = [t for t in fila if not _data_fixa(t)]
    usados, saida, cursor = {_dt(por_tema[t["id"]]) for t in fila if _fixo(t)}, [], inicio
    for t in especiais:
        dt = _data_fixa(t)
        saida.append({"id": (por_tema.get(t["id"]) or {}).get("id") or secrets.token_hex(4), "tema_id": t["id"], "titulo": t["titulo"],
                      "situacao": t["situacao"], "formato": pf, "quando": dt.isoformat(timespec="minutes"),
                      "manual": True, "data_fixa": True, "atrasado": dt < agora, "planejado": True})
    if not d["automatico"]:  # tema novo entra no fim da fila, nunca na frente de quem ja tem data
        cursor = max([inicio] + list(usados))
    for t in fila:
        it = por_tema.get(t["id"])
        fixo = _fixo(t)
        if fixo:
            dt = _dt(it)
            cursor = max(cursor, dt) if d["automatico"] else cursor
        else:
            prox = next(((x, fm) for x, fm in janela if x > cursor and x not in usados), None)
            if not prox:
                saida.append({"tema_id": t["id"], "titulo": t["titulo"], "situacao": t["situacao"], "formato": pf,
                              "sem_data": True, "id": (it or {}).get("id")})
                continue
            dt = prox[0]
            cursor = dt
        usados.add(dt)
        saida.append({"id": (it or {}).get("id") or secrets.token_hex(4), "tema_id": t["id"], "titulo": t["titulo"],
                      "situacao": t["situacao"], "formato": pf, "quando": dt.isoformat(timespec="minutes"),
                      "manual": bool(it and it.get("manual")), "atrasado": dt < agora, "planejado": True})
    # Shorts que sao corte do longo (nao gastam tema)
    com_data = sorted([x for x in saida if not x.get("sem_data")], key=lambda x: x["quando"])
    if pf == "longo":
        # 1 Short (corte) por longo PLANEJADO pelo app: o 1o horario de Short depois dele e antes do proximo longo.
        # Video ja programado no YouTube nao gera corte (o usuario programa o Short dele la).
        shorts_tit = {t["id"]: t.get("titulo_short") for t in reg["temas"]}
        longos = sorted([(datetime.fromisoformat(x["quando"]), x["titulo"], x["tema_id"]) for x in com_data] +
                        [(v["quando_dt"], None, None) for v in yt if v["formato"] == "longo"], key=lambda x: x[0])
        curtos = [dt for dt, fm in _slots(d, agora, fim) if fm == "short" and not bloqueado(dt, fm)]
        for n, (ldt, tit, tid) in enumerate(longos):
            if not tit or any(y.get("tema_id") == tid and y["formato"] == "short" for y in yt):  # ja tem Short no YouTube: sem corte repetido
                continue
            ate = longos[n + 1][0] if n + 1 < len(longos) else fim
            dt = next((x for x in curtos if ldt <= x < ate), None)
            if dt:
                saida.append({"id": "s" + dt.strftime("%Y%m%d%H%M"), "formato": "short", "corte": True, "planejado": True,
                              "titulo": shorts_tit.get(tid) or ("Short (corte) de: " + tit), "tema_id": tid, "de_longo": tit,
                              "sem_titulo_short": not shorts_tit.get(tid),
                              "quando": dt.isoformat(timespec="minutes")})
    for v in yt:
        saida.append({"id": "yt" + v["id"], "formato": v["formato"], "youtube": True, "titulo": v["titulo"],
                      "quando": v["quando"], "thumb": v.get("thumb"), "video": v["id"], "tema_id": v.get("tema_id")})
    enviados = {t["id"] for t in reg["temas"] if (lambda p: p["longo"] or p["short"])(producao.postagem(t.get("pasta")))}
    for x in saida:  # 14/12/2026, usuario: data e horario editaveis so enquanto nada do video foi para o YouTube
        x["editavel"] = not x.get("youtube") and not x.get("corte") and x["tema_id"] not in enviados
    prim = min((x for x in usados if x >= agora), default=agora)  # antes do comeco da fila nao falta tema: foi adiado
    vazios = sum(1 for x, _ in janela if x <= fim and x not in usados and x >= prim)
    datas = sorted([x for x in saida if x.get("quando")], key=lambda x: x["quando"])
    proximo = next((x for x in datas if not x.get("youtube") and not x.get("corte")
                    and x.get("situacao") in ("sugerido", "produzindo") and x["quando"] >= agora.isoformat(timespec="minutes")), None)
    avisos = []
    if vazios:
        avisos.append(f"Faltam {vazios} tema(s) para os próximos {HORIZONTE} dias ficarem cheios. Adicione temas na aba 💡 Temas"
                      + ("." if (canais.ficha(canal).get("modelo") or {}).get("id") else
                         " (temas automáticos dos campeões chegam quando o canal tiver canal modelo)."))
    sem = [x for x in saida if x.get("sem_data")]
    # ritmo em tabela (7 dias x formato) para a tela ficar facil de ler
    seg = datetime(2024, 1, 1)  # uma segunda-feira
    tabela = {"longo": [[] for _ in range(7)], "short": [[] for _ in range(7)]}
    for w in range(7):
        for h, fm in _horarios_do_dia(d, (seg + timedelta(days=w)).date()):
            tabela[fm][w].append(h)
    r = d.get("ritmo") or {}
    resumo = {fm: (r.get(k) or {}).get("por_semana") for fm, k in (("longo", "longos"), ("short", "shorts"))} if d["usar"] == "modelo" else {}
    return {"tabela": tabela, "resumo_semana": resumo, "modelo_lido_em": r.get("lido_em"),
            "itens": datas, "sem_data": sem, "ritmo": texto_ritmo(d), "usar": d["usar"], "meu_ritmo": d["meu_ritmo"],
            "tem_ritmo_modelo": bool((d.get("ritmo") or {}).get("longos") or (d.get("ritmo") or {}).get("shorts")),
            "automatico": d["automatico"], "principal": pf,
            "proximo": proximo, "vazios": vazios, "avisos": avisos, "youtube_lido_em": d.get("youtube_lido_em")}


def _fixar_tudo(canal, d, v):
    """Grava as datas calculadas dos temas (para que uma mudanca valha a partir do estado que a pessoa viu)."""
    por_tema = {it["tema_id"]: it for it in d["itens"] if it.get("formato") == v["principal"]}
    novos = []
    for x in v["itens"]:
        if x.get("youtube") or x.get("corte"):
            continue
        it = por_tema.get(x["tema_id"]) or {"id": x["id"], "tema_id": x["tema_id"], "formato": x["formato"]}
        _put(it, datetime.fromisoformat(x["quando"]))
        novos.append(it)
    d["itens"] = novos
    return d


def mudar(canal, tema_id, data):
    """Arrastou um tema para outro dia (13/12/2026, usuario): a agenda e uma FILA SEM BURACOS, um tema por vaga, so nos
    dias e horarios do ritmo (cada dia pode ter o seu horario, e ha dias sem video).
    - O PRIMEIRO da fila puxa todos: adiou, a fila inteira anda para a frente; voltou, a fila inteira volta.
    - Os outros mudam de lugar na fila e o resto se encaixa. Soltou antes do primeiro: a fila comeca ali.
    Dia sem vaga = a proxima vaga depois dele; dia depois do fim da fila = o ultimo lugar."""
    import producao
    v, reg = visao(canal), temas.ler(canal)
    x = next((i for i in v["itens"] if i.get("tema_id") == tema_id and not i.get("youtube") and not i.get("corte")), None)
    if not x:
        raise ValueError("Esse item não pode ser movido (vídeo já programado no YouTube ou corte de Short).")
    if producao.postagem(next((t.get("pasta") for t in reg["temas"] if t["id"] == tema_id), None))["quando"]:
        raise ValueError("Este vídeo já está programado no YouTube: mude a data pelo Studio.")
    if x.get("data_fixa"):  # data especial: muda so o dia dele, no mesmo horario
        return editar(canal, tema_id, data + x["quando"][10:], "manter")
    return _encaixar(canal, ler(canal), reg, v, tema_id, date.fromisoformat(data))


# ---------------- editar o dia e o horario de UM video (14/12/2026, usuario) ----------------
def plano(canal, ident, quando):
    """O que acontece se o video (tema, ou video ja programado) for para este dia e horario. So calcula, nao grava.
    So ele muda. Se ja houver outro video na data, a pessoa escolhe: cancelar, manter os 2 ou realocar a agenda para a frente."""
    import producao
    try:
        q = datetime.fromisoformat(str(quando)[:16])
    except ValueError:
        raise ValueError("Escolha o dia e o horário.")
    if q <= datetime.now():
        raise ValueError("Esse dia e horário já passaram. Escolha um que ainda vai chegar.")
    d, reg, v = ler(canal), temas.ler(canal), visao(canal)
    x = next((i for i in v["itens"] + v["sem_data"] if not i.get("corte") and ident == (i.get("video") if i.get("youtube") else i.get("tema_id"))), None)
    if not x:
        raise ValueError("Este vídeo não está mais na agenda, ou já foi programado no YouTube. Abra a Agenda de novo.")
    if not x.get("youtube"):
        p = producao.postagem(next((t.get("pasta") for t in reg["temas"] if t["id"] == ident), None))
        if p["longo"] or p["short"]:
            raise ValueError("Este vídeo já foi enviado ao YouTube e ainda falta programar. Termine a postagem dele antes de mudar a data.")
    outros = [i for i in v["itens"] if i is not x and not i.get("corte") and i["formato"] == x["formato"]]
    conf = [i for i in outros if i["quando"][:10] == q.strftime("%Y-%m-%d")]
    realoca = x["formato"] == v["principal"]
    return {"x": x, "q": q, "v": v, "conflitos": conf, "pode_realocar": realoca,
            "mudam": _realocar(d, outros, conf, q) if conf and realoca else []}


def _realocar(d, outros, conf, q):
    """Os videos desta data para a frente passam para as vagas seguintes do ritmo, na mesma ordem. Quem ja esta depois de
    um espaco livre nao precisa sair do lugar. Devolve [(item, nova data)]."""
    vagas = [dt for dt, f in _slots(d, datetime.combine(q.date(), datetime.min.time()) - timedelta(minutes=1), q + timedelta(days=400))
             if f == outros[0]["formato"]]

    def tirar(quando):
        dia = [s for s in vagas if s.date() == quando.date()]
        if dia:
            vagas.remove(min(dia, key=lambda s: abs(s - quando)))
    tirar(q)
    juntos = set(d.get("juntos") or [])
    dt_ = lambda i: datetime.fromisoformat(i["quando"])
    for i in outros:  # data escolhida pela pessoa em outro dia: fica e gasta a vaga dela
        if i.get("data_fixa") and i not in conf and i["tema_id"] not in juntos:
            tirar(dt_(i))
    fila = sorted(conf + [i for i in outros if dt_(i).date() > q.date() and not i.get("data_fixa")], key=dt_)
    n, mudam = 0, []
    for i in fila:
        a = dt_(i)
        dia = [k for k, s in enumerate(vagas) if s.date() == a.date()]
        dele = min(dia, key=lambda k: abs(vagas[k] - a)) if dia else None
        if dele is not None and dele >= n:
            n = dele + 1
            continue
        if dele is None and a.date() > q.date() and (not n or a > vagas[n - 1]):  # dia fora do ritmo e livre
            while n < len(vagas) and vagas[n] <= a:
                n += 1
            continue
        while n < len(vagas) and vagas[n] <= a:
            n += 1
        if n >= len(vagas):
            raise ValueError("O ritmo do canal não tem horários suficientes para realocar a agenda.")
        mudam.append((i, vagas[n]))
        n += 1
    return mudam


def gravar_plano(canal, p, modo=None, extras=None):
    """Grava o que a pessoa escolheu. extras = {video do YouTube: nova data} (inclui os Shorts ligados)."""
    d, reg, v, x, q = ler(canal), temas.ler(canal), p["v"], p["x"], p["q"]
    mudam = p["mudam"] if modo == "realocar" else []
    por_t = {t["id"]: t for t in reg["temas"]}
    eu = [i for i in (x.get("video"), x.get("tema_id")) if i]
    d["juntos"] = [i for i in d.get("juntos") or [] if i not in eu] + (eu if p["conflitos"] and modo != "realocar" else [])
    if x.get("quando"):  # a vaga que ele larga fica vazia: ninguem sobe por causa desta mudanca
        a = datetime.fromisoformat(x["quando"])
        dia = [datetime.combine(a.date(), datetime.strptime(h, "%H:%M").time()) for h, f in _horarios_do_dia(d, a.date()) if f == x["formato"]]
        if dia and x["formato"] == v["principal"]:
            d["puladas"] = (d.get("puladas") or []) + [min(dia, key=lambda s: abs(s - a)).isoformat(timespec="minutes")]
    for i, para in [(x, q)] + mudam:
        i["quando"] = para.isoformat(timespec="minutes")
        t = por_t.get(i.get("tema_id"))
        if i.get("youtube") or not t:
            continue
        if i is x:
            t["data_fixa"], i["data_fixa"] = i["quando"], True
        else:
            t.pop("data_fixa", None), i.pop("data_fixa", None)
        if t.get("agendado_para"):
            t["agendado_para"] = i["quando"]  # a ordem dos envios e o ano seguem a data nova
    if x in v["sem_data"]:
        v["sem_data"].remove(x)
        v["itens"].append(x)
    novos = {**{i["video"]: i["quando"] for i in v["itens"] if i.get("youtube")}, **(extras or {})}
    for y in d["youtube"]:
        y["quando"] = novos.get(y["id"]) or y["quando"]
    return _segurar(canal, d, reg, v)


def _segurar(canal, d, reg, v):
    """Grava as datas como estao em v: ninguem mais se mexe, nem com o Automatico ligado."""
    d = _fixar_tudo(canal, d, v)
    especiais = {i["tema_id"] for i in v["itens"] if i.get("data_fixa")}
    agora = datetime.now()
    fila = sorted((i for i in d["itens"] if i["tema_id"] not in especiais and _dt(i) >= agora), key=_dt)
    for i in d["itens"]:
        i.pop("manual", None)
    if fila and d["automatico"]:
        cheia = _ocupadas(d, reg, v["principal"], v["principal"])
        pul = set(d.get("puladas") or [])
        prim = next((dt for dt, f in _slots(d, agora, agora + timedelta(days=370))
                     if f == v["principal"] and not cheia(dt) and dt.isoformat(timespec="minutes") not in pul), None)
        if prim and prim < _dt(fila[0]):
            fila[0]["manual"] = True  # segura o comeco da fila
    return _guardar_ordem(canal, d, reg)


def editar(canal, tema_id, quando, modo=None):
    """A pessoa escolheu o dia e o horario exatos de um video que ainda nao foi para o YouTube. quando vazio = volta ao ritmo."""
    if quando:
        p = plano(canal, tema_id, quando)
        if p["x"].get("quando") == p["q"].isoformat(timespec="minutes"):
            return visao(canal)
        return gravar_plano(canal, p, modo)
    d, reg, v = ler(canal), temas.ler(canal), visao(canal)
    x = next((i for i in v["itens"] if i.get("tema_id") == tema_id and i.get("data_fixa")), None)
    if not x:
        return v
    a = datetime.fromisoformat(x["quando"])
    next(t for t in reg["temas"] if t["id"] == tema_id).pop("data_fixa", None)
    x.pop("data_fixa")
    d["juntos"] = [i for i in d.get("juntos") or [] if i != tema_id]
    cheia = _ocupadas(d, reg, v["principal"], v["principal"])
    usados = {i["quando"] for i in v["itens"] if i is not x and not i.get("youtube") and not i.get("corte")}
    fim, pul = max(usados, default=""), set(d.get("puladas") or [])
    livres = [dt for dt, f in _slots(d, datetime.now(), datetime.now() + timedelta(days=370)) if f == v["principal"] and not cheia(dt)
              and dt.isoformat(timespec="minutes") not in usados and (dt.isoformat(timespec="minutes") in pul or dt.isoformat(timespec="minutes") > fim)]
    if not livres:
        raise ValueError("Não há horário livre no ritmo do canal para ele voltar.")
    x["quando"] = min(livres, key=lambda dt: abs(dt - a)).isoformat(timespec="minutes")  # a vaga livre mais perto; ninguem mais muda
    return _segurar(canal, d, reg, v)


def primeira_vaga(canal):
    """A proxima vaga do ritmo que nao e de video programado no YouTube (pode estar com um tema so planejado)."""
    vagas = _moveis(canal, ler(canal), temas.ler(canal), visao(canal))[1]
    return vagas[0] if vagas else None


def atrasados_de_ontem(canal):
    """Temas que deviam ter ido ao ar em outro dia e nao foram (o de hoje ainda segue a regra dos 30 min)."""
    hoje = datetime.now().strftime("%Y-%m-%d")
    return [x["tema_id"] for x in visao(canal)["itens"] if x.get("atrasado") and x["quando"][:10] < hoje]


def andar_atrasados(canal):
    """14/12/2026, usuario: virou o dia e o video nao foi ao ar = ele vai para a proxima vaga e a agenda TODA anda para a
    frente, cada video numa vaga, so nos dias e horarios do ritmo do canal. Vale com o Automatico ligado ou desligado.
    Nunca puxa ninguem para tras. Devolve [(titulo, de, para)] do que mudou."""
    d, reg, v = ler(canal), temas.ler(canal), visao(canal)
    agora = datetime.now().replace(second=0, microsecond=0)
    livres, vagas = _moveis(canal, d, reg, v, 400)
    quando = {x["tema_id"]: datetime.fromisoformat(x["quando"]) for x in livres if x.get("quando")}
    ordem = sorted(quando, key=quando.get)
    velhos = [i for i in ordem if quando[i].date() < agora.date()]
    if not velhos:
        return []
    novo, n = {}, 0
    for i in velhos + [i for i in ordem if quando[i] >= agora]:
        while n < len(vagas) and vagas[n] < quando[i]:
            n += 1
        if n >= len(vagas):
            return []  # o ritmo nao tem vaga para todos: nao mexe
        novo[i], n = vagas[n], n + 1
    d = _fixar_tudo(canal, d, v)
    for it in d["itens"]:
        if it["tema_id"] in novo:
            _put(it, novo[it["tema_id"]])
    _guardar_ordem(canal, d, reg)
    nome = {t["id"]: t["titulo"] for t in reg["temas"]}
    return [(nome[i], quando[i], q) for i, q in novo.items() if q != quando[i]]


def comeco(canal):
    """Dia e hora do primeiro tema da fila (None = fila vazia)."""
    agora = datetime.now().isoformat(timespec="minutes")
    return min((x["quando"] for x in visao(canal)["itens"] if not x.get("youtube") and not x.get("corte") and x["quando"] >= agora),
               default=None)


def fechar_buracos(canal, inicio=None):
    """Saiu ou voltou um tema: os outros se encaixam, na mesma ordem, a partir do comeco que a fila tinha."""
    return _encaixar(canal, ler(canal), temas.ler(canal), visao(canal), inicio=inicio)


def _encaixar(canal, d, reg, v, tema_id=None, dia=None, inicio=None):
    """Tema atrasado (a hora passou e nao foi feito) fica onde esta ate a pessoa mexer nele ou soltar outro no dia dele."""
    agora = datetime.now().replace(second=0, microsecond=0)
    livres, vagas = _moveis(canal, d, reg, v)
    quando = {x["tema_id"]: datetime.fromisoformat(x["quando"]) for x in livres if x.get("quando")}
    fila = sorted((i for i, q in quando.items() if i != tema_id and (q >= agora or q.date() == dia)), key=quando.get)
    futuros = sorted(q for i, q in quando.items() if q >= agora)
    ini = datetime.fromisoformat(inicio) if inicio else futuros[0] if futuros else agora
    s = next((n for n, q in enumerate(vagas) if q >= ini), 0)  # a vaga onde a fila comeca hoje
    if tema_id:
        do_dia = [n for n, q in enumerate(vagas) if q.date() == dia]
        mesma_hora = [n for n in do_dia if vagas[n].time() == quando[tema_id].time()]
        lugar = (mesma_hora or do_dia or [sum(1 for q in vagas if q.date() < dia)])[0]
        lugar = min(lugar, len(vagas) - len(fila) - 1)
        primeiro = not fila or (quando[tema_id] >= agora and quando[tema_id] == futuros[0])
        if primeiro or lugar < s:  # puxa a fila inteira
            s, pos = lugar, 0
        else:
            pos = lugar - s  # depois do fim da fila = ultimo lugar
        fila.insert(pos, tema_id)
    d = _fixar_tudo(canal, d, v)
    d["puladas"] = []  # arrastou ou tirou um tema: a fila se encaixa sem buracos
    por = {i["tema_id"]: i for i in d["itens"]}
    for i, q in zip(fila, vagas[s:]):
        _put(por[i], q)
    for i in d["itens"]:
        i.pop("manual", None)
    if fila and s and d["automatico"]:
        por[fila[0]]["manual"] = True  # com o Automatico ligado, e este que segura o comeco da fila
    return _guardar_ordem(canal, d, reg)


def _guardar_ordem(canal, d, reg):
    # a lista de temas segue a nova ordem das datas (so trocam de lugar entre si os temas que estao na agenda)
    pos = {i["tema_id"]: _dt(i) for i in d["itens"]}
    usadas = {q.isoformat(timespec="minutes") for q in pos.values()} | {datetime.now().isoformat(timespec="minutes")}
    d["puladas"] = sorted(p for p in set(d.get("puladas") or []) if p not in usadas and p > datetime.now().isoformat(timespec="minutes"))
    ordem = iter(sorted((t for t in reg["temas"] if t["id"] in pos), key=lambda t: pos[t["id"]]))
    reg["temas"] = [next(ordem) if t["id"] in pos else t for t in reg["temas"]]
    temas.gravar(canal, reg)
    gravar(canal, d)
    temas.atualizar_ano(canal)  # mudou de um lado para o outro da virada: o ano do titulo acompanha
    return visao(canal)


# ---------------- a IA organiza quando a pessoa pede (13/12/2026, usuario) ----------------
def _moveis(canal, d, reg, v, sobra=25):
    """Temas que a pessoa poderia arrastar, na ordem da agenda (os sem data no fim), e os horarios livres do ritmo."""
    import producao
    agora = datetime.now().replace(second=0, microsecond=0)
    pasta = {t["id"]: t.get("pasta") for t in reg["temas"]}
    itens = [x for x in v["itens"] if not x.get("youtube") and not x.get("corte")] + v["sem_data"]
    presos = [x for x in itens if x.get("data_fixa") or producao.postagem(pasta.get(x["tema_id"]))["quando"]]
    livres = [x for x in itens if x not in presos]
    cheia = _ocupadas(d, reg, v["principal"], v["principal"])
    vagas = []
    for dt, fm in _slots(d, agora, agora + timedelta(days=370)):
        if fm == v["principal"] and not cheia(dt):
            vagas.append(dt)
            if len(vagas) >= len(livres) + sobra:
                break
    return livres, vagas


def pedir_ia(canal, pedido):
    """A pessoa escreve como quer a agenda e a IA devolve uma PROPOSTA (nada e gravado: ver aplicar)."""
    import ia
    pedido = " ".join(str(pedido or "").split())[:1500]
    if not pedido:
        raise ValueError("Escreva como você quer que a agenda fique.")
    d, reg, v = ler(canal), temas.ler(canal), visao(canal)
    livres, vagas = _moveis(canal, d, reg, v)
    if not livres or not vagas:
        raise ValueError("Não há temas ou horários livres na agenda para organizar.")
    nd = lambda dt: f"{DIAS[dt.weekday()]} {dt.strftime('%d/%m/%Y %H:%M')}"
    sit = {"produzindo": " (em produção)", "produzido": " (vídeo pronto)"}
    tx = "\n".join(f"T{n}: {x['titulo']} | hoje em: {nd(datetime.fromisoformat(x['quando'])) if x.get('quando') else 'sem data'}"
                   f"{sit.get(x.get('situacao'), '')}" for n, x in enumerate(livres, 1))
    r = ia.chat_json(f"""Você organiza a agenda de postagem de um canal do YouTube. Hoje é {nd(datetime.now())}.
PEDIDO DA PESSOA: {pedido}

TEMAS:
{tx}

VAGAS (únicos dias e horários em que se pode postar, 1 tema por vaga):
{chr(10).join(f"V{n}: {nd(x)}" for n, x in enumerate(vagas, 1))}

Regras: atenda ao pedido e mude só o que ele exige; cada tema fica em exatamente 1 vaga e cada vaga recebe no máximo 1 tema;
use as primeiras vagas, sem deixar nenhuma vazia no meio; nunca invente vaga nem tema. Se o pedido não puder ser atendido
com estas vagas (ex.: outro dia ou horário), diga isso na resposta e deixe os temas onde estão.
Responda só JSON: {{"agenda": [{{"tema": "T1", "vaga": "V1"}}], "resposta": "1 ou 2 frases simples em português dizendo o que mudou"}}""") or {}
    num = lambda s, letra: int(m.group(1)) if (m := re.fullmatch(letra + r"?(\d+)", str(s).strip().upper())) else 0
    novo, usadas = {}, set()
    for x in (r.get("agenda") if isinstance(r.get("agenda"), list) else []):
        if not isinstance(x, dict):
            continue
        a, b = num(x.get("tema"), "T"), num(x.get("vaga"), "V")
        if 1 <= a <= len(livres) and 1 <= b <= len(vagas) and b not in usadas and livres[a - 1]["tema_id"] not in novo:
            novo[livres[a - 1]["tema_id"]] = vagas[b - 1]
            usadas.add(b)
    if not novo:
        raise ValueError(str(r.get("resposta") or "A IA não devolveu uma agenda. Tente escrever o pedido de outro jeito.")[:400])
    for x in livres:  # tema que a IA esqueceu: fica onde esta; se a vaga foi usada, vai para a proxima livre
        if x["tema_id"] not in novo:
            q = datetime.fromisoformat(x["quando"]) if x.get("quando") else None
            livre = [dt for dt in vagas if dt not in novo.values()]
            dt = q if q in livre else next((y for y in livre if not q or y > q), livre[0] if livre else None)
            if dt:
                novo[x["tema_id"]] = dt
    novo = dict(zip(sorted(novo, key=novo.get), vagas[vagas.index(min(novo.values())):]))  # a agenda nunca fica com buraco: vale a ordem que a IA escolheu
    iso = lambda dt: dt.isoformat(timespec="minutes")
    mud = [{"tema_id": x["tema_id"], "titulo": x["titulo"], "de": x.get("quando"), "para": iso(novo[x["tema_id"]])}
           for x in livres if x["tema_id"] in novo and x.get("quando") != iso(novo[x["tema_id"]])]
    return {"resposta": str(r.get("resposta") or "")[:600], "mudancas": sorted(mud, key=lambda m: m["para"])}


def aplicar(canal, mudancas):
    """Grava a proposta que a pessoa aprovou. Se a agenda mudou no meio do caminho, nao grava nada."""
    d, reg, v = ler(canal), temas.ler(canal), visao(canal)
    livres, vagas = _moveis(canal, d, reg, v)
    atual = {x["tema_id"]: x.get("quando") for x in livres}
    novo = {m["tema_id"]: datetime.fromisoformat(m["para"]) for m in mudancas}
    final = [novo.get(i) or (q and datetime.fromisoformat(q)) for i, q in atual.items()]
    final = [x for x in final if x]
    if not novo or any(m["tema_id"] not in atual or atual[m["tema_id"]] != m.get("de") for m in mudancas) \
            or any(x not in vagas for x in novo.values()) or len(set(final)) != len(final):
        raise ValueError("A agenda mudou depois desta proposta. Peça de novo para a IA.")
    d = _fixar_tudo(canal, d, v)
    por = {i["tema_id"]: i for i in d["itens"]}
    for tid, dt in novo.items():
        if tid not in por:
            por[tid] = {"id": secrets.token_hex(4), "tema_id": tid, "formato": v["principal"]}
            d["itens"].append(por[tid])
        _put(por[tid], dt)
    for i in d["itens"]:
        i.pop("manual", None)
    if d["automatico"]:
        pr = min(novo, key=novo.get)
        if novo[pr] != vagas[0] and all(_dt(i) >= novo[pr] for i in d["itens"] if i["tema_id"] in atual):
            por[pr]["manual"] = True
    return _guardar_ordem(canal, d, reg)


def config(canal, mud):
    d = ler(canal)
    if "automatico" in mud:
        if not mud["automatico"] and d["automatico"]:
            d = _fixar_tudo(canal, d, visao(canal))  # desligou: cada tema fica na data que estava
        d["automatico"] = bool(mud["automatico"])
        if d["automatico"]:
            for it in d["itens"]:
                it.pop("manual", None)
    if "usar" in mud:
        if mud["usar"] == "modelo" and not ((d.get("ritmo") or {}).get("longos") or (d.get("ritmo") or {}).get("shorts")):
            raise ValueError("O ritmo do canal modelo ainda não foi lido para este canal.")
        d["usar"] = "meu" if mud["usar"] == "meu" else "modelo"
    if "meu_ritmo" in mud:
        m = mud["meu_ritmo"]
        semana = m.get("modo") == "semana"
        hs = []
        for h in m.get("horarios") or []:
            x = {"hora": h["hora"], "formato": "short" if h.get("formato") == "short" else "longo"}
            if semana:
                x["dias"] = sorted({int(i) for i in _dias_do_horario(m, h) if 0 <= int(i) <= 6})
                if not x["dias"]:
                    raise ValueError(f"Marque pelo menos um dia no horário das {h['hora']}.")
            hs.append(x)
        if not hs:
            raise ValueError("Coloque pelo menos um horário.")
        for i, a in enumerate(hs):
            for b in hs[i + 1:]:
                junto = set(a.get("dias", range(7))) & set(b.get("dias", range(7)))
                if a["hora"] == b["hora"] and junto:
                    raise ValueError(f"Dois vídeos no mesmo horário ({a['hora']}, {DIAS[min(junto)]}): mude um deles.")
        for h in hs:
            datetime.strptime(h["hora"], "%H:%M")
        dias = sorted({i for h in hs for i in h.get("dias", [])})
        d["meu_ritmo"] = {"modo": "semana" if m.get("modo") == "semana" else "dia", "dias": dias or list(range(7)), "horarios": hs}
        d["meu_definido"] = True
        d["usar"] = "meu"
    if mud.get("usar") or mud.get("meu_ritmo") or mud.get("automatico"):
        d["puladas"] = []
        # trocou o ritmo: os temas sem data marcada a mao vao para os novos horarios, na mesma ordem
        for it in d["itens"]:
            it.pop("manual", None), it.pop("data", None), it.pop("hora", None)
    gravar(canal, d)
    return visao(canal)


def guardar_youtube(canal, videos):
    d = ler(canal)
    velhos = {v["id"]: v.get("tema_id") for v in d["youtube"]}
    for v in videos:
        if velhos.get(v["id"]):
            v["tema_id"] = velhos[v["id"]]
    d["youtube"] = videos
    d["youtube_lido_em"] = datetime.now().strftime("%d/%m/%Y %H:%M")
    gravar(canal, d)
