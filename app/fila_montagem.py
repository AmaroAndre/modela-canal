r"""FILA DE MONTAGEM LIGADA A AGENDA (06/12/2026, "um editor so").

O editor monta SO com as musicas/imagens do tema da postagem agendada. A fila e a propria agenda:
- entram os temas da agenda (sem os ja programados no YouTube e sem os cortes de Short) em ordem de data;
- o mais proximo de ser postado monta primeiro (regra da fila de prioridade, V61); sem data vai para o fim;
- um video por vez; cada tema precisa de cenas (03_Cenas) e de musica (01_Audio, ou a biblioteca no modo
  "Completar"); quem ainda nao tem fica na lista com o que falta e e pulado;
- 1 video por capa (paisagem) do tema (usuario, 06/12/2026): cada video que falta e um item da fila; o tema vira
  📦 Produzido quando todos os videos dele estao prontos;
- erro num tema: tenta 1 vez de novo e segue para o proximo; "Parar" termina depois do passo atual do motor.
O resultado de cada tema fica em 04_Agenda\fila_montagem.json (para a tela mostrar depois).
"""
import os
import time

import canais
import controle
import producao

EXT_VID = (".mp4", ".mov", ".mkv", ".webm", ".m4v")


def _arq(canal):
    return os.path.join(producao.pastas.sub(canais.pasta_do_canal(canal), "agenda"), "fila_montagem.json")


def _registro(canal):
    return canais.ler_json(_arq(canal), {"temas": {}})


def _gravar_res(canal, tid, **kw):
    d = _registro(canal)
    d["temas"][tid] = {**d["temas"].get(tid, {}), **kw, "em": time.strftime("%d/%m/%Y %H:%M")}
    canais.gravar_json(_arq(canal), d)


def _arqs(pasta, k, ext):
    p = producao.pastas.tema_caminho(pasta, k)
    return [f for f in os.listdir(p) if f.lower().endswith(ext) and not f.startswith(".")] if os.path.isdir(p) else []


def falta_do_tema(canal, t, modo, tem_biblioteca, robo_cenas=False):
    """O que falta para montar (lista vazia = pronto). Nao cria pasta nenhuma."""
    pasta = t.get("pasta")
    if not pasta or not os.path.isdir(pasta):
        return ["produção não começou"]
    import musicas
    import montar_video
    if t.get("situacao") == "sugerido" and not _arqs(pasta, "audio", musicas.EXT_AUD):
        return ["produção não começou"]  # a pasta ja nasce com o tema (12/12/2026): pasta vazia nao e producao
    falta = []
    if not _arqs(pasta, "audio", musicas.EXT_AUD) and not (modo == "completar" and tem_biblioteca):
        falta.append("áudio (01_Audio)")
    if not _arqs(pasta, "cenas", montar_video.EXT_IMG + montar_video.EXT_VID) and not robo_cenas:
        falta.append("cenas (03_Cenas)")
    return falta


def lista(canal):
    """Temas da agenda em ordem de postagem, com a situacao de cada um na fila."""
    import agenda
    import musicas
    import temas
    v = agenda.visao(canal)
    por_id = {t["id"]: t for t in temas.ler(canal)["temas"]}
    itens = sorted([x for x in v["itens"] if x.get("tema_id") and not x.get("youtube") and not x.get("corte")],
                   key=lambda x: x.get("quando") or "9999")  # o que posta primeiro monta primeiro
    itens += [dict(x, quando=None) for x in v.get("sem_data") or []]
    cfg = musicas.config(canal)
    tem_bib = cfg["modo"] == "completar" and bool(musicas.biblioteca(canal))
    import cenas_robo
    robo = cenas_robo.fonte_do_canal(canal) != "eu"  # o robo arruma as cenas: tema sem cenas nao fica parado
    import automatico
    reg, out, vistos = _registro(canal)["temas"], [], automatico.na_fila(canal)  # na fila automatica: nao repete aqui
    for x in itens:
        t = por_id.get(x["tema_id"])
        if not t or t["id"] in vistos or t.get("situacao") not in ("sugerido", "produzindo"):
            continue
        vistos.add(t["id"])
        pasta = t.get("pasta")
        import montar_video
        vids = montar_video.videos_do_tema(pasta) if pasta and os.path.isdir(pasta) else [{"i": 0, "pronto": False}]
        falta = falta_do_tema(canal, t, cfg["modo"], tem_bib, robo)
        sem_cenas = bool(pasta and os.path.isdir(pasta) and not _arqs(pasta, "cenas", montar_video.EXT_IMG + montar_video.EXT_VID))
        for v in vids:  # 1 video por capa (usuario, 06/12/2026)
            if v["pronto"]:
                continue
            chave = t["id"] if not v["i"] else f"{t['id']}#{v['i'] + 1}"
            out.append({"tema_id": t["id"], "capa_i": v["i"], "capas": len(vids),
                        "titulo": t["titulo"] + (f" — capa {v['i'] + 1} de {len(vids)}" if len(vids) > 1 else ""),
                        "numero": t.get("numero"), "quando": x.get("quando"), "atrasado": bool(x.get("atrasado")),
                        "falta": falta, "pronto": not falta, "chave": chave, "ultimo": reg.get(chave),
                        "buscar_cenas": robo and sem_cenas})
    return out


