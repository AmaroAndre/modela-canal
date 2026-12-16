"""Servidor local do Modela Canal (so este PC: 127.0.0.1, com senha interna da sessao).

Fase 2: login Google, contas conectadas (Usar / Desconectar), canal ativo, cabecalho meu canal x modelo,
aba Inicio, configuracoes por canal e atualizacao (leve ou completa). Mesma tecnica do Radar Modelagem,
copiada (o Radar nao foi alterado).
"""
import json
import os
import secrets
import shutil
import subprocess
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import requests

import automatico
import canais
import cofre
import controle
import diario
import login_site
import google_conta
import inicio
import agenda
import temas
import modelo
import producao
import ia
import energia
from google_conta import PrecisaReconectar

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
TOKEN = secrets.token_urlsafe(24)
TAREFAS = {}
API = "https://www.googleapis.com/youtube/v3/"


def _yt(pid, recurso, **params):
    tk = google_conta.token(cofre.Perfil(pid))
    r = requests.get(API + recurso, params=params, headers={"Authorization": f"Bearer {tk}"}, timeout=30)
    if r.status_code == 401:
        raise PrecisaReconectar("O acesso deste canal expirou. Clique em Reconectar e dê Permitir de novo.")
    r.raise_for_status()
    return r.json()


def _perfil_do_canal(canal):
    p = next((x for x in cofre.listar_perfis() if x.get("canal") == canal and x.get("google_conectado")), None)
    if not p:
        raise ValueError("Este canal não está conectado. Clique em + Conectar conta Google.")
    return p


def _ativo(b):
    """Todo pedido leva o canal junto: se nao for o ativo, recusa e nao muda nada (plano 4.7, item 2)."""
    ativo = canais.config_pc().get("canal_ativo")
    if b.get("canal") != ativo:
        raise ValueError(f"Este pedido era de outro canal; o canal em uso agora é outro. Nada foi alterado.")
    return ativo


# ---------------- contas e canal ativo ----------------
def _contas():
    out = []
    for p in cofre.listar_perfis():
        if not p.get("google_conectado"):
            continue
        pasta = canais.pasta_do_canal(p.get("canal"))
        out.append({"canal": p.get("canal"), "nome": p.get("nome"), "foto": p.get("foto"),
                    "concluida": bool(pasta), "pasta": pasta})
    return out


def r_estado(_b):
    pc = canais.config_pc()
    contas = _contas()
    ativo = pc.get("canal_ativo")
    if ativo not in [c["canal"] for c in contas if c["concluida"]]:
        # lembra o ultimo ativo; se ele saiu, usa o primeiro canal pronto
        ativo = next((c["canal"] for c in contas if c["concluida"]), None)
        canais.gravar_config_pc({"canal_ativo": ativo})
    cab = None
    if ativo:
        canais.preparar(ativo)
        f = canais.ficha(ativo)
        conta = next(c for c in contas if c["canal"] == ativo)
        cab = {"canal": ativo, "nome": f.get("nome") or conta["nome"], "handle": f.get("handle"),
               "link": f.get("link") or f"https://www.youtube.com/channel/{ativo}", "foto": f.get("foto") or conta["foto"],
               "pasta": conta["pasta"], "modelo": f.get("modelo") or {}, "modelos": modelo.lista(ativo) if conta.get("pasta") else []}
    return {"versao": VERSAO, "contas": contas, "ativo": ativo, "cabecalho": cab, "pc": pc,
            "config": canais.config_canal(ativo) if ativo else None,
            "cliente_pronto": google_conta.cliente_pronto(), "base_canais": canais.BASE}


def _conectar(tid):
    t = TAREFAS[tid]
    try:
        t["msg"] = "Abrimos a tela do Google no navegador: escolha a conta e o canal e clique em Permitir."
        import autorizacoes
        cred = google_conta.pedir_permissao(google_conta.ESCOPOS_TODOS)
        if not set(google_conta.ESCOPOS) <= google_conta.escopos_dados(cred):
            raise ValueError(google_conta.FALTOU_CAIXINHA)
        r = requests.get(API + "channels", params={"part": "snippet", "mine": "true"},
                         headers={"Authorization": f"Bearer {cred.token}"}, timeout=30).json()
        if not r.get("items"):
            raise ValueError("Essa conta não tem canal no YouTube. Escolha a conta/canal certo.")
        c = r["items"][0]
        cid, nome = c["id"], c["snippet"]["title"]
        foto = c["snippet"].get("thumbnails", {}).get("default", {}).get("url")
        meta = next((p for p in cofre.listar_perfis() if p.get("canal") == cid), None) or cofre.criar_perfil(nome)
        novo = not meta.get("canal") or not meta.get("google_conectado")  # desconectou e voltou: confere tudo de novo
        autorizacoes.guardar(meta["id"], cred)
        cofre.atualizar_meta(meta["id"], canal=cid, nome=nome, foto=foto, google_conectado=True)
        if novo:
            autorizacoes.novo_canal(cid)
        pronto = bool(canais.pasta_do_canal(cid))
        if pronto:
            canais.gravar_config_pc({"canal_ativo": cid})
        t.update({"fim": True, "resultado": {"canal": cid, "nome": nome, "concluida": pronto}, "msg": "Conectado"})
    except Exception as e:
        traceback.print_exc()
        t.update({"fim": True, "erro": str(e)[:300], "msg": "Não conectou"})


def r_conectar(_b):
    tid = secrets.token_hex(4)
    TAREFAS[tid] = {"fim": False, "msg": "Abrindo o Google..."}
    threading.Thread(target=_conectar, args=(tid,), daemon=True).start()
    return {"tarefa": tid}


RODANDO = {}   # "canal|tema" -> {"tarefa": id, "tipo": "robo"|"audio"}: a tela volta a acompanhar se a pessoa sair e voltar


CONTROLES = {}  # id da tarefa -> controle.Controle (pausar, continuar, cancelar)
PESADA = {"tarefa": None}  # montagem ou fila: uma por vez neste PC


def _ocupado():
    t = PESADA["tarefa"]
    return t if t and not TAREFAS.get(t, {}).get("fim") else None


VIGIA_STUDIO = {"msg": ""}  # o vigia termina passos do Studio sem criar tarefa: o aviso "Nao feche" tambem precisa saber


QUIETOS = {}  # trabalho por tras que nao cria tarefa na tela: {chave: frase}


class _Quieto:
    """with _Quieto("fazendo tal coisa…"): o aviso da aba lateral, o X e o Apagar PC ficam sabendo."""
    def __init__(self, msg):
        self.msg = msg

    def __enter__(self):
        QUIETOS[id(self)] = self.msg

    def __exit__(self, *a):
        QUIETOS.pop(id(self), None)


def em_andamento():
    """13/12/2026, usuario: "como vou saber quando posso fechar o app?". Tudo o que nao pode ser cortado: envio, passos do
    Studio, montagem, fila e geracoes. Mostra primeiro a tarefa pesada."""
    vivas = [t for t in reversed(list(TAREFAS.values())) if not t.get("fim")]
    p = TAREFAS.get(_ocupado() or "")
    t = p or (vivas[0] if vivas else None)
    if t:
        return {"ocupado": True, "msg": str(t.get("msg") or "trabalhando…"), "pct": t.get("pct"), "pausado": bool(t.get("pausado"))}
    m = VIGIA_STUDIO["msg"] or next(iter(list(QUIETOS.values())), "")
    return {"ocupado": bool(m), "msg": m, "pct": None, "pausado": False}


def _fechar_janelas():
    """Etapa feita a mao terminou: fecha o navegador do robo (nunca com a fila rodando)."""
    if not _ocupado():
        automatico._fechar_janelas()


def trabalho(prefixo, fn, msg="Começando…", chave=None, tipo=None, pesada=False):
    """Roda fn(avisar, t, ctrl) por tras, com andamento e com pausar/cancelar."""
    if pesada and _ocupado():
        raise ValueError("Já há uma montagem ou fila rodando. Espere terminar ou cancele a que está aberta.")
    tid = prefixo + str(int(time.time() * 1000))
    TAREFAS[tid] = t = {"fim": False, "pct": 1, "msg": msg, "controlavel": True}
    CONTROLES[tid] = c = controle.Controle()
    if chave:
        RODANDO[chave] = {"tarefa": tid, "tipo": tipo}
    if pesada:
        PESADA["tarefa"] = tid

    def rodar():
        controle.usar(c)
        diario.anotar(f"Tarefa começou: {msg}")
        try:
            fn(controle.avisador(c, lambda p, m: t.update(pct=int(p), msg=m)), t, c)
            diario.anotar(f"Tarefa terminou: {t.get('msg')}")
        except controle.Cancelado:
            diario.anotar("Tarefa CANCELADA por você")
            t["msg"], t["cancelado"] = "Cancelado. O que já estava pronto continua na pasta.", True
        except Exception as e:
            traceback.print_exc()
            diario.erro("Tarefa parou", e)
            t["erro"] = str(e)
        t["fim"] = True
    threading.Thread(target=rodar, daemon=True).start()
    return {"tarefa": tid}


def r_controle(b):
    tid, acao = b.get("tarefa"), b.get("acao")
    c, t = CONTROLES.get(tid), TAREFAS.get(tid)
    if not c or not t or t.get("fim"):
        raise ValueError("Este processo já terminou.")
    diario.anotar(f"Você clicou em {acao.replace('_', ' ')}")
    if acao == "pausar":
        c.pausado = t["pausado"] = True
    elif acao == "continuar":
        c.pausado = t["pausado"] = False
    elif acao in ("cancelar", "cancelar_tema"):
        c.cancelar = "tema" if acao == "cancelar_tema" else "tudo"
    return t


def r_tarefa_tema(b):
    r = RODANDO.get(f"{b.get('canal')}|{b.get('tema')}")
    if not r or TAREFAS.get(r["tarefa"], {}).get("fim"):
        return {"tarefa": None}
    return r


def r_tarefa(b):
    t = TAREFAS.get(b.get("tarefa"))
    if not t:
        raise ValueError("Tarefa não encontrada.")
    return t


def r_usar(b):
    c = next((x for x in _contas() if x["canal"] == b.get("canal")), None)
    if not c:
        raise ValueError("Canal não conectado.")
    if not c["concluida"]:
        raise ValueError("A modelagem deste canal ainda não foi concluída. Abra o Radar Modelagem e clique em ✅ Concluir modelagem.")
    canais.gravar_config_pc({"canal_ativo": c["canal"]})
    temas.garantir_pastas(c["canal"])
    return r_estado({})


def r_criar_pasta(b):
    """Canal proprio sem modelagem: cria a pasta de trabalho dele e passa a usar."""
    p = _perfil_do_canal(b.get("canal"))
    handle = None
    try:
        handle = _yt(p["id"], "channels", part="snippet", id=p["canal"])["items"][0]["snippet"].get("customUrl")
    except Exception:
        pass
    canais.criar_pasta(p["canal"], p["nome"], handle, p.get("foto"))
    canais.gravar_config_pc({"canal_ativo": p["canal"]})
    return r_estado({})


def r_desconectar(b):
    p = _perfil_do_canal(b.get("canal"))
    google_conta.esquecer(cofre.Perfil(p["id"]))
    cofre.atualizar_meta(p["id"], google_conectado=False)
    if canais.config_pc().get("canal_ativo") == b.get("canal"):
        canais.gravar_config_pc({"canal_ativo": None})
    # a pasta e os dados do canal ficam guardados e voltam ao reconectar
    return r_estado({})


# ---------------- Inicio ----------------
def r_inicio(b):
    canal = _ativo(b)
    producao.conferir_produzidos(canal)
    _sincronizar_atrasados(canal)
    r = inicio.resumo(canal)
    try:
        p = _perfil_do_canal(canal)
        s = _yt(p["id"], "channels", part="statistics", id=canal)["items"][0]["statistics"]
        r["numeros"] = {"inscritos": int(s.get("subscriberCount") or 0), "videos": int(s.get("videoCount") or 0), "programados": producao.programados(canal),
                        "views": int(s.get("viewCount") or 0), "quando": time.strftime("%H:%M")}
    except PrecisaReconectar as e:  # o resumo continua aparecendo; so os numeros pedem reconectar
        r["numeros"], r["erro_numeros"], r["reconectar"] = None, "O acesso deste canal ao Google precisa ser renovado para mostrar os números.", True
    except Exception as e:
        r["numeros"] = None
        r["erro_numeros"] = f"Não consegui ler os números do YouTube agora ({__import__('desempenho').sem_enderecos(e)[:80]})."
    return r


# ---------------- numeros ao vivo, videos postados e desempenho (10/12/2026) ----------------
def r_numeros(b):
    import desempenho
    canal = _ativo(b)
    p = _perfil_do_canal(canal)
    s = _yt(p["id"], "channels", part="statistics", id=canal)["items"][0]["statistics"]
    ocupado = any(not t.get("fim") for t in list(TAREFAS.values()))
    desempenho.vigiar(lambda: r_postados({"canal": canais.config_pc().get("canal_ativo")}))
    return {"inscritos": int(s.get("subscriberCount") or 0), "videos": int(s.get("videoCount") or 0), "programados": producao.programados(canal),
            "views": int(s.get("viewCount") or 0), "quando": time.strftime("%H:%M"),
            "studio": desempenho.atualizar(canal, ocupado)}


def r_postados(b):
    import desempenho
    canal = _ativo(b)
    pid = _perfil_do_canal(canal)["id"]
    out = desempenho.postados(canal, lambda rec, **pr: _yt(pid, rec, **pr))
    try:
        out["pendentes"] = producao.pendentes_postados(canal)
    except Exception:
        out["pendentes"] = []
    return out


def r_desempenho(b):
    import desempenho
    canal = _ativo(b)
    perfil = cofre.Perfil(_perfil_do_canal(canal)["id"])
    if b.get("permitir"):
        import autorizacoes
        autorizacoes.google(canal)  # a mesma tela unica: ja deixa a de postar junto
    out = r_postados(b)
    tk = google_conta.token_analytics(perfil)
    out["autorizado"] = bool(tk)
    if tk and out["videos"]:
        try:
            out["oficial"] = desempenho.por_dia(tk)
            a = desempenho.analytics(tk, [v["id"] for v in out["videos"]])
            for v in out["videos"]:
                v.update(a.get(v["id"], {}))
        except ValueError as e:
            out["erro_analytics"] = str(e)
    return out


