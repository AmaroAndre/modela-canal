r"""ROBO DAS CENAS (usuario, 06/12/2026): o app arruma sozinho as imagens/videos de 03_Cenas do tema.

Fontes (escolha do canal, ⚙ Configuracoes -> Deste canal -> 🎞 Cenas):
  - "pexels_video" / "pexels_foto": baixa prontos do Pexels (pexels.com). A BUSCA e feita na janela do robo (o site
    recusa programa sem navegador); o ARQUIVO baixa direto (Full HD, deitado).
  - "flow": gera as imagens no Google Flow (labs.google/fx/tools/flow), em lotes de no maximo 24 cenas por pedido
    (regra de 21/11), baixa o projeto (ZIP), extrai em 03_Cenas e renomeia Cena01_, Cena02_... (PROCEDIMENTO_FLOW.md).
  - "eu": o usuario poe as cenas na pasta; o app so confere.
Mesma janela do robo da Suno (robo_suno: mesmo Chrome e perfil). 1o uso de cada site: o app ABRE a pagina e avisa
"faca login uma vez"; o login fica guardado nessa janela (o app nunca ve senha). Pexels nao exige login, entao o robo
segue na hora; no Flow ele espera o login (ate 15 min) e continua sozinho.
Regras do canal levadas ao robo: deitada, Full HD ou mais, nunca repetir (registro por canal em
00_Ficha_do_Canal\cenas_usadas.json), cenas pelo conteudo (uma busca/prompt por cena, na ordem da letra).
"""
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
import urllib.request
import zipfile

import canais
import diario
import producao
import robo_suno as R

FONTES = {"auto": "Automático (pela receita do canal)", "pexels_video": "Pexels — vídeos prontos", "pexels_foto": "Pexels — fotos prontas",
          "flow": "Google Flow — gerar imagens", "eu": "Eu ponho as cenas na pasta"}
SITES = {"pexels": "https://www.pexels.com/pt-br/", "flow": "https://flow.google.com/"}
MAX_FLOW = 24
_PARADAS = set("a an the of in on at with and or to for from by into over under is are this that its their his her "
               "very soft warm golden light cinematic shot view scene image photo video style 16 9 no text 4k hd "
               "beautiful high quality realistic wide".split())


class ErroCenas(Exception):
    pass


# ---------------- configuracao e registros ----------------
def config(canal):
    return {"fonte": "auto", **(canais.config_canal(canal).get("cenas") or {})}


def fonte_do_canal(canal):
    """"auto" (padrao): pela receita do canal modelo — imagens de IA/ilustracao -> Google Flow; o resto -> videos do
    Pexels. O usuario pode fixar outra em Configuracoes."""
    f = config(canal)["fonte"]
    if f != "auto":
        return f
    import modelo
    try:
        v = str(modelo.receita(canal).get("video_cenas") or "").lower()
    except Exception:
        v = ""
    if re.search(r"\bia\b|intelig|ilustra|gerad|pintura|desenho|arte digital|ai[- ]gen", v):
        return "flow"
    return "pexels_foto" if re.search(r"imagens? parad|fotos?\b", v) and "vídeo" not in v and "video" not in v else "pexels_video"


_SITES_ARQ = os.path.join(os.path.dirname(R.PERFIL), "robo_sites.json")


def _sites():
    return canais.ler_json(_SITES_ARQ, {})


def _arq_usadas(canal):
    return os.path.join(canais.pasta_do_canal(canal), producao.pastas.NOVO["ficha"], "cenas_usadas.json")


def usadas(canal):
    return canais.ler_json(_arq_usadas(canal), {"pexels": {}})


def _marcar_usada(canal, pid, tid):
    d = usadas(canal)
    d.setdefault("pexels", {})[str(pid)] = {"tema": tid, "em": time.strftime("%d/%m/%Y")}
    canais.gravar_json(_arq_usadas(canal), d)


# ---------------- janela do robo ----------------
def _aba(url):
    R.abrir(url)
    host = url.split("/")[2]
    aba = None
    for a in R._alvos():
        if a.get("type") == "page" and host in a.get("url", ""):
            aba = R.Aba(a)
            break
    aba = aba or R.Aba(R._janela(url))
    # espera a pagina do site carregar de verdade (antes disso o fetch da busca falha)
    if not aba.esperar(f"location.host.includes({json.dumps(host.replace('www.', ''))}) && document.readyState=='complete'", 60):
        aba.cmd("Page.navigate", url=url)
        aba.esperar(f"location.host.includes({json.dumps(host.replace('www.', ''))}) && document.readyState=='complete'", 60)
    return aba


_JS_BARRADO = "/just a moment|um momento|attention required|access denied/i.test(document.title)"


def _janela_estado(tid, estado):
    try:
        jan = R._cmd_browser("Browser.getWindowForTarget", targetId=tid)["windowId"]
        R._cmd_browser("Browser.setWindowBounds", windowId=jan, bounds={"windowState": estado})
    except Exception:
        pass


def _aba_oculta(url, avisar=lambda p, m: None):
    """15/12/2026, usuario: o Pexels trabalha minimizado, como o Studio; a pessoa via uma pagina parada e fechava.
    A janela so aparece se o site pedir alguma acao (bloqueio ou verificacao)."""
    import login_site
    import studio_dicas as S
    if not R._vivo():
        R.abrir("about:blank")
        S._minimizar_todas()
    tid = R._cmd_browser("Target.createTarget", url="about:blank", newWindow=True, background=True)["targetId"]
    _janela_estado(tid, "minimized")
    aba = R.Aba(next(a for a in R._alvos() if a.get("id") == tid))
    aba.cmd("Emulation.setDeviceMetricsOverride", width=1366, height=900, deviceScaleFactor=1, mobile=False)
    aba.cmd("Page.navigate", url=url)
    host = url.split("/")[2].replace("www.", "")
    pronta = f"location.host.includes({json.dumps(host)}) && document.readyState=='complete'"
    aba.esperar(pronta, 60)
    time.sleep(3)
    if aba.js(_JS_BARRADO):
        with login_site.pedido("Pexels", tid):
            aba.cmd("Emulation.clearDeviceMetricsOverride")
            _janela_estado(tid, "normal")
            avisar(3, "O Pexels pediu uma verificação: resolva na janela que abriu. Depois continuo sozinho…")
            aba.esperar(f"{pronta} && !({_JS_BARRADO})", 600)
        _janela_estado(tid, "minimized")
    return aba


def primeiro_uso(site, avisar=lambda p, m: None):
    """1o uso do site: abre a pagina na janela do robo e avisa para fazer login (uma vez). Devolve True se avisou agora."""
    if site == "pexels":  # nao precisa de login: nada de abrir janela
        return False
    s = _sites()
    if (s.get(site) or {}).get("avisado"):
        return False
    R.abrir(SITES[site])
    try:
        R._cmd_browser("Target.createTarget", url=SITES[site])
    except Exception:
        pass
    avisar(3, f"1º uso do {'Pexels' if site == 'pexels' else 'Google Flow'}: abri a página na janela do robô. "
              "Faça login uma vez nela (fica guardado)." + (" O robô espera o login e segue sozinho." if site == "flow"
                                                             else " O Pexels baixa mesmo sem login: o robô já segue."))
    s[site] = {"avisado": time.strftime("%d/%m/%Y %H:%M")}
    canais.gravar_json(_SITES_ARQ, s)
    return True


# ---------------- o que procurar em cada cena ----------------
def palavras_de_busca(cena):
    """'busca' da cena (a IA ja escreve) ou as 3-4 primeiras palavras fortes do prompt em ingles."""
    b = (cena.get("busca") or "").strip()
    if b:
        return b
    ws = [w for w in re.findall(r"[a-zA-Z]+", (cena.get("prompt") or "").lower()) if w not in _PARADAS and len(w) > 2]
    return " ".join(list(dict.fromkeys(ws))[:4]) or "nature landscape"


def termos_de_busca(cena):
    """Ate 3 buscas por cena, sem repetir: a 'busca' da IA, as palavras fortes do prompt e as 2 primeiras da busca
    (mais aberta). Sem lacuna (07/12/2026): so pula a cena se nenhuma der certo."""
    b = palavras_de_busca(cena)
    ws = [w for w in re.findall(r"[a-zA-Z]+", (cena.get("prompt") or "").lower()) if w not in _PARADAS and len(w) > 2]
    out = [b, " ".join(list(dict.fromkeys(ws))[:3]), " ".join(b.split()[:2])]
    return [t for k, t in enumerate(out) if t and t not in out[:k]]


