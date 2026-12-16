"""Dicas do YouTube Studio (Pergunte ao Studio) para o SEO — 09/12/2026, pedido do usuario.

Sem botao de consulta: quando o app gera o SEO, ele mesmo pergunta ao assistente do Studio o que manter, descartar e
acrescentar no titulo e na descricao (o assistente conhece o historico do canal; em canal novo responde pelo formato),
guarda a resposta e entrega para o gerador de SEO.

Em SEGUNDO PLANO, com o MESMO navegador e o MESMO login do app (o da Suno e do Flow): um login so para o app inteiro.
Se esse navegador estiver aberto, o Studio entra numa aba minimizada; se estiver fechado, abre ESCONDIDO e fecha no fim.
So quando a conta estiver DESLOGADA o app registra um pedido (aparece na etapa SEO) e a pessoa clica "Entrar no Studio".
"""
import json
import os
import re
import time
import unicodedata

import canais
import robo_suno as R

STUDIO = "https://studio.youtube.com/"
VALIDADE_S = 24 * 3600  # a mesma pergunta (mesmo formato) no mesmo canal vale 24 h; outro tema pergunta de novo
_ESTADO = os.path.join(os.path.dirname(R.PERFIL), "robo_studio.json")


class ErroStudio(Exception):
    pass


class ErroLogin(ErroStudio):
    """O robo escondido nao esta logado no Studio: precisa de um pedido de autorizacao."""


# ---------------- autorizacao da pessoa ----------------
def estado():
    return canais.ler_json(_ESTADO, {}) or {}


def _gravar_estado(**mud):
    d = estado()
    d.update(mud)
    canais.gravar_json(_ESTADO, d)
    return d


def _pedir_autorizacao(motivo):
    _gravar_estado(pedido={"em": time.strftime("%d/%m/%Y %H:%M"), "motivo": motivo})


# ---------------- o navegador do app (um login so) ----------------
def _minimizar_todas():
    """O navegador abriu so para trabalhar: nenhuma janela dele fica na frente da pessoa."""
    try:
        for a in R._alvos():
            if a.get("type") == "page" and (a.get("url") or "").startswith("about:"):
                jan = R._cmd_browser("Browser.getWindowForTarget", targetId=a["id"])["windowId"]
                R._cmd_browser("Browser.setWindowBounds", windowId=jan, bounds={"windowState": "minimized"})
    except Exception:
        pass


def _abrir_aba(url, visivel=False):
    """Devolve (aba, id_da_aba, abri_escondido)."""
    escondi = False
    import automatico
    # 14/12/2026: a fila divide o navegador, e o Flow nao funciona no modo escondido. So conta OUTRA tarefa: a propria
    # postagem se contava e, sem mais ninguem trabalhando, a janela aparecia na frente do usuario
    na_fila = automatico.NAVEGADOR.dividido()
    if visivel and R._vivo() and R.escondido():
        R._fechar_chrome()
    if not R._vivo():
        if visivel:
            R.abrir(url)
        elif na_fila:
            R.abrir("about:blank")
            escondi = "minimizada"
            _minimizar_todas()
        else:
            R.abrir("about:blank", escondido=True)
            escondi = True
    tid = R._cmd_browser("Target.createTarget", url="about:blank", newWindow=True, background=not visivel)["targetId"]
    if not visivel and escondi is not True:  # o navegador ja estava aberto: a aba do Studio fica minimizada
        try:
            jan = R._cmd_browser("Browser.getWindowForTarget", targetId=tid)["windowId"]
            R._cmd_browser("Browser.setWindowBounds", windowId=jan, bounds={"windowState": "minimized"})
        except Exception:
            pass
    aba = R.Aba(next(a for a in R._alvos() if a.get("id") == tid))
    if not visivel:
        aba.cmd("Emulation.setDeviceMetricsOverride", width=1366, height=900, deviceScaleFactor=1, mobile=False)
    aba.cmd("Page.navigate", url=url)
    aba.esperar("document.readyState=='complete'", 60)
    return aba, tid, escondi


