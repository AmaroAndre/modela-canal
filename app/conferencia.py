"""CONFERENCIAS antes de dar o video como pronto: letra (portugues), legenda x letra e folha de quadros das cenas.
Usa so a IA de texto/imagem escolhida pelo usuario no seletor (as gratuitas por padrao)."""
import base64
import difflib
import io
import os
import re
import subprocess
import time
import unicodedata

import base
import pastas

PEDIDO_REVISAO = """Releia estas letras de música, que são em IDIOMA_AQUI, procurando SÓ erros de escrita nesse idioma
(ortografia, acentos, concordância, palavra trocada ou sem sentido). NUNCA traduza nem troque o idioma. Não mude estilo, rimas nem as marcas entre colchetes. Responda SÓ em JSON:
{"correcoes": [{"faixa": 1, "errado": "trecho exato como está", "certo": "trecho corrigido"}]}
Sem erros: {"correcoes": []}
"""


def revisar_letras(faixas, chat_json, cod="pt-BR"):
    """Corrige na propria letra e devolve a lista do que mudou (aparece na tela). Faixa 'mantida' (ja gravada): so avisa."""
    try:
        r = chat_json(PEDIDO_REVISAO.replace("IDIOMA_AQUI", __import__("idioma").nome(cod)) + "\n".join(f"### FAIXA {i}\n{f.get('letra', '')}" for i, f in enumerate(faixas, 1)))
        corr = r.get("correcoes") or []
    except Exception as e:
        return [f"NÃO revisadas: {e}"]
    out = []
    for c in corr:
        try:
            i, a, b = int(c["faixa"]) - 1, str(c["errado"]), str(c["certo"])
            f = faixas[i]
        except (KeyError, ValueError, IndexError, TypeError):
            continue
        if not a or a == b or a not in f.get("letra", ""):
            continue
        if f.get("mantida"):
            out.append(f"Faixa {i + 1} (já gravada, não mudei): \"{a}\" deveria ser \"{b}\"")
        else:
            f["letra"] = f["letra"].replace(a, b)
            out.append(f"Faixa {i + 1}: \"{a}\" → \"{b}\"")
    return out or ["Sem erros encontrados."]


def _n(p):
    p = unicodedata.normalize("NFD", p.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", p)


# frases que o transcritor inventa (ninguem canta): nunca vao para a tela, mesmo sem letra no tema.
# A pessoa ve e muda a lista em Configuracoes; o arquivo fica junto dos canais.
BLOQUEIO_PADRAO = ["Legenda Adriana Zanotto", "Legendas pela comunidade Amara.org", "Amara.org", "Legendado por",
                   "Tradução e legendas", "Legendas por", "Obrigado por assistir", "Obrigada por assistir",
                   "Inscreva-se no canal", "Deixe seu like", "Até o próximo vídeo"]


def _arq_bloqueio():
    import canais
    return os.path.join(canais.BASE, "legenda_bloqueio.json")


def bloqueio():
    v = base.ler_json(_arq_bloqueio(), {}).get("frases")
    return list(BLOQUEIO_PADRAO) if v is None else v


def gravar_bloqueio(frases):
    lst = [x.strip()[:120] for x in frases if x.strip()]
    os.makedirs(os.path.dirname(_arq_bloqueio()), exist_ok=True)
    base.gravar_json(_arq_bloqueio(), {"frases": lst})
    return lst


def sem_inventadas(palavras, letras=()):
    """Tira as frases bloqueadas. Frase que esta na propria letra nao e bloqueada."""
    n = [_n(w["word"]) for w in palavras]
    cantado = [" " + " ".join(_n(x) for x in l) + " " for l in letras]
    fora = set()
    for frase in bloqueio():
        f = [x for x in (_n(p) for p in frase.split()) if x]
        if not f or any(" " + " ".join(f) + " " in c for c in cantado):
            continue
        fora |= {k for i in range(len(n)) if n[i:i + len(f)] == f for k in range(i, i + len(f))}
    return [w for i, w in enumerate(palavras) if i not in fora]


def _da_letra(trecho, letra):
    """Do que foi ouvido fora de ordem (refrao repetido, por exemplo), so o que existe na letra, 2 palavras seguidas
    ou mais, com a grafia da letra."""
    a, b = [_n(w["word"]) for w in trecho], [_n(x) for x in letra]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)

    def achar(a1, a2):
        m = sm.find_longest_match(a1, a2, 0, len(b))
        if m.size < 2:
            return []
        meio = [{"word": letra[m.b + k].strip(",.;:\"()"), "start": trecho[m.a + k]["start"], "end": trecho[m.a + k]["end"]}
                for k in range(m.size)]
        return achar(a1, m.a) + meio + achar(m.a + m.size, a2)

    return achar(0, len(a))


