r"""CAMADAS POR CIMA DO VIDEO (06/12/2026): tudo o que o 🎨 Editor do video do Modela mostra na previa sai igual no
video montado: efeitos, espectro de audio (6 modelos, desenhados pelo proprio app a partir da musica), marca d'agua
(logo do canal, redonda, 70%), legenda (transcricao com o tempo de cada palavra -> .ass: branca com sombra, karaoke,
caixa alta ou baixa, fundo escuro) e o Inscreva-se animado (👍 -> INSCREVA-SE vira INSCRITO -> 🔔).
Posicoes e tamanhos em % da tela, iguais aos da previa (editor.py).
"""
import json
import math
import os
import subprocess
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import base

FPS_ESP = 15  # quadros por segundo do espectro (leve e ainda fluido)


def _par(n):
    return max(2, int(round(n / 2)) * 2)


def _cor(h):
    h = (h or "#ffffff").lstrip("#")
    return "0x" + (h if len(h) == 6 else "ffffff")


def _fonte(tam, negrito=True, emoji=False):
    nomes = (["seguiemj.ttf", "seguisym.ttf"] if emoji else
             (["arialbd.ttf", "segoeuib.ttf"] if negrito else ["arial.ttf", "segoeui.ttf"]))
    for n in nomes:
        p = os.path.join(r"C:\Windows\Fonts", n)
        if os.path.exists(p):
            return ImageFont.truetype(p, max(6, int(tam)))
    return ImageFont.load_default()


def _esc_filtro(p):
    return p.replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


# ======================= ESPECTRO =======================
def _caixa_esp(E, W, H):
    bw = _par(W * E["tam"] / 100)
    if E.get("modelo") == "circulo":
        return bw, bw
    alt = E.get("alt") or (9 if W > H else 6)
    return bw, _par(H * alt / 100)


def _niveis(wav_arq, n, avisar, parar):
    """Gera, quadro a quadro, a forca de n faixas de frequencia (0..1), suavizada como nos visualizadores."""
    with wave.open(wav_arq, "rb") as w:
        sr, ch, total = w.getframerate(), w.getnchannels(), w.getnframes()
        hop, win = sr // FPS_ESP, 2048
        janela = np.hanning(win)
        freqs = np.fft.rfftfreq(win, 1 / sr)
        bordas = np.logspace(math.log10(50), math.log10(10000), n + 1)
        idx = [np.where((freqs >= bordas[i]) & (freqs < max(bordas[i + 1], bordas[i] + sr / win)))[0] for i in range(n)]
        buf = np.zeros(win, dtype=np.float32)
        atual = np.zeros(n, dtype=np.float32)
        quadros = total // hop + 1
        for q in range(quadros):
            dados = np.frombuffer(w.readframes(hop), dtype=np.int16)
            if ch > 1 and dados.size:
                dados = dados.reshape(-1, ch).mean(axis=1)
            dados = dados.astype(np.float32) / 32768
            buf = np.concatenate([buf[len(dados):], dados]) if len(dados) < win else dados[-win:]
            mag = np.abs(np.fft.rfft(buf * janela)) / (win / 4)
            v = np.array([mag[ix].mean() if len(ix) else 0 for ix in idx])
            db = 20 * np.log10(v + 1e-9)
            alvo = np.clip((db + 62) / 52, 0, 1)
            atual = np.where(alvo > atual, atual + (alvo - atual) * 0.65, atual + (alvo - atual) * 0.18)
            if q % (FPS_ESP * 30) == 0:
                avisar(q / quadros * 100, f"Criando o espectro de áudio: {q // FPS_ESP // 60} de {quadros // FPS_ESP // 60} min")
                if parar and parar():
                    raise InterruptedError("Parado pelo usuário.")
            yield atual


