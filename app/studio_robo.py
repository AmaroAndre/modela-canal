r"""ROBO DE POSTAGEM, parte 2 (10/12/2026, DIRETOR_CENTRAL\PLANO_ROBO_POSTAGEM.md): passos que so o navegador faz.

Mesmo navegador e mesmo login do app (V120). Cada passo confere o resultado; falhou 2 vezes vira PENDENTE com foto da
tela e os outros continuam. Nada e feito duas vezes (postagem.json). Antes de tudo troca para o canal pela foto (V50).
O robo NUNCA clica em "Postar" na Comunidade: so programa. O video nunca fica publico para ser ajustado.
"""
import base64
import json
import os
import re
import time
from datetime import datetime, timedelta

import canais
import login_site
import studio_dicas as S

STUDIO = "https://studio.youtube.com/"

# procura dentro dos "shadow roots"; casa o seletor e (se houver) o texto/aria-label
_JS = r"""((sel,txt,acao)=>{function w(r){for(const e of r.querySelectorAll(sel)){
 const t=((e.getAttribute('aria-label')||'')+' '+(e.innerText||'')).toLowerCase();
 if(txt&&!t.includes(txt.toLowerCase()))continue;
 if(acao=='el')return e; e.scrollIntoView({block:'center'});const b=e.getBoundingClientRect();
 if(b.width>0&&b.height>0)return {x:b.x+b.width/2,y:b.y+b.height/2,t:t}}
 for(const e of r.querySelectorAll('*'))if(e.shadowRoot){const x=w(e.shadowRoot);if(x)return x}return null}return w(document)})(%s,%s,%s)"""
_JS_TEXTO = r"""(()=>{let o='';(function w(r){for(const e of r.children||[]){if(['SCRIPT','STYLE'].includes(e.tagName))continue;
 for(const n of e.childNodes)if(n.nodeType==3)o+=' '+n.textContent;if(e.shadowRoot)w(e.shadowRoot);w(e)}})(document.documentElement);
 return o.replace(/\s+/g,' ')})()"""


class ErroPasso(Exception):
    pass


class Tela:
    """O que os passos usam da aba (nos testes entra uma tela falsa)."""
    def __init__(self, aba):
        self.aba = aba

    def ir(self, url):
        _lendo(lambda: self.aba.js("window.onbeforeunload=null"))  # a pagina pode estar trocando agora (14/12/2026)
        self.aba.cmd("Page.navigate", url=url)
        time.sleep(8)
        if _lendo(lambda: self.aba.js("(()=>{const e=[...document.querySelectorAll('a,button')].find(e=>/pular para o youtube/i.test(e.innerText));"
                                      "if(e){e.click();return true}return false})()")):
            time.sleep(12)
        for _ in range(40):  # PC pesado: a pagina passou de 20 s para abrir e o passo desistia antes (14/12/2026)
            if _lendo(lambda: self.aba.js("document.readyState=='complete'&&(document.body.innerText||'').trim().length>40")):
                break
            time.sleep(2)

    def achar(self, sel, txt="", espera=40):
        fim = time.time() + espera
        while True:
            p = _lendo(lambda: self.aba.js(_JS % (json.dumps(sel), json.dumps(txt), "''")))
            if p or time.time() >= fim:
                return p
            time.sleep(1)

    def clicar(self, sel, txt="", espera=40, depois=2.5):
        p = self.achar(sel, txt, espera)
        if not p:
            raise ErroPasso(f"não achei o botão \"{txt or sel}\"")
        S._clique(self.aba, p)
        time.sleep(depois)

    def digitar(self, texto):
        self.aba.cmd("Input.insertText", text=texto)
        time.sleep(1.5)

    def texto(self):
        return _lendo(lambda: self.aba.js(_JS_TEXTO)) or ""

    def arquivo(self, caminho, sel="input[type=file]"):
        r = self.aba.cmd("Runtime.evaluate", expression=_JS % (json.dumps(sel), '""', '"el"'))
        oid = (r.get("result") or {}).get("objectId")
        if not oid:
            raise ErroPasso("não achei o campo de arquivo")
        self.aba.cmd("DOM.setFileInputFiles", files=[os.path.abspath(caminho)], objectId=oid)
        time.sleep(8)

    def js(self, codigo):
        return self.aba.js(codigo)

    def ponto(self, p):
        S._clique(self.aba, p)
        time.sleep(2.5)

    def enter(self):
        for tipo in ("keyDown", "keyUp"):
            self.aba.cmd("Input.dispatchKeyEvent", type=tipo, key="Enter", code="Enter", windowsVirtualKeyCode=13)
        time.sleep(2)

    def foto(self, destino):
        with open(destino, "wb") as fh:
            fh.write(base64.b64decode(self.aba.cmd("Page.captureScreenshot")["data"]))