class Legenda:
    """Compara o que foi ouvido com a letra do tema e usa a grafia da letra. O que for diferente de verdade
    (repeticao ou mudanca no canto) fica como foi ouvido e entra nas anotacoes."""

    def __init__(self, pasta):
        d = base.ler_json(os.path.join(pastas.tema_sub(pasta, "audio"), "audio.json"), {})
        self.letras = [re.sub(r"\[[^\]]*\]", " ", f.get("letra") or "").split() for f in d.get("faixas") or []]
        self.letras = [x for x in self.letras if x]
        self.notas = []
        self.capa_ate = {}  # audio -> segundo da musica em que a capa sai da tela

    def __call__(self, palavras, arq):
        nome, palavras = os.path.basename(arq), sem_inventadas(palavras, self.letras)
        self.notas = [x for x in self.notas if not x.startswith(nome + ":")]
        ouv = [_n(w["word"]) for w in palavras]
        melhor, nota = None, 0
        for letra in self.letras:
            r = difflib.SequenceMatcher(None, ouv, [_n(x) for x in letra], autojunk=False).ratio()
            if r > nota:
                melhor, nota = letra, r
        if not palavras or nota < 0.4:
            self.notas.append(f"{nome}: sem letra deste áudio no tema; legenda NÃO comparada")
            return self._depois_da_capa(palavras, nome)
        sm = difflib.SequenceMatcher(None, ouv, [_n(x) for x in melhor], autojunk=False)
        out = []
        for op, a1, a2, b1, b2 in sm.get_opcodes():
            trecho, certo = palavras[a1:a2], melhor[b1:b2]
            if op == "equal" or (op == "replace" and len(trecho) <= 5 and len(certo) <= 5):
                ini, fim = trecho[0]["start"], trecho[-1]["end"]
                passo = (fim - ini) / len(certo)
                for k, c in enumerate(certo):
                    w = trecho[k] if len(trecho) == len(certo) else {"start": ini + k * passo, "end": ini + (k + 1) * passo}
                    out.append({"word": c.strip(",.;:\"()"), "start": w["start"], "end": w["end"]})
                if op == "replace":
                    self.notas.append(f"{nome}: corrigido \"{' '.join(w['word'].strip() for w in trecho)}\" → \"{' '.join(certo)}\"")
            elif trecho:
                # TRAVA (10/12/2026, pedido do usuario): na tela so entra o que esta na letra
                ficou = _da_letra(trecho, melhor)
                out += ficou
                if len(ficou) < len(trecho):
                    fora = [w for w in trecho if not any(w["start"] == x["start"] for x in ficou)]
                    self.notas.append(f"{nome}: fora da letra em {int(fora[0]['start'])} s, NÃO vai para a tela: "
                                      f"\"{' '.join(w['word'].strip() for w in fora)[:90]}\"")
        return self._depois_da_capa(out, nome)

    def _depois_da_capa(self, palavras, nome):
        ate = self.capa_ate.get(nome, 0)
        if not ate:  # video sem capa: legenda normal do comeco ao fim
            return palavras
        # a palavra que esta sendo cantada quando a capa sai ja aparece nesse instante
        return [{**w, "start": max(w["start"], ate)} for w in palavras if w["end"] > ate + 0.1]


def _tempos(p):
    """Meio de cada cena na primeira volta do fundo."""
    t = float((p.get("abertura") or {}).get("dur") or 0)
    out = []
    for c in p["video"]:
        out.append(t + c["dur"] / 2)
        t += c["dur"] - float(c.get("trans") or 0)
    return out


