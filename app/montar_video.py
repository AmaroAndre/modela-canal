r"""MONTAR O VIDEO de um tema, dentro do Modela (06/12/2026: o editor do Automatc Editor passou para ca; um editor so).
Le a pasta do tema: 01_Audio (musicas na ordem), 02_Capa (abertura), 03_Cenas (fundo) e monta com o motor.py
(o mesmo motor testado no Automatc Editor) o video em 06_Video_Final. Imagens de formato diferente sao enquadradas
sozinhas (enquadrar.py: rosto ou o destaque da imagem). O que vai por cima (legenda, marca d'agua etc.) vem do editor.
"""
import os

import enquadrar
import controle
import motor
import producao

EXT_IMG, EXT_VID = (".png", ".jpg", ".jpeg", ".webp", ".bmp"), (".mp4", ".mov", ".mkv", ".webm", ".m4v")
EXT_AUD = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")


def _lista(pasta, et, ext):
    d = producao.pastas.tema_sub(pasta, et)
    import re
    num = lambda f: [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", f)]  # cena_2 antes de cena_100
    return [os.path.join(d, f) for f in sorted(os.listdir(d), key=num) if f.lower().endswith(ext) and not f.startswith(".")]


def arquivo_do_tema(canal, tid, nome):
    """Caminho de uma cena ou capa do tema (so dessas pastas: nada fora do tema)."""
    pasta, _ = producao.pasta_tema(canal, tid)
    for a in _lista(pasta, "cenas", EXT_IMG) + _lista(pasta, "capa", EXT_IMG):
        if os.path.basename(a) == nome:
            return a
    raise ValueError("Arquivo não encontrado no tema.")


def _arq_ajuste(pasta, formato="16:9"):
    nome = "cenas_ajuste_short.json" if formato == "9:16" else "cenas_ajuste.json"  # um formato nao mexe no outro
    return os.path.join(producao.pastas.tema_sub(pasta, "montagem"), nome)


def gravar_ajuste(canal, tid, ajuste, formato="16:9"):
    """ajuste = {nome_do_arquivo: {esc, px, py, fundo, dur, mov} ou None (volta ao automatico)}."""
    pasta, _ = producao.pasta_tema(canal, tid)
    arq = _arq_ajuste(pasta, formato)
    d = enquadrar.base.ler_json(arq, {})
    for k, v in (ajuste or {}).items():
        if v is None:
            d.pop(k, None)
        else:
            d[k] = {**d.get(k, {}), **{x: v[x] for x in ("esc", "px", "py", "fundo", "dur", "mov", "trans") if x in v}}
    enquadrar.base.gravar_json(arq, d)


def cenas(canal, tid, formato="16:9"):
    """Lista da linha do tempo: cada cena com o enquadramento que vai para o video."""
    p, _ = projeto_do_tema(canal, tid, formato, exigir=False)
    out = [{"arq": os.path.basename(c["arq"]), "tipo": c["tipo"], "dur": c["dur"], "esc": c.get("esc", 100),
            "px": c.get("px", 0), "py": c.get("py", 0), "fundo": c.get("fundo", "preto"), "mov": c.get("mov"), "trans": c.get("trans", 1.0),
            "manual": c.get("manual", False)} for c in p["video"]]
    cap = (p.get("abertura") or {}).get("arq")
    return {"cenas": out, "capa": os.path.basename(cap) if cap else None, "musica_s": round(motor.duracao_musica(p), 1),
            "musicas": [os.path.basename(m["arq"]) for m in p["musica"]], "escolha_musicas": p.get("escolha_musicas")}


def capas_do_tema(pasta):
    """Capas do VIDEO LONGO do tema (usuario, 06/12/2026: 1 video por capa). So imagem deitada (paisagem): capa de
    Short (em pe) ou quadrada (post da Comunidade) na mesma pasta nao vira video."""
    from PIL import Image
    out = []
    d = producao.pastas.tema_caminho(pasta, "capa")
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if f.lower().endswith(EXT_IMG) and not f.startswith("."):
                try:
                    with Image.open(os.path.join(d, f)) as im:
                        if im.width > im.height * 1.15:
                            out.append(os.path.join(d, f))
                except OSError:
                    pass
    return out


def capas_em_pe(pasta):
    """Capa do Short: imagem em pe da pasta 02_Capa (a capa-short.jpg primeiro)."""
    from PIL import Image
    out = []
    d = producao.pastas.tema_caminho(pasta, "capa")
    if os.path.isdir(d):
        for f in sorted(os.listdir(d), key=lambda x: (x.lower() != "capa-short.jpg", x.lower())):
            if f.lower().endswith(EXT_IMG) and not f.startswith("."):
                try:
                    with Image.open(os.path.join(d, f)) as im:
                        if im.height > im.width * 1.15:
                            out.append(os.path.join(d, f))
                except OSError:
                    pass
    return out


MAX_SHORT = 180  # o YouTube so aceita Short ate 3 minutos


def trecho_do_short(pasta):
    """(audio, inicio, fim) escolhido para o Short, ou None."""
    t = producao.trecho_salvo(pasta)
    if not t.get("arquivo"):
        return None
    arq = os.path.join(producao.pastas.tema_sub(pasta, "audio"), t["arquivo"])
    ini, fim = float(t.get("inicio") or 0), float(t.get("fim") or 0)
    return (arq, ini, fim) if os.path.isfile(arq) and fim > ini else None


def info_trecho(canal, tid):
    from concurrent.futures import ThreadPoolExecutor
    import trecho
    pasta, _ = producao.pasta_tema(canal, tid)
    arqs = _lista(pasta, "audio", EXT_AUD)
    with ThreadPoolExecutor(6) as ex:
        durs = list(ex.map(lambda a: motor.medir(a)["dur"], arqs))
    trecho.preparar(pasta, arqs)
    return {"arquivos": [{"nome": os.path.basename(a), "dur": round(d, 1)} for a, d in zip(arqs, durs)],
            "trecho": producao.trecho_salvo(pasta), "capa": bool(capas_em_pe(pasta))}


def gravar_trecho(canal, tid, arquivo, inicio, tempo):
    """Trecho marcado na tela: onde comeca e quanto tempo (nunca passa do fim do audio)."""
    pasta, _ = producao.pasta_tema(canal, tid)
    arqs = {os.path.basename(a): a for a in _lista(pasta, "audio", EXT_AUD)}
    if arquivo not in arqs:
        raise ValueError("Escolha um áudio do tema.")
    ini, tempo = max(0.0, float(inicio)), float(tempo)
    if tempo > MAX_SHORT:
        raise ValueError("O YouTube só aceita Short de até 3 minutos.")
    fim = min(ini + tempo, motor.medir(arqs[arquivo])["dur"])
    if fim - ini < 1:
        raise ValueError("O início está no fim do áudio ou o tempo é zero.")
    opcoes = producao.trecho_salvo(pasta).get("opcoes") or []
    enquadrar.base.gravar_json(os.path.join(producao._sub(pasta, "audio"), "trecho_short.json"),
                               {"opcoes": opcoes, "arquivo": arquivo, "inicio": round(ini, 1), "fim": round(fim, 1),
                                "duracao": round(fim - ini, 1), "inicio_txt": producao.mmss(ini),
                                "fim_txt": producao.mmss(fim), "por_que": "Marcado por você na tela.", "manual": True})
    return info_trecho(canal, tid)


def audio_do_corte(canal, tid, arquivo, inicio, tempo):
    """So o audio do corte do Short, para ouvir antes (mesmo final suave do video). Nao salva o trecho."""
    import subprocess
    pasta, _ = producao.pasta_tema(canal, tid)
    arqs = {os.path.basename(a): a for a in _lista(pasta, "audio", EXT_AUD)}
    if arquivo not in arqs:
        raise ValueError("Escolha um áudio do tema.")
    ini, d = max(0.0, float(inicio)), min(float(tempo), MAX_SHORT)
    d = min(d, motor.medir(arqs[arquivo])["dur"] - ini)
    saida = os.path.join(producao.pastas.tema_sub(pasta, "montagem"), "previa_audio_short.mp3")
    subprocess.run([enquadrar.base.FFMPEG, "-v", "error", "-y", "-ss", f"{ini:.2f}", "-t", f"{d:.2f}", "-i", arqs[arquivo],
                    "-af", f"afade=t=out:st={max(0, d - 2):.2f}:d=2", "-b:a", "128k", saida], check=True,
                   creationflags=enquadrar.base.SEM_JANELA)
    return saida


def saida_do_short(pasta):
    nome = os.path.basename(pasta.rstrip("\\/"))
    return os.path.join(producao.pastas.tema_caminho(pasta, "video_final"), nome + "_short.mp4")


def _descartar(saida, tmp):
    """Cancelado: some so o que ficou pela metade (arquivos de trabalho do proprio app)."""
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        os.remove(saida[:-4] + "_montando.mp4")
    except OSError:
        pass


def montar_short(canal, tid, avisar=lambda p, m: None, parar=None):
    """O Short do tema: trecho escolhido, capa em pe, cenas em 9:16 e o ajuste da aba Short do editor."""
    import shutil
    import camadas
    import canais
    import conferencia
    import editor
    pasta, _ = producao.pasta_tema(canal, tid)
    tre = trecho_do_short(pasta)
    if not tre:
        raise ValueError("Escolha primeiro o trecho do Short (aba Short do editor).")
    if tre[2] - tre[1] > MAX_SHORT + 2:
        raise ValueError("O trecho passa de 3 minutos, o máximo de um Short.")
    p, _ = projeto_do_tema(canal, tid, "9:16")
    p["qualidade"] = (canais.config_canal(canal).get("video") or {}).get("qualidade") or "1080p"
    cfg = editor.do_tema(canal, tid, "short")
    saida = saida_do_short(pasta)
    os.makedirs(os.path.dirname(saida), exist_ok=True)
    tmp = os.path.join(os.path.dirname(saida), "_montando_short")
    parcial = saida[:-4] + "_montando.mp4"
    legenda = conferencia.Legenda(pasta)
    try:
        conf = motor.montar(p, parcial, avisar, parar, tmp, **_camadas(canal, tid, p, "short", legenda))
    except controle.Cancelado:
        _descartar(saida, tmp)
        raise
    os.replace(parcial, saida)
    shutil.rmtree(tmp, ignore_errors=True)
    conf["arquivo"] = saida
    total, t, ficam = motor.duracao_total(p), float((p.get("abertura") or {}).get("dur") or 0), []
    for c in p["video"]:
        if t + c["dur"] / 2 >= total - 0.5:  # a cena nem chega ao meio dentro do Short
            if not ficam:
                ficam.append({**c, "dur": max(1.0, total - t)})
            break
        ficam.append(c)
        t += c["dur"] - float(c.get("trans") or 0)
    p["video"] = ficam
    f = conferencia.conferir_video(pasta, p, saida, cod=__import__("idioma").do_canal(canal), legenda=legenda if cfg["leg"].get("on") else None,
                                   marca=_logo_da_folha(canal, cfg))
    conf["folha"] = f["folha"]
    if not f["aprovado"]:
        conf["ok"] = False
        conf["problemas"] = conf["problemas"] + (f["problemas"] or ["folha de quadros ainda não conferida"])
    return conf


def _logo_da_folha(canal, cfg):
    import camadas
    import canais
    logo = camadas.achar_logo(canais.pasta_do_canal(canal)) if cfg["wm"].get("on") else None
    return (cfg["wm"], logo) if logo else None


def escolher_sozinho(canal, tid):
    """100% automatico: o app escolhe o trecho do Short pelos mesmos criterios do botao, no tempo do canal."""
    import editor
    import ia
    import servidor
    tempo = min(MAX_SHORT, int(editor.ler(canal)["cfg"]["short"]["video"].get("tempo") or 60))
    yt = lambda rec, **pr: servidor._yt(servidor._perfil_do_canal(canal)["id"], rec, **pr)
    return producao.escolher_trecho(canal, tid, yt, ia.chat_json, ia.transcrever, mn=max(10, tempo - 20), mx=tempo)


def conferir_antes(canal, tid, avisar=lambda p, m: None, short=False):
    """PORTAO ANTES DE MONTAR (usuario, 11/12/2026): confere E CORRIGE audios, capa, cenas e trecho do Short. Falta algo:
    o app providencia (baixa o audio, gera a capa, baixa as cenas, escolhe o trecho). Cada erro e cada correcao vao
    para o Log. So trava se a correcao falhar por causa de fora (internet, site que gera os arquivos)."""
    import diario
    import automatico
    from PIL import Image
    pasta, _ = producao.pasta_tema(canal, tid)

    def audios_bons():
        bons = []
        for a in _lista(pasta, "audio", producao.EXT_AUDIO):
            try:
                ok = motor.medir(a)["dur"] > 0
            except Exception:
                ok = False
            if ok:
                bons.append(a)
            else:  # arquivo que nao abre: vai para a pasta defeituosos (nada e apagado) e o audio e providenciado de novo
                ruim = os.path.join(os.path.dirname(a), "defeituosos")
                os.makedirs(ruim, exist_ok=True)
                os.replace(a, os.path.join(ruim, os.path.basename(a)))
                diario.anotar(f"Antes de montar: áudio {os.path.basename(a)} não abre; separado em defeituosos\\ para baixar de novo.", tid)
        return bons

    def biblioteca_cobre():
        """Modo "completar": o video pode sair so das musicas da biblioteca do canal (sem nenhuma no tema)."""
        try:
            import musicas
            return musicas.config(canal).get("modo") == "completar" and bool(musicas.biblioteca(canal))
        except Exception:
            return False

    def capa_boa():
        for c in (capas_em_pe(pasta) if short else capas_do_tema(pasta)):
            try:
                with Image.open(c) as im:
                    im.verify()
                return True
            except Exception:
                diario.anotar(f"Antes de montar: capa {os.path.basename(c)} não abre.", tid)
        return False

    def providenciar(nome, falta, conserto, aviso):
        if not falta():
            return
        diario.anotar(f"Antes de montar: {nome} — erro encontrado; providenciando.", tid)
        avisar(1, aviso)
        try:
            conserto()
        except Exception as e:
            diario.erro(f"Antes de montar: não consegui providenciar ({nome})", e, tid)
            raise ValueError(f"Antes de montar: {nome}: o app tentou corrigir e não conseguiu ({e}). Nada foi montado.")
        if falta():
            diario.anotar(f"Antes de montar: {nome} — ainda falta depois da correção.", tid)
            raise ValueError(f"Antes de montar: {nome}: continua faltando depois da tentativa de corrigir. Nada foi montado.")
        diario.anotar(f"Antes de montar: {nome} — corrigido.", tid)

    avisar(1, "Conferindo áudios, capa e cenas antes de montar…")
    providenciar("áudio", lambda: not audios_bons() and not biblioteca_cobre(), lambda: automatico.audio(canal, tid, avisar), "Providenciando o áudio marcado que falta (baixar/gerar só o marcado)…")
    providenciar("capa " + ("em pé (9:16)" if short else "deitada (16:9)"), lambda: not capa_boa(),
                 lambda: automatico._capa(canal, tid, avisar), "Gerando a capa que falta…")
    providenciar("cenas", lambda: not any(_abre(x) for x in _lista(pasta, "cenas", EXT_IMG + EXT_VID)),
                 lambda: automatico._cenas(canal, tid, avisar), "Baixando as cenas que faltam…")
    cen = _lista(pasta, "cenas", EXT_IMG + EXT_VID)  # cena ruim e trocada cena por cena em cenas_conferidas
    ruins = [x for x in cen if not (_abre(x) and enquadrar.servivel(x, "9:16" if short else "16:9")[0])]
    if ruins:
        diario.anotar(f"Antes de montar: {len(ruins)} cena(s) fora do enquadramento; serão trocadas por outras ({', '.join(os.path.basename(x) for x in ruins)[:200]}).", tid)
    if short:
        providenciar("trecho do Short", lambda: not trecho_do_short(pasta), lambda: escolher_sozinho(canal, tid),
                     "Escolhendo o trecho do Short…")


def montar_completo(canal, tid, avisar=lambda p, m: None, parar=None, capa_i=0, etapas=lambda lista: None, so=None):
    """Fila do tema: o vídeo longo primeiro; depois o Short (se o trecho foi escolhido)."""
    pasta, _ = producao.pasta_tema(canal, tid)
    falha = ""
    if not capa_i and not trecho_do_short(pasta) and capas_em_pe(pasta):  # tema com Short e sem trecho: o app escolhe
        avisar(1, "Short: ouvindo os áudios e escolhendo o melhor começo…")
        try:
            escolher_sozinho(canal, tid)
        except Exception as e:
            falha = f"o app não conseguiu escolher o trecho do Short: {e}"
    tem = not capa_i and bool(trecho_do_short(pasta))
    if so != {"short"}:
        conferir_antes(canal, tid, avisar, short=False)  # tudo conferido ANTES de renderizar
    if tem and so != {"longo"} or so == {"short"}:
        conferir_antes(canal, tid, avisar, short=True)
    if so == {"short"}:  # remontar so o Short
        if not tem:
            return {"ok": False, "problemas": [falha or "escolha o trecho do Short"], "mb": 0}
        etapas([{"nome": "📱 Short", "pct": 0}])
        s = montar_short(canal, tid, avisar, parar)
        s.setdefault("mb", 0)
        return s
    if so == {"longo"}:
        tem, falha = False, ""
    fila = [{"nome": "🎬 Vídeo longo", "pct": 0}] + ([{"nome": "📱 Short", "pct": 0}] if tem else [])
    corte = 85 if tem else 100

    def andar(i, ini, tam):
        def f(p, m):
            fila[i]["pct"] = int(p)
            etapas([dict(x) for x in fila])
            avisar(ini + p * tam / 100, m)
        return f

    etapas([dict(x) for x in fila])
    conf = montar(canal, tid, andar(0, 0, corte), parar, capa_i)
    fila[0]["pct"] = 100
    etapas([dict(x) for x in fila])
    if falha:
        conf["ok"] = False
        conf["problemas"] = conf["problemas"] + [falha]
    if tem:
        try:
            s = montar_short(canal, tid, andar(1, corte, 100 - corte), parar)
            fila[1]["pct"] = 100
            etapas([dict(x) for x in fila])
            if not s["ok"]:
                conf["ok"] = False
                conf["problemas"] = conf["problemas"] + ["Short: " + x for x in s["problemas"]]
            conf["short"] = s["arquivo"]
        except InterruptedError:
            raise
        except Exception as e:
            conf["ok"] = False
            conf["problemas"] = conf["problemas"] + [f"o Short não foi montado: {e}"]
    return conf


def saida_do_video(pasta, i=0):
    """Video da capa i: o 1o tem o nome do tema; os outros _2, _3..."""
    nome = os.path.basename(pasta.rstrip("\\/"))
    return os.path.join(producao.pastas.tema_caminho(pasta, "video_final"), nome + (f"_{i + 1}" if i else "") + ".mp4")


def videos_do_tema(pasta):
    """Quantos videos o tema deve ter (1 por capa; sem capa = 1) e quais ja estao prontos."""
    n = max(1, len(capas_do_tema(pasta)))
    return [{"i": i, "arq": saida_do_video(pasta, i), "pronto": os.path.isfile(saida_do_video(pasta, i))} for i in range(n)]


def _comeca_com_capa(canal, formato):
    """Escolha do editor (cartao Video e audio): abrir o video com a capa ou direto nas cenas."""
    import editor
    return editor.ler(canal)["cfg"]["short" if formato == "9:16" else "longo"]["video"].get("capa", True)


def _calculados(pasta, formato, cenas, audios):
    """Enquadramento das cenas e silencio das musicas: calculados uma vez e guardados no tema (a linha do tempo
    recalculava tudo a cada abertura). Arquivo trocado = calcula de novo."""
    from concurrent.futures import ThreadPoolExecutor
    arq = os.path.join(producao.pastas.tema_sub(pasta, "montagem"), "calculos.json")
    g = enquadrar.base.ler_json(arq, {})
    chave = lambda tipo, a: f"{tipo}|{a}|{os.path.getsize(a)}|{int(os.path.getmtime(a))}"
    falta_c = [a for a in cenas if chave(formato, a) not in g]
    falta_a = [a for a in audios if chave("pontas", a) not in g]
    if falta_c or falta_a:
        with ThreadPoolExecutor(3) as ex:
            for a, r in zip(falta_a, ex.map(motor.silencio_pontas, falta_a)):
                g[chave("pontas", a)] = list(r)
        for a in falta_c:
            g[chave(formato, a)] = enquadrar.auto(a, formato)
        enquadrar.base.gravar_json(arq, g)
    for a in audios:
        motor._PONTAS[(a, os.path.getmtime(a))] = tuple(g[chave("pontas", a)])
    return {a: g[chave(formato, a)] for a in cenas}


def _abre(x):
    try:
        if x.lower().endswith(EXT_VID):
            return motor.medir(x)["dur"] > 0
        from PIL import Image
        with Image.open(x) as im:
            im.verify()
        return True
    except Exception:
        return False


def cenas_conferidas(pasta, cen, formato):
    """Simula o enquadramento de CADA cena no formato do video, ANTES de montar (cada uma com o seu recorte). A que nao
    passa sai e outra boa entra no lugar (reserva das buscas anteriores ou uma boa do proprio tema), sem mudar a
    quantidade de cenas. Nada e apagado."""
    import diario
    saida = os.path.join(producao.pastas.tema_sub(pasta, "montagem"), "_sem_faixas" + ("_short" if formato == "9:16" else ""))
    prep = [enquadrar.sem_faixas(x, saida) for x in cen]
    ok = [_abre(x) and enquadrar.servivel(x, formato)[0] for x in cen]
    if all(ok) or not any(ok):
        if not any(ok) and cen:
            diario.anotar("Antes de montar: nenhuma cena passou na simulação do enquadramento; usando as que existem.")
            return prep
        return prep
    reserva = []
    base_c = producao.pastas.tema_sub(pasta, "cenas")
    for d in sorted(os.listdir(base_c)) if os.path.isdir(base_c) else []:
        pd = os.path.join(base_c, d)
        if d.startswith("anteriores_") and os.path.isdir(pd):
            for f in sorted(os.listdir(pd)):
                a = os.path.join(pd, f)
                if f.lower().endswith(EXT_IMG + EXT_VID):
                    p2 = enquadrar.sem_faixas(a, saida)
                    if _abre(a) and enquadrar.servivel(a, formato)[0]:
                        reserva.append(p2)
    boas = [p for p, o in zip(prep, ok) if o]
    out, k, r = [], 0, 0
    for p, o in zip(prep, ok):
        if o:
            out.append(p)
            continue
        troca = reserva[r] if r < len(reserva) else boas[(k * 2 + 1) % len(boas)]
        r += 1
        k += 1
        diario.anotar(f"Antes de montar ({formato}): cena {os.path.basename(p)} não passou no enquadramento; trocada por {os.path.basename(troca)}.")
        out.append(troca)
    return out


def projeto_do_tema(canal, tid, formato="16:9", cena_s=None, capa_s=3.0, exigir=True, capa_i=0):
    pasta, t = producao.pasta_tema(canal, tid)
    import cenas_letra
    opc = cenas_letra.opcoes(canal, t)  # o mesmo "trocar de cena a cada X s" / "uma unica cena" da etapa Cenas
    cena_s = float(cena_s or opc["segundos"])
    sub = producao.pastas.tema_sub
    import musicas
    cap = capas_do_tema(pasta) or _lista(pasta, "capa", EXT_IMG)[:1]
    if capa_i and capa_i >= len(cap):
        raise ValueError(f"O tema não tem a capa {capa_i + 1}.")
    tre = trecho_do_short(pasta) if formato == "9:16" else None
    if formato == "9:16":
        cap = capas_em_pe(pasta)  # Short: so a capa em pe (nunca a deitada)
    # do tema + (modo "completar") da biblioteca, sem cortar musica; o Short com trecho usa so o trecho
    esc = {"lista": [tre[0]]} if tre else musicas.escolher(canal, tid, capa_i=capa_i)
    aud, cen = esc["lista"], _lista(pasta, "cenas", EXT_IMG + EXT_VID)
    cen = cenas_conferidas(pasta, cen, formato)
    cap = cap[capa_i:capa_i + 1]
    aj = enquadrar.base.ler_json(_arq_ajuste(pasta, formato), {})
    falta = [n for n, a in (("áudio (01_Audio)", aud), ("cenas (03_Cenas)", cen)) if not a]
    if falta and exigir:
        raise ValueError("Falta: " + ", ".join(falta))
    quadros = _calculados(pasta, formato, [a for a in cen if not a.lower().endswith(EXT_VID)], aud)
    if tre:
        musica = [{**motor.faixa_dj(tre[0]), "corte": tre[1], "dur": round(tre[2] - tre[1], 2), "trans": 0}]
    else:
        musica = [{**motor.faixa_dj(a), "trans": 4 if i else 0} for i, a in enumerate(aud)]
    video = []
    for i, a in enumerate(cen):
        c = {"arq": a, "tipo": "video" if a.lower().endswith(EXT_VID) else "imagem",
             "mov": "aproximar" if i % 2 == 0 else "afastar", "trans": 1.0 if i else 0.8, "fundo": "preto"}
        if c["tipo"] == "video":
            c["dur"] = max(1.0, min(cena_s, motor.medir(a)["dur"]))
        else:
            c["dur"] = cena_s
            c.update(quadros[a])  # preenche a tela sem deformar, guardando o detalhe importante
        if aj.get(os.path.basename(a)):  # a pessoa ajustou na linha do tempo: vale o dela
            c.update(aj[os.path.basename(a)])
            c["manual"] = any(x in aj[os.path.basename(a)] for x in ("esc", "px", "py"))
        video.append(c)
    nome = os.path.basename(pasta.rstrip("\\/"))
    if opc["unica"] and video:  # uma cena so, do comeco ao fim
        video = video[:1]
        if video[0]["tipo"] == "imagem" and musica:
            video[0]["dur"] = max(cena_s, motor.duracao_musica({"musica": musica}))
    return {"nome": nome, "formato": formato, "qualidade": "1080p",
            "abertura": {"arq": cap[0], "dur": capa_s} if cap and _comeca_com_capa(canal, formato) else None, "repetir_fundo": True,
            "video": video, "musica": musica, "texto": [], "fim_fade": 2 if tre else 4,
            "escolha_musicas": {k: esc.get(k) for k in ("modo", "alvo_s", "total_s", "da_biblioteca", "aviso")}}, \
        (sub(pasta, "video_final") and saida_do_video(pasta, capa_i))


def _camadas(canal, tid, p, fmt="longo", ajustar=None):
    """O ajuste do 🎨 Editor do video deste canal (o mesmo da previa) vira as camadas do video montado."""
    import camadas
    import canais
    import editor
    cfg = editor.do_tema(canal, tid, fmt)
    pasta, _ = producao.pasta_tema(canal, tid)
    # TRAVA da capa (usuario, 10/12/2026): comecou com capa, a legenda so aparece depois que ela sai
    if ajustar is None:  # a previa usa as mesmas travas do video final
        import conferencia
        ajustar = conferencia.Legenda(pasta)
    if p.get("abertura") and p.get("musica"):
        m = p["musica"][0]
        ajustar.capa_ate = {os.path.basename(m["arq"]): float(m.get("corte") or 0) + float(p["abertura"]["dur"])}
    logo = camadas.achar_logo(canais.pasta_do_canal(canal)) if cfg["wm"].get("on") else None
    trans = None
    if cfg["leg"].get("on"):
        import ia
        trans = ia.transcrever
    return {"camadas": camadas.preparar(cfg, logo, trans, producao.pastas.tema_sub(pasta, "montagem"), p["musica"], ajustar),
            "efeitos": camadas.efeitos(cfg, p)}


def _sem_repetir(canal, tid, capa_i, ouvir, avisar):
    """V113: antes de montar, ouve os audios escolhidos (quando a legenda esta ligada) e troca o que tiver a mesma letra."""
    import camadas
    import repetidos
    pasta, _ = producao.pasta_tema(canal, tid)
    cache = producao.pastas.tema_sub(pasta, "montagem")
    for _volta in range(5):
        p, saida = projeto_do_tema(canal, tid, capa_i=capa_i)
        if ouvir:
            camadas.palavras_da_trilha(p["musica"], ouvir, cache, lambda a, b: avisar(1, b))
        fora = repetidos.separar([m["arq"] for m in p["musica"]], cache)[1]
        if not fora:
            return p, saida
    raise ValueError("Música repetida no mesmo vídeo, não montei: " + repetidos.texto(fora))


def arquivo_previa(canal, tid, fmt="longo"):
    pasta, _ = producao.pasta_tema(canal, tid)
    return os.path.join(producao.pastas.tema_sub(pasta, "montagem"), f"previa_30s_{'short' if fmt == 'short' else 'longo'}.mp4")


def previa(canal, tid, fmt="longo", avisar=lambda p, m: None, segundos=30):
    """Prévia dos primeiros 30 s com o ajuste atual do 🎨 Editor (capa, cenas, legenda, marca d'água etc.).
    Não mexe no vídeo final nem registra uso das músicas."""
    import shutil
    p, _ = projeto_do_tema(canal, tid, "9:16" if fmt == "short" else "16:9")
    if not p["musica"]:
        raise ValueError("Falta o áudio (01_Audio) para ver a prévia.")
    m = dict(p["musica"][0])
    m["dur"] = min(float(m["dur"]), float(segundos))
    p["musica"] = [m]
    p["fim_fade"] = 1.5
    ab = float((p.get("abertura") or {}).get("dur") or 0) if p.get("abertura") else 0
    soma, ficam = ab, []
    for c in p["video"]:
        ficam.append(c)
        soma += float(c["dur"])
        if soma >= m["dur"] + 1:
            break
    p["video"] = ficam
    p["qualidade"] = "720p"  # prévia leve: o mesmo enquadramento, só menor
    p["escolha_musicas"] = None
    pasta, _ = producao.pasta_tema(canal, tid)
    saida = arquivo_previa(canal, tid, fmt)
    tmp = os.path.join(os.path.dirname(saida), "_previa_tmp")
    parcial = saida[:-4] + "_montando.mp4"
    avisar(1, "Montando a prévia de 30 s com o ajuste atual do editor…")
    try:
        motor.montar(p, parcial, avisar, None, tmp, **_camadas(canal, tid, p, fmt))
        os.replace(parcial, saida)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if os.path.isfile(parcial):
            os.remove(parcial)
    return saida


def montar(canal, tid, avisar=lambda p, m: None, parar=None, capa_i=0):
    import camadas
    import canais
    import editor
    ouvir = None
    if editor.do_tema(canal, tid)["leg"].get("on"):
        import ia
        ouvir = ia.transcrever
    p, saida = _sem_repetir(canal, tid, capa_i, ouvir, avisar)
    vcfg = canais.config_canal(canal).get("video") or {}
    p["qualidade"] = vcfg.get("qualidade") or "1080p"
    cfg = editor.do_tema(canal, tid)
    leg_img = cfg["leg"].get("on") and (producao._tema(canal, tid)[1].get("legenda") or vcfg.get("legenda")) == "imagem"
    rapido = not cfg["esp"].get("on") and not leg_img
    avisar(1, f"Montando {len(p['video'])} cenas e {len(p['musica'])} áudio(s) em {p['qualidade']}"
              f"{' (modo rápido)' if rapido else ' (espectro/legenda na imagem: refaz o vídeo inteiro, demora mais)'}…")
    tmp = os.path.join(os.path.dirname(saida), "_montando")
    parcial = saida[:-4] + "_montando.mp4"  # so vira o nome final no fim: o app nao marca pronto um video pela metade
    pasta, _ = producao.pasta_tema(canal, tid)
    import conferencia
    legenda = conferencia.Legenda(pasta)  # compara a legenda inteira com a letra antes de gravar na tela
    try:
      if rapido:
        logo = camadas.achar_logo(canais.pasta_do_canal(canal)) if cfg["wm"].get("on") else None
        fx, periodico = camadas.fixas(cfg, logo)
        I = cfg["insc"]
        conf = motor.montar_rapido(p, parcial, avisar, parar, tmp, fixas=fx, efeitos=camadas.efeitos(cfg, p),
                                   periodo=(I.get("cada") or 0) * 60 if periodico else 0,
                                   inicio_periodo=float(I.get("inicio") or 0))
        if cfg["leg"].get("on"):  # legenda em arquivo .srt ao lado do video (vai junto no envio ao YouTube)
            import ia
            avisar(98, "Legenda: ouvindo os áudios para o arquivo .srt…")
            pal = camadas.palavras_da_trilha(p["musica"], ia.transcrever, producao.pastas.tema_sub(pasta, "montagem"),
                                             lambda a, b: avisar(98, b), legenda)
            if pal:
                conf["legenda"] = camadas.legenda_srt(pal, saida[:-4] + ".srt", cfg["leg"].get("maius"))
      else:
        conf = motor.montar(p, parcial, avisar, parar, tmp, **_camadas(canal, tid, p, ajustar=legenda))
    except controle.Cancelado:
        _descartar(saida, tmp)
        raise
    os.replace(parcial, saida)
    import musicas
    try:  # minutagem das musicas (para a descricao) ao lado do video
        with open(saida[:-4] + "_minutagem.txt", "w", encoding="utf-8") as f:
            f.write(musicas.minutagem(p["musica"]) + "\n")
        conf["minutagem"] = saida[:-4] + "_minutagem.txt"
    except OSError:
        pass
    musicas.registrar_uso(canal, tid, p["musica"], motor.duracao_total(p), capa_i=capa_i)  # escolha inteligente: registro de uso
    try:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    except Exception:
        pass
    conf["arquivo"] = saida
    avisar(99, "Conferindo 1 quadro de cada cena…")
    f = conferencia.conferir_video(pasta, p, saida, cod=__import__("idioma").do_canal(canal), legenda=legenda if cfg["leg"].get("on") else None, na_imagem=not rapido,
                                  marca=_logo_da_folha(canal, cfg))
    conf["folha"] = f["folha"]
    if not f["aprovado"]:
        conf["ok"] = False
        conf["problemas"] = conf["problemas"] + (f["problemas"] or ["folha de quadros ainda não conferida"])
    return conf
