"""Capa criada pelo robo no ChatGPT (09/12/2026, pedido do usuario).

Usa o MESMO navegador e login do app. A imagem NAO vai direto para a pasta: fica como previa em 02_Capa\\_aprovar,
aparece em miniatura na aba Capa, a pessoa aprova ou pede alteracao (o robo repassa na mesma conversa). Uma previa por
formato que o tema pede (16:9 e, quando tem Short, 9:16). Aprovada, vira capa-longo.jpg / capa-short.jpg em 02_Capa.
"""
import base64
import io
import json
import os
import shutil
import time
from urllib.parse import parse_qs, urlparse

import canais
import login_site
import producao
import robo_suno as R

SITE = "https://chatgpt.com/"
TAM = {"16:9": (1280, 720, "capa-longo.jpg"), "9:16": (1080, 1920, "capa-short.jpg")}


class ErroCapa(Exception):
    pass


def _pasta(pasta):
    return producao.pastas.tema_caminho(pasta, "capa")


def _previas(pasta):
    return os.path.join(_pasta(pasta), "_aprovar")


def _arq_estado(pasta):
    return os.path.join(_previas(pasta), "previas.json")


def previas(pasta):
    """O que esta esperando aprovacao: [{formato, arquivo, em}]."""
    d = canais.ler_json(_arq_estado(pasta), {}) or {}
    return [{"formato": f, "arquivo": v["arquivo"], "em": v.get("em"), "versao": v.get("ts", 0)}
            for f, v in d.items() if os.path.isfile(os.path.join(_previas(pasta), v["arquivo"]))]


def arquivo_previa(pasta, formato):
    d = canais.ler_json(_arq_estado(pasta), {}) or {}
    if formato not in d:
        raise ErroCapa("não há prévia desse formato")
    return os.path.join(_previas(pasta), d[formato]["arquivo"])


# ---------------- a pagina do ChatGPT ----------------
# a caixa de mensagem muda de tempos em tempos: aceita o id antigo ou qualquer campo editavel visivel (09/12/2026)
_CX = ("""[...document.querySelectorAll('#prompt-textarea,[contenteditable="true"],textarea')]"""
       ".find(e=>e.getBoundingClientRect().width>200)")
_JS_DESLOGADO = ("!!document.querySelector('[data-testid=\"login-button\"]')||"
                 "[...document.querySelectorAll('button,a')].some(e=>/^(Entrar|Log in)$/.test((e.innerText||'').trim()))")
_JS_CAIXA = "!!" + _CX
_JS_FOCAR = "(()=>{const e=%s;if(!e)return false;e.focus();return true})()" % _CX
_JS_ENVIAR = r"""(()=>{const b=document.querySelector('[data-testid="send-button"],#composer-submit-button,button[aria-label^="Enviar"],button[aria-label^="Send"]');
 if(!b||b.disabled)return false;b.click();return true})()"""
_JS_ESCREVENDO = "!!document.querySelector('[data-testid=\"stop-button\"]')"
_JS_RESPOSTA = ("(()=>{const m=document.querySelectorAll('[data-message-author-role=\"assistant\"]');"
                "if(m.length)return m[m.length-1].innerText;const t=(document.querySelector('main')||document.body).innerText;"
                "const k=t.lastIndexOf('ChatGPT disse:');return k>=0?t.slice(k+14,k+600):''})()")
# imagens grandes das respostas (nunca as que a pessoa enviou)
_JS_IMAGENS = r"""(()=>{const o=[];for(const i of document.querySelectorAll('main img')){
 if(i.closest('[data-message-author-role="user"]'))continue;
 if(i.complete&&i.naturalWidth>=700&&!o.includes(i.currentSrc||i.src))o.push(i.currentSrc||i.src)}return o})()"""
_JS_ANEXOS = ("(()=>{const c=%s;const f=c&&(c.closest('form')||c.parentElement.parentElement.parentElement);"
              "return f?f.querySelectorAll('img').length:0})()" % _CX)
_JS_COLAR = ("(b=>{const dt=new DataTransfer();for(const [n,d] of b){const s=atob(d),u=new Uint8Array(s.length);"
             "for(let i=0;i<s.length;i++)u[i]=s.charCodeAt(i);dt.items.add(new File([u],n,{type:n.endsWith('.png')?'image/png':'image/jpeg'}))}"
             "const e=%s;if(!e)return false;e.focus();e.dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}));return true})(%%s)" % _CX)