# ---------------- Fase 3: temas e agenda ----------------
def _ler_programados(canal):
    """Videos do proprio canal PROGRAMADOS no YouTube (privados com data de publicacao futura) -> agenda (4.2a)."""
    import re
    from datetime import datetime, timezone
    pid = _perfil_do_canal(canal)["id"]
    up = _yt(pid, "channels", part="contentDetails", id=canal)["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ids = [x["contentDetails"]["videoId"] for x in _yt(pid, "playlistItems", part="contentDetails", playlistId=up, maxResults=50).get("items", [])]
    out = []
    for i in range(0, len(ids), 50):
        for v in _yt(pid, "videos", part="snippet,status,contentDetails", id=",".join(ids[i:i + 50])).get("items", []):
            pub = (v.get("status") or {}).get("publishAt")
            if not pub:
                continue
            dt = datetime.fromisoformat(pub.replace("Z", "+00:00"))
            if dt <= datetime.now(timezone.utc):
                continue
            m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", v["contentDetails"].get("duration") or "")
            seg = sum(int(x or 0) * k for x, k in zip(m.groups(), (3600, 60, 1))) if m else 0
            th = v["snippet"].get("thumbnails") or {}
            out.append({"id": v["id"], "titulo": v["snippet"]["title"], "formato": "short" if 0 < seg <= agenda.CURTO else "longo",
                        "quando": dt.astimezone().replace(tzinfo=None).isoformat(timespec="minutes"),
                        "thumb": (th.get("medium") or th.get("default") or {}).get("url")})
    agenda.guardar_youtube(canal, out)
    return out


import postar as _postar
_postar.ler_programados = _ler_programados

SINC = {}  # canal -> ultima conferencia de publicados


def _sincronizar_atrasados(canal):
    """Tema com data vencida pode ja estar no ar (postado fora do app): le o canal, no maximo a cada 10 min."""
    try:
        if time.time() - SINC.get(canal, 0) < 600 or not any(x.get("atrasado") for x in agenda.visao(canal)["itens"]):
            return
        SINC[canal] = time.time()
        yt = lambda rec, **pr: _yt(_perfil_do_canal(canal)["id"], rec, **pr)
        temas.importar_publicados(canal, modelo.videos_do_canal(canal, yt, maximo=50))
    except Exception:
        traceback.print_exc()


_VIROU = {}  # canal -> hora da ultima tentativa


def _virar_o_dia():
    """14/12/2026, usuario: passou o dia e o video nao foi ao ar, a agenda inteira anda sozinha para a frente. Antes le o
    canal: o que ja foi postado por fora do app nao e atrasado. Sem conseguir ler, nao mexe e tenta de novo em 10 min."""
    for canal in [x["canal"] for x in _contas() if x["concluida"]]:
        try:
            if not agenda.atrasados_de_ontem(canal) or time.time() - _VIROU.get(canal, 0) < 600:
                continue
            _VIROU[canal] = time.time()
            yt = lambda rec, **pr: _yt(_perfil_do_canal(canal)["id"], rec, **pr)
            temas.importar_publicados(canal, modelo.videos_do_canal(canal, yt, maximo=50))
            _ler_programados(canal)
            mud = agenda.andar_atrasados(canal)
            if mud:
                diario.anotar("O dia virou com vídeo que não foi ao ar: a agenda andou para a frente. " + "; ".join(
                    f"{t[:40]}: {a:%d/%m %H:%M} → {b:%d/%m %H:%M}" for t, a, b in mud[:30]))
        except Exception as e:
            diario.erro("Agenda: não consegui passar os vídeos atrasados para a frente; tento de novo em 10 min", e)


def _vigiar_o_dia():
    time.sleep(20)
    while True:
        _virar_o_dia()
        time.sleep(60)


def r_temas(b):
    canal = _ativo(b)
    temas.garantir_pastas(canal)
    temas.atualizar_ano(canal)
    producao.conferir_produzidos(canal)
    yt = lambda rec, **pr: _yt(_perfil_do_canal(canal)["id"], rec, **pr)
    if b.get("publicados"):
        r = temas.importar_publicados(canal, modelo.videos_do_canal(canal, yt, maximo=500))
        return {**r, "lista": temas.ler(canal)["temas"]}
    if b.get("shorts"):
        n = temas.criar_titulos_short(canal, canais.config_canal(canal).get("idioma") or "pt-BR") if ia.tem("texto") else 0
        return {"novos": n, "lista": temas.ler(canal)["temas"]}
    if b.get("mudar_short"):
        temas.mudar_short(canal, b["mudar_short"], b.get("titulo"))
        return {"lista": temas.ler(canal)["temas"]}
    if b.get("aprovar"):
        temas.aprovar(canal, b["aprovar"])
        return {"lista": temas.ler(canal)["temas"]}
    if b.get("auto"):
        # sugere sozinho (para o usuario aprovar) quando a agenda tem horario sem tema e nada espera aprovacao
        v = agenda.visao(canal)
        if not v["vazios"] or temas.pendentes(canal) or not ia.tem("texto") or not (canais.ficha(canal).get("modelo") or {}).get("id"):
            return {"novos": 0, "lista": temas.ler(canal)["temas"]}
        b = {**b, "proximos": True, "quantos": min(10, v["vazios"])}
    if b.get("proximos"):
        mod, camp = modelo.campeoes(canal, yt)
        if b.get("refazer"):
            temas.refazer_pendentes(canal)
        novos = temas.proximos(canal, mod, camp, int(b.get("quantos") or 10), canais.config_canal(canal).get("idioma") or "pt-BR")
        return {"novos": len(novos), "lista": temas.ler(canal)["temas"]}
    if b.get("adicionar"):
        r = temas.adicionar(canal, b["adicionar"])
        return {**r, "lista": temas.ler(canal)["temas"]}
    if b.get("mudar"):
        ini = agenda.comeco(canal) if b.get("situacao") else None
        temas.mudar(canal, b["mudar"], b.get("situacao"), b.get("titulo"))
        if b.get("situacao"):
            agenda.fechar_buracos(canal, ini)
    if b.get("ordem"):
        temas.ordem(canal, b["ordem"])
    return {"lista": temas.ler(canal)["temas"]}


def _ocupado_com(canal, *ids):
    """O app esta enviando ou mudando a data de algum destes agora?"""
    for i in ids:
        r = RODANDO.get(f"{canal}|{i}") or {}
        if (ENVIOS.get(canal, {}).get(i) or {}).get("estado") == "enviando" or \
                (r.get("tipo") == "postar" and not TAREFAS.get(r.get("tarefa"), {"fim": True}).get("fim")):
            return True
    return False


def _editar_data(canal, ident, quando, modo, tid=None):
    """Dia e horario de UM video (14/12/2026, usuario). Ja ha outro na data: devolve a pergunta para a tela. So na agenda:
    grava na hora. Mexe no YouTube (ele ja esta la, ou a realocacao leva programados): vira uma tarefa com andamento."""
    import remarcar
    if _ocupado_com(canal, ident, tid):
        raise ValueError("O app está trabalhando neste vídeo agora. Tente de novo quando ele terminar.")
    if not quando:
        return agenda.editar(canal, ident, "")
    p = agenda.plano(canal, ident, quando)
    if p["conflitos"] and modo not in ("manter", "realocar"):
        return {"pergunta": {"conflitos": [{"titulo": i["titulo"], "quando": i["quando"]} for i in p["conflitos"]], "pode_realocar": p["pode_realocar"],
                             "mudam": [{"titulo": i["titulo"], "de": i["quando"], "para": q.isoformat(timespec="minutes"), "youtube": bool(i.get("youtube"))}
                                       for i, q in p["mudam"]]}}
    if modo == "realocar" and _ocupado_com(canal, *[i.get("tema_id") for i, _ in p["mudam"]]):
        raise ValueError("O app está enviando um dos vídeos que seriam realocados. Tente de novo quando ele terminar.")
    so_agenda = not p["x"].get("youtube") and not (modo == "realocar" and any(i.get("youtube") for i, _ in p["mudam"]))
    de = p["x"].get("quando") or "sem data"
    nota = lambda: diario.anotar(f"Agenda: data mudada por você, de {de.replace('T', ' ')} para {str(quando)[:16].replace('T', ' ')}"
                                 + (f"; {len(p['mudam'])} vídeo(s) realocados para a frente" if modo == "realocar" else "")
                                 + ("; 2 vídeos na mesma data" if modo == "manter" and p["conflitos"] else ""), p["x"].get("tema_id"))
    if so_agenda:
        v = agenda.editar(canal, ident, quando, modo)
        nota()
        return v

    def fazer(av, t, c):
        av(3, "Mudando a data no YouTube…")
        yt = _youtube_escrita(canal, av)
        gs = remarcar.mudar(yt, canal, ident, quando, modo, av)
        if not gs:
            t["msg"] = "Nada mudou: a data já era essa."
            return
        nota()
        for g in gs:
            for x in g["mudou"]:
                diario.anotar(f"Data mudada no YouTube: {'Short' if x['curto'] else 'vídeo'} \"{x['titulo'][:60]}\", "
                              f"de {x['de'].replace('T', ' ')} para {x['quando'].replace('T', ' ')}", g["tema"])
        t["mudou"] = True
        longos, curtos = (sum(x["curto"] == k for g in gs for x in g["mudou"]) for k in (False, True))
        conta = lambda n, um, mais: [] if not n else [f"{n} {um if n == 1 else mais}"]
        feito = "Data mudada no YouTube: " + " e ".join(conta(longos, "vídeo", "vídeos") + conta(curtos, "Short", "Shorts"))
        com_post = [g for g in gs if g["post"] in ("sim", "procurar")]
        erros = []
        for n, g in enumerate(com_post):
            base = 40 + int(58 * n / len(com_post))
            m = f"{feito}. Mudando o post da Comunidade… ({n + 1} de {len(com_post)})"
            av(base, m)
            while not automatico.ENVIO.acquire(timeout=1):
                t["msg"] = feito + ". O post espera a vez no navegador do robô…"
                c.ponto()
            try:
                erro = remarcar.post(yt, canal, g, lambda p_, _m: av(base, m))
            except controle.Cancelado:
                raise
            except Exception as e:
                erro = str(e)
            finally:
                automatico._fechar_janelas()
                automatico.ENVIO.release()
            if erro:
                _TENTOU.pop(g["tema"], None)
                erros.append((g, erro))
                diario.anotar("O post da Comunidade ainda está na data antiga: " + erro, g["tema"])
        if erros:
            t["falta_post"] = True
            n = len(erros)
            t["msg"] = (f"{feito}. Mas " + ("1 post da Comunidade ainda está" if n == 1 else f"{n} posts da Comunidade ainda estão")
                        + f" na data antiga ({erros[0][1]}). "
                        + ("O app tenta de novo sozinho em alguns minutos." if all(g["tema"] for g, _ in erros) else "Confira os posts no YouTube."))
        else:
            t["msg"] = feito + (", com o post da Comunidade." if any(g["post"] == "sim" for g in com_post) else ".")
    return trabalho("rm", fazer, "Mudando a data no YouTube…", chave=f"{canal}|{tid or ident}", tipo="postar")


def r_agenda(b):
    canal = _ativo(b)
    producao.conferir_produzidos(canal)
    if b.get("ler_youtube"):
        try:
            _ler_programados(canal)
        except PrecisaReconectar:
            raise
        except Exception as e:
            v = agenda.visao(canal)
            v["erro_youtube"] = f"Não consegui ler os vídeos programados no YouTube agora ({__import__('desempenho').sem_enderecos(e)[:80]})."
            return v
    if b.get("mudar"):
        return agenda.mudar(canal, b["mudar"], b["data"])
    if b.get("vinculados"):  # o que vai mudar junto: o aviso da tela mostra antes de a pessoa confirmar
        import remarcar
        g = remarcar.vinculados(_youtube_escrita(canal), canal, b["vinculados"])
        return {**g, "itens": [{k: x[k] for k in ("id", "titulo", "curto", "quando")} for x in g["itens"]]}
    if b.get("editar"):
        return _editar_data(canal, b["editar"], b.get("quando"), b.get("modo"), b.get("tema"))
    if "pedir_ia" in b:
        return agenda.pedir_ia(canal, b["pedir_ia"])
    if b.get("aplicar_ia"):
        return agenda.aplicar(canal, b["aplicar_ia"])
    if b.get("config"):
        return agenda.config(canal, b["config"])
    return agenda.visao(canal)


def r_modelo(b):
    """Escolher o canal modelo (link/@/id) e ler o ritmo dele (ultimos 60 dias)."""
    canal = _ativo(b)
    pid = _perfil_do_canal(canal)["id"]
    yt = lambda rec, **pr: _yt(pid, rec, **pr)
    out = {}
    if b.get("acao") == "remover":
        modelo.remover(canal, b["id"])
        return {"estado": r_estado({})}
    if b.get("acao") == "receita":
        return {"receita": modelo.receita(canal)}
    if b.get("acao") == "campeoes":  # aba Canal modelo (11/12/2026, do prototipo): campeoes com "x o normal"
        mod, vs = modelo.campeoes(canal, yt)
        usados = set(temas.ler(canal).get("campeoes_usados") or [])
        out = []
        for fmt, sel in (("longo", [v for v in vs if v["segundos"] > 180]), ("short", [v for v in vs if v["segundos"] <= 180])):
            vv = sorted(x["views"] for x in sel)
            med = vv[len(vv) // 2] if vv else 0
            for v in sel[:12]:
                out.append({**v, "formato": fmt, "x": round(v["views"] / med, 1) if med else None, "usado": v["id"] in usados})
        return {"modelo": mod, "campeoes": out, "receita": modelo.receita(canal)}
    if b.get("acao") == "analisar":
        tid = "rec" + str(int(time.time() * 1000))
        TAREFAS[tid] = t = {"fim": False, "pct": 1, "msg": "Começando…"}
        def rodar():
            try:
                t["receita"] = modelo.montar_receita(canal, yt, ia.chat_json, ia.ouvir_youtube if (ia.chave("gemini") or "").strip() else None,
                                                     avisar=lambda p, m: t.update(pct=p, msg=m))
                t.update(pct=100, msg="Pronto")
            except Exception as e:
                t["erro"] = str(e)
            t["fim"] = True
        threading.Thread(target=rodar, daemon=True).start()
        return {"tarefa": tid}
    if b.get("acao") == "salvar_receita":
        return {"receita": modelo.salvar_receita(canal, b.get("receita") or {}, b.get("aprovar"))}
    if b.get("acao") == "ativar":
        out["modelo"] = modelo.ativar(canal, b["id"])
    if b.get("escolher"):
        out["modelo"] = modelo.escolher(canal, b["escolher"], yt)
    out["ritmo"] = modelo.ler_ritmo(canal, yt)
    if b.get("escolher"):
        d = agenda.ler(canal)
        if out["ritmo"].get("longos") or out["ritmo"].get("shorts"):
            d["usar"] = "modelo" if not d.get("meu_definido") else d["usar"]
            agenda.gravar(canal, d)
    return {**out, "estado": r_estado({})}


def r_ia(b):
    """Chaves de IA do Modela Canal (so dele, no cofre do Windows). A chave nunca volta inteira para a tela."""
    acao, prov = b.get("acao") or "estado", b.get("provedor") or ""
    if acao == "salvar":
        k = (b.get("chave") or "").strip()
        if prov == "cloudflare":
            conta = (b.get("conta") or "").strip()
            if not conta or not k:
                raise ValueError("Cole o ID da conta e o token da Cloudflare.")
            k = conta + "|" + k
        if not k:
            raise ValueError("Cole a chave primeiro.")
        ia.salvar_chave(prov, k)
        try:
            ia.testar(prov)
        except Exception as e:
            return {**ia.estado(), "aviso": f"Chave salva, mas o teste falhou: {e}"}
    elif acao == "apagar":
        ia.apagar_chave(prov)
    elif acao == "testar":
        ia.testar(prov)
    return ia.estado()


# ---------------- configuracoes ----------------
def r_config(b):
    canal = _ativo(b)
    out = {}
    if b.get("canal_cfg"):
        out["config"] = canais.gravar_config_canal(canal, b["canal_cfg"])
    if b.get("pc"):
        out["pc"] = canais.gravar_config_pc({k: v for k, v in b["pc"].items() if k != "canal_ativo"})
    return out or {"config": canais.config_canal(canal), "pc": canais.config_pc()}


def r_identidade(b):
    """Aba Identidade (11/12/2026, do prototipo): arquivos de 01_Identidade_Visual, series do Padrao de Capas,
    receita do canal modelo e o editor aprovado. So leitura."""
    import base64, io, re
    import capas
    import pastas
    canal = _ativo(b)
    pc = canais.pasta_do_canal(canal)
    d = pastas.sub(pc, "identidade") if pc else ""
    arqs = []
    capas.importar_do_radar_e_thumbs(canal)  # acha o que o Radar e o Thumbs ja criaram
    if d and os.path.isdir(d):
        from PIL import Image
        mr = capas.modelagem_radar(canal)  # logo, marca d'agua e banner que o Radar deixou na modelagem mais recente
        lista = [(f, os.path.join(d, f)) for f in sorted(os.listdir(d))]
        if mr:
            lista += [(os.path.basename(mr) + "\\" + f, os.path.join(mr, f)) for f in sorted(os.listdir(mr))
                      if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]
        for f, a in lista:
            if not os.path.isfile(a):
                continue
            it = {"nome": f, "kb": round(os.path.getsize(a) / 1024)}
            if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                try:
                    with Image.open(a) as im:
                        it["tam"] = f"{im.width}x{im.height}"
                        im.thumbnail((240, 240))
                        buf = io.BytesIO()
                        im.convert("RGBA").save(buf, "PNG")
                        it["img"] = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
                except Exception:
                    pass
            arqs.append(it)
    series = [{"nome": x["nome"], "aprovados": capas._aprovados(x), "refs": sum(len(m["refs"]) for m in x["tamanhos"].values())}
              for x in capas.ler(canal)["series"] if not x.get("arquivada")]
    try:
        import editor as _ed
        ed = _ed.ler(canal)
        apr = {k: bool(v) for k, v in (ed.get("aprovado") or {}).items()}
    except Exception:
        apr = {}
    meus = []
    thumbs = {"temas": [], "capas": []}  # entregues pelo Automatc Thumbs em 06_Capas_Thumbs (12/12/2026)
    try:
        dt = pastas.sub(pc, "thumbs")
        tt = canais.ler_json(os.path.join(dt, "temas_thumbs.json")) or {}
        cp = canais.ler_json(os.path.join(dt, "capas_thumbs.json")) or []
        from PIL import Image
        for c in cp[-60:]:
            a = os.path.join(dt, c.get("arquivo", ""))
            if os.path.isfile(a):
                with Image.open(a) as im:
                    im.thumbnail((320, 320))
                    buf = io.BytesIO()
                    im.convert("RGB").save(buf, "JPEG", quality=80)
                thumbs["capas"].append({**c, "img": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()})
        import temas as _tm
        meus = [t for t in _tm.ler(canal)["temas"] if t.get("situacao") != "descartado"]

        def _par(texto):  # tema do Modela cujo titulo (antes do "|") e a mesma frase da capa do Thumbs
            best, nota = None, 0.0
            for t in meus:
                n = _tm.parecido(texto, re.split(r"[|]", t.get("titulo", ""))[0])
                if n > nota:
                    best, nota = t, n
            return best if best and nota >= 0.95 else None
        for x in tt.get("temas") or []:
            m = _par(x.get("texto", ""))
            vid = capas.vinculos(canal).get(x.get("texto", ""))
            if vid:
                m = next((t for t in meus if t["id"] == vid), m)
                capas.entregar_ao_tema(canal, vid)  # capa enviada depois do vinculo: entra na pasta do tema
            thumbs["temas"].append({"texto": x.get("texto", ""), "de": x.get("de", ""), "data": x.get("data", ""),
                                    "tema": (m or {}).get("titulo", ""), "tema_id": (m or {}).get("id", ""), "situacao": (m or {}).get("situacao", "")})
    except Exception:
        pass
    thumbs["escolhas"] = [{"id": t["id"], "titulo": t.get("titulo", "")} for t in meus]
    return {"pasta": d, "arquivos": arqs, "series": series, "thumbs": thumbs, "receita": modelo.receita(canal),
            "modelo": canais.ficha(canal).get("modelo") or {}, "editor_aprovado": apr}


def r_vincular_thumbs(b):
    """Liga uma frase de capa do Thumbs a um tema do Modela e ja manda as capas para a pasta do tema."""
    import capas
    n = capas.vincular(_ativo(b), str(b.get("texto") or ""), str(b.get("tema_id") or ""))
    return {"ok": True, "entregues": n}


def r_abrir_identidade(b):
    import pastas
    d = pastas.sub(canais.pasta_do_canal(_ativo(b)), "identidade")
    os.makedirs(d, exist_ok=True)
    os.startfile(d)
    return {"ok": True}


def r_abrir_pasta(b):
    canal = _ativo(b)
    p = canais.pasta_do_canal(canal)
    if p:
        os.startfile(p)
    return {"ok": bool(p)}


def r_abrir_link(b):
    u = b.get("url") or ""
    if not u.startswith("https://www.youtube.com/"):
        raise ValueError("Link não permitido.")
    os.startfile(u)
    return {"ok": True}


# ---------------- versao e atualizacao (igual ao Radar) ----------------
def _versao():
    import sys
    for d in (os.path.dirname(os.path.abspath(__file__)), getattr(sys, "_MEIPASS", ""),
              os.path.dirname(os.path.dirname(os.path.abspath(__file__)))):
        try:
            return open(os.path.join(d, "versao.txt"), encoding="utf-8").read().strip()
        except OSError:
            pass
    return "0.0.0"


VERSAO = _versao()
REPO = "AmaroAndre/modela-canal"
PERFIL_JANELA = ""  # Iniciar_Modela.pyw preenche
LEVE_ZIP = "ModelaCanal-leve.zip"


def _base():
    import sys
    try:
        return open(os.path.join(sys._MEIPASS, "versao.txt"), encoding="utf-8").read().strip()
    except (AttributeError, OSError):
        return VERSAO


def _vt(t):
    import re
    return tuple(int(x) for x in re.findall(r"\d+", t or "")[:3]) or (0,)


def _releases():
    rels = requests.get(f"https://api.github.com/repos/{REPO}/releases?per_page=10", timeout=30).json()
    return [r for r in rels if isinstance(r, dict) and not r.get("draft")]


def r_ultima(_b):
    try:
        rels = _releases()
    except Exception:
        return {"versao": ""}
    if not rels:
        return {"versao": ""}
    r = max(rels, key=lambda x: _vt(x["tag_name"]))
    return {"versao": r["tag_name"].lstrip("v"), "nova": _vt(r["tag_name"]) > _vt(VERSAO)}


def _atualizar_leve(rel):
    import io
    import shutil
    import sys
    import zipfile
    a = next(x for x in rel["assets"] if x["name"] == LEVE_ZIP)
    z = zipfile.ZipFile(io.BytesIO(requests.get(a["browser_download_url"], timeout=120).content))
    info = json.loads(z.read("leve.json"))
    if _vt(_base()) < _vt(info.get("base", "0")):
        return False
    leve = os.path.join(cofre.BASE, "leve")
    destino = os.path.join(leve, info["versao"])
    shutil.rmtree(destino, ignore_errors=True)
    z.extractall(destino)
    with open(os.path.join(leve, "atual.txt"), "w", encoding="utf-8") as f:
        f.write(info["versao"])
    for d in os.listdir(leve):
        if d not in (info["versao"], VERSAO, "atual.txt"):
            shutil.rmtree(os.path.join(leve, d), ignore_errors=True)
    exe = sys.executable.replace("'", "''")
    subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command",
                      f"Start-Sleep 3; Start-Process -FilePath '{exe}'"], creationflags=0x08000000)
    if PERFIL_JANELA:
        filtro = "Name='msedge.exe'"
        subprocess.Popen(["powershell", "-NoProfile", "-Command",
                          f'Get-CimInstance Win32_Process -Filter "{filtro}" | Where-Object {{ $_.CommandLine -like "*{PERFIL_JANELA}*" }} | '
                          "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"], creationflags=0x08000000)
    return True


