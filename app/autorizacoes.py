"""TODAS AS AUTORIZACOES DE UMA VEZ (13/12/2026, usuario): ao conectar um canal, o app pede tudo em seguida, numa sequencia so,
para a producao nao parar depois por falta de autorizacao.

1. Google: uma tela so (ver o canal, postar e relatorios).  2. Robo na conta dona do canal.  3. Telefone confirmado no
YouTube (video longo e capa propria).  4. Sites que o robo usa (ChatGPT, Flow e Suno), so se estiverem deslogados.
O app nunca ve senha, codigo nem telefone: quem digita e a pessoa, na janela que abre.
"""
import os
import time

import canais
import cofre
import google_conta

NOMES = {"google": "Permissão do Google (ver, postar e relatórios)",
         "robo": "Robô na conta dona do canal",
         "telefone": "Telefone confirmado no YouTube (vídeo longo e capa própria)",
         "chatgpt": "Login no ChatGPT (capas)", "flow": "Login no Google Flow (cenas)", "suno": "Login na Suno (músicas)", "nuivi": "Login na NUIVI (músicas)"}
SEGREDOS = ("google", "google_escrita", "google_analytics")
CAMPO = {"robo": "robo_no_canal", "telefone": "telefone_confirmado"}
SITES = ("chatgpt", "flow", "suno", "nuivi")
MUSICA = ("suno", "nuivi")  # so o login do gerador escolhido para o canal e pedido
ESPERA_S = 900


class Pulou(Exception):
    pass


class Ausente(Exception):
    """A pessoa nao apareceu em 15 minutos: nao adianta segurar o navegador com os outros pedidos."""


def _perfil(canal):
    p = next((x for x in cofre.listar_perfis() if x.get("canal") == canal and x.get("google_conectado")), None)
    if not p:
        raise ValueError("Canal não conectado.")
    return p


def marcar(canal, **campos):
    """robo=..., telefone=... no canal; sem pasta de trabalho ainda, fica no perfil e vale ate a pasta nascer."""
    p = _perfil(canal)
    cofre.atualizar_meta(p["id"], autorizado={**(p.get("autorizado") or {}), **campos})
    if canais.pasta_do_canal(canal):
        canais.gravar_config_canal(canal, {CAMPO[k]: v for k, v in campos.items()})


def _vale(canal, p, k):
    v = canais.config_canal(canal).get(CAMPO[k])
    if v is None:
        v = (p.get("autorizado") or {}).get(k)
    return v is not False  # canal antigo, que ja postava, nao tem o registro: vale como feito


def estado(canal):
    """So olha o que esta guardado (sem internet). [{k, nome, ok}]"""
    import studio_dicas as S
    p = _perfil(canal)
    pasta = cofre.Perfil(p["id"]).pasta
    sites = S.estado().get("logins") or {}
    ok = {"google": all(os.path.isfile(os.path.join(pasta, n + ".bin")) for n in SEGREDOS),
          **{k: _vale(canal, p, k) for k in CAMPO}, **{k: sites.get(k) is not False for k in SITES}}
    ger = canais.gerador_audio(canal)
    return [{"k": k, "nome": NOMES[k], "ok": ok[k]} for k in NOMES if k not in MUSICA or k == ger]


def faltam(canal):
    return [x["k"] for x in estado(canal) if not x["ok"]]


def pode_enviar(canal):
    """Tem o que o ENVIO precisa? (os logins dos sites de criacao nao seguram um video ja pronto)"""
    f = faltam(canal)
    return bool(canais.pasta_do_canal(canal)) and "robo" not in f and "telefone" not in f and tem_escrita(canal)


def tem_escrita(canal):
    return os.path.isfile(os.path.join(cofre.Perfil(_perfil(canal)["id"]).pasta, "google_escrita.bin"))


