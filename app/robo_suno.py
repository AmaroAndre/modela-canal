"""ROBO DA SUNO: baixa as faixas de um tema usando a extensao "Musica Lucrativa PRO" (sem mexer no codigo dela).

Como funciona (igual ao robo do Studio do Radar): o app abre o Chrome com o "controle remoto" do proprio navegador
(DevTools Protocol), num perfil SO do robo, onde a pessoa instalou a extensao UMA vez e entrou com a licenca dela.
O robo abre a Biblioteca da Suno, abre o painel da extensao ligado a essa aba, marca so as faixas do tema e clica
em "Baixar Selecionadas". A licenca e conferida pela propria extensao. O aviso "Continue download" do conversor
e clicado pela PESSOA (o robo so avisa).
O login na Suno e a licenca sao feitos pela propria pessoa nessa janela (o app nunca ve nem guarda senha).
"""
import json
import os
import subprocess
import threading
import time
import unicodedata
import urllib.request

import base64
import socket
import struct
from urllib.parse import urlparse


class _WS:
    """Cliente websocket minimo (so texto, so 127.0.0.1): evita instalar biblioteca nova no app."""
    def __init__(self, url, timeout=60):
        u = urlparse(url)
        self.s = socket.create_connection((u.hostname, u.port), timeout=timeout)
        chave = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\n"
                        f"Connection: Upgrade\r\nSec-WebSocket-Key: {chave}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            c = self.s.recv(1024)
            if not c:
                raise ConnectionError("websocket fechado")
            resp += c
        if b" 101 " not in resp.split(b"\r\n")[0]:
            raise ConnectionError("websocket recusado")
        self.buf = resp.split(b"\r\n\r\n", 1)[1]

    def _ler(self, n):
        while len(self.buf) < n:
            c = self.s.recv(65536)
            if not c:
                raise ConnectionError("websocket fechado")
            self.buf += c
        d, self.buf = self.buf[:n], self.buf[n:]
        return d

    def send(self, texto):
        dados = texto.encode()
        n = len(dados)
        cab = bytes([0x81])
        if n < 126:
            cab += bytes([0x80 | n])
        elif n < 65536:
            cab += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            cab += bytes([0x80 | 127]) + struct.pack(">Q", n)
        m = os.urandom(4)
        self.s.sendall(cab + m + bytes(b ^ m[i % 4] for i, b in enumerate(dados)))

    def recv(self):
        partes = b""
        while True:
            b1, b2 = self._ler(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._ler(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._ler(8))[0]
            if b2 & 0x80:
                m = self._ler(4)
                d = bytes(b ^ m[i % 4] for i, b in enumerate(self._ler(n)))
            else:
                d = self._ler(n)
            op = b1 & 0x0F
            if op == 8:
                raise ConnectionError("websocket fechado")
            if op in (9, 10):
                continue
            partes += d
            if b1 & 0x80:
                return partes.decode("utf-8", "replace")

    def close(self):
        try:
            self.s.close()
        except Exception:
            pass
PERFIL = os.path.join(os.path.expanduser("~"), "AppData", "Local", "ModelaCanal", "robo_suno_chrome")
PORTA = 9335
NOME_EXTENSAO = "Música Lucrativa PRO"
VERSOES = 2       # a Suno gera um PAR de versões de cada música
FIM_SEM_NOVAS = 30   # segundos sem música nova na extensão = a biblioteca terminou de carregar (era 120; 09/12/2026, usuário: sem espera longa)
# O aviso de direitos do conversor ("Continue download") so e clicado pelo robo se o usuario confirmou no chat
# que leu e concorda (registro em DIRETOR_CENTRAL\DECISOES.md). Enquanto False, o robo para e avisa.
ACEITOU_AVISO_CONVERSOR = True   # usuário leu e concordou com o aviso "Continue download" em 04/12/2026
CHROMES = [os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
           os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
           os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")]


class ErroRobo(Exception):
    pass


def _get(caminho, timeout=3):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORTA}{caminho}", timeout=timeout) as r:
        return json.loads(r.read().decode())


def _vivo():
    try:
        _get("/json/version", 1)
        return True
    except Exception:
        return False


def _sem_traducao():
    """Desliga o tradutor SO no Chrome do robo: ele trocava o nome das musicas ("Força" virava "aparentemente")."""
    arq = os.path.join(PERFIL, "Default", "Preferences")
    try:
        d = {}
        if os.path.exists(arq):
            with open(arq, encoding="utf-8") as f:
                d = json.load(f)
        d.setdefault("translate", {})["enabled"] = False
        os.makedirs(os.path.dirname(arq), exist_ok=True)
        with open(arq, "w", encoding="utf-8") as f:
            json.dump(d, f)
    except (OSError, ValueError):
        pass


def _traduzida(aba):
    """O tradutor embrulha o texto em <font>: se achar, a pagina esta traduzida e os nomes nao sao confiaveis."""
    try:
        return bool(aba.js("""!!document.querySelector('font[style*="vertical-align: inherit"]')"""))
    except Exception:
        return False


class _Uso:
    """14/12/2026: um post caiu porque OUTRO programa (robo aberto fora do app) fechou este mesmo navegador no meio.
    Quem esta usando segura uma marca do Windows, que some sozinha se o programa cair; quem vai fechar olha antes."""
    NOME, VAGAS = "YouTubeModel_navegador_", 12

    def __init__(self):
        self._t, self._m, self._n = threading.Lock(), None, -1

    def _k(self):
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.restype = k.OpenMutexW.restype = ctypes.c_void_p
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        return k, ctypes.get_last_error

    def marcar(self, usando):
        try:
            with self._t:
                if bool(self._m) == bool(usando):
                    return
                k, erro = self._k()
                if not usando:
                    k.CloseHandle(self._m)
                    self._m, self._n = None, -1
                    return
                for n in range(self.VAGAS):
                    m = k.CreateMutexW(None, False, self.NOME + str(n))
                    if m and erro() != 183:  # 183 = essa marca ja e de outro programa
                        self._m, self._n = m, n
                        return
                    if m:
                        k.CloseHandle(m)
        except Exception:
            pass

    def outro_programa(self):
        try:
            k, _ = self._k()
            for n in range(self.VAGAS):
                if n == self._n:
                    continue
                m = k.OpenMutexW(0x00100000, False, self.NOME + str(n))
                if m:
                    k.CloseHandle(m)
                    return True
        except Exception:
            pass
        return False


USO = _Uso()


def caiu(e):
    """O navegador fechou ou nao respondeu no meio do trabalho? (entao vale abrir de novo e repetir)"""
    m = str(e).lower()
    return isinstance(e, (ConnectionError, TimeoutError, urllib.error.URLError)) or "websocket" in m or "não respondeu" in m \
        or "target closed" in m or any(x in m for x in ("10053", "10054", "10061"))


def _fechar_chrome():
    """Fecha o Chrome do ROBO (so ele). Ao reabrir, o tradutor e desligado de novo."""
    if USO.outro_programa():  # outro programa esta no meio de um trabalho nele: quem terminar por ultimo fecha
        return
    try:
        _cmd_browser("Browser.close")
    except Exception:
        pass
    for _ in range(20):
        if not _vivo():
            break
        time.sleep(0.5)
    time.sleep(1.5)


def fechar_navegador():
    """Fim de etapa: fecha as janelas que o app abriu (o login fica guardado). Com erro, elas ficam abertas."""
    if _vivo():
        _fechar_chrome()


def escondido():
    """O navegador do app esta aberto SEM janela? (consulta ao Studio em segundo plano)"""
    try:
        return "headless" in (str(_get("/json/version").get("Browser", "")) + str(_get("/json/version").get("User-Agent", ""))).lower()
    except Exception:
        return False


_ABRINDO = threading.Lock()


def abrir(*a, **kw):
    with _ABRINDO:  # audio e cenas podem pedir o navegador no mesmo instante: abre um so
        return _abrir(*a, **kw)


def _abrir(url="https://suno.com/me", escondido_=False, **kw):
    escondido_ = kw.get("escondido", escondido_)
    if _vivo():
        if escondido_ or not escondido():
            return
        fim, limite = time.time() + 200, time.time() + 2400
        # o Studio esta usando o navegador escondido: espera terminar. Postagem no meio nunca e cortada (14/12/2026)
        while time.time() < fim or (time.time() < limite and _dividido()):
            if not _vivo():
                break
            time.sleep(0.5)
        else:
            _fechar_chrome()
    exe = next((e for e in CHROMES if os.path.exists(e)), None)
    if not exe:
        raise ErroRobo("Não achei o Google Chrome neste computador.")
    os.makedirs(PERFIL, exist_ok=True)
    _sem_traducao()
    for _tentativa in range(3):  # PC pesado, ou o Chrome anterior ainda fechando: abre de novo antes de desistir (14/12/2026)
        subprocess.Popen([exe, f"--remote-debugging-port={PORTA}", "--remote-allow-origins=*", f"--user-data-dir={PERFIL}",
                          "--no-first-run", "--no-default-browser-check",
                          # não "adormecer" a Suno nem a extensão quando a janela fica atrás de outra ou minimizada (04/12/2026)
                          "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
                          "--disable-renderer-backgrounding", "--disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling,Translate",   # tradução trocava o nome das músicas
                          "--autoplay-policy=no-user-gesture-required",
                          *(["--headless=new", "--window-size=1366,900"] if escondido_ else ["--new-window"]), url],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for _ in range(60):
            if _vivo():
                return
            time.sleep(0.5)
    raise ErroRobo("O navegador do robô não respondeu.")


FOCO = threading.RLock()  # Suno e Flow juntos (V164): trechos curtos que exigem a janela do proprio site na frente


def _dividido():
    """O outro site esta trabalhando neste mesmo navegador agora?"""
    import automatico
    return automatico.NAVEGADOR.dividido()


def _reiniciar_chrome():
    """Fecha o Chrome do robo so se mais ninguem estiver usando."""
    import automatico
    if not automatico.NAVEGADOR.acquire(blocking=False):
        return False
    try:
        if _vivo():
            _fechar_chrome()
        return True
    finally:
        automatico.NAVEGADOR.release()


def _janela(url):
    """Aba nova; com outro site trabalhando junto, abre em janela propria para um nao cobrir o outro."""
    if not _dividido():
        return _aba_nova(url)
    tid = _cmd_browser("Target.createTarget", url=url, newWindow=True)["targetId"]
    for _ in range(20):
        a = next((a for a in _alvos() if a.get("id") == tid), None)
        if a:
            return a
        time.sleep(0.5)
    raise ErroRobo("A janela nova do navegador do robô não abriu.")


def _alvos():
    return _get("/json")


def _fechar_alvo(tid):
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PORTA}/json/close/{tid}", timeout=5).read()
    except Exception:
        pass


def _fechar_abas(menos=()):
    """Fecha as abas do Chrome do robô (menos as indicadas). Com outra tarefa no mesmo navegador, fecha só as da Suno."""
    so_da_suno = _dividido()
    for a in _alvos():
        if a.get("type") == "page" and a.get("id") not in menos and (not so_da_suno or any(
                h in (a.get("url") or "") for h in ("suno.com", "nuivi.com.br", "masteraudio.pro", "chrome-extension://"))):
            _fechar_alvo(a.get("id"))


def _aba_nova(url):
    req = urllib.request.Request(f"http://127.0.0.1:{PORTA}/json/new?{url}", method="PUT")
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode())