def r_atualizar(_b):
    import sys
    import tempfile
    if getattr(sys, "frozen", False):
        try:
            rel = max(_releases(), key=lambda x: _vt(x["tag_name"]))
            if any(a["name"] == LEVE_ZIP for a in rel["assets"]) and _atualizar_leve(rel):
                return {"ok": True, "leve": True}
        except Exception:
            traceback.print_exc()
    url = f"https://github.com/{REPO}/releases/latest/download/ModelaCanal-Setup.exe"
    arq = os.path.join(tempfile.gettempdir(), "ModelaCanal-Setup.exe")
    with requests.get(url, stream=True, timeout=300) as r:
        r.raise_for_status()
        with open(arq, "wb") as f:
            for parte in r.iter_content(1 << 16):
                f.write(parte)
    subprocess.Popen(["cmd", "/c", "start", "", arq, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], creationflags=0x08000000)
    return {"ok": True}


def _pasta_musicas():
    """Pasta Músicas do Windows (a de verdade, mesmo se estiver no OneDrive)."""
    try:
        import ctypes, uuid
        guid = ctypes.create_string_buffer(uuid.UUID("{4BD8D571-6D19-48D3-BE97-422220080E43}").bytes_le, 16)  # FOLDERID_Music
        caminho = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(guid, 0, None, ctypes.byref(caminho)) == 0 and caminho.value \
                and os.path.isdir(caminho.value):
            return caminho.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Music")


def _nome_pasta(s):
    """Nome de pasta sem acento e sem espaço (regra do usuário)."""
    import unicodedata, re as _re
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode()
    s = _re.sub(r"[^A-Za-z0-9_-]+", "_", s).strip("_")
    return _re.sub(r"_+", "_", s)[:80] or "Sem_nome"


def _copiar_para_musicas(canal, tid, arquivos):
    """Padrão para qualquer música baixada: Músicas/<Canal>/<Tema>/ (cria se não existir) e cola as músicas lá."""
    f = canais.ficha(canal) or {}
    nome_canal = f.get("nome") or os.path.basename(canais.pasta_do_canal(canal) or "") or canal
    _, t = producao._tema(canal, tid)
    destino = os.path.join(_pasta_musicas(), _nome_pasta(nome_canal), _nome_pasta(t.get("titulo") or tid))
    os.makedirs(destino, exist_ok=True)
    copiados = []
    for c in arquivos:
        n = os.path.basename(c)
        alvo = os.path.join(destino, n)
        if os.path.exists(alvo):
            if os.path.getsize(alvo) == os.path.getsize(c):
                continue   # já está lá
            base, ext = os.path.splitext(n)
            i = 2
            while os.path.exists(os.path.join(destino, f"{base}_{i}{ext}")):
                i += 1
            alvo = os.path.join(destino, f"{base}_{i}{ext}")
        shutil.copy2(c, alvo)
        copiados.append(alvo)
    return destino, copiados


def _sugerir_quieto(canal, tid):
    try:
        automatico.sugerir_trecho(canal, tid)
    except Exception:
        traceback.print_exc()


def montar_tema(canal, tid, so=None, capa_i=0):
    pasta = producao.pasta_tema(canal, tid)[0]
    marca = os.path.join(producao._sub(pasta, "montagem"), "interrompida.json")

    def video(avisar, t, c):
        import montar_video
        canais.gravar_json(marca, {"em": time.strftime("%d/%m/%Y %H:%M")})  # fica se o app/PC fechar no meio
        try:
            conf = montar_video.montar_completo(canal, tid, avisar=avisar, etapas=lambda f: t.update(fila=f), so=so, capa_i=capa_i)
        finally:
            if os.path.isfile(marca):
                os.remove(marca)  # marcador de trabalho do proprio app
        t["msg"] = ("Vídeo pronto e conferido: " if conf["ok"] else "Vídeo pronto, mas confira: "
                    + "; ".join(conf["problemas"]) + ". ") + (f"{conf['mb']} MB" if conf.get("mb") else "")
        try:  # 09/12/2026: SEO em segundo plano logo que o video fica pronto (consulta o Studio e usa os capitulos)
            if not (producao._ler(pasta, "seo") or {}).get("gerado_em"):
                def seo():
                    with _Quieto("criando o SEO do vídeo…"):
                        producao.gerar(canal, tid, "seo", ia.chat_json)
                threading.Thread(target=seo, daemon=True).start()
        except Exception:
            pass
    return trabalho("vid", video, "Preparando as cenas (enquadramento automático)…", f"{canal}|{tid}", "video", pesada=True)


def importar_suno(canal, tid, horas=6.0):
    """Traz o que foi baixado (Downloads) para 01_Audio do tema, com conferencia (V118)."""
    pasta, _ = producao.pasta_tema(canal, tid)
    import unicodedata, re as _re
    def _slug(s):
        s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode().lower()
        return _re.sub(r"[^a-z0-9]+", "", s)
    destino = producao.pastas.tema_sub(pasta, "audio")
    try:
        with open(os.path.join(destino, "audio.json"), encoding="utf-8") as fh:
            fx = json.load(fh).get("faixas") or []
    except Exception:
        fx = []
    nomes = [x for f in fx for x in ([f.get("titulo") or f.get("nome")] + ([f["titulo_suno"]] if isinstance(f.get("titulo_suno"), str) else list(f.get("titulo_suno") or []))) if isinstance(x, str) and x]
    import robo_suno as _rs
    titulos = [_slug(x) for x in nomes]
    titulos = [t for t in titulos if len(t) >= 5]
    # SÓ a pasta Downloads (sem entrar em subpastas: lá ficam músicas de outros temas — erro de 04/12/2026),
    # só arquivos das últimas 6 horas e só os que têm o NOME de uma música deste tema
    baixados = os.path.join(os.path.expanduser("~"), "Downloads")
    limite = time.time() - 6 * 3600
    def _do_tema(n):
        base = _re.sub(r"\s*\(\d+\)$", "", os.path.splitext(n)[0].replace("_", " ")).strip()
        sb = _slug(base)
        if not sb:
            return False
        for x in nomes:
            sx = _slug(x)
            if sb == sx:
                return True
            if _rs.casa_titulo(base, [x]):
                return True
        return False
    # HISTORICO + VIGIA + COPIA SEGURA + LIXEIRA (09/12/2026): historico_downloads.py
    import historico_downloads as hd
    grupos = [[f.get("titulo")] + ([f["titulo_suno"]] if isinstance(f.get("titulo_suno"), str) else list(f.get("titulo_suno") or []))
              for f in fx if f.get("titulo")]
    def _casa(nome):
        base = _re.sub(r"\s*\(\d+\)$", "", nome.replace("_", " ")).strip()
        for g in grupos:
            for x in g:
                if x and (_slug(base) == _slug(x) or _rs.casa_titulo(base, [x])):
                    return g[0]
        return None
    _, t_ = producao._tema(canal, tid)
    pasta_musicas = [None]
    def _extra(lista):
        pasta_musicas[0], _c = _copiar_para_musicas(canal, tid, lista)
    rr = hd.importar(canal, t_.get("titulo") or tid, grupos, destino, _casa, copiar_extra=_extra,
                     desde=time.time() - horas * 3600)
    movidos = rr["copiadas"] + rr["repetidas"]
    pasta_musicas = pasta_musicas[0]
    r = producao.estado(canal, tid)
    r["importados"] = movidos
    r["pasta_musicas"] = pasta_musicas
    r["download"] = rr   # copiadas, faltam, falhas, lixeira
    return r