# ---------------- escolher a que encaixa e da contraste (usuario, 06/12/2026) ----------------
def _cor_media(url):
    """Cor media e brilho de uma miniatura (150 px, baixa rapido). None se falhar."""
    try:
        from PIL import Image
        import io
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=15) as r:
            im = Image.open(io.BytesIO(r.read())).convert("RGB").resize((16, 9))
        px = list(im.getdata())
        return tuple(sum(p[k] for p in px) / len(px) for k in range(3))
    except Exception:
        return None


def _brilho(c):
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]


def nota_contraste(cor, anterior):
    """0..1: quanto a cena muda de cor/luz em relacao a anterior. Escura demais (cena triste) perde pontos."""
    if not cor:
        return 0.3
    n = 0.5 if not anterior else min(1.0, (sum((a - b) ** 2 for a, b in zip(cor, anterior)) ** 0.5) / 160)
    return n * (0.4 if _brilho(cor) < 45 else 1.0)


PEDIDO_OLHAR = """Você escolhe as cenas de um vídeo do YouTube. Tema do vídeo: "{tema}".
Esta é a cena {n}, na fase "{fase}" do vídeo. Trecho da letra que ela acompanha: "{trecho}".
O que se quer na cena: {prompt}
Contraste pedido em relação à cena anterior: {contraste}
Cena anterior: {anterior}
Abaixo estão {k} opções (na ordem: opção 0, opção 1...). Escolha a que MELHOR encaixa no tema, na fase e no trecho
E que dá contraste com a cena anterior. Recuse opção com texto, logo, marca d'água, cena triste/escura, ou que fuja do
tema. Responda SÓ em JSON: {{"escolha": número da opção ou -1 se nenhuma serve, "descricao": "o que aparece na
escolhida, em 1 frase", "motivo": "por que encaixa"}}"""


def escolher_candidato(cands, anterior, cor_de=_cor_media, olhar=6, cena=None, tema="", desc_anterior="", juiz=None):
    """Escolha 100% inteligente (usuario, 06/12/2026):
    1) entre os primeiros resultados da busca (os que mais encaixam no tema), ordena pelo CONTRASTE de cor/luz com a
       cena anterior (escura demais perde pontos);
    2) a IA (seletor "Escolher as cenas", padrao Gemini gratis) OLHA as 4 melhores e escolhe a que encaixa no tema,
       na fase do video e no trecho, com contraste. Sem IA (sem chave/limite do dia): fica a de mais contraste."""
    notas = []
    for pos, x in enumerate(cands[:olhar]):
        cor = cor_de(x["mini"]) if x.get("mini") else None
        x["cor"] = cor
        notas.append((nota_contraste(cor, anterior) + 0.15 * (1 - pos / olhar), x))
    notas.sort(key=lambda t: -t[0])
    top = [x for _, x in notas[:4]]
    if not top:
        return None
    if juiz is None:
        import ia
        juiz = ia.olhar_json
    c = cena or {}
    try:
        r = juiz([{"type": "text", "text": PEDIDO_OLHAR.format(
            tema=tema, n=c.get("n", "?"), fase=c.get("fase", "—"), trecho=c.get("trecho", "—"), prompt=c.get("prompt", "—"),
            contraste=c.get("contraste", "mudar plano, luz ou cor"), anterior=desc_anterior or "(é a primeira)", k=len(top))}]
            + [{"type": "image_url", "image_url": {"url": x["mini"]}} for x in top]) or {}
        i = int(r.get("escolha", 0))
        if i == -1:
            return None
        if 0 <= i < len(top):
            top[i]["descricao"], top[i]["motivo"] = r.get("descricao", ""), r.get("motivo", "")
            return top[i]
    except Exception:
        pass
    return top[0]


def lista_de_cenas(canal, tid, chat_json=None):
    """Cenas do tema (03_Cenas\\cenas.json). Sem lista: o app gera com a IA de texto (gratis) — sem lacuna."""
    pasta, _ = producao.pasta_tema(canal, tid)
    g = producao._ler(pasta, "cenas")
    if not g.get("cenas"):
        if chat_json is None:
            import ia
            chat_json = ia.chat_json
        g = producao.gerar(canal, tid, "cenas", chat_json)
    return g.get("cenas") or []


# ---------------- Pexels ----------------
_JS_BUSCA = r"""(async()=>{const r=await fetch(%s);if(!r.ok)return {erro:r.status};const d=new DOMParser().parseFromString(await r.text(),'text/html');
return [...d.querySelectorAll('article')].map(a=>{const ar=parseFloat(((a.getAttribute('style')||'').match(/--aspect-ratio:([0-9.]+)/)||[])[1]||0);
const ls=[...a.querySelectorAll('a')].map(x=>x.getAttribute('href')||'');const pg=ls.find(h=>/\/(video|foto|photo)\//.test(h))||'';
const id=(pg.match(/-(\d+)\/?$/)||[])[1];const dl=ls.find(h=>/download|images\.pexels\.com/.test(h))||'';const im=a.querySelector('img');
const mini=im?(im.getAttribute('src')||'').replace(/w=\d+/,'w=300'):'';const alt=im?(im.getAttribute('alt')||''):'';return {id,ar,dl,pg,mini,alt}}).filter(x=>x.id)})()"""
# Full HD de verdade (o link "download" entrega o 4K, ate 400 MB por cena): le as versoes na pagina do video e fica com
# 1920x1080 (ou a menor com 1920+ de largura); sem pagina, cai no link de download.
_JS_ARQ = r"""(async()=>{const id=%s;try{const h=await (await fetch('https://www.pexels.com/pt-br/video/'+id+'/')).text();
const re=new RegExp('https://videos\\.pexels\\.com/video-files/'+id+'/[^"\'\\\\ ]+?\\.mp4','g');
const vs=[...new Set(h.match(re)||[])].map(u=>{const m=u.match(/_(\d{3,4})_(\d{3,4})_\d+fps/);return {u,w:m?+m[1]:0,h:m?+m[2]:0}}).filter(v=>v.w>v.h&&v.w>=1920);
vs.sort((a,b)=>a.w-b.w);if(vs.length)return vs[0].u}catch(e){}
const c=new AbortController();const r=await fetch('https://www.pexels.com/pt-br/download/video/'+id+'/',{signal:c.signal});const u=r.url;c.abort();return u})()"""