_JS_MAIS = ("(()=>{const b=document.querySelector('[data-testid=\"composer-plus-btn\"],button[aria-label*=\"Adicionar\"],"
            "button[aria-label*=\"Add\"],button[aria-label*=\"Anexar\"],button[aria-label*=\"Attach\"]');if(b){b.click();return true}return false})()")
_JS_RECUSOU = ("/violar nossas pol[ií]ticas|violate our content polic/i.test(((document.querySelectorAll("
               "'[data-message-author-role=\"assistant\"]')||[]).length?[...document.querySelectorAll('[data-message-author-role=\"assistant\"]')].pop():"
               "document.querySelector('main')||document.body).innerText.slice(-600))")
_JS_ARQ = ("[...document.querySelectorAll('input[type=file]')].find(e=>!e.accept||/image/.test(e.accept))"
           "||document.querySelector('input[type=file]')")
_JS_SUBINDO = ("!!document.querySelector('form [role=progressbar],form circle[stroke-dasharray],"
               "form [data-testid*=\"upload\"] svg.animate-spin,form .animate-spin')")
_JS_BAIXAR = r"""(async(u)=>{const r=await fetch(u,{credentials:'include'});if(!r.ok)return '';const b=await r.blob();
 return await new Promise(ok=>{const f=new FileReader();f.onload=()=>ok(String(f.result).split(',')[1]||'');f.readAsDataURL(b)})})(%s)"""


def _abrir(url):
    R.abrir(url)  # se o navegador do app estiver fechado, abre; se estiver escondido (Studio), espera
    # UMA janela so (10/12/2026): reaproveita a que o navegador acabou de abrir, ou a que sobrou de uma tentativa
    host = url.split("/")[2]
    alvo = next((a for a in R._alvos() if a.get("type") == "page" and (host in a.get("url", "")
                 or not R._dividido() and a.get("url", "") in ("about:blank", "chrome://newtab/", "chrome://new-tab-page/"))), None)
    tid = alvo["id"] if alvo else R._cmd_browser("Target.createTarget", url="about:blank", newWindow=True)["targetId"]
    aba = R.Aba(next(a for a in R._alvos() if a.get("id") == tid))
    aba.cmd("Page.bringToFront")
    aba.cmd("Page.navigate", url=url)
    aba.esperar("document.readyState=='complete'", 60)
    return aba, tid


def _chave(u):
    """Identifica a imagem pelo id do arquivo (o endereco muda de assinatura a cada carregamento)."""
    q = parse_qs(urlparse(u).query)
    return (q.get("id") or [u])[0]