def baixar_audio(canal, tid, avisar=lambda p, m: None):
    """Baixa pelo gerador escolhido em Configuracoes (14/12/2026): Suno (extensao) ou NUIVI (direto, sem extensao)."""
    return (baixar_nuivi if canais.gerador_audio(canal) == "nuivi" else baixar_suno)(canal, tid, avisar)


def baixar_nuivi(canal, tid, avisar=lambda p, m: None):
    """Baixa da NUIVI SO o que o tema ainda nao tem, pelo codigo anotado na criacao; mesmo caminho da Suno dali em diante."""
    import robo_nuivi
    pasta, _ = producao.pasta_tema(canal, tid)
    fx = automatico._faixas(pasta)
    if not fx:
        raise ValueError("Gere primeiro as letras (o robô procura as músicas pelo título das faixas).")
    reg, sem = producao.suno_geradas(pasta, "nuivi"), {f["titulo"] for f in automatico.sem_audio(pasta)}
    pedidos, sem_codigo = [], []
    for f in fx:
        e = reg.get(producao._chave(f["titulo"])) or {}
        ts = e.get("tarefas") or []
        novas = [t for t in ts if t["id"] not in (e.get("baixadas") or [])]
        if not novas and f["titulo"] in sem and ts:  # ja baixada, mas o arquivo nao esta no tema: baixa de novo a ultima
            novas = ts[-1:]
        pedidos += [{"titulo": f["titulo"], "tarefa": t["id"], "desde": t.get("ts") or 0} for t in novas]
        if not ts and f["titulo"] in sem:
            sem_codigo.append(automatico.nomes_da_faixa(f))
    if sem_codigo:  # criada a mao no site: procura pelo nome
        achou = robo_nuivi.procurar(sem_codigo, avisar, automatico.album_do_tema(pasta))
        for g in sem_codigo:
            if g[0] in achou:
                pedidos.append({"titulo": g[0], "tarefa": achou[g[0]], "desde": 0})
        sem_codigo = [g[0] for g in sem_codigo if g[0] not in achou]
    if not pedidos:
        if sem_codigo:
            raise ValueError("Não achei na NUIVI, faltam: " + ", ".join(sem_codigo) + ". Gere essas músicas e clique de novo.")
        raise ValueError("Todas as músicas deste tema já estão baixadas (2 versões de cada) na pasta do tema.")
    import historico_downloads as hd
    hd.pedido(canal, os.path.basename(pasta), sorted({p["titulo"] for p in pedidos}))
    r = robo_nuivi.baixar(pedidos, avisar, baixada=lambda t, tarefa: producao.marcar_baixada(pasta, t, tarefa))
    d_ = {}
    if r["baixados"]:
        avisar(95, "Trazendo os arquivos para 01_Audio…")
        d_ = importar_suno(canal, tid).get("download") or {}
    msg = f"{len(r['baixados'])} versões baixadas da NUIVI."
    if r["falharam"]:
        raise ValueError(msg + " A NUIVI não conseguiu criar (o crédito volta): " + ", ".join(r["falharam"]) + ". faltam essas.")
    if r["criando"]:
        raise ValueError(msg + f" {len(set(r['criando']))} música(s) {robo_nuivi.AINDA}; faltam essas.")
    if sem_codigo:
        raise ValueError(msg + " Não achei na NUIVI, faltam: " + ", ".join(sem_codigo) + ".")
    if d_.get("faltam"):
        raise ValueError(msg + f" ÁUDIO INCOMPLETO: faltam {len(d_['faltam'])}: " + ", ".join(d_["faltam"]))
    return msg + " Conferido: tudo na pasta do tema." + (" Falhas: " + "; ".join(d_["falhas"][:3]) if d_.get("falhas") else "")


def baixar_suno(canal, tid, avisar=lambda p, m: None):
    """Baixa pela extensao SO o que falta do tema, traz para 01_Audio e confere. Devolve o resumo; incompleto = erro."""
    import robo_suno
    pasta, _ = producao.pasta_tema(canal, tid)
    try:
        with open(os.path.join(producao.pastas.tema_sub(pasta, "audio"), "audio.json"), encoding="utf-8") as fh:
            titulos = [[f.get("titulo")] + ([f["titulo_suno"]] if isinstance(f.get("titulo_suno"), str) else list(f.get("titulo_suno") or []))
                   for f in (json.load(fh).get("faixas") or []) if f.get("titulo")]   # 1 item por musica do tema
    except Exception:
        titulos = []
    if not titulos:
        raise ValueError("Gere primeiro as letras (o robô procura as músicas pelo título das faixas).")
    # se o app criou músicas na Suno, baixa só essas (2 versões por vez criada); senão, todas as faixas do tema
    geradas = producao.suno_geradas(pasta)
    vezes = lambda g: (geradas.get(robo_suno._slug(g[0])) or {}).get("vezes", 0)
    if any(vezes(g) for g in titulos):
        titulos = [g for g in titulos if vezes(g)]
    # pula o que já foi baixado: título com as 2 versões em Músicas/<Canal>/<Tema>/ (não gasta download de novo)
    try:
        f_ = canais.ficha(canal) or {}
        _, t_ = producao._tema(canal, tid)
        dest_ = os.path.join(_pasta_musicas(), _nome_pasta(f_.get("nome") or os.path.basename(canais.pasta_do_canal(canal) or "") or canal),
                             _nome_pasta(t_.get("titulo") or tid))
        import re as _re
        _slug = robo_suno._slug
        ja = [_slug(_re.sub(r"\s*\(\d+\)$", "", os.path.splitext(n)[0])) for n in (os.listdir(dest_) if os.path.isdir(dest_) else [])
              if n.lower().endswith(".wav")]   # "Sol da Vitória (1).wav" conta como "Sol da Vitória"
        faltam_ = [g for g in titulos if sum(ja.count(n) for n in {_slug(x) for x in g if x}) < 2 * max(1, vezes(g))]
    except Exception:
        faltam_ = titulos
    if not faltam_:
        raise ValueError("Todas as músicas deste tema já estão baixadas (2 versões de cada) na pasta Músicas.")
    titulos = faltam_
    import historico_downloads as hd
    hd.pedido(canal, os.path.basename(pasta), [g[0] for g in titulos])
    r = robo_suno.baixar(titulos, os.path.basename(pasta)[:60], avisar=avisar)
    avisar(95, "Trazendo os arquivos para 01_Audio…")
    imp = importar_suno(canal, tid)
    _fechar_janelas()
    d_ = imp.get("download") or {}
    msg = (f"{len(r.get('marcadas') or [])} versões baixadas; {len(imp.get('importados') or [])} arquivos em 01_Audio."
           + (f" ÁUDIO INCOMPLETO: faltam {len(d_['faltam'])}: " + ", ".join(d_["faltam"]) if d_.get("faltam") else " Conferido: tudo na pasta do tema.")
           + (" Falhas: " + "; ".join(d_["falhas"][:3]) if d_.get("falhas") else ""))
    if d_.get("faltam"):
        raise ValueError(msg)
    return msg