def _baixar(url, destino):
    tmp = destino + ".parte"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=120) as r, \
            open(tmp, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    os.replace(tmp, destino)


PEDIDO_PEXELS = ("Você confere uma cena de fundo baixada do Pexels para um vídeo do YouTube. Tema do vídeo: \"{tema}\". "
                 "A cena deve mostrar: {prompt}. As imagens são quadros do começo, meio e fim do MESMO clipe (ou a foto). "
                 "REPROVE se em qualquer quadro houver: parte do corpo cortada ou só um torso/rosto de perto sem relação com o tema; "
                 "pessoa deformada; texto, logo ou marca d'água; tela de agradecimento; fundo liso sem paisagem; "
                 "faixas pretas/brancas; colagem de fotos; ou se NÃO combina com o tema. "
                 'Responda só JSON: {{"aprovada": true}} ou {{"aprovada": false, "motivo": "curto, em português"}}.')


def _quadros(arq, k=3):
    """Caminhos de k quadros (15%, 50%, 85%) de um video, em arquivos temporarios; foto = ela mesma."""
    if arq.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
        return [arq], []
    import motor
    import subprocess
    import base
    m = motor.medir(arq)
    dur = float(m.get("dur") or m.get("duracao") or m.get("d") or 0) or 6.0
    tmp, saidas = tempfile.mkdtemp(prefix="pexq_"), []
    for j, f in enumerate((0.15, 0.5, 0.85)[:k]):
        s = os.path.join(tmp, f"q{j}.jpg")
        subprocess.run([base.FFMPEG, "-v", "error", "-y", "-ss", f"{dur * f:.2f}", "-i", arq, "-frames:v", "1", "-vf", "scale=640:-2", s],
                       creationflags=0x08000000, timeout=60)
        if os.path.exists(s):
            saidas.append(s)
    return saidas, [tmp]


def conferir_cena_pexels(arq, cena, tema, olhar=None):
    """(True, "") se a cena baixada (foto ou video) serve; (False, motivo) se nao.
    Sem IA ou sem quadros: aprova (a conferencia final da montagem ainda olha)."""
    lixo = []
    try:
        import enquadrar
        bom, motivo = enquadrar.servivel(arq)  # enquadramento da cena, na hora do download
        if not bom:
            return False, motivo
        import simulacao  # IA olha a cena SIMULADA no video (recorte + legenda falsa), nos formatos que o tema usa
        pede = (cena or {}).get("prompt") or (cena or {}).get("trecho") or ""
        for fmt in ("16:9", "9:16"):
            ok, m = simulacao.verdito(arq, fmt, tema, pede, olhar if fmt == "16:9" else (lambda c: {"aprovada": True}))  # IA no 16:9; o 9:16 passa so pelos testes locais
            if not ok:
                return False, f"{m} (no formato {fmt})"
        return True, ""
    except Exception:
        return True, ""
    finally:
        for d in lixo:
            shutil.rmtree(d, ignore_errors=True)


def pexels(canal, tid, cenas, destino, tipo="video", avisar=lambda p, m: None, aba=None, baixar=None, medir=None,
           tema="", juiz=None, cor_de=None):
    """Uma foto/video do Pexels por cena, na ordem, sem repetir no canal. Cada cena e escolhida pelo tema, pela fase
    do video e pelo trecho, com contraste com a cena anterior (escolher_candidato). Devolve os arquivos baixados."""
    import motor
    baixar, medir = baixar or _baixar, medir or motor.medir
    fechar = aba is None
    aba = aba or _aba_oculta(SITES["pexels"], avisar)
    ja = set(usadas(canal).get("pexels", {}))
    feitos, n, cor_ant, desc_ant, escolhas = [], len(cenas), None, "", []
    try:
        for i, c in enumerate(cenas, 1):
            ok, tentados = False, []
            for termo in termos_de_busca(c):  # sem lacuna (07/12/2026): nada na 1a busca -> tenta outras palavras
                tentados.append(termo)
                avisar(10 + int(85 * (i - 1) / max(1, n)), f"Pexels: cena {i} de {n} ({c.get('fase') or 'cena'}) — procurando \"{termo}\"…")
                slug = re.sub(r"[^a-z0-9]+", "-", termo.lower()).strip("-")
                url = f"https://www.pexels.com/pt-br/procurar/{'videos/' if tipo == 'video' else ''}{slug}/?orientation=landscape"
                achados = aba.js(_JS_BUSCA % json.dumps(url)) or []
                if isinstance(achados, dict):
                    raise ErroCenas(f"O Pexels recusou a busca ({achados.get('erro')}). Confira a janela do robô.")
                livres = [x for x in achados if x["id"] not in ja and x.get("ar", 0) >= 1.3]  # nunca repetir; so deitada
                for _ in range(5):  # a escolhida falhou (baixa resolucao etc.): escolhe de novo entre as que sobraram
                    x = escolher_candidato(livres, cor_ant, cor_de or _cor_media, cena={**c, "n": i}, tema=tema,
                                           desc_anterior=desc_ant, juiz=juiz)
                    if not x:
                        break
                    livres.remove(x)
                    arq = os.path.join(destino, f"cena_{i:02d}_pexels_{x['id']}{'.mp4' if tipo == 'video' else '.jpg'}")
                    try:
                        if tipo == "video":
                            final = aba.js(_JS_ARQ % json.dumps(str(x["id"])))
                        else:
                            final = x["dl"] if x["dl"].startswith("http") else f"https://images.pexels.com/photos/{x['id']}/pexels-photo-{x['id']}.jpeg"
                        baixar(final, arq)
                        m = medir(arq)
                        if (m.get("w") or 0) < 1920 or (m.get("h") or 0) >= (m.get("w") or 0):  # Full HD deitada
                            os.remove(arq)
                            ja.add(x["id"])
                            continue
                    except Exception:
                        if os.path.exists(arq):
                            os.remove(arq)
                        continue
                    ok_cena, motivo = conferir_cena_pexels(arq, {**c, "n": i}, tema, olhar=juiz)  # conferida AO BAIXAR
                    if not ok_cena:
                        os.remove(arq)  # reprovada: busca outra para substituir e o processo continua
                        ja.add(x["id"])
                        _marcar_usada(canal, x["id"], tid)
                        diario.anotar(f"Cenas: Pexels cena {i} reprovada ao baixar ({motivo}); procurando outra para substituir.", tid)
                        avisar(10 + int(85 * (i - 1) / max(1, n)), f"Pexels: cena {i} reprovada ({motivo}); procurando outra…")
                        continue
                    ja.add(x["id"])
                    _marcar_usada(canal, x["id"], tid)
                    feitos.append(arq)
                    cor_ant, desc_ant = x.get("cor") or cor_ant, x.get("descricao") or x.get("alt") or termo
                    escolhas.append({"cena": i, "fase": c.get("fase"), "arquivo": os.path.basename(arq), "busca": termo,
                                     "descricao": x.get("descricao") or x.get("alt"), "motivo": x.get("motivo", "")})
                    ok = True
                    break
                if ok:
                    break
            if not ok:
                avisar(10 + int(85 * i / max(1, n)), f"Pexels: nada novo que encaixe na cena {i} (buscas: {', '.join(tentados)}); segue a próxima.")
    finally:
        if fechar:
            aba.fechar()
        if escolhas:  # por que cada cena foi escolhida (fica no tema, para conferir)
            canais.gravar_json(os.path.join(destino, "cenas_escolhidas.json"), {"escolhas": escolhas, "em": time.strftime("%d/%m/%Y %H:%M")})
    return feitos

# ---------------- Google Flow ----------------
_JS_CLICAR = r"""(()=>{const alvos=%s.map(t=>t.toLowerCase());const els=[...document.querySelectorAll('button,[role=button],[role=menuitem],a,li')];
for(const t of alvos){const e=els.find(e=>{const s=((e.innerText||'')+' '+(e.getAttribute('aria-label')||'')).trim().toLowerCase();const l=s.split('\n').map(x=>x.trim()).filter(Boolean);return s && (s==t||s.startsWith(t)||l.includes(t)||l[l.length-1]==t)&&(e.getClientRects().length>0)});
if(e){const b=e.getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2,t}}}return null})()"""
_JS_MENU = r"""(()=>{const bs=[...document.querySelectorAll('button,[role=button]')].filter(e=>(e.getClientRects().length>0)&&/mais|more|opç|option|more_vert/i.test((e.getAttribute('aria-label')||'')+(e.innerText||'')));
bs.sort((a,b)=>(a.getBoundingClientRect().y-b.getBoundingClientRect().y)||(b.getBoundingClientRect().x-a.getBoundingClientRect().x));
const e=bs.find(e=>e.getBoundingClientRect().y<120);if(!e)return null;const b=e.getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2}})()"""
_JS_LOGIN = r"""(location.host.includes('accounts.google')||/fazer login|sign in|entrar com o google/i.test((document.body&&document.body.innerText||'').slice(0,3000)))"""
_JS_CAIXA = r"""(()=>{const e=[...document.querySelectorAll('textarea,[contenteditable=true]')].find(e=>(e.getClientRects().length>0));if(!e)return null;e.focus();const b=e.getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2}})()"""
_JS_VAZIO = r"""/comece a criar|start creating|get started/i.test(document.body.innerText||'')"""
# 13/12/2026: o Flow so mantem na pagina as imagens VISIVEIS (13 de 24): a contagem parava em 13 e o robo esperava ate 15 min
# com tudo pronto. Esta rola a lista inteira e soma as imagens diferentes; volta para onde estava.
_JS_IMGS_TODAS = r"""(async()=>{let g=null; const s=new Set(), rola=e=>/(auto|scroll)/.test(getComputedStyle(e).overflowY)&&e.scrollHeight>e.clientHeight+50;
 const dona=i=>{let e=i.parentElement; while(e&&e!==document.documentElement&&!rola(e)) e=e.parentElement; return e};
 const ve=()=>[...document.querySelectorAll('img')].filter(i=>(!g||dona(i)===g)&&i.naturalWidth>=512&&i.getBoundingClientRect().width>80).forEach(i=>s.add(i.currentSrc||i.src));
 const es=[...document.querySelectorAll('*')].filter(e=>e.scrollHeight>e.clientHeight+50&&e.clientHeight>200&&e.querySelector('img')&&(e===document.scrollingElement||/(auto|scroll)/.test(getComputedStyle(e).overflowY)));
 const q=e=>[...e.querySelectorAll('img')].filter(i=>i.naturalWidth>=512&&dona(i)===e).length; es.sort((a,b)=>q(b)-q(a)); g=es[0]||null; ve(); for(const e of es.slice(0,1)){const y=e.scrollTop, passo=Math.max(200,e.clientHeight*0.6); for(let p=0,k=0;k<40&&p<e.scrollHeight;p+=passo,k++){e.scrollTop=p; await new Promise(r=>setTimeout(r,400)); ve()} e.scrollTop=y}
 return s.size})()"""
_JS_IMGS = r"""[...document.querySelectorAll('img')].filter(i=>i.naturalWidth>=512&&i.getBoundingClientRect().width>80).length"""


def _clique(aba, p):
    # o Flow so aceita o clique com o mouse passando por cima antes (hover), como uma pessoa
    aba.cmd("Input.dispatchMouseEvent", type="mouseMoved", x=p["x"], y=p["y"])
    time.sleep(0.4)
    for t in ("mousePressed", "mouseReleased"):
        aba.cmd("Input.dispatchMouseEvent", type=t, x=p["x"], y=p["y"], button="left", clickCount=1)


def _clicar(aba, textos, espera=30):
    p = aba.esperar(_JS_CLICAR % json.dumps(textos), espera)
    if not p:
        return False
    _clique(aba, p)
    return True


def _parecido(nome, prompt):
    a = set(re.findall(r"[a-z]{3,}", nome.lower())) - _PARADAS
    b = set(re.findall(r"[a-z]{3,}", (prompt or "").lower())) - _PARADAS
    return len(a & b) / (len(a) or 1)


_JS_TEXTO = r"""[...document.querySelectorAll('textarea,[contenteditable=true]')].filter(e=>e.getClientRects().length).map(e=>(e.value||e.innerText||'').trim().length)[0]||0"""


def pedido_flow(lote, base_n=0):
    """Um pedido curto: as restricoes (iguais em todas as cenas) vao UMA vez so, nao repetidas em cada prompt."""
    nunca = ""
    partes = []
    for j, c in enumerate(lote):
        texto = c.get("prompt", "")
        if "Never include: " in texto:
            nunca = texto.split("Never include: ")[-1]
        partes.append(f"Cena {base_n + j + 1:02d}: {texto.split(' 16:9. No text')[0].strip()}")
    cab = f"Gere {len(lote)} imagens 16:9, uma por cena, sem texto, letras ou marca d'água."
    if nunca:
        cab += f" Nunca incluir: {nunca}."
    return cab + " " + " ".join(partes)


def aviso_limite(texto):
    """Devolve a frase do Flow sobre limite de imagens esgotado, ou "" (10/12/2026)."""
    m = re.search(r"[^\n.]*(restam apenas \d+ imagens?|atingiu (o |seu )?limite|only \d+ images? (left|remaining)|reached your [^\n.]*limit)[^\n]*",
                  texto or "", re.I)
    return " ".join(m.group(0).split())[:300] if m else ""


def _conferir_limite(aba):
    """O aviso fica na conversa do projeto, que as vezes esta recolhida: abre o painel e le."""
    try:
        texto = aba.js("document.body.innerText") or ""
        if not aviso_limite(texto):
            _clicar(aba, ["right_panel_open"], 3)
            time.sleep(3)
            texto = aba.js("document.body.innerText") or ""
    except Exception:
        return
    frase = aviso_limite(texto)
    if frase:
        raise ErroCenas("Acabou o limite de imagens do Flow. O Flow avisou: " + frase +
                        " Continue a fila depois que o limite renovar.")


# REGRA do usuario (10/12/2026): no Flow usar SEMPRE o Nano Banana 2 Lite, nunca outro (os outros estouram o limite do dia)
MODELO_FLOW = "Nano Banana 2 Lite"
_JS_POS = r"""(()=>{const e=(%s); if(!e)return null; e.scrollIntoView({block:'center'}); const r=e.getBoundingClientRect(); return {x:r.left+r.width/2,y:r.top+r.height/2}})()"""
_JS_ENGRENAGEM = r"""[...document.querySelectorAll('button')].filter(b=>/settings_2/.test(b.innerText||'')&&b.getClientRects().length&&b.getBoundingClientRect().top>60).pop()"""
_JS_PADRAO = r"""[...document.querySelectorAll('button,[role=button],a')].filter(b=>/Padr(ões|oes) de imagem|Image defaults/i.test(b.innerText||''))[0]"""
_JS_LITE = r"""[...document.querySelectorAll('label,[role=radio],mat-radio-button,button,li,div,span')].filter(b=>b.getClientRects().length&&/^\W*Nano Banana 2 Lite$/.test((b.innerText||'').trim())).pop()"""
_JS_X1 = r"""[...document.querySelectorAll('[role=radio],button,label')].filter(b=>b.getClientRects().length&&/^(x1|1x)$/i.test((b.innerText||'').trim())).pop()"""


def padrao_certo(resumo):
    """Modelo Lite E uma imagem so por pedido (regra do usuario, 10/12/2026)."""
    return MODELO_FLOW in (resumo or "") and bool(re.search(r"\b1 (saída|saida|output)\b", resumo or "", re.I))


_JS_RESUMO = r"""((document.body.innerText||'').match(/(Padr(ões|oes) de imagem|Image defaults)\s*\n[^\n]*/i)||[''])[0]"""


def marcar_lite(aba):
    """Marca o modelo Lite no projeto aberto e CONFERE; se nao conseguir, para antes de enviar o pedido."""
    def clicar(js, espera=8):
        p = aba.esperar(_JS_POS % js, espera, 0.5)
        if p:
            _clique(aba, p)
            time.sleep(2)
        return bool(p)
    erro = ErroCenas(f"Não consegui marcar o modelo {MODELO_FLOW} com 1 imagem no Flow. Não enviei o pedido para não gastar outro modelo.")
    if not aba.esperar(_JS_CAIXA, 60, 0.3):
        raise erro
    for _ in range(3):  # so segue quando o painel de configuracoes mostrar o modelo
        if aba.js(_JS_RESUMO):
            break
        if not clicar(_JS_ENGRENAGEM, 8):  # engrenagem escondida pela conversa aberta
            _clicar(aba, ["right_panel_close"], 5)
            time.sleep(2)
            continue
        aba.esperar(_JS_RESUMO, 8, 0.5)
    if not aba.js(_JS_RESUMO):
        raise erro
    if not padrao_certo(aba.js(_JS_RESUMO)):  # mesmo que a pessoa tenha mudado, volta ao padrao
        if not (clicar(_JS_PADRAO) and clicar(_JS_LITE) and clicar(_JS_X1)):
            raise erro
        _clicar(aba, ["arrow_back"], 5)
        time.sleep(2)
        if not padrao_certo(aba.js(_JS_RESUMO)):
            raise erro
    _clicar(aba, ["arrow_back"], 5)  # sai das configuracoes e volta para a caixa
    if not aba.esperar(_JS_CAIXA, 15, 0.5):
        raise ErroCenas("Marquei o modelo no Flow, mas a caixa de pedido não voltou. Não enviei o pedido.")


def por_pedido(aba, pedido, enviar=True, avisar=lambda p, m: None, pct=10):
    """Escreve o pedido na caixa do Flow, CONFERE que entrou, envia e CONFERE que saiu (antes esperava 15 min a toa)."""
    for _ in range(3):
        avisar(pct, "Flow: projeto novo aberto; esperando a caixa de texto…")
        p = aba.esperar(_JS_CAIXA, 60, 0.3)
        if not p:
            raise ErroCenas("Não achei a caixa \"O que você quer criar?\" no Flow.")
        time.sleep(1.2)  # projeto novo: a caixa aparece antes de aceitar o texto (antes 3 s; o laco confere e repete)
        _clique(aba, p)
        time.sleep(0.5)
        avisar(pct, "Flow: escrevendo o pedido na caixa…")
        aba.cmd("Input.insertText", text=pedido)
        time.sleep(3)  # regra de 21/11: esperar um pouco antes de enviar
        if (aba.js(_JS_TEXTO) or 0) > len(pedido) * 0.9:
            break
    else:
        raise ErroCenas("O Flow não aceitou o texto do pedido. Confira a janela do robô.")
    if not enviar:
        return
    for t in ("keyDown", "keyUp"):
        aba.cmd("Input.dispatchKeyEvent", type=t, key="Enter", code="Enter", windowsVirtualKeyCode=13)
    time.sleep(4)
    avisar(pct, "Flow: Enter apertado; conferindo se o pedido saiu da caixa…")
    if (aba.js(_JS_TEXTO) or 0) > len(pedido) * 0.5:  # o Enter nao enviou: clica na seta
        _clicar(aba, ["arrow_forward"], 5)
        time.sleep(4)
        if (aba.js(_JS_TEXTO) or 0) > len(pedido) * 0.5:
            raise ErroCenas("O pedido ficou escrito na caixa e não foi enviado. Clique na seta na janela do robô.")
    avisar(pct, "Flow: pedido enviado; o Flow está gerando…")


def flow(canal, tid, cenas, destino, avisar=lambda p, m: None, base0=0):
    """Gera as cenas no Flow em lotes de ate 24, baixa o projeto inteiro (ZIP) e renomeia Cena01_..."""
    # 09/12/2026: cada mensagem de andamento vai com a HORA para 03_Cenas\flow_tempos.log (mostra onde o tempo se perde)
    _avisar0 = avisar
    _arq_t = os.path.join(destino, "flow_tempos.log")
    def avisar(p, m):
        try:
            with open(_arq_t, "a", encoding="utf-8") as fh:
                fh.write(time.strftime("%H:%M:%S ") + str(m) + chr(10))
        except Exception:
            pass
        _avisar0(p, m)
    avisar(1, "---- Flow: começou")
    aba = _aba(SITES["flow"])
    baixa = tempfile.mkdtemp(prefix="flow_")
    R._cmd_browser("Browser.setDownloadBehavior", behavior="allow", downloadPath=os.path.join(os.path.expanduser("~"), "Downloads"), eventsEnabled=False)  # vale para o navegador inteiro: a Suno pode estar baixando junto
    feitos = []
    try:
        aba.cmd("Page.navigate", url=SITES["flow"])
        time.sleep(4)
        if aba.esperar(_JS_LOGIN, 5):  # sem login: pede na hora, espera a pessoa entrar e segue sozinho
            import login_site
            login_site.garantir(aba, "flow", _JS_LOGIN, SITES["flow"], avisar)
        lotes = [cenas[i:i + MAX_FLOW] for i in range(0, len(cenas), MAX_FLOW)]
        reg = os.path.join(destino, "flow_lotes.json")
        salvos = canais.ler_json(reg) or {}
        nl = len(lotes)

        def enviar(k, lote, base_n, pedido):
            """Abre um projeto NOVO, escreve o pedido e envia; guarda o endereco e SAI (nao espera as imagens)."""
            for _ in range(4):  # sempre sai para a pagina inicial: dentro de um projeto nao existe "Novo projeto"
                avisar(10 + int(40 * k / nl), f"Flow: lote {k + 1} de {nl} — abrindo a página inicial e clicando em Novo projeto…")
                aba.cmd("Page.navigate", url=SITES["flow"])
                aba.esperar("document.readyState=='complete'", 20, 0.3)
                with R.FOCO:
                    aba.cmd("Page.bringToFront")  # aba do robo na frente: em segundo plano o Flow ignora o clique
                    clicou = _clicar(aba, ["Novo projeto", "New project"], 120)
                if clicou and aba.esperar("location.pathname.includes('/project/')", 30):
                    break  # clicou e nao abriu: volta ao inicio e tenta de novo
            else:
                raise ErroCenas("Não consegui abrir um projeto novo no Flow em 4 tentativas. Confira a janela do robô.")
            avisar(10 + int(40 * k / nl), f"Flow: marcando o modelo {MODELO_FLOW}…")
            marcar_lite(aba)
            por_pedido(aba, pedido, avisar=avisar, pct=10 + int(40 * k / nl))
            salvos[str(base_n)] = {"url": aba.js("location.href"), "pedido": pedido}
            canais.gravar_json(reg, salvos)

        # FASE 1 (pedido do usuario 09/12/2026: dinamico): envia TODOS os lotes um atras do outro, cada um num projeto novo,
        # sem esperar as imagens do anterior; o Flow gera os lotes ao mesmo tempo
        recem = set()

        def resolvido(base_n, lote):
            """Lote que ja veio (inteiro, ou faltando ate 3 cenas) numa vez anterior: nao gera de novo; a cena que faltar sai sozinha
            em completar(). 14/12/2026: faltava 1 de 24 e o lote inteiro veio em dobro."""
            tem = {_cena_n(f) for f in os.listdir(destino) if re.match(r"Cena\d+_", f)} & set(range(base_n + 1, base_n + len(lote) + 1))
            return len(tem) >= len(lote) or (0 < len(lote) - len(tem) <= 3 and len(tem) > 0 and not salvos.get(str(base_n)))
        prontos = {k for k, lote in enumerate(lotes) if resolvido(base0 + k * MAX_FLOW, lote)}
        for k, lote in enumerate(lotes):
            if k in prontos:
                continue
            base_n = base0 + k * MAX_FLOW
            pedido = pedido_flow(lote, base_n)
            if (salvos.get(str(base_n)) or {}).get("pedido") != pedido:
                enviar(k, lote, base_n, pedido)
                recem.add(k)
        # FASE 2: volta em cada projeto, espera as imagens e baixa o ZIP
        for k, lote in enumerate(lotes):
            base_n = base0 + k * MAX_FLOW
            pedido = pedido_flow(lote, base_n)
            ja_tem = [f for f in os.listdir(destino) if (re.match(r"Cena(\d+)_", f) or [0, 0])[0] and base_n < _cena_n(f) <= base_n + len(lote)]
            if k in prontos or len(ja_tem) >= len(lote):  # lote ja baixado numa tentativa anterior: nao baixa de novo
                avisar(50 + int(45 * k / nl), f"Flow: lote {k + 1} de {nl} já está em 03_Cenas; pulando.")
                feitos += [os.path.join(destino, f) for f in ja_tem]
                continue
            for tentativa in range(2):
                aba.cmd("Page.navigate", url=salvos[str(base_n)]["url"])
                aba.esperar("document.readyState=='complete'", 20, 0.5)
                rolou, maior = 0.0, 0
                inicio, fim, ultimo, desde, n, tentou, vazio = time.time(), time.time() + (900 if k in recem else 180), -1, time.time(), 0, False, False
                while time.time() < fim:
                    try:
                        n = aba.js(_JS_IMGS) or 0
                        vz = bool(aba.js(_JS_VAZIO))
                        # parou de crescer: confere rolando a lista (so aparecem na pagina as que cabem na tela)
                        if 0 < n < len(lote) and time.time() - desde >= 10 and time.time() - rolou >= 15:
                            visto = min(len(lote), aba.js(_JS_IMGS_TODAS) or 0)
                            rolou = time.time()
                            maior = max(maior, visto)
                        n = maior = max(n, maior)
                    except Exception:
                        n, vz = 0, False
                    avisar(50 + int(45 * k / nl), f"Flow: lote {k + 1} de {nl} — {n} de {len(lote)} imagens…")
                    if n >= len(lote):
                        break
                    if n == 0 and vz and time.time() - inicio >= 20:   # projeto VAZIO: o pedido nao tinha saido
                        vazio = True
                        break
                    if n != ultimo:
                        ultimo, desde = n, time.time()
                    elif k not in recem and n > 0 and time.time() - desde >= 15:
                        break   # lote de uma execucao anterior: baixa o que houver
                    elif k in recem and n >= 0.8 * len(lote) and time.time() - desde >= 90:
                        avisar(50 + int(45 * k / nl), f"Flow: {n} de {len(lote)} prontas e as outras não vêm: baixando estas e gerando só as que faltam…")
                        break   # 13/12/2026: ficava ate 15 min esperando 2 imagens que o Flow nao fez
                    if k in recem and not tentou and _clicar(aba, ["Tentar de novo", "Try again"], 1):
                        tentou = True
                    time.sleep(2)
                else:
                    if n == 0:
                        vazio = True
                if n == 0:
                    try:
                        _conferir_limite(aba)  # sem imagem: pode ser limite, e ai criar outro projeto nao adianta
                    except ErroCenas:
                        salvos.pop(str(base_n), None)  # na proxima vez abre projeto novo, nao volta ao do aviso
                        canais.gravar_json(reg, salvos)
                        raise
                if vazio and tentativa == 0:
                    avisar(50 + int(45 * k / nl), f"Flow: o projeto do lote {k + 1} está vazio; enviando de novo…")
                    enviar(k, lote, base_n, pedido)
                    recem.add(k)
                    continue
                break
            if n == 0:
                raise ErroCenas(f"O Flow não gerou imagens do lote {k + 1}. Confira a janela do robô.")
            avisar(50 + int(45 * (k + 0.9) / nl), f"Flow: baixando o projeto inteiro (lote {k + 1})…")
            zipf = _baixar_zip(aba, baixa, k)
            feitos += _extrair_flow(zipf, lote, base_n, destino)
            os.remove(zipf)  # V39: o ZIP do Flow e apagado depois de conferir
        if os.path.exists(reg):  # tudo baixado: o proximo clique gera imagens novas
            os.remove(reg)
    finally:
        aba.fechar()
        shutil.rmtree(baixa, ignore_errors=True)
    return feitos


def _baixar_zip(aba, baixa, k=0):
    """Menu (tres pontinhos do canto direito) -> Baixar projeto; espera o ZIP em `baixa` ou em Downloads."""
    pastas_zip = [baixa, os.path.join(os.path.expanduser("~"), "Downloads")]  # o Flow ignora a pasta pedida e salva em Downloads
    desde = time.time() - 2
    for _ in range(3):
        if R._dividido():
            with R.FOCO:
                aba.cmd("Page.bringToFront")
        _esc(aba)  # fecha menu que ficou aberto (senao o clique so fecha o menu)
        time.sleep(1)
        menu = aba.esperar(_JS_MENU, 20)
        if not menu:
            raise ErroCenas("Não achei o menu (três pontinhos do canto superior direito) do Flow.")
        _clique(aba, menu)
        time.sleep(1.5)  # o menu abre com animacao: clicar antes de parar erra o item
        if _clicar(aba, ["Baixar projeto", "Download project"], 10):
            break
    else:
        raise ErroCenas("Não achei \"Baixar projeto\" no menu do Flow.")
    time.sleep(2)  # a janela "Baixar o projeto?" tambem abre com animacao
    # janela "Baixar o projeto?" (Cancelar | Baixar): so o botao de texto exato dentro da janela, senao clica de novo no menu
    ok = aba.esperar(r"""(()=>{const d=[...document.querySelectorAll('[role=dialog],[role=alertdialog],mat-dialog-container')].filter(e=>e.getClientRects().length>0);
for(const j of d){const b=[...j.querySelectorAll('button')].find(e=>/^(baixar|download)$/i.test((e.innerText||'').trim()));
if(b){const r=b.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}}}return null})()""", 20)
    if not ok:
        raise ErroCenas("Não achei o botão \"Baixar\" da janela \"Baixar o projeto?\" do Flow.")
    _clique(aba, ok)
    zipf, fim = None, time.time() + 600  # o ZIP demora a ser preparado: esperar, nunca repetir o pedido
    while time.time() < fim and not zipf:
        novos = [os.path.join(p, f) for p in pastas_zip if os.path.isdir(p) for f in os.listdir(p)
                 if f.lower().endswith(".zip") and os.path.getmtime(os.path.join(p, f)) >= desde]
        zipf = novos[0] if novos else None
        time.sleep(3)
    if zipf:
        time.sleep(2)  # garante que o arquivo terminou de ser gravado
    if not zipf:
        raise ErroCenas(f"O ZIP do lote {k + 1} do Flow não chegou em 10 min.")
    return zipf


def _cena_n(arq):
    m = re.match(r"Cena(\d+)_", os.path.basename(arq))
    return int(m.group(1)) if m else 0


_JS_TILES = r"""[...document.querySelectorAll('img')].filter(i=>i.naturalWidth>=1000&&i.getBoundingClientRect().width>80)
.map(i=>{const b=i.getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2,l:b.left,t:b.top,r:b.right,b:b.bottom}})"""
_JS_MAIS = r"""(()=>{const T=%s;const e=[...document.querySelectorAll('button,[role=button]')].find(e=>{const b=e.getBoundingClientRect();
return e.getClientRects().length&&/mais op|more op/i.test(e.getAttribute('aria-label')||'')&&b.x>=T.l&&b.right<=T.r+2&&b.y>=T.t&&b.bottom<=T.b+2});
if(!e)return null;const b=e.getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2}})()"""
_JS_2K = r"""(()=>{const e=[...document.querySelectorAll('[role=menuitem],[role=menu] button,[role=menu] li')].find(e=>e.getClientRects().length&&/^2K/.test((e.innerText||'').trim()));
if(!e)return null;const b=e.getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2}})()"""


def _esc(aba):
    for t in ("keyDown", "keyUp"):
        aba.cmd("Input.dispatchKeyEvent", type=t, key="Escape", code="Escape", windowsVirtualKeyCode=27)
    time.sleep(0.5)


def _baixar_2k(aba, baixa, lote, base_n, destino, avisar=lambda p, m: None, k=0, n_lotes=1):
    """Cada imagem do lote em 2K: passa o mouse na imagem, Mais opcoes -> Fazer o download -> 2K, espera o arquivo
    *_2K.* (Downloads ou a pasta pedida) e poe Cena01_ antes do nome. Devolve os arquivos que deram certo."""
    pastas_dl = [baixa, os.path.join(os.path.expanduser("~"), "Downloads")]
    out, livres = [], list(range(len(lote)))
    tiles = (aba.js(_JS_TILES) or [])[:len(lote)]
    for i, t in enumerate(tiles):
        avisar(10 + int(80 * (k + 0.8 + 0.2 * i / max(1, len(tiles))) / n_lotes), f"Flow: lote {k + 1} — baixando em 2K ({i + 1} de {len(tiles)})…")
        try:
            aba.cmd("Page.bringToFront")
            if _clicar(aba, ["Dispensar", "Dismiss"], 1):  # o aviso "Aumentando a resolucao..." cobre a imagem da direita
                time.sleep(0.8)
            aba.cmd("Input.dispatchMouseEvent", type="mouseMoved", x=t["x"], y=t["y"])  # o botao so aparece com o mouse em cima
            time.sleep(0.8)
            mais = aba.esperar(_JS_MAIS % json.dumps(t), 5)
            if not mais:
                continue
            _clique(aba, mais)
            time.sleep(1.5)  # menu com animacao
            if not _clicar(aba, ["Fazer o download", "Download"], 8):
                _esc(aba)
                continue
            time.sleep(1.5)
            p2k = aba.esperar(_JS_2K, 8)
            if not p2k:
                _esc(aba)
                continue
            desde = time.time() - 1
            _clique(aba, p2k)
            arq, fim = None, time.time() + 180  # o Flow aumenta a resolucao e so depois baixa (~20 s)
            while time.time() < fim and not arq:
                time.sleep(2)
                novos = [os.path.join(p, f) for p in pastas_dl if os.path.isdir(p) for f in os.listdir(p)
                         if re.search(r"_2K\.(jpe?g|png|webp)$", f, re.I) and os.path.getmtime(os.path.join(p, f)) >= desde]
                arq = novos[0] if novos else None
            if not arq:
                continue
            time.sleep(1)
            base = os.path.basename(arq)
            j = max(livres, key=lambda j: _parecido(base, lote[j].get("prompt")))
            livres.remove(j)
            alvo = os.path.join(destino, f"Cena{base_n + j + 1:02d}_{base}")
            shutil.move(arq, alvo)
            out.append(alvo)
        except Exception:
            try:
                _esc(aba)
            except Exception:
                pass
    return sorted(out)


def _extrair_flow(zipf, lote, base_n, destino, pular=()):
    """Extrai as imagens do ZIP e poe Cena01_ antes do nome, casando o nome (em ingles) com o prompt de cada cena.
    pular: numeros das cenas que ja vieram em 2K."""
    out, livres = [], [j for j in range(len(lote)) if base_n + j + 1 not in pular]
    with zipfile.ZipFile(zipf) as z:
        nomes = [n for n in z.namelist() if n.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]
        # casa os pares mais parecidos primeiro (cena <-> imagem do ZIP), cada um uma vez so
        pares = sorted(((_parecido(os.path.basename(nm), lote[j].get("prompt")), -k, j, nm)
                        for k, nm in enumerate(nomes) for j in livres), reverse=True)
        usados_j, usados_nm = set(), set()
        for _, _, j, nm in pares:
            if j in usados_j or nm in usados_nm:
                continue
            usados_j.add(j)
            usados_nm.add(nm)
            base = os.path.basename(nm)
            alvo = os.path.join(destino, f"Cena{base_n + j + 1:02d}_{base}")
            with z.open(nm) as fo, open(alvo, "wb") as fd:
                shutil.copyfileobj(fo, fd)
            out.append(alvo)
    return sorted(out)


# ---------------- conferencia de cada imagem logo depois de baixar (usuario, 11/12/2026) ----------------
# Antes: a imagem ruim so era pega na folha de quadros, DEPOIS de horas de montagem (T05, cena 11 = 3 fotos coladas).
# Agora: ao baixar, cada imagem e conferida; a reprovada vai para 03_Cenas\reprovadas\ e SO ELA e gerada de novo.
PEDIDO_CENA = ("Você confere imagens de fundo de um vídeo do YouTube. Cada imagem vem depois do seu número. "
               "REPROVE só a imagem que tiver: colagem ou montagem de 2 ou mais fotos (painéis lado a lado, divisões ou "
               "emendas retas visíveis); faixas ou bordas pretas/brancas; texto, letras ou marca d'água; rosto ou corpo "
               "deformado; imagem quebrada, cortada ou borrada demais. Foto bonita e inteira = aprovada. "
               'Responda só JSON: {"reprovadas":[{"n":11,"motivo":"curto, em português"}]} ou {"reprovadas":[]}.')
SEM_COLAGEM = ("ONE single continuous photograph filling the whole frame, no collage, no split panels, no triptych, "
               "no borders, no seams")
MAX_REFAZER = 2


def emenda_reta(arq):
    """Colagem tem uma linha reta de ponta a ponta onde a foto muda de repente (sem IA, de graca).
    Devolve o motivo ou ''."""
    try:
        import numpy as np
        from PIL import Image
        with Image.open(arq) as im:
            g = np.asarray(im.convert("L").resize((480, 270)), dtype=np.float32)
    except Exception:
        return ""
    # so VERTICAL: linha horizontal reta existe de verdade (horizonte e reflexo de lago); colagem horizontal a IA pega
    d = np.abs(np.diff(g, axis=1))              # salto entre colunas vizinhas
    forte = (d > 18).mean(axis=0)               # em quantas linhas o salto e forte, coluna a coluna
    media = d.mean(axis=0)
    w = d.shape[1]
    for x in range(int(w * 0.08), int(w * 0.92)):   # longe das bordas
        viz = np.concatenate([media[max(0, x - 14):x - 3], media[x + 4:x + 15]])
        if forte[x] >= 0.45 and media[x] >= 3 * max(float(np.median(viz)), 1.0):
            return "emenda vertical reta de ponta a ponta (parece colagem de fotos)"
    return ""


def conferir_imagens(arqs, olhar=None, grupo=6):
    """{arquivo: motivo} das imagens reprovadas. Primeiro a conta da emenda (gratis), depois a IA olha em grupos."""
    # a conta da emenda so marca SUSPEITA (janela, cruz e poste tambem sao linhas retas): quem decide e a IA
    ruins, suspeita = {}, {a: emenda_reta(a) for a in arqs}
    resto = [a for a in arqs if a.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
    if olhar is None:
        import ia
        olhar = ia.olhar_json
    import base64
    import io
    from PIL import Image
    for i in range(0, len(resto), grupo):
        parte = resto[i:i + grupo]
        cont = [{"type": "text", "text": PEDIDO_CENA}]
        for k, a in enumerate(parte, 1):
            try:
                with Image.open(a) as im:
                    im = im.convert("RGB")
                    im.thumbnail((768, 768))
                    b = io.BytesIO()
                    im.save(b, "JPEG", quality=80)
            except Exception:
                ruins[a] = "a imagem não abre"
                continue
            dica = (" (atenção: tem uma linha vertical reta de alto a baixo; veja se é EMENDA de fotos coladas ou só "
                    "uma janela, porta, cruz ou poste da própria cena)") if suspeita.get(a) else ""
            cont += [{"type": "text", "text": f"Imagem {k}:{dica}"},
                     {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()}}]
        try:
            r = olhar(cont) or {}
        except Exception:  # IA fora do ar: so a conta da emenda vale
            ruins.update({a: suspeita[a] for a in parte if suspeita.get(a)})
            continue
        for x in r.get("reprovadas") or []:
            try:
                n = int(x.get("n"))
            except (TypeError, ValueError, AttributeError):
                continue
            if 1 <= n <= len(parte):
                ruins[parte[n - 1]] = str(x.get("motivo") or "reprovada pela IA")[:150]
    return ruins


def _registrar_conferencia(destino, d):
    arq = os.path.join(destino, "conferencia_cenas.json")
    ja = canais.ler_json(arq) or {}
    ja.setdefault("historico", []).append({"em": time.strftime("%d/%m/%Y %H:%M"), **d})
    canais.gravar_json(arq, ja)


def conferir_e_refazer(canal, tid, cenas, destino, avisar=lambda p, m: None, gerar=None, olhar=None):
    """Confere as imagens de 03_Cenas; a reprovada sai para reprovadas\\ e so ela e gerada de novo no Flow.
    Devolve a lista de motivos que sobraram (vazia = tudo aprovado)."""
    gerar = gerar or flow
    for vez in range(MAX_REFAZER + 1):
        arqs = sorted(os.path.join(destino, f) for f in os.listdir(destino)
                      if re.match(r"Cena\d+_", f) and f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")))
        if vez:  # nas voltas seguintes so olha as que acabaram de chegar
            arqs = [a for a in arqs if _cena_n(a) in refeitas]
        avisar(96, f"Conferindo {len(arqs)} imagem(ns) antes da montagem…")
        ruins = conferir_imagens(arqs, olhar)
        import enquadrar
        for a_ in arqs:  # enquadramento tambem, cena por cena, antes da montagem
            bom, motivo = enquadrar.servivel(a_)
            if not bom:
                ruins[a_] = motivo
        _registrar_conferencia(destino, {"volta": vez + 1, "olhadas": len(arqs),
                                         "reprovadas": {os.path.basename(a): m for a, m in ruins.items()}})
        if not ruins:
            avisar(97, "Todas as imagens aprovadas.")
            return []
        motivos = [f"cena {_cena_n(a)}: {m}" for a, m in ruins.items()]
        if vez == MAX_REFAZER:
            return motivos
        rep = os.path.join(destino, "reprovadas")
        os.makedirs(rep, exist_ok=True)
        refeitas = set()
        for a in ruins:
            os.replace(a, os.path.join(rep, time.strftime("%H%M%S_") + os.path.basename(a)))
            refeitas.add(_cena_n(a))
        avisar(97, f"Reprovada(s): {'; '.join(motivos)[:200]}. Gerando de novo só essa(s)…")
        diario.anotar(f"Cenas: imagem(ns) reprovada(s) ao baixar ({'; '.join(motivos)[:300]}); gerando outra no Flow para substituir.", tid)
        for n in sorted(refeitas):
            c = dict(cenas[n - 1]) if 0 < n <= len(cenas) else None
            if not c:
                continue
            c["prompt"] = SEM_COLAGEM + ". " + (c.get("prompt") or "")  # na frente: o pedido corta o fim do prompt
            gerar(canal, tid, [c], destino, avisar, base0=n - 1)
    return []


def completar(canal, tid, cenas, destino, avisar=lambda p, m: None, gerar=None):
    """Cena que o Flow nao entregou: gera so ela (uma tentativa). Falhou: anota no Log e o processo segue."""
    gerar = gerar or flow
    tem = {_cena_n(f) for f in os.listdir(destino) if re.match(r"Cena\d+_", f)}
    faltam = [n for n in range(1, len(cenas) + 1) if n not in tem]
    if not faltam:
        return []
    diario.anotar("Cenas: o Flow não entregou a(s) cena(s) " + ", ".join(map(str, faltam)) + "; gerando só essa(s).", tid)
    sobra = []
    for n in faltam:
        try:
            gerar(canal, tid, [dict(cenas[n - 1])], destino, avisar, base0=n - 1)
        except controle_cancelado():
            raise
        except Exception as e:
            sobra.append(n)
            diario.anotar(f"Cenas: a cena {n} não saiu ({e}). O processo continua.", tid)
            if "limite" in str(e).lower():
                break
    return sobra


def controle_cancelado():
    import controle
    return controle.Cancelado


# ---------------- tudo junto (chamado pela fila) ----------------
def _tirar_repetidas(destino):
    """Uma imagem por cena: fica a primeira que chegou; as outras vao para 03_Cenas\\repetidas (nada e apagado)."""
    por = {}
    for f in os.listdir(destino):
        if re.match(r"Cena\d+_", f):
            por.setdefault(_cena_n(f), []).append(f)
    extras = [f for fs in por.values() for f in sorted(fs, key=lambda f: os.path.getmtime(os.path.join(destino, f)))[1:]]
    if extras:
        d = os.path.join(destino, "repetidas")
        os.makedirs(d, exist_ok=True)
        for f in extras:
            os.replace(os.path.join(destino, f), os.path.join(d, f))
    return len(extras)


def _guardar_anteriores(destino):
    """Cenas de uma busca anterior nao se misturam com as novas: vao para 03_Cenas\anteriores_data (nada e apagado)."""
    velhas = [f for f in os.listdir(destino) if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".webm"))]
    if velhas:
        d = os.path.join(destino, "anteriores_" + time.strftime("%Y-%m-%d_%H%M%S"))
        os.makedirs(d, exist_ok=True)
        for f in velhas:
            os.replace(os.path.join(destino, f), os.path.join(d, f))


