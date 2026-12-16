"""NUMEROS AO VIVO, VIDEOS POSTADOS e DESEMPENHO (10/12/2026, pedido do usuario; plano 4.4b/4.4c e Fase 5).

- Studio (so leitura, mesmo navegador e login do app, escondido): inscritos exatos, views em 48 h, views e horas dos
  ultimos 28 dias e as horas qualificadas. A API publica arredonda os inscritos e nao tem as horas.
- API do YouTube: lista dos videos publicos do canal, com views, curtidas e comentarios.
- YouTube Analytics (permissao so de leitura, pedida na aba Desempenho): horas, inscritos ganhos e retencao por video.
"""
import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta

import requests

import agenda
import canais
import pastas
import studio_dicas as S
import studio_robo as B
import temas

CADA_S = 180            # o Studio e relido a cada 3 min enquanto o app estiver na tela
QUALIF_CADA_S = 1800    # a pagina Ganhos muda devagar (o proprio YouTube avisa que leva dias)
LENDO = {}              # canal -> True enquanto le
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
_N = r"(\d[\d.,]*(?: mil| mi| bi)?)"


def _arq(canal):
    p = pastas.sub(canais.pasta_do_canal(canal), "desempenho")
    os.makedirs(p, exist_ok=True)
    return os.path.join(p, "studio.json")


def guardado(canal):
    return canais.ler_json(_arq(canal), {}) or {}


def _inteiro(x):
    return int(x.replace(".", ""))


def extrair(texto):
    """Tira os numeros do texto das paginas do Studio. So entra o que foi achado."""
    d = {}
    for chave, padrao, conv in (
            ("inscritos", r"(?:Total de inscritos|Inscritos atuais) (\d[\d.]*)(?![\d.,]| mil| mi)", _inteiro),
            ("views_48h", r"Visualizações em 48 horas (\d[\d.]*)(?![\d.,]| mil| mi)", _inteiro),
            ("views_28d", r"Últimos 28 dias Visualizações " + _N, str),
            ("horas_28d", r"Tempo de exibição \(horas\) " + _N, str),
            ("horas_qualificadas", r"(\d[\d.]*) horas qualificadas de exibição", _inteiro),
            ("shorts_qualificados", _N + r" visualizações qualificadas de Shorts", str),
            ("qualificadas_de", r"a partir de: (\d{1,2} de \w+\.? de \d{4})", str)):
        m = re.search(padrao, texto or "")
        if m:
            d[chave] = conv(m.group(1))
    return d


# guarda as respostas que a propria pagina do Studio recebe (e la que vem o grafico das 48 h, hora por hora)
_CAPTURA = r"""window.__cap=[];(()=>{const g=(u,t)=>{if(/youtubei\/v1\/browse/.test(u))window.__cap.push(t)};
const o=XMLHttpRequest.prototype.open;XMLHttpRequest.prototype.open=function(m,u){this.addEventListener('load',()=>{try{g(String(u),this.responseType&&this.responseType!='text'?JSON.stringify(this.response):this.responseText)}catch(e){}});return o.apply(this,arguments)};
const f=window.fetch;window.fetch=async function(a){const r=await f.apply(this,arguments);try{r.clone().text().then(t=>g(String(a.url||a),t))}catch(e){}return r}})()"""


def _grafico(o):
    if isinstance(o, dict):
        if "barChartViewModel" in o:
            return o["barChartViewModel"]
        o = list(o.values())
    if isinstance(o, list):
        for v in o:
            r = _grafico(v)
            if r:
                return r
    return None


def dia_a_dia(respostas):
    """Ultimas 23 horas FECHADAS x as mesmas horas do dia anterior (a hora em andamento fica fora)."""
    for texto in reversed(respostas or []):
        try:
            pontos = _grafico(json.loads(texto))["series"][0]["dataPoints"]
            v = [int(p.get("measure") or 0) for p in pontos]
        except Exception:
            continue
        if len(v) != 48:
            continue
        atual, antes = sum(v[24:47]), sum(v[0:23])
        return {"atual": atual, "antes": antes, "pct": round((atual - antes) * 100 / antes) if antes else None,
                "ate": time.strftime("%d/%m %Hh", time.localtime(pontos[47]["domain"] / 1000)), "ts": time.time()}
    return None


