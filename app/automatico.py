r"""MODO AUTOMATICO (10/12/2026): fila em cascata, um tema por vez, ate 📦 Produzidos. NADA e postado.

Etapas: audio -> capa -> cenas -> montagem -> seo -> conferencia. Cada uma so conta como pronta quando o arquivo
existe e abre. Etapa em Manual (escolha do canal) deixa o tema esperando a pessoa e a fila segue. Erro: tenta 1 vez
de novo (o audio nao, para nunca gastar credito duas vezes), marca o tema e segue. Tudo fica gravado em
04_Agenda\fila_automatica.json: fechou o app, continua da ultima etapa terminada.
"""
import os
import re
import threading
import time

import canais
import controle
import diario
import producao

ETAPAS = ["audio", "capa", "cenas", "montagem", "seo", "conferencia"]
# 11/12/2026 (usuario): Montagem e Conferencia do Short sao processos PROPRIOS, separados dos do video longo.
# Audio, capa, cenas e SEO sao comuns. Erro numa linha (longo ou Short) nao para a outra nem o proximo tema.
ETAPAS_SHORT = ["montagem_short", "conferencia_short"]
ORDEM = ["capa", "audio", "cenas", "montagem", "montagem_short", "seo", "conferencia", "conferencia_short"]
LINHA = {"montagem": "longo", "conferencia": "longo", "montagem_short": "short", "conferencia_short": "short"}
MODOS = ["audio", "capa", "cenas", "montagem", "seo", "video_final"]
ESPERA_SUNO_S = 25 * 60
COM_JANELA = ("audio", "capa", "cenas", "seo")  # etapas que abrem o navegador


class Manual(Exception):
    """A etapa depende da pessoa (modo Manual ou algo que so ela faz)."""


def modos(canal):
    m = canais.config_canal(canal).get("modos") or {}
    return {k: "manual" if m.get(k) == "manual" else "auto" for k in MODOS}


def travas(canal):
    """O que neste canal faz a fila parar e esperar a pessoa. Vale para qualquer canal (13/12/2026, usuario: so o Louvor
    produzia; nos outros a fila parava calada por causa de uma preferencia)."""
    import cenas_robo
    m, c = modos(canal), canais.config_canal(canal)
    out = [k for k in ("capa", "audio", "cenas", "montagem", "seo") if m[k] == "manual"]
    if (c.get("capa") or {}).get("criador") == "manual" and "capa" not in out:
        out.append("capa")
    if cenas_robo.fonte_do_canal(canal) == "eu" and "cenas" not in out:
        out.append("cenas")
    return [NOMES[k] for k in out]


def destravar(canal):
    """Modo automatico = producao toda no automatico, sem perguntar (13/12/2026, usuario). O envio nunca muda aqui."""
    import cenas_robo
    antes = travas(canal) + ([] if modos(canal)["video_final"] == "auto" else ["Conferência"])
    if not antes:
        return
    nova = {"modos": {k: "auto" for k in MODOS}}  # producao toda; o ENVIO ao YouTube nao e daqui: so a caixa que a pessoa marca
    if (canais.config_canal(canal).get("capa") or {}).get("criador") == "manual":
        nova["capa"] = {"criador": "chatgpt"}
    if cenas_robo.fonte_do_canal(canal) == "eu":
        nova["cenas"] = {"fonte": "auto"}
    canais.gravar_config_canal(canal, nova)
    diario.anotar("O app passou para o automático, para a fila não parar: " + ", ".join(antes) + ". O envio ao YouTube não mudou.")


# o que so a pessoa resolve (conta, licenca, credito): o app nao fica repetindo sozinho; repete quando ela clicar
SO_A_PESSOA = ("entre na sua conta", "acabaram os créditos", "deslogado", "login", "licença", "acabou o limite", "crédito", "chave de ia", "falta uma chave",
               "falta instalar", "verificação", "não achei o google chrome")


def so_a_pessoa(msg):
    return any(x in str(msg or "").lower() for x in SO_A_PESSOA)


def corrigir_tema(canal, tid):
    """Ajustes que faziam o tema esperar a pessoa e o app resolve sozinho: voz nao escolhida e cenas em "eu ponho"."""
    import cenas_letra
    import modelo
    import temas
    feito = []
    with temas.TRAVA:
        d = temas.ler(canal)
        t = next((x for x in d["temas"] if x["id"] == tid), None)
        if not t:
            return feito
        pad, rec = producao.padrao_canal(canal), modelo.receita(canal) or {}
        if not producao.opcoes_audio(rec, t, pad)["voz"]:
            usadas = [v for v in (producao.opcoes_audio(rec, x, pad)["voz"] for x in d["temas"]) if v]
            voz = max(set(usadas), key=usadas.count) if usadas else "masculina"
            t["audio_opcoes"] = {**(t.get("audio_opcoes") or pad or {}), "voz": voz}
            temas.gravar(canal, d)
            feito.append(f"voz {voz} (a mais usada no canal)" if usadas else f"voz {voz}")
    c = canais.ler_json(cenas_letra._arq(canal)) or {}
    k = cenas_letra._chave(canal, t)
    if (c.get(k) or {}).get("fonte") == "eu":
        c[k]["fonte"] = ""
        canais.gravar_json(cenas_letra._arq(canal), c)
        feito.append("cenas buscadas pelo robô")
    if feito:
        diario.anotar("O app ajustou sozinho: " + "; ".join(feito) + ".", t["titulo"])
    return feito


def _limpar_item(i):
    """Tira o erro e o aviso de espera das etapas nao terminadas. O que ja esta pronto fica como esta."""
    for s in _ANTIGOS.values():
        s.discard(i["tema_id"])  # voltou a ser produzido: entra na conta
    for e in i["etapas"].values():
        if e["status"] != "ok":
            e.update(status="espera", msg="")
    i.update(status="espera", refazer=True)


VERSAO_APP = ""  # o servidor preenche


REDE = "a internet caiu"


def sem_rede(canal):
    """Envio que parou so porque a internet caiu: volta sozinho. Fila que a pessoa cancelou, nao."""
    d = ler(canal)
    return not any(x["status"] == "cancelado" for x in d["itens"]) and any(
        x["status"] == "pronto" and x.get("postar_pendente") and REDE in (x.get("postagem") or "") for x in d["itens"])


def para_retomar(lista, horas=48):
    """Filas que estavam rodando quando o app ou o PC fechou, a mais recente primeiro. So as marcadas por "rodando_em":
    fila antiga parada, que a pessoa nao mandou continuar, nao volta sozinha."""
    out = []
    for c in lista:
        d = ler(c)
        em = d.get("rodando_em") or 0
        # app atualizado: o tema que parou com erro na versao anterior ganha uma tentativa na nova. Fila que a pessoa cancelou, nao.
        nova = (VERSAO_APP and d.get("versao", "") != VERSAO_APP and any(x["status"] == "erro" or x.get("postar_pendente") for x in d["itens"])
                and not any(x["status"] == "cancelado" for x in d["itens"]))
        if not d.get("ativa") and VERSAO_APP and d.get("versao", "") != VERSAO_APP and repor_envios(c):
            d, nova = ler(c), True
        if (d.get("ativa") or nova) and time.time() - em < horas * 3600 and any(
                x["status"] not in ("pronto", "cancelado") or x.get("postar_pendente") for x in d["itens"]):
            so_enviar = all(x["status"] in ("pronto", "cancelado") for x in d["itens"])  # envio antes de montagem
            out.append((so_enviar, em, c))
    return [c for *_, c in sorted(out, reverse=True)]


def repor_envios(canal):
    """Videos enviados pela metade (sem comentario, sem capa, sem programar) voltam a ser pendentes de envio."""
    with TRAVA:
        d, n = ler(canal), 0
        for x in d["itens"]:
            if x["status"] == "pronto" and (x.get("postar_pendente") or re.search(r"NÃO foi programado|Não postei", x.get("postagem") or "")):
                x["postar_pendente"], n = True, n + 1
        if n:
            gravar(canal, d)
    return n


