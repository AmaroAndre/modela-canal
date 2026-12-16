"""Padrao de Capas (pedido do usuario, 08/12/2026; plano DIRETOR_CENTRAL\\PLANO_PADRAO_CAPAS.md, etapas 1 e 2).
Cada canal tem modelos de capa por SERIE, em 16:9 e 9:16, guardados em 01_Identidade_Visual\\Modelos_Capa\\.
O que o usuario marcou como FIXO e copiado pelo programa palavra por palavra; a IA escreve so o que PODE VARIAR.
Nada de padrao de canal embutido: tudo o que vai para o prompt aparece na aba."""
import base64
import json
import os
import re
import time
import unicodedata

import canais
import temas

TAMANHOS = ("16:9", "9:16")
# (chave, nome na tela, nome no prompt, nasce podendo variar?)
ITENS = [("personagem", "Personagem (ou 'sem personagem')", "CHARACTER", False),  # 13/12/2026, usuario: o padrao ja traz o personagem; ele nao muda
         ("cenario", "Cenário e hora do dia", "SCENE", True),
         ("composicao", "Composição (lado de cada coisa e área do texto)", "COMPOSITION", False),
         ("letra", "Letra (estilo, cores, destaque, contorno, linhas)", "TYPOGRAPHY", False),
         ("selo", "Selo ou nome da série escrito na capa", "BADGE", False),
         ("paleta", "Paleta de cores e luz", "COLORS AND LIGHT", False),
         ("nunca", "O que nunca pode aparecer", "AVOID", False)]


def _pasta(canal):
    return os.path.join(canais.pasta_do_canal(canal), "01_Identidade_Visual", "Modelos_Capa")


def _arq(canal):
    return os.path.join(_pasta(canal), "modelos_capa.json")


def _tam_vazio():
    return {"aprovado": False, "refs": [], "itens": {k: {"texto": "", "variar": v, "opcoes": ""} for k, _, _, v in ITENS}}


def _serie_nova(nome):
    return {"id": os.urandom(4).hex(), "nome": nome, "arquivada": False, "tamanhos": {t: _tam_vazio() for t in TAMANHOS}}


def ler(canal):
    d = canais.ler_json(_arq(canal)) or {}
    if not d.get("series"):
        d = {"series": [_serie_nova("Geral")]}  # canal sem informacao nenhuma: um espaco 16:9 e um 9:16
    return d


def gravar(canal, d):
    os.makedirs(_pasta(canal), exist_ok=True)
    canais.gravar_json(_arq(canal), d)


def modelagem_radar(canal):
    """Pasta da modelagem MAIS RECENTE que o Radar deixou em 01_Identidade_Visual (com identidade.json), ou ''."""
    return canais.modelagem_mais_nova(canais.pasta_do_canal(canal))


def importar_do_radar_e_thumbs(canal):
    """O Modela ACHA sozinho o que o Radar (modelagem) e o Automatc Thumbs ja criaram (12/12/2026, usuario): as miniaturas
    de referencia do canal modelo (Thumbs) viram as referencias do 16:9 da serie, e o estilo de capa lido pelo Radar vai
    como rascunho (nao aprovado) na tipografia/cenario. So preenche o que esta VAZIO; nunca sobrescreve e nunca aprova.
    Devolve quantas miniaturas entraram."""
    try:
        pasta = modelagem_radar(canal)
        if not pasta:
            return 0
        ident = canais.ler_json(os.path.join(pasta, "identidade.json")) or {}
        d = ler(canal)
        s = next((x for x in d["series"] if not x.get("arquivada")), None)
        if not s:
            return 0
        m = s["tamanhos"]["16:9"]
        n = 0
        if not m["refs"] and not m["aprovado"]:
            tc = ident.get("thumbs_canal")
            local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
            arq_t = os.path.join(local, "AutomatcThumbs", "canais", f"{tc}.json") if tc else ""
            refs = (canais.ler_json(arq_t) or {}).get("refs") or [] if arq_t and os.path.isfile(arq_t) else []
            os.makedirs(_pasta(canal), exist_ok=True)
            for i, r in enumerate(refs[:5]):
                g = re.match(r"data:image/(png|jpe?g|webp);base64,(.+)$", str(r), re.S)
                if not g:
                    continue
                nome = f"ref_{s['id']}_16x9_thumbs{i + 1}.{'jpg' if g.group(1).startswith('jp') else g.group(1)}"
                with open(os.path.join(_pasta(canal), nome), "wb") as f:
                    f.write(base64.b64decode(g.group(2)))
                m["refs"].append(nome)
                n += 1
        est = str(ident.get("estilo_thumbs") or "").strip()
        if est and not m["aprovado"] and not m["itens"]["letra"]["texto"]:
            m["itens"]["letra"]["texto"] = est  # rascunho vindo do Radar; a pessoa confere e aprova
        if n or est:
            gravar(canal, d)
        return n
    except Exception:
        return 0