def r_producao(b):
    """Producao passo a passo de um tema (Fase 4)."""
    canal = _ativo(b)
    tid = b.get("tema")
    if not tid:
        raise ValueError("Escolha o tema.")
    if b.get("cancelar"):
        return {"cancelado": producao.cancelar(canal, tid, bool(b.get("lixeira")))}
    if b.get("studio_entrar"):  # a pessoa AUTORIZA: abre a janela do Studio para ela entrar (depois volta a consultar escondido)
        tarefa = "stu" + str(int(time.time() * 1000))
        TAREFAS[tarefa] = t = {"fim": False, "pct": 1, "msg": "Abrindo o Studio…"}

        def rodar_s():
            try:
                import studio_dicas
                studio_dicas.entrar(avisar=lambda p, m: t.update(pct=int(p), msg=m))
                t["msg"] = "Studio autorizado. Gere o SEO de novo para usar as dicas."
            except Exception as e:
                t["erro"] = str(e)
            t["fim"] = True
        threading.Thread(target=rodar_s, daemon=True).start()
        return {"tarefa": tarefa}
    if b.get("capa_robo") or b.get("capa_alterar"):  # 09/12/2026: o robo cria/altera a capa no ChatGPT (previa)
        if RODANDO.get(f"{canal}|{tid}", {}).get("tipo") == "capa" and not TAREFAS.get(RODANDO[f"{canal}|{tid}"]["tarefa"], {}).get("fim"):
            return {"tarefa": RODANDO[f"{canal}|{tid}"]["tarefa"]}
        tarefa = "cap" + str(int(time.time() * 1000))
        TAREFAS[tarefa] = t = {"fim": False, "pct": 2, "msg": "Abrindo o ChatGPT…"}
        RODANDO[f"{canal}|{tid}"] = {"tarefa": tarefa, "tipo": "capa"}
        alt = b.get("capa_alterar")

        def rodar_c():
            try:
                import capa_robo
                av = lambda p, m: t.update(pct=int(p), msg=m)
                if alt:
                    capa_robo.alterar(canal, tid, alt.get("formato"), alt.get("pedido"), av)
                else:
                    capa_robo.criar(canal, tid, ia.chat_json, av)
                t["msg"] = "Capa pronta para você aprovar"
                _fechar_janelas()
            except Exception as e:
                t["erro"] = str(e)
            t["fim"] = True
        threading.Thread(target=rodar_c, daemon=True).start()
        return {"tarefa": tarefa}
    if "capa_preferencia" in b:  # qual jeito de criar a capa este canal prefere ("" = nenhum)
        canais.gravar_config_canal(canal, {"capa": {"criador": str(b["capa_preferencia"] or "")}})
    if b.get("capa_aprovar"):
        import capa_robo
        capa_robo.aprovar(canal, tid, b["capa_aprovar"])
    if "playlist_seo" in b:
        canais.gravar_config_canal(canal, {"playlist_seo": str(b["playlist_seo"]).strip()[:300]})
        return producao.estado(canal, tid)
    if "capitulos" in b:
        return producao.definir_capitulos(canal, tid, bool(b["capitulos"]), bool(b.get("salvar_canal")))
    if b.get("marcar"):
        return producao.marcar(canal, tid, b["marcar"], b.get("pronto", True))
    if b.get("opcoes_audio"):  # o botao Gerar usa exatamente o que esta na tela
        producao.salvar_opcoes(canal, tid, b["opcoes_audio"])
        if b.get("pedido_estilo"):
            op = dict(b["opcoes_audio"])
            op["estilo"] = producao.estilo_pela_ia(op.get("estilo"), str(b["pedido_estilo"]), ia.chat_json)
            producao.salvar_opcoes(canal, tid, op)
        if b.get("aplicar_estilo"):
            producao.aplicar_estilo(canal, tid)
        if b.get("salvar_padrao"):
            producao.salvar_padrao(canal, tid)
    if b.get("apagar_padrao"):
        producao.salvar_padrao(canal, tid, apagar=True)
        producao.aplicar_estilo(canal, tid)
    if b.get("aprovar_folha"):
        import conferencia
        conferencia.aprovar(producao.pasta_tema(canal, tid)[0])
    if b.get("abrir_folha"):
        import conferencia
        conferencia.abrir(producao.pasta_tema(canal, tid)[0])
    if b.get("gerar") == "audio":  # coletanea longa: roda por tras e a tela mostra o andamento
        tarefa = "aud" + str(int(time.time() * 1000))
        TAREFAS[tarefa] = t = {"fim": False, "pct": 2, "msg": "Começando…"}
        RODANDO[f"{canal}|{tid}"] = {"tarefa": tarefa, "tipo": "audio"}

        def rodar():
            try:
                producao.gerar(canal, tid, "audio", ia.chat_json, avisar=lambda p, m: t.update(pct=p, msg=m))
            except Exception as e:
                t["erro"] = str(e)
            t["fim"] = True
        threading.Thread(target=rodar, daemon=True).start()
        return {"tarefa": tarefa}
    if b.get("previa_30s"):  # prévia de 30 s do Editor do vídeo
        tarefa = "pre" + str(int(time.time() * 1000))
        TAREFAS[tarefa] = t = {"fim": False, "pct": 1, "msg": "Preparando a prévia de 30 s…"}
        fmt = "short" if b.get("fmt") == "short" else "longo"

        def rodar_p():
            try:
                import montar_video
                montar_video.previa(canal, tid, fmt, avisar=lambda p, m: t.update(pct=int(p), msg=m))
                t["msg"] = "Prévia pronta"
            except Exception as e:
                t["erro"] = str(e)
            t["fim"] = True
        threading.Thread(target=rodar_p, daemon=True).start()
        return {"tarefa": tarefa}
    if b.get("montar_video"):  # 06/12/2026: o Modela monta o video sozinho (motor que veio do Automatc Editor)
        so = {b["so"]} if b.get("so") in ("longo", "short") else None
        return montar_tema(canal, tid, so)
    if b.get("suno_auto"):  # um clique: criar o que falta, esperar, baixar, conferir e sugerir o trecho
        if b.get("opcoes"):
            producao.salvar_opcoes(canal, tid, b["opcoes"])

        def auto(avisar, t, c):
            automatico.audio(canal, tid, avisar)
            aviso = ""
            try:
                automatico.sugerir_trecho(canal, tid, avisar)
            except Exception as e:
                aviso = f" Não consegui sugerir o trecho do Short: {e}"
            t["msg"] = "Áudio na pasta e conferido." + aviso
        return trabalho("sau", auto, chave=f"{canal}|{tid}", tipo="robo")
    if "cenas_opcoes" in b:
        import cenas_letra
        cenas_letra.salvar(canal, producao._tema(canal, tid)[1], b["cenas_opcoes"])
    if "serie_capa" in b:
        import capas
        capas.escolher_serie(canal, tid, b["serie_capa"])
    if b.get("gerar"):
        producao.gerar(canal, tid, b["gerar"], ia.chat_json)
    if b.get("trecho"):
        yt = lambda rec, **pr: _yt(_perfil_do_canal(canal)["id"], rec, **pr)
        import editor
        tempo = min(180, int(editor.ler(canal)["cfg"]["short"]["video"].get("tempo") or 60))  # o tempo escolhido na tela
        producao.escolher_trecho(canal, tid, yt, ia.chat_json, ia.transcrever, mn=max(10, tempo - 20), mx=tempo, forcar=True)
    if b.get("gerar_suno") is not None:  # 08/12/2026: o robo cria na Suno (ou na NUIVI, 14/12/2026) as faixas marcadas na tela
        import robo_suno
        import robo_nuivi
        ger = canais.gerador_audio(canal)
        pasta, _ = producao.pasta_tema(canal, tid)
        op = b.get("opcoes") or {}
        producao.salvar_opcoes(canal, tid, op)
        faixas = producao.faixas_para_suno(pasta, [int(i) for i in b["gerar_suno"]], op["voz"])
        if not faixas:
            raise ValueError("Marque pelo menos uma faixa.")
        tarefa = "ger" + str(int(time.time() * 1000))
        TAREFAS[tarefa] = t = {"fim": False, "pct": 2, "msg": "Começando…"}
        RODANDO[f"{canal}|{tid}"] = {"tarefa": tarefa, "tipo": "robo"}

        def rodar_g():
            try:
                av = lambda p, m: t.update(pct=p, msg=m)
                if ger == "nuivi":
                    n = robo_nuivi.gerar(faixas, op["voz"], avisar=av, album=automatico.album_do_tema(pasta),
                                         feita=lambda f: producao.anotar_suno(pasta, f["titulo"], "nuivi", f.get("tarefa")),
                                         antigas=[x["id"] for e in producao.suno_geradas(pasta, "nuivi").values() for x in e.get("tarefas") or []])
                else:
                    n = robo_suno.gerar(faixas, op["voz"], avisar=av, feita=lambda f: producao.anotar_suno(pasta, f["titulo"]))
                nome = canais.NOME_GERADOR[ger]
                t["msg"] = f"{n} música(s) criadas na {nome} ({2 * n} versões). Quando ficarem prontas, clique em Baixar da {nome}."
                _fechar_janelas()
            except Exception as e:
                t["erro"] = str(e)
            t["fim"] = True
        threading.Thread(target=rodar_g, daemon=True).start()
        return {"tarefa": tarefa}
    if b.get("robo_suno"):  # robo baixa pela extensao (Suno) ou direto (NUIVI) e traz para 01_Audio
        def baixa(avisar, t, c):
            t["msg"] = baixar_audio(canal, tid, avisar)
            try:
                automatico.sugerir_trecho(canal, tid, avisar)
            except Exception as e:
                t["msg"] += f" Não consegui sugerir o trecho do Short: {e}"
        return trabalho("sun", baixa, chave=f"{canal}|{tid}", tipo="robo")
    if b.get("importar_suno"):
        r = importar_suno(canal, tid, float(b.get("horas") or 6))
        if r.get("importados"):
            def trecho():
                with _Quieto("procurando o melhor trecho para o Short…"):
                    _sugerir_quieto(canal, tid)
            threading.Thread(target=trecho, daemon=True).start()
        return r
    if b.get("suno"):
        pasta, _ = producao.pasta_tema(canal, tid)
        lote = "ModelaCanal_" + os.path.basename(pasta)
        if b.get("suno"):
            chrome = next((c for c in [os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
                                       os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
                                       os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")] if os.path.exists(c)), None)
            url = "https://suno.com/me"
            if chrome:
                subprocess.Popen([chrome, url])
            else:
                os.startfile(url)
            return {"ok": True, "lote": lote}
        return importar_suno(canal, tid, float(b.get("horas") or 6))
    if b.get("abrir_pasta"):
        pasta, _ = producao.pasta_tema(canal, tid)
        k = b["abrir_pasta"]
        os.startfile(os.path.join(pasta, producao.pastas.TEMA[k]) if k in producao.pastas.TEMA else pasta)
    r = producao.estado(canal, tid)
    if producao.conferir_produzidos(canal):  # video final chegou: o tema foi para 📦 Produzidos
        r["tema"] = producao._tema(canal, tid)[1]
    return r


MINIS = {}


def r_editor(b):
    """🎨 Editor do vídeo (plano 4.19): ler ou gravar o ajuste do canal ativo."""
    import editor
    canal = _ativo(b)
    if b.get("salvar"):
        return editor.gravar(canal, b["salvar"])
    if b.get("short_trecho"):  # aba Short do editor: trecho do audio que vira o Short
        import montar_video
        x = b.get("marcar")
        if x:
            return montar_video.gravar_trecho(canal, b["short_trecho"], x.get("arquivo"), x.get("inicio"), x.get("tempo"))
        if b.get("barra"):  # barra de tempo: desenho do som e frases com o tempo
            import trecho
            return trecho.barra(canal, b["short_trecho"], b["barra"], ia.transcrever)
        return montar_video.info_trecho(canal, b["short_trecho"])
    if b.get("cenas"):  # linha do tempo: cenas do tema com o enquadramento (automatico ou o que a pessoa ajustou)
        import montar_video
        if b.get("ajuste") is not None:
            montar_video.gravar_ajuste(canal, b["cenas"], b["ajuste"], b.get("formato") or "16:9")
        return montar_video.cenas(canal, b["cenas"], b.get("formato") or "16:9")
    if b.get("musicas_outras"):  # 🔄 Escolher outras musicas da biblioteca para este tema
        import montar_video
        import musicas
        musicas.escolher(canal, b["musicas_outras"], refazer=True)
        return montar_video.cenas(canal, b["musicas_outras"], b.get("formato") or "16:9")
    return editor.ler(canal)


def r_produzidos(b):
    """📦 Produzidos e ↩ Restaurar (Fase 4, plano 4.4)."""
    canal = _ativo(b)
    if b.get("restaurar"):
        return producao.restaurar(canal, b["restaurar"])
    if b.get("avaliar"):
        return producao.avaliar(canal, b["avaliar"], b.get("videos") or [], b.get("status"), b.get("motivos") or [], b.get("obs") or "")
    if b.get("remontar"):
        stem = os.path.splitext(os.path.basename(b.get("video") or ""))[0]
        curto = stem.endswith("_short")
        tema_nome = os.path.basename(producao.pasta_tema(canal, b["remontar"])[0].rstrip("\\/"))
        resto = stem[len(tema_nome) + 1:] if stem.startswith(tema_nome + "_") else ""
        capa_i = int(resto) - 1 if resto.isdigit() else 0  # video da 2a capa (_2) remonta ele mesmo
        return montar_tema(canal, b["remontar"], {"short" if curto else "longo"}, capa_i)
    if b.get("abrir"):
        _, t = producao._tema(canal, b["abrir"])
        pasta = t.get("pasta")
        if not pasta or not os.path.isdir(pasta):
            raise ValueError("A pasta deste tema não existe mais.")
        alvo = pasta
        if b.get("video"):
            v = os.path.join(producao.pastas.tema_sub(pasta, "video_final"), os.path.basename(b["video"]))
            alvo = v if os.path.isfile(v) else os.path.dirname(v)
        os.startfile(alvo)
        return {"ok": True}
    _sincronizar_atrasados(canal)
    return producao.produzidos(canal)


# ---------------- robo de postagem, parte 1 (10/12/2026) ----------------
def _youtube_escrita(canal, avisar=lambda p, m: None):
    import postar
    import google_conta
    perfil = cofre.Perfil(_perfil_do_canal(canal)["id"])
    tk = google_conta.token_escrita(perfil)
    if not tk:
        avisar(2, "Esperando você autorizar na tela do Google que abriu: escolha ESTE canal, marque todas as caixinhas e clique em Permitir.")
        import autorizacoes
        return postar.YouTube(autorizacoes.google(canal)[0].token)
    return postar.YouTube(tk)


def _autorizar_tudo(canal):
    """13/12/2026, usuario: tudo o que falta autorizar neste canal, numa sequencia so (Google, robo, telefone e sites)."""
    import autorizacoes
    aberta = RODANDO.get("aut|" + canal)
    if aberta and not TAREFAS.get(aberta["tarefa"], {}).get("fim"):
        return aberta["tarefa"]

    def pedir(av, t, c):
        def pulou():
            return bool(t.pop("pular", None))
        faltou = autorizacoes.tudo(canal, av, lambda l: t.update(itens=[dict(x) for x in l]), pulou, automatico.NAVEGADOR)
        t["faltou"] = [x["nome"] for x in faltou]
        t["msg"] = ("Ficou para depois: " + "; ".join(t["faltou"]) + ".") if faltou else "Tudo autorizado neste canal. Não vou pedir de novo."
        if autorizacoes.pode_enviar(canal) and automatico.repor_envios(canal):
            t["msg"] += " Os envios parados continuam sozinhos em instantes."
            threading.Thread(target=_retomar_envios, args=(canal,), daemon=True).start()
    return trabalho("au", pedir, "Conferindo as autorizações…", chave="aut|" + canal)["tarefa"]


def r_autorizacoes(b):
    """ver = o que falta; tudo = pede tudo em sequencia; pular = deixa o pedido atual para depois; limpar = tira as autorizacoes."""
    import autorizacoes
    canal, acao = b.get("canal"), b.get("acao") or "ver"
    if acao == "limpar":
        if not canal or canal != canais.config_pc().get("canal_ativo"):
            raise ValueError("Só dá para limpar as autorizações do canal que está em uso.")
        a = em_andamento()
        if a["ocupado"]:
            raise ValueError("O app está trabalhando agora (" + a["msg"] + "). Espere terminar ou pare a produção antes de limpar.")

        def fazer(av, t, c):
            if not automatico.NAVEGADOR.acquire(timeout=20):
                raise ValueError("O navegador do robô está em uso. Nada foi limpo. Tente de novo em instantes.")
            try:
                autorizacoes.limpar(canal, av)
            finally:
                automatico.NAVEGADOR.release()
            t["msg"] = "Autorizações limpas."
        return trabalho("al", fazer, "Limpando as autorizações…", chave="autl|" + canal)
    if acao == "tudo":
        return {"tarefa": _autorizar_tudo(canal)}
    if acao == "pular":
        t = TAREFAS.get((RODANDO.get("aut|" + str(canal)) or {}).get("tarefa"))
        if t and not t.get("fim"):
            t["pular"] = True
        return {"ok": bool(t)}
    return {"itens": autorizacoes.estado(canal)}


def _retomar_envios(canal, passo=5):
    time.sleep(passo)
    if RODANDO.get("envios|" + canal) and not TAREFAS.get(RODANDO["envios|" + canal]["tarefa"], {}).get("fim"):
        return  # ja esta enviando
    def enviar(av, t, c):
        t["msg"] = automatico.enviar_pendentes(canal, _postar_auto, av)
    trabalho("ev", enviar, "Continuando os envios parados…", chave="envios|" + canal)


_TENTOU = {}  # tema -> [tentativas, hora da ultima]


def _terminar_studio_uma_vez():
    """13/12/2026: video ja programado com passo do Studio faltando (a tela final so abre depois que o YouTube prepara o
    video). O app volta e termina sozinho: ate 3 tentativas por tema, com 15 min entre elas, e so com o navegador livre."""
    import autorizacoes
    import google_conta
    import postar
    for c in [x["canal"] for x in _contas()]:
        pend = producao.pendentes_postados(c)
        if not pend or not autorizacoes.pode_enviar(c):
            continue
        auto = postar.auto_ligada(c)  # desligada: nenhum video SOBE sozinho, mas o que ja esta programado e terminado
        tk = google_conta.token_escrita(cofre.Perfil(_perfil_do_canal(c)["id"]))
        if not tk:
            continue
        yt = postar.YouTube(tk)
        for x in pend:
            tid, v = x["id"], _TENTOU.setdefault(x["id"], [0, 0])
            if auto and "tela final" in x["falta"] and not _ocupado() and postar.conferir_preso(yt, c, tid):
                postar.marcar_retomar(c, tid, True)
                _TENTOU.pop(tid, None)
                _retomar_interrompidos()
                return
            r = RODANDO.get(f"{c}|{tid}")
            if v[0] >= 3 or time.time() - v[1] < 900 or (r and not TAREFAS.get(r["tarefa"], {}).get("fim")):
                continue
            d = postar.ler(producao._tema(c, tid)[1]["pasta"])
            if not (d.get("manuais") or {}).get("tela_final") and not postar._processado(yt, d["longo"]["id"]):
                continue
            if not automatico.ENVIO.acquire(blocking=False):
                return
            try:  # o Studio tem a propria vez (vez_da_postagem): nao precisa do navegador so para ele
                VIGIA_STUDIO["msg"] = "terminando a postagem no Studio…"
                v[0], v[1] = v[0] + 1, time.time()
                diario.anotar("Terminando sozinho no Studio: " + ", ".join(x["falta"]), tid)
                diario.anotar("Postagem: " + postar.completa(yt, c, tid), tid)
            except Exception as e:
                diario.erro("Não consegui terminar no Studio", e, tid)
            finally:
                VIGIA_STUDIO["msg"] = ""
                automatico._fechar_janelas()
                automatico.ENVIO.release()


_ARQUIVOU = {}  # tema -> hora da ultima tentativa


def _arquivar_parados():
    """14/12/2026: postagem completa e a pasta ficou em C:/Modela_Trabalho (o app fechou antes, ou o aviso de "falta fazer"
    estava velho): guarda os arquivos com copia conferida. So com o app livre e sem postagem andando."""
    for c in [x["canal"] for x in _contas()]:
        for tid in producao.para_arquivar(c):
            if time.time() - _ARQUIVOU.get(tid, 0) < 3600:
                continue
            if _ocupado() or not automatico.ENVIO.acquire(blocking=False):
                return
            _ARQUIVOU[tid] = time.time()
            try:
                VIGIA_STUDIO["msg"] = "guardando os arquivos do tema postado…"
                producao.arquivar_tema(c, tid)
            except Exception as e:
                diario.erro("Não consegui levar a pasta para o OneDrive", e, tid)
            finally:
                VIGIA_STUDIO["msg"] = ""
                automatico.ENVIO.release()


_LIMPOU = {}  # tema -> hora da ultima tentativa


def _limpar_anteriores():
    """Reenviou por erro: exclui o video anterior, o post e os rastros dele (13/12/2026, usuario)."""
    import autorizacoes
    import postar
    import studio_robo
    for c in _contas():
        if not c["concluida"]:
            continue
        canal = c["canal"]
        ids = [t for t in postar.tem_lixo(canal) if time.time() - _LIMPOU.get(t, 0) > 900]
        if not ids or _ocupado() or not autorizacoes.pode_enviar(canal):
            continue
        tk = google_conta.token_escrita(cofre.Perfil(_perfil_do_canal(canal)["id"]))
        if not tk:
            continue
        for tid in ids:
            if _ocupado() or not automatico.NAVEGADOR.acquire(blocking=False):
                return
            _LIMPOU[tid] = time.time()
            usou = []

            def posts(vid):
                usou.append(vid)
                VIGIA_STUDIO["msg"] = "excluindo o post do vídeo anterior…"
                studio_robo.apagar_posts(canal, c["nome"], [vid])
            try:
                VIGIA_STUDIO["msg"] = "excluindo o vídeo anterior, que ficou incompleto…"
                postar.limpar(postar.YouTube(tk), canal, tid, posts)
            finally:
                VIGIA_STUDIO["msg"] = ""
                if usou:
                    automatico._fechar_janelas()
                automatico.NAVEGADOR.release()


def _terminar_studio():
    while True:
        time.sleep(180)
        try:
            _internet_voltou()
            _terminar_studio_uma_vez()
            _arquivar_parados()
            _limpar_anteriores()
        except Exception as e:
            diario.erro("Vigia dos passos do Studio", e)


ENVIOS = {}  # canal -> {tema: {pct, msg, estado, ts}}: andamento dos envios automaticos, para a tela Produzidos (13/12/2026)


def _postar_auto(canal, tid, avisar):
    import postar
    if not postar.auto_ligada(canal):
        return ""
    lote = ENVIOS.setdefault(canal, {})
    if not any(x["estado"] == "enviando" or time.time() - x["ts"] < 300 for x in lote.values()):
        lote.clear()  # os envios de antes ja acabaram: a porcentagem geral recomeca
    e = lote[tid] = {"pct": 1, "msg": "Começando o envio…", "estado": "enviando", "ts": time.time()}

    def av(p, m):
        e.update(pct=max(e["pct"], min(99, int(p))), msg=m, ts=time.time())
        avisar(p, m)
    try:
        producao.conferir_produzidos(canal)
        r = postar.completa(_youtube_escrita(canal, av), canal, tid, av)
        parou = "NÃO foi programado" in r
        e.update(estado="erro" if parou else "ok", pct=e["pct"] if parou else 100, msg=r, ts=time.time())
        return r
    except controle.Cancelado:
        e.update(estado="erro", msg="Envio cancelado por você.", ts=time.time())
        raise
    except Exception as x:
        e.update(estado="erro", msg=f"Não enviei: {x}", ts=time.time())
        raise


def _envios(canal):
    """O que esta sendo enviado agora, o que espera a vez e o que parou (com o motivo)."""
    itens = {x["tema_id"]: x for x in automatico.ler(canal)["itens"]}
    agora = ENVIOS.get(canal, {})
    andando = any(e["estado"] == "enviando" for e in agora.values()) or \
        not TAREFAS.get((RODANDO.get("envios|" + canal) or {}).get("tarefa"), {"fim": True}).get("fim")
    lista = temas.ler(canal)["temas"]
    nomes = {x["id"]: x.get("titulo") or "" for x in lista}
    datas = {x["id"]: x.get("agendado_para") or "9999" for x in lista}  # a mesma ordem em que os envios saem
    out = [{"id": k, "titulo": nomes.get(k, ""), **e} for k, e in agora.items()
           if e["estado"] != "ok" or andando or time.time() - e["ts"] < 600]
    for k, i in itens.items():
        if k not in agora and i["status"] == "pronto" and i.get("postar_pendente"):
            m = i.get("postagem") or ""
            out.append({"id": k, "titulo": nomes.get(k, ""), "pct": 0, "estado": "espera" if andando or not m else "erro",
                        "msg": "Esperando a vez de enviar…" if andando or not m else m})
    out.sort(key=lambda x: (("enviando", "espera", "erro", "ok").index(x["estado"]), datas.get(x["id"], "9999")))
    # progresso geral, como na Producao: cada video vale a sua parte; so o que terminou conta inteiro
    geral = {"total": len(out), "prontos": sum(x["estado"] == "ok" for x in out),
             "pct": int(sum(x["pct"] for x in out) / len(out))} if out and (andando or all(x["estado"] == "ok" for x in out)) else None
    return {"envios": out, "andando": andando, "geral": geral}


def _sairam(canal, ids):
    """Dos videos que a tela Produzidos esta mostrando, quais ja foram programados (por qualquer caminho): a tela tira na
    hora. 14/12/2026, usuario: chegava a 100% e so saia trocando de aba."""
    por = {t["id"]: t for t in temas.ler(canal)["temas"] if t["id"] in ids}
    return [i for i in ids if i not in por or por[i].get("situacao") != "produzido" or producao.ja_no_youtube(por[i].get("pasta") or "")]


def _com_retomada(canal, tid, fn):
    """Enquanto fn roda, o tema fica marcado: se o PC apagar no meio, _retomar_interrompidos continua ao abrir o app.
    Terminou, deu erro ou a pessoa cancelou = tira a marca. Internet caiu = a marca fica."""
    import postar
    postar.marcar_retomar(canal, tid, True)
    fica = False
    try:
        fn()
    except (postar.SemInternet, requests.RequestException):
        fica = True
        raise
    finally:
        if not fica:
            postar.marcar_retomar(canal, tid, False)


def _enviar_na_vez(prefixo, canal, tid, fn, msg):
    """14/12/2026, usuario: postar o que ja esta pronto mesmo com montagem ou fila rodando. Enviar nao pesa no PC; so espera
    a vez no navegador do robo. Se a fila ja terminou este envio enquanto esperava, nao faz de novo."""
    import postar
    r = RODANDO.get(f"{canal}|{tid}") or {}
    if r.get("tipo") == "postar" and not TAREFAS.get(r["tarefa"], {"fim": True}).get("fim"):
        return {"tarefa": r["tarefa"]}  # clicou 2 vezes

    def fazer(av, t, c):
        while not automatico.ENVIO.acquire(timeout=1):
            t["msg"] = "Esperando a vez: outro vídeo está sendo postado. Começo sozinho em seguida…"
            c.ponto()
        try:
            e = ENVIOS.get(canal, {}).get(tid) or {}
            if e.get("estado") == "ok" and e["ts"] > ini:
                t["msg"] = e["msg"]
                return
            _com_retomada(canal, tid, lambda: fn(av, t))
            if "NÃO foi programado" not in str(t.get("msg")):
                ENVIOS.get(canal, {}).pop(tid, None)  # some o erro antigo da tela
                automatico.envio_feito(canal, tid, t.get("msg") or "")
        finally:
            automatico._fechar_janelas()
            automatico.ENVIO.release()
    ini = time.time()
    return trabalho(prefixo, fazer, msg, chave=f"{canal}|{tid}", tipo="postar")


def _retomar_interrompidos(passo=10):
    import postar
    for c in [x["canal"] for x in _contas() if x["concluida"]]:
        for tid in postar.para_retomar(c):
            while _ocupado():
                time.sleep(passo)
            if tid not in postar.para_retomar(c):
                continue
            diario.anotar("O envio tinha sido interrompido: continuando sozinho de onde parou.", tid)

            def fazer(av, t, _c, c=c, tid=tid):
                with automatico.ENVIO:
                    _com_retomada(c, tid, lambda: t.update(msg=postar.completa(_youtube_escrita(c, av), c, tid, av)))
            trabalho("po", fazer, "Continuando o envio interrompido…", chave=f"{c}|{tid}", tipo="postar", pesada=True)


_REDE = {"ts": 0.0}


def _internet_voltou():
    """Envio que parou por falta de internet: confere a cada 10 min e continua sozinho."""
    if _ocupado() or time.time() - _REDE["ts"] < 600:
        return
    _REDE["ts"] = time.time()
    lista = [x["canal"] for x in _contas() if x["concluida"]]
    import postar
    filas = [c for c in lista if automatico.sem_rede(c)]
    if not filas and not any(postar.para_retomar(c) for c in lista):
        return
    try:
        requests.get("https://www.googleapis.com/generate_204", timeout=10)
    except requests.RequestException:
        return
    if filas:
        diario.anotar("A internet voltou: continuando o envio sozinho.")
        _iniciar_fila(filas[0])
    else:
        _retomar_interrompidos()


def r_postar(b):
    import postar
    canal, tid, acao = _ativo(b), b.get("tema"), b.get("acao") or "ver"
    try:
        if acao == "auto":
            if "ligada" in b:
                postar.definir_auto(canal, b["ligada"])
            import autorizacoes
            r = {"auto": postar.auto_ligada(canal), "faltam": [x for x in autorizacoes.estado(canal) if not x["ok"]]}
            if r["auto"] and r["faltam"] and b.get("ligada"):
                r["tarefa"] = _autorizar_tudo(canal)
            return r
        if acao == "envios":
            return {**_envios(canal), "sairam": _sairam(canal, b.get("na_tela") or [])}
        if acao == "chamada":
            canais.gravar_config_canal(canal, {"post_chamada": (b.get("texto") or "").strip()})
            return {"ok": True}
        if acao == "robo":
            return _enviar_na_vez("rs", canal, tid, lambda av, t: t.update(
                msg=postar.completa(_youtube_escrita(canal, av), canal, tid, av)), "Abrindo o Studio…")
        if acao == "ver":
            return postar.situacao(canal, tid)
        if acao == "marcar":
            return postar.marcar(canal, tid, b.get("passo"), b.get("feito"))
        if acao == "playlists":
            def pls(av, t, c):
                t["playlists"] = _youtube_escrita(canal, av).playlists()
                canais.gravar_config_canal(canal, {"playlists_lista": t["playlists"]})  # da proxima vez ja aparecem
            return trabalho("pl", pls, "Buscando as playlists…")
        if acao == "enviar":
            sit = postar.situacao(canal, tid)
            sugerida, curta = sit["quando_longo"], sit["quando_short"]

            def vai(av, t):
                yt = _youtube_escrita(canal, av)
                pl = postar.escolher_playlists(yt, canal, tid)  # pelo titulo do tema, nao a playlist fixa do canal
                postar.anotar_data(canal, tid, b.get("quando_longo") or "", sugerida)
                if (b.get("quando_longo") or "")[:16] == sugerida[:16]:  # nao mexeu na data: vale a da Agenda agora
                    postar._agenda_em_dia(canal, tid)
                    x = postar.situacao(canal, tid)
                    b["quando_longo"] = x["quando_longo"]
                    if not b.get("quando_short") or b["quando_short"][:16] == curta[:16]:
                        b["quando_short"] = x["quando_short"]
                postar.enviar(yt, canal, tid, b.get("quando_short") or "", b.get("quando_longo") or "",
                              pl["longo"]["id"], pl["short"]["id"], lambda p, m: av(p * 0.6, m))
                t["msg"] = postar.completa(yt, canal, tid, av)
            return _enviar_na_vez("po", canal, tid, vai, "Preparando o envio…")
        if acao == "programar":
            return postar.programar_longo(_youtube_escrita(canal), canal, tid, b.get("quando_longo") or "")
    except postar.ErroPostar as e:
        raise ValueError(str(e))
    raise ValueError("Ação desconhecida.")


# ---------------- ligar / desligar o PC (plano 4.14, 05/12/2026) ----------------
def r_energia(b):
    acao = b.get("acao") or "estado"
    if acao == "ligar_pc":
        return energia.ligar_pc(bool(b.get("ativo")), b.get("hora"), b.get("dias"))
    if acao == "vivo":  # a pessoa mexeu no app: conta como atividade
        controle.sinal()
        return {"ok": True}
    if acao == "hibernar_agora":
        a = em_andamento()
        if a["ocupado"] and not b.get("mesmo_assim"):  # trava: nao apaga por engano no meio de um trabalho
            raise ValueError(f"Há um processo em andamento: {a['msg']}. Espere terminar para apagar o PC.")
        if a["ocupado"]:
            diario.anotar(f"PC apagado por você no meio de um trabalho ({a['msg']}).")
        return {"ok": energia.hibernar_agora()}
    if acao == "salvar_horario":
        return energia.salvar_horario(b.get("hora"), b.get("dias"))
    if acao == "desligar_pc":
        return energia.desligar_pc(bool(b.get("ativo")))
    if acao == "parar":
        return energia.parar_autonomia()
    return energia.estado(bool(b.get("conferir")))


def r_musicas(b):
    """2a pasta de musicas + anotacoes (06/12/2026): escolher a pasta, ler (so titulos novos) e ver as anotacoes."""
    import musicas
    canal = _ativo(b)
    if b.get("escolher_pasta"):  # janela do Windows para escolher a pasta
        ps = ("Add-Type -AssemblyName System.Windows.Forms; $d=New-Object System.Windows.Forms.FolderBrowserDialog;"
              "$d.Description='Pasta de músicas para aproveitar'; if($d.ShowDialog() -eq 'OK'){[Console]::OutputEncoding="
              "[Text.Encoding]::UTF8; $d.SelectedPath}")
        r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps], capture_output=True, text=True,
                           encoding="utf-8", creationflags=0x08000000)
        p = (r.stdout or "").strip()
        if p:
            canais.gravar_config_canal(canal, {"video": {"musicas": {"pasta_extra": p}}})
        return {"pasta": p, "config": canais.config_canal(canal)}
    if "pasta" in b:  # colar o caminho ou tirar a pasta ("")
        p = (b.get("pasta") or "").strip().strip('"')
        if p and not os.path.isdir(p):
            raise ValueError("Essa pasta não existe neste PC.")
        return {"config": canais.gravar_config_canal(canal, {"video": {"musicas": {"pasta_extra": p}}})}
    if b.get("ler"):
        tarefa = "mus" + str(int(time.time() * 1000))
        TAREFAS[tarefa] = t = {"fim": False, "pct": 1, "msg": "Procurando as músicas…"}

        def rodar_m():
            try:
                r = musicas.ler_pasta(canal, avisar=lambda p, m: t.update(pct=int(p), msg=m))
                t["msg"] = r["msg"]
            except Exception as e:
                t["erro"] = str(e)
            t["fim"] = True
        threading.Thread(target=rodar_m, daemon=True).start()
        return {"tarefa": tarefa}
    an = musicas.ler_anotacoes(canal)
    return {"pasta": musicas.pasta_extra(canal), "lida_em": an.get("lida_em"),
            "musicas": sorted(an.get("musicas", {}).values(), key=lambda x: x.get("titulo", "").lower())}


FILA = {}  # canal -> {"tarefa": id, "parar": bool}: fila de montagem rodando (uma por canal)


def r_fila(b):
    """🎬 Fila de montagem ligada a agenda: ver a lista, montar (um por vez, o mais proximo primeiro) e parar."""
    import fila_montagem
    canal = _ativo(b)
    f = FILA.get(canal)
    rodando = f if f and not TAREFAS.get(f["tarefa"], {}).get("fim") else None
    if b.get("parar") and rodando:
        rodando["parar"] = True
        return {"parando": True, "tarefa": rodando["tarefa"]}
    if b.get("montar"):
        if rodando:
            return {"tarefa": rodando["tarefa"]}
        def fila_(avisar, t, c):
            r = fila_montagem.montar_fila(canal, avisar=avisar, parar=lambda: st["parar"], quantos=int(b.get("quantos") or 0))
            t["msg"] = r["msg"]
        st = {"parar": False}
        r = trabalho("fila", fila_, "Lendo a agenda…", pesada=True)
        st["tarefa"] = r["tarefa"]
        FILA[canal] = st
        return r
    return {"lista": fila_montagem.lista(canal), "tarefa": rodando["tarefa"] if rodando else None}


def r_diario(b):
    if b.get("limpar"):
        diario.limpar()
    return {"linhas": diario.ler(), "dias": diario.DIAS}


def r_modos(b):
    canal = _ativo(b)
    if b.get("etapa"):
        return automatico.definir_modo(canal, b["etapa"], b.get("modo"))
    return automatico.modos(canal)


AUTO = {}  # canal -> id da tarefa da fila automatica


def _iniciar_fila(canal):
    automatico.VERSAO_APP = VERSAO
    def fila_(avisar, t_, c):
        t_["msg"] = automatico.rodar(canal, c, avisar, postar_tema=_postar_auto)
    AUTO[canal] = trabalho("auto", fila_, "Começando a fila…", pesada=True)["tarefa"]
    return AUTO[canal]


ESPERANDO_VEZ = set()  # canais com tema para continuar assim que o trabalho de agora terminar


def _continuar_tema(canal, tid, rodando):
    """Menu "Continuar de onde parou": corrige e segue no automatico, sem abrir outra tela (13/12/2026, usuario)."""
    if automatico.recomecar(canal, tid) == "rodando":
        return "Este tema já está sendo feito agora."
    if rodando:
        return "Erro limpo. Ele recomeça sozinho assim que o vídeo de agora terminar."
    if not _ocupado():
        _iniciar_fila(canal)
        return "Continuando de onde parou, no automático."
    if canal not in ESPERANDO_VEZ:
        ESPERANDO_VEZ.add(canal)

        def esperar():
            try:
                while True:
                    while _ocupado():
                        time.sleep(3)
                    t = AUTO.get(canal)
                    if (t and not TAREFAS.get(t, {}).get("fim")) or not any(x["status"] == "espera" for x in automatico.ler(canal)["itens"]):
                        return
                    try:
                        _iniciar_fila(canal)
                        return
                    except ValueError:  # outro trabalho entrou na frente
                        time.sleep(3)
            finally:
                ESPERANDO_VEZ.discard(canal)
        threading.Thread(target=esperar, daemon=True).start()
    return "Erro limpo. Há outro trabalho em andamento; ele recomeça sozinho quando chegar a vez."


def r_auto(b):
    """▶ Modo automatico: escolher temas, iniciar, continuar e acompanhar. Nada e postado."""
    canal = _ativo(b)
    t = AUTO.get(canal)
    rodando = t if t and not TAREFAS.get(t, {}).get("fim") else None
    if b.get("tirar"):
        automatico.tirar(canal, b["tirar"], parado=not rodando)
    if b.get("tirar_short"):
        automatico.tirar_short(canal, b["tirar_short"])
    if b.get("cancelar_tudo") and not rodando:
        automatico.cancelar_tudo(canal)
    if b.get("continuar_tema"):
        return {"msg": _continuar_tema(canal, b["continuar_tema"], rodando)}
    if b.get("iniciar") and rodando:  # ja produzindo: os marcados entram na fila
        automatico.criar(canal, b["iniciar"])
    elif (b.get("iniciar") or b.get("continuar_fila")) and not rodando:
        if _ocupado():
            raise ValueError("Já há uma montagem ou fila rodando. Espere terminar ou cancele a que está aberta.")
        if b.get("iniciar"):
            automatico.criar(canal, b["iniciar"])
        rodando = _iniciar_fila(canal)
    return {"fila": automatico.ler(canal), "conta": automatico.contagem(canal), "escolhas": [x for x in automatico.escolhas(canal) if x["id"] not in automatico.na_fila(canal)], "tarefa": rodando,
            "estado": TAREFAS.get(rodando) if rodando else None}


ETAPA_DO_TIPO = {"robo": "audio", "audio": "audio", "capa": "capa", "cenas": "cenas", "video": "montagem"}


def _agora(canal):
    """Etapas rodando agora pelo botao (Montar, Gerar e baixar pela Suno, capa...): {tema: (etapa, pct)}."""
    out = {}
    for k, r in list(RODANDO.items()):
        t = TAREFAS.get(r.get("tarefa")) or {"fim": True}
        if k.startswith(canal + "|") and not t.get("fim") and r.get("tipo") in ETAPA_DO_TIPO:
            out[k.split("|", 1)[1]] = (ETAPA_DO_TIPO[r["tipo"]], min(99, int(t.get("pct") or 0)))
    return out


def _etapas_agora(canal, tid):
    """Etapas deste tema sendo feitas agora, pelo botao ou pelo automatico (para piscar nas abas do tema)."""
    out = {_agora(canal)[tid][0]} if tid in _agora(canal) else set()
    if AUTO.get(canal) and not TAREFAS.get(AUTO[canal], {}).get("fim"):
        for i in automatico.ler(canal)["itens"]:
            if i["tema_id"] == tid:
                out |= {k.replace("_short", "") for k, e in i["etapas"].items() if e.get("status") == "rodando"}
    return sorted(out)


def r_painel(b):
    """Lista da Producao (visual novo) e capas da fila, de cima para baixo."""
    import painel
    canal = _ativo(b)
    if b.get("so_capas"):
        return {"capas": painel.capas(canal)}
    if b.get("agora"):
        return {"etapas": _etapas_agora(canal, b["agora"])}
    if b.get("gerar_capas"):
        def fazer(avisar, t, c):
            t["msg"] = painel.gerar_capas(canal, avisar, quantos=int(b.get("quantos") or 0))
        CAPAS_FILA[canal] = trabalho("capas", fazer, "Criando as capas da fila…", pesada=True)["tarefa"]
    tid = CAPAS_FILA.get(canal)
    t = TAREFAS.get(tid) if tid else None
    return {"lista": painel.lista(canal, rodando=bool(AUTO.get(canal) and not TAREFAS.get(AUTO[canal], {}).get("fim")), agora=_agora(canal)), "sem_capa": len(painel.sem_capa(canal)),
            "capas_tarefa": tid if t and not t.get("fim") else None, "capas_estado": t}


CAPAS_FILA = {}  # canal -> tarefa "gerar as capas da fila"


def r_cenas(b):
    """🎞 Cenas: abrir o site na janela do robo para o login (1a vez) e buscar as cenas de um tema agora."""
    import cenas_robo
    canal = _ativo(b)
    if b.get("abrir_site") == "nuivi":  # Configuracoes: entrar na NUIVI uma vez na janela do robo
        import robo_suno
        import robo_nuivi
        robo_suno.abrir(robo_nuivi.ESTUDIO)
        robo_suno._cmd_browser("Target.createTarget", url=robo_nuivi.ESTUDIO)
        return {"ok": True}
    if b.get("abrir_site") in cenas_robo.SITES:
        s = cenas_robo._sites()
        s.pop(b["abrir_site"], None)
        canais.gravar_json(cenas_robo._SITES_ARQ, s)
        cenas_robo.primeiro_uso(b["abrir_site"])
        return {"ok": True}
    if b.get("buscar"):
        tarefa = "cen" + str(int(time.time() * 1000))
        TAREFAS[tarefa] = t = {"fim": False, "pct": 1, "msg": "Preparando as cenas…"}

        def rodar_c():
            try:
                n = cenas_robo.captar(canal, b["buscar"], avisar=lambda p, m: t.update(pct=int(p), msg=m), pedida=b.get("fonte"))
                t["msg"] = f"{n} cena(s) prontas em 03_Cenas."
                _fechar_janelas()
            except Exception as e:
                t["erro"] = str(e)
            t["fim"] = True
        threading.Thread(target=rodar_c, daemon=True).start()
        return {"tarefa": tarefa}
    return {"fonte": cenas_robo.fonte_do_canal(canal), "escolhida": cenas_robo.config(canal)["fonte"], "fontes": cenas_robo.FONTES}


def r_capas(b):
    """🖼 Padrao de Capas: modelos por serie, 16:9 e 9:16."""
    import capas
    canal = _ativo(b)
    if b.get("acao"):
        return capas.acao(canal, b, ia.olhar_json)
    capas.ler_padrao_do_thumbs(canal, ia.olhar_json if ia.tem("olhar") else None)
    return capas.estado(canal)


def r_downloads(b):
    """Historico de downloads (09/12/2026): lista do canal ativo; "mostrar" abre o Explorer num caminho que ESTA no historico."""
    import historico_downloads as hd
    canal = _ativo(b)
    if b.get("limpar"):
        return {"limpos": hd.limpar(canal)}
    itens = hd.ler(canal)
    if b.get("mostrar"):
        ok = {x.get(k) for x in itens for k in ("origem", "destino") if x.get(k)}
        if b["mostrar"] not in ok:
            raise ValueError("Esse caminho não está no histórico.")
        c = b["mostrar"]
        if os.path.exists(c):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(c)])
        else:
            subprocess.Popen(["explorer", os.path.dirname(os.path.normpath(c))])
        return {"ok": True}
    return {"itens": list(reversed(itens))[:400], "total": len(itens)}


