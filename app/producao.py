"""PRODUCAO PASSO A PASSO de um tema (Fase 4, 03/12/2026).

Base: a RECEITA aprovada do canal modelo (modelo.receita) + o tema (titulo, titulo_short, campeao).
Cada etapa gera textos prontos para copiar e guarda na pasta do tema:
    03_Temas\\T0X_<tema>\\ 01_Audio 02_Capa 03_Cenas 04_SEO 05_Montagem 06_Video_Final
Etapas: audio, capa, cenas, seo, montagem, video_final. A IA de texto e a do Modela (Groq primeiro, gratis).
O app nunca apaga nada aqui; so cria arquivos dentro da pasta do tema.
"""
import json
import os
import re
import shutil
import time
import unicodedata

import canais
import modelo
import midia
import pastas
import temas

# 09/12/2026 (usuario): o SEO vem DEPOIS da montagem (os capitulos so existem com o video montado)
ETAPAS = [("capa", "🖼 Capa"), ("audio", "🎵 Áudio"), ("cenas", "🎞 Cenas"), ("montagem", "🎬 Montagem"),
          ("seo", "🔎 SEO"), ("video_final", "✅ Vídeo final")]
EXT_AUDIO = (".mp3", ".wav", ".m4a")
EXT_IMG = (".png", ".jpg", ".jpeg", ".webp")
EXT_VIDEO = (".mp4", ".mov", ".mkv")


def _slug(t):
    t = unicodedata.normalize("NFD", t or "").encode("ascii", "ignore").decode()
    return (re.sub(r"[^A-Za-z0-9]+", "_", t).strip("_") or "tema")[:40]


def _tema(canal, tid):
    d = temas.ler(canal)
    t = next((x for x in d["temas"] if x["id"] == tid), None)
    if not t:
        raise ValueError("Tema não encontrado.")
    return d, t


def pasta_tema(canal, tid):
    """Cria (se faltar) a pasta do tema com as 6 subpastas. Numero T01, T02... na ordem em que entram na producao."""
    with temas.TRAVA:
        d, t = _tema(canal, tid)
        mudou = _pasta_propria(canal, d, t)
        if t.get("situacao") == "sugerido":
            t["situacao"], t["produzindo_em"], mudou = "produzindo", time.strftime("%d/%m/%Y"), True
        if mudou:
            temas.gravar(canal, d)
    return t["pasta"], t


TRABALHO = os.environ.get("MODELA_TRABALHO") or r"C:\Modela_Trabalho"


def _vazia(pasta):
    return not any(fs for _, _, fs in os.walk(pasta))


def _pasta_propria(canal, d, t):
    """A pasta DESTE tema com as 6 subpastas, igual para qualquer canal: C:\\Modela_Trabalho\\<Canal>\\03_Temas\\T0X_<tema>.
    11/12/2026 (usuario): fica fora do OneDrive, onde a sincronizacao nao trava os arquivos; depois de postado o tema vai
    inteiro para a pasta do canal (arquivar_tema). Nunca divide pasta com outro tema. Devolve True se algo mudou."""
    base = os.path.join(TRABALHO, os.path.basename(canais.pasta_do_canal(canal)), pastas.NOVO["temas"])
    chave = lambda p: os.path.normcase(os.path.abspath(p))
    antes = t.get("pasta")
    if antes and any(o is not t and o.get("pasta") and chave(o["pasta"]) == chave(antes) for o in d["temas"]):
        t["pasta"] = ""
    if not t.get("pasta") or not os.path.isdir(t["pasta"]):
        # sugestao descartada que nunca recebeu arquivo: a pasta vazia dela passa para este tema (nao sobra pasta a toa)
        sobra = next((o for o in d["temas"] if o is not t and o.get("situacao") == "descartado" and o.get("numero") and o.get("pasta")
                      and chave(os.path.dirname(o["pasta"])) == chave(base) and os.path.isdir(o["pasta"]) and _vazia(o["pasta"])),
                     None) if not t.get("numero") else None
        if sobra:
            t["numero"] = sobra["numero"]
        n = t.get("numero") or max([x.get("numero") or 0 for x in d["temas"]] + [0]) + 1
        t["numero"] = n
        t["pasta"] = os.path.join(base, f"T{n:02d}_{_slug(t['titulo'])}")
        if sobra:
            if not os.path.exists(t["pasta"]):
                os.rename(sobra["pasta"], t["pasta"])
            sobra.pop("pasta")
            sobra.pop("numero")
    for s in pastas.TEMA.values():
        if not midia.ligada(os.path.join(t["pasta"], s)):
            os.makedirs(os.path.join(t["pasta"], s), exist_ok=True)
    try:  # audios, imagens e videos fora do OneDrive (15/12/2026)
        if os.path.normcase(os.path.abspath(t["pasta"])).startswith(os.path.normcase(os.path.abspath(TRABALHO)) + os.sep):
            midia.ligar(t["pasta"], *_nomes_midia(canal, t))
    except OSError as e:
        import diario
        diario.erro("Pasta do tema: não consegui ligar às pastas Músicas, Imagens e Vídeos", e, t.get("id"))
    return t["pasta"] != antes


def _nome_midia(s):
    """Mesmo nome que o app ja usa em Musicas\\<Canal>\\<Tema> (sem acento e sem espaco)."""
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", s).strip("_")
    return re.sub(r"_+", "_", s)[:80] or "Sem_nome"


def _nomes_midia(canal, t):
    f = canais.ficha(canal) or {}
    nome = f.get("nome") or os.path.basename(canais.pasta_do_canal(canal) or "") or canal
    return _nome_midia(nome), _nome_midia(t.get("titulo") or t.get("id"))


def preparar_pastas(canal, d):
    """Cada tema ativo do canal com a sua pasta pronta. Nao muda a situacao do tema. Disco com problema nao impede de
    guardar a lista de temas: a pasta e tentada de novo na proxima vez."""
    n = 0
    if not canais.pasta_do_canal(canal):
        return 0
    for t in d.get("temas") or []:
        if t.get("situacao") in ("sugerido", "produzindo"):
            try:
                n += bool(_pasta_propria(canal, d, t))
            except OSError as e:
                import diario
                diario.erro("Pasta do tema: não consegui criar agora", e, t.get("id"))
    return n