def captar(canal, tid, avisar=lambda p, m: None, chat_json=None, pedida=None):
    """Arruma as cenas do tema pela fonte do canal. Devolve quantas ficaram em 03_Cenas."""
    import cenas_letra
    t = producao._tema(canal, tid)[1]
    if pedida in ("pexels_video", "pexels_foto", "flow"):  # botao de um clique: vale para a serie
        cenas_letra.salvar(canal, t, {**cenas_letra.opcoes(canal, t), "fonte": pedida})
    op = cenas_letra.opcoes(canal, t)
    fonte = op["fonte"] or fonte_do_canal(canal)
    if fonte == "eu":
        raise ErroCenas("Este canal está em \"Eu ponho as cenas na pasta\": ponha as imagens em 03_Cenas.")
    pasta, _ = producao.pasta_tema(canal, tid)
    destino = producao.pastas.tema_sub(pasta, "cenas")
    avisar(2, "Lendo a lista de cenas do tema…")
    if pedida:  # um clique faz tudo: sem lista, antiga ou com outra quantidade -> escreve de novo pela letra
        g = producao._ler(pasta, "cenas")
        import modelo
        rec = modelo.receita(canal)
        if g.get("pedidas") != cenas_letra.quantidade(cenas_letra.duracao(pasta, rec), op):
            avisar(3, "Escrevendo as cenas pela letra…")
            if chat_json is None:
                import ia
                chat_json = ia.chat_json
            producao.gerar(canal, tid, "cenas", chat_json)
    cenas = lista_de_cenas(canal, tid, chat_json)
    if not cenas:
        raise ErroCenas("O tema ainda não tem a lista de cenas.")
    site = "flow" if fonte == "flow" else "pexels"
    # 09/12/2026 (usuario): lista igual e cenas ja baixadas -> NAO baixa de novo e NAO move a pasta para anteriores_
    assin = hashlib.md5(json.dumps([fonte, [str(c) for c in cenas]], ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    arq_ok = os.path.join(destino, "cenas_baixadas.json")
    ja = canais.ler_json(arq_ok) or {}
    atuais = [f for f in os.listdir(destino) if re.match(r"Cena\d+_", f) and f.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".webm"))]
    mesma = ja.get("assinatura") == assin
    so_conferir = False
    if mesma and len({_cena_n(f) for f in atuais}) >= len(cenas):
        if fonte != "flow" or ja.get("conferidas"):
            avisar(100, f"As {len(atuais)} cenas desta lista já estão em 03_Cenas; não baixei de novo.")
            return len(atuais)
        so_conferir = True  # baixadas antes da conferencia: so confere (e refaz a reprovada)
    if so_conferir:
        feitos = [os.path.join(destino, f) for f in atuais]
        _tirar_repetidas(destino)
        return _conferir_flow(canal, tid, cenas, destino, arq_ok, assin, fonte, feitos, avisar)
    primeiro_uso(site, avisar)
    if mesma:  # mesma lista, so faltam cenas: NAO move nada; o Flow baixa so os lotes incompletos
        avisar(4, f"Retomando: já há {len({_cena_n(f) for f in atuais})} de {len(cenas)} cenas; baixando só as que faltam…")
    else:
        _guardar_anteriores(destino)
    canais.gravar_json(arq_ok, {"assinatura": assin, "fonte": fonte, "completo": False, "em": time.strftime("%d/%m/%Y %H:%M")})
    if fonte == "flow":
        for vez in range(1, 4):  # autonomia (usuario, 09/12/2026): falhou, o robo tenta de novo sozinho
            try:
                feitos = flow(canal, tid, cenas, destino, avisar)  # o que ja foi gerado so e baixado
                break
            except Exception as e:
                if vez == 3:
                    raise
                avisar(8, f"Flow: {e} Tentando de novo sozinho ({vez + 1} de 3)…")
                time.sleep(10)
    else:
        tema = (producao._tema(canal, tid)[1] or {}).get("titulo", "")
        if op["nunca"]:
            tema += " | NUNCA escolher imagem com: " + op["nunca"]
        feitos = pexels(canal, tid, cenas, destino, "video" if fonte == "pexels_video" else "foto", avisar, tema=tema)
    if not feitos:
        raise ErroCenas("Nenhuma cena foi baixada. Confira a janela do robô.")
    if fonte == "flow":
        completar(canal, tid, cenas, destino, avisar)
        _tirar_repetidas(destino)
        return _conferir_flow(canal, tid, cenas, destino, arq_ok, assin, fonte, feitos, avisar)
    canais.gravar_json(arq_ok, {"assinatura": assin, "fonte": fonte, "completo": True, "cenas": len(feitos), "em": time.strftime("%d/%m/%Y %H:%M")})
    avisar(100, f"{len(feitos)} cena(s) em 03_Cenas ({FONTES[fonte]}).")
    return len(feitos)