def _luz(q):
    """Media e desvio do brilho do quadro, pelo histograma."""
    h = q.convert("L").histogram()
    n = sum(h) or 1
    m = sum(i * c for i, c in enumerate(h)) / n
    return m, (sum(c * (i - m) ** 2 for i, c in enumerate(h)) / n) ** 0.5


def faixas_pretas(q):
    """Enquadramento (usuario, 11/12/2026): confere NO QUADRO montado se sobrou faixa preta em volta (imagem que nao
    preenche a tela). Devolve o lado ('em cima e embaixo', 'nos lados') ou ''."""
    import numpy as np
    g = np.asarray(q.convert("L"), dtype=np.float32)
    h, w = g.shape
    if h < 20 or w < 20:
        return ""

    def preta(faixa):
        return faixa.mean() < 10 and faixa.std() < 8

    k = max(3, int(min(h, w) * 0.04))
    miolo = g[h // 4:3 * h // 4, w // 4:3 * w // 4]
    if miolo.mean() < 16:  # cena escura de verdade: nao da para afirmar
        return ""
    vert = preta(g[:k, :]) and preta(g[-k:, :])
    lado = preta(g[:, :k]) and preta(g[:, -k:])
    return "em cima e embaixo" if vert else ("nos lados" if lado else "")


def _folha(video, tempos, saida):
    from PIL import Image, ImageDraw  # sem ImageStat: o programa instalado nao tem esse modulo
    col, w, h = 5, 384, 216
    im = Image.new("RGB", (col * w, ((len(tempos) + col - 1) // col) * h), (0, 0, 0))
    d = ImageDraw.Draw(im)
    vazios = []
    for i, t in enumerate(tempos):
        r = subprocess.run([base.FFMPEG, "-v", "error", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1", "-vf",
                            f"scale={w}:{h}:force_original_aspect_ratio=decrease", "-f", "image2pipe", "-vcodec", "png", "-"],
                           capture_output=True, creationflags=base.SEM_JANELA)
        x, y = (i % col) * w, (i // col) * h
        if r.stdout:
            q = Image.open(io.BytesIO(r.stdout)).convert("RGB")
            im.paste(q, (x + (w - q.width) // 2, y + (h - q.height) // 2))  # Short em pe: sem esticar
            media, desvio = _luz(q)
            if media < 14:
                vazios.append(f"cena {i + 1}: quadro preto")
            elif desvio < 6:
                vazios.append(f"cena {i + 1}: fundo liso")
        else:
            vazios.append(f"cena {i + 1}: não consegui tirar o quadro")
        d.rectangle([x, y, x + 92, y + 16], fill=(0, 0, 0))
        d.text((x + 4, y + 3), f"{i + 1}  {int(t) // 60}:{int(t) % 60:02d}", fill=(255, 255, 0))
    im.save(saida, quality=85)
    partes = [im.crop((0, y, col * w, min(im.height, y + POR_FOLHA // col * h)))
              for y in range(0, im.height, POR_FOLHA // col * h)]
    return partes, vazios


# Usuario (11/12/2026): o CONTEUDO das imagens e conferido no download das cenas (cenas_robo.conferir_e_refazer).
# Aqui so os erros que a MONTAGEM pode causar.
PEDIDO_FOLHA = """Esta é uma folha de quadros de um vídeo JÁ MONTADO: 1 quadro por cena, numerado em amarelo no canto. As imagens
de fundo já foram conferidas antes: NÃO julgue o conteúdo da foto (paisagem, composição, tema). Aponte SÓ erros DA MONTAGEM:
- quadro preto, branco ou vazio; imagem esticada, achatada ou cortada pela montagem (pedaço faltando). Faixa preta NÃO é com você (o app mede sozinho);
- tela final tipo "thanks for watching" ou texto/logo de terceiros sobreposto ao vídeo;
- texto nosso em idioma diferente de {idioma}.
{legenda} {marca}
O número amarelo é meu, não é erro. O botão vermelho INSCREVA-SE (ou SUBSCRIBE, no idioma do canal) com o sino é nosso, não é erro. Responda SÓ em JSON, citando o número amarelo:
{{"erros": ["cena N: o que está errado"], "alguma_legenda": true}}
(erros vazio se tudo certo). "alguma_legenda": true se PELO MENOS UM quadro tem legenda na tela (texto branco/amarelo de letra de música). Quadro sem legenda NÃO é erro:
há trechos sem fala ou canto. Nunca cite "falta legenda" de uma cena."""

# 13/12/2026: a logo e medida pelo APP. A montagem a poe por cima do video inteiro; a IA "nao viu" a logo em 2 cenas em que
# ela estava e o video pronto ficou sem ir ao ar. O que a IA disser sobre a logo nao conta.
SEM_LOGO = "a logo do canal não aparece no vídeo (medido pelo app)"
_IA_LOGO = re.compile(r"(falta|sem |ausen|n[aã]o (tem|h[aá]|aparec|possui)).{0,40}(logo|marca d)|(logo|marca d).{0,60}(falt|ausen|n[aã]o (est|aparec|h[aá]))", re.I)


def medir_logo(folha, cenas, wm, logo, em_pe=False):
    """Quanto a media das cenas, no lugar da logo, se parece com a logo (1 = igual). As paisagens mudam e se anulam na
    media; a logo fica. None = nao deu para medir."""
    import numpy as np
    from PIL import Image
    cel_w, h = 384, 216
    w = round(h * 9 / 16) if em_pe else cel_w
    lado = round(w * wm["tam"] / 100)
    x, y = round((cel_w - w) / 2 + w * wm["x"] / 100 - lado / 2), round(h * wm["y"] / 100 - lado / 2)
    if lado < 10 or x < 0 or y < 0 or x + lado > cel_w or y + lado > h or cenas < 4:
        return None
    with Image.open(logo) as im:
        im = im.convert("RGBA")
        s = min(im.size)
        im = im.crop(((im.width - s) // 2, (im.height - s) // 2, (im.width + s) // 2, (im.height + s) // 2)).resize((lado, lado), Image.LANCZOS)
    alvo, alfa = np.asarray(im.convert("L"), dtype=float), np.asarray(im.split()[3], dtype=float)
    yy, xx = np.mgrid[:lado, :lado]
    ver = ((xx - lado / 2 + .5) ** 2 + (yy - lado / 2 + .5) ** 2 < (lado / 2 - 1) ** 2) & (alfa > 128)
    ver &= ~((yy + y < 18) & (xx + x < 94))  # o numero amarelo da folha
    if ver.sum() < 60 or alvo[ver].std() < 5:
        return None
    with Image.open(folha) as f:
        f = np.asarray(f.convert("L"), dtype=float)
    soma = np.mean([f[(i // 5) * h + y:(i // 5) * h + y + lado, (i % 5) * cel_w + x:(i % 5) * cel_w + x + lado] for i in range(cenas)], axis=0)
    if soma[ver].std() < 1:
        return 0.0
    return float(np.corrcoef(soma[ver], alvo[ver])[0, 1])


POR_FOLHA = 20  # quadros por pedido: folha maior que isso a IA enxerga pequeno demais


def _arq(pasta):
    return os.path.join(pastas.tema_sub(pasta, "montagem"), "conferencia.json")


def conferir_video(pasta, p, video, legenda=None, marca=False, cod="pt-BR", na_imagem=True):
    import ia
    nome = os.path.basename(video)
    folha = os.path.join(pastas.tema_sub(pasta, "montagem"), f"folha_quadros_{os.path.splitext(nome)[0]}.jpg")
    problemas, olhou, viu_legenda = [], False, False
    try:
        partes, problemas = _folha(video, _tempos(p), folha)
        pedido = PEDIDO_FOLHA.format(
            idioma=__import__("idioma").nome(cod), tema=p.get("nome", "").replace("_", " "),
            legenda=("A legenda é nossa: só é erro se estiver cortada na borda, sobreposta, ilegível ou se NENHUM quadro "
                     "da folha tiver legenda." if legenda and na_imagem else
                     "Este vídeo NÃO tem legenda na imagem, e isso está certo." if legenda else ""),
            marca="A logo do canto é do nosso canal; NÃO fale dela (o app mede sozinho).")
        for im in partes:
            b = io.BytesIO()
            im.save(b, "JPEG", quality=85)
            r = ia.olhar_json([{"type": "text", "text": pedido},
                               {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()}}])
            problemas += [str(x) for x in r.get("erros") or []
                          if not _IA_LOGO.search(str(x)) and not re.search(r"(falta|sem|ausen\w*|n[aã]o (tem|h[aá])).{0,25}legenda|legenda.{0,25}(falta|ausen)", str(x), re.I)]
            viu_legenda = viu_legenda or r.get("alguma_legenda") is not False
        # so e erro faltar legenda no VIDEO INTEIRO e apenas se ela estava prevista (video sem legenda e permitido)
        if legenda is not None and na_imagem and not viu_legenda:
            problemas.append("nenhuma legenda apareceu no vídeo inteiro (ela estava ligada)")
        if marca:  # (posicao e tamanho da logo, arquivo)
            try:
                igual = medir_logo(folha, len(_tempos(p)), *marca, em_pe=os.path.splitext(nome)[0].endswith("_short"))
                if igual is not None and igual < 0.7:  # com logo da 0,82 a 0,88; sem, no maximo 0,60
                    problemas.append(SEM_LOGO)
            except Exception:
                import traceback
                traceback.print_exc()
        olhou = True
    except Exception as e:
        problemas = problemas + [f"A IA não olhou a folha ({str(e)[:120]}): abra e confira."]
    d = base.ler_json(_arq(pasta), {})
    d[nome] = {"folha": folha, "problemas": problemas, "aprovado": olhou and not problemas,
               "legenda": legenda.notas if legenda else [], "em": time.strftime("%d/%m/%Y %H:%M")}
    base.gravar_json(_arq(pasta), d)
    try:  # relatorio com foto e trecho + o que o app aprende
        import erros
        erros.registrar(pasta, p, video, problemas, d[nome]["legenda"], _tempos(p))
    except Exception:
        import traceback
        traceback.print_exc()
    return d[nome]


_SEM_LEGENDA = re.compile(r"(nenhum|falta|sem |ausen|n[aã]o (tem|h[aá]|possui)).*legenda|legenda.*(falta|ausen|n[aã]o aparec)", re.I)


def _legenda_em_arquivo(pasta, nome):
    """O .srt e gravado DEPOIS do video so na montagem rapida; com legenda na imagem nao existe ou e mais velho."""
    v = os.path.join(pastas.tema_sub(pasta, "video_final"), nome)
    s = os.path.splitext(v)[0] + ".srt"
    return os.path.isfile(v) and os.path.isfile(s) and os.path.getmtime(s) >= os.path.getmtime(v)


def ler(pasta):
    out = []
    for k, v in base.ler_json(_arq(pasta), {}).items():
        p = v.get("problemas") or []
        if any(x != SEM_LOGO and _IA_LOGO.search(x) for x in p):  # alarme antigo da IA sobre a logo
            p = [x for x in p if x == SEM_LOGO or not _IA_LOGO.search(x)]
            v = {**v, "problemas": p, "aprovado": not p}
        if p and not v.get("aprovado") and _legenda_em_arquivo(pasta, k):
            # 13/12/2026: 4 videos prontos do Faithful nao foram enviados porque a conferencia procurava na imagem a legenda .srt
            resto = [x for x in p if not _SEM_LEGENDA.search(x)]
            v = {**v, "problemas": resto, "aprovado": not resto}
        out.append({"video": k, **v})
    return out


def pendentes(pasta):
    return [x for x in ler(pasta) if not x.get("aprovado")]


def aprovar(pasta):
    d = base.ler_json(_arq(pasta), {})
    for v in d.values():
        v["aprovado"], v["aprovado_pelo_usuario"] = True, time.strftime("%d/%m/%Y %H:%M")
    base.gravar_json(_arq(pasta), d)


def abrir(pasta):
    for x in ler(pasta):
        if os.path.isfile(x["folha"]):
            os.startfile(x["folha"])