def enviar_pendentes(canal, postar_tema, avisar=lambda p, m: None):
    """So os envios que faltam, sem esperar a montagem de outro canal (o navegador do robo e usado um por vez)."""
    import temas as _temas
    datas = {x["id"]: x.get("agendado_para") or "9999" for x in _temas.ler(canal)["temas"]}
    fila = sorted((x for x in ler(canal)["itens"] if x["status"] == "pronto" and x.get("postar_pendente")),
                  key=lambda x: datas.get(x["tema_id"], "9999"))
    out = []
    for x in fila:
        tid = x["tema_id"]
        avisar(2, "Esperando a vez de postar…")
        with ENVIO:
            if not any(i["tema_id"] == tid and i.get("postar_pendente") for i in ler(canal)["itens"]):
                continue  # ja foi enviado enquanto esperava
            try:
                msg, erro = postar_tema(canal, tid, avisar) or "", False
                diario.anotar("Envio ao YouTube: " + (msg or "postagem automática desligada, nada enviado"), tid)
            except controle.Cancelado:
                raise
            except Exception as e:
                diario.erro("Envio ao YouTube não foi feito", e, tid)
                msg, erro = f"Não postei: {e}", True
            finally:
                _fechar_janelas()
        with TRAVA:
            d = ler(canal)
            for i in d["itens"]:
                if i["tema_id"] == tid:
                    i["postagem"] = msg[:500]
                    i["postar_pendente"] = erro or "NÃO foi programado" in msg
            gravar(canal, d)
        if msg and not erro and _resolvido(canal, tid):
            tirar(canal, tid)
            _SAIRAM.setdefault(canal, set()).add(tid)
        out.append(msg)
    return " | ".join(x for x in out if x) or "Nenhum envio parado."


def envio_feito(canal, tid, msg):
    """Enviado pela tela: deixa de ser pendente, para a fila nao tentar de novo."""
    with TRAVA:
        d = ler(canal)
        for i in d["itens"]:
            if i["tema_id"] == tid:
                i.update(postar_pendente=False, postagem=msg[:500])
        gravar(canal, d)


def recomecar(canal, tid):
    """Menu "Continuar de onde parou" (13/12/2026, usuario): limpa o erro do tema, corrige o que da e poe na fila, na
    frente dos que esperam. Devolve "rodando" (ja esta sendo feito agora) ou "fila"."""
    with TRAVA:
        i = next((x for x in ler(canal)["itens"] if x["tema_id"] == tid), None)
        if i and i["status"] == "rodando" and ler(canal).get("ativa") and tid in _NA_VEZ:
            return "rodando"
        if not i or i["status"] == "pronto":
            criar(canal, [tid])
        d = ler(canal)
        for x in d["itens"]:
            if x["tema_id"] == tid:
                _limpar_item(x)
                diario.anotar("Continuar de onde parou: erro limpo; recomeça da etapa que faltava.", x["titulo"])
        gravar(canal, d)
    destravar(canal)
    corrigir_tema(canal, tid)
    return "fila"


_NA_VEZ = set()  # temas sendo feitos agora
ESPERA_REPARO_S = 30


def definir_modo(canal, etapa, modo):
    if etapa not in MODOS:
        raise ValueError("Etapa desconhecida.")
    canais.gravar_config_canal(canal, {"modos": {etapa: "manual" if modo == "manual" else "auto"}})
    return modos(canal)


# ---------------- audio: criar na Suno, esperar, baixar e conferir (um clique so) ----------------
def _faixas(pasta):
    return [f for f in (producao._ler(pasta, "audio").get("faixas") or []) if f.get("titulo")]


def nomes_da_faixa(f):
    s = f.get("titulo_suno")
    return [f["titulo"]] + ([s] if isinstance(s, str) else list(s or []))


def sem_audio(pasta):
    """Faixas do tema que ainda nao tem nenhum arquivo em 01_Audio."""
    import robo_suno
    nomes = [os.path.splitext(a)[0] for a in producao._arqs(pasta, "audio", producao.EXT_AUDIO)]
    return [f for f in _faixas(pasta)
            if not any(robo_suno.casa_titulo(n, nomes_da_faixa(f)) or producao._chave(n) == producao._chave(f["titulo"])
                       for n in nomes)]


def aproveitar_de_outras_pastas(canal, tid, avisar=lambda p, m: None):
    """Faixa do tema sem arquivo: se o canal ja tem essa musica em outra pasta (05_Audios, biblioteca), COPIA para
    01_Audio em vez de gerar de novo (nao gasta credito). O original fica onde estava. Devolve quantas aproveitou."""
    import shutil
    import robo_suno
    import musicas
    pasta, _ = producao.pasta_tema(canal, tid)
    dest = producao._sub(pasta, "audio")
    n = 0
    try:
        lib = musicas.biblioteca(canal)
    except Exception:
        return 0
    for f in sem_audio(pasta):
        nomes = nomes_da_faixa(f)
        for a in lib:
            if os.path.dirname(os.path.abspath(a)) == os.path.abspath(dest):
                continue
            if robo_suno.casa_titulo(os.path.splitext(os.path.basename(a))[0], nomes):
                shutil.copy2(a, os.path.join(dest, os.path.basename(a)))
                diario.anotar(f"Áudio: \"{f['titulo']}\" já existia em outra pasta ({a}); copiado para 01_Audio, sem gerar de novo.")
                n += 1
                break
    return n


def registro_do_audio(canal, tid):
    """Linha de conferencia: quantas faixas o tema tem, quantas ja tem arquivo, quantas ja foram geradas na Suno."""
    pasta, _ = producao.pasta_tema(canal, tid)
    fx, falta = _faixas(pasta), sem_audio(pasta)
    ger = producao.suno_geradas(pasta)
    return (f"Registro do áudio: {len(fx)} faixa(s) no tema, {len(fx) - len(falta)} com arquivo em 01_Audio, "
            f"{len(ger)} já geradas na Suno, {len(falta)} faltando.")


# 13/12/2026: PC sobrecarregado derrubava o tema ("timed out", navegador sem resposta). Tropeco de conexao: espera e tenta de novo
TROPECO = ("timed out", "não respondeu", "websocket", "10054", "10060", "10061")