def _lendo(ler):
    """So para LEITURA: a pagina trocou bem na hora de olhar = ainda nao achei; olha de novo (14/12/2026)."""
    try:
        return ler()
    except S.R.ErroRobo as e:
        if any(x in str(e).lower() for x in ("navigated", "context", "promise was collected")):
            return None
        raise


def _contem(texto, trecho):
    return S._norm(trecho) in S._norm(texto)


def _salvar(t, sel):
    t.clicar(sel, "salvar", depois=8)


# ---------------- passos ----------------
# clica no botao/item VISIVEL cujo texto e exatamente o pedido (ex.: "Fixar", e nao "Fixar no topo")
_JS_EXATO_TXT = r"""((sel,alvo)=>{const n=s=>(s||'').toLowerCase().replace(/\s+/g,' ').trim();function w(r){for(const e of r.querySelectorAll(sel)){
 if(n(e.innerText)!=n(alvo))continue;const b=e.getBoundingClientRect();if(b.width>0&&b.height>0){return {x:b.x+b.width/2,y:b.y+b.height/2}}}
 for(const e of r.querySelectorAll('*'))if(e.shadowRoot){const y=w(e.shadowRoot);if(y)return y}return null}return w(document)})(%s,%s)"""
# linhas da tela final: [{t: "Video: Envio mais recente", x, y}]
_JS_LINHAS = r"""(()=>{const o=[];function w(r){for(const e of r.querySelectorAll('ytve-endscreen-row #element')){const b=e.getBoundingClientRect();
 if(b.width>0)o.push({t:(e.innerText||'').trim(),x:b.x+40,y:b.y+b.height/2})}for(const e of r.querySelectorAll('*'))if(e.shadowRoot)w(e.shadowRoot)}w(document);return o})()"""


def _exato(t, sel, alvo, espera=15):
    fim = time.time() + espera
    while True:
        p = _lendo(lambda: t.js(_JS_EXATO_TXT % (json.dumps(sel), json.dumps(alvo))))
        if p or time.time() >= fim:
            return p
        time.sleep(1)


def _clicar_exato(t, sel, alvo, espera=15, depois=2.5):
    p = _exato(t, sel, alvo, espera)
    if not p:
        raise ErroPasso(f"não achei \"{alvo}\" na tela")
    t.ponto(p)
    time.sleep(max(0, depois - 2.5))


def _fixado(t):
    return _contem(t.texto(), "Fixado por")


def comentario(t, x):
    """Publica E FIXA pela aba Comentarios do video no Studio, ainda nao listado (usuario, 10/12/2026)."""
    msg = x["comentario"].strip()
    if not msg:
        raise ErroPasso("o SEO não tem texto de comentário")
    pagina = STUDIO + f"video/{x['longo']}/comments"
    menu = "ytcp-menu-service-item-renderer,tp-yt-paper-item,[role=menuitem]"

    def ja_esta():
        t.ir(pagina)
        time.sleep(4)
        if t.achar("ytcp-icon-button#delete-icon", "", 8):  # tira o filtro "Sem resposta", que esconde o nosso
            t.clicar("ytcp-icon-button#delete-icon", depois=8)
        fim = time.time() + 25
        while time.time() < fim and not _contem(t.texto(), msg):
            time.sleep(2)
        return _contem(t.texto(), msg)

    if not ja_esta():
        t.clicar("textarea")
        t.digitar(msg)
        t.clicar("ytcp-button", "comentar", depois=8)
        if not ja_esta():
            raise ErroPasso("o comentário não apareceu depois de publicar")
    if _fixado(t):
        return
    t.clicar("ytcp-icon-button", "menu de ações", espera=30)
    if _exato(t, menu, "Desafixar", 3):
        t.enter()
        return
    _clicar_exato(t, menu, "Fixar no topo", 8, depois=4)
    # caixa "Fixar este comentario no topo?": o botao de confirmar tambem se chama "Fixar no topo" (11/12/2026)
    t.clicar("ytcp-button#confirm-button", "fixar", depois=4)
    # conferido em 11/12/2026: o menu do Studio continua mostrando "Fixar no topo" mesmo FIXADO; a prova e a caixa fechar
    for _ in range(10):
        if not t.achar("ytcp-button#confirm-button", "fixar", 1):
            return
        time.sleep(1)
    raise ErroPasso("cliquei em confirmar, mas a caixa \"Fixar este comentário no topo?\" não fechou")


