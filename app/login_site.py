"""Site deslogado no meio do trabalho (13/12/2026, pedido do usuario): o app NAO da erro. Pede o login na hora, traz a
janela para a frente, espera a pessoa entrar e continua sozinho do mesmo ponto. Fechar a janela desiste."""
import json
import threading
import time

NOMES = {"chatgpt": "ChatGPT", "flow": "Google Flow", "suno": "Suno", "nuivi": "NUIVI", "studio": "YouTube Studio"}
# NUIVI (14/12/2026): login pelo Clerk. Enquanto o Clerk nao responde, conta como "fora" (nunca da por logado sem ver)
JS_NUIVI = "!(window.Clerk&&Clerk.loaded&&Clerk.user)"
JS_SUNO = ("/sign-?in|login/i.test(location.pathname+location.host)||"
           "[...document.querySelectorAll('button,a')].some(e=>/^(sign in|log in|entrar)$/i.test((e.innerText||'').trim()))")
PASSO = 2
AGORA = {}  # o pedido aberto: {"nome", "tid"}; a tela do app mostra o aviso grande


class ErroLoginSite(Exception):
    pass


def mostrar():
    """Traz a janela do login para a frente das outras."""
    import robo_suno as R
    tid = AGORA.get("tid")
    if not tid:
        return False
    try:
        jan = R._cmd_browser("Browser.getWindowForTarget", targetId=tid)["windowId"]
        for e in ("minimized", "normal"):  # so "trazer para a frente" nao passa na frente de outro programa
            R._cmd_browser("Browser.setWindowBounds", windowId=jan, bounds={"windowState": e})
        R._cmd_browser("Target.activateTarget", targetId=tid)
        return True
    except Exception:
        return False


class pedido:
    """with pedido("ChatGPT", tid): a tela do app mostra o pedido de login enquanto durar."""
    def __init__(self, nome, tid=None):
        self.d = {"nome": nome, "tid": tid, "em": time.time()}

    def __enter__(self):
        import diario
        AGORA.clear()
        AGORA.update(self.d)
        diario.anotar(f"{self.d['nome']} deslogado: pedi o login na hora e estou esperando.")
        threading.Thread(target=mostrar, daemon=True).start()
        return self

    def __exit__(self, tipo, *a):
        import diario
        if AGORA.get("em") == self.d["em"]:
            AGORA.clear()
        diario.anotar(f"{self.d['nome']}: " + ("login não foi feito." if tipo else "login feito; continuando de onde parou."))


def _ler(aba, js):
    try:
        return aba.js(js)
    except Exception as e:
        if "script:" in str(e) or "context" in str(e).lower():  # a pagina estava trocando
            return None
        raise ErroLoginSite("a janela do login foi fechada antes de terminar")


def marcar(site, ok):
    """Login do site: um so, vale para todos os canais e para sempre (14/12/2026, usuario). So cai se o site deslogar."""
    import studio_dicas as S
    logins = S.estado().get("logins") or {}
    if logins.get(site) is not ok:
        S._gravar_estado(logins={**logins, site: ok})


def garantir(aba, site, fora, url, avisar, pct=5):
    """Se o site estiver deslogado, pede o login, espera e volta para url. Devolve True se precisou pedir."""
    nome, host, dentro = NOMES[site], url.split("/")[2].replace("www.", ""), 0

    def no_site():
        h = _ler(aba, "document.readyState=='complete'&&location.host") or ""
        return host in h or (site == "flow" and "google" in h and "accounts" not in h)
    for n in range(2):  # a pagina ainda podia estar abrindo: confirma com 2 leituras
        if n:
            time.sleep(PASSO)
        f = _ler(aba, fora)
        if not f:
            if f is False and no_site():
                marcar(site, True)  # ja esta dentro: apaga um "falta autorizar" antigo
            return False
    marcar(site, False)
    with pedido(nome, (getattr(aba, "info", None) or {}).get("id")):
        while dentro < 2:
            avisar(pct, f"Esperando você entrar na sua conta do {nome} na janela que abriu. Depois continuo sozinho…")
            time.sleep(PASSO)
            dentro = dentro + 1 if no_site() and _ler(aba, "!(" + fora + ")") else 0
    marcar(site, True)
    avisar(pct, f"Login no {nome} feito. Continuando…")
    aba.cmd("Page.navigate", url=url)
    time.sleep(PASSO)
    aba.esperar(f"document.readyState=='complete'&&location.host.includes({json.dumps(host)})", 60)
    time.sleep(PASSO)
    return True