def _dir_thumbs(canal):
    import pastas
    return pastas.sub(canais.pasta_do_canal(canal), "thumbs")


def vinculos(canal):
    return canais.ler_json(os.path.join(_dir_thumbs(canal), "vinculos.json")) or {}


def vincular(canal, texto, tema_id):
    """Liga a frase de capa do Thumbs a um tema do Modela (tema_id vazio = desfaz) e ja entrega as capas na pasta do tema."""
    v = vinculos(canal)
    if tema_id:
        v[texto] = tema_id
    else:
        v.pop(texto, None)
    os.makedirs(_dir_thumbs(canal), exist_ok=True)
    canais.gravar_json(os.path.join(_dir_thumbs(canal), "vinculos.json"), v)
    return entregar_ao_tema(canal, tema_id) if tema_id else 0


def entregar_ao_tema(canal, tid):
    """Capas que o Thumbs mandou para este tema (ligadas a mao, ou com a mesma frase do titulo) vao DIRETO para 02_Capa
    do tema (12/12/2026, usuario): a montagem nao precisa criar a capa. So entra formato que ainda nao existe."""
    import shutil
    import producao
    from PIL import Image
    try:
        dt = _dir_thumbs(canal)
        lst = canais.ler_json(os.path.join(dt, "capas_thumbs.json")) or []
        if not lst:
            return 0
        _, t = producao._tema(canal, tid)
        v = vinculos(canal)
        cabeca = re.split(r"[|]", t.get("titulo", ""))[0]
        mias = [c for c in lst if v.get(c.get("texto")) == tid or (c.get("texto") and v.get(c.get("texto")) is None
                                                                   and temas.parecido(c["texto"], cabeca) >= 0.95)]
        if not mias:
            return 0
        pasta, _ = producao.pasta_tema(canal, tid)
        dest = producao.pastas.tema_caminho(pasta, "capa")
        os.makedirs(dest, exist_ok=True)
        tem = set()
        for f in os.listdir(dest):
            try:
                with Image.open(os.path.join(dest, f)) as im:
                    tem.add("9:16" if im.height > im.width * 1.15 else "16:9" if im.width > im.height * 1.15 else "q")
            except Exception:
                pass
        n = 0
        for c in reversed(mias):  # a mais recente de cada formato
            fm = c.get("ratio") or "16:9"
            a = os.path.join(dt, c.get("arquivo", ""))
            if fm in tem or not os.path.isfile(a):
                continue
            shutil.copy2(a, os.path.join(dest, ("capa-short" if fm == "9:16" else "capa-longo") + os.path.splitext(a)[1]))
            tem.add(fm)
            n += 1
        return n
    except Exception:
        return 0


def estado(canal):
    importar_do_radar_e_thumbs(canal)
    return {"series": [s for s in ler(canal)["series"] if not s.get("arquivada")],
            "itens": [{"id": k, "nome": n} for k, n, _, _ in ITENS]}


def _serie(d, sid):
    s = next((x for x in d["series"] if x["id"] == sid), None)
    if not s:
        raise ValueError("Série não encontrada.")
    return s


def _modelo(d, sid, tam):
    if tam not in TAMANHOS:
        raise ValueError("Tamanho desconhecido.")
    return _serie(d, sid)["tamanhos"].setdefault(tam, _tam_vazio())