def _cmd_browser(metodo, **params):
    """Ordem para o navegador inteiro (ex.: abrir aba por tras sem tirar a Suno da frente)."""
    w = _WS(_get("/json/version")["webSocketDebuggerUrl"])
    try:
        w.send(json.dumps({"id": 1, "method": metodo, "params": params}))
        while True:
            m = json.loads(w.recv())
            if m.get("id") == 1:
                return m.get("result", {})
    finally:
        w.close()


def casa_titulo(visto, titulos):
    """Casa pela FRASE do nome, igual (sem acento/maiúscula/pontuação), desconsiderando o número no fim ou na frente
    ("Sol da Vitória 2", "2 Sol da Vitória"). Número romano (I, II) faz parte do nome: "Aurora I" não é "Aurora II"."""
    import difflib, re
    # número que a pessoa põe na frente ou no fim para separar versões ("2 Sol da Vitória", "Sol da Vitória 2",
    # "Sol da Vitória (2)", "v2") não faz parte do nome da música
    visto = re.sub(r"^\s*(v\s*)?\d+\s*[-–._:)]?\s*", "", (visto or "").replace("_", " ") if re.match(r"^\s*\d", visto or "") else (visto or ""), flags=re.I)
    visto = re.sub(r"\s*[-–_(]?\s*(v\s*)?\d+\s*\)?\s*$", "", visto, flags=re.I).strip()
    v = _slug(visto)
    if not v:
        return False
    rom = ("I", "II", "III", "IV", "V", "VI")
    fv = (visto.strip().split() or [""])[-1].upper()
    for t in titulos:
        s = _slug(t)
        if not s:
            continue
        if v == s:
            return True
        ft = (t.strip().split() or [""])[-1].upper()
        if (fv in rom or ft in rom) and fv != ft:
            continue
        # sem "parecido": só a mesma frase (pedido do usuário 04/12/2026). Nome diferente na Suno vai em titulo_suno.
    return False