def audio(canal, tid, avisar, baixar=None, gerar=None, chat_json=None, dormir=time.sleep):
    """baixar(canal, tid, avisar): baixa e traz para 01_Audio; gerar: robo_suno.gerar ou robo_nuivi.gerar (o gerador
    escolhido em Configuracoes; 14/12/2026). Os dois trocaveis em teste.
    Gera/baixa SO as faixas marcadas no plano do tema (aba Audio): as outras vem da biblioteca na montagem."""
    pasta, _ = producao.pasta_tema(canal, tid)
    ger = canais.gerador_audio(canal)
    site = canais.NOME_GERADOR[ger]
    n = producao.refazer_idioma_errado(canal, tid)
    if n:
        avisar(2, f"{n} letra(s) estavam em outro idioma: escrevendo de novo no idioma do canal…")
        if chat_json is None:
            import ia
            chat_json = ia.chat_json
        producao.gerar(canal, tid, "audio", chat_json, avisar=avisar)
    if _faixas(pasta):
        diario.anotar(registro_do_audio(canal, tid), tid)
        if sem_audio(pasta):
            aproveitar_de_outras_pastas(canal, tid, avisar)
    tem = producao._arqs(pasta, "audio", producao.EXT_AUDIO)
    if tem and (not _faixas(pasta) or not sem_audio(pasta) or producao._ler(pasta, "audio").get("pronto")):
        return
    if tem and not producao.suno_geradas(pasta) and len(sem_audio(pasta)) == len(_faixas(pasta)):
        return  # audio posto pela pessoa, com outros nomes: nao gasta credito criando de novo
    if baixar is None:
        import servidor
        baixar = servidor.baixar_audio
    extra = {}
    if ger == "nuivi":
        import robo_nuivi
        gerar = gerar or robo_nuivi.gerar
        extra = {"album": album_do_tema(pasta)}
    elif gerar is None:
        import robo_suno
        gerar = robo_suno.gerar
    if not _faixas(pasta):
        if chat_json is None:
            import ia
            chat_json = ia.chat_json
        avisar(3, "Escrevendo as letras…")
        producao.gerar(canal, tid, "audio", chat_json, avisar=avisar)

    def criar(faixas):
        voz = producao.opcoes_audio(__import__("modelo").receita(canal), producao._tema(canal, tid)[1],
                                    producao.padrao_canal(canal))["voz"]
        if not voz:
            raise Manual("Escolha a voz na aba Áudio.")
        todas = _faixas(pasta)
        pedido = producao.faixas_para_suno(pasta, [todas.index(f) for f in faixas], voz)
        if ger == "nuivi":
            extra["antigas"] = [t["id"] for e in producao.suno_geradas(pasta, "nuivi").values() for t in e.get("tarefas") or []]
        gerar(pedido, voz, avisar=avisar, feita=lambda f: producao.anotar_suno(pasta, f["titulo"], ger, f.get("tarefa")),
              sem_repetir=True, **extra)

    producao.atualizar_tempos(canal, pasta, producao._tema(canal, tid)[1])
    feitas = producao.suno_geradas(pasta, ger)
    novas = [f for f in sem_audio(pasta) if producao._chave(f["titulo"]) not in feitas]
    for vez in range(3):
        if not novas:
            break
        try:
            criar(novas)
            break
        except Exception as e:
            if vez == 2 or not any(x in str(e) for x in TROPECO):
                raise
            avisar(6, f"O navegador da {site} não respondeu. Esperando um pouco para continuar de onde parou…")
            dormir(45)
            feitas = producao.suno_geradas(pasta, ger)  # so as que ainda nao foram criadas (nao gasta credito repetido)
            novas = [f for f in sem_audio(pasta) if producao._chave(f["titulo"]) not in feitas]
    fim, recriou = time.time() + ESPERA_SUNO_S, False
    tentativas, ultimo = 0, ""
    while True:
        try:
            baixar(canal, tid, avisar)
            erro = ""
        except Exception as e:
            erro = str(e)
        faltam = sem_audio(pasta)
        if not faltam:
            return
        # so espera quando o problema e a musica ainda nao estar na lista; login, licenca etc. param na hora
        if erro and not any(x in erro for x in ("faltam", "já estão prontas", "INCOMPLETO", "ainda sendo criadas") + TROPECO):
            raise RuntimeError(erro)
        tentativas += 1
        if time.time() > fim or tentativas >= 20:
            marca = os.path.join(producao._sub(pasta, "audio"), "suno_recriadas.json" if ger == "suno" else "nuivi_recriadas.json")
            ja = canais.ler_json(marca) or {}
            sumidas = [f for f in faltam if f["titulo"] in erro and producao._chave(f["titulo"]) not in ja]
            if recriou or not sumidas:  # recria so a que a Suno nao tem, e uma vez na vida do tema
                raise RuntimeError("Áudio incompleto, falta: " + ", ".join(f["titulo"] for f in faltam) + ". " + erro)
            canais.gravar_json(marca, {**ja, **{producao._chave(f["titulo"]): time.strftime("%d/%m/%Y %H:%M") for f in sumidas}})
            criar(sumidas)
            recriou, tentativas, fim = True, 0, time.time() + ESPERA_SUNO_S
        if erro and erro != ultimo:  # o motivo vai para o Log (faltava: so aparecia "esperando")
            diario.anotar(f"Áudio: ainda não baixou: {erro[:350]}", tid)
            ultimo = erro
        avisar(30, f"Esperando a {site} terminar {len(faltam)} música(s)…")
        dormir(60)


def album_do_tema(pasta):
    """NUIVI: nome do album = nome da pasta do tema (ex.: T16 Salmo 91), regra do usuario de 27/11/2026."""
    return re.sub(r"[_\s]+", " ", os.path.basename(pasta)).strip()


def sugerir_trecho(canal, tid, avisar=lambda p, m: None, escolher=None):
    """Sugestao do corte do Short assim que o audio chega. Nunca passa por cima do que a pessoa marcou."""
    pasta, _ = producao.pasta_tema(canal, tid)
    if producao.trecho_salvo(pasta).get("arquivo") or not producao._arqs(pasta, "audio", producao.EXT_AUDIO):
        return
    avisar(95, "Sugerindo o trecho do Short…")
    if escolher is None:
        import capas
        if "9:16" not in capas.tamanhos_do_tema(canal, producao._tema(canal, tid)[1]):
            return  # tema sem Short
        import montar_video
        escolher = montar_video.escolher_sozinho
    escolher(canal, tid)


# ---------------- as outras etapas ----------------
def _audio(canal, tid, avisar):
    pasta, _ = producao.pasta_tema(canal, tid)
    try:
        audio(canal, tid, avisar)
    except ValueError as e:
        # letras: a IA devolveu 11 de 12. Escrever letra nao gasta credito da Suno e o que ja saiu fica guardado:
        # tenta de novo so as que faltam (usuario, 11/12/2026: o proximo tema nao pode parar por isso)
        if "faixas prontas" not in str(e):
            raise
        avisar(3, "Faltou letra de uma faixa: escrevendo só a que falta…")
        audio(canal, tid, avisar)
    try:
        sugerir_trecho(canal, tid, avisar)
    except Exception as e:  # a montagem tenta de novo e, se falhar, avisa no video
        avisar(98, f"Não consegui sugerir o trecho agora: {e}")


def _sem_short(canal, tid):
    try:
        return bool(producao._tema(canal, tid)[1].get("sem_short"))
    except Exception:
        return False


def _short_no_youtube(pasta):
    """15/12/2026: o tema ja tem Short no YouTube = o app nao monta outro, so vincula ao longo."""
    return bool(producao.postagem(pasta)["short"])


def tem_short(canal, tid):
    try:
        if _sem_short(canal, tid) or _short_no_youtube(producao.pasta_tema(canal, tid)[0]):
            return False
        import capas
        return "9:16" in capas.tamanhos_do_tema(canal, producao._tema(canal, tid)[1])
    except Exception:
        return False


def _etapas_do_item(canal, tid):
    return {k: {"status": "espera"} for k in ETAPAS + (ETAPAS_SHORT if tem_short(canal, tid) else [])}


def _formatos_que_faltam(canal, tid):
    import capas
    import montar_video
    pasta, t = producao.pasta_tema(canal, tid)
    falta = []
    for f in capas.tamanhos_do_tema(canal, t):
        tem = montar_video.capas_em_pe(pasta) if f == "9:16" else montar_video.capas_do_tema(pasta)
        if not tem:
            falta.append(f)
    return falta


def _capa(canal, tid, avisar):
    import capa_robo
    import ia
    pasta, _ = producao.pasta_tema(canal, tid)
    import capas
    if capas.entregar_ao_tema(canal, tid):  # capa que o Thumbs ja mandou para este tema: nao cria de novo
        diario.anotar("Capa: veio do Automatc Thumbs (pasta 06_Capas_Thumbs); não precisou criar.", tid)
    falta = _formatos_que_faltam(canal, tid)
    if not falta:
        return
    criador = (canais.config_canal(canal).get("capa") or {}).get("criador")
    if criador == "manual":
        raise Manual("Neste canal a capa é posta por você: ponha em 02_Capa ou mude a preferência na aba Capa.")
    if criador == "thumbs":  # 13/12/2026, usuario: a fila nao para; capa que o Thumbs nao mandou sai pelo robo do ChatGPT
        diario.anotar("Capa: o Automatc Thumbs ainda não mandou a capa deste tema; criando pelo robô do ChatGPT.", tid)
    prontas = {p["formato"] for p in capa_robo.previas(pasta)}
    criar = [f for f in falta if f not in prontas]
    if criar:
        capa_robo.criar(canal, tid, ia.chat_json, avisar, formatos=criar)
    for f in falta:  # no automatico a capa e aprovada junto com o video, em Produzidos
        capa_robo.aprovar(canal, tid, f)
    if _formatos_que_faltam(canal, tid):
        raise RuntimeError("A capa não ficou na pasta 02_Capa.")