# ---------------- Google: uma permissao so ----------------
def google(canal=None, pedir=None, quem=None):
    """Tela unica do Google com tudo. Confere o canal e as caixinhas; guarda o mesmo acesso nos 3 lugares."""
    cred = (pedir or google_conta.pedir_permissao)(google_conta.ESCOPOS_TODOS)
    dados = quem(cred) if quem else None
    if canal:
        import postar
        if postar.YouTube(cred.token).meu_canal()[0] != canal:
            raise ValueError("Você autorizou outro canal. Nada foi guardado. Escolha este canal na tela do Google.")
        guardar(_perfil(canal)["id"], cred)
        if not google_conta.deu_tudo(cred):
            raise ValueError(google_conta.FALTOU_CAIXINHA)
    return cred, dados


def guardar(pid, cred):
    perfil = cofre.Perfil(pid)
    dados = google_conta.escopos_dados(cred)
    for nome, pede in zip(SEGREDOS, (google_conta.ESCOPOS, google_conta.ESCOPOS_ESCRITA, google_conta.ESCOPOS_ANALYTICS)):
        if set(pede) <= dados:
            google_conta.guardar(perfil, cred, nome)


def google_vale(canal):
    """Confere DE VERDADE as 3 permissoes (renova o acesso). Permissao retirada no Google = pede de novo."""
    perfil = cofre.Perfil(_perfil(canal)["id"])
    try:
        return bool(google_conta.token(perfil) and google_conta.token_escrita(perfil) and google_conta.token_analytics(perfil))
    except google_conta.PrecisaReconectar:
        return False


# ---------------- janela do robo ----------------
class Janela:
    """Uma janela so, visivel, para todos os logins. Se a pessoa fechar, a proxima etapa abre outra."""
    def __init__(self):
        import robo_suno as R
        self.R, self.aba, self.tid = R, None, None
        self.iniciei = not R._vivo() or R.escondido()
        if R._vivo() and R.escondido():
            R._fechar_chrome()  # leitura escondida dos numeros: sem isto a janela demorava ate 3 min para abrir
        if self.iniciei:
            R.abrir("about:blank")  # segura o navegador aberto mesmo que a pessoa feche a janela do login

    def tela(self, url):
        import studio_dicas as S
        import studio_robo
        if self.aba is not None:
            try:
                self.aba.js("1")
            except Exception:
                self.aba = None
        if self.aba is None:
            self.aba, self.tid, _ = S._abrir_aba(url, True)
            time.sleep(3)
            return studio_robo.Tela(self.aba)
        t = studio_robo.Tela(self.aba)
        t.ir(url)
        return t

    def fechar(self):
        try:
            self.aba.fechar()
        except Exception:
            pass
        try:
            if self.tid:
                self.R._fechar_alvo(self.tid)
            if self.iniciei:
                self.R._reiniciar_chrome()  # outra tarefa no mesmo navegador: ele continua aberto
        except Exception:
            pass


def _esperar(pronto, avisar, msg, pulou, passo=3):
    fim = time.time() + ESPERA_S
    while time.time() < fim:
        if pulou():
            raise Pulou("deixado para depois")
        if pronto():
            return True
        avisar(msg)
        time.sleep(passo)
    raise Ausente("ninguém respondeu em 15 minutos")


def _js(t, codigo):
    import studio_robo
    try:
        return t.js(codigo)
    except Exception as e:
        if "script:" in str(e) or "context" in str(e).lower():  # a pagina estava trocando
            return None
        raise studio_robo.ErroPasso("a janela foi fechada antes de terminar")


