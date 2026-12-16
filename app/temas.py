"""TEMAS do canal ativo (Fase 3). Lista oficial em <pasta do canal>\\03_Temas\\temas.json — mesmo formato do Radar
(id, titulo, situacao, campeao, ...), para o Radar e o Thumbs continuarem lendo.

Situacoes: sugerido, produzindo, produzido (video final pronto, ainda nao postado), publicado, descartado. Nunca repete: titulo igual ou parecido (>= 80%) com um ja
registrado nao entra (volta em "repetidos"). Nada e apagado: descartar so muda a situacao.
"""
import os
import re
import secrets
import time
import unicodedata

import canais
import pastas

SITUACOES = ("sugerido", "produzindo", "produzido", "publicado", "descartado")


def _arq(canal):
    p = canais.pasta_do_canal(canal)
    if not p:
        raise ValueError("Este canal não tem a pasta de trabalho.")
    return os.path.join(pastas.sub(p, "temas"), "temas.json")


def ler(canal):
    d = canais.ler_json(_arq(canal))
    d.setdefault("canal", canal)
    d.setdefault("temas", [])
    d.setdefault("campeoes_usados", [])
    vistas = {}
    for t in d["temas"]:
        # 12/12/2026: o Radar anota em "pasta" a MODELAGEM (a mesma para todos os temas). Usada como pasta do tema, um tema
        # gravava por cima do outro e as letras nao eram achadas. O tema ganha a pasta propria quando entra em producao.
        p = t.get("pasta")
        if p and p not in vistas:
            vistas[p] = os.path.basename(os.path.dirname(p)) in (pastas.NOVO["identidade"], pastas.ANTIGO["identidade"]) \
                or os.path.isfile(os.path.join(p, "identidade.json"))
        if p and vistas[p]:
            t["pasta_modelagem"], t["pasta"] = p, ""
    return d


TRAVA = __import__("threading").RLock()  # ler + mudar + gravar a lista de uma vez so (montagem e adiantamento juntos)


def gravar(canal, d):
    """Todo tema ativo que passa por aqui ja sai com a pasta e as 6 subpastas (12/12/2026, usuario): e a regra unica de
    todos os canais, seja qual for a tela ou o app que criou o tema."""
    import producao
    producao.preparar_pastas(canal, d)
    canais.gravar_json(_arq(canal), d)
    return d


def postagem_de(canal):
    """{tema_id: data planejada da postagem} pela agenda; {} se a agenda nao abrir."""
    try:
        import agenda
        its = [x for x in agenda.visao(canal)["itens"] if x.get("tema_id") and x.get("quando") and not x.get("corte")]
        return {x["tema_id"]: x["quando"] for x in sorted(its, key=lambda x: x.get("formato") == "longo")}  # o longo manda
    except Exception:
        return {}


def atualizar_ano(canal):
    """Virou o ano (ou o tema vai ao ar no ano que vem): titulos da fila feitos pela modelagem trocam o ano vencido.
    Titulo escrito pela pessoa nao muda. Tema com capa pronta nao muda (a imagem ja tem o ano escrito): so avisa no Log."""
    import ano
    import diario
    d = ler(canal)
    vivos = [t for t in d["temas"] if t.get("situacao") in ("sugerido", "produzindo") and not t.get("titulo_manual")
             and t.get("origem") not in ("manual", "teste") and any(ano.tem(t.get(k)) for k in CAMPOS_ANO)]
    if not vivos:
        return 0
    import producao
    datas, n, aviso, adiantados = postagem_de(canal), 0, False, {}
    for t in vivos:
        quando = ano.ref(datas.get(t["id"]), t["titulo"], t.get("formato_serie"), canais.ficha(canal).get("nome"))
        if quando and quando != ano.MANTER:  # voltou para antes da virada: o ano que o app tinha adiantado volta tambem
            a = ano.alvo(quando)
            for k in CAMPOS_ANO:
                if isinstance(t.get(k), str) and str(a) not in t[k] and str(a + 1) in t[k]:
                    adiantados.setdefault(t["id"], {})[k] = t[k].replace(str(a + 1), str(a))
        novo = {k: adiantados.get(t["id"], {}).get(k) or ano.corrigir(t[k], quando) for k in CAMPOS_ANO if isinstance(t.get(k), str)}
        if all(t[k] == v for k, v in novo.items()):
            continue
        if t.get("pasta") and os.path.isdir(t["pasta"]) and producao._arqs(t["pasta"], "capa", producao.EXT_IMG):
            if not t.get("aviso_ano"):
                t["aviso_ano"] = aviso = True
                diario.anotar("ATENÇÃO: este tema vai ao ar em outro ano e a capa já está pronta. Confira o ano escrito na capa e no título.", t["id"])
            continue
        t.update(novo)
        n += 1
    if n:
        diario.anotar(f"Ano atualizado no título de {n} tema(s) da fila.")
    if n or aviso:
        gravar(canal, d)
    return n