def relacionado(t, x):
    pagina = STUDIO + f"video/{x['short']}/edit"
    inicio = x["titulo"][:30]

    def ligado():
        t.ir(pagina)
        p = t.achar("#linked-video-editor-link", "", 30)
        return bool(p) and _contem(p["t"], inicio)

    if ligado():
        return
    t.clicar("#linked-video-editor-link", depois=5)
    t.clicar("input#search-yours")
    t.digitar(x["titulo"][:60])
    time.sleep(6)
    t.clicar("ytcp-entity-card,ytcp-video-row,.video-card", inicio[:20], depois=3)
    _salvar(t, "ytcp-button#save")
    if not ligado():
        raise ErroPasso("o vídeo relacionado não ficou salvo")


def _foto(t, destino):
    try:
        t.foto(destino)
    except Exception:
        pass  # a foto e so para conferencia: nao derruba o passo


def capas(t, x):
    """Reenvia a capa do Short (no T02 a da API nao apareceu) e fotografa as duas telas para conferencia."""
    if x.get("short"):
        t.ir(STUDIO + f"video/{x['short']}/edit")
        t.arquivo(x["capa_short"])
        _salvar(t, "ytcp-button#save")
    for nome, vid in (("longo", x["longo"]), ("short", x.get("short"))):
        if not vid:
            continue
        t.ir(STUDIO + f"video/{vid}/edit")
        if not t.achar("button#preview-button", "miniatura enviada", 20):
            raise ErroPasso(f"o Studio não mostra a miniatura enviada no {nome}")
        _foto(t, os.path.join(x["fotos"], f"capa_{nome}.png"))


def _tela_final_certa(linhas, playlist):
    tx = sorted(l["t"] for l in linhas)
    if len(tx) != 3:
        return False
    v = [l for l in tx if _contem(l, "Vídeo: Envio mais recente")]
    p = [l for l in tx if l.lower().startswith("playlist:") and (not playlist or _contem(l, playlist[:25]))]
    i = [l for l in tx if l.lower().startswith("inscrever-se:")]
    return len(v) == len(p) == len(i) == 1


def tela_final(t, x):
    """CHECKLIST_POSTAGEM: 1 video (envio mais recente) + playlist do tema + inscricao. O YouTube ja poe uma tela final
    automatica nos videos novos (2 videos): o robo apaga tudo e monta a certa (11/12/2026)."""
    pl = x.get("playlist_nome") or ""
    if not pl:
        raise ErroPasso("escolha a playlist do longo na postagem: a tela final usa a playlist do tema")

    def abrir():
        t.ir(STUDIO + f"video/{x['longo']}/edit")
        t.clicar("#endscreen-editor-link", depois=10)
        return t.js(_JS_LINHAS) or []

    linhas = abrir()
    if _tela_final_certa(linhas, pl):
        return
    for _ in range(8):  # apaga o que o YouTube (ou outra importacao) pos
        linhas = t.js(_JS_LINHAS) or []
        if not linhas:
            break
        t.ponto(linhas[0])
        t.clicar("ytcp-icon-button#delete", depois=2)
    if t.js(_JS_LINHAS):
        raise ErroPasso("não consegui apagar a tela final automática do YouTube")
    item = "tp-yt-paper-item"
    t.clicar("ytcp-button#add-element-menu-button", depois=2)
    _clicar_exato(t, item, "Vídeo", depois=4)
    t.clicar("tp-yt-paper-radio-button#most-recent-upload", depois=3)
    t.clicar("ytcp-button#add-element-menu-button", depois=2)
    _clicar_exato(t, item, "Inscrever-se", depois=4)
    t.clicar("ytcp-button#add-element-menu-button", depois=2)
    _clicar_exato(t, item, "Playlist", depois=5)
    if not t.js(_JS_LINHAS) or not any(l["t"].lower().startswith("playlist") for l in t.js(_JS_LINHAS)):
        # a escolha da playlist abre uma lista: clica na do tema
        t.clicar("ytve-options-panel-entity-item,ytcp-entity-card,tp-yt-paper-item,#label-container,li,[role=option]", pl[:25], depois=5)
    linhas = t.js(_JS_LINHAS) or []
    if not any(l["t"].lower().startswith("playlist") for l in linhas):
        t.clicar("ytve-options-panel-entity-item,ytcp-entity-card,tp-yt-paper-item,#label-container,li,[role=option]", pl[:25], depois=5)
        linhas = t.js(_JS_LINHAS) or []
    if not _tela_final_certa(linhas, pl):
        raise ErroPasso("a tela final não ficou com vídeo, playlist do tema e inscrição: ficou " + " | ".join(l["t"] for l in linhas))
    _salvar(t, "ytcp-button#save-button")
    if not _tela_final_certa(abrir(), pl):
        raise ErroPasso("salvei a tela final, mas ao abrir de novo ela não está certa")