def robo(canal, nome, jan, avisar, pulou, conferir=True):
    """conferir=False: ja se sabe que a conta nao esta no navegador; mostra a tela de login na hora (14/12/2026)."""
    import studio_robo
    x = {"canal": canal, "canal_nome": nome}
    entrar = f"https://accounts.google.com/AddSession?continue=https://www.youtube.com/channel/{canal}/posts"
    if conferir:
        avisar(f"Conferindo se o robô já entra no canal {nome}…")
        t = jan.tela(f"https://www.youtube.com/channel/{canal}/posts")
        try:
            studio_robo.trocar_conta(t, x)
            return
        except studio_robo.ErroPasso:
            pass
    msg = f"Esperando você entrar, na janela que abriu, com a conta do Google dona do canal {nome}…"
    while True:
        t = jan.tela(entrar)
        _esperar(lambda: _js(t, "location.host") == "www.youtube.com", avisar, msg, pulou)
        avisar(f"Conta adicionada. Conferindo se ela tem o canal {nome}…")
        try:
            studio_robo.trocar_conta(t, x)
            return
        except studio_robo.ErroPasso:
            msg = f"Essa conta não tem o canal {nome}. Entre com a conta dona dele, na mesma janela."


def telefone(canal, nome, jan, avisar, pulou, yt=None):
    import postar
    yt = yt or postar.YouTube(google_conta.token_escrita(cofre.Perfil(_perfil(canal)["id"])))
    avisar("Conferindo se o YouTube já liberou vídeo longo e capa própria…")
    if yt.aceita_longo():
        return
    t = jan.tela("https://www.youtube.com/verify")

    def pronto():
        _js(t, "1")  # janela fechada = fica para depois
        return yt.aceita_longo()
    _esperar(pronto, avisar, f"Esperando você confirmar o telefone do canal {nome} na janela que abriu (só uma vez)…", pulou, 10)


def _site(k, jan, avisar, pulou):
    import capa_robo
    import cenas_robo
    import login_site
    url, fora, nome = {"chatgpt": (capa_robo.SITE, capa_robo._JS_DESLOGADO, "ChatGPT"),
                       "flow": (cenas_robo.SITES["flow"], cenas_robo._JS_LOGIN, "Google Flow"),
                       "suno": ("https://suno.com/create", login_site.JS_SUNO, "Suno"),
                       "nuivi": ("https://nuivi.com.br/studio", login_site.JS_NUIVI, "NUIVI")}[k]
    avisar(f"Conferindo o login no {nome}…")
    t = jan.tela(url)
    dentro = [0]

    def pronto():  # 2 leituras seguidas sem pedido de login (a pagina pode estar abrindo)
        host = _js(t, "document.readyState=='complete'&&location.host") or ""
        certo = url.split("/")[2].replace("www.", "") in host or (k == "flow" and "google" in host and "accounts" not in host)
        dentro[0] = dentro[0] + 1 if certo and _js(t, "!(" + fora + ")") else 0
        return dentro[0] >= 2
    _esperar(pronto, avisar, f"Esperando você entrar na sua conta do {nome} na janela que abriu…", pulou)