def _md5(arq):
    import hashlib
    h = hashlib.md5()
    with open(arq, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def para_arquivar(canal):
    """Temas com a postagem inteira feita (nenhum passo faltando) cuja pasta ainda esta em C:/Modela_Trabalho."""
    raiz = os.path.normcase(os.path.abspath(TRABALHO)) + os.sep
    return [t["id"] for t in temas.ler(canal)["temas"] if t.get("situacao") == "produzido" and not t.get("arquivado") and os.path.isdir(t.get("pasta") or "")
            and os.path.normcase(os.path.abspath(t["pasta"])).startswith(raiz)
            and ja_no_youtube(t["pasta"]) and not faltas_postagem(t["pasta"])]


def arquivar_tema(canal, tid):
    """Tema postado (15/12/2026): os arquivos pesados vao para Musicas, Imagens e Videos (midia.ligar, com conferencia);
    a pasta do tema continua em C:/Modela_Trabalho e o OneDrive recebe so textos, registros e capa.
    Tema que ja esta na pasta do canal: nada a fazer. Devolve a frase do resultado."""
    import diario
    d, t = _tema(canal, tid)
    origem = t.get("pasta") or ""
    if t.get("arquivado") or not origem or not os.path.isdir(origem):
        return ""
    raiz = os.path.normcase(os.path.abspath(TRABALHO))
    if not os.path.normcase(os.path.abspath(origem)).startswith(raiz + os.sep):
        return ""
    destino = os.path.join(pastas.sub(canais.pasta_do_canal(canal), "temas"), os.path.basename(origem))
    midia.ligar(origem, *_nomes_midia(canal, t), mover=True)  # pesados: Musicas, Imagens e Videos deste PC
    midia.copiar_leves(origem, destino)  # OneDrive: so textos, registros e capa
    d, t = _tema(canal, tid)
    t["arquivado"] = True
    temas.gravar(canal, d)
    msg = ("Áudios em Músicas, imagens em Imagens e vídeos em Vídeos deste PC; no OneDrive ficaram só textos, "
           f"registros e capa ({os.path.basename(destino)}).")
    diario.anotar(msg, tid)
    return msg


def _sub(pasta, k):
    return os.path.join(pasta, pastas.TEMA[k])


def _arqs(pasta, k, ext):
    p = _sub(pasta, k)
    return sorted(f for f in os.listdir(p) if f.lower().endswith(ext)) if os.path.isdir(p) else []


def _ler(pasta, k):
    return canais.ler_json(os.path.join(_sub(pasta, k), f"{k}.json")) or {}


def _gravar(pasta, k, dados, texto):
    p = _sub(pasta, k)
    os.makedirs(p, exist_ok=True)
    dados["gerado_em"] = time.strftime("%d/%m/%Y %H:%M")
    atual = os.path.join(p, f"{k}.json")
    if os.path.exists(atual):  # nunca perde a versao anterior: guarda uma copia com a data antes de trocar
        ant = os.path.join(p, "anteriores")
        os.makedirs(ant, exist_ok=True)
        import shutil
        shutil.copy2(atual, os.path.join(ant, f"{k}_{time.strftime('%Y-%m-%d_%H%M%S')}.json"))
    canais.gravar_json(atual, dados)
    with open(os.path.join(p, f"LEIA_{k.upper()}.txt"), "w", encoding="utf-8") as f:
        f.write(texto)
    return dados


def estado(canal, tid):
    pasta, t = pasta_tema(canal, tid)
    rec = modelo.receita(canal)
    et = []
    try:
        if _arqs(pasta, "audio", EXT_AUDIO):
            calibrar(canal, pasta)
        atualizar_tempos(canal, pasta, t)
    except Exception as e:
        import diario
        diario.erro("Áudio: não consegui atualizar o tempo calculado", e, tid)
    for k, nome in ETAPAS:
        g = _ler(pasta, k)
        arqs = {"audio": _arqs(pasta, "audio", EXT_AUDIO), "capa": _arqs(pasta, "capa", EXT_IMG),
                "cenas": _arqs(pasta, "cenas", EXT_IMG + EXT_VIDEO), "video_final": _arqs(pasta, "video_final", EXT_VIDEO)}.get(k, [])
        if k == "video_final":
            feito = bool(arqs)
        elif k in ("audio", "capa", "cenas"):
            feito = bool(arqs) or bool(g.get("pronto"))
        else:
            feito = bool(g.get("pronto"))
        if k == "audio" and arqs:
            g = {**g, "reais": calibrar(canal, pasta), "fator_atual": fator_tempo(canal)}
        if k == "audio":
            g = {**g, "trecho_short": trecho_salvo(pasta), "suno": suno_geradas(pasta)}
        if k == "capa":
            import capas
            import capa_robo
            g = {**g, "modelos": capas.do_tema(canal, t), "previas": capa_robo.previas(pasta),
                 "preferida": (canais.config_canal(canal).get("capa") or {}).get("criador", "")}
        if k == "cenas":
            import cenas_letra
            op = cenas_letra.opcoes(canal, t)
            seg = cenas_letra.duracao(pasta, rec)
            import cenas_robo
            esc = canais.ler_json(os.path.join(_sub(pasta, "cenas"), "cenas_escolhidas.json")) or {}
            g = {**g, "opcoes": op, "duracao_s": round(seg), "quantas": cenas_letra.quantidade(seg, op),
                 "fontes": cenas_robo.FONTES, "fonte_canal": cenas_robo.fonte_do_canal(canal),
                 "baixadas": {str(x["cena"]): x for x in esc.get("escolhas") or []}}
        if k == "seo":
            import studio_dicas
            g = {**g, "studio_pedido": studio_dicas.estado().get("pedido"), "cap_tem": bool(minutagem_tema(pasta)), "cap_ligado": capitulos_ligado(canal, pasta),
                 "cap_padrao_canal": (canais.config_canal(canal).get("seo") or {}).get("capitulos"),
                 "playlist": playlist_do_canal(canal)}
        if k == "montagem":
            import conferencia
            g = {**g, "folhas": conferencia.ler(pasta), "compressao": compressao(canal),
                 "interrompida": canais.ler_json(os.path.join(_sub(pasta, "montagem"), "interrompida.json")) or None}
        et.append({"id": k, "nome": nome, "gerado": g, "arquivos": arqs, "feito": feito,
                   "pasta": _sub(pasta, k)})
    atual = next((e["id"] for e in et if not e["feito"]), None)
    return {"tema": t, "pasta": pasta, "etapas": et, "atual": atual, "opcoes_audio": opcoes_audio(rec, t, padrao_canal(canal)),
            "tipos_musica": tipos_musica(canal, rec),
            "receita_ok": bool(rec.get("aprovada")), "modos": __import__("automatico").modos(canal), "modelo": (canais.ficha(canal).get("modelo") or {}).get("nome")}


def _padrao_descricao(canal, chat_json, avisar=lambda *a: None):
    """Como e a descricao do video NESTE canal: o padrao achado na modelagem (12/12/2026, usuario). Nada fixo por nicho."""
    import modelo
    partes = modelo.receita(canal).get("descricao_padrao")
    if partes is None:
        avisar(2, "Aprendendo o padrão das descrições do canal modelo…")
        try:
            import servidor
            pid = servidor._perfil_do_canal(canal)["id"]
            partes = modelo.aprender_descricao(canal, lambda rec, **pr: servidor._yt(pid, rec, **pr), chat_json)
        except Exception as e:  # sem conexao agora: usa a ordem simples e tenta de novo no proximo tema
            import diario
            diario.erro("SEO: não consegui ler o padrão das descrições do canal modelo; usei a ordem simples", e)
    if isinstance(partes, str):
        partes = [x for x in partes.split("\n") if x.strip()]
    if partes:
        txt = ("Siga este padrão, achado nos vídeos campeões do canal modelo: mesmas partes, mesma ordem, e citação, emoji, "
               "pergunta, convite e hashtags só onde ele usa. Escreva tudo com palavras próprias, sobre o conteúdo DESTE vídeo; não "
               "copie frases, nomes nem links do modelo:\n" + "\n".join(f"{i + 1}) {p}" for i, p in enumerate(partes)))
    else:
        txt = ("O canal modelo não tem um padrão de descrição conhecido. Use: 1) o tema como a pessoa pesquisa; 2) dois parágrafos "
               "curtos sobre o conteúdo deste vídeo; 3) convite para comentar e se inscrever; 4) 3 hashtags.")
    return ("\n\nPADRÃO DA DESCRIÇÃO:\n" + txt + "\nAntes das hashtags (ou no fim, se não houver), ponha uma linha avisando do "
            "apoio de inteligência artificial.")


def _base(canal, t):
    rec = modelo.receita(canal)
    if not rec.get("aprovada"):
        raise ValueError("Aprove primeiro a receita do canal modelo (clique na caixa Canal modelo no alto → 🔬 Receita).")
    campos = {k: rec.get(k) for k in ("resumo", "formato", "duracao_media_min", "faixas_por_video", "duracao_faixa",
                                       "estrutura", "voz", "fala", "ritmo", "clima", "instrumentos", "temas_das_letras",
                                       "frases_que_se_repetem", "estilo_nuivi", "titulos_padrao", "video_cenas",
                                       "video_estilo", "video_variar", "capa_padrao", "capa_texto", "capa_cores",
                                       "capa_variar") if rec.get(k)}
    import idioma
    cod = idioma.do_canal(canal)
    import ano
    quando = ano.ref(t.get("agendado_para") or temas.postagem_de(canal).get(t.get("id")), t.get("titulo"), t.get("formato_serie"), canais.ficha(canal).get("nome"))
    return rec, f"""{idioma.regra(cod)}
{ano.regra(quando)}

TEMA DO VÍDEO: {t['titulo']}
TÍTULO DO SHORT: {t.get('titulo_short') or '(não definido)'}
MODELADO DO VÍDEO CAMPEÃO: {(t.get('campeao') or {}).get('titulo') or '(não informado)'}
{('ORIENTAÇÃO DESTE TEMA (obrigatória): ' + t['orientacao']) if t.get('orientacao') else ''}
RECEITA APROVADA DO CANAL MODELO (siga a fórmula, mas NUNCA copie letras, frases ou capas):
{json.dumps(campos, ensure_ascii=False, indent=1)}

LEMBRE: {idioma.regra(cod)}{MARCAS_FORA if idioma.base(cod) != "pt" else ""}"""


# fora do portugues a Suno entende melhor as marcas em ingles; o app le as duas
MARCAS_FORA = (" As marcas entre colchetes ficam em inglês: [Spoken] no lugar de [Fala], [Verse 1], [Pre-Chorus], [Chorus], "
               "[Bridge] e [Outro] no lugar de [Final].")


def _marca(x):
    """Nome da parte sempre no jeito que o app conhece ([Chorus] -> [refrão]), so para as contas."""
    x = (x or "").split("\n")[0].strip().lower()
    for a, b in (("pre-chorus", "pré-refrão"), ("pre chorus", "pré-refrão"), ("chorus", "refrão"), ("verse", "verso"),
                 ("bridge", "ponte"), ("outro", "final"), ("spoken", "fala")):
        x = x.replace(a, b)
    return x


def letras_no_idioma(faixas, cod, chat_json):
    """Confere cada letra nova; a que veio em outro idioma (ou misturada) e reescrita 1 vez. Devolve a lista com None no
    lugar da que continuou errada (o app escreve de novo so essa)."""
    import idioma
    out = []
    for f in faixas:
        if isinstance(f, dict) and idioma.letra_errada(f, cod):
            try:
                r = chat_json(f"{idioma.regra(cod)}\n\nA música abaixo saiu no idioma errado ou misturado. Reescreva o título e a letra "
                              f"INTEIROS em {idioma.nome(cod)}, com o mesmo sentido, as mesmas partes e o mesmo número de linhas, cantável e "
                              "com rima natural. As marcas entre colchetes ficam iguais. Responda SÓ em JSON "
                              '{"titulo": "...", "letra": "..."}' + f"\n\nTÍTULO: {f.get('titulo')}\n{f.get('letra')}")
                if isinstance(r, dict) and r.get("letra"):
                    f = {**f, "titulo": r.get("titulo") or f.get("titulo"), "letra": _quebrar(str(r["letra"]))}
            except Exception:
                pass
            if idioma.letra_errada(f, cod):
                f = None
        out.append(f)
    return out


def refazer_idioma_errado(canal, tid):
    """Letras ja escritas em outro idioma, de quando a regra nao existia: volta para a fila de escrita SO o que ainda nao foi
    criado na Suno nem tem audio. Nada se perde: a versao antiga fica em 01_Audio\\anteriores. Devolve quantas saem."""
    import idioma
    pasta, _ = pasta_tema(canal, tid)
    g = _ler(pasta, "audio")
    fx = g.get("faixas") or []
    cod = idioma.do_canal(canal)
    ruins = [i for i, f in enumerate(fx) if idioma.letra_errada(f, cod)]
    if not ruins:
        return 0
    if not suno_geradas(pasta) and not _arqs(pasta, "audio", EXT_AUDIO):
        ruins = list(range(len(fx)))  # nada criado ainda: refaz o conjunto inteiro, com titulos novos
    else:
        feitas = suno_geradas(pasta)
        ruins = [i for i in ruins if _chave(fx[i].get("titulo") or "") not in feitas]
    if not ruins:
        return 0
    p = _sub(pasta, "audio")
    ant = os.path.join(p, "anteriores")
    os.makedirs(ant, exist_ok=True)
    canais.gravar_json(os.path.join(ant, f"audio_{time.strftime('%Y-%m-%d_%H%M%S')}_outro_idioma.json"), g)
    canais.gravar_json(os.path.join(p, "audio_parcial.json"),
                       {"n": len(fx), "faixas": [None if i in ruins else {**f, "mantida": True} for i, f in enumerate(fx)]})
    canais.gravar_json(os.path.join(p, "audio.json"), {**g, "faixas": []})
    return len(ruins)


PEDIDOS = {
    "audio": """Escreva o ÁUDIO deste vídeo para um gerador de música com IA (NUIVI/Suno), seguindo a receita.
Crie EXATAMENTE {n} faixa(s) que somem cerca de {tot} minutos. Letras ORIGINAIS, no idioma do canal, sobre o tema.
A letra tem que ter tamanho para a duração: para ~4 a 5 min use [Fala] curta (se a receita tiver fala), [Verso 1] (4 linhas),
[Pré-Refrão] (2 linhas), [Refrão] (4 linhas), [Verso 2] (4 linhas), [Refrão], [Ponte] (4 linhas), [Refrão] e [Final] (2 linhas).
TODO trecho FALADO (oração, clamor ou declaração falada), em qualquer ponto, vem sob a própria marca [Fala].
FORMATO: cada marca sozinha numa linha, cada verso cantado numa linha própria, uma linha em branco entre as partes
(use 
 no JSON). Nunca tudo num parágrafo só.
Sem emoji. Nunca escreva "d'Ele". Responda SÓ em JSON:
{{"faixas": [{{"titulo": "...", "estilo": "estilo curto em inglês (gênero, voz, instrumentos, clima, BPM)", "letra": "letra completa com as marcas", "duracao_alvo": "ex.: 4:30"}}],
 "conferir": ["3 a 5 itens para conferir ao ouvir o áudio pronto"]}}""",
    "capa": """Crie a CAPA (thumbnail 16:9, 1280x720) deste vídeo seguindo a fórmula das capas da receita, aplicando as
mudanças de "capa_variar" para NÃO parecer cópia. Sem emoji.
O "prompt_imagem" vai colado direto num gerador de imagem, então precisa ser MINUCIOSO e completo, em inglês, com
pelo menos 250 palavras, começando por "Generate this image now. There is no reference image." e descrevendo, em
blocos separados por linha: 1) FORMAT (16:9, estilo fotográfico/ilustração, qualidade); 2) CHARACTER (se a fórmula tiver:
idade, aparência, cabelo, roupa com cores, expressão, pose, mãos, para onde olha; se não tiver, o objeto principal);
3) SCENE (primeiro plano, meio, horizonte, céu); 4) LIGHT (de onde vem, hora do dia, contraste); 5) COLORS (paleta
exata); 6) COMPOSITION (onde fica cada elemento, em que lado, enquadramento, área livre para o texto);
7) TEXT (o texto EXATO entre aspas, no idioma do canal, quantas linhas, fonte, cor de cada linha, contorno/sombra,
posição e tamanho; escreva sem erros e sem nenhum outro texto na imagem); 8) AVOID (o que não pode aparecer).
Responda SÓ em JSON:
{{"prompt_imagem": "o prompt completo como descrito",
 "texto_capa": "as poucas palavras que vão escritas na capa, no idioma do canal",
 "como_escrever": "cor, fonte, posição do texto",
 "mudancas_aplicadas": ["o que foi mudado em relação ao canal modelo"]}}""",
    "cenas": """Crie as CENAS do vídeo seguindo "video_cenas" e "video_estilo" da receita, com as mudanças de "video_variar".
São {n} cenas (cerca de {tot} minutos). As cenas acompanham o tema e a ordem da letra; a 1ª prende a atenção.
Divida o vídeo em FASES (abertura que prende, desenvolvimento, ápice/clímax, encerramento) e escolha cada cena pelo
clima da fase e pelo trecho da letra. Faça CONTRASTE entre cenas vizinhas: alterne plano aberto e fechado, luz/cor
(quente e fria, clara e mais escura; cena triste só se o tema do canal pedir), elemento principal (céu, água, pessoas, objeto) — nunca duas
seguidas parecidas. Responda SÓ em JSON:
{{"cenas": [{{"n": 1, "fase": "abertura / desenvolvimento / ápice / encerramento", "prompt": "prompt em inglês para gerar a imagem/vídeo 16:9, sem texto",
 "busca": "2 a 4 palavras em inglês para achar foto/vídeo pronto num banco (ex.: waterfall sunrise)",
 "contraste": "o que muda em relação à cena anterior (plano, luz, cor, elemento)",
 "movimento": "zoom lento / câmera parada / pan…", "trecho": "parte da letra que ela acompanha"}}],
 "legenda": "como fica a letra na tela"}}""",
    "seo": """Crie o SEO do vídeo LONGO e do SHORT para o YouTube, no idioma do canal, a partir do tema e do conteúdo.
Títulos sem emoji. O título do Short termina com "#shorts". Não invente números. Na descrição NÃO escreva capítulos,
minutagem nem links (o app põe os capítulos verdadeiros do vídeo montado). Responda SÓ em JSON:
{{"titulo": "...", "descricao": "com linha em branco entre as partes, seguindo o PADRÃO DA DESCRIÇÃO informado abaixo",
 "tags": ["10 a 15 tags"], "titulo_short": "... #shorts", "descricao_short": "2 linhas, no mesmo estilo",
 "comentario_fixado": "1 frase convidando a comentar"}}""",
}


# ---------------- tags com busca real (10/12/2026, usuario: tags genericas e zeradas) ----------------
PAIS = {"pt": "BR", "en": "US", "es": "ES", "fr": "FR", "de": "DE", "it": "IT"}


def sugestoes_youtube(termo, cod="pt-BR"):
    """O que o YouTube completa quando alguem digita o termo (gratis, sem login)."""
    import requests
    try:
        r = requests.get("https://suggestqueries.google.com/complete/search", timeout=8,
                         params={"client": "firefox", "ds": "yt", "hl": cod, "gl": PAIS.get(cod.split("-")[0], "US"), "q": termo})
        r.encoding = r.encoding or "utf-8"
        return [x for x in r.json()[1] if isinstance(x, str)]
    except Exception:
        return []


def _norm_tag(x):
    import unicodedata
    x = unicodedata.normalize("NFKD", str(x)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", x.lower().strip())


def _biblioteca_vidiq():
    """Volumes ja pesquisados no vidIQ e guardados neste PC (memoria_vidiq). Ler nao gasta credito. Sem o arquivo: {}."""
    for arq in (os.environ.get("VIDIQ_BANCO") or "", r"C:\agente-video\memoria_vidiq\banco_vidiq.json"):
        if arq and os.path.isfile(arq):
            try:
                with open(arq, encoding="utf-8") as f:
                    b = json.load(f).get("biblioteca") or {}
                out = {}
                for it in b.values():
                    h = [x for x in it.get("historico") or [] if x.get("volume") is not None]
                    if h:
                        out[_norm_tag(it.get("palavra", ""))] = h[-1]["volume"]
                return out
            except Exception:
                return {}
    return {}


def forca_busca(tag, buscar=sugestoes_youtube):
    """Sinal gratis de volume (11/12/2026, usuario: tags sem volume de busca). Quanto menos letras a pessoa precisa
    digitar para o YouTube completar com esta busca, mais gente procura por ela.
    3 = aparece com 40% das letras; 2 = com 70%; 1 = so digitando tudo; 0 = o YouTube nao sugere."""
    alvo = _norm_tag(tag)
    for nivel, parte in ((3, 0.4), (2, 0.7), (1, 1.0)):
        pref = tag[:max(3, int(round(len(tag) * parte)))]
        if alvo in {_norm_tag(x) for x in buscar(pref)}:
            return nivel
    return 0


def com_volume(cands, buscar=sugestoes_youtube, biblioteca=None):
    """Fica so com as buscas que tem volume: volume do vidIQ guardado (> 0) ou o YouTube completando com poucas letras
    (forca 2 ou 3). Devolve [(tag, motivo)] na ordem de mais procurada."""
    from concurrent.futures import ThreadPoolExecutor
    bib = _biblioteca_vidiq() if biblioteca is None else biblioteca
    def medir(t):
        v = bib.get(_norm_tag(t))
        if v is not None:
            return t, (v > 0), 10 + min(v, 10 ** 7) / 10 ** 6, f"vidIQ: {v} buscas/mês"
        f = forca_busca(t, buscar)
        return t, f >= 2, f, ["sem sugestão", "só com o texto inteiro", "com 70% das letras", "com 40% das letras"][f]
    with ThreadPoolExecutor(8) as ex:
        r = list(ex.map(medir, cands))
    return [(t, m) for t, ok, _, m in sorted(r, key=lambda x: -x[2]) if ok]


def tags_por_busca(titulo, tags, chat_json, buscar=sugestoes_youtube, biblioteca=None):
    """Troca as tags inventadas por buscas reais ligadas ao tema e descarta as que nao tem volume de busca.
    Sem sugestao ou sem resposta: usa as que havia, tambem sem as que nao tem volume (nenhuma com volume = nenhuma tag)."""
    sementes = [p.strip() for p in titulo.split("|") if p.strip()] + list(tags[:8])
    reais = list(dict.fromkeys(x for t in sementes for x in buscar(t)))[:120]
    if len(reais) < 8:
        boas = [t for t, _ in com_volume(list(tags), buscar, biblioteca)]
        return boas
    try:
        r = chat_json("Escolha de 15 a 25 tags para este vídeo do YouTube SOMENTE na lista de buscas reais abaixo (copie "
                      "igual). Só o que tem a ver com o conteúdo do vídeo; nada de nome de pessoa, canal, igreja, data ou "
                      "outro tema; sem palavra solta e genérica; sem repetir a mesma ideia. As mais específicas primeiro.\n"
                      f"VÍDEO: {titulo}\nBUSCAS REAIS:\n" + "\n".join(reais) + '\nResponda SÓ em JSON: {"tags": ["..."]}')
        escolhidas = [t for t in (r.get("tags") or []) if t in reais]
    except Exception:
        escolhidas = []
    if len(escolhidas) < 8:
        escolhidas = list(dict.fromkeys(escolhidas + list(tags)))
    boas = [t for t, _ in com_volume(escolhidas, buscar, biblioteca)]  # sem volume: sai (11/12/2026)
    return boas[:15]


def gerar(canal, tid, etapa, chat_json, avisar=lambda p, m: None):
    pasta, t = pasta_tema(canal, tid)
    if etapa == "montagem":
        return _montagem(canal, pasta, t)
    if etapa not in PEDIDOS:
        raise ValueError("Etapa desconhecida.")
    if etapa == "capa":  # Padrao de Capas (08/12/2026): modelo aprovado da serie manda; sem nenhum no canal, receita como antes
        import capas
        if capas.canal_tem_modelo(canal):
            ant = _ler(pasta, "capa")
            usadas = [x for x in (_ler(o.get("pasta") or "", "capa").get("variacoes") for o in temas.ler(canal)["temas"]
                                  if o.get("pasta") and o["id"] != tid) if x] + ([ant["variacoes"]] if ant.get("variacoes") else [])
            import ia
            r = capas.montar(canal, t, chat_json, usadas, ia.olhar_json)
            return _gravar(pasta, etapa, r, _texto(etapa, t, r))
    rec, base = _base(canal, t)
    cod = __import__("idioma").do_canal(canal)
    tot = float(rec.get("duracao_media_min") or 5)
    if etapa == "cenas":  # 09/12/2026: cenas pela letra, quantidade pelo tempo (ou cena unica)
        import cenas_letra
        r = cenas_letra.gerar(canal, pasta, t, rec, chat_json, avisar)
        return _gravar(pasta, etapa, r, _texto(etapa, t, r))
    if etapa == "audio":
        op = opcoes_audio(rec, t, padrao_canal(canal))
        if not op["voz"]:
            raise ValueError("Escolha a voz (campo Voz, acima do botão Gerar).")
        n = op["faixas"]
    else:
        trocas = 3
        m = re.search(r"(\d+)\s*(?:a\s*\d+\s*)?troca", str(rec.get("video_cenas") or ""))
        if m:
            trocas = max(1, int(m.group(1)))
        n = max(4, min(40, round(tot * trocas)))
    if etapa == "audio":
        base += (f"\nESCOLHAS DA TELA (valem mais que a receita): voz {op['voz']}; estilo: {op['estilo'] or '(o da receita)'}; "
                 f"{n} faixa(s).")
    plano = plano_variacao(rec, n, op) if etapa == "audio" else []
    extra = ("\n\nPLANO DE VARIAÇÃO (obrigatório: cada faixa com o seu ritmo e clima; a letra combina com eles):\n" +
             "\n".join(f"Faixa {i + 1}: {v['bpm']} BPM ({v['andamento']}), instrumento principal {v['principal']}, clima {v['clima']}"
                       for i, v in enumerate(plano))) if plano and n > 1 else ""
    if etapa == "audio" and n > 2:
        # 12 letras inteiras nao cabem numa resposta so da IA: pede de 2 em 2 ate completar (03/12/2026)
        # o que ja foi gerado fica guardado: se a IA parar (limite do dia), o proximo clique continua dali
        arq_parc = os.path.join(_sub(pasta, "audio"), "audio_parcial.json")
        parc = canais.ler_json(arq_parc) or {}
        if parc.get("opcoes") and parc["opcoes"] != op:  # mudou a voz/estilo na tela: o parcial antigo nao vale
            parc = {}
        elif not parc.get("faixas"):  # faixas ja geradas antes (e talvez ja gravadas na Suno) sao mantidas: so completa
            ja = (_ler(pasta, "audio").get("faixas") or [])[:n]
            if 0 < len(ja) < n:
                parc = {"n": n, "faixas": [{**f, "mantida": True} for f in ja]}
        r = {"conferir": parc.get("conferir")} if parc.get("conferir") else {}
        guardadas = (parc.get("faixas") if parc.get("n") == n else None) or []
        faixas = (guardadas + [None] * n)[:n]  # um lugar por faixa: o que faltar fica vazio
        titulos = (parc.get("titulos") or []) if parc.get("n") == n else []
        por = tot / n

        def guardar():
            canais.gravar_json(arq_parc, {"n": n, "faixas": faixas, "conferir": r.get("conferir"), "opcoes": op, "titulos": titulos})
        if len(titulos) < n and not all(faixas):
            # titulos primeiro (pedido curto): assim as letras podem ser escritas ao mesmo tempo sem se repetir
            avisar(4, f"Escolhendo os {n} títulos…")
            try:
                rt = chat_json(base + f"\n\nCrie {n} títulos de música diferentes entre si para esta coletânea, cada um com um "
                               "ângulo próprio do tema. Responda SÓ em JSON: {\"titulos\": [\"título — ângulo em poucas palavras\"]}")
                titulos = [titulo_da_faixa(str(x), t.get("titulo")) for x in rt.get("titulos") or []][:n]
                if __import__("idioma").errado(" ".join(titulos), cod):
                    titulos = []  # titulos em outro idioma puxariam a letra junto
            except Exception:
                titulos = []
        vagas = [i for i in range(n) if not faixas[i]]
        lotes = [vagas[i:i + 2] for i in range(0, len(vagas), 2)]

        revisao = []

        def escrever(idx):
            lote = [plano[i] for i in idx]
            pedido = (base + "\n\n" + PEDIDOS["audio"].format(n=len(idx), tot=round(por * len(idx), 1)) +
                      f"\n\nEstas são as faixas {' e '.join(str(i + 1) for i in idx)} de {n} da coletânea." +
                      (f" Títulos das outras faixas (NÃO repita títulos, refrões nem frases delas): "
                       f"{'; '.join(x for i, x in enumerate(titulos) if i not in idx)}." if titulos else "") +
                      "\nPLANO DESTAS FAIXAS:\n" + "\n".join(
                          f"Faixa {i + 1}: " + (f"título e ângulo: {titulos[i]}; " if i < len(titulos) else "") +
                          f"{v['bpm']} BPM ({v['andamento']}), instrumento principal {v['principal']}, clima {v['clima']}, "
                          f"PRECISA de cerca de {linhas_para(tot * 60 / n, v['bpm'], fator_tempo(canal))} linhas cantadas no total"
                          for i, v in zip(idx, lote)))
            rr = chat_json(pedido)
            if isinstance(rr, dict) and rr.get("faixas"):
                import conferencia
                rr["faixas"] = letras_no_idioma(rr["faixas"][:len(idx)], cod, chat_json)
                boas = [k for k, f in enumerate(rr["faixas"]) if f]
                rv = conferencia.revisar_letras([rr["faixas"][k] for k in boas], chat_json, cod) if boas else []
                for x in rv:
                    m = re.match(r"Faixa (\d+)(.*)", x)
                    if m and int(m.group(1)) <= len(boas):
                        revisao.append(f"Faixa {idx[boas[int(m.group(1)) - 1]] + 1}{m.group(2)}")
                    elif not m and not x.startswith("Sem erros"):
                        revisao.append(x)
            return rr

        erro = None
        if lotes:
            avisar(8, f"Escrevendo {len(vagas)} faixas, várias ao mesmo tempo…")
            from concurrent.futures import ThreadPoolExecutor, as_completed
            with ThreadPoolExecutor(max_workers=6) as ex:
                fila = {ex.submit(escrever, idx): idx for idx in lotes}
                for fut in as_completed(fila):
                    idx = fila[fut]
                    try:
                        rr = fut.result()
                        novas = (rr.get("faixas") if isinstance(rr, dict) else None) or []
                    except Exception as e:
                        erro, novas, rr = e, [], None
                    for i, f in zip(idx, novas):
                        faixas[i] = f
                    if isinstance(rr, dict) and rr.get("conferir") and not r.get("conferir"):
                        r["conferir"] = rr["conferir"]
                    guardar()
                    prontas = sum(1 for f in faixas if f)
                    avisar(round(8 + 82 * prontas / n), f"{prontas} de {n} faixas prontas e guardadas…")
        if not all(faixas):
            raise ValueError(f"Ficaram {sum(1 for f in faixas if f)} de {n} faixas prontas e guardadas. {erro or ''} "
                             "Clique em ✨ Gerar de novo: escreve só as que faltam.")
        r["faixas"] = faixas
    else:
        dicas_st = None
        if etapa == "seo":  # 09/12/2026: o app pergunta ao Studio (em segundo plano) e o SEO sai alinhado com a resposta
            import studio_dicas
            avisar(3, "Consultando o YouTube Studio sobre este tema…")
            dicas_st = studio_dicas.dicas(canal, _sub(pasta, "seo"), t.get("titulo", ""), "longo",
                                         t.get("titulo") or "", avisar,
                                         capitulos=minutagem_tema(pasta), playlist=playlist_do_canal(canal))
            if dicas_st.get("ok"):
                base += ("\n\nDICAS DO YOUTUBE STUDIO PARA ESTE CANAL (a IA do próprio YouTube, com o histórico do canal; "
                         "VALEM MAIS que a receita: siga o que manter, evite o que descartar e acrescente o que ela pede):\n"
                         + dicas_st["texto"])
        r = chat_json(base + "\n\n" + PEDIDOS[etapa].format(n=n, tot=tot)
                      + (_padrao_descricao(canal, chat_json, avisar) if etapa == "seo" else "") + extra
                      + (f"\n\nTÍTULO DO VÍDEO LONGO, já aprovado: copie em \"titulo\" exatamente assim, sem mudar nada: {t.get('titulo')}"
                         if etapa == "seo" and t.get("titulo") else ""))
        if etapa == "seo" and isinstance(r, dict) and dicas_st and dicas_st.get("ok"):
            avisar(70, "Revisando o pacote com as dicas do Studio…")
            try:  # segunda passada: corrige o que ainda contraria as dicas
                r2 = chat_json("Revise este SEO de YouTube. Corrija SÓ o que contraria as dicas abaixo (título, descrição, tags, "
                               "Short, comentário fixado). Mantenha o que já está certo, sem emoji no título e o Short terminando com #shorts. "
                               "Devolva o MESMO JSON, com as mesmas chaves.\n\nDICAS:\n" + dicas_st["texto"]
                               + "\n\nSEO ATUAL:\n" + json.dumps(r, ensure_ascii=False))
                if isinstance(r2, dict) and r2.get("titulo") and r2.get("descricao"):
                    r = {**r, **r2}
            except Exception:
                pass
        if etapa == "seo" and isinstance(r, dict):
            r = alinhar_titulo(r, t)
            avisar(80, "Escolhendo as tags pelas buscas reais do YouTube…")
            import functools
            r["tags"] = tags_por_busca(r.get("titulo") or t.get("titulo", ""), r.get("tags") or [], chat_json,
                                       functools.partial(sugestoes_youtube, cod=cod))
            r["studio"] = ({"usado": True, "em": dicas_st.get("em"), "aviso": dicas_st.get("aviso")} if dicas_st and dicas_st.get("ok")
                           else {"usado": False, "erro": (dicas_st or {}).get("erro", ""), "autorizar": bool((dicas_st or {}).get("precisa_autorizar"))})
    if not isinstance(r, dict):
        raise ValueError("A IA não devolveu o texto. Tente de novo.")
    if etapa == "audio":
        fator = fator_tempo(canal)
        alvo = tot * 60 / n
        if n <= 2:
            r["faixas"] = letras_no_idioma(r.get("faixas") or [], cod, chat_json)
            if not all(r["faixas"]):
                raise ValueError(f"Ficaram {sum(1 for f in r['faixas'] if f)} de {n} faixas prontas: a IA insistiu em outro idioma. Gere de novo.")
        r["faixas"] = (r.get("faixas") or [])[:n]
        for i, f in enumerate(r["faixas"]):
            if f.get("mantida"):  # faixa que ja existia (talvez ja gravada): nao mexe na letra nem no estilo
                continue
            v = plano[min(i, len(plano) - 1)]
            bpm = v["bpm"]
            calc = lambda l, b=bpm: round(estimar(l, b) * fator)
            f["titulo"] = titulo_da_faixa(f.get("titulo"), t.get("titulo"))
            f["estilo"] = v["estilo"]
            f["variacao"] = {k: v[k] for k in ("andamento", "principal", "clima")}
            f["letra"] = _quebrar(f.get("letra") or "")
            if n <= 2 and calc(f["letra"]) < alvo * 0.85:  # muito curta: pede a IA para aumentar (1 vez; coletanea nao, ja pediu no tamanho)
                aviso = f"A letra abaixo dura só {mmss(calc(f['letra']))} cantada a {bpm} BPM; precisa de {mmss(alvo)}. "
                try:
                    r2 = chat_json(base + "\n\n" + aviso + "Aumente com mais versos e partes, no mesmo formato e idioma. "
                                   "Responda SÓ em JSON {\"letra\": \"...\"}\n\n" + f["letra"])
                    if isinstance(r2, dict) and r2.get("letra"):
                        f["letra"] = _quebrar(r2["letra"])
                except Exception:
                    pass
            f["letra"], rep = _ajustar_tempo(f["letra"], alvo, bpm, fator)
            f["letra"], tirou = _encurtar(f["letra"], alvo, bpm, fator)
            f["partes_tiradas"] = tirou
            seg = calc(f["letra"])
            f.update({"bpm": bpm, "alvo_s": round(alvo), "estimado_s": seg, "duracao_alvo": mmss(alvo),
                      "refrao_repetido": rep, "fator": fator, "estimado_bruto_s": estimar(f["letra"], bpm), "tempo_ok": abs(seg - alvo) <= alvo * 0.12})
    if etapa == "audio":
        avisar(92, "Relendo as letras (erros de escrita)…")
        import conferencia
        r["revisao"] = (revisao or ["Sem erros encontrados."]) if n > 2 else conferencia.revisar_letras(r["faixas"], chat_json, cod)
    if etapa == "seo":
        do_studio = studio_dicas.descricao_da_resposta(dicas_st.get("texto")) if dicas_st and dicas_st.get("ok") else ""
        if do_studio and not __import__("idioma").errado(do_studio, cod):
            r["descricao"] = do_studio
            r["studio"]["descricao"] = True
        r = alinhar_titulo(r, t)
        pl = playlist_do_canal(canal)
        if pl and pl not in r.get("descricao", ""):
            r["descricao"] = r.get("descricao", "").rstrip() + "\n\nPlaylist: " + pl
        r["descricao_base"] = limpar_descricao(r.get("descricao", ""))
        r["descricao_short"] = limpar_descricao(r.get("descricao_short", ""))
        import ano
        quando = ano.ref(t.get("agendado_para") or temas.postagem_de(canal).get(tid), t.get("titulo"), t.get("formato_serie"), canais.ficha(canal).get("nome"))
        for k in ("titulo", "titulo_short", "descricao_base", "descricao_short", "comentario_fixado"):
            r[k] = ano.corrigir(r.get(k), quando) if r.get(k) else r.get(k)
        r["tags"] = list(dict.fromkeys(ano.corrigir(x, quando) for x in r.get("tags") or []))
        r["capitulos"] = capitulos_ligado(canal, pasta)
        r["descricao"] = _descricao_com_capitulos(r["descricao_base"], minutagem_tema(pasta) if r["capitulos"] else "", cod)
    out = _gravar(pasta, etapa, r, _texto(etapa, t, r))
    if etapa == "audio":
        try:
            os.remove(os.path.join(_sub(pasta, "audio"), "audio_parcial.json"))  # arquivo de trabalho do app, ja gravado
        except OSError:
            pass
    return out


# ---------------- tempo da musica (pedido de 03/12/2026: "o app deve calcular o tempo") ----------------
INTRO_S, FINAL_S, ENTRE_PARTES_S = 12, 10, 4  # introducao instrumental, fim com fade, respiro entre as partes


# Coletanea sem cansar (pedido de 03/12/2026): a VOZ e o GENERO ficam iguais (mesmo cantor do inicio ao fim);
# o RITMO, o INSTRUMENTO principal e o CLIMA mudam de uma faixa para a outra, sem duas vizinhas iguais.
ANDAMENTOS = [(0, "lento"), (18, "médio"), (-6, "bem lento"), (30, "animado"), (10, "médio-lento"), (24, "médio-animado")]
INSTR_EXTRA = ["acoustic guitar", "piano", "strings", "electric guitar ambient", "cello", "organ", "flute"]
CLIMAS = [("reverent", "reverente"), ("hopeful", "esperançoso"), ("intimate", "íntimo"), ("joyful", "alegre"),
          ("meditative", "meditativo"), ("triumphant", "vitorioso")]
MAPA_INSTR = {"piano": "piano", "violão": "acoustic guitar", "violao": "acoustic guitar", "cordas": "strings",
              "teclado": "keys", "guitarra": "electric guitar ambient", "violoncelo": "cello",
              "órgão": "organ", "flauta": "flute"}


def _ingles(x):
    return bool(re.fullmatch(r"[A-Za-z0-9 ,/&'-]+", x or ""))


BPM_ESCOLHIDO = {"bem lento": 62, "lento": 70, "médio": 88, "animado": 108}
VARIA_POUCO = [0, 4, -4, 6, -2, 2]
VOZES = {"feminina": "female vocals", "masculina": "male vocals", "dupla": "male and female duet vocals", "coral": "choir vocals"}


def _voz_de(txt):
    """Qual voz um texto descreve (receita ou tema). Vazio se nao disser."""
    v = str(txt or "").lower()
    if re.search(r"duet|dupla|dueto", v):
        return "dupla"
    if re.search(r"choir|coral", v):
        return "coral"
    if re.search(r"female|feminin", v):
        return "feminina"
    if re.search(r"\bmale|masculin", v):
        return "masculina"
    return ""


def _estilo_base(txt):
    """Estilo sem voz e sem BPM: a voz tem campo proprio e o BPM entra na variacao."""
    partes = [p.strip() for p in str(txt or "").split("|")[0].split(",")]
    return ", ".join(p for p in partes if p and not re.search(r"vocal|voice|\bvoz|\bbpm\b|singer", p, re.I))


def padrao_canal(canal):
    """O ajuste de audio que o usuario salvou como padrao do canal (vazio se nunca salvou)."""
    try:
        return canais.ler_json(pastas.ficha(canais.pasta_do_canal(canal))).get("audio_padrao") or {}
    except Exception:
        return {}


def salvar_padrao(canal, tid, apagar=False):
    """Grava na ficha do canal as opcoes do tema; com apagar, tira o padrao e o ajuste deste tema."""
    arq = pastas.ficha(canais.pasta_do_canal(canal))
    ficha = canais.ler_json(arq)
    d, t = _tema(canal, tid)
    if apagar:
        ficha.pop("audio_padrao", None)
        t.pop("audio_opcoes", None)
        temas.gravar(canal, d)
    else:
        ficha["audio_padrao"] = dict(t.get("audio_opcoes") or {})
    canais.gravar_json(arq, ficha)


def opcoes_audio(rec, t, padrao=None):
    """O que aparece na tela (voz, faixas, estilo, variar). Vale o que o usuario salvou no tema; senao o que o tema
    traz; senao a receita do canal modelo."""
    o = t.get("audio_opcoes")
    if not o:  # tema sem ajuste proprio: padrao do canal; a voz anotada no tema continua valendo
        o = dict(padrao or {})
        if _voz_de(t.get("voz")):
            o.pop("voz", None)
    fx = str(rec.get("faixas_por_video") or "")
    return {"voz": o.get("voz") or _voz_de(t.get("voz")) or _voz_de(rec.get("voz")) or _voz_de(rec.get("estilo_nuivi")),
            "faixas": int(o.get("faixas") or (fx if fx.isdigit() else 1)),
            "estilo": o["estilo"] if "estilo" in o else _estilo_base(rec.get("estilo_nuivi")),
            "variar": o.get("variar", True),
            "andamento": o.get("andamento", ""), "clima": o.get("clima", ""), "instrumento": o.get("instrumento", ""),
            "estilo_modelo": _estilo_base(rec.get("estilo_nuivi")), "tem_padrao": bool(padrao)}


PEDIDO_TIPOS = """Este é o estilo musical do canal modelo de um canal do YouTube:
Formato: {formato}
Estilo (prompt de música): {estilo}
Instrumentos: {instr}

Sugira de 6 a 9 TIPOS DE MÚSICA que combinam com ESTE nicho, para variar os vídeos sem sair dele (o primeiro =
o mais parecido com o modelo). Para cada um: "nome" curto em português (2 a 3 palavras) e "estilo" em inglês, no
formato de prompt de gerador de música (gênero, instrumentos, clima; sem voz, sem nome de artista).
Responda só JSON: {{"tipos": [{{"nome": "...", "estilo": "..."}}]}}"""


def tipos_musica(canal, rec=None, chat_json=None):
    """11/12/2026 (usuario: nada fixo de nicho no app): a lista "Tipo de música" sai do estilo do canal modelo DESTE
    canal, feita uma vez pela IA de texto e guardada em config_app.json; o canal modelo mudou -> faz de novo.
    Sem receita ou sem IA: lista vazia (fica so "Do canal modelo" e "Personalizado")."""
    import hashlib
    rec = rec if rec is not None else modelo.receita(canal)
    base_txt = " | ".join(str(rec.get(k) or "") for k in ("formato", "estilo_nuivi", "instrumentos"))
    if not rec.get("estilo_nuivi"):
        return []
    assin = hashlib.md5(base_txt.encode("utf-8")).hexdigest()
    try:
        ja = canais.config_canal(canal).get("tipos_musica") or {}
    except Exception:
        ja = {}
    if ja.get("base") == assin:
        return ja.get("lista") or []
    if ja.get("falhou_em") and ja.get("base_falha") == assin and time.time() - ja["falhou_em"] < 3600:
        return []  # a IA falhou ha pouco: nao trava a tela tentando de novo a cada clique
    try:
        if chat_json is None:
            import ia
            chat_json = ia.chat_json
        r = chat_json(PEDIDO_TIPOS.format(formato=rec.get("formato") or "", estilo=str(rec.get("estilo_nuivi"))[:600],
                                          instr=rec.get("instrumentos") or "")) or {}
        limpo = lambda e: " ".join(re.sub(r"[^A-Za-z0-9 ,/&'-]", " ", str(e)).split()).replace(" ,", ",")[:300]  # so o que o gerador aceita
        lista = [[str(x.get("nome")).strip()[:40], limpo(x.get("estilo"))]
                 for x in (r.get("tipos") or []) if isinstance(x, dict) and x.get("nome") and limpo(x.get("estilo"))][:9]
        if not lista:
            raise ValueError("lista vazia")
        canais.gravar_config_canal(canal, {"tipos_musica": {"base": assin, "lista": lista, "feita_em": time.strftime("%d/%m/%Y %H:%M")}})
        return lista
    except Exception:
        try:
            canais.gravar_config_canal(canal, {"tipos_musica": {**ja, "falhou_em": time.time(), "base_falha": assin}})
        except Exception:
            pass
        return []


def salvar_opcoes(canal, tid, op):
    d, t = _tema(canal, tid)
    voz = str(op.get("voz") or "")
    if voz not in VOZES:
        raise ValueError("Escolha a voz.")
    t["audio_opcoes"] = {"voz": voz, "faixas": max(1, min(40, int(op.get("faixas") or 1))),
                         "estilo": " ".join(str(op.get("estilo") or "").split()), "variar": bool(op.get("variar")),
                         "andamento": op.get("andamento") if op.get("andamento") in BPM_ESCOLHIDO else "",
                         "clima": op.get("clima") if op.get("clima") in dict(CLIMAS) else "",
                         "instrumento": str(op.get("instrumento") or "") if _ingles(op.get("instrumento")) else ""}
    temas.gravar(canal, d)


def aplicar_estilo(canal, tid):
    """Mudou voz/estilo/clima/instrumento/andamento na tela: os prompts das faixas ja escritas mudam na hora.
    So o estilo, o BPM e o tempo calculado mudam; a letra fica como esta. Nao usa IA."""
    pasta, _ = pasta_tema(canal, tid)
    _, t = _tema(canal, tid)
    g = _ler(pasta, "audio")
    faixas = g.get("faixas") or []
    if not faixas:
        return
    rec = modelo.receita(canal)
    op = opcoes_audio(rec, t, padrao_canal(canal))
    if op["voz"] not in VOZES:
        return
    plano = plano_variacao(rec, len(faixas), op)
    feitas = suno_geradas(pasta)
    for f, v in zip(faixas, plano):
        bpm = v["bpm"]
        fator = f.get("fator") if _chave(f.get("titulo") or "") in feitas and f.get("fator") else fator_tempo(canal)
        f["fator"] = fator
        f["estilo"] = v["estilo"]
        f["variacao"] = {k: v[k] for k in ("andamento", "principal", "clima")}
        f["bpm"] = bpm
        bruto = estimar(f.get("letra") or "", bpm)
        seg = round(bruto * fator)
        f["estimado_s"] = seg
        if _chave(f.get("titulo") or "") not in feitas:  # ja criada na Suno: a calibragem usa o calculo antigo
            f["estimado_bruto_s"] = bruto
        if f.get("alvo_s"):
            f["tempo_ok"] = abs(seg - f["alvo_s"]) <= f["alvo_s"] * 0.12
    p = _sub(pasta, "audio")
    canais.gravar_json(os.path.join(p, "audio.json"), g)
    with open(os.path.join(p, "LEIA_AUDIO.txt"), "w", encoding="utf-8") as fh:
        fh.write(_texto("audio", t, g))


def estilo_pela_ia(estilo_atual, pedido, chat_json):
    """O usuario escreve em portugues o que quer; a IA devolve o estilo em ingles para a geradora."""
    r = chat_json("Você ajusta o campo de estilo de uma geradora de música (Suno). Estilo atual: " + (estilo_atual or "(vazio)")
                  + "\nPedido do usuário: " + pedido + "\nReescreva o estilo em inglês atendendo ao pedido, mantendo o que o pedido "
                  "não muda. Termos curtos separados por vírgula, sem voz/cantor e sem BPM. Responda SÓ em JSON {\"estilo\": \"...\"}")
    e = _estilo_base((r or {}).get("estilo") if isinstance(r, dict) else "")
    if not e:
        raise ValueError("A IA não devolveu o estilo. Tente de novo.")
    return e


def _arq_suno(pasta, onde="suno"):
    return os.path.join(pastas.tema_sub(pasta, "audio"), "nuivi_geradas.json" if onde == "nuivi" else "suno_geradas.json")


def _chave(titulo):
    import robo_suno
    return robo_suno._slug(titulo)


def suno_geradas(pasta, onde=None):
    """O que o app mandou criar: {chave do titulo: {titulo, vezes, em, onde}}. Cada vez = 2 versoes.
    onde="suno" ou "nuivi": so as daquele site. Sem onde: as dos dois juntas (o tempo e as letras ja criadas valem para os dois)."""
    if onde is None:
        out = {}
        for o in ("suno", "nuivi"):
            for k, e in suno_geradas(pasta, o).items():
                x = out.setdefault(k, {**e, "vezes": 0, "onde": []})
                x["vezes"] += e.get("vezes") or 0
                x["onde"].append(o)
        return out
    try:
        with open(_arq_suno(pasta, onde), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def _gravar_geradas(pasta, onde, d):
    with open(_arq_suno(pasta, onde), "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)


def anotar_suno(pasta, titulo, onde="suno", tarefa=None):
    d = suno_geradas(pasta, onde)
    e = d.setdefault(_chave(titulo), {"titulo": titulo, "vezes": 0})
    e["vezes"] += 1
    e["em"] = time.strftime("%d/%m/%Y %H:%M")
    if tarefa:  # NUIVI: o codigo da musica, para acompanhar e baixar sem abrir o site
        e.setdefault("tarefas", []).append({"id": tarefa, "ts": time.time()})
    _gravar_geradas(pasta, onde, d)


def marcar_baixada(pasta, titulo, tarefa):
    d = suno_geradas(pasta, "nuivi")
    e = d.setdefault(_chave(titulo), {"titulo": titulo, "vezes": 0})
    if not any(t.get("id") == tarefa for t in e.get("tarefas") or []):
        e.setdefault("tarefas", []).append({"id": tarefa, "ts": 0})
    if tarefa not in e.setdefault("baixadas", []):
        e["baixadas"].append(tarefa)
    _gravar_geradas(pasta, "nuivi", d)


def faixas_para_suno(pasta, indices, voz):
    """As faixas marcadas na tela, com a voz que esta escolhida AGORA no app."""
    try:
        with open(os.path.join(_sub(pasta, "audio"), "audio.json"), encoding="utf-8") as fh:
            todas = json.load(fh).get("faixas") or []
    except Exception:
        todas = []
    saida = []
    for i in indices:
        f = todas[i] if 0 <= i < len(todas) else {}
        if not (f.get("titulo") and f.get("letra")):
            raise ValueError("Gere primeiro as letras das faixas marcadas.")
        base = re.sub(r"(male and female duet|female|male|choir) vocals", "", f.get("estilo") or "", flags=re.I)
        partes = [x.strip() for x in base.split(",") if x.strip()]
        saida.append({"titulo": f["titulo"], "letra": f["letra"], "estilo": ", ".join([VOZES[voz]] + partes),
                      "segundos": f.get("alvo_s") or f.get("estimado_s")})  # a NUIVI recebe o tempo (no Auto saia curta)
    return saida


def plano_variacao(rec, n, op):
    """Estilo de cada faixa = o estilo e a voz da tela; com 'variar', ritmo, instrumento e clima mudam entre vizinhas."""
    base = bpm_de(rec)
    voz = VOZES[op["voz"]]
    lead = []
    for x in [i for i in (rec.get("instrumentos") or []) if isinstance(i, str)] + INSTR_EXTRA:
        y = next((v for k, v in MAPA_INSTR.items() if k in x.lower()), x if _ingles(x) else None)
        if y and y not in lead and not re.search(r"pad|bass|baixo|bateria|drum|percuss", (x + y).lower()):
            lead.append(y)
    andam_u, clima_u, instr_u = op.get("andamento") or "", op.get("clima") or "", op.get("instrumento") or ""
    estilo = op["estilo"]
    if clima_u or op["variar"]:  # o clima da faixa substitui os climas que ja estavam no texto
        estilo = ", ".join(x for x in (p.strip() for p in estilo.split(",")) if x.lower() not in dict(CLIMAS))
    out = []
    for i in range(max(1, n)):
        d, andam = ANDAMENTOS[i % len(ANDAMENTOS)] if op["variar"] else (0, "o da receita")
        if andam_u:  # andamento escolhido: todas ficam nele, com variacao pequena
            d, andam = (VARIA_POUCO[i % len(VARIA_POUCO)] if op["variar"] else 0), andam_u
        bpm = max(55, min(130, (BPM_ESCOLHIDO.get(andam_u) or base) + d))
        principal = instr_u or (lead[i % len(lead)] if op["variar"] else lead[0])
        cl_en, cl_pt = CLIMAS[i % len(CLIMAS)] if op["variar"] else ("", "o da receita")
        if clima_u:
            cl_en, cl_pt = clima_u, dict(CLIMAS)[clima_u]
        extra = [f"{principal} lead" if op["variar"] or instr_u else "", cl_en,
                 f"{bpm} BPM" if op["variar"] or andam_u else ""]
        partes = {}
        for x in [voz] + estilo.split(",") + extra:  # sem termo repetido
            if x.strip():
                partes.setdefault(x.strip().lower(), x.strip())
        out.append({"bpm": bpm, "andamento": andam, "principal": principal, "clima": cl_pt,
                    "estilo": ", ".join(partes.values())})
    return out


def bpm_de(rec):
    txt = " ".join(str(rec.get(k) or "") for k in ("ritmo", "estilo_nuivi"))
    v = [int(x) for x in re.findall(r"(\d{2,3})\s*bpm", txt, re.I) if 40 <= int(x) <= 200]
    return round(sum(v) / len(v)) if v else 70


def estimar(letra, bpm):
    """Segundos estimados: cada verso cantado = 2 compassos 4/4 (8 tempos) no BPM; fala = 2,3 palavras por segundo;
    mais introducao, final e respiro entre as partes."""
    linha_cantada = 8 * 60 / bpm
    tot, parte, partes = INTRO_S + FINAL_S, "", 0
    for ln in (letra or "").split("\n"):
        ln = ln.strip()
        if not ln:
            continue
        if ln.startswith("["):
            parte, partes = _marca(ln), partes + 1
            continue
        if "fala" in parte:
            tot += len(ln.split()) / 2.3
        else:
            tot += linha_cantada * max(1, round(len(ln.split()) / 9))
    return round(tot + ENTRE_PARTES_S * max(0, partes - 1))


# A NUIVI canta mais rapido que a conta teorica: no 1o teste (03/12/2026, "Paz que Excede") a letra calculada em 4:56
# saiu com 3:49 e 4:04 -> fator 0,80. O app recalibra sozinho com cada MP3 salvo na pasta 01_Audio.
FATOR_PADRAO = 0.84  # 2o teste (03/12, "Cada um é Dom"): bruto 7:00 -> real 5:53/5:54 = 0,84


def dur_audio(arq):
    """Duracao em segundos de MP3 ou WAV, so com a biblioteca padrao. None se nao souber ler."""
    try:
        if arq.lower().endswith(".wav"):
            import wave
            with wave.open(arq) as w:
                return w.getnframes() / float(w.getframerate())
        with open(arq, "rb") as f:
            dados = f.read()
        i = 0
        if dados[:3] == b"ID3":
            i = 10 + ((dados[6] & 0x7f) << 21 | (dados[7] & 0x7f) << 14 | (dados[8] & 0x7f) << 7 | (dados[9] & 0x7f))
        while i < len(dados) - 4 and not (dados[i] == 0xFF and dados[i + 1] & 0xE0 == 0xE0):
            i += 1
        h = dados[i:i + 4]
        ver = (h[1] >> 3) & 3  # 3 = MPEG1, 2 = MPEG2, 0 = MPEG2.5
        tab_br = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320] if ver == 3 else \
                 [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160]
        tab_sr = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}[ver]
        br, sr = tab_br[h[2] >> 4] * 1000, tab_sr[(h[2] >> 2) & 3]
        amostras = 1152 if ver == 3 else 576
        for tag in (b"Xing", b"Info"):  # VBR: o cabecalho diz quantos quadros tem
            j = dados.find(tag, i, i + 200)
            if j > 0 and dados[j + 7] & 1:
                return int.from_bytes(dados[j + 8:j + 12], "big") * amostras / sr
        j = dados.find(b"VBRI", i, i + 200)
        if j > 0:
            return int.from_bytes(dados[j + 14:j + 18], "big") * amostras / sr
        return (len(dados) - i) * 8 / br if br else None
    except Exception:
        return None


def fator_tempo(canal):
    """Quanto a Suno acelera em relacao a conta da letra. Aprende com as musicas DESTE canal; canal novo comeca com o que
    ja foi aprendido em outro canal do mesmo idioma (12/12/2026: country em ingles saiu bem mais curto que o calculado)."""
    def do(c):
        f = canais.ficha(c).get("calibragem_tempo") or []
        v = sorted(x["fator"] for x in f[-10:] if 0.4 < x.get("fator", 0) < 1.6)
        return (v[len(v) // 2] + v[(len(v) - 1) // 2]) / 2 if v else None
    v = do(canal)
    if v is None:
        import idioma
        try:
            cod = idioma.do_canal(canal)
            irmaos = [do(c) for c in canais.todos() if c != canal and idioma.do_canal(c) == cod]
            irmaos = [x for x in irmaos if x]
            v = sum(irmaos) / len(irmaos) if irmaos else None
        except Exception:
            v = None
    return round(v, 3) if v else FATOR_PADRAO


def atualizar_tempos(canal, pasta, t):
    """Letra escrita ANTES de o app aprender o tempo real do canal e ainda nao criada na Suno: refaz a conta e, se ficou curta
    ou longa, acerta o tamanho (repete o refrao no maximo 2 vezes, ou tira parte que sobra). Nao usa IA nem gasta credito."""
    g = _ler(pasta, "audio")
    fator, feitas, mudou = fator_tempo(canal), suno_geradas(pasta), 0
    com_arq = [_chave(os.path.splitext(a)[0]) for a in _arqs(pasta, "audio", EXT_AUDIO)]
    for f in g.get("faixas") or []:
        k = _chave(f.get("titulo") or "")
        if not k or k in feitas or any(a.startswith(k) for a in com_arq):
            continue
        limpo = titulo_da_faixa(f["titulo"], t.get("titulo"))
        if limpo != f["titulo"]:  # o nome antigo fica anotado: se a musica ja existir na Suno com ele, o app ainda a acha
            f["titulo_suno"], f["titulo"] = f["titulo"], limpo
            mudou += 1
        if not (f.get("alvo_s") and f.get("bpm") and f.get("letra")) or abs((f.get("fator") or 0) - fator) < 0.03:
            continue
        ok = lambda: abs(estimar(f["letra"], f["bpm"]) * fator - f["alvo_s"]) <= f["alvo_s"] * 0.12
        if not ok():
            f["letra"], rep = _ajustar_tempo(f["letra"], f["alvo_s"], f["bpm"], fator, 2)
            f["letra"], _t = _encurtar(f["letra"], f["alvo_s"], f["bpm"], fator)
            f["refrao_repetido"] = (f.get("refrao_repetido") or 0) + rep
        bruto = estimar(f["letra"], f["bpm"])
        f.update({"fator": fator, "estimado_bruto_s": bruto, "estimado_s": round(bruto * fator), "tempo_ok": ok()})
        mudou += 1
    if mudou:
        p = _sub(pasta, "audio")
        canais.gravar_json(os.path.join(p, "audio.json"), g)
        with open(os.path.join(p, "LEIA_AUDIO.txt"), "w", encoding="utf-8") as fh:
            fh.write(_texto("audio", t, g))
    return mudou


def titulo_da_faixa(tit, tema):
    """Nome da musica limpo: sem emoji e sem o rabo do titulo do video ("... | Genero 2026 ...") que a IA as vezes copia."""
    emoji = r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+"
    rabos = [p.strip() for p in re.split(emoji + r"|\|", tema or "") if p.strip()][1:]
    s = " ".join(re.sub(emoji, " ", tit or "").split())
    mudou = True
    while mudou:
        mudou = False
        for r in rabos:
            if s.lower().endswith(r.lower()) and len(s) > len(r) + 3:
                s, mudou = s[:-len(r)].rstrip(" |-–—·,"), True
    return s or tit


def calibrar(canal, pasta):
    """Compara a duracao real dos audios de 01_Audio com o tempo calculado da letra e guarda o fator (uma vez por arquivo)."""
    g = _ler(pasta, "audio")
    for f in g.get("faixas") or []:  # letras geradas antes da calibragem: o calculado era o bruto
        f.setdefault("estimado_bruto_s", f.get("estimado_s"))
    fx = [f for f in g.get("faixas") or [] if f.get("estimado_bruto_s")]
    if not fx:
        return []
    arq_f = pastas.ficha(canais.pasta_do_canal(canal))
    ficha = canais.ler_json(arq_f)
    cal = ficha.setdefault("calibragem_tempo", [])
    feitos, out = {c.get("arquivo") for c in cal}, []
    media = sum(f["estimado_bruto_s"] for f in fx) / len(fx)
    por_tit = {_chave(f.get("titulo") or ""): f["estimado_bruto_s"] for f in fx}
    for a in _arqs(pasta, "audio", EXT_AUDIO):
        caminho = os.path.join(_sub(pasta, "audio"), a)
        d = dur_audio(caminho)
        if not d:
            continue
        out.append({"arquivo": a, "real_s": round(d)})
        chave = os.path.basename(pasta) + "/" + a
        # cada musica com a conta da PROPRIA letra (antes era a media do tema)
        est = por_tit.get(_chave(re.sub(r"\s*\(\d+\)$", "", os.path.splitext(a)[0]))) or media
        if chave not in feitos:
            cal.append({"arquivo": chave, "real_s": round(d), "calculado_s": round(est), "fator": round(d / est, 3),
                        "em": time.strftime("%d/%m/%Y")})
    canais.gravar_json(arq_f, ficha)
    return out


def linhas_para(alvo_s, bpm, fator):
    """Quantas linhas cantadas a letra precisa para durar alvo_s nesse BPM (conta inversa de estimar)."""
    util = alvo_s / fator - INTRO_S - FINAL_S - ENTRE_PARTES_S * 8
    return max(16, round(util / (8 * 60 / bpm)))


def mmss(s):
    return f"{int(s) // 60}:{int(s) % 60:02d}"


def _ajustar_tempo(letra, alvo, bpm, fator=1.0, maximo=3):
    """Ficou curta: repete o ultimo [Refrão] antes do [Final] (como no louvor) ate chegar perto do alvo. Nunca corta letra."""
    blocos = re.split(r"\n\s*\n", letra.strip())
    refrao = next((b for b in reversed(blocos) if _marca(b).startswith("[refr")), None)
    final = blocos[-1] if blocos and _marca(blocos[-1]).startswith("[final") else None
    n = 0
    while refrao and estimar(letra, bpm) * fator < alvo * 0.93 and n < maximo:
        meio = blocos[:-1] if final else blocos
        blocos = meio + [refrao] + ([final] if final else [])
        letra, n = "\n\n".join(blocos), n + 1
    return letra, n


def _encurtar(letra, alvo, bpm, fator=1.0):
    """Ficou longa: tira primeiro o que sobra (tag, 2a ponte, 3o verso, pre-refrao repetido, refrao a mais), uma parte
    por vez, ate caber. Nunca tira a fala, o 1o verso, o 1o refrao nem o final."""
    blocos = re.split(r"\n\s*\n", letra.strip())
    tira = 0

    def cabe():
        return estimar("\n\n".join(blocos), bpm) * fator <= alvo * 1.06

    def candidatos():
        nomes = [_marca(b) for b in blocos]
        ordem = []
        for i, n in enumerate(nomes):
            if "tag" in n or "segunda" in n or "ponte 2" in n:
                ordem.append((0, i))
            elif "verso 3" in n or "verso 4" in n:
                ordem.append((1, i))
            elif "pré" in n and nomes.index(n) != i:
                ordem.append((2, i))
            elif n.startswith("[refr"):
                refs = [j for j, m in enumerate(nomes) if m.startswith("[refr")]
                if len(refs) > 3 and i == refs[-2]:
                    ordem.append((3, i))
            elif "ponte" in n and sum("ponte" in m for m in nomes) > 1 and i != nomes.index(n):
                ordem.append((0, i))
        return sorted(ordem)

    while not cabe():
        c = candidatos()
        if not c:
            break
        blocos.pop(c[0][1])
        tira += 1
    return "\n\n".join(blocos), tira


def _quebrar(letra):
    """Garante o formato da NUIVI: marcas [..] sozinhas na linha, uma frase por linha, linha em branco entre partes."""
    letra = letra.replace("\\n", "\n")
    letra = re.sub(r"\s*(\[[^\]]+\])\s*", r"\n\n\1\n", letra).strip()
    out = []
    for bloco in letra.split("\n"):
        b = bloco.strip()
        if not b or b.startswith("[") or len(b) < 70:
            out.append(b)
        else:  # paragrafo corrido: uma frase por linha
            out += [x.strip() for x in re.split(r"(?<=[.!?;,])\s+(?=[A-ZÁÉÍÓÚÂÊÔÃÕÇ])", b) if x.strip()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def _texto(etapa, t, r):
    L = [f"TEMA: {t['titulo']}", ""]
    if etapa == "audio":
        for i, f in enumerate(r.get("faixas") or [], 1):
            L += [f"===== FAIXA {i}: {f.get('titulo', '')} ({f.get('duracao_alvo', '')})", f"ESTILO: {f.get('estilo', '')}", "", f.get("letra", ""), ""]
        L += ["REVISÃO DAS LETRAS:"] + [f"- {x}" for x in r.get("revisao") or []] + [""]
        L += ["CONFERIR AO OUVIR:"] + [f"- {x}" for x in r.get("conferir") or []]
        L += ["", "Salve os áudios prontos nesta pasta (01_Audio)."]
    elif etapa == "capa":
        L += ["PROMPT DA IMAGEM:", r.get("prompt_imagem", ""), "", f"TEXTO DA CAPA: {r.get('texto_capa', '')}",
              f"COMO ESCREVER: {r.get('como_escrever', '')}", "", "MUDANÇAS PARA NÃO PARECER CÓPIA:"]
        L += [f"- {x}" for x in r.get("mudancas_aplicadas") or []]
        if r.get("prompt_vertical"):
            L += ["", "PROMPT DA CAPA 9:16:", r["prompt_vertical"]]
        L += ["", "Salve a capa pronta nesta pasta (02_Capa)."]
    elif etapa == "cenas":
        for c in r.get("cenas") or []:
            L += [f"CENA {c.get('n')}: ({c.get('movimento', '')}) — {c.get('trecho', '')}", c.get("prompt", ""), ""]
        L += [f"LEGENDA: {r.get('legenda', '')}", "", "Salve as cenas nesta pasta (03_Cenas), na ordem: cena_01, cena_02…"]
    elif etapa == "seo":
        L += [f"TÍTULO: {r.get('titulo', '')}", "", "DESCRIÇÃO:", r.get("descricao", ""), "", "TAGS: " + ", ".join(r.get("tags") or []),
              "", f"TÍTULO DO SHORT: {r.get('titulo_short', '')}", f"DESCRIÇÃO DO SHORT: {r.get('descricao_short', '')}",
              "", f"COMENTÁRIO FIXADO: {r.get('comentario_fixado', '')}"]
    return "\n".join(L)


def compressao(canal):
    """A qualidade que vai sair de verdade, pela escolha do canal."""
    q = (canais.config_canal(canal).get("video") or {}).get("qualidade") or "1080p"
    nome = "HD 1280x720" if q == "720p" else "Full HD 1920x1080"
    return nome + ", H.264 crf 26, máx 4 Mbps (vídeo leve)"


def _montagem(canal, pasta, t):
    rec = modelo.receita(canal)
    aud, cap, cen = _arqs(pasta, "audio", EXT_AUDIO), _arqs(pasta, "capa", EXT_IMG), _arqs(pasta, "cenas", EXT_IMG + EXT_VIDEO)
    falta = [n for n, a in (("áudio (01_Audio)", aud), ("capa (02_Capa)", cap), ("cenas (03_Cenas)", cen)) if not a]
    seo = _ler(pasta, "seo")
    dados = {"tema": t["titulo"], "audios": aud, "capa": cap[:1], "cenas": cen, "falta": falta,
             "estilo_video": rec.get("video_estilo"), "legenda": _ler(pasta, "cenas").get("legenda"),
             "titulo": seo.get("titulo"), "compressao": compressao(canal),
             "pronto": not falta}
    import editor
    ed = editor.para_montagem(canal)
    dados["editor"] = ed
    for f in editor.FMT:
        if not ed[f]["aprovado"]:
            dados.setdefault("avisos", []).append(f"A prévia do editor ({'vídeo longo' if f == 'longo' else 'Short'}) ainda não foi aprovada.")
    txt = "\n".join([f"# MONTAGEM — {t['titulo']}", "",
                     "1. Junte os áudios de 01_Audio na ordem (sem silêncio entre eles; final com fade de 3 a 5 s).",
                     "2. Abra com a capa de 02_Capa por 2 a 3 s.",
                     "3. Cenas de 03_Cenas na ordem, cada uma acompanhando o trecho da letra (ver LEIA_CENAS.txt).",
                     f"4. Estilo do vídeo: {rec.get('video_estilo') or '—'}",
                     f"5. Legenda: {dados['legenda'] or '—'}",
                     f"6. Exportar: {dados['compressao']}. Salvar o vídeo pronto em 06_Video_Final.",
                     "7. Conferir antes de enviar: sem tela preta, sem frase repetida, final limpo.", "",
                     "FALTA: " + (", ".join(falta) if falta else "nada, pode montar"), ""]
                    + [ln for f in editor.FMT for ln in editor.texto(ed[f]["ajuste"], f)
                       + [f"  (prévia {'APROVADA em ' + ed[f]['aprovado_em'] if ed[f]['aprovado'] else 'AINDA NÃO aprovada'})", ""]])
    return _gravar(pasta, "montagem", dados, txt)


def playlist_do_canal(canal):
    return (canais.config_canal(canal).get("playlist_seo") or "").strip()


# ---------------- capitulos na descricao (09/12/2026, pedido do usuario) ----------------
def minutagem_tema(pasta):
    """Texto '00:00 Nome' das faixas do video montado (arquivo _minutagem.txt ao lado do video). Vazio se nao ha video."""
    d = _sub(pasta, "video_final")
    if not os.path.isdir(d):
        return ""
    arqs = sorted((os.path.join(d, f) for f in os.listdir(d) if f.endswith("_minutagem.txt")), key=os.path.getmtime)
    if not arqs:
        return ""
    with open(arqs[-1], encoding="utf-8") as fh:
        return fh.read().strip()


def capitulos_ligado(canal, pasta):
    """Escolha do tema; sem escolha, vale a que foi salva para o canal; sem nenhuma, desligado."""
    v = _ler(pasta, "seo").get("capitulos")
    if v is None:
        v = (canais.config_canal(canal).get("seo") or {}).get("capitulos")
    return bool(v)


def limpar_descricao(txt):
    """Tira o que a IA inventa: capitulos/minutagem (os verdadeiros vem do video montado) e links de mentira."""
    out, em_cap = [], False
    for ln in (txt or "").splitlines():
        s = ln.strip()
        if re.match(r"^\W*(cap[ií]tulos|minutagem|chapters)\W*$", s, re.I):
            em_cap = True
            continue
        if re.match(r"^\W*\d{1,2}(:\d{2}){1,2}\b", s) or (em_cap and not s):
            continue
        em_cap = False
        if re.search(r"https?://\S*(exemplo|example|x{3,})|\[(seu )?link[^\]]*\]", s, re.I):
            continue
        out.append(ln)
    # titulo de secao que ficou sem os links ("Assista tambem:")
    out = [ln for i, ln in enumerate(out) if not (re.match(r"^\W*(assista|veja|ou[cç]a) (tamb[eé]m|mais)\W*$", ln.strip(), re.I)
                                                  and (i + 1 >= len(out) or not out[i + 1].strip()))]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def alinhar_titulo(seo, tema):
    """13/12/2026, usuario: o titulo que vai ao YouTube e SEMPRE o do tema que a pessoa ve no app; a IA do SEO nao o reescreve.
    A 1a linha da descricao, quando e o titulo reescrito, tambem fica igual. Titulo com mais de 100 letras: o YouTube
    nao aceita, entao vale o do SEO."""
    tit = " ".join(str((tema or {}).get("titulo") or "").split())
    if not tit or len(tit) > 100 or not seo:
        return seo
    plano = lambda x: " ".join(re.sub(r"[\W_]+", " ", str(x or "").lower()).split())
    frase, antigo, out = plano(tit.split("|")[0]), plano(seo.get("titulo")), {**seo, "titulo": tit}
    for k in ("descricao", "descricao_base"):
        linha, sep, resto = str(seo.get(k) or "").partition("\n")
        p = plano(linha)
        if p and len(linha) <= 110 and not linha.rstrip().endswith((".", "!", "?")) and (p == antigo or (frase and frase in p)):
            out[k] = tit + sep + resto
    return out


def _descricao_com_capitulos(base, minutagem, cod="pt-BR"):
    base = limpar_descricao(base)
    linhas = base.split("\n")
    tags = [x for x in linhas if x.strip() and all(w.startswith("#") for w in x.split())]
    base = re.sub(r"\n{3,}", "\n\n", "\n".join(x for x in linhas if x not in tags)).strip()
    if minutagem:
        base += f"\n\n{__import__('idioma').rotulo(cod, 'caps', 'Capítulos')}:\n" + minutagem.strip()
    return base + ("\n\n" + "\n".join(tags) if tags else "")  # hashtags sempre no fim


def definir_capitulos(canal, tid, ligado, salvar_canal=False):
    """Liga/desliga os capitulos: a descricao muda na hora. salvar_canal: vira o padrao do canal."""
    pasta, _ = pasta_tema(canal, tid)
    g = _ler(pasta, "seo")
    if not g.get("gerado_em"):
        raise ValueError("Gere o SEO primeiro.")
    mn = minutagem_tema(pasta)
    if ligado and not mn:
        raise ValueError("Ainda não há vídeo montado com a lista de faixas. Monte o vídeo antes de inserir os capítulos.")
    g.setdefault("descricao_base", g.get("descricao", ""))
    g["capitulos"] = bool(ligado)
    g["descricao"] = _descricao_com_capitulos(g["descricao_base"], mn if ligado else "", __import__("idioma").do_canal(canal))
    canais.gravar_json(os.path.join(_sub(pasta, "seo"), "seo.json"), g)
    if salvar_canal:
        canais.gravar_config_canal(canal, {"seo": {"capitulos": bool(ligado)}})
    return estado(canal, tid)


def marcar(canal, tid, etapa, pronto=True):
    """O usuario marca a etapa como feita (ex.: fez o audio fora e ja conferiu)."""
    pasta, _ = pasta_tema(canal, tid)
    g = _ler(pasta, etapa)
    g["pronto"] = bool(pronto)
    canais.gravar_json(os.path.join(_sub(pasta, etapa), f"{etapa}.json"), g)
    return estado(canal, tid)


# ---------------- melhor faixa e trecho para o Short (pedido de 03/12/2026) ----------------
# 1) PUBLICO: o que as pessoas buscam no video original (comentarios dos campeoes do modelo, com os horarios citados).
# 2) As faixas gravadas em 01_Audio sao transcritas com o tempo de cada frase (Groq, gratis).
# 3) A IA de texto escolhe a faixa e o trecho exato (inicio/fim) que entrega isso ao publico.
PEDIDO_PUBLICO = """Abaixo estão comentários de quem assistiu aos vídeos campeões de um canal do YouTube.
Descubra O QUE ESSAS PESSOAS BUSCAM ao assistir (sentimento, pedido, momento de vida) e quais trechos/momentos elas citam.
Responda SÓ em JSON, em português do Brasil:
{"busca": ["3 a 6 coisas que o público procura, do mais citado ao menos"],
 "palavras": ["palavras e frases que eles mais usam"],
 "momentos_citados": ["trechos ou horários que eles citam (ex.: 2:15 o refrão) e por quê"],
 "gancho_ideal": "em 1 frase: o que os primeiros segundos de um Short precisam entregar para essa pessoa"}

COMENTÁRIOS:
"""


def analisar_publico(canal, yt, chat_json, forcar=False):
    """Le ate 100 comentarios de cada um dos 3 campeoes longos do modelo. Fica guardado 30 dias na ficha (por modelo)."""
    arq = pastas.ficha(canais.pasta_do_canal(canal))
    f = canais.ler_json(arq)
    mid = (f.get("modelo") or {}).get("id")
    if not mid:
        raise ValueError("Escolha primeiro o canal modelo.")
    g = (f.get("publico") or {}).get(mid)
    if g and not forcar and time.time() - g.get("ts", 0) < 30 * 86400:
        return g
    vids = (modelo.receita(canal).get("videos") or [])[:3]
    if not vids:
        _, vs = modelo.campeoes(canal, yt)
        vids = [v for v in vs if (v.get("segundos") or 0) > 180][:3]
    linhas = []
    for v in vids:
        try:
            r = yt("commentThreads", part="snippet", videoId=v["id"], maxResults=100, order="relevance", textFormat="plainText")
        except Exception:
            continue
        for c in r.get("items", []):
            sn = c["snippet"]["topLevelComment"]["snippet"]
            linhas.append(f"[{sn.get('likeCount', 0)} curtidas] {sn.get('textDisplay', '')[:300]}")
    if not linhas:
        raise ValueError("Não consegui ler os comentários dos vídeos do canal modelo (comentários desativados?).")
    r = chat_json(PEDIDO_PUBLICO + "\n".join(linhas[:250]))
    g = {**(r if isinstance(r, dict) else {}), "comentarios_lidos": len(linhas), "videos": [v["titulo"] for v in vids],
         "em": time.strftime("%d/%m/%Y %H:%M"), "ts": time.time()}
    f.setdefault("publico", {})[mid] = g
    canais.gravar_json(arq, f)
    return g


def _cache_transc(pasta):
    return os.path.join(_sub(pasta, "audio"), "transcricoes.json")


def _encaixar(segs, ini, fim, mn, mx):
    """Comeco no inicio de uma frase (para o som entrar na hora) e fim no fim de uma frase, dentro do tempo pedido."""
    if not segs:
        return ini, fim
    ini = min((s["i"] for s in segs), key=lambda x: abs(x - ini))
    fins = [s["f"] for s in segs if mn <= s["f"] - ini <= mx]
    if fins:
        fim = min(fins, key=lambda x: abs(x - fim))
    return max(0.0, ini - 0.15), fim


def escolher_trecho(canal, tid, yt, chat_json, transcrever, mn=30, mx=58, forcar=False):
    pasta, t = pasta_tema(canal, tid)
    arqs = _arqs(pasta, "audio", EXT_AUDIO)
    if not arqs:
        raise ValueError("Salve primeiro os áudios gravados na pasta 01_Audio do tema.")
    if not forcar and trecho_salvo(pasta).get("manual"):  # o que a pessoa marcou nunca e sobrescrito
        return trecho_salvo(pasta)
    try:
        pub = analisar_publico(canal, yt, chat_json)
    except Exception:  # canal sem video modelo/comentarios: escolhe pelo tema e pela letra
        pub = {}
    import trecho
    # versao 1 primeiro: a copia "(1)" da mesma musica fica de fora quando a original esta na pasta
    arqs = [a for a in arqs if re.sub(r" \(\d+\)(\.\w+)$", r"\1", a) == a or re.sub(r" \(\d+\)(\.\w+)$", r"\1", a) not in arqs]
    por_musica, frases_por, falhas = {}, {}, []
    import automatico
    import robo_suno
    faixas, nao_achei = _ler(pasta, "audio").get("faixas") or [], {}
    for a in arqs:
        cam = os.path.join(_sub(pasta, "audio"), a)
        try:
            p, dur = trecho.picos_guardados(pasta, cam)
            frases_por[a] = trecho.frases(pasta, cam, transcrever)
            fx = next((f for f in faixas if f.get("titulo") and f.get("letra")
                       and robo_suno.casa_titulo(os.path.splitext(a)[0], automatico.nomes_da_faixa(f))), None)
            if fx:  # casa a letra marcada ([Refrão], [Fala]…) com o que se ouve
                frases_por[a], faltou = trecho.casar_letra(fx["letra"], frases_por[a])
                if faltou:
                    nao_achei[a] = faltou
            por_musica[a] = trecho.candidatos(frases_por[a], p, dur, mn, mx)
        except Exception as e:  # uma musica que falha nao derruba a escolha entre as outras
            falhas.append(f"{a}: {e}")
    pubtxt = json.dumps({k: pub.get(k) for k in ("busca", "gancho_ideal")}, ensure_ascii=False)
    escolhidos, por_que = trecho.escolher(por_musica, frases_por, t.get("titulo") or "", pubtxt, chat_json)
    if not escolhidos:
        raise ValueError("Não achei trecho nesses áudios. " + por_que + " " + "; ".join(falhas[:2]))
    opcoes = [{k: c[k] for k in ("arquivo", "inicio", "fim", "primeira_frase", "ultima_frase")} for c in escolhidos]
    r = dict(opcoes[0])
    ini, fim = r["inicio"], r["fim"]
    if nao_achei.get(r["arquivo"]):
        por_que += " ⚠ Não achei no áudio: " + ", ".join(nao_achei[r["arquivo"]]) + ". Ouça antes."
    r.update({"duracao": round(fim - ini, 1), "inicio_txt": mmss(ini), "fim_txt": mmss(fim), "por_que": por_que,
              "opcoes": opcoes, "publico": pub, "em": time.strftime("%d/%m/%Y %H:%M")})
    canais.gravar_json(os.path.join(_sub(pasta, "audio"), "trecho_short.json"), r)
    return r


def _para_lixeira(pasta):
    """Manda a pasta para a Lixeira do Windows (da para recuperar por la). Nunca apaga de vez."""
    import subprocess
    cmd = ("Add-Type -AssemblyName Microsoft.VisualBasic; [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory("
           f"'{pasta.replace(chr(39), chr(39) * 2)}', 'OnlyErrorDialogs', 'SendToRecycleBin')")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, creationflags=0x08000000)
    if os.path.isdir(pasta):
        raise ValueError("Não consegui mandar a pasta para a Lixeira: " + (r.stderr or "").strip()[:200])


def cancelar(canal, tid, lixeira=False):
    """Tira o tema da producao e volta para a fila (na mesma posicao). Com lixeira=True, a pasta do tema vai para a
    Lixeira do Windows (da para restaurar por la); sem isso, os arquivos ficam e sao reaproveitados se produzir de novo."""
    d, t = _tema(canal, tid)
    pasta = t.get("pasta")
    if lixeira and pasta and os.path.isdir(pasta):
        _para_lixeira(pasta)
        t.pop("pasta", None)  # o numero fica: a pasta nova nasce vazia, no mesmo lugar
    t["situacao"] = "sugerido"
    t["cancelado_em"] = time.strftime("%d/%m/%Y")
    t.pop("produzindo_em", None)
    temas.gravar(canal, d)
    return t


def trecho_salvo(pasta):
    return canais.ler_json(os.path.join(_sub(pasta, "audio"), "trecho_short.json")) or {}


# ---------------- 📦 Produzidos e ↩ Restaurar (Fase 4, plano 4.3 e 4.4) ----------------
def _todos_videos(pasta, auto=False):
    """1 video por capa (usuario, 06/12/2026): o tema so e produzido com TODOS os videos dele prontos."""
    import montar_video
    import conferencia
    if conferencia.pendentes(pasta) and not auto:  # folha de quadros com erro (ou nao olhada): ainda nao esta produzido
        return False
    try:
        if montar_video.trecho_do_short(pasta) and not os.path.isfile(montar_video.saida_do_short(pasta)):
            return False  # tema so esta completo com o longo E o Short
        return all(v["pronto"] for v in montar_video.videos_do_tema(pasta))
    except Exception:
        return True


def conferir_produzidos(canal):
    """Tema em producao com o video pronto em 06_Video_Final vira PRODUZIDO: sai da fila de producao e o lugar dele na
    agenda fica gravado (marcado "produzido"), para o ritmo nao se perder. Devolve quantos mudaram."""
    with temas.TRAVA:
        return _conferir_produzidos(canal)


def _conferir_produzidos(canal):
    import agenda
    marcar_no_ar(canal)
    d = temas.ler(canal)
    mud = [t for t in d["temas"] if t.get("situacao") == "produzindo" and t.get("pasta") and os.path.isdir(t["pasta"])
           and _arqs(t["pasta"], "video_final", EXT_VIDEO) and _todos_videos(t["pasta"], bool(t.get("auto_produzir")))]
    if not mud:
        return 0
    v = agenda.visao(canal)
    quando = {x["tema_id"]: x.get("quando") for x in v["itens"] if x.get("tema_id") and not x.get("youtube") and not x.get("corte")}
    ag = agenda.ler(canal)
    for t in mud:
        t["situacao"] = "produzido"
        t["produzido_em"] = time.strftime("%d/%m/%Y %H:%M")
        t["produzido_ts"] = time.time()
        q = quando.get(t["id"])
        if q:
            t["agendado_para"] = q
            it = next((i for i in ag["itens"] if i.get("tema_id") == t["id"] and i.get("formato") == v["principal"]), None)
            if not it:
                it = {"id": next((x["id"] for x in v["itens"] if x.get("tema_id") == t["id"] and x.get("id")), None) or os.urandom(4).hex(),
                      "tema_id": t["id"], "formato": v["principal"]}
                ag["itens"].append(it)
            it["data"], it["hora"] = q[:10], q[11:16]
    agenda.gravar(canal, ag)
    temas.gravar(canal, d)
    return len(mud)


def _tamanho(p):
    try:
        return os.path.getsize(p)
    except OSError:
        return 0


def _arq_aprovacao(pasta):
    return os.path.join(_sub(pasta, "video_final"), "aprovacao.json")


def _videos_para_ver(pasta, vids):
    import montar_video
    em_pe = montar_video.capas_em_pe(pasta)
    deit = montar_video.capas_do_tema(pasta)
    ap = canais.ler_json(_arq_aprovacao(pasta)) or {}
    out = []
    for f in vids:
        arq = os.path.join(_sub(pasta, "video_final"), f)
        curto = os.path.splitext(f)[0].endswith("_short")
        capas = em_pe if curto else deit
        a = ap.get(f) or {}
        if a and a.get("ts") != int(os.path.getmtime(arq)):  # foi remontado: a avaliacao antiga nao vale
            a = {}
        out.append({"nome": f, "mb": round(_tamanho(arq) / 1048576, 1), "short": curto, "v": int(os.path.getmtime(arq)), "dur": _dur_video(arq),
                    "capa": os.path.basename(capas[0]) if capas else None, "status": a.get("status", ""),
                    "motivos": a.get("motivos") or [], "obs": a.get("obs", "")})
    return sorted(out, key=lambda x: x["short"])


def _dur_video(arq):
    """Tempo total para a miniatura (o player so le o video depois do play). Medido uma vez por arquivo."""
    import motor
    try:
        return round(motor.medir(arq)["dur"])
    except Exception:
        return 0


def _avisos(pasta):
    import conferencia
    return [x for f in conferencia.pendentes(pasta)
            for x in (f.get("problemas") or [f"{f['video']}: folha de quadros ainda não conferida"])]


def _erros(pasta):
    import erros
    return erros.ler(pasta)


def avaliar(canal, tid, videos, status, motivos=(), obs=""):
    """Aprovar ou Reprovar um video produzido. Nao posta nem apaga nada."""
    _, t = _tema(canal, tid)
    pasta = t.get("pasta") or ""
    ap = canais.ler_json(_arq_aprovacao(pasta)) or {}
    for f in videos:
        arq = os.path.join(_sub(pasta, "video_final"), os.path.basename(f))
        if not os.path.isfile(arq):
            raise ValueError("Esse vídeo não está mais na pasta.")
        ap[os.path.basename(f)] = {"status": "aprovado" if status == "aprovado" else "reprovado",
                                   "motivos": list(motivos), "obs": str(obs)[:500], "ts": int(os.path.getmtime(arq)),
                                   "em": time.strftime("%d/%m/%Y %H:%M")}
    canais.gravar_json(_arq_aprovacao(pasta), ap)
    if status == "aprovado":
        _aprovado_sai_da_fila(canal, tid, pasta, ap)
    return produzidos(canal)


def todos_aprovados(pasta):
    """Todos os videos do tema em 06_Video_Final estao aprovados pelo usuario (e ha pelo menos um)."""
    if not pasta or not os.path.isdir(pasta):
        return False
    vd = _sub(pasta, "video_final")
    nomes = [f for f in os.listdir(vd) if f.lower().endswith(".mp4") and not f.startswith("_")] if os.path.isdir(vd) else []
    ap = canais.ler_json(_arq_aprovacao(pasta)) or {}
    return bool(nomes) and all((ap.get(f) or {}).get("status") == "aprovado" for f in nomes)


def _aprovado_sai_da_fila(canal, tid, pasta, ap):
    """Usuario (11/12/2026): ao APROVAR, o tema sai da lista do modo automatico (tela Producao). Aprovar tambem vale
    como OK dele para o aviso da conferencia final. So sai quando TODOS os videos do tema estao aprovados."""
    vd = _sub(pasta, "video_final")
    nomes = [f for f in os.listdir(vd) if f.lower().endswith(".mp4") and not f.startswith("_")] if os.path.isdir(vd) else []
    if not nomes or any((ap.get(f) or {}).get("status") != "aprovado" for f in nomes):
        return
    try:
        import conferencia
        conferencia.aprovar(pasta)
        import automatico
        automatico.tirar(canal, tid)
    except Exception as e:
        import diario
        diario.erro("Aprovado, mas não consegui tirar o tema da fila", e, tid)


def postagem_completa(pasta):
    d = canais.ler_json(os.path.join(_sub(pasta, "video_final"), "postagem.json")) or {} if os.path.isdir(pasta) else {}
    m = d.get("manuais") or {}
    passos = ["comentario", "capas", "tela_final", "post"] + (["relacionado"] if (d.get("short") or {}).get("id") else [])
    return bool(d.get("longo_programado")) and all(m.get(k) for k in passos)


def faltas_postagem(pasta):
    """Passos do Studio que ainda faltam num tema ja enviado (nomes para a tela)."""
    d = canais.ler_json(os.path.join(_sub(pasta, "video_final"), "postagem.json")) or {} if os.path.isdir(pasta) else {}
    m = d.get("manuais") or {}
    passos = ["comentario", "capas", "tela_final", "post"] + (["relacionado"] if (d.get("short") or {}).get("id") else [])
    nomes = {"comentario": "comentário fixado", "capas": "capas", "tela_final": "tela final", "post": "post na Comunidade",
             "relacionado": "vídeo relacionado do Short"}
    return [nomes[k] for k in passos if not m.get(k)]


def ja_no_youtube(pasta):
    """O longo ja foi enviado e programado (ou publicado): o tema sai de Produzidos (usuario, 11/12/2026)."""
    d = canais.ler_json(os.path.join(_sub(pasta, "video_final"), "postagem.json")) or {} if os.path.isdir(pasta) else {}
    return bool(d.get("longo_programado"))


def postagem(pasta):
    """O que o app ja enviou deste tema: {"ids": videos no YouTube, "quando": data do longo programado ou ""}."""
    d = canais.ler_json(os.path.join(_sub(pasta, "video_final"), "postagem.json")) or {} if pasta and os.path.isdir(pasta) else {}
    return {"longo": (d.get("longo") or {}).get("id"), "short": (d.get("short") or {}).get("id"),
            "quando": str(d.get("quando_longo") or "")[:16] if d.get("longo_programado") else ""}


def marcar_no_ar(canal, agora=None):
    """Tema que o app programou e cuja hora ja passou esta NO AR: vira "publicado", mesmo com titulo diferente do tema
    (12/12/2026, usuario: o tema publicado aparecia como atrasado). Com passo do Studio faltando, espera em Videos postados.
    O registro repetido do mesmo video, que entrou pela leitura do canal, e juntado a ele. Devolve quantos mudaram."""
    agora = agora or time.strftime("%Y-%m-%dT%H:%M")
    d = temas.ler(canal)
    n = 0
    for t in list(d["temas"]):
        if t.get("situacao") != "produzido":
            continue
        p = postagem(t.get("pasta"))
        if not p["quando"] or p["quando"] > agora or faltas_postagem(t["pasta"]):
            continue
        rep = next((o for o in d["temas"] if o is not t and p["longo"] and o.get("origem") == "meu canal"
                    and (o.get("video") or {}).get("id") == p["longo"]), None)
        t["situacao"] = "publicado"
        t["publicado_em"] = f"{p['quando'][8:10]}/{p['quando'][5:7]}/{p['quando'][:4]}"
        t["video"] = rep["video"] if rep else {"id": p["longo"], "titulo": _ler(t["pasta"], "seo").get("titulo") or t["titulo"],
                                               "publicado": p["quando"][:10], "views": None}
        if rep:
            d["temas"].remove(rep)
        n += 1
    if n:
        temas.gravar(canal, d)
    return n


def programados(canal, agora=None):
    """Videos que ja estao no YouTube esperando a hora (o contador publico do YouTube so soma quando vao ao ar).
    13/12/2026, usuario: o envio chegou a 100%, ja conta mais 1. Junta os do app com os que a Agenda leu, sem repetir."""
    import agenda
    agora = agora or time.strftime("%Y-%m-%dT%H:%M")
    ids = {v["id"]: v["quando"] for v in agenda.ler(canal)["youtube"]}
    for t in temas.ler(canal)["temas"]:
        p = t.get("pasta") or ""
        if t.get("situacao") == "produzido" and ja_no_youtube(p):
            d = canais.ler_json(os.path.join(_sub(p, "video_final"), "postagem.json")) or {}
            for k in ("longo", "short"):
                if (d.get(k) or {}).get("id"):
                    ids[d[k]["id"]] = d.get("quando_" + k) or ""
    return sum(str(q)[:16] > agora for q in ids.values())


def pendentes_postados(canal):
    """Temas que ja estao no YouTube mas com passo do Studio faltando: aparecem em Videos postados."""
    out = []
    for t in temas.ler(canal)["temas"]:
        pasta = t.get("pasta") or ""
        if t.get("situacao") == "produzido" and ja_no_youtube(pasta):
            f = faltas_postagem(pasta)
            if f:
                out.append({"id": t["id"], "titulo": t["titulo"], "numero": t.get("numero"), "falta": f})
    return out


def produzidos(canal):
    """Lista dos produzidos (o mais novo primeiro). So o ULTIMO produzido pode ser restaurado."""
    import agenda
    conferir_produzidos(canal)
    v = agenda.visao(canal)
    na_ag = {x["tema_id"]: x for x in v["itens"] + v["sem_data"] if x.get("tema_id") and not x.get("youtube") and not x.get("corte")}
    quando = {k: x.get("quando") for k, x in na_ag.items()}
    lst = [t for t in temas.ler(canal)["temas"] if t.get("situacao") == "produzido"]
    lst.sort(key=lambda t: t.get("produzido_ts") or 0, reverse=True)
    out = []
    for n, t in enumerate(lst):
        pasta = t.get("pasta") or ""
        if ja_no_youtube(pasta):  # 11/12/2026: ja subiu e esta programado -> Videos postados (o que falta aparece la)
            continue
        vids = _arqs(pasta, "video_final", EXT_VIDEO) if os.path.isdir(pasta) else []
        caps = _arqs(pasta, "capa", EXT_IMG) if os.path.isdir(pasta) else []
        vids = [v for v in vids if "_montando" not in v]
        out.append({"id": t["id"], "titulo": t["titulo"], "titulo_short": t.get("titulo_short"),
                    "numero": t.get("numero"), "produzido_em": t.get("produzido_em"),
                    "quando": quando.get(t["id"]) or t.get("agendado_para"),
                    "editavel": bool(na_ag.get(t["id"], {}).get("editavel")), "data_fixa": bool(na_ag.get(t["id"], {}).get("data_fixa")),
                    "campeao": t.get("campeao"),
                    "videos": _videos_para_ver(pasta, vids) if vids else [],
                    "avisos": _avisos(pasta) if os.path.isdir(pasta) else [],
                    "erros": _erros(pasta) if os.path.isdir(pasta) else [],
                    "capa": os.path.join(_sub(pasta, "capa"), caps[0]) if caps else None,
                    "pasta": pasta, "ultimo": n == 0})
    return {"lista": out}


def restaurar(canal, tid, agora=None):
    """↩ Restaurar o ULTIMO produzido: os arquivos gerados vao para a Lixeira, a pasta do tema volta vazia (so com o
    tema) e ele e reagendado: data original se ainda nao passou; se passou, a proxima data livre do ritmo em uso."""
    import agenda
    from datetime import datetime
    agora = agora or datetime.now().replace(second=0, microsecond=0)
    d, t = _tema(canal, tid)
    if t.get("situacao") != "produzido":
        raise ValueError("Só um tema produzido (e ainda não postado) pode ser restaurado.")
    ult = max((x for x in d["temas"] if x.get("situacao") == "produzido"), key=lambda x: x.get("produzido_ts") or 0)
    if ult["id"] != tid:
        raise ValueError("Só o último produzido pode ser restaurado.")
    v = agenda.visao(canal, agora)
    antes = next((x.get("quando") for x in v["itens"] if x.get("tema_id") == tid and not x.get("youtube") and not x.get("corte")), None) \
        or t.get("agendado_para")
    pasta = t.get("pasta")
    if pasta and os.path.isdir(pasta):
        _para_lixeira(pasta)
    if pasta:  # a pasta volta vazia, so com o tema
        os.makedirs(pasta, exist_ok=True)
        canais.gravar_json(os.path.join(pasta, "tema.json"), {"id": t["id"], "titulo": t["titulo"], "titulo_short": t.get("titulo_short"),
                                                              "restaurado_em": time.strftime("%d/%m/%Y %H:%M")})
    for k in ("produzido_em", "produzido_ts", "agendado_para", "produzindo_em"):
        t.pop(k, None)
    t["situacao"] = "sugerido"
    t["restaurado_em"] = time.strftime("%d/%m/%Y %H:%M")
    temas.gravar(canal, d)
    ag = agenda.ler(canal)
    it = next((i for i in ag["itens"] if i.get("tema_id") == tid and i.get("formato") == v["principal"]), None)
    mesma = bool(antes and antes > agora.isoformat(timespec="minutes"))
    if mesma:
        if not it:
            it = {"id": os.urandom(4).hex(), "tema_id": tid, "formato": v["principal"]}
            ag["itens"].append(it)
        it["data"], it["hora"], it["manual"] = antes[:10], antes[11:16], True
    elif it:  # a data ja passou: sem data fixa, a agenda poe na proxima data livre
        for k in ("data", "hora", "manual"):
            it.pop(k, None)
    agenda.gravar(canal, ag)
    nv = agenda.visao(canal, agora)
    novo = next((x.get("quando") for x in nv["itens"] if x.get("tema_id") == tid and not x.get("youtube") and not x.get("corte")), None)
    return {"tema": tid, "titulo": t["titulo"], "quando": novo, "mesma_data": mesma and novo == antes}