def acao(canal, b, olhar_json=None):
    """Botoes da aba. Devolve o estado novo."""
    d = ler(canal)
    a = b.get("acao")
    nome = " ".join(str(b.get("nome") or "").split())[:60]
    if a in ("nova", "renomear", "duplicar") and not nome:
        raise ValueError("Escreva o nome da série.")
    if a == "nova":
        d["series"].append(_serie_nova(nome))
    elif a == "renomear":
        _serie(d, b["serie"])["nome"] = nome
    elif a == "duplicar":
        c = json.loads(json.dumps(_serie(d, b["serie"])))
        c.update(id=os.urandom(4).hex(), nome=nome)
        for m in c["tamanhos"].values():
            m["aprovado"] = False
        d["series"].append(c)
    elif a == "arquivar":  # nada e apagado: a serie so sai da tela
        _serie(d, b["serie"])["arquivada"] = True
    elif a == "excluir":  # o usuario confirmou na tela: sai a serie e as miniaturas dela vao para a Lixeira
        s = _serie(d, b["serie"])
        d["series"] = [x for x in d["series"] if x["id"] != s["id"]]
        gravar(canal, d)
        outras = {r for x in d["series"] for m in x["tamanhos"].values() for r in m["refs"]}  # copia usa o mesmo arquivo
        for r in {r for m in s["tamanhos"].values() for r in m["refs"]} - outras:
            _lixeira(os.path.join(_pasta(canal), os.path.basename(r)))
        return estado(canal)
    elif a in ("salvar", "aprovar", "rascunho"):
        m = _modelo(d, b["serie"], b.get("tam"))
        for k, v in (b.get("itens") or {}).items():
            if k in m["itens"]:
                m["itens"][k] = {"texto": str(v.get("texto") or "").strip(), "variar": bool(v.get("variar")),
                                 "opcoes": str(v.get("opcoes") or "").strip()}
        if a == "aprovar":
            if not any(i["texto"] for k, i in m["itens"].items() if k != "nunca"):
                raise ValueError("Preencha o modelo antes de aprovar.")
            m["aprovado"] = True
        elif a == "rascunho":
            m["aprovado"] = False
    elif a == "ref":
        m = _modelo(d, b["serie"], b.get("tam"))
        g = re.match(r"data:image/(png|jpe?g|webp);base64,(.+)$", str(b.get("imagem") or ""), re.S)
        if not g:
            raise ValueError("Escolha uma imagem PNG, JPG ou WEBP.")
        if len(m["refs"]) >= 5:
            raise ValueError("No máximo 5 miniaturas por modelo.")
        ext = "jpg" if g.group(1).startswith("jp") else g.group(1)
        arq = f"ref_{b['serie']}_{b['tam'].replace(':', 'x')}_{int(time.time() * 1000)}.{ext}"
        os.makedirs(_pasta(canal), exist_ok=True)
        with open(os.path.join(_pasta(canal), arq), "wb") as f:
            f.write(base64.b64decode(g.group(2)))
        m["refs"].append(arq)
    elif a == "tirar_ref":  # o arquivo continua na pasta
        m = _modelo(d, b["serie"], b.get("tam"))
        m["refs"] = [r for r in m["refs"] if r != b.get("arquivo")]
    elif a == "ler_refs":
        _ler_refs(canal, _modelo(d, b["serie"], b.get("tam")), olhar_json)
    else:
        raise ValueError("Ação desconhecida.")
    gravar(canal, d)
    return estado(canal)


def _lixeira(arq):
    """Manda o arquivo para a Lixeira do Windows (da para recuperar). Nunca apaga de vez."""
    if not os.path.isfile(arq):
        return
    import subprocess
    cmd = ("Add-Type -AssemblyName Microsoft.VisualBasic; [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile("
           f"'{arq.replace(chr(39), chr(39) * 2)}', 'OnlyErrorDialogs', 'SendToRecycleBin')")
    subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, creationflags=0x08000000)


def arquivo_ref(canal, nome):
    p = os.path.join(_pasta(canal), os.path.basename(nome))
    if not os.path.isfile(p):
        raise ValueError("Miniatura não encontrada.")
    return p