# ---------------- a sequencia ----------------
def tudo(canal, avisar=lambda p, m: None, itens=lambda l: None, pulou=lambda: False, trava=None, janela=None, passos=None):
    """Pede so o que falta, um atras do outro. Um pedido deixado para depois nao impede os seguintes. Devolve o que faltou."""
    import contextlib
    import controle
    import studio_dicas as S
    p = _perfil(canal)
    nome = p["nome"]
    lista = estado(canal)
    for x in lista:
        x["situacao"] = "ok" if x["ok"] else "falta"
    if lista[0]["ok"] and not (passos or {}).get("google") and not google_vale(canal):
        lista[0].update(ok=False, situacao="falta")
    itens(lista)
    fazer = {"google": lambda av: google(canal),
             "robo": lambda av: robo(canal, nome, jan[0], av, pulou),
             "telefone": lambda av: telefone(canal, nome, jan[0], av, pulou),
             **{k: (lambda av, k=k: _site(k, jan[0], av, pulou)) for k in SITES}}
    fazer.update(passos or {})
    jan, ausente = [None], False

    def rodar(x, n):
        nonlocal ausente
        pct = 5 + int(90 * n / len(lista))
        x["situacao"] = "agora"
        itens(lista)
        try:
            fazer[x["k"]](lambda m: avisar(pct, m))
            x.update(ok=True, situacao="ok", erro="")
        except controle.Cancelado:
            x["situacao"] = "falta"
            raise
        except Exception as e:
            ausente = ausente or isinstance(e, Ausente)
            x.update(ok=False, situacao="falta", erro=str(e)[:250])
            try:
                import diario
                diario.anotar(f"Autorização pendente em {nome}: {x['nome']}. Motivo: {x['erro']}")
            except Exception:
                pass
        if x["k"] in CAMPO:
            marcar(canal, **{x["k"]: x["ok"]})
        elif x["k"] in SITES:
            S._gravar_estado(logins={**(S.estado().get("logins") or {}), x["k"]: x["ok"]})
        itens(lista)

    if not lista[0]["ok"]:
        avisar(3, "Esperando você autorizar na tela do Google que abriu: escolha ESTE canal, marque TODAS as caixinhas e clique em Continuar ou Permitir.")
        rodar(lista[0], 0)
    if any(not x["ok"] for x in lista[1:]):
        if trava is not None:
            avisar(15, "Esperando o robô soltar o navegador…")
        with trava or contextlib.nullcontext():
            jan[0] = (janela or Janela)()
            try:
                for n, x in enumerate(lista[1:], 1):
                    if x["ok"] or ausente:
                        continue
                    if x["k"] == "telefone" and not tem_escrita(canal) and "telefone" not in (passos or {}):
                        x["erro"] = "precisa antes da permissão do Google"
                        continue
                    rodar(x, n)
            finally:
                jan[0].fechar()
    itens(lista)
    return [x for x in lista if not x["ok"]]


# ---------------- limpar (14/12/2026, usuario: botao em Configuracoes, so quando ELE quiser) ----------------
DOMINIOS = {"suno": ("suno.com",), "nuivi": ("nuivi.com.br",), "chatgpt": ("chatgpt.com", "openai.com")}


def _do_site(dominio, k):
    d = (dominio or "").lstrip(".").lower()
    return any(d == x or d.endswith("." + x) for x in DOMINIOS[k])


def sair_dos_sites(quais=("suno", "nuivi", "chatgpt"), abrir=None):
    """Sai da conta SO destes sites no navegador do robo. O login do Google (Flow e YouTube dos outros canais) nao e tocado."""
    import studio_dicas as S
    aba, tid, escondi = (abrir or S._abrir_aba)("about:blank")
    try:
        def deles():
            return [c for c in aba.cmd("Storage.getCookies").get("cookies", []) if any(_do_site(c.get("domain"), k) for k in quais)]
        for c in deles():
            aba.cmd("Network.deleteCookies", **{x: c[x] for x in ("name", "domain", "path", "partitionKey") if c.get(x)})
        for k in quais:
            for x in DOMINIOS[k]:
                aba.cmd("Storage.clearDataForOrigin", origin="https://" + x, storageTypes="all")
        if deles():
            raise RuntimeError("o navegador do robô não deixou sair da Suno, da NUIVI e do ChatGPT. Tente de novo.")
    finally:
        S._fechar(aba, tid, escondi)
    S._gravar_estado(logins={**(S.estado().get("logins") or {}), **{k: False for k in quais}})


def limpar(canal, avisar=lambda p, m: None, sair=None):
    """Suno, ChatGPT e a permissao do YouTube DESTE canal. O canal continua na lista; pastas e videos nao mudam."""
    perfil = cofre.Perfil(_perfil(canal)["id"])
    avisar(10, "Saindo da Suno, da NUIVI e do ChatGPT…")
    (sair or sair_dos_sites)()
    avisar(70, "Tirando a permissão do YouTube deste canal…")
    google_conta.esquecer(perfil)


def novo_canal(canal):
    """Canal recem-conectado: confere o que e DESTE canal. Login de site ja feito vale para todos os canais, para sempre."""
    import studio_dicas as S
    marcar(canal, robo=False, telefone=False)
    logins = S.estado().get("logins") or {}
    S._gravar_estado(logins={k: logins.get(k) is True for k in SITES})