def _cenas(canal, tid, avisar):
    import cenas_letra
    import cenas_robo
    import montar_video
    pasta, t = producao.pasta_tema(canal, tid)
    ext = montar_video.EXT_IMG + montar_video.EXT_VID
    feito = canais.ler_json(os.path.join(producao._sub(pasta, "cenas"), "cenas_baixadas.json"))
    if producao._arqs(pasta, "cenas", ext) and (not feito or feito.get("completo")) \
            and not (feito and feito.get("fonte") == "flow" and not feito.get("conferidas")):
        import enquadrar  # 12/12/2026: cenas que ja estao na pasta tambem passam pela simulacao AQUI, na etapa Cenas
        for x in producao._arqs(pasta, "cenas", ext):
            ok, motivo = enquadrar.servivel(x)
            if not ok:
                diario.anotar(f"Cenas: {os.path.basename(x)} reprovada ({motivo}); será trocada por outra boa antes de montar.", tid)
        return  # imagens do Flow ainda nao conferidas (antes de 11/12/2026): o captar so confere
    if (cenas_letra.opcoes(canal, t)["fonte"] or cenas_robo.fonte_do_canal(canal)) == "eu":
        raise Manual("Este canal está em \"Eu ponho as cenas na pasta\".")
    if not producao._ler(pasta, "cenas").get("cenas"):
        import ia
        avisar(2, "Escrevendo as cenas pela letra…")
        producao.gerar(canal, tid, "cenas", ia.chat_json, avisar)
    cenas_robo.captar(canal, tid, avisar)


def _falta_montar(canal, tid):
    import montar_video
    pasta, _ = producao.pasta_tema(canal, tid)
    so = set()
    if not all(v["pronto"] for v in montar_video.videos_do_tema(pasta)):
        so.add("longo")
    if montar_video.capas_em_pe(pasta) and not os.path.isfile(montar_video.saida_do_short(pasta)) and not _short_no_youtube(pasta) and not _sem_short(canal, tid):
        so.add("short")
    return so


def _montagem(canal, tid, avisar):
    """Video LONGO (o Short tem a sua propria etapa)."""
    import montar_video
    pasta, _ = producao.pasta_tema(canal, tid)
    if "longo" in _falta_montar(canal, tid):
        for v in montar_video.videos_do_tema(pasta):
            if not v["pronto"]:
                montar_video.montar_completo(canal, tid, avisar=avisar, capa_i=v["i"], so={"longo"})
    if "longo" in _falta_montar(canal, tid):
        raise RuntimeError("o vídeo não apareceu em 06_Video_Final")


def _montagem_short(canal, tid, avisar):
    import montar_video
    if "short" in _falta_montar(canal, tid):
        conf = montar_video.montar_completo(canal, tid, avisar=avisar, so={"short"})
        if "short" in _falta_montar(canal, tid):
            raise RuntimeError("; ".join(conf.get("problemas") or ["o Short não foi montado"]))


def _seo(canal, tid, avisar):
    import ia
    pasta, _ = producao.pasta_tema(canal, tid)
    if not producao._ler(pasta, "seo").get("gerado_em"):
        producao.gerar(canal, tid, "seo", ia.chat_json, avisar)


def _conferir_linha(canal, tid, short):
    import conferencia
    import motor
    import temas
    pasta, _ = producao.pasta_tema(canal, tid)
    ehshort = lambda f: os.path.splitext(f)[0].endswith("_short")
    vids = [v for v in producao._arqs(pasta, "video_final", producao.EXT_VIDEO) if ehshort(v) == short]
    ruins = [v for v in vids if motor.medir(os.path.join(producao._sub(pasta, "video_final"), v))["dur"] <= 0]
    if not vids or ruins or ("short" if short else "longo") in _falta_montar(canal, tid):
        raise RuntimeError(("Short" if short else "Vídeo") + " faltando ou que não abre em 06_Video_Final.")
    with temas.TRAVA:
        d = temas.ler(canal)
        next(x for x in d["temas"] if x["id"] == tid)["auto_produzir"] = True  # vai para Produzidos mesmo com aviso amarelo
        temas.gravar(canal, d)
    producao.conferir_produzidos(canal)  # so passa quando o longo E o Short estao prontos
    pend = [x for x in conferencia.pendentes(pasta) if ehshort(x["video"]) == short]
    if pend:
        return ("Short: " if short else "Longo: ") + "aviso na conferência: " + "; ".join(
            x for f in pend for x in (f.get("problemas") or ["folha de quadros ainda não conferida"]))[:300]


def _conferencia(canal, tid, avisar):
    return _conferir_linha(canal, tid, False)


def _conferencia_short(canal, tid, avisar):
    return _conferir_linha(canal, tid, True)


FAZER = {"audio": _audio, "capa": _capa, "cenas": _cenas, "montagem": _montagem, "seo": _seo, "conferencia": _conferencia,
         "montagem_short": _montagem_short, "conferencia_short": _conferencia_short}


# ---------------- a fila ----------------
ENVIO = threading.RLock()  # uma postagem por vez (fila ou botao). Ordem: ENVIO antes de NAVEGADOR
POSTAGEM_ESPERA = {"n": 0}  # passos do Studio esperando o navegador: a producao da a vez


class vez_da_postagem:
    """with vez_da_postagem(avisar): os passos do Studio pegam o navegador assim que a etapa atual da producao terminar."""
    def __init__(self, avisar):
        self.avisar = avisar

    def __enter__(self):
        POSTAGEM_ESPERA["n"] += 1
        try:
            while not NAVEGADOR.pegar_site("studio", 1):
                self.avisar(0, "Vídeo no YouTube. Esperando a vez no Studio…")
        finally:
            POSTAGEM_ESPERA["n"] -= 1

    def __exit__(self, *a):
        NAVEGADOR.soltar_site("studio")


SITES_JUNTOS = ("audio", "cenas")  # cada uma tem um ajudante que adianta os proximos videos


class _Navegador:
    """O navegador do robo (14/12/2026, V164). Por tarefa (pegar_site): capa, audio, cenas e studio (SEO e postagem)
    convivem, mas nunca dois videos na mesma tarefa. Sozinho (acquire/with): so o login e a limpeza das contas."""
    def __init__(self):
        self._c = threading.Condition()
        self._dono, self._n, self._sites, self._quer, self._posta = None, 0, {}, 0.0, 0.0

    def _marca(self):
        """Avisa os outros programas do computador que este navegador esta (ou nao) em uso aqui."""
        import robo_suno
        robo_suno.USO.marcar(bool(self._dono or self._sites))

    def _outros(self):
        eu = threading.get_ident()
        return any(d != eu for d in self._sites.values())

    def acquire(self, blocking=True, timeout=-1):
        eu = threading.get_ident()
        fim = None if timeout is None or timeout < 0 else time.time() + timeout
        with self._c:
            while (self._dono not in (None, eu)) or self._outros():
                if not blocking:
                    return False
                self._quer = time.time()
                falta = 1 if fim is None else min(1, fim - time.time())
                if falta <= 0:
                    return False
                self._c.wait(falta)
            self._dono, self._n = eu, self._n + 1
            self._marca()
            return True

    def release(self):
        with self._c:
            if self._dono != threading.get_ident():
                raise RuntimeError("navegador solto por quem nao segurava")
            self._n -= 1
            if not self._n:
                self._dono = None
            self._marca()
            self._c.notify_all()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *a):
        self.release()

    def pegar_site(self, site, timeout=1):
        eu, fim = threading.get_ident(), time.time() + timeout
        with self._c:
            while self._dono not in (None, eu) or site in self._sites or time.time() - self._quer < 2.5 \
                    or ((self._outros() or (site != "studio" and time.time() - self._posta < 2.5)) and not _memoria_ok()):
                if site == "studio" and POSTAGEM_ESPERA["n"]:
                    self._posta = time.time()  # com pouca memoria e um por vez: a postagem e a proxima
                falta = fim - time.time()
                if falta <= 0:
                    return False
                self._c.wait(min(1, falta))
            self._sites[site] = eu
            self._marca()
            return True

    def soltar_site(self, site):
        with self._c:
            self._sites.pop(site, None)
            self._marca()
            self._c.notify_all()

    def em_uso(self):
        """Alguma tarefa da fila ou postagem esta com a vez no navegador?"""
        with self._c:
            return bool(self._sites)

    def dividido(self):
        """Outra etapa esta no mesmo navegador agora? (entao nao fecha o Chrome nem as abas dela)"""
        with self._c:
            return self._outros()