def r_bloqueio(b):
    """Frases que nunca vao para a legenda e licoes de imagem do canal."""
    import conferencia
    import erros
    pc = canais.pasta_do_canal(_ativo(b)) if b.get("canal") else None
    arq = os.path.join(pc, "00_Ficha_do_Canal", "licoes.json") if pc else None
    if "licoes" in b and arq:
        return {"licoes": erros.gravar_licoes(arq, str(b["licoes"]).splitlines())}
    if "frases" in b:
        return {"frases": conferencia.gravar_bloqueio(str(b["frases"]).splitlines())}
    return {"frases": conferencia.bloqueio(), "licoes": erros.licoes_do_arquivo(arq) if arq else []}


ROTAS = {"painel": r_painel, "andamento": lambda b: {**em_andamento(), "login": login_site.AGORA.get("nome")}, "login_mostrar": lambda b: {"ok": login_site.mostrar()}, "autorizacoes": r_autorizacoes, "vincular_thumbs": r_vincular_thumbs, "identidade": r_identidade, "abrir_identidade": r_abrir_identidade, "numeros": r_numeros, "postados": r_postados, "desempenho": r_desempenho, "diario": r_diario, "postar": r_postar, "bloqueio": r_bloqueio, "controle": r_controle, "modos": r_modos, "auto": r_auto, "downloads": r_downloads, "capas": r_capas, "cenas": r_cenas, "fila": r_fila, "musicas": r_musicas, "estado": r_estado, "producao": r_producao, "ia": r_ia, "modelo": r_modelo, "conectar": r_conectar, "tarefa": r_tarefa, "tarefa_tema": r_tarefa_tema, "usar": r_usar, "temas": r_temas, "agenda": r_agenda, "criar_pasta": r_criar_pasta, "desconectar": r_desconectar,
         "inicio": r_inicio, "config": r_config, "abrir_pasta": r_abrir_pasta, "abrir_link": r_abrir_link,
         "ultima": r_ultima, "atualizar": r_atualizar, "energia": r_energia, "produzidos": r_produzidos, "editor": r_editor}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _env(self, cod, corpo, tipo="application/json; charset=utf-8"):
        if isinstance(corpo, (dict, list)):
            corpo = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
        self.send_response(cod)
        self.send_header("Content-Type", tipo)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        caminho = urlparse(self.path).path
        if caminho == "/acordar":  # so do proprio PC (127.0.0.1); so acende a tela e segura o PC acordado
            energia.manter_acordado()
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
            return
        if caminho == "/ocupado":  # o instalador pergunta antes de fechar o app; so do proprio PC, so responde 1 ou 0
            self.send_response(200); self.end_headers(); self.wfile.write(b"1" if em_andamento()["ocupado"] else b"0")
            return
        if caminho in ("/", "/index.html"):
            with open(os.path.join(WEB, "index.html"), "rb") as f:
                html = f.read().replace(b"__TOKEN__", TOKEN.encode())
            return self._env(200, html, "text/html; charset=utf-8")
        if caminho == "/mini":  # miniatura de uma cena/capa do tema (linha do tempo do editor)
            q = parse_qs(urlparse(self.path).query)
            if (q.get("k") or [""])[0] != TOKEN:
                return self._env(403, {"erro": "acesso negado"})
            try:
                import montar_video
                arq = montar_video.arquivo_do_tema(q["c"][0], q["t"][0], q["f"][0])
                from PIL import Image
                import io
                larg = int((q.get("w") or ["320"])[0])
                chave = (arq, os.path.getmtime(arq), larg)
                if chave not in MINIS:  # a mesma miniatura nao e refeita a cada vez que a tela abre
                    with Image.open(arq) as im:
                        im.draft("RGB", (larg, larg))
                        im = im.convert("RGB")
                        im.thumbnail((larg, 1000))
                        buf = io.BytesIO()
                        im.save(buf, "JPEG", quality=82)
                    MINIS[chave] = buf.getvalue()
                self.send_response(200)  # o navegador guarda a miniatura: a linha do tempo nao pisca a cada ajuste
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "max-age=600")
                self.end_headers()
                self.wfile.write(MINIS[chave])
                return
            except Exception as e:
                return self._env(404, {"erro": str(e)})
        if caminho == "/previa":  # vídeo da prévia de 30 s (com suporte a avançar/voltar no player)
            q = parse_qs(urlparse(self.path).query)
            if (q.get("k") or [""])[0] != TOKEN:
                return self._env(403, {"erro": "acesso negado"})
            try:
                import montar_video
                if q["f"][0] == "audio":  # so o audio do corte do Short
                    arq = montar_video.audio_do_corte(q["c"][0], q["t"][0], q["a"][0], q["i"][0], q["d"][0])
                elif q["f"][0] == "inteiro":
                    import trecho
                    arq = trecho.audio_inteiro(q["c"][0], q["t"][0], q["a"][0])
                else:
                    arq = montar_video.arquivo_previa(q["c"][0], q["t"][0], q["f"][0])
                tam = os.path.getsize(arq)
                ini, fim = 0, tam - 1
                rg = self.headers.get("Range")
                if rg and rg.startswith("bytes="):
                    a, _, z = rg[6:].partition("-")
                    ini = int(a or 0)
                    fim = int(z) if z else tam - 1
                fim = min(fim, tam - 1)
                with open(arq, "rb") as f:
                    f.seek(ini)
                    corpo = f.read(fim - ini + 1)
                self.send_response(206 if rg else 200)
                self.send_header("Content-Type", "audio/mpeg" if arq.endswith(".mp3") else "video/mp4")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(len(corpo)))
                if rg:
                    self.send_header("Content-Range", f"bytes {ini}-{fim}/{tam}")
                self.end_headers()
                self.wfile.write(corpo)
                return
            except Exception as e:
                return self._env(404, {"erro": str(e)})
        if caminho == "/erro_foto":  # foto do relatorio de erros
            q = parse_qs(urlparse(self.path).query)
            if (q.get("k") or [""])[0] != TOKEN:
                return self._env(403, {"erro": "acesso negado"})
            try:
                import erros
                _, tm = producao._tema(q["c"][0], q["t"][0])
                with open(os.path.join(erros.pasta_fotos(tm["pasta"]), os.path.basename(q["f"][0])), "rb") as fh:
                    dados = fh.read()
            except Exception:
                return self._env(404, {"erro": "sem foto"})
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)
            return
        if caminho == "/video":  # video produzido, para assistir inteiro (com avancar/voltar)
            q = parse_qs(urlparse(self.path).query)
            if (q.get("k") or [""])[0] != TOKEN:
                return self._env(403, {"erro": "acesso negado"})
            try:
                _, tm = producao._tema(q["c"][0], q["t"][0])
                arq = os.path.join(producao._sub(tm["pasta"], "video_final"), os.path.basename(q["f"][0]))
                tam = os.path.getsize(arq)
                ini, fim = 0, tam - 1
                rg = self.headers.get("Range")
                if rg and rg.startswith("bytes="):
                    a, _, z = rg[6:].partition("-")
                    ini = int(a) if a else max(0, tam - int(z))
                    fim = min(int(z), tam - 1) if a and z else tam - 1
                f = open(arq, "rb")
            except Exception as e:
                return self._env(404, {"erro": str(e)})
            with f:
                self.send_response(206 if rg else 200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(fim - ini + 1))
                if rg:
                    self.send_header("Content-Range", f"bytes {ini}-{fim}/{tam}")
                self.end_headers()
                f.seek(ini)
                falta = fim - ini + 1
                try:
                    while falta > 0:
                        parte = f.read(min(1 << 18, falta))
                        if not parte:
                            break
                        self.wfile.write(parte)
                        falta -= len(parte)
                except OSError:  # o player fechou a conexao ao pular
                    pass
            return
        if caminho == "/capa_previa":  # capa esperando aprovacao
            q = parse_qs(urlparse(self.path).query)
            if (q.get("k") or [""])[0] != TOKEN:
                return self._env(403, {"erro": "acesso negado"})
            try:
                import capa_robo
                arq = capa_robo.arquivo_previa(producao.pasta_tema(q["c"][0], q["t"][0])[0], q["f"][0])
                with open(arq, "rb") as f:
                    return self._env(200, f.read(), "image/png")
            except Exception as e:
                return self._env(404, {"erro": str(e)})
        if caminho == "/capa_tema":  # capa do tema nas listas (so le: nao poe o tema em producao)
            q = parse_qs(urlparse(self.path).query)
            if (q.get("k") or [""])[0] != TOKEN:
                return self._env(403, {"erro": "acesso negado"})
            try:
                import painel
                from PIL import Image
                import io
                arq = painel.arquivo_capa(q["c"][0], q["t"][0], (q.get("f") or ["longo"])[0])
                chave = (arq, os.path.getmtime(arq), "tema")
                if chave not in MINIS:
                    with Image.open(arq) as im:
                        im = im.convert("RGB")
                        im.thumbnail((440, 440))
                        buf = io.BytesIO()
                        im.save(buf, "JPEG", quality=84)
                    MINIS[chave] = buf.getvalue()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "max-age=86400")
                self.end_headers()
                self.wfile.write(MINIS[chave])
                return
            except Exception as e:
                return self._env(404, {"erro": str(e)})
        if caminho == "/capa_ref":  # miniatura de um modelo de capa
            q = parse_qs(urlparse(self.path).query)
            if (q.get("k") or [""])[0] != TOKEN:
                return self._env(403, {"erro": "acesso negado"})
            try:
                import capas
                arq = capas.arquivo_ref(q["c"][0], q["f"][0])
                ext = arq.rsplit(".", 1)[-1]
                with open(arq, "rb") as f:
                    return self._env(200, f.read(), "image/" + ("jpeg" if ext == "jpg" else ext))
            except Exception as e:
                return self._env(404, {"erro": str(e)})
        if caminho in ("/icone.png", "/favicon.ico"):
            with open(os.path.join(WEB, "icone.png"), "rb") as f:
                return self._env(200, f.read(), "image/png")
        self._env(404, {"erro": "não encontrado"})

    def do_POST(self):
        if self.headers.get("X-Token") != TOKEN:
            return self._env(403, {"erro": "acesso negado"})
        nome = urlparse(self.path).path.strip("/").removeprefix("api/")
        fn = ROTAS.get(nome)
        if not fn:
            return self._env(404, {"erro": "rota desconhecida"})
        if nome not in ("tarefa", "andamento"):
            print(time.strftime("%H:%M:%S"), "pedido:", nome, flush=True)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            b = json.loads(self.rfile.read(n) or b"{}")
            if isinstance(b, dict) and b.get("gerar"):  # criacao que responde na hora, sem tarefa na tela
                with _Quieto(f"criando com a IA ({b['gerar']})…"):
                    r = fn(b)
            else:
                r = fn(b)
            self._env(200, r)
        except PrecisaReconectar as e:
            diario.anotar(f"ERRO ({nome}): {e}")
            self._env(401, {"erro": str(e), "reconectar": True})
        except (ValueError, ia.ErroIA) as e:
            diario.anotar(f"Aviso na tela ({nome}): {e}")
            self._env(400, {"erro": str(e)})
        except Exception as e:
            traceback.print_exc()
            diario.erro(f"Erro inesperado ({nome})", e)
            import desempenho
            self._env(500, {"erro": f"Erro inesperado: {desempenho.sem_enderecos(e)}"})