def _ler_pagina(t, url, canal, precisa):
    t.ir(url)
    if canal not in (t.js("location.href") or ""):
        raise S.ErroStudio("o Studio abriu outro canal. Entre com a conta do canal ativo (etapa SEO, Entrar no Studio)")
    fim = time.time() + 20
    while True:
        d = extrair(t.texto())
        if precisa in d or time.time() >= fim:
            return d
        time.sleep(2)


def ler_studio(canal):
    ant = guardado(canal)
    aba = None
    try:
        aba, tid, escondi = S._abrir_aba(S.STUDIO + "channel/" + canal)
        if aba.js(S._JS_DESLOGADO):
            raise S.ErroLogin("a conta do app está deslogada do Studio (etapa SEO, Entrar no Studio)")
        t, base = B.Tela(aba), S.STUDIO + "channel/" + canal
        novo = _ler_pagina(t, base, canal, "inscritos")
        aba.cmd("Page.enable")
        aba.cmd("Page.addScriptToEvaluateOnNewDocument", source=_CAPTURA)
        novo.update(_ler_pagina(t, base + "/analytics", canal, "views_48h"))
        horas = dia_a_dia(t.js("window.__cap"))
        if horas:
            novo["horas24"] = horas
        if time.time() - ant.get("ts_qualificadas", 0) >= QUALIF_CADA_S:
            q = _ler_pagina(t, base + "/monetization", canal, "horas_qualificadas")
            q.pop("inscritos", None)  # os da pagina Ganhos podem estar dias atrasados
            if "horas_qualificadas" in q:
                novo.update(q, ts_qualificadas=time.time())
        if "inscritos" not in novo:
            raise S.ErroStudio("não achei os números na página do Studio")
        ant.update(novo, ts=time.time(), quando=time.strftime("%H:%M"), erro=None)
    except Exception as e:
        ant.update(erro=str(e)[:200], ts_erro=time.time())
    finally:
        if aba:
            _fechar(aba, tid, escondi)
        canais.gravar_json(_arq(canal), ant)
        LENDO.pop(canal, None)


def _fechar(aba, tid, escondi):
    """Se outro robo abriu uma aba no mesmo navegador durante a leitura, fecha SO a nossa."""
    try:
        outras = [a for a in S.R._alvos() if a.get("type") == "page" and a.get("id") != tid
                  and a.get("url") not in ("about:blank", "chrome://newtab/")]
    except Exception:
        outras = []
    S._fechar(aba, tid, escondi and not outras)


def atualizar(canal, ocupado):
    """Dispara a leitura em segundo plano se o dado venceu. Com robo trabalhando, espera."""
    d = guardado(canal)
    ultima = max(d.get("ts", 0), d.get("ts_erro", 0))
    if not LENDO and not ocupado and time.time() - ultima >= CADA_S:
        LENDO[canal] = True
        threading.Thread(target=ler_studio, args=(canal,), daemon=True).start()
    return dict(d, lendo=bool(LENDO.get(canal)), esperando_robo=bool(ocupado))