def _tem_cenas(canal, tid):
    import montar_video
    pasta, _ = producao.pasta_tema(canal, tid)
    return bool(_arqs(pasta, "cenas", montar_video.EXT_IMG + montar_video.EXT_VID))


def montar_fila(canal, avisar=lambda p, m: None, parar=lambda: False, quantos=0, montar=None, captar=None):
    """Monta, um por vez, os temas prontos na ordem da agenda. quantos=0: todos os prontos."""
    if montar is None:
        import montar_video
        montar = montar_video.montar_completo  # o longo primeiro, depois o Short
    feitos, erros = [], []
    fila = [x for x in lista(canal) if x["pronto"]]
    if quantos:
        fila = fila[:quantos]
    if not fila:
        avisar(100, "Nenhum tema pronto para montar (falta áudio ou cenas). Veja a lista da fila.")
        return {"feitos": [], "erros": [], "msg": "Nenhum tema pronto para montar."}
    for n, x in enumerate(fila):
        if parar():
            break
        rot = f"[{n + 1} de {len(fila)}] {x['titulo']}" + (f" (posta {x['quando'][8:10]}/{x['quando'][5:7]} {x['quando'][11:16]})" if x["quando"] else "")
        base = int(100 * n / len(fila))
        aviso = lambda p, m, r=rot, b=base: avisar(b + int(p / len(fila)), f"{r}: {m}")
        _gravar_res(canal, x["chave"], status="montando")
        conf, erro = None, ""
        try:
            if x.get("buscar_cenas") and not _tem_cenas(canal, x["tema_id"]):  # sem lacuna: o robo busca as cenas antes
                try:
                    import cenas_robo
                    (captar or cenas_robo.captar)(canal, x["tema_id"], avisar=aviso)
                except Exception as e:
                    _gravar_res(canal, x["chave"], status="erro", erro=f"cenas: {e}")
                    erros.append(f"{x['titulo']}: cenas: {e}")
                    continue
            for tentativa in (1, 2):  # erro: tenta 1 vez de novo sozinho
                try:
                    conf = montar(canal, x["tema_id"], avisar=aviso, parar=parar, capa_i=x["capa_i"])
                    break
                except Exception as e:
                    erro = str(e)
                    if parar():
                        break
                    aviso(0, f"deu erro ({erro}); tentando de novo…" if tentativa == 1 else f"erro de novo: {erro}")
            if conf:
                _gravar_res(canal, x["chave"], status="pronto" if conf.get("ok") else "conferir",
                            problemas=conf.get("problemas") or [], mb=conf.get("mb"))
                feitos.append(x["titulo"])
            else:
                _gravar_res(canal, x["chave"], status="parado" if parar() else "erro", erro=erro)
                if not parar():
                    erros.append(f"{x['titulo']}: {erro}")
        except controle.Cancelado:
            c = controle.atual()
            _gravar_res(canal, x["chave"], status="parado", erro="cancelado por você")
            if not c or c.cancelar == "tudo":
                break
            c.cancelar, c.pausado = "", False
    try:
        producao.conferir_produzidos(canal)  # os montados viram 📦 Produzidos com o lugar fixo na agenda
    except Exception:
        pass
    msg = (f"{len(feitos)} vídeo(s) montado(s)" + (f"; {len(erros)} com erro" if erros else "")
           + ("; parado por você" if parar() else "") + ".")
    avisar(100, msg)
    return {"feitos": feitos, "erros": erros, "msg": msg}