def _ler_refs(canal, m, olhar_json):
    """O Gemini olha as miniaturas e preenche os campos. Volta a ser rascunho ate o usuario aprovar."""
    if not m["refs"]:
        raise ValueError("Adicione pelo menos uma miniatura.")
    conteudo = [{"type": "text", "text": (
        "Estas capas de vídeo são do MESMO modelo. Descreva a identidade visual comum a elas, em português, com detalhes "
        "suficientes para um gerador de imagem repetir o estilo. Responda SÓ em JSON com as chaves: " +
        ", ".join(f'"{k}" ({n})' for k, n, _, _ in ITENS) + ". Em \"letra\" descreva o estilo, nunca a frase escrita. "
        "Seja exato nas POSIÇÕES (11/12/2026: descrições vagas faziam a capa sair diferente do modelo): diga se o selo fica "
        "acima ou abaixo do texto e em que canto; QUAL linha é a de destaque (primeira, do meio ou a última); se a fonte é "
        "serifada ou sem serifa, larga ou condensada; quantas linhas; quanto do quadro o texto ocupa; onde fica a pessoa "
        "e o gesto das mãos; objetos que aparecem sempre (mesa, Bíblia, xícara, vela etc.).")}]
    for r in m["refs"]:
        arq = arquivo_ref(canal, r)
        tipo = {"jpg": "jpeg"}.get(arq.rsplit(".", 1)[-1], arq.rsplit(".", 1)[-1])
        with open(arq, "rb") as f:
            conteudo.append({"type": "image_url", "image_url": {"url": f"data:image/{tipo};base64," + base64.b64encode(f.read()).decode()}})
    r = olhar_json(conteudo)
    for k, _, _, _ in ITENS:
        v = r.get(k)
        if v:
            m["itens"][k]["texto"] = ", ".join(map(str, v)) if isinstance(v, list) else str(v)
    m["aprovado"] = False


def miniaturas_modelo(canal, sid, tam):
    """Caminhos das miniaturas salvas do modelo daquele tamanho (11/12/2026: vao junto para o ChatGPT copiar o layout)."""
    d = ler(canal)
    s = next((x for x in d["series"] if x["id"] == sid), None)
    if not s:
        return []
    out = []
    for r in (s["tamanhos"].get(tam) or {}).get("refs") or []:
        try:
            a = arquivo_ref(canal, r)
            if os.path.isfile(a):
                out.append(a)
        except Exception:
            pass
    return out


def personagem_fixo(canal, sid, tam):
    """13/12/2026 (usuario): virou Padrao de Capas = personagem e disposicao do texto ja decididos; so o fundo varia.
    Muda de pessoa so se "pode variar" estiver marcado no Personagem do modelo."""
    s = next((x for x in ler(canal)["series"] if x["id"] == sid), None)
    m = (s or {}).get("tamanhos", {}).get(tam)
    return bool(m and m["refs"] and not m["itens"]["personagem"].get("variar"))


def _arq_rodizio(canal):
    return os.path.join(_pasta(canal), "rodizio_moldes.json")


def moldes_da_vez(canal, sid, tam):
    """Rodizio das miniaturas aprovadas (13/12/2026, usuario): modelo 1, 2, 3, 4, 5 e volta ao 1, um por capa nova.
    Devolve [(numero, arquivo)] comecando pelo da vez; os outros sao a reserva, se o ChatGPT recusar a imagem."""
    a = list(enumerate(miniaturas_modelo(canal, sid, tam), 1))
    if not a:
        return []
    n = int((canais.ler_json(_arq_rodizio(canal)) or {}).get(f"{sid}|{tam}") or 0) % len(a)
    return a[n:] + a[:n]


def molde_usado(canal, sid, tam, numero):
    """So conta quando a capa saiu: a proxima capa usa o modelo seguinte."""
    d = canais.ler_json(_arq_rodizio(canal)) or {}
    d[f"{sid}|{tam}"] = numero
    canais.gravar_json(_arq_rodizio(canal), d)


def ler_padrao_do_thumbs(canal, olhar_json):
    """Modelo salvo pelo botao "Salvar como padrao" do Thumbs (12/12/2026): a IA le as miniaturas novas e preenche os
    campos. O usuario ja escolheu o padrao no Thumbs, entao ele continua aprovado. Sem IA agora: tenta na proxima."""
    if not olhar_json:
        return 0
    n = 0
    for s in ler(canal)["series"]:
        for tam, m in s["tamanhos"].items():
            if not m.get("ler_do_thumbs") or not m["refs"]:
                continue
            novo = json.loads(json.dumps(m))
            try:
                _ler_refs(canal, novo, olhar_json)
            except Exception:
                continue
            if not novo["itens"]["letra"]["texto"]:
                continue
            d = ler(canal)  # le de novo: o usuario pode ter mudado algo enquanto a IA olhava
            alvo = next((x for x in d["series"] if x["id"] == s["id"]), {"tamanhos": {}})["tamanhos"].get(tam)
            if alvo and alvo.get("ler_do_thumbs") and alvo["refs"] == m["refs"]:
                alvo["itens"], alvo["aprovado"] = novo["itens"], True
                alvo.pop("ler_do_thumbs", None)
                gravar(canal, d)
                n += 1
    return n