def _trocar_com_calma(t, x, avisar, vezes=3, espera=20):
    """PC pesado: a pagina demora e parece deslogada. So pede login depois de 3 conferencias (14/12/2026)."""
    for n in range(1, vezes + 1):
        try:
            return trocar_conta(t, x)
        except ErroPasso:
            if n == vezes:
                raise
            avisar(1, f"O YouTube demorou a mostrar o canal. Conferindo de novo ({n + 1} de {vezes})…")
            time.sleep(espera)


def trocar_conta(t, x):
    """V50: foto no canto direito -> Mudar de conta -> o canal ligado ao app."""
    posts = f"https://www.youtube.com/channel/{x['canal']}/posts"
    t.ir(posts)
    if t.achar("a,button", "personalizar o canal", 15):
        return
    def no_canal():
        t.ir(posts)
        return t.achar("a,button", "personalizar o canal", 20)
    try:
        t.clicar("button#avatar-btn", depois=4)
        t.clicar("ytd-compact-link-renderer,tp-yt-paper-item,a", "mudar de conta", depois=4)
        t.clicar("ytd-account-item-renderer", x["canal_nome"], depois=10)
        if no_canal():
            return
    except ErroPasso:
        pass
    # 13/12/2026: com mais de uma conta Google na janela, procura o canal na lista de cada conta
    achei = False
    for n in range(4):
        t.ir(f"https://www.youtube.com/channel_switcher?authuser={n}")
        try:
            t.clicar("ytd-account-item-renderer", x["canal_nome"], espera=8, depois=10)
        except ErroPasso:
            continue
        achei = bool(no_canal())
        if achei:
            break
    if not achei:
        raise ErroPasso(f"não consegui trocar para o canal \"{x['canal_nome']}\" pela foto no canto. Nada foi feito")


LENTO = "o YouTube demorou demais a abrir neste computador"
_JS_ENTRAR = ("(()=>{if(document.readyState!='complete')return '';if(document.querySelector('button#avatar-btn'))return 'dentro';"
              "return [...document.querySelectorAll('a')].some(e=>e.offsetHeight&&(e.href||'').includes('accounts.google.com')"
              "&&/fazer login|sign in|acceder/i.test(e.innerText))?'fora':''})()")
_JS_CONTAS = "[...document.querySelectorAll('ytd-account-item-renderer')].filter(e=>e.offsetHeight).map(e=>e.innerText)"


def precisa_login(t, x, espera=90):
    """14/12/2026: com o PC a 100% o app achou que estava deslogado e pediu o login a toa. So e falta de login quando a
    pagina ABRIU e mostra "Fazer login", ou quando a lista de contas abriu e o canal nao esta nela. Resto = lentidao."""
    t.ir(f"https://www.youtube.com/channel/{x['canal']}/posts")
    fim, v = time.time() + espera, ""
    while not v and time.time() < fim:
        v = _lendo(lambda: t.js(_JS_ENTRAR)) or ""
        if not v:
            time.sleep(3)
    if v != "dentro":
        return v == "fora"
    vistas = []
    for n in range(4):
        t.ir(f"https://www.youtube.com/channel_switcher?authuser={n}")
        t.achar("ytd-account-item-renderer", espera=30 if not n else 8)
        vistas += _lendo(lambda: t.js(_JS_CONTAS)) or []
    return bool(vistas) and not any(_contem(c, x["canal_nome"]) for c in vistas)