CAMPOS_ANO = ("titulo", "titulo_short", "frase_capa", "frase_capa_short")


def garantir_pastas(canal):
    """Ao abrir o canal: temas que vieram de fora (Radar) ou de versao antiga tambem ganham a pasta. Quantos mudaram."""
    import producao
    d = ler(canal)
    n = producao.preparar_pastas(canal, d)
    if n:
        canais.gravar_json(_arq(canal), d)
    return n


def _norm(t):
    t = unicodedata.normalize("NFD", (t or "").lower()).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def _comum(a, b):
    """Letras em comum pelo metodo de Ratcliff/Obershelp (o mesmo do difflib, que nao vem no app instalado 1.0.0)."""
    if not a or not b:
        return 0
    k = i0 = j0 = 0
    ant = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = ant[j - 1] + 1
                if cur[j] > k:
                    k, i0, j0 = cur[j], i, j
        ant = cur
    if not k:
        return 0
    return k + _comum(a[:i0 - k], b[:j0 - k]) + _comum(a[i0:], b[j0:])


def parecido(a, b):
    a, b = _norm(a), _norm(b)
    return 2.0 * _comum(a, b) / (len(a) + len(b)) if a or b else 1.0


def repetido(a, b):
    """Igual (sem acento/pontuacao) sempre conta. Parecido (>= 80%) so conta em titulos de 4+ palavras:
    em titulos curtos ("Tema A" x "Tema B") uma letra muda tudo, entao exige 95%."""
    na, nb = _norm(a), _norm(b)
    if na == nb:
        return True
    curto = min(len(na.split()), len(nb.split())) < 4
    return parecido(a, b) >= (0.95 if curto else 0.8)


def adicionar(canal, titulos, origem="manual"):
    d = ler(canal)
    ja = [t["titulo"] for t in d["temas"] if t.get("situacao") != "descartado"]
    ja += [t["video"]["titulo"] for t in d["temas"] if (t.get("video") or {}).get("titulo")]  # o titulo do YouTube pode ser outro
    lote = max([t.get("lote", 0) for t in d["temas"]] or [0]) + 1
    novos, rep = [], []
    for tit in titulos or []:
        tit = " ".join((tit or "").split())[:200]
        if not tit:
            continue
        par = next((x for x in ja if repetido(tit, x)), None)
        if par:
            rep.append({"titulo": tit, "parecido_com": par})
            continue
        item = {"id": secrets.token_hex(4), "titulo": tit, "lote": lote, "situacao": "sugerido",
                "sugerido_em": time.strftime("%d/%m/%Y"), "origem": origem, "campeao": None}
        d["temas"].append(item)
        ja.append(tit)
        novos.append(item)
    gravar(canal, d)
    return {"adicionados": novos, "repetidos": rep}


def aprovar(canal, ids):
    """Tema sugerido pela IA so entra na agenda depois de aprovado pelo usuario."""
    d = ler(canal)
    for t in d["temas"]:
        if t["id"] in ids and t.pop("pendente", None):
            t["aprovado_em"] = time.strftime("%d/%m/%Y")
    gravar(canal, d)
    return d


def pendentes(canal):
    return [t for t in ler(canal)["temas"] if t.get("pendente") and t.get("situacao") == "sugerido"]


def mudar(canal, tid, situacao=None, titulo=None):
    d = ler(canal)
    t = next((x for x in d["temas"] if x["id"] == tid), None)
    if not t:
        raise ValueError("Tema não encontrado.")
    if situacao:
        if situacao not in SITUACOES:
            raise ValueError("Situação inválida.")
        t["situacao"] = situacao
        t[situacao + "_em"] = time.strftime("%d/%m/%Y")
    if titulo is not None:
        titulo = " ".join(titulo.split())[:200]
        if not titulo:
            raise ValueError("O título não pode ficar vazio.")
        t["titulo_manual"] = True  # o que a pessoa escreveu o app nao troca (ano)
        outros = [x["titulo"] for x in d["temas"] if x["id"] != tid and x.get("situacao") != "descartado"]
        par = next((x for x in outros if repetido(titulo, x)), None)
        if par:
            raise ValueError(f"Esse título é parecido demais com um tema que já existe: \"{par}\".")
        t["titulo"] = titulo
    gravar(canal, d)
    return t