def _fechar(aba, tid, escondi):
    try:
        aba.fechar()
    except Exception:
        pass
    if escondi == "minimizada":
        R._fechar_alvo(tid)
        R._reiniciar_chrome()  # so fecha se mais nenhuma tarefa estiver usando
    elif escondi:
        R._fechar_chrome()  # nao deixa o Chrome escondido gastando memoria
    else:
        R._fechar_alvo(tid)  # fecha SO a aba do Studio; o resto do navegador do app continua


# acha elementos dentro dos "shadow roots" do Studio; devolve o centro (x, y) do que casar
_JS_ACHAR = r"""((q)=>{function w(r){for(const e of r.querySelectorAll(q.sel)){
 if(q.txt&&!((e.getAttribute('aria-label')||'')+(e.innerText||'')).includes(q.txt))continue;
 const b=e.getBoundingClientRect();if(b.width>0&&b.height>0)return {x:b.x+b.width/2,y:b.y+b.height/2}}
 for(const e of r.querySelectorAll('*'))if(e.shadowRoot){const x=w(e.shadowRoot);if(x)return x}return null}return w(document)})(%s)"""
_JS_RESPOSTA = r"""(()=>{const o=[];(function w(r){for(const e of r.querySelectorAll('markdown-div'))o.push(e.innerText||'');
 for(const e of r.querySelectorAll('*'))if(e.shadowRoot)w(e.shadowRoot)})(document);return o})()"""
_JS_DESLOGADO = r"""location.host.includes('accounts.google')||!!document.querySelector('input[type=email],input[type=password]')"""
_JS_SAUDACAO = r"""(()=>{function f(r){const e=r.querySelector('ytcp-ask-studio-zero-state-view-model');if(e)return e.innerText||'';
 for(const x of r.querySelectorAll('*'))if(x.shadowRoot){const y=f(x.shadowRoot);if(y)return y}return ''}return f(document)})()"""
_JS_FOCAR = r"""(()=>{function f(r){const e=r.querySelector('[aria-label="Faça uma pergunta"]');if(e)return e;
 for(const x of r.querySelectorAll('*'))if(x.shadowRoot){const y=f(x.shadowRoot);if(y)return y}}const e=f(document);if(!e)return false;e.focus();return true})()"""
_JS_BOTAO = _JS_ACHAR % json.dumps({"sel": "button", "txt": "Pergunte ao Studio"})


def _norm(x):
    return "".join(c for c in unicodedata.normalize("NFD", (x or "").lower()) if c.isalnum())


def _clique(aba, p):
    aba.cmd("Input.dispatchMouseEvent", type="mouseMoved", x=p["x"], y=p["y"])
    time.sleep(0.4)
    for t in ("mousePressed", "mouseReleased"):
        aba.cmd("Input.dispatchMouseEvent", type=t, x=p["x"], y=p["y"], button="left", clickCount=1)


def entrar(avisar=lambda p, m: None, espera_s=900):
    """AUTORIZACAO da pessoa: abre a janela VISIVEL do Studio para ela entrar; ao entrar, fecha e volta ao modo escondido."""
    avisar(5, "Studio: abrindo a janela para você entrar na sua conta…")
    aba, tid, escondi = _abrir_aba(STUDIO, True)
    import login_site
    aviso_login = login_site.pedido("YouTube Studio", tid)
    aviso_login.__enter__()
    entrou = None
    try:
        fim = time.time() + espera_s
        while time.time() < fim:
            time.sleep(3)
            try:
                if not aba.js(_JS_DESLOGADO) and aba.js("location.host.includes('studio.youtube.com')") \
                        and aba.js(_JS_BOTAO):
                    _gravar_estado(pedido=None, autorizado_em=time.strftime("%d/%m/%Y %H:%M"))
                    entrou = True
                    avisar(100, "Studio autorizado: de agora em diante o app consulta escondido, sem abrir janela.")
                    return True
            except Exception:
                pass
            avisar(30, "Studio: esperando você entrar na sua conta na janela que abriu…")
        raise ErroStudio("o login no Studio não foi feito em 15 minutos")
    finally:
        aviso_login.__exit__(None if entrou else ErroLogin)
        _fechar(aba, tid, escondi)