# ---------------- serie do tema ----------------
def _norm(x):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFD", str(x or "")).encode("ascii", "ignore").decode().lower()).split())


def serie_do_tema(d, t):
    """A escolhida na tela; senao, a que tem o nome no formato ou no titulo do tema; senao, nenhuma."""
    vivas = [s for s in d["series"] if not s.get("arquivada")]
    s = next((x for x in vivas if x["id"] == t.get("serie_capa")), None)
    if s:
        return s
    alvo = f" {_norm(t.get('formato_serie'))} | {_norm(t.get('titulo'))} "
    achadas = [x for x in vivas if _norm(x["nome"]) and f" {_norm(x['nome'])} " in alvo]
    if achadas:
        return max(achadas, key=lambda x: len(x["nome"]))
    aprovadas = [x for x in vivas if _aprovados(x)]
    if len(vivas) == 1 and aprovadas:
        return aprovadas[0]
    # 11/12/2026 (usuario: "qualquer coisa ele trava e pula"): "B Louvores" nao e o nome exato de "Selecao de Louvores".
    # Palavra forte em comum com UMA serie aprovada so -> e ela.
    fracas = {"de", "da", "do", "das", "dos", "e", "a", "o", "para", "com", "em"}
    pal = lambda x: {w for w in _norm(x).split() if len(w) > 2 and w not in fracas}
    tem = pal(t.get("formato_serie"))
    por_palavra = [x for x in aprovadas if pal(x["nome"]) & tem]
    if len(por_palavra) == 1:
        return por_palavra[0]
    return None


def _aprovados(s):
    return [t for t in TAMANHOS if s["tamanhos"].get(t, {}).get("aprovado")]


def canal_tem_modelo(canal):
    return any(_aprovados(s) for s in ler(canal)["series"] if not s.get("arquivada"))


def tamanhos_do_tema(canal, t):
    """09/12/2026, usuario: capa 9:16 so quando o tema tem Short na agenda (planejado ou ja programado no YouTube).
    Canal so de Shorts: o tema e o proprio Short, so 9:16.
    11/12/2026: tema de TESTE pode pedir os dois tamanhos no campo "capa_formatos" (o tema de teste nao entra na agenda)."""
    if t.get("capa_formatos"):
        return [x for x in TAMANHOS if x in t["capa_formatos"]]
    try:
        import agenda
        v = agenda.visao(canal)
        short = any(i.get("formato") == "short" and i.get("tema_id") == t.get("id") for i in v["itens"])
        if v.get("principal") == "short":
            return ["9:16"]
        return ["16:9", "9:16"] if short else ["16:9"]
    except Exception:
        return ["16:9"]


def do_tema(canal, t):
    """Para a tela da Producao: series do canal, a do tema e as miniaturas de referencia."""
    d = ler(canal)
    s = serie_do_tema(d, t)
    return {"series": [{"id": x["id"], "nome": x["nome"], "aprovados": _aprovados(x)} for x in d["series"] if not x.get("arquivada")],
            "serie": s["id"] if s else None, "precisa": tamanhos_do_tema(canal, t),
            "refs": {tm: s["tamanhos"][tm]["refs"] for tm in _aprovados(s)} if s else {}}


def escolher_serie(canal, tid, sid):
    d = temas.ler(canal)
    t = next((x for x in d["temas"] if x["id"] == tid), None)
    if not t:
        raise ValueError("Tema não encontrado.")
    t["serie_capa"] = sid or None
    temas.gravar(canal, d)