def _conferir_flow(canal, tid, cenas, destino, arq_ok, assin, fonte, feitos, avisar):
    """Usuario (11/12/2026): a imagem e conferida ao baixar; a montagem so comeca com todas aprovadas."""
    sobra = conferir_e_refazer(canal, tid, cenas, destino, avisar)
    n = len([f for f in os.listdir(destino) if re.match(r"Cena\d+_", f)])
    canais.gravar_json(arq_ok, {"assinatura": assin, "fonte": fonte, "completo": not sobra, "conferidas": not sobra,
                                "cenas": n, "reprovadas": sobra, "em": time.strftime("%d/%m/%Y %H:%M")})
    if sobra:  # usuario (11/12/2026): nao para o processo; fica registrado no log e a conferencia final mostra o minuto
        diario.anotar(f"Cenas: sem aprovação mesmo depois de gerar {MAX_REFAZER} vezes de novo: " + "; ".join(sobra)[:300]
                      + ". O processo continua.", tid)
        canais.gravar_json(arq_ok, {"assinatura": assin, "fonte": fonte, "completo": True, "conferidas": True,
                                    "cenas": n, "reprovadas": sobra, "em": time.strftime("%d/%m/%Y %H:%M")})
        avisar(100, f"{n} cena(s) em 03_Cenas; {len(sobra)} sem aprovação (registrado no Log): {'; '.join(sobra)[:120]}")
        return n
    avisar(100, f"{n} cena(s) em 03_Cenas ({FONTES[fonte]}), todas conferidas.")
    return n