def pergunta_seo(tema, formato, titulo_atual="", capitulos="", playlist="", cod="pt-BR"):
    """A pergunta ao Studio (10/12/2026, pedido do usuario): avaliar o titulo e entregar a descricao COMPLETA, alinhada
    com ele e com os capitulos do video, com hashtags e informando a playlist."""
    fmt = "Short" if formato == "short" else "vídeo longo"
    p = (f"Avalie este título de um {fmt}: \"{titulo_atual or tema}\" (tema: \"{tema}\") e crie uma descrição completa, "
         "pronta para publicar, alinhada com ele")
    p += f" e com estes capítulos:\n{capitulos.strip()}\n" if capitulos else ".\n"
    p += (f"Playlist deste vídeo: {playlist.strip()}. Cite essa playlist na descrição.\n" if playlist else
          "Diga também qual playlist do meu canal combina com este vídeo e cite-a na descrição.\n")
    import idioma
    if idioma.base(cod) != "pt":
        p += (f"O público deste canal fala {idioma.nome(cod)}: escreva a DESCRIÇÃO inteira e as hashtags em {idioma.nome(cod)}; "
              "só a avaliação e as linhas INICIO DA DESCRIÇÃO e FIM DA DESCRIÇÃO ficam em português.\n")
    return p + ("Use o histórico dos meus vídeos. A descrição deve terminar com hashtags e não pode ter link inventado. "
                "Responda nesta ordem: 1) avaliação curta do título; 2) a linha INICIO DA DESCRIÇÃO; 3) a descrição completa; "
                "4) a linha FIM DA DESCRIÇÃO.")


def descricao_da_resposta(texto):
    """So a descricao pronta que o Studio entregou (entre as marcas). Vazio se ele nao seguiu o formato."""
    m = list(re.finditer(r"(?im)^\W*(in[ií]cio|fim) da descri[cç][aã]o\W*$", texto or ""))
    ini = next((x for x in m if _norm(x.group(1)) == "inicio"), None)
    if not ini:
        return ""
    fim = next((x for x in m if x.start() > ini.end() and _norm(x.group(1)) == "fim"), None)
    d = texto[ini.end():fim.start() if fim else len(texto)].strip()
    return d if len(d) >= 150 else ""