def _desenhar(m, v, bw, bh):
    im = Image.new("L", (bw, bh), 0)
    d = ImageDraw.Draw(im)
    n = len(v)
    if m == "circulo":
        cx = cy = bw / 2
        r0 = bw * 0.28
        for i in range(n):
            a = i / n * 2 * math.pi - math.pi / 2
            L = bw * 0.04 + bw * 0.18 * v[i]
            x1, y1 = cx + math.cos(a) * r0, cy + math.sin(a) * r0
            x2, y2 = cx + math.cos(a) * (r0 + L), cy + math.sin(a) * (r0 + L)
            d.line([(x1, y1), (x2, y2)], fill=255, width=max(2, int(bw / 90)))
        return im
    gap = {"linha": 1, "espelho": 2, "base": 2}.get(m, max(3, bw // 160))
    larg = (bw - gap * (n - 1)) / n
    for i in range(n):
        x1 = i * (larg + gap)
        x2 = x1 + max(1, larg)
        if m in ("espelho", "capsula"):
            h = max(larg if m == "capsula" else 2, bh * (0.12 + 0.88 * v[i]))
            y1, y2 = (bh - h) / 2, (bh + h) / 2
            if m == "capsula":
                d.rounded_rectangle([x1, y1, x2, y2], radius=larg / 2, fill=255)
            else:
                d.rectangle([x1, y1, x2, y2], fill=255)
        else:
            h = max(2, bh * (0.06 + 0.94 * v[i]))
            d.rectangle([x1, bh - h, x2, bh], fill=255)
    return im


def _ordem(m, niveis, n):
    """Onda espelhada: graves no meio, agudos para as pontas (igual a referencia do CapCut)."""
    if m != "espelho":
        return niveis
    meio = n // 2
    out = np.zeros(n, dtype=np.float32)
    for i in range(n):
        out[i] = niveis[min(len(niveis) - 1, abs(i - meio))]
    out[meio] = max(out[meio], niveis.max())
    return out


def espectro(E, W, H, som, tmp, avisar, parar):
    """Video em tons de cinza (branco = barra) do espectro: vira a mascara da cor escolhida na montagem."""
    m = E.get("modelo") or "barras"
    n = {"linha": 40, "circulo": 32, "espelho": 33, "capsula": 20, "base": 70}.get(m, 24)
    bw, bh = _caixa_esp(E, W, H)
    saida = os.path.join(tmp, "espectro.mp4")
    nb = n // 2 + 1 if m == "espelho" else n
    p = subprocess.Popen([base.FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{bw}x{bh}",
                          "-r", str(FPS_ESP), "-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
                          "-pix_fmt", "yuv420p", saida], stdin=subprocess.PIPE, creationflags=base.SEM_JANELA)
    try:
        for v in _niveis(som, nb, avisar, parar):
            p.stdin.write(_desenhar(m, _ordem(m, v, n), bw, bh).tobytes())
    finally:
        p.stdin.close()
        p.wait()
    if p.returncode:
        raise RuntimeError("Espectro: o ffmpeg falhou ao gravar.")
    return saida, bw, bh


# ======================= MARCA D'AGUA =======================
def achar_logo(pasta_canal):
    import pastas
    d = pastas.sub(pasta_canal, "identidade")
    if not os.path.isdir(d):
        return None
    ims = [f for f in os.listdir(d) if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]
    if not ims:  # logo/marca d'agua que o Radar deixou na pasta da modelagem mais recente
        sub = ""
        try:
            subs = [os.path.join(d, x) for x in os.listdir(d) if os.path.isfile(os.path.join(d, x, "identidade.json"))]
            sub = max(subs, key=lambda x: os.path.getmtime(os.path.join(x, "identidade.json"))) if subs else ""
        except Exception:
            sub = ""
        if sub:
            d = sub
            ims = [f for f in os.listdir(d) if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp")) and "banner" not in f.lower()]
    pref = sorted(ims, key=lambda f: (0 if "marca" in f.lower() else 1 if "logo" in f.lower() else 2, f))
    return os.path.join(d, pref[0]) if pref else None


def marca(M, W, logo, tmp):
    lado = _par(W * M["tam"] / 100)
    with Image.open(logo) as im:
        im = im.convert("RGBA")
        s = min(im.size)
        im = im.crop(((im.width - s) // 2, (im.height - s) // 2, (im.width + s) // 2, (im.height + s) // 2)).resize((lado, lado), Image.LANCZOS)
    masc = Image.new("L", (lado * 4, lado * 4), 0)
    ImageDraw.Draw(masc).ellipse([0, 0, lado * 4 - 1, lado * 4 - 1], fill=178)  # 70%
    masc = masc.resize((lado, lado), Image.LANCZOS)
    a = np.minimum(np.asarray(im.split()[3], dtype=np.float32), np.asarray(masc, dtype=np.float32))
    im.putalpha(Image.fromarray(a.astype(np.uint8)))
    arq = os.path.join(tmp, "marca.png")
    im.save(arq)
    return arq, lado


# ======================= LEGENDA (.ass) =======================
def _t_ass(s):
    s = max(0, s)
    return f"{int(s // 3600)}:{int(s % 3600 // 60):02d}:{s % 60:05.2f}"


def _blocos(palavras, maxp, maxc):
    """Junta as palavras em blocos de legenda: quebra em pausa > 0,7 s, fim de frase ou tamanho."""
    out, cur = [], []
    for w in palavras:
        if cur and (w["start"] - cur[-1]["end"] > 0.7 or len(cur) >= maxp
                    or len(" ".join(x["word"] for x in cur + [w])) > maxc):
            out.append(cur)
            cur = []
        cur.append(w)
        if w["word"].rstrip().endswith((".", "!", "?")) and len(cur) >= 3:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def _duas_linhas(txts):
    """Quebra o bloco em 2 linhas equilibradas (indice onde comeca a 2a linha)."""
    if len(txts) < 4:
        return None
    return min(range(1, len(txts)), key=lambda i: max(len(" ".join(txts[:i])), len(" ".join(txts[i:]))))


def legenda_ass(L, W, H, palavras, tmp):
    est = L.get("estilo") or "simples"
    fs = int(W * L["tam"] / 100 * 1.4)
    alfa = "%02X" % int(255 * (1 - (L.get("op", 100) / 100)))
    branco, amarelo = f"&H{alfa}FFFFFF", f"&H{alfa}3BD4FF"
    caixa = L.get("caixa")
    estilo = (f"Style: L,Arial Black,{fs},{branco},{branco},&H00000000,"
              f"{'&H73000000' if caixa else '&H96000000'},0,0,0,0,100,100,1,0,{3 if caixa else 1},"
              f"{max(1, fs // 14) if caixa else max(2, fs // 16)},{max(1, fs // 32)},5,0,0,0,1")
    linhas = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 2", "",
              "[V4+ Styles]", "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
              "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
              "MarginL, MarginR, MarginV, Encoding", estilo, "", "[Events]",
              "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    x, y = int(W * L["x"] / 100), int(H * L["y"] / 100)
    blocos = _blocos(palavras, 9, 42)
    medida = ImageFont.truetype("ariblk.ttf", max(8, int(fs * 0.75)))  # 0,75 = do tamanho do .ass para o da fonte, com folga
    for n, b in enumerate(blocos):
        txts = [w["word"].strip() for w in b]
        if L.get("maius"):
            txts = [t.upper() for t in txts]
        elif L.get("minus"):
            txts = [t.lower() for t in txts]
        quebra = _duas_linhas(txts)
        seps = ["\\N" if quebra and i == quebra else (" " if i else "") for i in range(len(txts))]
        ini, fim = b[0]["start"], b[-1]["end"] + 0.25
        # a letra grossa e larga: bloco comprido demais encolhe para nao sair da tela
        corte = quebra or len(txts)
        larg = max(medida.getlength(" ".join(t)) for t in (txts[:corte], txts[corte:]) if t)
        enc = min(100, int(min(W * 0.9, 2 * min(x, W - x) * 0.92) / max(larg, 1) * 100))
        pos = f"{{\\pos({x},{y})\\fscx{enc}\\fscy{enc}}}"
        if n + 1 < len(blocos):  # uma legenda nao fica por cima da seguinte
            fim = min(fim, max(ini + 0.1, blocos[n + 1][0]["start"]))
        if est == "karaoke":  # so a palavra que esta sendo falada fica amarela; o resto da frase continua branco
            for k in range(len(b)):
                de = ini if k == 0 else b[k]["start"]
                ate = b[k + 1]["start"] if k + 1 < len(b) else fim
                if ate <= de:
                    continue
                txt = "".join(s + ("{\\c&H00FFFF&}" + t + "{\\c&HFFFFFF&}" if i == k else t)
                              for i, (s, t) in enumerate(zip(seps, txts)))
                linhas.append(f"Dialogue: 0,{_t_ass(de)},{_t_ass(ate)},L,,0,0,0,,{pos}"  + txt)
        else:
            txt = "".join(s + t for s, t in zip(seps, txts))
            linhas.append(f"Dialogue: 0,{_t_ass(ini)},{_t_ass(fim)},L,,0,0,0,,{pos}"  + txt)
    arq = os.path.join(tmp, "legenda.ass")
    with open(arq, "w", encoding="utf-8-sig") as f:
        f.write("\n".join(linhas) + "\n")
    return arq


def palavras_da_trilha(musicas, transcrever, pasta_cache, avisar, ajustar=None):
    """Transcreve cada audio (um por vez; guarda em cache) e poe as palavras no tempo do video."""
    out, t0 = [], 0.0
    for k, m in enumerate(musicas):
        if k:
            t0 -= min(float(m.get("trans") or 0), m["dur"] / 2, musicas[k - 1]["dur"] / 2)
        st = os.stat(m["arq"])
        cache = os.path.join(pasta_cache, "transcricao_" + os.path.splitext(os.path.basename(m["arq"]))[0] + ".json")
        d = base.ler_json(cache, {})
        if d.get("tam") != st.st_size or "palavras" not in d:
            avisar(k / max(1, len(musicas)) * 100, f"Legenda: ouvindo o áudio {k + 1} de {len(musicas)}…")
            mp3 = os.path.join(pasta_cache, "_ouvir.mp3")
            subprocess.run([base.FFMPEG, "-v", "error", "-y", "-i", m["arq"], "-ac", "1", "-ar", "16000", "-b:a", "48k", mp3],
                           check=True, creationflags=base.SEM_JANELA)
            with open(mp3, "rb") as f:
                r = transcrever(f.read(), "audio.mp3")
            os.remove(mp3)
            d = {"tam": st.st_size, "palavras": [{"word": w["word"], "start": float(w["start"]), "end": float(w["end"])}
                                                  for w in r.get("words") or []]}
            base.gravar_json(cache, d)
        corte = float(m.get("corte") or 0)
        for w in (ajustar(d["palavras"], m["arq"]) if ajustar else d["palavras"]):
            if corte <= w["start"] < corte + m["dur"]:
                out.append({"word": w["word"], "start": w["start"] - corte + t0, "end": min(w["end"], corte + m["dur"]) - corte + t0})
        t0 += m["dur"]
    return out


# ======================= INSCREVA-SE =======================
CICLO = 10.0  # animacao de 10 s: 5, 10 e 15 min sao multiplos exatos


def inscreva(I, W, tmp):
    """Animacao de 10 s com fundo transparente: 👍 clicado -> INSCREVA-SE vira INSCRITO -> 🔔 balanca -> some."""
    w = _par(W * I["tam"] / 100)
    hh = _par(w * 0.2)
    gap = w * 0.03
    texto = (I.get("texto") or "Inscreva-se").upper()
    feito = {"SUBSCRIBE": "SUBSCRIBED", "SUSCRÍBETE": "SUSCRITO", "S'ABONNER": "ABONNÉ", "ABONNIEREN": "ABONNIERT",
             "ISCRIVITI": "ISCRITTO"}.get(texto, "INSCRITO")
    fe, ft = _fonte(hh * 0.5, emoji=True), _fonte(hh * 0.42)
    # cada icone: desenhado uma vez em branco
    def icone(ch):
        im = Image.new("L", (hh * 2, hh * 2), 0)
        ImageDraw.Draw(im).text((hh, hh), ch, font=fe, fill=255, anchor="mm")
        return im.crop(im.getbbox() or (0, 0, 1, 1))
    ic_like, ic_sino, ic_mao = icone("👍"), icone("🔔"), icone("👆")
    pw = w - 2 * hh - 2 * gap
    pad = int(hh * 0.25)
    larg, alt = w + pad * 2, hh + pad * 3
    saida = os.path.join(tmp, "inscreva.mov")
    n = int(CICLO * 30)
    p = subprocess.Popen([base.FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{larg}x{alt}",
                          "-r", "30", "-i", "-", "-c:v", "qtrle", saida], stdin=subprocess.PIPE, creationflags=base.SEM_JANELA)
    try:
        for q in range(n):
            f = q / n
            # aparece (0-5%), some (78-86%)
            if f < 0.05:
                op, esc = f / 0.05, 0.6 + 0.46 * f / 0.05
            elif f < 0.08:
                op, esc = 1, 1.06 - 0.06 * (f - 0.05) / 0.03
            elif f < 0.78:
                op, esc = 1, 1
            elif f < 0.86:
                op, esc = 1 - (f - 0.78) / 0.08, 1 - 0.15 * (f - 0.78) / 0.08
            else:
                op, esc = 0, 1
            im = Image.new("RGBA", (larg, alt), (0, 0, 0, 0))
            if op > 0:
                c = Image.new("RGBA", (w, hh), (0, 0, 0, 0))
                d = ImageDraw.Draw(c)
                r = hh * 0.22
                like_s = 0.82 if 0.20 <= f < 0.23 else 1.15 if 0.23 <= f < 0.27 else 1
                for x0, ic, s in ((0, ic_like, like_s), (w - hh, ic_sino, 1)):
                    d.rounded_rectangle([x0, 0, x0 + hh - 1, hh - 1], radius=r, fill=(255, 26, 26, 255))
                    ii = ic.resize((max(1, int(ic.width * s * 0.95)), max(1, int(ic.height * s * 0.95))))
                    ang = 0
                    if ic is ic_sino and 0.59 <= f < 0.74:
                        ang = 22 * math.sin((f - 0.59) / 0.15 * math.pi * 4) * (1 - (f - 0.59) / 0.15)
                    ii = ii.rotate(ang, resample=Image.BICUBIC, expand=True)
                    c.paste((255, 255, 255, 255), (int(x0 + (hh - ii.width) / 2), int((hh - ii.height) / 2)), ii)
                inscrito = f >= 0.40
                d.rounded_rectangle([hh + gap, 0, hh + gap + pw, hh - 1], radius=r,
                                    fill=(185, 185, 196, 255) if inscrito else (255, 255, 255, 255))
                d.text((hh + gap + pw / 2, hh / 2), feito if inscrito else texto, font=ft,
                       fill=(60, 60, 70, 255) if inscrito else (230, 20, 20, 255), anchor="mm")
                if esc != 1:
                    c = c.resize((max(1, int(w * esc)), max(1, int(hh * esc))))
                c.putalpha(c.split()[3].point(lambda a: int(a * op)))
                im.alpha_composite(c, (int((larg - c.width) / 2), int(pad + (hh - c.height) / 2)))
                # maozinha: entra, clica no 👍, no texto e no 🔔, sai
                pts = [(0.08, 1.15, 1.4), (0.16, 0.11, 0.62), (0.23, 0.11, 0.62), (0.36, 0.5, 0.62), (0.43, 0.5, 0.62),
                       (0.56, 0.89, 0.62), (0.63, 0.89, 0.62), (0.72, 1.2, 1.4)]
                if 0.08 <= f < 0.72:
                    for (a, xa, ya), (b, xb, yb) in zip(pts, pts[1:]):
                        if a <= f < b:
                            k = (f - a) / (b - a)
                            mx, my = xa + (xb - xa) * k, ya + (yb - ya) * k
                            break
                    clique = any(abs(f - t) < 0.02 for t in (0.20, 0.40, 0.60))
                    m = ic_mao.resize((int(hh * (0.6 if clique else 0.75) * ic_mao.width / max(1, ic_mao.height)), int(hh * (0.6 if clique else 0.75))))
                    sombra = Image.new("RGBA", m.size, (0, 0, 0, 0))
                    sombra.putalpha(m.filter(ImageFilter.MaxFilter(5)))
                    px, py = int(pad + mx * w - m.width * 0.35), int(pad + my * hh)
                    if 0 <= px < larg and 0 <= py < alt:
                        im.alpha_composite(sombra, (px, py)) if px + m.width <= larg and py + m.height <= alt else None
                        if px + m.width <= larg and py + m.height <= alt:
                            im.paste((255, 255, 255, 255), (px, py), m)
            p.stdin.write(im.tobytes())
    finally:
        p.stdin.close()
        p.wait()
    return saida, larg, alt, pad


# ======================= EFEITOS =======================
FX_FILTRO = {"grao": lambda i: f"noise=alls={int(6 + 18 * i)}:allf=t",
             # cor quente/fria por tabela (lutyuv): muito mais rapido que colorbalance
             "quente": lambda i: f"lutyuv=u='clip(val-{int(14 * i)},0,255)':v='clip(val+{int(16 * i)},0,255)'",
             "fria": lambda i: f"lutyuv=u='clip(val+{int(16 * i)},0,255)':v='clip(val-{int(12 * i)},0,255)'",
             "pb": lambda i: f"hue=s={1 - i:.2f}"}


def _vinheta(W, H, i, tmp):
    """Bordas escuras: uma imagem pronta (preto com transparencia) posta por cima, rapida."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    r = np.hypot((xx - W / 2) / (W / 2), (yy - H / 2) / (H / 2)) / math.sqrt(2)
    a = np.clip((r - (0.55 - 0.25 * i)) / 0.45, 0, 1) ** 1.6 * (0.55 + 0.4 * i)
    fr = np.zeros((H, W, 4), dtype=np.uint8)
    fr[..., 3] = (a * 255).astype(np.uint8)
    arq = os.path.join(tmp, "fx_vinheta.png")
    Image.fromarray(fr, "RGBA").save(arq)
    return arq


def _particulas(tipo, W, H, i, tmp):
    """Efeitos que se movem (neve, chuva, particulas, petalas...): um trecho de 10 s que se repete, fundo transparente."""
    rng = np.random.default_rng(7)
    w, h = _par(W / 2), _par(H / 2)  # metade do tamanho (leve) e aumenta na montagem
    n_q, seg = 300, 10.0
    qtd = {"neve": 90, "neve_leve": 150, "chuva": 160, "particulas": 60, "petalas": 30, "folhas": 26, "estrelas": 70, "bokeh": 16}[tipo]
    ps = rng.random((qtd, 5))
    saida = os.path.join(tmp, f"fx_{tipo}.mov")
    p = subprocess.Popen([base.FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}", "-r", "30",
                          "-i", "-", "-c:v", "qtrle", saida], stdin=subprocess.PIPE, creationflags=base.SEM_JANELA)
    try:
        for q in range(n_q):
            t = q / n_q
            im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            for a, b, c, e, g in ps:
                if tipo in ("neve", "neve_leve", "chuva", "petalas", "folhas"):
                    vel = {"neve": 1, "neve_leve": 1, "chuva": 4, "petalas": 1, "folhas": 1}[tipo] * (1 + int(c * 2))
                    y = ((b + t * vel) % 1.0) * (h + 20) - 10
                    x = (a * w + (math.sin((t * vel + e) * 2 * math.pi) * w * 0.02 if tipo != "chuva" else 0)) % w
                    if tipo == "neve_leve":  # flocos pequenos e macios (14/12/2026): quase todos finos, poucos maiores
                        r = 0.5 + 1.5 * e ** 3
                        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, int((90 + 130 * g) * (0.6 + 0.6 * i))))
                    elif tipo == "neve":
                        r = 1 + c * 2.5
                        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, int(150 + 100 * i)))
                    elif tipo == "chuva":
                        d.line([(x, y), (x - 1, y + 8 + c * 6)], fill=(200, 220, 255, int(110 + 100 * i)), width=1)
                    else:
                        cor = (255, 170, 200) if tipo == "petalas" else ((210, 120, 40) if e > .5 else (170, 90, 30))
                        d.ellipse([x, y, x + 6 + c * 3, y + 4 + c * 2], fill=cor + (int(170 + 70 * i),))
                elif tipo == "particulas":
                    vel = 1 + int(c * 2)
                    y = h - ((b + t * vel) % 1.0) * h * 0.5 - h * 0.05
                    al = math.sin(((b + t * vel) % 1.0) * math.pi)
                    r = 1 + c * 1.8
                    d.ellipse([a * w - r, y - r, a * w + r, y + r], fill=(255, 230, 160, int(255 * al * (0.4 + 0.6 * i))))
                elif tipo == "estrelas":
                    al = 0.5 + 0.5 * math.sin((t * (1 + int(c * 3)) + e) * 2 * math.pi)
                    x, y = a * w, b * h * 0.55
                    d.ellipse([x - 1, y - 1, x + 1, y + 1], fill=(255, 255, 255, int(255 * al * i)))
                elif tipo == "bokeh":
                    al = 0.5 + 0.5 * math.sin((t * (1 + int(c * 2)) + e) * 2 * math.pi)
                    r = 6 + c * 14
                    x, y = a * w, b * h
                    d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 225, 170, int(120 * al * i)))
            if tipo == "bokeh":
                im = im.filter(ImageFilter.GaussianBlur(3))
            if tipo == "neve_leve":  # borra so a transparencia: borda macia, sem contorno escuro
                al = im.getchannel("A").filter(ImageFilter.GaussianBlur(0.7))
                im = Image.new("RGBA", (w, h), (255, 255, 255, 0))
                im.putalpha(al)
            p.stdin.write(im.tobytes())
    finally:
        p.stdin.close()
        p.wait()
    return saida, seg


def _luz(tipo, W, H, i, vel, tmp):
    """Luzes que se movem (nevoa, raio de luz, vazamento, aureola): imagem/trecho em ciclo, fundo transparente."""
    w, h = _par(W / 4), _par(H / 4)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    seg = {"aureola": max(2.0, (11 - vel) * 1.1 * 1.6), "raio": 5.0, "nevoa": 8.0, "vaza": 12.0}[tipo]
    n_q = int(seg * 15)
    saida = os.path.join(tmp, f"fx_{tipo}.mov")
    p = subprocess.Popen([base.FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}", "-r", "15",
                          "-i", "-", "-c:v", "qtrle", saida], stdin=subprocess.PIPE, creationflags=base.SEM_JANELA)
    try:
        for q in range(n_q):
            t = q / n_q
            if tipo == "nevoa":
                a = np.exp(-(((xx / w - .5) / .45) ** 2 + ((yy / h - .7) / .3) ** 2)) * (0.25 + 0.1 * math.sin(t * 2 * math.pi)) * i
                cor = (255, 255, 255)
            elif tipo == "raio":
                cx = -0.6 * w + t * 2.2 * w
                dist = np.abs((xx - cx) * math.cos(0.35) + (yy - h / 2) * math.sin(0.35))
                a = np.exp(-(dist / (w * 0.08)) ** 2) * 0.35 * i
                cor = (255, 240, 200)
            elif tipo == "vaza":
                a = (np.clip(1 - (xx / w + yy / h) / 0.8, 0, 1) * 0.45 + np.clip((xx / w + yy / h - 1.3) / 0.7, 0, 1) * 0.3) \
                    * (0.75 + 0.25 * math.sin(t * 2 * math.pi)) * i
                cor = (255, 140, 60)
            else:  # aureola
                a = np.exp(-(((xx / w - .5) / .5) ** 2 + ((yy / h - .35) / .45) ** 2)) * 0.55 * i * (0.35 + 0.65 * (0.5 + 0.5 * math.sin(t * 2 * math.pi)))
                cx = (1.5 - t * 2.5) * w
                a = a + np.exp(-(((xx - cx) * 0.94 + (yy - h / 2) * 0.34) / (w * 0.12)) ** 2) * 0.35 * i
                cor = (255, 215, 120)
            fr = np.zeros((h, w, 4), dtype=np.uint8)
            fr[..., 0], fr[..., 1], fr[..., 2] = cor
            fr[..., 3] = np.clip(a * 255, 0, 255).astype(np.uint8)
            p.stdin.write(fr.tobytes())
    finally:
        p.stdin.close()
        p.wait()
    return saida


# ======================= JUNTAR TUDO =======================
def _grafo_fx(F, W, H, tmp, atual, k, dentro=()):
    """Efeitos visuais: grafo do ffmpeg sobre o rotulo atual. Devolve (entradas, partes do grafo, rotulo final)."""
    inp, g = [], []

    def novo():
        nonlocal k
        k += 1
        return k - 1

    def lbl(nome):
        return f"{nome}{len(g)}"
    fi = (F.get("int") or 50) / 100
    # 1) efeitos (por cima das cenas, por baixo do resto)
    simples = [FX_FILTRO[x](fi) for x in F.get("lista") or [] if x in FX_FILTRO]
    if "desfoque" in (F.get("lista") or []):
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        r = np.hypot(xx - W / 2, (yy - H / 2) * W / H) / (W / 2)
        mascara = os.path.join(tmp, "fx_bordas.png")
        Image.fromarray(np.clip((r - 0.55) * 2.6 * 255, 0, 255).astype(np.uint8)).save(mascara)
        inp += ["-loop", "1", "-i", mascara]
        j = novo()
        a, b2 = lbl("df"), lbl("db")
        g.append(f"[{atual}]split[{a}][{b2}];[{b2}]boxblur={int(4 + 8 * fi)}:2[{b2}b];[{j}:v]format=gray[{b2}m];"
                 f"[{b2}b][{b2}m]alphamerge[{b2}a];[{a}][{b2}a]overlay=shortest=1[{a}o]")
        atual = f"{a}o"
    if simples:
        n2 = lbl("fx")
        g.append(f"[{atual}]" + ",".join(simples) + f"[{n2}]")
        atual = n2
    if "vinheta" in (F.get("lista") or []):
        inp += ["-loop", "1", "-i", _vinheta(W, H, fi, tmp)]
        j = novo()
        n2 = lbl("vn")
        g.append(f"[{j}:v]format=yuva420p[{n2}s];[{atual}][{n2}s]overlay=shortest=1[{n2}]")
        atual = n2
    # neve e chuva nao caem dentro de casa: cena com "interior" no nome do arquivo fica sem elas
    fora = ":enable='not(" + "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in dentro) + ")'" if dentro else ""
    for tipo in F.get("lista") or []:
        if tipo in ("neve", "neve_leve", "chuva", "particulas", "petalas", "folhas", "estrelas", "bokeh"):
            arq, _ = _particulas(tipo, W, H, fi, tmp)
        elif tipo in ("nevoa", "raio", "vaza", "aureola"):
            arq = _luz(tipo, W, H, fi, F.get("vel") or 5, tmp)
        else:
            continue
        inp += ["-stream_loop", "-1", "-i", arq]
        j = novo()
        n2 = lbl("fp")
        modo = ",format=rgba" if tipo != "aureola" else ",format=rgba"
        g.append(f"[{j}:v]scale={W}:{H}:flags=fast_bilinear,format=yuva420p[{n2}s];[{atual}][{n2}s]overlay=shortest=0:eof_action=repeat{fora if tipo in ('neve', 'neve_leve', 'chuva') else ''}[{n2}]")
        atual = n2
    return inp, g, atual


def _tempos_interior(p):
    """(inicio, fim) das cenas com "interior" no nome do arquivo, no tempo do fundo (a mesma conta do motor._faixa_video)."""
    out, off, ant = [], 0.0, None
    ab = p.get("abertura") or {}
    clips = ([{"arq": "", "dur": float(ab.get("dur") or 3)}] if ab.get("arq") else []) + list(p.get("video") or [])
    for c in clips:
        tr = min(float(c.get("trans") or 0), float(c["dur"]) / 2, float(ant["dur"]) / 2) if ant else 0
        tr = tr if tr >= 0.1 else 0
        ini = off - tr
        off = ini + float(c["dur"])
        if "interior" in os.path.basename(c.get("arq") or "").lower():
            out.append((ini + tr / 2, off - 0.5))
        ant = c
    return out


def efeitos(cfg, p=None):
    """Aplica os efeitos UMA vez no ciclo das cenas (o fundo), que depois se repete ate o fim: bem mais rapido."""
    F = cfg.get("fx") or {}
    if not F.get("lista"):
        return None

    def aplicar(fundo, W, H, tmp, avisar, parar):
        import motor
        inp, g, at = _grafo_fx(F, W, H, tmp, "0:v", 1, _tempos_interior(p) if p else ())
        saida = os.path.join(tmp, "fundo_fx.mp4")
        dur = motor.medir(fundo)["dur"]
        cmd = [base.FFMPEG, "-v", "error", "-y", "-nostdin", "-i", fundo] + inp + ["-filter_complex", ";".join(g) + f";[{at}]format=yuv420p[o]",
               "-map", "[o]", "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", saida]
        motor._vigiar(cmd, dur, avisar, "Efeitos visuais", parar)
        return saida
    return aplicar


def fixas(cfg, logo):
    """MODO RAPIDO: so o que nao muda com o tempo (marca d'agua e Inscreva-se), para o comeco e para o bloco que se
    repete. eh_bloco=True: o Inscreva-se aparece no inicio de cada bloco; False (comeco): so se for 'uma vez so'."""
    M, I = cfg.get("wm") or {}, cfg.get("insc") or {}
    periodico = bool(I.get("on") and I.get("cada"))

    def montar(n_in, rot, W, H, tmp, eh_bloco):
        inp, g, atual, k = [], [], rot, n_in
        if M.get("on") and logo:
            arq, lado = marca(M, W, logo, tmp)
            inp += ["-loop", "1", "-i", arq]
            g.append(f"[{atual}][{k}:v]overlay=x={int(W * M['x'] / 100 - lado / 2)}:y={int(H * M['y'] / 100 - lado / 2)}:shortest=1[wm]")
            atual, k = "wm", k + 1
        quando = None
        if I.get("on"):
            if eh_bloco and periodico:
                quando, ini = f"lt(t,{CICLO})", 0.0
            elif not eh_bloco and not periodico:
                ini = float(I.get("inicio") or 0)
                quando = f"between(t,{ini:.2f},{ini + CICLO:.2f})"
        if quando:
            arq = os.path.join(tmp, "inscreva.mov")
            if not os.path.exists(arq):
                inscreva(I, W, tmp)
            larg, alt, pad = _tam_insc(I, W)
            inp += ["-itsoffset", f"{ini:.2f}", "-i", arq]
            x, y = int(W * I["x"] / 100 - larg / 2), int(H * I["y"] / 100 - pad - (alt - 3 * pad) / 2)
            g.append(f"[{atual}][{k}:v]overlay=x={x}:y={y}:eof_action=pass:enable='{quando}'[in]")
            atual = "in"
        if not g:
            return [], None
        g.append(f"[{atual}]format=yuv420p[vo]")
        return inp, ";".join(g)
    return montar, periodico


def _tam_insc(I, W):
    w = _par(W * I["tam"] / 100)
    hh = _par(w * 0.2)
    pad = int(hh * 0.25)
    return w + pad * 2, hh + pad * 3, pad


def _t_srt(s):
    s = max(0, s)
    return f"{int(s // 3600):02d}:{int(s % 3600 // 60):02d}:{int(s % 60):02d},{int(s * 1000) % 1000:03d}"


def legenda_srt(palavras, saida, maius=False):
    """Legenda em arquivo (.srt) para enviar ao YouTube junto com o video: montagem rapida e ajuda na busca."""
    linhas = []
    blocos = list(_blocos(palavras, 9, 46))
    for n, b in enumerate(blocos, 1):
        txts = [w["word"].strip() for w in b]
        if maius:
            txts = [t.upper() for t in txts]
        q = _duas_linhas(txts)
        txt = " ".join(txts[:q]) + "\n" + " ".join(txts[q:]) if q else " ".join(txts)
        ini, fim = b[0]["start"], max(w["end"] for w in b) + 0.25
        if fim <= ini + 0.3:  # a transcricao as vezes devolve o fim antes do comeco: o YouTube recusa a linha
            prox = blocos[n][0]["start"] if n < len(blocos) else ini + 3
            fim = max(ini + 0.5, min(ini + 3, prox))
        linhas += [str(n), f"{_t_srt(ini)} --> {_t_srt(fim)}", txt, ""]
    with open(saida, "w", encoding="utf-8") as f:
        f.write("\n".join(linhas))
    return saida


def preparar(cfg, logo, transcrever, pasta_cache, musicas, ajustar=None):
    """Devolve a funcao que o motor.montar chama na montagem final (camadas=...): espectro, marca, legenda,
    Inscreva-se. Os efeitos vao antes, no ciclo das cenas (efeitos(cfg))."""
    def camadas(n_in, rot, som, total, W, H, tmp, avisar, parar):
        inp, g = [], []
        atual = rot
        k = n_in

        def novo():
            nonlocal k
            k += 1
            return k - 1

        def lbl(nome):
            return f"{nome}{len(g)}"
        # 2) espectro
        E = cfg.get("esp") or {}
        if E.get("on") and som:
            arq, bw, bh = espectro(E, W, H, som, tmp, avisar, parar)
            inp += ["-i", arq]
            j = novo()
            n2 = lbl("es")
            x, y = int(W * E["x"] / 100 - bw / 2), int(H * E["y"] / 100 - bh / 2)
            g.append(f"[{j}:v]format=gray,fps=30[{n2}m];color=c={_cor(E.get('cor'))}:s={bw}x{bh}:r=30[{n2}c];"
                     f"[{n2}c][{n2}m]alphamerge,format=yuva420p,colorchannelmixer=aa={(E.get('op') or 80) / 100:.2f}[{n2}e];"
                     f"[{atual}][{n2}e]overlay=x={x}:y={y}:shortest=0[{n2}]")
            atual = n2
        # 3) marca d'agua
        M = cfg.get("wm") or {}
        if M.get("on") and logo:
            arq, lado = marca(M, W, logo, tmp)
            inp += ["-loop", "1", "-i", arq]
            j = novo()
            n2 = lbl("wm")
            g.append(f"[{atual}][{j}:v]overlay=x={int(W * M['x'] / 100 - lado / 2)}:y={int(H * M['y'] / 100 - lado / 2)}:shortest=1[{n2}]")
            atual = n2
        # 4) legenda
        L = cfg.get("leg") or {}
        if L.get("on") and transcrever and musicas:
            pal = palavras_da_trilha(musicas, transcrever, pasta_cache, avisar, ajustar)
            if pal:
                ass = legenda_ass(L, W, H, pal, tmp)
                n2 = lbl("lg")
                g.append(f"[{atual}]ass='{_esc_filtro(ass)}':fontsdir='{_esc_filtro(r'C:/Windows/Fonts')}'[{n2}]")
                atual = n2
        # 5) Inscreva-se
        I = cfg.get("insc") or {}
        if I.get("on"):
            arq, larg, alt, pad = inscreva(I, W, tmp)
            ini = float(I.get("inicio") or 0)
            per = (I.get("cada") or 0) * 60
            inp += ["-stream_loop", "-1", "-itsoffset", f"{ini:.2f}", "-i", arq]
            j = novo()
            n2 = lbl("in")
            quando = f"gte(t,{ini:.2f})*lt(mod(t-{ini:.2f},{per:.0f}),{CICLO})" if per else f"between(t,{ini:.2f},{ini + CICLO:.2f})"
            x, y = int(W * I["x"] / 100 - larg / 2), int(H * I["y"] / 100 - pad - (alt - 3 * pad) / 2)
            g.append(f"[{atual}][{j}:v]overlay=x={x}:y={y}:shortest=0:eof_action=repeat:enable='{quando}'[{n2}]")
            atual = n2
        if not g:
            return [], None
        g.append(f"[{atual}]format=yuv420p[vo]")
        return inp, ";".join(g)
    return camadas