def _molde_limpo(arq, formato, pasta):
    """Miniatura do modelo como o ChatGPT deve ver: sem as faixas da miniatura do YouTube (Short salvo como 16:9 com
    laterais lisas) e ampliada. Devolve o caminho de uma copia em _aprovar (o original nao muda)."""
    from PIL import Image, ImageChops
    with Image.open(arq) as im:
        im = im.convert("RGB")
        w, h = im.size
        if formato == "9:16" and w > h:  # Short guardado deitado: fica so a tira do meio, sem as faixas lisas
            fundo = Image.new("RGB", im.size, im.getpixel((2, h // 2)))
            caixa = ImageChops.difference(im, fundo).convert("L").point(lambda v: 255 if v > 28 else 0).getbbox()
            if caixa and caixa[2] - caixa[0] < w * 0.8:
                im = im.crop((caixa[0], 0, caixa[2], h))
        # largura sempre abaixo de 700 px: o robo so pega como "imagem criada" as de 700 px ou mais (nunca o molde)
        larg = 680 if formato == "16:9" else 600
        im = im.resize((larg, round(im.height * larg / im.width)), Image.LANCZOS)
        os.makedirs(_previas(pasta), exist_ok=True)
        out = os.path.join(_previas(pasta), f"molde_{formato.replace(':', 'x')}.jpg")
        im.save(out, "JPEG", quality=92)
    return out


def _anexar(aba, arquivos, avisar):
    """Coloca a miniatura do modelo na mensagem do ChatGPT: cola na caixa (como Ctrl+V); se nao pegar, usa o campo de
    arquivo (abrindo o menu + se precisar). Espera terminar de subir."""
    avisar(8, "Anexando a miniatura do modelo de capa…")
    antes = aba.js(_JS_ANEXOS) or 0
    dados = []
    for a in arquivos:
        with open(a, "rb") as f:
            dados.append([os.path.basename(a), base64.b64encode(f.read()).decode()])
    aba.js(_JS_COLAR % json.dumps(dados))
    ok = aba.esperar(f"({_JS_ANEXOS})>{antes}", 12)
    if not ok:
        r = aba.cmd("Runtime.evaluate", expression=_JS_ARQ)
        oid = (r.get("result") or {}).get("objectId")
        if not oid:
            aba.js(_JS_MAIS)
            time.sleep(2)
            r = aba.cmd("Runtime.evaluate", expression=_JS_ARQ)
            oid = (r.get("result") or {}).get("objectId")
            aba.cmd("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
            aba.cmd("Input.dispatchKeyEvent", type="keyUp", key="Escape", code="Escape", windowsVirtualKeyCode=27)
        if not oid:
            raise ErroCapa("não consegui anexar a miniatura do modelo no ChatGPT")
        aba.cmd("DOM.setFileInputFiles", files=[os.path.abspath(a) for a in arquivos], objectId=oid)
        if not aba.esperar(f"({_JS_ANEXOS})>{antes}", 20):
            raise ErroCapa("a miniatura do modelo não apareceu na mensagem do ChatGPT")
    fim = time.time() + 60
    time.sleep(2)
    while time.time() < fim and aba.js(_JS_SUBINDO):  # enquanto sobe, aparece um circulo girando no anexo
        time.sleep(1.5)
    time.sleep(2)


def _pedir(aba, texto, avisar, rotulo, continuar=False, anexos=()):
    """Envia o texto (e as miniaturas do modelo) e devolve os bytes da imagem NOVA que o ChatGPT fizer."""
    if not aba.esperar(_JS_CAIXA, 60):
        raise ErroCapa("não achei a caixa de mensagem do ChatGPT. Veja a janela que abriu (login ou verificação)")
    time.sleep(2)
    if anexos:
        _anexar(aba, anexos, avisar)
    if continuar:  # conversa que ja existe: espera as imagens antigas carregarem antes de pedir a nova
        vistas, desde, ini = -1, time.time(), time.time()
        while time.time() - ini < 90:
            n = len(aba.js(_JS_IMAGENS) or [])
            if n != vistas:
                vistas, desde = n, time.time()
            elif n and time.time() - desde >= 6:
                break
            time.sleep(1)
        if not vistas > 0:
            raise ErroCapa("não consegui abrir a conversa anterior desta capa. Crie a capa de novo")
    antes = {_chave(u) for u in aba.js(_JS_IMAGENS) or []}
    aba.js(_JS_FOCAR)
    aba.cmd("Input.insertText", text=texto)
    if not aba.esperar(_JS_ENVIAR, 45 if anexos else 8):  # botao nao reconhecido: Enter envia
        for tp in ("keyDown", "keyUp"):
            aba.cmd("Input.dispatchKeyEvent", type=tp, key="Enter", code="Enter", windowsVirtualKeyCode=13,
                    text=chr(13) if tp == "keyDown" else "")
        time.sleep(3)
        if (aba.js("(%s||{}).innerText||''" % _CX) or "").strip():
            raise ErroCapa("não consegui enviar o pedido ao ChatGPT")
    if anexos:  # a miniatura enviada reaparece na mensagem logo depois do envio: nao e a imagem criada
        time.sleep(6)
        antes |= {_chave(u) for u in aba.js(_JS_IMAGENS) or []}
    inicio, ultima, desde = time.time(), None, 0
    while time.time() - inicio < 420:
        time.sleep(4)
        novas = [u for u in (aba.js(_JS_IMAGENS) or []) if _chave(u) not in antes]
        avisar(min(90, 15 + int(time.time() - inicio) // 4), f"ChatGPT criando a capa {rotulo}… {int(time.time() - inicio)} s")
        if not novas and aba.js(_JS_RECUSOU):  # recusa do ChatGPT: avisa na hora, sem esperar 4 min (11/12/2026)
            raise ErroCapa("o ChatGPT recusou a imagem (disse que pode violar as políticas de conteúdo)")
        if not novas:
            # a imagem pode demorar sem o botao de parar na tela: com 90 s o app desistia cedo demais (10/12/2026)
            if time.time() - inicio > 240 and not aba.js(_JS_ESCREVENDO):
                dito = " ".join(str(aba.js(_JS_RESPOSTA) or "").split())[:200]
                raise ErroCapa("o ChatGPT não fez a imagem em 4 minutos. " + (f'Ele respondeu: "{dito}". ' if dito
                               else "Não houve resposta (o pedido pode não ter sido enviado). ") + "Veja a janela aberta")
            continue
        if novas[-1] != ultima:
            ultima, desde = novas[-1], time.time()
        elif time.time() - desde >= 8 and not aba.js(_JS_ESCREVENDO):
            dados = aba.js(_JS_BAIXAR % json.dumps(ultima))
            if not dados:
                raise ErroCapa("a imagem apareceu, mas não consegui baixar")
            return base64.b64decode(dados)
    raise ErroCapa("o ChatGPT demorou mais de 7 minutos")


def _um(pasta, formato, texto, url, avisar, anexos=()):
    rotulo = "deitada (16:9)" if formato == "16:9" else "em pé (9:16)"
    aba, tid = _abrir(url or SITE)
    ok = False
    try:
        time.sleep(3)
        login_site.garantir(aba, "chatgpt", _JS_DESLOGADO, url or SITE, avisar)  # deslogado: pede na hora, espera e segue
        dados = _pedir(aba, texto, avisar, rotulo, continuar=bool(url), anexos=anexos)
        from PIL import Image
        os.makedirs(_previas(pasta), exist_ok=True)
        nome = "previa_" + formato.replace(":", "x") + ".png"
        with Image.open(io.BytesIO(dados)) as im:
            im.convert("RGB").save(os.path.join(_previas(pasta), nome))
        d = canais.ler_json(_arq_estado(pasta), {}) or {}
        d[formato] = {"arquivo": nome, "conversa": aba.js("location.href"), "em": time.strftime("%d/%m/%Y %H:%M"),
                      "ts": int(time.time())}
        canais.gravar_json(_arq_estado(pasta), d)
        ok = True
    finally:
        aba.fechar()
        if ok:
            R._fechar_alvo(tid)  # com erro a janela fica aberta para a pessoa ver (login, limite)


def criar(canal, tid, chat_json, avisar=lambda p, m: None, formatos=None):
    """Cria as capas que o tema pede (uma previa por formato)."""
    import capas
    pasta, t = producao.pasta_tema(canal, tid)
    precisa = capas.tamanhos_do_tema(canal, t)
    g = producao._ler(pasta, "capa")
    falta = (("16:9" in precisa and not g.get("prompt_imagem"))
             or (precisa == ["9:16"] and not (g.get("prompt_vertical") or g.get("prompt_imagem"))))
    if falta:
        avisar(4, "Escrevendo o prompt da capa…")
        g = producao.gerar(canal, tid, "capa", chat_json)
    for formato in formatos or precisa:
        if formato == "16:9":
            prompt = g.get("prompt_imagem")
        else:
            prompt = g.get("prompt_vertical")
            if not prompt and g.get("prompt_imagem"):
                prompt = (g["prompt_imagem"] + "\n\nIMPORTANT: this version is VERTICAL 9:16 (portrait). Recompose for a "
                          "tall frame and keep all text inside the central safe area.")
        if not prompt:
            raise ErroCapa(f"não há prompt para a capa {formato}: clique em Gerar na aba Capa")
        proporcao = "horizontal 16:9" if formato == "16:9" else "vertical 9:16"
        # 11/12/2026, usuario: as capas nao seguiam o padrao dos modelos. O ChatGPT so recebia texto e a descricao do
        # modelo tinha erros (selo, linha de destaque, fonte). Agora a miniatura aprovada vai junto como molde.
        sid = g.get("serie") or (capas.serie_do_tema(capas.ler(canal), t) or {}).get("id")
        preso = bool(sid) and capas.personagem_fixo(canal, sid, formato)
        moldes = capas.moldes_da_vez(canal, sid, formato) if sid else []
        usado = moldes[0][0] if moldes else 0
        anexos = [a for _, a in moldes[:1]]
        if usado:
            avisar(5, f"Modelo {usado} de {len(moldes)} do Padrão de Capas…")
        try:
            anexos = [_molde_limpo(a, formato, pasta) for a in anexos]
        except Exception:
            pass
        if anexos:
            # 13/12/2026, usuario: o personagem do padrao nunca muda (so se "pode variar" estiver marcado no modelo).
            # 11/12/2026, usuario: muda so o cenario de fundo; posicao e estilo das letras iguais ao modelo
            muda = ("o cenário de fundo (e, se houver pessoa, outra pessoa com outra roupa no MESMO lugar e enquadramento)"
                    if formato == "16:9" and not preso else "SÓ o cenário de fundo")
            pessoa = (" O PERSONAGEM NÃO MUDA: é a MESMA pessoa da imagem anexada, com o mesmo rosto, idade, cabelo, barba, chapéu "
                      "ou acessórios, a mesma roupa, os mesmos objetos, no mesmo lugar e enquadramento. Não troque, não envelheça, "
                      "não mude a roupa. Se o pedido abaixo descrever outra pessoa, ignore essa parte." if preso else "")
            texto = (f"Crie agora UMA imagem {proporcao}. A imagem anexada é o MODELO DE CAPA do canal. Faça uma capa NOVA "
                     "com o MESMO layout: as letras ficam exatamente na mesma posição, com o mesmo tamanho de cada linha, a "
                     "mesma fonte, as mesmas cores e o mesmo contorno; mesma linha em destaque; mesmo selo no mesmo lugar (se "
                     f"houver). MUDE apenas: a frase (escreva exatamente a do pedido, nas mesmas linhas) e {muda}.{pessoa} Não copie a "
                     "frase do modelo. Se o pedido abaixo discordar do modelo anexado sobre posição ou estilo das letras, vale o "
                     f"MODELO ANEXADO.\n\n{prompt}")
        else:
            texto = f"Crie agora UMA imagem {proporcao}, sem imagem de referência, seguindo este pedido:\n\n{prompt}"
        try:
            _um(pasta, formato, texto, None, avisar, anexos)
        except ErroCapa as e:
            if not anexos:
                raise
            if preso:  # so com texto sairia outra pessoa: tenta com outra miniatura aprovada; se nao der, para e avisa
                if len(moldes) < 2:
                    raise
                avisar(10, f"O ChatGPT recusou com esta miniatura ({str(e)[:80]}). Tentando com outra miniatura do padrão…")
                _um(pasta, formato, texto, None, avisar, [_molde_limpo(moldes[1][1], formato, pasta)])
                capas.molde_usado(canal, sid, formato, moldes[1][0])
                continue
            # o ChatGPT pode recusar a imagem com o molde anexado ("pode violar nossas politicas"): tenta so com o texto
            avisar(10, f"O ChatGPT recusou com a miniatura anexada ({str(e)[:80]}). Tentando só com o texto…")
            _um(pasta, formato, f"Crie agora UMA imagem {proporcao}, sem imagem de referência, seguindo este pedido:\n\n{prompt}",
                None, avisar)
        if usado:
            capas.molde_usado(canal, sid, formato, usado)


def alterar(canal, tid, formato, pedido, avisar=lambda p, m: None):
    pasta, _ = producao.pasta_tema(canal, tid)
    d = canais.ler_json(_arq_estado(pasta), {}) or {}
    if formato not in d or not str(pedido or "").strip():
        raise ErroCapa("escreva o que quer mudar")
    _um(pasta, formato, f"Altere a imagem anterior: {pedido.strip()}\nMantenha todo o resto igual, a mesma proporção e o "
        "texto escrito corretamente. Gere a nova imagem.", d[formato].get("conversa"), avisar)


def aprovar(canal, tid, formato):
    """Grava a capa em 02_Capa no tamanho certo; a capa anterior do mesmo formato vai para 02_Capa\\anteriores."""
    from PIL import Image, ImageOps
    pasta, _ = producao.pasta_tema(canal, tid)
    origem = arquivo_previa(pasta, formato)
    larg, alt, nome = TAM[formato]
    destino = _pasta(pasta)
    for f in os.listdir(destino):
        velho = os.path.join(destino, f)
        if not os.path.isfile(velho) or not f.lower().endswith(producao.EXT_IMG):
            continue
        with Image.open(velho) as im:
            deitada, em_pe = im.width > im.height * 1.15, im.height > im.width * 1.15
        if f == nome or (formato == "16:9" and deitada) or (formato == "9:16" and em_pe):
            ant = os.path.join(destino, "anteriores")
            os.makedirs(ant, exist_ok=True)
            shutil.move(velho, os.path.join(ant, time.strftime("%Y-%m-%d_%H%M%S_") + f))
    with Image.open(origem) as im:
        ImageOps.fit(im.convert("RGB"), (larg, alt)).save(os.path.join(destino, nome), "JPEG", quality=92)
    d = canais.ler_json(_arq_estado(pasta), {}) or {}
    d.pop(formato, None)
    canais.gravar_json(_arq_estado(pasta), d)