def _abrir_janela(porta, arq):
    for c in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if os.path.exists(c):
            subprocess.Popen([c, f"--app=http://127.0.0.1:{porta}/", f"--user-data-dir={os.path.join(os.path.dirname(arq), 'janela')}",
                              "--window-size=1400,900", "--no-first-run"])
            return


def _ja_aberto(arq):
    """Outra copia do app ja esta rodando? Entao so mostra a janela dela e esta copia fecha (1.0.8)."""
    import sys
    import urllib.request
    try:
        porta = int(open(arq, encoding="utf-8").read().strip())
        urllib.request.urlopen(f"http://127.0.0.1:{porta}/", timeout=2).read(10)
    except Exception:
        return False
    if energia.acordado_pelo_app():
        try:  # o app ja aberto acende a tela e segura o PC acordado (esta copia vai fechar)
            urllib.request.urlopen(f"http://127.0.0.1:{porta}/acordar", timeout=15).read(10)
        except Exception as e:
            print("avisar o app aberto:", e)
    _abrir_janela(porta, arq)
    print("ja estava aberto na porta", porta, "- so mostrei a janela")
    sys.exit(0)


def _icone_da_barra():
    """O .exe 1.0.0 saiu com o desenho do Radar dentro. O programa de abrir (que nao muda na leve) marca a janela
    com o icone do .exe a cada 9 s; aqui trocamos essa funcao pela mesma, mas com o icone do Modela (web/modela.ico)."""
    import sys
    for _ in range(240):  # espera o programa de abrir definir a funcao dele (com muitos temas passa de 1,5 s)
        if hasattr(sys.modules.get("__main__"), "separar_da_barra"):
            break
        time.sleep(0.5)
    ico = os.path.join(WEB, "modela.ico")
    principal = sys.modules.get("__main__")
    if not principal or not os.path.exists(ico) or not hasattr(principal, "separar_da_barra"):
        return

    def separar_da_barra():
        try:
            import win32gui
            from win32com.propsys import propsys, pscon

            def cada(h, _):
                if win32gui.GetClassName(h) == "Chrome_WidgetWin_1" and win32gui.GetWindowText(h).startswith(("Modela Canal", "YouTube Model")):
                    ps = propsys.SHGetPropertyStoreForWindow(h, propsys.IID_IPropertyStore)
                    ps.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType("AmaroAndre.ModelaCanal.M"))
                    ps.SetValue(pscon.PKEY_AppUserModel_RelaunchIconResource, propsys.PROPVARIANTType(ico + ",0"))
                    ps.SetValue(pscon.PKEY_AppUserModel_RelaunchDisplayNameResource, propsys.PROPVARIANTType("YouTube Model"))
                    ps.SetValue(pscon.PKEY_AppUserModel_RelaunchCommand, propsys.PROPVARIANTType(f'"{sys.executable}"'))
                    ps.Commit()
                return True
            win32gui.EnumWindows(cada, None)
        except Exception as e:
            print("barra:", e)
    principal.separar_da_barra = separar_da_barra
    for _ in range(20):  # a janela demora a aparecer: marca assim que abrir, para cair no icone fixado
        separar_da_barra()
        time.sleep(0.5)