def escolher_serie_sozinho(canal, d, t, chat_json):
    """11/12/2026 (usuario: "tem que ser dinamico, sem mexer no app a cada tema"): o nome nao bateu -> a IA le o
    titulo/formato do tema e escolhe a serie APROVADA mais parecida; a escolha fica gravada no tema (editavel na tela).
    Sem IA: a unica aprovada, se so houver uma. Sem serie aprovada: None."""
    aprovadas = [x for x in d["series"] if not x.get("arquivada") and _aprovados(x)]
    if not aprovadas:
        return None
    s = aprovadas[0] if len(aprovadas) == 1 else None
    if not s and chat_json:
        lista = "\n".join(f"{i}. {x['nome']}" for i, x in enumerate(aprovadas, 1))
        try:
            r = chat_json(f"Um canal do YouTube tem estas séries de capa:\n{lista}\n\nTema novo: título "
                          f"\"{t.get('titulo', '')}\", formato \"{t.get('formato_serie') or ''}\", Short "
                          f"\"{t.get('titulo_short') or ''}\".\nQual série combina com este tema? Escolha sempre a "
                          'mais parecida. Responda só JSON: {"numero": N}') or {}
            n = int(r.get("numero"))
            s = aprovadas[n - 1] if 1 <= n <= len(aprovadas) else None
        except Exception:
            s = None
    if s and t.get("id"):
        try:
            escolher_serie(canal, t["id"], s["id"])
            import diario
            diario.anotar(f"Capa: série \"{s['nome']}\" escolhida sozinha para este tema (dá para trocar na etapa Capa).", t["id"])
        except Exception:
            pass
    return s


# ---------------- prompt ----------------
def _frase_short(t):
    f = re.sub(r"#\S+", "", str(t.get("titulo_short") or "").split("|")[0]).strip()
    if len(f.split()) > 6:  # capa pede poucas palavras: fica a ultima parte da frase (a promessa)
        f = re.split(r"[,:;?!.]\s+", f)[-1].strip()
    return f


# 09/12/2026, usuario: o app escreve o prompt com o mesmo metodo do Claude, so com texto (sem o usuario colar modelo):
# diretor de arte olha a miniatura salva e descreve a cena do video em detalhe; o fixo do modelo vai palavra por palavra.
DIRETOR = """Você é um diretor de arte de capas do YouTube. Escreva, em INGLÊS, o prompt para um gerador de imagem que
NÃO verá nenhuma imagem: tudo precisa estar dito por palavras. {olhe}
Escreva blocos detalhados, concretos e sem frases vagas (nada de "beautiful" solto):
"character": quem é, idade aproximada, pele, cabelo (cor, comprimento, movimento), roupa (peça, tecido, cor), expressão,
olhos, boca, posição das mãos e dedos, direção do corpo, enquadramento (se o modelo for sem personagem, o objeto principal);
"scene": primeiro plano, plano médio, horizonte, céu, elementos ligados ao assunto do vídeo;
"light": hora, de onde vem a luz, contraluz, brilhos, contraste, profundidade de campo;
"composition": em que parte do quadro fica cada coisa e quanto ocupa, área limpa para o texto, margens;
"typography": para cada linha da frase, o tamanho relativo, a cor, a fonte, o contorno, o brilho e a sombra; e o selo;
"linhas": a frase da capa quebrada em 2 a 4 linhas, com exatamente as mesmas palavras e pontuação.
O que está em FIXO é lei: detalhe sem contrariar. O que está em PODE VARIAR mantém o tipo e o estilo, mas muda conforme
o vídeo, sem repetir as combinações JÁ USADAS. Não escreva nenhum texto que não seja a frase e o selo.
Responda SÓ em JSON: {{"character": "...", "scene": "...", "light": "...", "composition": "...", "typography": "...",
"linhas": ["..."], "frase": "só se a frase vier vazia: 2 a 5 palavras no idioma do canal"}}"""