# ---------------- videos postados ----------------
def _videos(canal, yt, maximo, programados=None):
    up = yt("channels", part="contentDetails", id=canal)["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, tok = [], None
    while len(ids) < maximo:
        r = yt("playlistItems", part="contentDetails", playlistId=up, maxResults=50, **({"pageToken": tok} if tok else {}))
        ids += [x["contentDetails"]["videoId"] for x in r.get("items", [])]
        tok = r.get("nextPageToken")
        if not tok:
            break
    out = []
    for i in range(0, len(ids), 50):
        for v in yt("videos", part="snippet,statistics,contentDetails,status", id=",".join(ids[i:i + 50])).get("items", []):
            stt = v.get("status") or {}
            if stt.get("privacyStatus") != "public" and not (programados is not None and stt.get("publishAt")):
                continue
            m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", v["contentDetails"].get("duration") or "")
            seg = sum(int(x or 0) * k for x, k in zip(m.groups(), (3600, 60, 1))) if m else 0
            st, sn = v.get("statistics") or {}, v["snippet"]
            th = sn.get("thumbnails") or {}
            out.append({"id": v["id"], "titulo": sn["title"], "publicado": sn["publishedAt"],
                        "short": 0 < seg <= agenda.CURTO, "views": int(st.get("viewCount") or 0),
                        "curtidas": int(st.get("likeCount") or 0), "comentarios": int(st.get("commentCount") or 0),
                        "thumb": (th.get("medium") or th.get("default") or {}).get("url")})
            if stt.get("privacyStatus") != "public":
                programados.append(out.pop())
                programados[-1]["vai_ao_ar"] = stt["publishAt"]
    return sorted(out, key=lambda x: x["publicado"], reverse=True)


def postados(canal, yt, maximo=200):
    """Videos publicos do meu canal, ligados ao tema; ao lado, as views atuais do campeao do modelo que inspirou."""
    prog = []
    vs = _videos(canal, yt, maximo, prog)
    por_video = {(t.get("video") or {}).get("id"): t for t in temas.ler(canal)["temas"] if t.get("video")}
    camp = {v["id"]: (por_video.get(v["id"]) or {}).get("campeao") for v in vs}
    ids = list({c["id"] for c in camp.values() if c and c.get("id")})
    agora = {}
    for i in range(0, len(ids), 50):
        for v in yt("videos", part="statistics", id=",".join(ids[i:i + 50])).get("items", []):
            agora[v["id"]] = int((v.get("statistics") or {}).get("viewCount") or 0)
    for v in vs:
        c = camp.get(v["id"])
        if c and c.get("id") in agora:
            v["modelo"] = {"id": c["id"], "titulo": c.get("titulo"), "views": agora[c["id"]]}
    anotar(canal, vs)
    return {"videos": vs, "programados": sorted(prog, key=lambda v: v["vai_ao_ar"]), "quando": time.strftime("%H:%M:%S"), "tendencia": tendencia(_ler_views(canal))}


# ---------------- hoje x ontem, em media de views por hora (usuario, 10/12/2026) ----------------
def _arq_views(canal):
    return os.path.join(os.path.dirname(_arq(canal)), "views_historico.json")


def _ler_views(canal):
    return (canais.ler_json(_arq_views(canal), {}) or {}).get("fotos") or []


def anotar(canal, videos, agora=None):
    """Guarda as views de cada video (no maximo a cada 10 min; ficam 3 dias)."""
    agora = agora or time.time()
    fotos = _ler_views(canal)
    if fotos and agora - fotos[-1]["ts"] < 600:
        return
    fotos.append({"ts": agora, "v": {x["id"]: [x["views"], int(x["short"]), x["publicado"]] for x in videos}})
    canais.gravar_json(_arq_views(canal), {"fotos": [f for f in fotos if agora - f["ts"] <= 3 * 86400]})


def _por_hora(a, b, short):
    """Views ganhas por hora entre duas fotos. Video publicado entre elas conta inteiro."""
    horas = (b["ts"] - a["ts"]) / 3600
    if horas < 1:
        return None
    ganho = 0
    for vid, (views, s, publicado) in b["v"].items():
        if s != short:
            continue
        if vid in a["v"]:
            ganho += views - a["v"][vid][0]
        elif datetime.fromisoformat(publicado.replace("Z", "+00:00")).timestamp() >= a["ts"]:
            ganho += views
    return max(0, ganho) / horas


def tendencia(fotos, agora=None):
    """{"longos"|"shorts": {"hoje", "ontem", "pct"}}; None onde ainda falta dado."""
    d = datetime.fromtimestamp(agora or time.time())
    zero = datetime(d.year, d.month, d.day).timestamp()
    inicio = lambda t: next((f for f in reversed(fotos) if t - 6 * 3600 <= f["ts"] <= t),
                            next((f for f in fotos if t < f["ts"] < t + 86400), None))
    meia, antes = inicio(zero), inicio(zero - 86400)
    out = {}
    for nome, short in (("longos", 0), ("shorts", 1)):
        hoje = _por_hora(meia, fotos[-1], short) if meia and fotos[-1]["ts"] > zero else None
        ontem = _por_hora(antes, meia, short) if antes and meia and antes["ts"] < zero else None
        pct = round((hoje - ontem) * 100 / ontem) if hoje is not None and ontem else None
        out[nome] = {"hoje": hoje, "ontem": ontem, "pct": pct}
    return out


VIGIA = []


def vigiar(coletar):
    """Com o app aberto, anota as views a cada 30 min, mesmo fora da aba."""
    if VIGIA:
        return

    def laco():
        while True:
            try:
                coletar()
            except Exception as e:
                print("anotar views:", sem_enderecos(e))
            time.sleep(1800)

    VIGIA.append(threading.Thread(target=laco, daemon=True))
    VIGIA[0].start()


def sem_enderecos(msg):
    """Privacidade (usuario, 10/12/2026): aviso na tela nunca leva link nem numero do projeto."""
    msg = re.sub(r"(?:for url:\s*)?https?://\S+", "", str(msg))
    return re.sub(r"\bproject[ =]*\d+", "projeto", msg).strip()


# ---------------- comparacao oficial por dia ----------------
def comparar_dias(linhas):
    """linhas = [dia, tipo, views]. Compara os dois ultimos dias que o YouTube ja fechou."""
    por_dia = {}
    for dia, tipo, views in linhas:
        por_dia.setdefault(dia, {})[tipo] = int(views)
    dias = sorted(d for d in por_dia if sum(por_dia[d].values()))[-2:]
    if len(dias) < 2:
        return None
    out = {"dia": dias[1], "antes": dias[0]}
    for nome, tipo in (("longos", "videoOnDemand"), ("shorts", "shorts")):
        a, b = ({k.lower(): v for k, v in por_dia[d].items()}.get(tipo.lower(), 0) for d in dias)
        out[nome] = {"views": b, "views_antes": a, "pct": round((b - a) * 100 / a) if a else None}
    return out


def por_dia(token):
    r = requests.get(ANALYTICS, timeout=60, headers={"Authorization": f"Bearer {token}"}, params={
        "ids": "channel==MINE", "startDate": (date.today() - timedelta(days=12)).isoformat(),
        "endDate": date.today().isoformat(), "metrics": "views", "dimensions": "day,creatorContentType", "sort": "day"})
    if r.status_code != 200:
        try:
            msg = r.json()["error"]["message"]
        except Exception:
            msg = str(r.status_code)
        raise ValueError("O YouTube Analytics recusou a comparação por dia: " + sem_enderecos(msg)[:200])
    return comparar_dias(r.json().get("rows") or [])


# ---------------- analytics por video ----------------
def analytics(token, ids):
    """Horas, inscritos ganhos e % assistida desde o comeco. O YouTube entrega com 2 a 3 dias de atraso."""
    out = {}
    for i in range(0, len(ids), 200):
        r = requests.get(ANALYTICS, timeout=60, headers={"Authorization": f"Bearer {token}"}, params={
            "ids": "channel==MINE", "startDate": "2005-02-14", "endDate": date.today().isoformat(),
            "metrics": "estimatedMinutesWatched,subscribersGained,averageViewPercentage", "dimensions": "video",
            "filters": "video==" + ",".join(ids[i:i + 200]), "maxResults": 200, "sort": "-estimatedMinutesWatched"})
        if r.status_code != 200:
            try:
                msg = r.json()["error"]["message"]
            except Exception:
                msg = str(r.status_code)
            if "has not been used" in msg or "is disabled" in msg:
                raise ValueError("A \"YouTube Analytics API\" ainda está desligada na conta Google do aplicativo. "
                                 "Ative, espere alguns minutos e abra esta aba de novo.")
            raise ValueError("O YouTube Analytics recusou o pedido: " + sem_enderecos(msg)[:200])
        for vid, minutos, subs, pct in r.json().get("rows") or []:
            out[vid] = {"horas": round(minutos / 60, 1), "inscritos": int(subs), "retencao": round(pct, 1)}
    return out