def _memoria_ok(minimo=600):
    """Memoria livre (MB) para abrir um segundo site junto; com menos, faz uma etapa por vez."""
    try:
        import ctypes

        class M(ctypes.Structure):
            _fields_ = [("n", ctypes.c_ulong), ("uso", ctypes.c_ulong)] + [(k, ctypes.c_ulonglong) for k in "abcdefg"]
        m = M()
        m.n = ctypes.sizeof(M)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.b / 1048576 >= minimo
    except Exception:
        return True


NAVEGADOR = _Navegador()


class _CtrlAdiantar(controle.Controle):
    """Controle do adiantamento: obedece a pausa e o "cancelar tudo" da fila; "cancelar este tema" e so do tema atual."""

    def __init__(self, mestre):
        self._m, self.parar = mestre, False

    @property
    def pausado(self):
        return self._m.pausado

    @property
    def cancelar(self):
        return "tudo" if self.parar or self._m.cancelar == "tudo" else ""


TRAVA = threading.RLock()  # a tela e a producao mexem no mesmo arquivo: um de cada vez


def registrar(canal, texto):
    """O que entrou, saiu e terminou na fila vai para o Diario do app."""
    diario.anotar("Fila: " + texto)


def na_fila(canal):
    """Temas que estao na fila e ainda nao terminaram: saem das outras listas, para nao produzir duas vezes."""
    return {i["tema_id"] for i in ler(canal)["itens"] if i["status"] != "pronto"}

def _arq(canal):
    return os.path.join(producao.pastas.sub(canais.pasta_do_canal(canal), "agenda"), "fila_automatica.json")


def _resolvido(canal, tid):
    """Tema ja POSTADO (programado no YouTube) ou APROVADO pelo usuario: sai da tela Producao na hora (12/12/2026)."""
    try:
        _, t = producao._tema(canal, tid)
        pasta = t.get("pasta") or ""
        if t.get("situacao") == "publicado" or (pasta and producao.ja_no_youtube(pasta)):
            return True
        return bool(pasta) and producao.todos_aprovados(pasta)
    except Exception:
        return False


def ler(canal):
    d = canais.ler_json(_arq(canal)) or {"itens": [], "ativa": False}
    itens = d.get("itens") or []
    ficam = [i for i in itens if i.get("status") == "rodando" or not _resolvido(canal, i.get("tema_id"))]
    if len(ficam) != len(itens):
        for i in itens:
            if i not in ficam:
                registrar(canal, f"saiu da Produção (já postado ou aprovado): {i.get('titulo')}")
        d["itens"] = ficam
        try:
            gravar(canal, d)
        except Exception:
            pass
    return d


def gravar(canal, d):
    canais.gravar_json(_arq(canal), d)


def escolhas(canal):
    """Temas que podem entrar na fila, na ordem da data da agenda."""
    import agenda
    import temas
    v = agenda.visao(canal)
    quando = {x["tema_id"]: x.get("quando") for x in v["itens"] if x.get("tema_id") and not x.get("youtube") and not x.get("corte")}
    lst = [t for t in temas.ler(canal)["temas"] if t.get("situacao") in ("sugerido", "produzindo") and not t.get("pendente")]
    lst.sort(key=lambda t: quando.get(t["id"]) or "9999")
    return [{"id": t["id"], "titulo": t["titulo"], "quando": quando.get(t["id"]), "situacao": t["situacao"]} for t in lst]


def criar(canal, ids):
    """Soma os temas marcados a fila, na ordem da agenda. Nunca apaga o que ainda nao terminou."""
    lst = [x for x in escolhas(canal) if x["id"] in set(ids)]
    if not lst:
        raise ValueError("Marque pelo menos um tema.")
    with TRAVA:
        d = ler(canal)
        itens = [i for i in d["itens"] if i["status"] != "pronto" or i.get("postar_pendente")]
        ja = {i["tema_id"]: i for i in itens}
        for x in lst:
            _TIRAR.discard(x["id"])  # posto de novo na fila
            if x["id"] in ja:
                if ja[x["id"]]["status"] not in ("rodando", "pronto"):
                    ja[x["id"]]["status"] = "espera"
                continue
            itens.append({"tema_id": x["id"], "titulo": x["titulo"], "quando": x["quando"], "status": "espera",
                          "etapas": _etapas_do_item(canal, x["id"])})
            registrar(canal, f"entrou na fila: {x['titulo']} ({x['quando'] or 'sem data'})")
        itens.sort(key=lambda i: (i["status"] != "rodando", i.get("quando") or "9999"))
        d.update(ativa=True, criada_em=d.get("criada_em") or time.strftime("%d/%m/%Y %H:%M"), itens=itens)
        gravar(canal, d)
    return d


_TIRAR = set()  # temas removidos enquanto rodavam: a producao deles para no proximo aviso de andamento


def _removido(tid):
    if tid in _TIRAR:
        raise controle.Cancelado()


def tirar_short(canal, tid):
    """15/12/2026, usuario: tira so o Short; o longo continua sendo produzido e o Short nao e enviado."""
    import temas
    d = temas.ler(canal)
    for t in d["temas"]:
        if t["id"] == tid:
            t["sem_short"] = True
    temas.gravar(canal, d)
    with TRAVA:
        d = ler(canal)
        for i in d["itens"]:
            if i["tema_id"] == tid:
                for k in ETAPAS_SHORT:
                    i["etapas"].pop(k, None)
                registrar(canal, f"tirado só o Short: {i['titulo']}")
        gravar(canal, d)


def tirar(canal, tid, parado=False):
    """parado=True: nada rodando (queda ou trava), entao o tema que ficou como "produzindo" tambem pode sair."""
    with TRAVA:
        d = ler(canal)
        for i in d["itens"]:
            if i["tema_id"] == tid:
                if not parado and (i["status"] == "rodando" or any(e["status"] == "rodando" for e in i["etapas"].values())):
                    _TIRAR.add(tid)
                registrar(canal, f"tirado da fila: {i['titulo']}")
        d["itens"] = [i for i in d["itens"] if i["tema_id"] != tid]
        gravar(canal, d)
    return d


NOMES = {"audio": "Áudio", "capa": "Capa", "cenas": "Cenas", "montagem": "Montagem", "seo": "SEO",
         "conferencia": "Conferência",
         "montagem_short": "Montagem do Short", "conferencia_short": "Conferência do Short"}
_ultimo_passo = {"t": None}


def _passo(tema, etapa, msg):
    """Anota o que o app esta fazendo, sem repetir a mesma frase que so muda de numero."""
    chave = (tema, etapa, "".join(c for c in str(msg) if not c.isdigit()))
    if msg and chave != _ultimo_passo["t"]:
        _ultimo_passo["t"] = chave
        diario.anotar(f"{etapa}: {msg}", tema)


def cancelar_tudo(canal):
    """Esvazia a fila parada: os temas voltam para a lista da agenda. Os arquivos ficam nas pastas."""
    with TRAVA:
        d = ler(canal)
        for i in d["itens"]:
            if i["status"] != "pronto" or i.get("postar_pendente"):
                registrar(canal, f"cancelado: {i['titulo']}")
        d.update(itens=[], ativa=False)
        gravar(canal, d)
    return d


def _fechar_janelas():
    if not NAVEGADOR.acquire(blocking=False):
        return  # outro trabalho esta usando o navegador do robo
    try:
        _fechar_mesmo()
    finally:
        NAVEGADOR.release()


def _fechar_mesmo():
    try:
        import robo_suno
        robo_suno.fechar_navegador()
    except Exception:
        pass