def _tem_janela():
    """Existe a janela do Modela na tela (minimizada conta)? Processo escondido do Edge nao conta."""
    import win32gui
    achou = []

    def cada(h, _):
        if (win32gui.IsWindowVisible(h) and win32gui.GetClassName(h) == "Chrome_WidgetWin_1"
                and win32gui.GetWindowText(h).startswith(("Modela Canal", "YouTube Model"))):
            achou.append(h)
        return True
    win32gui.EnumWindows(cada, None)
    return bool(achou)


def _encerrar():
    """Fechou a janela: o programa para de verdade (a fila fica gravada para continuar depois)."""
    print("janela fechada: encerrando o programa", flush=True)
    diario.anotar("Janela fechada: o app parou. A fila fica gravada." if _ocupado() is None
                  else "Janela fechada NO MEIO de uma tarefa: o app parou. Ao abrir, a fila continua sozinha.")
    try:
        automatico._fechar_janelas()
    finally:
        subprocess.run(["taskkill", "/pid", str(os.getpid()), "/t", "/f"], creationflags=0x08000000)


def _retomar_filas(espera=40, passo=10):
    """App ou PC fechou no meio: a fila volta sozinha, um canal por vez (13/12/2026, usuario: sem clique no automatico)."""
    import postar
    automatico.VERSAO_APP = VERSAO
    try:
        lista = [x["canal"] for x in _contas() if x["concluida"]]
        volta = bool(automatico.para_retomar(lista)) or any(postar.para_retomar(c) for c in lista)
    except Exception:
        volta = False
    if volta:  # o aviso ja fica vermelho na espera, e nao so quando a fila comeca
        with _Quieto("retomando de onde parou, em instantes…"):
            time.sleep(espera)
    else:
        time.sleep(espera)
    try:
        for c in automatico.para_retomar([x["canal"] for x in _contas() if x["concluida"]]):
            while _ocupado():
                time.sleep(passo)
            if not automatico.para_retomar([c]):
                continue  # ja terminou ou a pessoa cancelou
            diario.anotar("A fila tinha parado sem terminar: continuando sozinha de onde parou.")
            _iniciar_fila(c)
    except Exception as e:
        diario.erro("Não consegui continuar a fila sozinho", e)
    try:
        _retomar_interrompidos(passo)
    except Exception as e:
        diario.erro("Não consegui continuar o envio interrompido", e)


def _pergunta_fechar(msg, segundos=60):
    """True = fechar mesmo assim. O botao ja marcado e o NAO; sem resposta = nao fecha."""
    import ctypes
    return ctypes.windll.user32.MessageBoxTimeoutW(
        None, f"Há um processo em andamento:\n\n{msg}\n\nSe fechar agora, ele para no meio. Quer fechar mesmo assim?\n\n"
        "NÃO = continuar trabalhando (recomendado)\nSIM = fechar; ele continua de onde parou quando você abrir o app",
        "YouTube Model: não feche agora", 0x4 | 0x30 | 0x100 | 0x1000 | 0x10000, 0, int(segundos) * 1000) == 6


def _reabrir():
    with open(_arq_porta(), encoding="utf-8") as f:
        _abrir_janela(int(f.read().strip()), _arq_porta())


def _arq_porta():
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "ModelaCanal", "porta.txt")


def _trava_do_x(perguntar=_pergunta_fechar, reabrir=_reabrir):
    """Clicou no X no meio de um trabalho (13/12/2026, usuario): o trabalho NAO para; pergunta e diz qual e.
    Devolve True quando e para encerrar."""
    a = em_andamento()
    if not a["ocupado"]:
        return False  # segue a regra de sempre
    if perguntar(a["msg"]):
        return True
    if not em_andamento()["ocupado"]:
        return True  # terminou enquanto a pergunta estava na tela
    diario.anotar(f"O X foi clicado no meio de um trabalho ({a['msg']}): o app continuou trabalhando.")
    reabrir()
    return None


def _vigiar_janela(tem=_tem_janela, encerrar=_encerrar, espera=1, limite=15, trava=_trava_do_x):
    vista, sem = False, 0
    while True:
        time.sleep(espera)
        try:
            aberta = tem()
        except Exception as e:
            print("vigia da janela desligado:", e, flush=True)
            return
        vista, sem = vista or aberta, 0 if aberta else sem + 1
        if vista and sem == 2:
            try:
                r = trava()
            except Exception as e:
                diario.erro("Aviso de processo em andamento", e)
                r = False
            if r:
                return encerrar()
            if r is None:  # ficou trabalhando: espera a janela nova aparecer
                sem = -30
                continue
        if vista and sem >= limite:  # ~15 s sem janela
            return encerrar()


def iniciar(porta=0):
    import sys
    if energia.acordado_pelo_app() and not energia.abrir_agora():
        print("aberto pela tarefa fora do dia/hora marcados: nao abro", flush=True)
        sys.exit(0)
    if energia.acordado_pelo_app():
        energia.manter_acordado()  # vale enquanto este app roda; se ja havia um aberto, _ja_aberto avisa aquele
    threading.Thread(target=energia.atualizar_tarefa_antiga, daemon=True).start()
    threading.Thread(target=_icone_da_barra, daemon=True).start()
    if getattr(sys, "frozen", False):  # so no programa instalado
        threading.Thread(target=_vigiar_janela, daemon=True).start()
        threading.Thread(target=_retomar_filas, daemon=True).start()
        threading.Thread(target=_terminar_studio, daemon=True).start()
        threading.Thread(target=_vigiar_o_dia, daemon=True).start()
    arq = _arq_porta()
    if not porta:
        _ja_aberto(arq)
    diario.anotar(f"App aberto (versão {VERSAO}).")
    try:  # todo canal conectado, novo ou antigo: cada tema ativo com a sua pasta e as 6 subpastas (12/12/2026)
        for c in _contas():
            if c["concluida"]:
                temas.atualizar_ano(c["canal"])
                n = temas.garantir_pastas(c["canal"])
                if n:
                    diario.anotar(f"{c['nome']}: {n} tema(s) ganharam a pasta própria com as subpastas.")
    except Exception as e:
        diario.erro("Pastas dos temas: não consegui conferir agora", e)
    srv = ThreadingHTTPServer(("127.0.0.1", porta), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with open(arq, "w", encoding="utf-8") as f:
            f.write(str(srv.server_address[1]))
    except OSError:
        pass
    return srv