def ordem(canal, ids):
    """Nova ordem dos temas ainda nao produzidos (a agenda segue esta ordem)."""
    d = ler(canal)
    pos = {i: n for n, i in enumerate(ids)}
    d["temas"].sort(key=lambda t: pos.get(t["id"], 10 ** 6))
    gravar(canal, d)
    return d


REGRA_TEMAS = """REGRA DOS TEMAS ({n} temas, um para cada campeão da lista, na ordem dos mais vistos): MODELAGEM 90% —
mesma fórmula do título campeão: mesma estrutura de frase, mesmo pedido/promessa, mesmas palavras-chave fortes,
mesmo tamanho, mesmo uso de MAIÚSCULAS, emoji e "|" quando o campeão usar; troque só uns 10% (um detalhe, um sinônimo,
a ordem). Nada genérico e nada idêntico ao original."""


import idioma as _idioma  # noqa: E402

IDIOMAS = {("pt-BR" if k == "pt" else k): v for k, v in _idioma.NOMES.items()}


def proximos(canal, mod, campeoes, n=10, idioma="pt-BR"):
    """Cria os proximos temas modelando SO campeoes do modelo ainda nao usados, sem repetir (copia da regra do Radar)."""
    import ia
    ia.exigir("texto")
    import ano
    d = ler(canal)
    titulos = [t["titulo"] for t in d["temas"] if t.get("situacao") != "descartado"]
    titulos += [t["video"]["titulo"] for t in d["temas"] if (t.get("video") or {}).get("titulo")]  # o titulo do YouTube pode ser outro
    vistos, camp = set(d["campeoes_usados"]), []
    for o in campeoes:
        if o["id"] not in vistos and not any(parecido(o["titulo"], x) >= 0.85 for x in titulos):
            vistos.add(o["id"])
            camp.append(o)
    camp = camp[:n]
    if not camp:
        raise ValueError("O canal modelo não tem vídeo campeão novo que ainda não foi usado. Espere ele publicar ou escolha outro modelo.")
    lst = "\n".join(f"[{i + 1}] {o['views']} views · {o['dias']} dias · {o['titulo']}" for i, o in enumerate(camp))
    ja = "\n".join("- " + x for x in titulos[-120:]) or "(nenhum)"
    texto = f"""Canal MODELO: {mod.get('nome')}. Vídeos campeões que AINDA NÃO foram modelados (numerados):
{lst}

Títulos que o meu canal JÁ usou (NÃO repita nem faça parecido):
{ja}

{REGRA_TEMAS.format(n=len(camp))}
{ano.regra()}
IDIOMA: escreva TODOS os títulos em {IDIOMAS.get(idioma, idioma)}, naturais para quem fala esse idioma (adapte a fórmula do campeão para esse idioma; não deixe nada no idioma do modelo se for outro).
Para cada tema crie também "titulo_short": o título do SHORT (corte de ~1 min do mesmo vídeo), DIFERENTE do título do longo, curto e chamativo, no mesmo idioma.
Responda SOMENTE em JSON: {{"temas":[{{"titulo":"título pronto do vídeo","titulo_short":"título do Short","modelado_de":número [n] do campeão}}]}}"""
    r = ia.chat_json([{"type": "text", "text": texto}])
    d = ler(canal)
    lote = max([t.get("lote", 0) for t in d["temas"]] or [0]) + 1
    novos = []
    for t in r.get("temas") or []:
        tit = ano.corrigir(" ".join(str((t or {}).get("titulo") or "").split())[:200]) if isinstance(t, dict) else ""
        if not tit or any(repetido(tit, x) for x in titulos):
            continue
        try:
            c = camp[int(t.get("modelado_de")) - 1]
        except (TypeError, ValueError, IndexError):
            c = None
        item = {"id": secrets.token_hex(4), "titulo": tit, "lote": lote, "situacao": "sugerido", "sugerido_em": time.strftime("%d/%m/%Y"),
                "origem": "campeao", "campeao": {k: c[k] for k in ("id", "titulo", "views")} if c else None,
                "modelo": {"id": mod.get("id"), "nome": mod.get("nome")}, "pendente": True,
                "titulo_short": ano.corrigir(" ".join(str(t.get("titulo_short") or "").split())[:100]) or None}
        d["temas"].append(item)
        titulos.append(tit)
        novos.append(item)
        if c and c["id"] not in d["campeoes_usados"]:
            d["campeoes_usados"].append(c["id"])
    gravar(canal, d)
    return novos