# clica no item visivel cujo texto e EXATAMENTE um dos pedidos ("1:00 AM" nao pode casar com "11:00 AM")
_JS_EXATO = r"""((alvos)=>{const n=s=>(s||'').toLowerCase().replace(/[^a-z0-9:]/g,'');function w(r){for(const e of r.querySelectorAll('tp-yt-paper-item,yt-formatted-string,[role=option]')){
 if(alvos.includes(n(e.innerText))){e.scrollIntoView({block:'center'});const b=e.getBoundingClientRect();if(b.width)return {x:b.x+b.width/2,y:b.y+b.height/2}}}
 for(const e of r.querySelectorAll('*'))if(e.shadowRoot){const y=w(e.shadowRoot);if(y)return y}return null}return w(document)})(%s)"""
_JS_SETA = r"""(()=>{const b=[...document.querySelectorAll('button')].find(b=>b.innerText.trim()=='Postar'&&b.getBoundingClientRect().width);
 if(!b)return null;b.scrollIntoView({block:'center'});const r=b.getBoundingClientRect();return {x:r.right+28,y:r.y+r.height/2}})()"""
MESES = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def hora_post(quando):
    """A lista do YouTube e de 15 em 15 minutos: usa o proximo horario."""
    q = datetime.strptime(quando.replace("T", " ")[:16], "%Y-%m-%d %H:%M")
    q = q + timedelta(minutes=(15 - q.minute % 15) % 15)
    agora = datetime.now()  # regra do usuario (11/12/2026): horario que ja passou = daqui a 30 min
    if q < agora + timedelta(minutes=2):
        q = agora + timedelta(minutes=30)
        q = q.replace(second=0, microsecond=0) + timedelta(minutes=(15 - q.minute % 15) % 15)
    return q


def _lista_abriu(t):
    """Espera os posts programados aparecerem: com o PC lento a lista vinha vazia, e o post podia sair 2 vezes."""
    for _ in range(12):
        if t.js("[...document.querySelectorAll('ytd-backstage-post-renderer')].some(e=>e.offsetHeight)"):
            return
        time.sleep(3)


def post(t, x):
    """Post da Comunidade PROGRAMADO na data do longo. So clica em "Programar", nunca em "Postar"."""
    if x.get("post_mudar"):
        return mudar_post(t, x)
    q = hora_post(x["post_quando"])
    pagina = f"https://www.youtube.com/channel/{x['canal']}/posts"

    def programado():
        t.ir(pagina)
        t.clicar("tp-yt-paper-tab", "programado", depois=8)
        _lista_abriu(t)
        for _ in range(4):  # a lista carrega aos poucos
            if t.js("[...document.querySelectorAll('a')].some(a=>(a.href||'').includes(%s))" % json.dumps(x["longo"])):
                return True
            t.js("window.scrollBy(0,2000)")
            time.sleep(3)
        return False

    if programado():
        return
    t.ir(pagina)
    p = t.achar("button", "adicionar uma imagem")  # a caixa de texto fica logo acima deste botao
    if not p:
        raise ErroPasso("não achei a caixa de post do canal")
    t.ponto({"x": p["x"] + 100, "y": p["y"] - 51})
    t.digitar(x["post_texto"])
    t.clicar("button", "adicionar uma imagem", depois=4)
    t.arquivo(x["post_imagem"], "#dropzone input[type=file],input[type=file][accept='image/*']")
    if not t.achar("button", "editar visualiza", 20):
        raise ErroPasso("a imagem do post não entrou")
    p = t.js(_JS_SETA)
    if not p:
        raise ErroPasso("não achei a seta ao lado de Postar")
    t.ponto(p)
    t.clicar("tp-yt-paper-item,ytd-menu-service-item-renderer,yt-list-item-view-model,[role=menuitem]", "programar")
    data = f"{MESES[q.month - 1]} {q.day}, {q.year}"
    t.clicar("#date-picker")
    t.clicar("tp-yt-paper-dialog input", depois=1)
    t.js("document.activeElement.select()")
    t.digitar(data)
    t.enter()
    t.clicar("#time-picker")
    h12 = f"{(q.hour % 12) or 12}:{q.minute:02d}{'am' if q.hour < 12 else 'pm'}"
    p = t.js(_JS_EXATO % json.dumps([h12, f"{q.hour:02d}:{q.minute:02d}"]))
    if not p:
        raise ErroPasso("não achei a hora na lista")
    t.ponto(p)
    tx = t.texto()
    hora_ok = _contem(tx, h12) or _contem(tx, f"{q.hour:02d}:{q.minute:02d}")
    if not _contem(tx, x["post_texto"].split("\n")[0][:40]):
        raise ErroPasso("o texto do post não está na caixa. Nada foi programado")
    if not (_contem(tx, data) and hora_ok):  # data ou hora erradas: NAO programa
        raise ErroPasso("a data ou a hora do post não ficaram certas. Nada foi programado")
    t.clicar("button", "programar", depois=8)
    if not programado():
        raise ErroPasso("o post não aparece na aba Programado")