class Aba:
    def __init__(self, info):
        self.info = info
        self.ws = _WS(info["webSocketDebuggerUrl"])
        self.n = 0
        self.cmd("Runtime.enable")
        try:   # a página age como se estivesse sempre na frente, mesmo com a pessoa em outra janela
            self.cmd("Emulation.setFocusEmulationEnabled", enabled=True)
            self.cmd("Page.setWebLifecycleState", state="active")
        except Exception:
            pass

    def fechar(self):
        try:
            self.ws.close()
        except Exception:
            pass

    def cmd(self, metodo, **params):
        self.n += 1
        mid = self.n
        self.ws.send(json.dumps({"id": mid, "method": metodo, "params": params}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get("id") == mid:
                if "error" in m:
                    raise ErroRobo(f"{metodo}: {m['error'].get('message')}")
                return m.get("result", {})

    def js(self, expr):
        r = self.cmd("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if r.get("exceptionDetails"):
            raise ErroRobo("script: " + str(r["exceptionDetails"].get("exception", {}).get("description", ""))[:200])
        return (r.get("result") or {}).get("value")

    def esperar(self, expr, espera=30, passo=0.5):
        fim = time.time() + espera
        while time.time() < fim:
            try:
                v = self.js(expr)
            except ErroRobo:
                v = None
            if v:
                return v
            time.sleep(passo)
        return None


def _slug(s):
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode().lower()
    return "".join(c for c in s if c.isalnum())


def id_extensao():
    """Acha a Musica Lucrativa PRO instalada no Chrome do robo (pelo nome que o Chrome guarda nas preferencias)."""
    for arq in ("Secure Preferences", "Preferences"):
        try:
            with open(os.path.join(PERFIL, "Default", arq), encoding="utf-8") as fh:
                ajustes = (json.load(fh).get("extensions") or {}).get("settings") or {}
            for eid, v in ajustes.items():
                nome = ((v.get("manifest") or {}).get("name") or "")
                caminho = v.get("path") or ""
                if nome == NOME_EXTENSAO:
                    return eid
                if caminho and os.path.isfile(os.path.join(caminho, "manifest.json")):
                    with open(os.path.join(caminho, "manifest.json"), encoding="utf-8") as fm:
                        if (json.load(fm).get("name") or "") == NOME_EXTENSAO:
                            return eid
        except Exception:
            pass
    return None




def _wavs_baixados():
    pasta = os.path.join(os.path.expanduser("~"), "Downloads")
    try:
        return {n: os.path.getmtime(os.path.join(pasta, n)) for n in os.listdir(pasta) if n.lower().endswith(".wav")}
    except Exception:
        return {}


def baixar(titulos, pasta, avisar=lambda pct, msg: None, espera_total=3600, de_novo=False):
    """titulos: as musicas do TEMA (uma por faixa). Cada item pode ser um nome ou uma lista de nomes da mesma musica
    (o titulo do app e o que ficou na Suno). pasta: nao usado aqui (a extensao salva em Downloads)."""
    _reiniciar_chrome()   # reabre o Chrome do robô para valer o "não adormecer" (janela antiga pode ter sido aberta sem isso)
    abrir()
    avisar(5, "Abrindo a Suno no navegador do robô…")
    # ordem fixa (pedido do usuário 04/12/2026): 1º a Suno numa aba nova e limpa, 2º a extensão, 3º baixa, 4º fecha as abas
    suno = _janela("https://suno.com/me")
    _fechar_abas(menos=(suno.get("id"),))   # abas que sobraram de antes (Suno, painel, conversor) atrapalham
    s = Aba(suno)
    try:
        time.sleep(1)
        # olha só o CAMINHO da página: depois do login a Suno deixa "?referrer=/sign-in" no endereço, e isso não é tela de login
        s.esperar("document.readyState=='complete'", 40)
        time.sleep(3)
        _login(s, "https://suno.com/me", avisar)
        if not s.esperar("document.readyState=='complete' && !/sign-?in|login/i.test(location.pathname)", 40):
            raise ErroRobo("Entre na sua conta da Suno na janela do robô (só uma vez) e clique de novo.")
        # espera a Biblioteca mostrar as músicas antes de "clicar no ícone" da extensão (pedido do usuário 04/12/2026)
        avisar(10, "Esperando a Biblioteca da Suno mostrar as músicas…")
        if not s.esperar("document.querySelectorAll('a[href*=\"/song/\"]').length>0", 60, 1):
            raise ErroRobo("A Biblioteca da Suno não mostrou as músicas. Confira a janela do robô e clique de novo.")
        time.sleep(0.3)
    except Exception:
        s.fechar()
        raise
    # a ligação com a aba da Suno fica aberta até o fim: é ela que mantém a página "na frente" (sem adormecer)
    try:
        if not (_traduzida(s) and not de_novo):
            return _baixar_pela_extensao(titulos, avisar, espera_total, s)
    except ErroRobo as e:
        if not de_novo and _traduzida(s):   # falhou com a pagina traduzida: reabre e tenta uma vez
            return _repetir_sem_traducao(titulos, pasta, avisar, espera_total)
        if "instalar a extensão" not in str(e):   # a aba de extensões fica aberta para o usuário instalar
            _fechar_abas()
        raise
    except Exception:
        _fechar_abas()
        raise
    finally:
        s.fechar()
    return _repetir_sem_traducao(titulos, pasta, avisar, espera_total)


def _repetir_sem_traducao(titulos, pasta, avisar, espera_total):
    avisar(5, "A página veio traduzida: reabrindo o navegador do robô sem tradução…")
    return baixar(titulos, pasta, avisar, espera_total, de_novo=True)


_JS_BAIXANDO = "!document.getElementById('stop-recording').hidden"
_JS_PRONTAS = "(!document.getElementById('ready-section').hidden && !!document.querySelector('#ready-list li'))"


def _baixar_pela_extensao(titulos, avisar, espera_total, s=None):
    ext = id_extensao()
    if not ext:
        try:
            Aba(_aba_nova("chrome://extensions/")).fechar()
        except Exception:
            pass
        raise ErroRobo("Falta instalar a extensão Música Lucrativa PRO UMA vez no Chrome do robô: na aba que abriu "
                       "(chrome://extensions), ligue o Modo do desenvolvedor, clique em Carregar sem compactação, escolha a "
                       "pasta da extensão e entre com a sua licença. Depois clique de novo em Baixar da Suno.")
    # IGUAL AO CLIQUE NO ICONE (correcao do usuario 04/12/2026): a pagina de licenca da extensao abre POR TRAS,
    # a Suno continua sendo a aba ativa, e a propria extensao confere a licenca e abre o painel DENTRO da Suno.
    # (abrir o popup.html numa aba separada deixava a lista vazia: "Nenhuma música detectada")
    avisar(15, "Abrindo a extensão Música Lucrativa PRO dentro da Suno…")
    painel = None
    with FOCO:  # a extensao abre o painel na aba que esta na frente: tem de ser a Suno
        for _ in range(3):
            if s and _dividido():
                s.cmd("Page.bringToFront")
            _cmd_browser("Target.createTarget", url=f"chrome-extension://{ext}/license.html", background=True)
            fim = time.time() + 25
            while time.time() < fim and not painel:
                painel = next((a for a in _alvos() if "popup.html" in (a.get("url") or "") and "view=modal" in (a.get("url") or "")), None)
                if not painel:
                    time.sleep(1)
            if painel:
                break
    for a in _alvos():   # a pagina de licenca fecha sozinha; se ficou aberta, a extensao pediu algo
        if (a.get("url") or "").endswith("/license.html") and a.get("type") == "page":
            if not painel:
                raise ErroRobo("A extensão pediu para confirmar a licença na janela do robô. Confirme e clique de novo.")
            _fechar_alvo(a["id"])
    if not painel:
        raise ErroRobo("O painel da Música Lucrativa PRO não abriu dentro da Suno.")
    p = Aba(painel)
    try:
        if not p.esperar("!!document.getElementById('record-current')", 20):
            raise ErroRobo("O painel da extensão não abriu.")
        avisar(25, "A extensão está lendo a sua biblioteca…")
        grupos = [[x] if isinstance(x, str) else [y for y in x if y] for x in titulos]
        grupos = [g for g in grupos if g]
        titulos = [n for g in grupos for n in g]          # todos os nomes, para casar
        n_tema = len(grupos)                               # quantas músicas o TEMA tem (ex.: 12)
        acha = lambda vist: [g for g in grupos if any(casa_titulo(v, g) for v in vist)]
        alvo = [_slug(t) for t in titulos if _slug(t)]
        sl = "s=>(s||'').normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').toLowerCase().replace(/[^a-z0-9]/g,'')"
        # carrega a biblioteca até aparecerem TODAS as faixas do tema (com as 2 versões de cada):
        # pede "carregar mais" à própria extensão até achar todos os títulos + 2 cargas de folga, ou até o fim da biblioteca
        conta = """(()=>{const sl=%s, alvo=%s; const vist=[...document.querySelectorAll('#playlist li.track .track-title')].map(e=>sl(e.textContent));
          return {achados: alvo.filter(a=>vist.includes(a)).length, total: vist.length}})()""" % (sl, json.dumps(sorted(set(alvo))))
        # a extensão diz "fim" quando a Suno demora mais de 4,5 s a responder, e para de carregar: apaga esse aviso e pede de novo
        mais = """(async()=>{ try{ if(typeof lastStatus!=='undefined' && lastStatus) lastStatus.reachedEnd=false;
            if(typeof maybeLoadMoreTracks==='function') await maybeLoadMoreTracks(true);
            else { const l=document.getElementById('playlist'); if(l) l.scrollTop=l.scrollHeight; } }catch(e){} return 1 })()"""
        # primeiro espera a extensão mostrar as primeiras músicas (antes disso ela diz que "acabou" a lista)
        p.esperar("document.querySelectorAll('#playlist li.track').length>0", 60, 1)
        prazo = time.time() + 1800
        folga, cresceu, tam_antes = 0, time.time(), -1
        while time.time() < prazo:
            vist = p.js("[...document.querySelectorAll('#playlist li.track .track-title')].map(e=>e.textContent)") or []
            achados = len(acha(vist))
            # POR PAR (pedido do usuário 04/12/2026): a Suno gera 2 versões de cada música, com o mesmo texto no nome
            # (às vezes com um número no fim). Só para quando cada música do tema tiver as SUAS 2 versões na lista.
            pares = sum(1 for g in grupos if sum(1 for v in vist if casa_titulo(v, g)) >= VERSOES)
            tam = len(vist)
            avisar(25, f"Procurando as {n_tema} músicas do tema na extensão: {achados} de {n_tema} achadas, "
                       f"{pares} de {n_tema} com as {VERSOES} versões ({tam} músicas listadas)…")
            if pares >= n_tema:   # 09/12/2026 (usuário): achou a última música do tema com as 2 versões = seleciona e baixa NA HORA
                break
            if tam != tam_antes:
                tam_antes, cresceu = tam, time.time()
            # só considera que TERMINOU de carregar depois de 2 minutos seguidos sem aparecer música nova
            if tam and time.time() - cresceu >= FIM_SEM_NOVAS:
                break
            p.js(mais)
            time.sleep(0.8)
        if not p.js("document.querySelectorAll('#playlist li.track').length"):
            raise ErroRobo("A extensão não listou nenhuma música. Confira se a licença está ativa no Chrome do robô.")
        # 14/12/2026: um download que ja estava correndo trava a lista (tudo desmarcado). Para ele e comeca direito.
        if p.js(_JS_BAIXANDO):
            avisar(30, "Havia um download pela metade na extensão. Parando para começar de novo…")
            p.js("document.getElementById('stop-recording').click(); 1")
            if not p.esperar("!(" + _JS_BAIXANDO + ")", 40, 1):
                raise ErroRobo("A extensão ainda está presa num download anterior.")
            time.sleep(2)
        vist = p.js("[...document.querySelectorAll('#playlist li.track .track-title')].map(e=>e.textContent)") or []
        quer = [v for v in vist if casa_titulo(v, titulos)]
        marcadas = p.js("""(()=>{const quer=%s; let n=[];
          document.querySelectorAll('#playlist li.track').forEach(li=>{const t=li.querySelector('.track-title'), cb=li.querySelector('input.track-select');
            if(!t||!cb) return; const q=quer.includes(t.textContent) && !cb.disabled && n.length<quer.length;
            if(cb.checked!==q) cb.click(); if(q) n.push(t.textContent)}); return n})()""" % json.dumps(quer))
        if not marcadas:
            raise ErroRobo("Nenhuma música da lista tem o nome das faixas deste tema (ou já estão prontas).")
        achadas = acha(marcadas)
        faltam = [g[0] for g in grupos if g not in achadas]
        # CONFERÊNCIA ANTES DE BAIXAR (pedido do usuário 04/12/2026): conta as músicas do tema e as versões;
        # se faltar alguma música, NÃO baixa nada e diz quais faltam
        por = {g[0]: sum(1 for m in marcadas if casa_titulo(m, g)) for g in grupos}
        conf = f"Conferência: o tema tem {n_tema} músicas; achei {len(achadas)} na Suno, {len(marcadas)} versões"
        if faltam:
            for cb in range(1):
                p.js("document.querySelectorAll('#playlist input.track-select:checked').forEach(c=>c.click()); 1")
            raise ErroRobo(conf + ". Não baixei nada, porque faltam: " + ", ".join(faltam) +
                           ". Confira se essas músicas já foram geradas na Suno (ou o nome delas lá) e clique de novo.")
        poucas = [k for k, v in por.items() if v < 2]
        if poucas:
            conf += " (só 1 versão de: " + ", ".join(poucas) + ")"
        avisar(33, conf + ". Tudo conferido.")
        avisar(35, f"Tema: {n_tema} músicas. Achei {len(achadas)} de {n_tema} ({len(marcadas)} versões marcadas). Baixando…")
        antes = _wavs_baixados()
        p.js("document.getElementById('record-current').click(); 1")
        # PC pesado: a extensao demora a mostrar que comecou. Sem esta espera o app achava que tinha acabado (14/12/2026)
        p.esperar(_JS_BAIXANDO + " || " + _JS_PRONTAS, 60, 0.5)
        erro = p.js("(()=>{const e=document.querySelector('.error, #error, [role=alert]'); return e && !e.hidden ? e.textContent.trim() : ''})()")
        fim = time.time() + espera_total
        visto_consent, parado = False, 0
        while time.time() < fim:
            ativo = p.js(_JS_BAIXANDO)
            # aviso de direitos do conversor: quem clica é a pessoa
            consent = any("masteraudio.pro" in (a.get("url") or "") for a in _alvos() if a.get("type") == "page")
            det = (p.js("document.getElementById('record-detail').textContent") or "").strip()
            msg = "Baixando… " + det[:90]
            if consent and _clicar_continue():
                visto_consent = True
                msg = "Aviso do conversor aceito (autorizado pelo usuário). Baixando…"
            elif consent and re_continue(det):
                msg = "Clique em “Continue download” na aba do conversor (no Chrome do robô) para seguir."
            pct = p.js("parseInt(document.getElementById('progress-percent').textContent)||0") or 0
            avisar(40 + int(pct) // 2, msg)
            if not ativo:
                if p.js("!document.getElementById('ready-section').hidden && !!document.querySelector('#ready-list li')"):
                    p.js("document.getElementById('save-all').click(); 1")   # salva os que ficaram prontos
                    time.sleep(3)
                    continue
                parado += 1
                if parado >= 4:  # parado de verdade, nao so entre uma musica e outra
                    break
            else:
                parado = 0
            time.sleep(1)
        time.sleep(2)
        novos = [n for n, t in _wavs_baixados().items() if n not in antes or t > antes[n]]
        resumo = (p.js("document.getElementById('record-detail').textContent") or "").strip() or erro
        p.fechar()
        _fechar_abas()   # terminou: fecha Suno, painel e conversor
        avisar(90, "Músicas baixadas; abas do robô fechadas.")
        return {"marcadas": marcadas, "baixados": novos,
                "resumo": resumo}
    finally:
        p.fechar()


def _clicar_continue():
    """Clica em "Continue download" na aba do conversor, SO se o usuario autorizou (ACEITOU_AVISO_CONVERSOR)."""
    if not ACEITOU_AVISO_CONVERSOR:
        return False
    for a in _alvos():
        if a.get("type") != "page" or "masteraudio.pro" not in (a.get("url") or ""):
            continue
        try:
            c = Aba(a)
            try:
                return bool(c.js(r"""(()=>{const b=[...document.querySelectorAll('button,a')].find(x=>/^\s*continue\s+download\s*$/i.test(x.textContent||''));
                  if(b){ b.click(); return true } return false})()"""))
            finally:
                c.fechar()
        except Exception:
            pass
    return False


def re_continue(texto):
    return "continue download" in (texto or "").lower()


# ---------- GERAR NA SUNO (08/12/2026, pedido do usuario): preenche o modo Avancado e clica em Criar ----------
# A pagina pode estar em ingles ou traduzida para portugues pelo Chrome: os dois nomes sao aceitos.
_AJUDA_JS = r"""const w=ms=>new Promise(r=>setTimeout(r,ms)), vis=e=>!!e&&e.getClientRects().length>0,
 txt=e=>(e.innerText||'').trim(), aria=e=>e.getAttribute('aria-label')||'',
 botao=re=>[...document.querySelectorAll('button')].find(b=>vis(b)&&(re.test(txt(b))||re.test(aria(b)))),
 letra=()=>[...document.querySelectorAll('[contenteditable=true],textarea')].find(e=>vis(e)&&/lyrics editor|editor de letras|^lyrics$/i.test(aria(e))),
 estilo=()=>[...document.querySelectorAll('textarea')].find(e=>vis(e)&&(/^(styles|estilos)$/i.test(aria(e))||e.maxLength==1000)),
 titulo=()=>[...document.querySelectorAll('input')].find(e=>vis(e)&&/song title|título da música/i.test(e.placeholder||'')),
 por=(e,v)=>{Object.getOwnPropertyDescriptor(e.tagName=='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype,'value').set.call(e,v);
   e.dispatchEvent(new Event('input',{bubbles:true}));};"""


def _js(corpo):
    return "(async()=>{%s %s})()" % (_AJUDA_JS, corpo)


def _preencher(s, faixa, voz):
    """Preenche o formulario com UMA faixa e confere o que ficou escrito. Nao clica em Criar."""
    ok = s.js(_js(r"""const a=botao(/^(advanced|avançado)$/i); if(a){a.click(); await w(1200)}
      for(let i=0;i<90&&(!letra()||!estilo());i++) await w(500);   // o campo da Letra demora a aparecer
      if(!letra()||!estilo()) return false;
      if(!botao(/^(female|fêmea|feminino)$/i)){ const m=[...document.querySelectorAll('div,span,button')].filter(e=>vis(e)&&/^(more options|mais opções)$/i.test(txt(e))).pop();
        if(m){m.click(); await w(800)} }
      const l=letra(); l.scrollIntoView({block:'center'}); l.focus();
      if(l.tagName=='TEXTAREA') l.select(); else document.execCommand('selectAll');
      return true"""))
    if not ok:
        raise ErroRobo("Não achei os campos de Letra e Estilo no modo Avançado da Suno.")
    s.cmd("Input.insertText", text=faixa["letra"])
    time.sleep(1)
    r = s.js(_js(r"""const dados=%s;
      por(estilo(), dados.estilo); await w(300);
      const t=titulo(); if(!t) return {erro:'o campo do título'};
      por(t, dados.titulo); await w(300);
      const h=botao(/^(male|macho|masculino)$/i), m=botao(/^(female|fêmea|feminino)$/i);
      const ligado=b=>b&&(b.getAttribute('aria-pressed')=='true'||b.getAttribute('data-selected')=='true');
      const quer=dados.voz=='masculina'?h:dados.voz=='feminina'?m:null;
      if(quer){ if(!ligado(quer)){quer.click(); await w(400)} } else for(const b of [h,m]) if(ligado(b)){b.click(); await w(400)}
      const l=letra(); return {letra:(l.value!==undefined?l.value:l.innerText)||'', estilo:estilo().value, titulo:t.value}""" % json.dumps(
        {"estilo": faixa["estilo"][:1000], "titulo": faixa["titulo"], "voz": voz})))
    if not r or r.get("erro"):
        raise ErroRobo("Não achei " + (r or {}).get("erro", "um campo") + " na Suno.")
    if _slug(r["letra"]) != _slug(faixa["letra"]) or _slug(r["titulo"]) != _slug(faixa["titulo"]) or not r["estilo"]:
        raise ErroRobo(f"A Suno não aceitou o texto de “{faixa['titulo']}” como está no app. Não cliquei em Criar.")


def _quantas(s, titulo):
    """Quantas musicas com este nome aparecem na lista da pagina de criacao."""
    vist = s.js("[...document.querySelectorAll('a[href*=\"/song/\"]')].map(e=>(e.textContent||'').trim())") or []
    return sum(1 for v in vist if _slug(v) == _slug(titulo))


def _tem_verificacao(s):
    return bool(s.js(r"""[...document.querySelectorAll('iframe')].some(f=>/hcaptcha|recaptcha|turnstile|challenges\./i.test(f.src||'')
      && f.getClientRects().length>0 && f.getBoundingClientRect().height>60 && getComputedStyle(f).visibility!='hidden')"""))


def _login(s, url, avisar):
    """Suno deslogada: pede o login na hora, espera e volta para a tela que estava abrindo."""
    import login_site
    login_site.garantir(s, "suno", login_site.JS_SUNO, url, avisar)


def abrir_criacao(avisar, de_novo=False):
    abrir()
    nova = _janela("https://suno.com/create")
    _fechar_abas(menos=(nova.get("id"),))
    s = Aba(nova)
    avisar(5, "Abrindo a tela de criação da Suno…")
    s.esperar("document.readyState=='complete'", 40)
    time.sleep(3)
    try:
        _login(s, "https://suno.com/create", avisar)
    except Exception:
        s.fechar()
        raise
    if not s.esperar(_js("return !!botao(/^(advanced|avançado)$/i) && !/sign-?in|login/i.test(location.pathname)"), 60, 1):
        s.fechar()
        raise ErroRobo("A tela de criação da Suno não abriu. Entre na sua conta na janela do robô e clique de novo.")
    time.sleep(4)   # deixa a página terminar de carregar antes de preencher
    if not de_novo and _traduzida(s):
        avisar(5, "A página veio traduzida: reabrindo o navegador do robô sem tradução…")
        s.fechar()
        _reiniciar_chrome()
        return abrir_criacao(avisar, de_novo=True)
    return s


def gerar(faixas, voz, avisar=lambda pct, msg: None, feita=lambda f: None, sem_repetir=False):
    """faixas: [{titulo, letra, estilo}]. Um clique em Criar por faixa (a Suno faz 2 versões). feita(f) é chamada
    só depois de a música aparecer na lista, para o app saber o que baixar depois."""
    s = abrir_criacao(avisar)
    n, ok = len(faixas), 0
    try:
        for i, f in enumerate(faixas):
            pct = 8 + int(88 * i / n)
            avisar(pct, f"Preenchendo {i + 1} de {n}: {f['titulo']}…")
            if sem_repetir and _quantas(s, f["titulo"]):  # criada numa vez anterior que parou antes de anotar
                feita(f)
                ok += 1
                continue
            _preencher(s, f, voz)
            antes = _quantas(s, f["titulo"])
            if not s.js(_js("const b=botao(/^(create song|criar música)$/i); if(!b||b.disabled) return false; b.click(); return true")):
                raise ErroRobo("O botão Criar da Suno está apagado. Confira a janela do robô (créditos ou campo faltando).")
            avisar(pct, f"Criando {i + 1} de {n}: {f['titulo']}…")
            fim = time.time() + 120
            while _quantas(s, f["titulo"]) <= antes:
                if _tem_verificacao(s):   # verificação de "não sou robô": quem resolve é a pessoa
                    avisar(pct, "Esperando você resolver a verificação que a Suno pediu, na janela do robô…")
                    fim = time.time() + 600
                if time.time() > fim:
                    raise ErroRobo(f"Cliquei em Criar, mas “{f['titulo']}” não apareceu na lista da Suno. Olhe a janela do robô "
                                   "antes de repetir, para não gastar crédito duas vezes.")
                time.sleep(2)
            feita(f)
            ok += 1
            time.sleep(6)
    except Exception as e:
        raise ErroRobo(f"{ok} de {n} músicas foram criadas e anotadas. {e}")
    finally:
        s.fechar()
    return ok