def perguntar(pergunta, avisar=lambda p, m: None, espera_resposta_s=150, canal_id="", canal_nome=""):
    """Faz UMA pergunta ao Pergunte ao Studio, escondido, e devolve o texto da resposta."""
    avisar(5, "Studio: consultando em segundo plano (sem abrir janela)…")
    aba, tid, escondi = _abrir_aba(STUDIO + ("channel/" + canal_id if canal_id else ""))
    try:
        time.sleep(2)
        if aba.js(_JS_DESLOGADO):
            _pedir_autorizacao("a conta do app está deslogada")
            raise ErroLogin("a conta do app está deslogada: clique em Entrar no Studio")
        p = aba.esperar(_JS_BOTAO, 45, 0.5)
        if not p:
            raise ErroStudio("não consegui abrir o Pergunte ao Studio")
        # CONFERE a conta: tem que ser o canal ativo do app
        if canal_id and canal_id not in (aba.js("location.pathname") or ""):
            raise ErroStudio(f"o Studio abriu outro canal ({(aba.js('location.pathname') or '')[:60]}); o canal ativo no app é "
                             f"\"{canal_nome or canal_id}\". Entre com a conta desse canal (Entrar no Studio)")
        _clique(aba, p)
        avisar(15, "Studio: assistente aberto; conferindo o canal…")
        sau = ""
        if canal_nome:
            for _ in range(20):
                sau = aba.js(_JS_SAUDACAO) or ""
                if sau:
                    break
                time.sleep(0.5)
            if sau and _norm(canal_nome) not in _norm(sau):
                raise ErroStudio(f"o Studio do robô está no canal \"{sau.splitlines()[0][:60]}\", e o canal ativo no app é "
                                 f"\"{canal_nome}\". Nada foi perguntado")
        avisar(17, "Studio: canal conferido; enviando a pergunta…")
        for _ in range(20):
            if aba.js(_JS_FOCAR):
                break
            time.sleep(0.5)
        else:
            raise ErroStudio("não achei a caixa de pergunta do Studio")
        time.sleep(0.5)
        aba.cmd("Input.insertText", text=pergunta)
        time.sleep(1.5)
        for t in ("keyDown", "keyUp"):
            aba.cmd("Input.dispatchKeyEvent", type=t, key="Enter", code="Enter", windowsVirtualKeyCode=13)
        fim, ultimo, desde = time.time() + espera_resposta_s, "", time.time()
        while time.time() < fim:
            time.sleep(2)
            r = aba.js(_JS_RESPOSTA) or []
            txt = (r[-1] if r else "").strip()
            avisar(20 + min(60, len(txt) // 20), f"Studio: lendo a resposta ({len(txt)} letras)…")
            if txt != ultimo:
                ultimo, desde = txt, time.time()
            elif len(txt) >= 20 and not txt.startswith("Reunindo") and time.time() - desde >= 8:
                _gravar_estado(pedido=None, ultima_consulta=time.strftime("%d/%m/%Y %H:%M"))
                return txt
        if len(ultimo) >= 20 and not ultimo.startswith("Reunindo"):
            return ultimo
        raise ErroStudio("o Studio não respondeu a tempo")
    finally:
        _fechar(aba, tid, escondi)


def _arq_tema(pasta_seo):
    return os.path.join(pasta_seo, "dicas_studio.json")


def dicas(canal, pasta_seo, tema, formato="longo", titulo_atual="", avisar=lambda p, m: None, refazer=False,
          capitulos="", playlist=""):
    """Devolve {"ok", "texto", "em", "erro"}. Nunca levanta erro: o SEO segue sem as dicas se o Studio falhar."""
    os.makedirs(pasta_seo, exist_ok=True)
    arq = _arq_tema(pasta_seo)
    ant = canais.ler_json(arq) or {}
    pergunta = pergunta_seo(tema, formato, titulo_atual, capitulos, playlist, __import__("idioma").do_canal(canal))
    if not refazer and ant.get("ok") and ant.get("pergunta") == pergunta \
            and time.time() - ant.get("ts", 0) < VALIDADE_S:
        return ant
    out = {"ok": False, "tema": tema, "formato": formato, "ts": time.time(), "em": time.strftime("%d/%m/%Y %H:%M")}
    try:
        out["pergunta"] = pergunta
        nome = (canais.ficha(canal) or {}).get("nome", "")
        try:
            out["texto"] = perguntar(pergunta, avisar, canal_id=canal, canal_nome=nome)
        except ErroLogin:  # deslogou: pede o login na hora e pergunta de novo
            entrar(lambda p, m: avisar(5, m))
            out["texto"] = perguntar(pergunta, avisar, canal_id=canal, canal_nome=nome)
        out["ok"] = True
        with open(os.path.join(pasta_seo, "dicas_studio.md"), "w", encoding="utf-8") as fh:
            fh.write(f"# Dicas do Studio ({out['em']})\n\nPergunta: {out['pergunta']}\n\n{out['texto']}\n")
    except Exception as e:  # sem autorizacao, sem internet, Studio mudou: o SEO sai sem as dicas e a tela diz por que
        out["erro"] = str(e)
        out["precisa_autorizar"] = isinstance(e, ErroLogin)
        if ant.get("ok"):  # ficou a resposta antiga: melhor que nada
            ant["aviso"] = f"Usei as dicas de {ant.get('em')} (nova consulta falhou: {e})"
            return ant
    canais.gravar_json(arq, out)
    return out