_JS_POST_VELHO = r"""((id)=>{const p=[...document.querySelectorAll('ytd-backstage-post-renderer')].find(e=>e.offsetHeight&&
 [...e.querySelectorAll('a')].some(a=>(a.href||'').includes(id)));if(!p)return null;p.scrollIntoView({block:'center'});
 const b=p.querySelector('#action-menu button,ytd-menu-renderer button');if(!b)return null;const r=b.getBoundingClientRect();
 return r.width?{x:r.x+r.width/2,y:r.y+r.height/2}:null})(%s)"""


def _data_do_post(dia, hora):
    """Le os 2 botoes do editor do post ("Dec 20, 2026" / "20 de dez. de 2026" e "4:30 PM" / "16:30")."""
    pt = "jan fev mar abr mai jun jul ago set out nov dez".split()
    a = re.search(r"([A-Za-z]{3})[a-z]*\.? (\d+), (\d{4})", dia or "")
    b = re.search(r"(\d+) de ([a-zç]{3})[a-zç]*\.? de (\d{4})", (dia or "").lower())
    h = re.search(r"(\d+):(\d\d)\s*([ap]m)?", (hora or "").lower())
    if not h or not (a or b):
        raise ErroPasso("não consegui ler a data do post. Nada foi mudado")
    mes = MESES.index(a[1].title()) + 1 if a else pt.index(b[2]) + 1
    hh = int(h[1]) % 12 + (12 if h[3] == "pm" else 0) if h[3] else int(h[1])
    return datetime(int((a or b)[3]), mes, int(a[2] if a else b[1]), hh, int(h[2]))


_JS_VALOR = "[...document.querySelectorAll('#%s')].filter(e=>e.offsetHeight).map(e=>e.innerText.trim()).join('|')"


def mudar_post(t, x):
    """O video mudou de data: o post que ja esta programado anda a mesma distancia (menu do post -> Editar, sem apagar)."""
    pm = x["post_mudar"]
    ler = lambda s: datetime.fromisoformat(s[:16])

    def abrir():
        t.ir(f"https://www.youtube.com/channel/{x['canal']}/posts")
        t.clicar("tp-yt-paper-tab", "programado", depois=8)
        _lista_abriu(t)
        for _ in range(5):
            p = t.js(_JS_POST_VELHO % json.dumps(x["longo"]))
            if p:
                time.sleep(1)
                t.ponto(t.js(_JS_POST_VELHO % json.dumps(x["longo"])) or p)
                _clicar_exato(t, "ytd-menu-service-item-renderer,tp-yt-paper-item", "Editar", depois=6)
                return _data_do_post(t.js(_JS_VALOR % "date-picker"), t.js(_JS_VALOR % "time-picker"))
            t.js("window.scrollBy(0,2000)")
            time.sleep(3)
        return None
    atual = abrir()
    if not atual:
        if pm.get("opcional"):  # video programado fora do app: pode nao ter post
            return
        raise ErroPasso("não achei o post deste vídeo na aba Programado")
    if not pm.get("alvo"):
        ant = pm.get("antes")  # [data do video, data do post] da mudanca anterior, que pode ja ter sido gravada
        de = ler(ant[0]) if ant and atual == ler(ant[1]) else ler(pm["de"])
        pm["alvo"] = hora_post((atual + (ler(pm["para"]) - de)).isoformat()).isoformat(timespec="minutes")
        x.get("guardar", lambda _: None)(pm)
    q = ler(pm["alvo"])
    if atual == q:
        return
    if q < datetime.now() + timedelta(minutes=2):  # a tentativa demorou e a hora passou
        q = hora_post(pm["alvo"])
        pm["alvo"] = q.isoformat(timespec="minutes")
        x.get("guardar", lambda _: None)(pm)
    t.clicar("#date-picker")
    t.clicar("tp-yt-paper-dialog input", depois=1)
    t.js("document.activeElement.select()")
    t.digitar(f"{MESES[q.month - 1]} {q.day}, {q.year}")
    t.enter()
    t.clicar("#time-picker")
    p = t.js(_JS_EXATO % json.dumps([f"{(q.hour % 12) or 12}:{q.minute:02d}{'am' if q.hour < 12 else 'pm'}", f"{q.hour:02d}:{q.minute:02d}"]))
    if not p:
        raise ErroPasso("não achei a hora do post na lista. Nada foi mudado")
    t.ponto(p)
    if _data_do_post(t.js(_JS_VALOR % "date-picker"), t.js(_JS_VALOR % "time-picker")) != q:  # errado: NAO grava
        raise ErroPasso("a data ou a hora do post não ficaram certas. Nada foi mudado")
    _clicar_exato(t, "button", "Concluído", depois=8)
    if abrir() != q:
        raise ErroPasso("o post continua na data antiga")


