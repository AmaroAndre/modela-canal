"""ROBO DA NUIVI (14/12/2026, pedido do usuario): cria as musicas em nuivi.com.br e baixa os MP3 SEM extensao.

Usa a mesma janela do robo da Suno (robo_suno: mesmo Chrome, mesmo perfil). Criar = preenche o modo Avancado do site e
clica em "Criar musica" (1 credito por faixa, 2 versoes). Depois do clique o robo le a resposta que o proprio site
recebeu e anota o codigo da musica; com esse codigo ele acompanha e baixa direto, sem janela nenhuma.
Os arquivos vao para Downloads com o nome da faixa, e dali em diante e o mesmo caminho da Suno (importar_suno).
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

import robo_suno as R

BASE = "https://nuivi.com.br"
ESTUDIO = BASE + "/studio"
MAX_LETRA, MAX_TITULO, MAX_ALBUM = 5000, 80, 60
DUR_MIN, DUR_MAX, DUR_PASSO = 10, 360, 5
JUNTAS = 10           # musicas sendo criadas ao mesmo tempo (limite do site)
UMA_SO_S = 15 * 60    # depois disso, musica pronta com 1 versao so e aceita (a mesma regra do site)
AINDA = "ainda sendo criadas na NUIVI"
PASSO_S = 2

ErroRobo = R.ErroRobo


# ---------- direto no site, sem janela: acompanhar e baixar ----------
def _abrir_url(url, timeout=60):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=timeout)


def situacao(tarefa):
    """{"estado": criando|pronta|falhou, "versoes": n, "tarefa": codigo atual}. O site pode trocar o codigo no caminho."""
    with _abrir_url(f"{BASE}/api/music?action=status&taskId={urllib.request.quote(tarefa)}") as r:
        d = json.loads(r.read().decode("utf-8"))
    s = re.sub(r"[^a-z]", "", str(d.get("status") or "").lower())
    n = sum(1 for v in d.get("versions") or [] if v.get("audioUrl"))
    if s in ("falhou", "error", "failed", "fail", "canceled", "cancelled"):
        e = "falhou"
    elif n >= 2:
        e = "pronta"
    elif n and s in ("pronta", "ready", "complete", "completed", "success", "done", "finished"):
        e = "pronta"
    else:
        e = "criando"
    return {"estado": e, "versoes": n, "tarefa": d.get("taskId") or tarefa}


def _nome_arquivo(titulo):
    return re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|\r\n\t]', " ", titulo)).strip(" .")[:120] or "musica"


def _pasta_downloads():
    import historico_downloads
    return historico_downloads.downloads()


def _livre(pasta, nome):
    """Titulo.mp3, Titulo (1).mp3... como o Chrome faz: nunca passa por cima."""
    n, alvo = 0, os.path.join(pasta, nome + ".mp3")
    while os.path.exists(alvo):
        n += 1
        alvo = os.path.join(pasta, f"{nome} ({n}).mp3")
    return alvo


def baixar_versao(tarefa, v, titulo):
    """Baixa uma versao para Downloads. So aparece com o nome final quando chegou inteira."""
    pasta = _pasta_downloads()
    alvo = _livre(pasta, _nome_arquivo(titulo))
    tmp = alvo + ".baixando"
    try:
        with _abrir_url(f"{BASE}/api/music?action=download&taskId={urllib.request.quote(tarefa)}&v={v}", 180) as r:
            total = int(r.headers.get("Content-Length") or 0)
            with open(tmp, "wb") as f:
                while True:
                    b = r.read(1 << 18)
                    if not b:
                        break
                    f.write(b)
        tam = os.path.getsize(tmp)
        with open(tmp, "rb") as f:
            ini = f.read(3)
        if total and tam != total or tam < 300_000 or not (ini == b"ID3" or (ini[:1] == b"\xff" and ini[1] & 0xE0 == 0xE0)):
            raise ErroRobo(f"O MP3 de “{titulo}” não veio inteiro da NUIVI (timed out).")
        os.replace(tmp, alvo)
        return alvo
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def baixar(pedidos, avisar=lambda p, m: None, baixada=lambda t, tarefa: None):
    """pedidos: [{"titulo", "tarefa", "desde"}]. Baixa as 2 versoes do que ja esta pronto.
    Devolve {"baixados": [...], "criando": [titulos], "falharam": [titulos]}."""
    out, n = {"baixados": [], "criando": [], "falharam": []}, len(pedidos)
    for i, p in enumerate(pedidos):
        avisar(35 + int(50 * i / max(1, n)), f"NUIVI: conferindo {i + 1} de {n}: {p['titulo']}…")
        try:
            s = situacao(p["tarefa"])
        except (urllib.error.URLError, OSError, ValueError):  # site fora do ar por um instante: olha na proxima volta
            out["criando"].append(p["titulo"])
            continue
        if s["estado"] == "falhou":
            out["falharam"].append(p["titulo"])
            continue
        if s["estado"] != "pronta" and not (s["versoes"] and time.time() - (p.get("desde") or time.time()) > UMA_SO_S):
            out["criando"].append(p["titulo"])
            continue
        avisar(35 + int(50 * i / max(1, n)), f"Baixando {i + 1} de {n} da NUIVI: {p['titulo']} ({s['versoes']} versões)…")
        feitos = []
        try:
            for v in range(min(2, s["versoes"])):
                feitos.append(baixar_versao(s["tarefa"], v, p["titulo"]))
        except (ErroRobo, urllib.error.URLError, OSError):
            for a in feitos:  # so deste robo, baixado agora: a proxima volta baixa o par inteiro
                os.remove(a)
            out["criando"].append(p["titulo"])
            continue
        out["baixados"] += feitos
        baixada(p["titulo"], p["tarefa"])
    return out


# ---------- na janela do robo: entrar, album e criar ----------
_AJUDA = r"""const w=ms=>new Promise(r=>setTimeout(r,ms)), $=i=>document.getElementById(i), vis=e=>!!e&&e.getClientRects().length>0,
 radio=(re,grupo)=>[...document.querySelectorAll('form [role=radio]')].find(b=>vis(b)&&re.test((b.innerText||'').trim())
   &&(!grupo||grupo.test((b.closest('[role=radiogroup]')||document.body).getAttribute('aria-label')||''))),
 marca=async b=>{if(b&&b.getAttribute('aria-checked')!='true'){b.click();await w(400)} return !!b&&b.getAttribute('aria-checked')=='true'},
 por=(e,v)=>{Object.getOwnPropertyDescriptor(e.tagName=='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype,'value').set.call(e,v);
   e.dispatchEvent(new Event('input',{bubbles:true}))},
 criar=()=>[...document.querySelectorAll('form button[type=submit]')].find(vis),
 api=async(q,corpo)=>{const t=await Clerk.session.getToken(); const r=await fetch('/api/music?action='+q,{method:corpo?'POST':'GET',
   headers:{Authorization:'Bearer '+t,'Content-Type':'application/json'},body:corpo?JSON.stringify(corpo):undefined});
   return {codigo:r.status,d:await r.json().catch(()=>({}))}};"""


def _js(corpo):
    return "(async()=>{%s %s})()" % (_AJUDA, corpo)


def _api(s, q, corpo=None):
    r = s.js(_js(f"return await api({json.dumps(q)},{json.dumps(corpo)})")) or {}
    if r.get("codigo") == 401:
        raise ErroRobo("A NUIVI pediu o login de novo. Entre na sua conta na janela do robô e clique de novo.")
    return r.get("codigo"), r.get("d") or {}


def _biblioteca(s, album="all"):
    cod, d = _api(s, "library&folder=" + urllib.request.quote(album))
    if cod != 200:
        raise ErroRobo("A NUIVI não respondeu a lista de músicas (timed out).")
    return d


def _pronta(s, espera=60):
    return s.esperar("document.readyState=='complete'&&!!(window.Clerk&&Clerk.loaded)", espera, 1)


def abrir_estudio(avisar):
    """Janela da NUIVI aberta, logada e em portugues. Devolve a aba."""
    import login_site
    R.abrir()
    avisar(5, "Abrindo a NUIVI no navegador do robô…")
    nova = R._janela(ESTUDIO)
    R._fechar_abas(menos=(nova.get("id"),))
    s = R.Aba(nova)
    try:
        if not _pronta(s):
            raise ErroRobo("A página da NUIVI não abriu (timed out).")
        login_site.garantir(s, "nuivi", login_site.JS_NUIVI, ESTUDIO, avisar)
        if not _pronta(s) or s.js(login_site.JS_NUIVI):
            raise ErroRobo("Entre na sua conta da NUIVI na janela do robô e clique de novo.")
        return s
    except BaseException:
        s.fechar()
        raise


def _album(s, nome):
    """Album com o nome do tema (regra do usuario, 27/11/2026): acha ou cria, e deixa escolhido na pagina."""
    nome = re.sub(r"\s+", " ", nome).strip()[:MAX_ALBUM].strip()
    achar = lambda: next((f for f in _biblioteca(s).get("folders") or [] if R._slug(f.get("name")) == R._slug(nome)), None)
    f = achar()
    if not f:
        cod, d = _api(s, "folder-create", {"name": nome})
        f = d.get("folder") or achar()
        if not f:
            raise ErroRobo(f"A NUIVI não criou o álbum “{nome}” (resposta {cod}).")
    s.js("localStorage.setItem('nuivi_lang','pt'); localStorage.setItem('nuivi_workspace:'+Clerk.user.id, %s); 1"
         % json.dumps(json.dumps({"id": f["id"], "nome": f["name"]})))
    s.cmd("Page.navigate", url=ESTUDIO)
    time.sleep(PASSO_S)
    if not _pronta(s):
        raise ErroRobo("A página da NUIVI não abriu (timed out).")
    if not s.esperar(_js("return !!radio(/^avançado$/i)&&!criar().disabled"), 60, 1):
        raise ErroRobo("A tela de criação da NUIVI não abriu. Confira a janela do robô.")
    return f


def _duracao(seg):
    if not seg:
        return None
    return max(DUR_MIN, min(DUR_MAX, int(round(seg / DUR_PASSO)) * DUR_PASSO))


def _preencher(s, f, voz, album):
    """Preenche o modo Avancado com UMA faixa e confere tudo o que ficou na tela. Nao clica em Criar."""
    if len(f["letra"]) > MAX_LETRA:
        raise ErroRobo(f"A letra de “{f['titulo']}” tem {len(f['letra'])} letras e a NUIVI aceita até {MAX_LETRA}. Não criei.")
    titulo, dur = f["titulo"][:MAX_TITULO], _duracao(f.get("segundos"))
    r = s.js(_js(r"""const d=%s;
      if(!await marca(radio(/^avançado$/i))) return {erro:'o modo Avançado'};
      if(!await marca(radio(/^com vocal$/i))) return {erro:'a opção Com vocal'};
      for(let i=0;i<40&&!$('letra');i++) await w(250);
      if(!$('letra')||!$('estilo')) return {erro:'os campos de Letra e Estilo'};
      if(!vis($('titulo-avancado'))){ const m=[...document.querySelectorAll('form button')].find(b=>/^mais opções$/i.test((b.innerText||'').trim())); if(m) m.click();
        for(let i=0;i<20&&!vis($('titulo-avancado'));i++) await w(250) }
      if(!vis($('titulo-avancado'))) return {erro:'o campo do título'};
      const v=d.voz=='masculina'?/^masculina$/i:d.voz=='feminina'?/^feminina$/i:/^tanto faz$/i;
      if(!await marca(radio(v,/^voz$/i))) return {erro:'a escolha da voz'};
      if(!await marca(radio(d.dur?/^personalizada$/i:/^auto$/i,/^duração$/i))) return {erro:'a duração'};
      if(d.dur){ const r=document.querySelector('form input[type=range][aria-label="Duração da música"]'); if(!r) return {erro:'a duração'}; por(r,String(d.dur)); await w(200) }
      if($('excluir')&&$('excluir').value) por($('excluir'),'');
      por($('letra'),d.letra); por($('estilo'),d.estilo); por($('titulo-avancado'),d.titulo); await w(700);
      const r=document.querySelector('form input[type=range][aria-label="Duração da música"]');
      return {letra:$('letra').value,estilo:$('estilo').value,titulo:$('titulo-avancado').value,dur:r?+r.value:null,
        album:($('album-avancado')||{}).innerText||''}""" % json.dumps(
        {"letra": f["letra"], "estilo": f["estilo"], "titulo": titulo, "voz": voz, "dur": dur}))) or {}
    if r.get("erro") or not r:
        raise ErroRobo("Não achei " + r.get("erro", "os campos") + " na NUIVI. Não cliquei em Criar.")
    if R._slug(r["letra"]) != R._slug(f["letra"]) or R._slug(r["estilo"]) != R._slug(f["estilo"]) \
            or R._slug(r["titulo"]) != R._slug(titulo) or r["dur"] != dur:
        raise ErroRobo(f"A NUIVI não aceitou o texto de “{f['titulo']}” como está no app. Não cliquei em Criar.")
    if R._slug(r["album"]) != R._slug(album["name"]):
        raise ErroRobo(f"O álbum “{album['name']}” não ficou escolhido na NUIVI. Não cliquei em Criar.")


# guarda a resposta que o proprio site recebe ao criar: e dela que sai o codigo da musica
_JS_ESCUTA = r"""(()=>{window.__criou=null; if(window.__escuta) return 1; window.__escuta=1; const f0=window.fetch;
  window.fetch=async function(u,o){ const eh=String((u&&u.url)||u).includes('create-personalized-song');
    try{ const r=await f0.apply(this,arguments); if(eh) window.__criou={codigo:r.status,d:await r.clone().json().catch(()=>({}))}; return r }
    catch(e){ if(eh) window.__criou={codigo:0,d:{}}; throw e } }; return 1})()"""


def _no_album(s, album, titulo, menos=()):
    """A musica com este nome que ja esta no album do tema (a mais nova), ou None."""
    for x in _biblioteca(s, album["id"]).get("tracks") or []:
        if x.get("taskId") and x["taskId"] not in menos and R._slug(x.get("title")) == R._slug(titulo[:MAX_TITULO]) \
                and str(x.get("status") or "").lower() not in ("failed", "refunded"):
            return x["taskId"]
    return None


def _esperar_vaga(s, avisar, pct):
    """O site cria ate 10 ao mesmo tempo. Confere tambem o saldo, antes de gastar."""
    fim = time.time() + 1800
    while True:
        cod, d = _api(s, "queue-status")
        if cod == 200:
            if d.get("credits") is not None and float(d["credits"]) < 1:
                raise ErroRobo("Acabaram os créditos da NUIVI. Recarregue a conta e clique de novo.")
            if int(d.get("active") or 0) < int(d.get("limit") or JUNTAS):
                return
        if time.time() > fim:
            raise ErroRobo("A NUIVI está com a fila cheia há 30 minutos (timed out).")
        avisar(pct, "A NUIVI está criando o máximo de músicas ao mesmo tempo. Esperando uma terminar…")
        time.sleep(10 * PASSO_S)


def _clicar_criar(s, f, album, antes):
    """Clica UMA vez e devolve o codigo da musica. Sem resposta clara, procura no album antes de dar erro (nunca clica de novo)."""
    s.js(_JS_ESCUTA)
    if not s.js(_js("const b=criar(); if(!b||b.disabled||!/criar música/i.test(b.innerText)) return false; b.click(); return true")):
        raise ErroRobo("O botão Criar música da NUIVI está apagado. Confira a janela do robô.")
    r = s.esperar("window.__criou", 120, 1) or {}
    cod, d = r.get("codigo"), r.get("d") or {}
    if cod == 200 and d.get("taskId"):
        return d["taskId"]
    if cod == 402:
        raise ErroRobo("A NUIVI recusou: acabaram os créditos ou a assinatura venceu. Recarregue a conta e clique de novo.")
    if cod == 429:
        return None  # fila cheia, nada foi cobrado
    if cod in (400, 401, 422):
        raise ErroRobo(f"A NUIVI não aceitou “{f['titulo']}”: {d.get('error') or 'resposta ' + str(cod)}. Nada foi criado.")
    for _ in range(6):
        t = _no_album(s, album, f["titulo"], antes)
        if t:
            return t
        time.sleep(5 * PASSO_S)
    raise ErroRobo(f"Cliquei em Criar, mas “{f['titulo']}” não apareceu na NUIVI. Olhe a janela do robô antes de repetir, "
                   "para não gastar crédito duas vezes.")


def gerar(faixas, voz, avisar=lambda p, m: None, feita=lambda f: None, sem_repetir=False, album="", antigas=()):
    """faixas: [{titulo, letra, estilo, segundos}]. 1 credito e 2 versoes por faixa. feita(f) recebe f["tarefa"] (codigo).
    antigas: codigos ja conhecidos do tema; a musica repetida de proposito nao e confundida com a anterior."""
    s = abrir_estudio(avisar)
    n, ok, conhecidas = len(faixas), 0, set(antigas)
    try:
        al = _album(s, album or "YouTube Model")
        for i, f in enumerate(faixas):
            pct = 8 + int(20 * i / n)
            ja = _no_album(s, al, f["titulo"], conhecidas)
            if sem_repetir and ja:  # criada numa vez anterior que parou antes de anotar
                conhecidas.add(ja)
                feita({**f, "tarefa": ja})
                ok += 1
                continue
            avisar(pct, f"NUIVI: preenchendo {i + 1} de {n}: {f['titulo']}…")
            _preencher(s, f, voz, al)
            tarefa = None
            while not tarefa:
                _esperar_vaga(s, avisar, pct)
                avisar(pct, f"NUIVI: criando {i + 1} de {n}: {f['titulo']}…")
                tarefa = _clicar_criar(s, f, al, conhecidas | ({ja} if ja else set()))
                if not tarefa:
                    time.sleep(10 * PASSO_S)
            conhecidas.add(tarefa)
            feita({**f, "tarefa": tarefa})
            ok += 1
            time.sleep(PASSO_S)
    except Exception as e:
        raise ErroRobo(f"{ok} de {n} músicas foram criadas na NUIVI e anotadas. {e}")
    finally:
        s.fechar()
    R._fechar_abas()
    return ok


def procurar(titulos, avisar=lambda p, m: None, album=""):
    """Musicas sem codigo anotado (criadas a mao no site): procura pelo nome, primeiro no album do tema. {titulo: codigo}"""
    s = abrir_estudio(avisar)
    try:
        lib = _biblioteca(s)
        alb = next((f["id"] for f in lib.get("folders") or [] if R._slug(f.get("name")) == R._slug(album[:MAX_ALBUM])), None)
        fx = [x for x in lib.get("tracks") or [] if x.get("taskId") and str(x.get("status") or "").lower() not in ("failed", "refunded")]
        fx.sort(key=lambda x: x.get("folderId") != alb)
        out = {}
        for nomes in titulos:
            x = next((x for x in fx if R.casa_titulo(x.get("title"), nomes)), None)
            if x:
                out[nomes[0]] = x["taskId"]
        return out
    finally:
        s.fechar()
        R._fechar_abas()