_MAIOR = {}


def _so_frente(tid, pct):
    """Porcentagem que nunca volta para tras no mesmo tema."""
    pct = max(_MAIOR.get(tid, 0), pct)
    _MAIOR[tid] = pct
    return pct


_ANTIGOS, _SAIRAM = {}, {}  # por canal: prontos de filas anteriores (fora da conta); postados nesta que ja sairam (contam 100%)


def da_producao(canal):
    """Videos que entram na porcentagem: so os desta producao."""
    return [x for x in ler(canal)["itens"] if x["tema_id"] not in _ANTIGOS.get(canal, ())]


def contagem(canal):
    itens, sairam = da_producao(canal), len(_SAIRAM.get(canal, ()))
    return {"prontos": sairam + sum(1 for x in itens if x["status"] == "pronto"), "total": sairam + len(itens),
            "sairam": sairam, "itens": {x["tema_id"]: x["status"] for x in itens}}


def andamento_etapa(tid, etapa):
    """Quanto da etapa que esta rodando ja foi (0 a 99), o mesmo numero usado no total."""
    return max(0, min(99, _MAIOR.get((tid, etapa), 0)))


def progresso(canal, tid=None, etapa=None, pct=0):
    """Total da fila = media dos videos: cada um vale 100 / quantidade, tenha ou nao Short (3 videos: 1% de um = 0,33%). Video com erro nao conta
    como feito (13/12/2026, usuario: mostrava 43% com quase tudo por fazer)."""
    itens, sairam = da_producao(canal), len(_SAIRAM.get(canal, ()))
    soma, total = float(sairam), sairam + len(itens)
    for x in itens:
        feito = 0.0
        for k, e in x["etapas"].items():
            if e["status"] in ("ok", "aviso") or x["status"] == "pronto":
                feito += 1
            elif x["tema_id"] == tid and k == etapa:
                feito += max(0, min(99, _so_frente((tid, k), int(pct)))) / 100
        soma += feito / max(1, len(x["etapas"]))
    return min(100, int(100 * soma / total + 1e-6)) if total else 0


def _por_que_parou(canal):
    d = ler(canal)
    if d.get("ativa"):
        return "A produção automática parou no meio e não seguiu"
    if any(x["status"] in ("erro", "esperando") for x in d["itens"]):
        return "A produção automática parou com tema por terminar"
    return "A produção automática terminou"


ESPERA_ENVIO_S = 300  # entre uma tentativa de envio e outra do mesmo video