def apagar_post(t, canal, vid):
    """Exclui da Comunidade so o post que tem o link do video vid (o que foi trocado por outro)."""
    def achar():
        for aba in ("programado", "publicado"):
            t.ir(f"https://www.youtube.com/channel/{canal}/posts")
            try:
                t.clicar("tp-yt-paper-tab", aba, depois=8)
            except ErroPasso:
                if aba == "programado":
                    raise  # sem a aba Programado nao da para afirmar que o post nao existe
                continue
            for _ in range(4):
                p = t.js(_JS_POST_VELHO % json.dumps(vid))
                if p:
                    time.sleep(1)
                    return t.js(_JS_POST_VELHO % json.dumps(vid)) or p
                t.js("window.scrollBy(0,2000)")
                time.sleep(3)
        return None
    p = achar()
    if not p:
        return
    t.ponto(p)
    _clicar_exato(t, "ytd-menu-service-item-renderer,tp-yt-paper-item", "Excluir", depois=4)
    q = _exato(t, "yt-confirm-dialog-renderer button,tp-yt-paper-dialog button", "Excluir", 3)  # as vezes pergunta
    if q:
        t.ponto(q)
    time.sleep(4)
    if achar():
        raise ErroPasso("o post antigo continua na Comunidade")


def apagar_posts(canal, canal_nome, ids):
    aba, tid, escondi = S._abrir_aba(STUDIO + "channel/" + canal)
    try:
        tela = Tela(aba)
        trocar_conta(tela, {"canal": canal, "canal_nome": canal_nome})
        for vid in ids:
            apagar_post(tela, canal, vid)
    finally:
        S._fechar(aba, tid, escondi)


PASSOS = [("comentario", comentario), ("relacionado", relacionado), ("capas", capas), ("tela_final", tela_final), ("post", post)]


# o que o app esta fazendo, e nao uma ordem para a pessoa (13/12/2026, usuario)
FAZENDO = {"comentario": "Publicando e fixando o comentário…", "relacionado": "Ligando o Short ao vídeo longo…",
           "capas": "Conferindo as capas no Studio…", "tela_final": "Colocando a tela final…",
           "post": "Programando o post da Comunidade…"}


def rodar(x, feitos, avisar=lambda p, m: None, tela=None, gravar=lambda k, ok, erro: None):
    """O video sobe sem o navegador; so aqui a postagem espera a vez nele (14/12/2026)."""
    if tela is not None or all(feitos.get(k) for k, _ in PASSOS):
        return _rodar(x, feitos, avisar, tela, gravar)
    import automatico
    with automatico.vez_da_postagem(avisar):
        return _rodar(x, feitos, avisar, tela, gravar)


CAIU = "o navegador do app foi fechado no meio do trabalho"