def criar_titulos_short(canal, idioma="pt-BR"):
    """Temas da fila sem titulo de Short: a IA cria um titulo proprio para cada Short (diferente do longo)."""
    import ia
    d = ler(canal)
    falta = [t for t in d["temas"] if t.get("situacao") in ("sugerido", "produzindo")
             and (not t.get("titulo_short") or _idioma.errado(t["titulo_short"], idioma, 2))]
    if not falta:
        return 0
    ia.exigir("texto")
    lst = "\n".join(f"[{i + 1}] {t['titulo']}" for i, t in enumerate(falta[:30]))
    r = ia.chat_json([{"type": "text", "text": f"""Cada vídeo longo abaixo vai ter um SHORT (corte de ~1 min do mesmo vídeo).
Crie para cada um o título do Short: DIFERENTE do título do longo (não repita a frase), curto e chamativo, mesmo assunto,
em {IDIOMAS.get(idioma, idioma)}.
{lst}
Responda SOMENTE em JSON: {{"shorts":[{{"n":1,"titulo_short":"..."}}]}}"""}])
    n = 0
    for s in r.get("shorts") or []:
        try:
            t = falta[int(s.get("n")) - 1]
        except (TypeError, ValueError, IndexError):
            continue
        tit = __import__("ano").corrigir(" ".join(str(s.get("titulo_short") or "").split())[:100])
        if tit and not repetido(tit, t["titulo"]):
            t["titulo_short"] = tit
            n += 1
    gravar(canal, d)
    return n


def mudar_short(canal, tid, titulo):
    d = ler(canal)
    t = next((x for x in d["temas"] if x["id"] == tid), None)
    if not t:
        raise ValueError("Tema não encontrado.")
    t["titulo_short"] = " ".join((titulo or "").split())[:100] or None
    t["titulo_manual"] = True
    gravar(canal, d)
    return t


def refazer_pendentes(canal):
    """Sugestoes ainda nao aprovadas saem (ficam guardadas como descartadas) e os campeoes delas ficam livres de novo."""
    d = ler(canal)
    livres = set()
    for t in d["temas"]:
        if t.get("pendente") and t.get("situacao") == "sugerido":
            t.pop("pendente", None)
            t.update({"situacao": "descartado", "descartado_em": time.strftime("%d/%m/%Y"), "motivo": "sugestão refeita"})
            livres.add((t.get("campeao") or {}).get("id"))
    d["campeoes_usados"] = [c for c in d["campeoes_usados"] if c not in livres]
    gravar(canal, d)
    return len(livres)


def importar_publicados(canal, videos):
    """Videos ja publicados no MEU canal: tema parecido vira 'publicado'; o resto entra como publicado (origem meu canal).
    Assim a lista de publicados mostra o que o canal ja tem e nenhum tema novo repete."""
    d = ler(canal)
    ligados = {(t.get("video") or {}).get("id") for t in d["temas"]}
    import producao
    for t in d["temas"]:  # enviado pelo app: ja tem dono, mesmo com outro titulo (producao.marcar_no_ar cuida da situacao)
        if t.get("situacao") in ("sugerido", "produzindo", "produzido"):
            ligados.add(producao.postagem(t.get("pasta"))["longo"])
    novos = ligou = 0
    for v in sorted(videos, key=lambda x: x["publicado"]):
        if v["id"] in ligados:
            continue
        vid = {"id": v["id"], "titulo": v["titulo"], "publicado": v["publicado"][:10], "views": v.get("views")}
        par = next((t for t in d["temas"] if t.get("situacao") in ("sugerido", "produzindo", "produzido") and parecido(t["titulo"], v["titulo"]) >= 0.8), None)
        if par:
            par.update({"situacao": "publicado", "publicado_em": time.strftime("%d/%m/%Y"), "video": vid})
            ligou += 1
        else:
            d["temas"].append({"id": secrets.token_hex(4), "titulo": v["titulo"], "situacao": "publicado", "origem": "meu canal",
                               "sugerido_em": time.strftime("%d/%m/%Y"), "publicado_em": vid["publicado"], "video": vid, "campeao": None})
            novos += 1
        ligados.add(v["id"])
    d["publicados_lidos_em"] = time.strftime("%d/%m/%Y %H:%M")
    gravar(canal, d)
    return {"novos": novos, "ligados": ligou}