def rodar(canal, ctrl, avisar=lambda p, m: None, fazer=None, postar_tema=None, fechar=_fechar_janelas):
    """Roda a fila ate o fim. O que ja esta com visto verde nao e refeito; tema com erro ou esperando tenta de novo."""
    fazer = fazer or FAZER
    _MAIOR.clear()  # cada vez que a fila roda, a contagem comeca do zero
    controle.usar(ctrl)
    try:
        import energia
        energia.vigiar(lambda: _por_que_parou(canal))  # 5 min sem atividade = pergunta se hiberna (chave Desligar PC)
    except Exception as e:
        diario.erro("O vigia de desligar o PC não ligou", e)
    _NA_VEZ.clear()
    destravar(canal)
    d = ler(canal)
    _ANTIGOS[canal] = {x["tema_id"] for x in d["itens"] if x["status"] == "pronto" and not x.get("postar_pendente")}
    _SAIRAM[canal] = set()
    d["ativa"] = True
    for i in d["itens"]:
        if i["status"] != "pronto":
            i["status"] = "espera"
            for k, v in _etapas_do_item(canal, i["tema_id"]).items():
                i["etapas"].setdefault(k, v)  # fila antiga: ganha as etapas do Short
            if not tem_short(canal, i["tema_id"]):
                for k in ETAPAS_SHORT:
                    i["etapas"].pop(k, None)
            for e in i["etapas"].values():
                if e["status"] != "ok":
                    e.update(status="espera", msg="")
    gravar(canal, d)
    feitos = set()
    ctrl2, ajudantes, adiantadas = _CtrlAdiantar(ctrl), [], {}  # adiantadas: (tema, etapa) -> tentativas

    def proximo_adianto(e):
        """O video mais alto da fila que ja pode fazer a etapa `e` (as anteriores dele prontas)."""
        m = modos(canal)
        if m[e] != "auto":
            return None
        for x in ler(canal)["itens"]:
            ref = x.get("refazer")
            if x["status"] != "espera" or (x["tema_id"] in feitos and not ref) \
                    or adiantadas.get((x["tema_id"], e), 0) >= (3 if ref else 1):
                continue
            if e == "cenas" and x["etapas"]["audio"]["status"] not in ("ok", "aviso"):  # as cenas saem da letra
                continue
            if x["etapas"][e]["status"] == "espera":
                return x
        return None

    enviados = []  # postados nesta fila (o tema postado sai da lista; a frase final conta por aqui)
    envios = {}  # tema -> [tentativas nesta fila, hora da ultima]

    def envio_parado(espera=ESPERA_ENVIO_S):
        """Video pronto cujo envio falhou: o de data mais proxima, ate 3 tentativas por fila."""
        if not postar_tema:
            return None
        import temas as _temas
        datas = {x["id"]: x.get("agendado_para") or "9999" for x in _temas.ler(canal)["temas"]}
        ops = [x["tema_id"] for x in ler(canal)["itens"] if x["status"] == "pronto" and x.get("postar_pendente")
               and envios.get(x["tema_id"], [0, 0])[0] < 3 and time.time() - envios.get(x["tema_id"], [0, 0])[1] >= espera]
        return min(ops, key=lambda t: datas.get(t, "9999")) if ops else None

    def adiantar(e):
        """14/12/2026 (usuario, V164): um ajudante por etapa (audio, cenas). Cada um pega o proximo video de cima para
        baixo, ao lado da montagem, da postagem e do outro ajudante; so para quando nao ha nada que possa fazer."""
        controle.usar(ctrl2)
        while not ctrl2.cancelar:
            if ctrl2.pausado or not proximo_adianto(e) \
                    or not NAVEGADOR.pegar_site(e, 1):
                time.sleep(0.5)
                continue
            try:
                with TRAVA:  # escolhe e marca de uma vez: a fila principal nao pega o mesmo
                    x = proximo_adianto(e)
                    if not x:
                        continue
                    tid = x["tema_id"]
                    adiantadas[(tid, e)] = adiantadas.get((tid, e), 0) + 1
                    mudar(tid, e, status="rodando", msg="")
                diario.anotar(f"{NOMES[e]}: adiantando ao lado dos outros vídeos da fila", x["titulo"])
                try:
                    obs = fazer[e](canal, tid, controle.avisador(ctrl2, lambda p, m: (_removido(tid), _passo(x["titulo"], NOMES[e], m))))
                    mudar(tid, e, status="aviso" if obs else "ok", msg=obs or "")
                    diario.anotar(f"{NOMES[e]}: adiantado, pronto", x["titulo"])
                except controle.Cancelado:
                    mudar(tid, e, status="espera", msg="")
                except Exception as er:  # nao vira erro: na vez do tema a etapa e feita de novo
                    diario.anotar(f"{NOMES[e]}: não deu para adiantar ({er}); faço na vez do tema", x["titulo"])
                    mudar(tid, e, status="espera", msg="")
                finally:
                    fechar()
            except Exception as er:
                diario.erro("O ajudante da fila tropeçou; ele continua", er)
                time.sleep(5)
            finally:
                NAVEGADOR.soltar_site(e)

    def pegar_navegador(aviso, site):
        n = 0
        while not NAVEGADOR.pegar_site(site, 1):
            n += 1
            if n == 2:
                aviso(0, "aguardando a tarefa em andamento terminar…")
            ctrl.ponto()

    def mudar(tid, etapa=None, **kw):
        with TRAVA:
            d = ler(canal)  # rele: a pessoa pode ter posto ou tirado um tema enquanto rodava
            for i in d["itens"]:
                if i["tema_id"] == tid:
                    (i["etapas"][etapa] if etapa else i).update(kw)
                    if not etapa and "status" in kw:
                        registrar(canal, f"{kw['status']}: {i['titulo']}")
            d.update(rodando_em=int(time.time()), versao=VERSAO_APP)
            gravar(canal, d)

    def postador():
        """14/12/2026, usuario: "enquanto produzia, postava o que estava pronto". A postagem corre ao lado da fila: o video
        sobe sem usar o navegador do robo; so os passos do Studio esperam a vez nele (e passam na frente)."""
        controle.usar(ctrl3)
        while not ctrl3.cancelar:
            with ENVIO:
                tid = envio_parado(0 if fim_fila.is_set() else ESPERA_ENVIO_S)
                if tid:
                    postando.set()
                    diario.anotar("Postando o que já está pronto, sem parar a produção", tid)
                    try:
                        _postar(tid, controle.avisador(ctrl3, lambda p, m: postando_msg.update(m=m)))  # o andamento aparece em Produzidos
                    except controle.Cancelado:
                        return
                    except Exception as e:
                        diario.erro("A postagem ao lado da fila parou", e, tid)
                    finally:
                        postando.clear()
            time.sleep(1)

    def falta_postar():
        """A producao acabou: ainda ha video subindo ou esperando para subir?"""
        fim_fila.set()
        if not (poster and poster.is_alive()) or not (postando.is_set() or envio_parado(0)):
            return False
        avisar(99, "Produção pronta. Terminando de postar: " + (postando_msg.get("m") or "começando…"))
        return True

    def _postar(tid, av=None):
        envios[tid] = [envios.get(tid, [0, 0])[0] + 1, time.time()]
        try:
            msg = postar_tema(canal, tid, av or (lambda p, m: avisar(_so_frente(("postar", tid), p), m)))  # nao duplica o que ja subiu
        except controle.Cancelado:
            raise
        except Exception as e:
            diario.erro("Envio ao YouTube não foi feito", e, tid)
            import requests
            rede = isinstance(e, requests.RequestException)
            mudar(tid, postagem=(f"Não postei: {REDE}; continuo sozinho quando ela voltar" if rede else f"Não postei: {e}")[:500])
            return  # continua pendente: tenta de novo ao continuar a fila
        diario.anotar("Envio ao YouTube: " + (msg or "postagem automática desligada, nada enviado"), tid)
        if msg and "NÃO foi programado" in msg:  # enviado, mas parado no meio: continua pendente e termina sozinho depois
            mudar(tid, postagem=msg[:500])
            return
        mudar(tid, postar_pendente=False, **({"postagem": msg[:500]} if msg else {}))
        if msg:
            enviados.append(tid)
        if msg and _resolvido(canal, tid):  # terminou e foi ao ar: sai de Producao e de Produzidos na hora (12/12/2026)
            tirar(canal, tid)
            if tid not in _ANTIGOS.get(canal, ()):
                _SAIRAM.setdefault(canal, set()).add(tid)
        fechar()

    ctrl3, postando, fim_fila, postando_msg, poster = _CtrlAdiantar(ctrl), threading.Event(), threading.Event(), {}, None
    if postar_tema:  # tambem o que ficou pronto antes de cair a luz ou fechar o app
        poster = threading.Thread(target=postador, daemon=True)
        poster.start()

    def pronto_para_montar(x):
        """14/12/2026, usuario (V164): a montagem so depende das etapas anteriores do proprio video. O primeiro de cima que
        ja tem capa, audio e cenas e montado; enquanto isso os outros adiantam o que falta (adiantar)."""
        return all((x["etapas"].get(e) or {"status": "ok"})["status"] in ("ok", "aviso") for e in ("capa", "audio", "cenas"))

    tentadas, reparados = set(), {}

    def reparar(limite=3):
        """Vigia da fila. 1a correcao na hora (limite=1), para nao perder a vez; as outras no fim da fila. Cada tema que deu erro e refeito sozinho, ate 3 vezes, com espera
        cada vez maior (30 s, 2 min, 5 min), sem a pessoa clicar (13/12/2026, usuario: "para ele nao parar")."""
        with TRAVA:
            d = ler(canal)
            ruins = [x for x in d["itens"] if x["status"] in ("erro", "esperando") and reparados.get(x["tema_id"], 0) < limite
                     and not any(so_a_pessoa(e.get("msg")) for e in x["etapas"].values() if e["status"] in ("erro", "manual"))]
            for x in ruins:
                reparados[x["tema_id"]] = reparados.get(x["tema_id"], 0) + 1
                por = "; ".join(f"{NOMES[k]}: {e['msg']}" for k, e in x["etapas"].items() if e["status"] in ("erro", "manual") and e.get("msg"))
                diario.anotar(f"O app vai corrigir e tentar de novo sozinho ({por[:200]})", x["titulo"])
                _limpar_item(x)
            if ruins:
                gravar(canal, d)
        if ruins:
            fechar()  # navegador novo: resolve a maioria das quedas
            for _ in range(ESPERA_REPARO_S * (1, 4, 10)[max(reparados[x["tema_id"]] for x in ruins) - 1]):
                avisar(1, "Corrigindo o que deu erro e tentando de novo…")
                ctrl.ponto()
                time.sleep(1)
        return bool(ruins)

    def capas_primeiro():
        """12/12/2026 (usuario): primeiro a capa de TODOS os videos da fila, de cima para baixo; a miniatura aparece na
        lista assim que cada uma fica pronta. Capa que falhar aqui e tentada de novo na vez do tema."""
        if modos(canal)["capa"] == "manual" or (canais.config_canal(canal).get("capa") or {}).get("criador") == "manual":
            return
        falhas = 0
        while falhas < 2:  # duas seguidas sem sair (ChatGPT fora do ar, sem login): segue e tenta na vez de cada tema
            faltam = [x for x in ler(canal)["itens"] if x["status"] == "espera" and x["tema_id"] not in feitos | tentadas
                      and (x["etapas"].get("capa") or {}).get("status") == "espera"]
            if not faltam:
                break
            x = faltam[0]
            tid = x["tema_id"]
            tentadas.add(tid)
            rot = f"Criando as capas da fila: falta{'m' if len(faltam) > 1 else ''} {len(faltam)} · {x['titulo']}"
            try:
                ctrl.ponto()
                pegar_navegador(lambda p, m: avisar(1, m), "capa")
            except controle.Cancelado:
                break
            try:
                mudar(tid, "capa", status="rodando", msg="")
                diario.anotar("Capa: começou (capas de toda a fila primeiro)", x["titulo"])
                obs = fazer["capa"](canal, tid, controle.avisador(ctrl, lambda p, m: (_removido(tid), avisar(1, f"{rot}: {m}"))))
                mudar(tid, "capa", status="aviso" if obs else "ok", msg=obs or "")
                falhas = 0
            except controle.Cancelado:
                mudar(tid, "capa", status="espera")
                if ctrl.cancelar == "tudo":
                    break
                mudar(tid, status="cancelado")
                ctrl.cancelar, ctrl.pausado = "", False
            except Exception as e:
                falhas += 1
                diario.erro("Capa não saiu agora; tento de novo na vez do tema", e, x["titulo"])
                mudar(tid, "capa", status="espera", msg="")
            finally:
                fechar()
                NAVEGADOR.soltar_site("capa")

    while True:
        if not ajudantes:  # ja comecam junto com as capas: ninguem fica parado a toa
            for e in SITES_JUNTOS:
                ajudantes.append(threading.Thread(target=adiantar, args=(e,), daemon=True))
                ajudantes[-1].start()
        if ctrl.cancelar != "tudo":
            capas_primeiro()
        if ctrl.cancelar == "tudo":
            break
        try:
            reparar(1)
        except controle.Cancelado:
            break
        itens = ler(canal)["itens"]
        # o video completo entra na montagem antes de tudo; o que precisa refazer segue com os ajudantes (14/12/2026)
        i = next((x for x in itens if x["status"] == "espera" and x.get("refazer") and pronto_para_montar(x)), None) \
            or next((x for x in itens if x["status"] == "espera" and x["tema_id"] not in feitos and pronto_para_montar(x)), None) \
            or next((x for x in itens if x["status"] == "espera" and x.get("refazer")), None) \
            or next((x for x in itens if x["status"] == "espera" and x["tema_id"] not in feitos), None)
        if not i:
            try:
                if reparar():
                    continue
                if falta_postar():
                    ctrl.ponto()
                    time.sleep(1)
                    continue  # tema posto na fila enquanto isso tambem e produzido
            except controle.Cancelado:
                pass
            break
        fim_fila.clear()
        tid = i["tema_id"]
        feitos.add(tid)
        _NA_VEZ.clear()
        _NA_VEZ.add(tid)
        for k in [k for k in _MAIOR if k[0] == tid]:
            _MAIOR.pop(k)
        mudar(tid, refazer=False)
        destravar(canal)  # alguem passou uma etapa para Manual no meio: no modo automatico isso nao para a fila
        corrigir_tema(canal, tid)
        n, total = len(feitos), len(itens)
        mudar(tid, status="rodando")
        ordem = [e for e in ORDEM if e in i["etapas"]]
        feitas = [NOMES[e] for e in ordem if i["etapas"][e]["status"] == "ok"]
        if feitas:
            diario.anotar("Continuidade: já feito, não refaz: " + ", ".join(feitas), i["titulo"])
        try:
            diario.anotar(registro_do_audio(canal, tid), i["titulo"])
        except Exception:
            pass
        linhas_ruins, ha_manual, ha_erro = set(), False, False
        try:
            ctrl.ponto()
            for k, etapa in enumerate(ordem):
                if i["etapas"][etapa]["status"] == "ok":
                    continue
                if LINHA.get(etapa) in linhas_ruins:  # a conferencia espera a montagem da MESMA linha; a outra linha segue
                    mudar(tid, etapa, status="espera", msg="espera a montagem desta linha")
                    continue
                ctrl.ponto()
                _removido(tid)
                if etapa in ETAPAS_SHORT and _sem_short(canal, tid):
                    continue
                modo = modos(canal)["video_final" if etapa.startswith("conferencia") else etapa.replace("_short", "")]
                # 11/12/2026 (usuario: "a porcentagem volta do nada"): a montagem tem varias partes (longo, Short,
                # musicas, legenda), cada uma contando de 0 a 100. O circulo so anda para FRENTE dentro do tema.
                aviso = controle.avisador(ctrl, lambda p, m, k=k, e=etapa: (
                    _removido(tid),
                    _passo(i["titulo"], NOMES[e], m),
                    avisar(progresso(canal, tid, e, p),
                           f"{i['titulo']} · {e}: {m}"),
                    None))
                com_nav = modo != "manual" and etapa in COM_JANELA
                site = "studio" if etapa == "seo" else etapa  # o SEO consulta o Studio: mesma vez da postagem
                soltar = lambda s=site: NAVEGADOR.soltar_site(s)
                if com_nav:
                    pegar_navegador(aviso, site)
                    agora = next((x for x in ler(canal)["itens"] if x["tema_id"] == tid), i)["etapas"][etapa]["status"]
                    if agora in ("ok", "aviso"):  # ja veio pronto do adiantamento
                        soltar()
                        continue
                mudar(tid, etapa, status="rodando", msg="")
                nome, ini = NOMES[etapa], time.time()
                diario.anotar(f"{nome}: começou" + (" (modo Manual)" if modo == "manual" else ""), i["titulo"])
                try:
                    if modo == "manual":
                        _ja_feita(canal, tid, etapa)
                        obs = None
                    else:
                        try:
                            obs = fazer[etapa](canal, tid, aviso)
                        except Manual:
                            raise
                        except Exception as e:
                            if etapa == "audio" and not ctrl.pausado:
                                raise
                            ctrl.ponto()  # a conexao caiu com a fila em pausa: espera Continuar e retoma (nao vira erro)
                            aviso(0, f"deu erro ({e}); tentando de novo…")
                            obs = fazer[etapa](canal, tid, aviso)
                except Manual as e:
                    diario.anotar(f"{nome}: PAROU esperando você: {e}", i["titulo"])
                    mudar(tid, etapa, status="manual", msg=str(e))
                    if LINHA.get(etapa):
                        linhas_ruins.add(LINHA[etapa])
                        ha_manual = True
                        continue
                    mudar(tid, status="esperando")
                    break
                except controle.Cancelado:
                    diario.anotar(f"{nome}: CANCELADO por você", i["titulo"])
                    raise
                except Exception as e:
                    diario.erro(f"{nome} parou e o tema não seguiu", e, i["titulo"])
                    mudar(tid, etapa, status="erro", msg=str(e)[:400])
                    if LINHA.get(etapa):  # erro so numa linha (longo ou Short): a outra continua e o proximo tema tambem
                        linhas_ruins.add(LINHA[etapa])
                        ha_erro = True
                        continue
                    mudar(tid, status="erro")
                    break
                finally:
                    if com_nav:
                        fechar()
                        soltar()
                mudar(tid, etapa, status="aviso" if obs else "ok", msg=obs or "")
                s = int(time.time() - ini)
                diario.anotar(f"{nome}: terminou em {s // 60} min {s % 60} s" + (f" com aviso: {obs}" if obs else ""),
                              i["titulo"])
            else:
                if ha_erro or ha_manual:
                    mudar(tid, status="erro" if ha_erro else "esperando")
                    continue
                mudar(tid, status="pronto", **({"postar_pendente": True} if postar_tema else {}))  # o postador ve e posta
        except controle.Cancelado:
            mudar(tid, status="cancelado")
            for etapa, e in next((x for x in ler(canal)["itens"] if x["tema_id"] == tid), i)["etapas"].items():
                if e["status"] == "rodando":
                    mudar(tid, etapa, status="espera")
            if ctrl.cancelar == "tudo":
                break
            ctrl.cancelar, ctrl.pausado = "", False
    _NA_VEZ.clear()
    ctrl3.parar = True
    if poster:
        poster.join(90)
    ctrl2.parar = True  # a fila acabou ou foi cancelada: o adiantamento para no proximo ponto
    for th in ajudantes:
        th.join(90)
    with TRAVA:
        d = ler(canal)
        d["ativa"] = False
        gravar(canal, d)
    prontos = sum(1 for x in d["itens"] if x["status"] == "pronto")
    postou = f"{len(set(enviados))} vídeo(s) enviado(s) ao YouTube. " if enviados else ""
    if not d["itens"]:
        return "Fila terminada. " + (postou or "Nada foi postado.")
    return f"{prontos} de {len(d['itens'])} tema(s) em 📦 Produzidos. " + postou + (
        " | ".join(x["postagem"] for x in d["itens"] if x.get("postagem")) or ("" if postou else "Nada foi postado."))


def _ja_feita(canal, tid, etapa):
    """Etapa em Manual: so passa se a pessoa ja fez."""
    pasta, _ = producao.pasta_tema(canal, tid)
    if etapa == "audio":
        ok = bool(producao._arqs(pasta, "audio", producao.EXT_AUDIO))
    elif etapa == "capa":
        import capas
        capas.entregar_ao_tema(canal, tid)  # capa ligada no Thumbs tambem vale no modo Manual
        ok = bool(producao._arqs(pasta, "capa", producao.EXT_IMG))
    elif etapa == "cenas":
        ok = bool(producao._arqs(pasta, "cenas", producao.EXT_IMG + producao.EXT_VIDEO))
    elif etapa == "montagem":
        ok = "longo" not in _falta_montar(canal, tid)
    elif etapa == "montagem_short":
        ok = "short" not in _falta_montar(canal, tid)
    elif etapa == "seo":
        ok = bool(producao._ler(pasta, "seo").get("gerado_em"))
    else:
        ok = producao._tema(canal, tid)[1].get("situacao") == "produzido"
    if not ok:
        raise Manual(f"Etapa em Manual: faça {etapa} na aba Produção e clique em Continuar a fila.")