def _rodar(x, feitos, avisar, tela, gravar):
    """x = dados do tema; feitos = {passo: True}. Devolve {passo: erro} do que ficou pendente."""
    pendentes = {}
    fazer = [(k, f) for k, f in PASSOS if not feitos.get(k) and not (k == "relacionado" and not x.get("short"))
             and not (k == "post" and not x.get("post_quando"))]  # o post so depois de o longo estar programado
    if not fazer:
        return pendentes
    os.makedirs(x["fotos"], exist_ok=True)
    aba = tid = escondi = reabrir = None
    try:
        if tela is None:
            def abrir():
                a = S._abrir_aba(STUDIO + "channel/" + x["canal"])
                t = Tela(a[0])
                t.ir(STUDIO + "channel/" + x["canal"])
                return (*a, t)

            def pedir_login():
                """Deslogado ou em outra conta: pede o login na hora, na janela visivel, e volta ao modo escondido."""
                import autorizacoes
                nonlocal aba, tid, escondi, tela
                S._fechar(aba, tid, escondi)
                aba = None
                try:
                    with login_site.pedido("YouTube, canal " + x["canal_nome"]):
                        jan = autorizacoes.Janela()
                        try:
                            def av(m):
                                if jan.tid and login_site.AGORA.get("tid") != jan.tid and "Esperando" in m:
                                    login_site.AGORA["tid"] = jan.tid
                                    login_site.mostrar()
                                avisar(1, m)
                            autorizacoes.robo(x["canal"], x["canal_nome"], jan, av, lambda: False, conferir=False)
                        finally:
                            jan.fechar()
                except ErroPasso:
                    raise
                except Exception as e:
                    raise ErroPasso(f"o login do canal {x['canal_nome']} não foi feito ({e}): em 📦 Produzidos, clique em Autorizar tudo agora")
                aba, tid, escondi, tela = abrir()

            def entrar():
                nonlocal aba, tid, escondi, tela
                aba, tid, escondi, tela = abrir()
                if aba.js(S._JS_DESLOGADO):
                    canais.gravar_config_canal(x["canal"], {"robo_no_canal": False})
                    pedir_login()
                if x["canal"] not in (aba.js("location.pathname") or ""):
                    raise ErroPasso("o Studio abriu outro canal. Nada foi feito")
                try:
                    _trocar_com_calma(tela, x, avisar)
                except ErroPasso:  # a conta do robo nao tem este canal: a tela de Produzidos mostra o botao de entrar
                    if not precisa_login(tela, x):  # so lentidao: nao incomoda a pessoa, tenta mais tarde
                        raise ErroPasso(LENTO)
                    canais.gravar_config_canal(x["canal"], {"robo_no_canal": False})
                    pedir_login()
                    trocar_conta(tela, x)

            def reabrir():
                """O navegador caiu (PC pesado, ou outro programa fechou): solta a aba perdida e entra de novo."""
                nonlocal aba
                velha, aba = aba, None
                if velha is not None:
                    S._fechar(velha, tid, escondi)
                avisar(1, "O navegador foi fechado no meio. Abrindo de novo e continuando…")
                time.sleep(5)
                entrar()
            for vez in (1, 2, 3):  # 14/12/2026: caiu ainda na entrada e o post ficou na data antiga
                try:
                    entrar() if vez == 1 else reabrir()
                    break
                except ErroPasso:
                    raise
                except Exception as e:
                    if not S.R.caiu(e):
                        raise
                    if vez == 3:
                        raise ErroPasso(CAIU)
            canais.gravar_config_canal(x["canal"], {"robo_no_canal": True})
        for n, (k, f) in enumerate(fazer):
            avisar(int(100 * n / len(fazer)), FAZENDO[k])
            for tentativa in (1, 2, 3):
                try:
                    f(tela, x)
                    gravar(k, True, "")
                    break
                except Exception as e:
                    quebrou = S.R.caiu(e)
                    if tentativa < 3 and quebrou and reabrir:
                        try:  # abre de novo, entra no canal e repete o passo
                            reabrir()
                        except Exception:
                            pass
                    if tentativa == 3 or (tentativa == 2 and not quebrou):
                        pendentes[k] = CAIU if quebrou else str(e)[:300]
                        try:
                            tela.foto(os.path.join(x["fotos"], f"pendente_{k}.png"))
                        except Exception:
                            pass
                        gravar(k, False, pendentes[k])
                        break
    except ErroPasso as e:  # nao entrou no Studio: tudo fica pendente
        for k, _ in fazer:
            pendentes[k] = str(e)
            gravar(k, False, str(e))
    finally:
        if aba is not None:
            S._fechar(aba, tid, escondi)
    return pendentes