def _linhas(frase, linhas):
    """So aceita a quebra da IA se as palavras forem exatamente as da frase; senao o programa quebra em ate 3 linhas."""
    if isinstance(linhas, list) and linhas and " ".join(" ".join(map(str, linhas)).split()) == " ".join(frase.split()):
        return [str(x).strip() for x in linhas]
    p = frase.split()
    n = min(3, max(1, (len(p) + 1) // 2))
    q = max(1, -(-len(p) // n))
    return [" ".join(p[i:i + q]) for i in range(0, len(p), q)]


def _texto_selo(serie, selo):
    if not selo or _norm(selo).startswith(("sem ", "nenhum", "no ")):
        return ""
    g = re.search(r'["“]([^"”]+)["”]', selo)
    return g.group(1) if g else serie.upper()


def _junta(x):
    if isinstance(x, dict):
        return "; ".join(f"{k}: {_junta(v)}" for k, v in x.items())
    return "; ".join(map(_junta, x)) if isinstance(x, list) else str(x or "").strip()


def _dirigir(canal, m, pedido, chat_json, olhar_json):
    """Olha as miniaturas salvas do modelo (IA gratis); se nao der para olhar, escreve so pelos campos."""
    olhe = ("As imagens anexadas são capas deste modelo: descreva em palavras o mesmo estilo, acabamento, enquadramento, "
            "letras e cores, sem copiar a frase delas." if m["refs"] else "")
    texto = DIRETOR.format(olhe=olhe) + "\n\n" + pedido
    if m["refs"] and olhar_json:
        try:
            conteudo = [{"type": "text", "text": texto}]
            for r in m["refs"][:3]:
                arq = arquivo_ref(canal, r)
                ext = arq.rsplit(".", 1)[-1]
                with open(arq, "rb") as f:
                    conteudo.append({"type": "image_url", "image_url": {
                        "url": f"data:image/{'jpeg' if ext == 'jpg' else ext};base64," + base64.b64encode(f.read()).decode()}})
            r = olhar_json(conteudo)
            if isinstance(r, dict) and r.get("scene"):
                return r, True
        except Exception:
            pass
    r = chat_json(DIRETOR.format(olhe="") + "\n\n" + pedido)
    if not isinstance(r, dict) or not r.get("scene"):
        raise ValueError("A IA não devolveu o texto da capa. Tente de novo.")
    return r, False


def montar(canal, t, chat_json, usadas=(), olhar_json=None):
    """Monta os prompts a partir do modelo aprovado da serie do tema."""
    ler_padrao_do_thumbs(canal, olhar_json)
    d = ler(canal)
    s = serie_do_tema(d, t) or escolher_serie_sozinho(canal, d, t, chat_json)
    if not s:
        raise ValueError("O canal ainda não tem nenhum modelo de capa aprovado (Identidade > Padrão de Capas).")
    import ano
    quando = ano.ref(t.get("agendado_para") or temas.postagem_de(canal).get(t.get("id")),
                     t.get("titulo"), s["nome"], canais.ficha(canal).get("nome"))  # a capa mostra o ano em que vai ao ar
    precisa = tamanhos_do_tema(canal, t)
    tams = [x for x in _aprovados(s) if x in precisa]
    # 09/12/2026, usuario: tema com Short agendado SEMPRE tem o prompt 9:16. Sem aprovacao, usa o que o 9:16 ja tem
    # (campos ou miniatura); se estiver vazio, a identidade do 16:9 aprovado.
    if "9:16" in precisa and "9:16" not in tams and _aprovados(s):
        v = s["tamanhos"]["9:16"]
        if not (v["refs"] or any(i["texto"] for i in v["itens"].values())):
            s["tamanhos"]["9:16"] = s["tamanhos"]["16:9"]
        tams.append("9:16")
    if not tams:
        raise ValueError(f"A série \"{s['nome']}\" ainda não tem o modelo {' e '.join(precisa)} aprovado. Abra a aba Padrão de Capas e aprove.")
    textos = {"16:9": str(t.get("frase_capa") or "").strip(),
              "9:16": str(t.get("frase_capa_short") or "").strip() or _frase_short(t)}
    import idioma as _id
    idioma = _id.do_canal(canal)
    for tm in textos:  # frase herdada em outro idioma: a IA escreve uma no idioma do canal
        if _id.errado(textos[tm], idioma, 2):
            textos[tm] = ""
    saida, variacoes, olhou = {}, {}, True
    for tm in tams:
        m = s["tamanhos"][tm]
        itens = {k: {**i, "texto": ano.corrigir(i.get("texto", ""), quando), "opcoes": ano.corrigir(i.get("opcoes", ""), quando)}
                 for k, i in m["itens"].items()}  # selo "Selecao 2025" salvo no modelo sai com o ano certo
        textos[tm] = ano.corrigir(textos[tm], quando)
        destaque = str(t.get("dourado" if tm == "16:9" else "dourado_short") or "").strip()
        selo = _texto_selo(s["nome"], itens["selo"]["texto"])
        pedido = (f"TEMA DO VÍDEO: {t.get('titulo')}\nSÉRIE: {s['nome']}\n{_id.regra(idioma)}\n{ano.regra(quando)}\nTAMANHO: {tm}\n"
                  f"FRASE DA CAPA: {textos[tm]}\nPALAVRA EM DESTAQUE: {destaque or '(escolha a mais forte)'}\n"
                  f"SELO: {selo or '(sem selo)'}\n"
                  "FIXO: " + json.dumps({n: itens[k]["texto"] for k, n, _, _ in ITENS if not itens[k]["variar"] and itens[k]["texto"]}, ensure_ascii=False) +
                  "\nPODE VARIAR: " + json.dumps({n: {"base": itens[k]["texto"], "variacoes_permitidas": itens[k]["opcoes"]}
                                                  for k, n, _, _ in ITENS if itens[k]["variar"]}, ensure_ascii=False) +
                  f"\nJÁ USADAS: {json.dumps([u.get(tm) for u in list(usadas)[-6:] if u.get(tm)], ensure_ascii=False)}")
        r, viu = _dirigir(canal, m, pedido, chat_json, olhar_json)
        olhou = olhou and (viu or not m["refs"])
        r = {k: [ano.corrigir(x, quando) for x in v] if isinstance(v, list) else ano.corrigir(v, quando) for k, v in r.items()}
        frase = textos[tm] or str(r.get("frase") or "").strip()
        if not frase:  # a IA esqueceu: pede mais uma vez; se esquecer de novo, usa o comeco do titulo (13/12/2026)
            r2, _ = _dirigir(canal, m, pedido + "\nA FRASE ESTÁ VAZIA: escreva \"frase\" com 2 a 5 palavras.", chat_json, olhar_json)
            frase = ano.corrigir(str(r2.get("frase") or "").strip(), quando)
        if not frase:
            frase = " ".join(re.sub(r"[^\w\s'’-]", " ", str(t.get("titulo") or "").split("|")[0]).split()[:6])
        if not frase:
            raise ValueError("Faltou a frase da capa. Tente de novo.")
        preso = bool(m["refs"]) and not itens["personagem"]["variar"]
        if preso:  # a pessoa e o texto vem da miniatura anexada: a IA so descreve o fundo, nunca inventa outra pessoa
            r["character"] = ("the EXACT SAME person as in the attached template image: same face, same age, same skin, same hair "
                              "and beard (shape, length and color), same hat and accessories, same outfit and colors, same "
                              "objects, same place and framing. Never another person, never another outfit.")
            r["composition"] = "identical to the attached template image (person, text block and badge in the same places)."
            r["typography"] = "identical to the attached template image (same font, size of each line, colors, outline, ornaments)."
        variacoes[tm] = {"personagem": _junta(r.get("character")), "cenario": _junta(r.get("scene"))}
        L = ["Generate this image now.",
             f"FORMAT: {tm} ({'1280x720' if tm == '16:9' else '1080x1920'}), photorealistic cinematic YouTube thumbnail, "
             "ultra sharp, readable on a small phone screen."]
        for chave, rotulo in (("character", "CHARACTER"), ("scene", "SCENE"), ("light", "LIGHT"),
                              ("composition", "COMPOSITION"), ("typography", "TYPOGRAPHY")):
            if _junta(r.get(chave)):
                L.append(f"{rotulo}: {_junta(r.get(chave))}")
        fixos = [f"- {rotulo}: {itens[k]['texto']}" for k, _, rotulo, _ in ITENS
                 if not itens[k]["variar"] and itens[k]["texto"] and k != "nunca"]
        if fixos:
            L += ["CHANNEL IDENTITY, MANDATORY (if anything above disagrees, this wins):"] + fixos
        linhas = _linhas(frase, r.get("linhas"))
        L.append(f"TEXT, write exactly with these accents and no other changes, in {len(linhas)} lines: " +
                 " / ".join(f'line {i + 1}: "{x}"' for i, x in enumerate(linhas)) + "." +
                 (f' The word "{destaque}" is the highlight: biggest, in the highlight color.' if destaque else ""))
        L.append(f'SERIES BADGE: write exactly "{selo}" in the badge. No other text anywhere.' if selo else "No other text anywhere.")
        L.append(ano.regra_imagem(quando))
        L.append("AVOID: " + "; ".join(x for x in (itens["nunca"]["texto"], "misspelled or extra text", "watermarks, logos",
                                                   "deformed hands or face") if x))
        saida[tm] = {"prompt": "\n".join(L), "texto": frase}
    h, v = saida.get("16:9") or {}, saida.get("9:16") or {}
    return {"prompt_imagem": h.get("prompt", ""), "texto_capa": h.get("texto", ""), "prompt_vertical": v.get("prompt", ""),
            "texto_vertical": v.get("texto", ""), "serie": s["id"], "serie_nome": s["nome"], "variacoes": variacoes,
            "olhou_miniatura": olhou, "como_escrever": "", "mudancas_aplicadas": []}
