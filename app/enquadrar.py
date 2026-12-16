r"""ENQUADRAMENTO AUTOMATICO: acha o detalhe mais importante da imagem e escolhe o recorte que o guarda.

Usado quando a imagem tem formato diferente do video (em pe num video deitado, ou o contrario) e precisa ser
aumentada ate preencher a tela. Em vez de so centralizar, o app mede onde esta o assunto:
  - o que mais chama a atencao (saliencia por residuo espectral + cor diferente do resto + detalhes/bordas);
  - pontos muito claros (ex.: o sol num por do sol);
  - tons de pele (pessoa / rosto) com peso maior;
e procura a janela que guarda mais desse "mapa de importancia", sem cortar o topo do assunto (cabeca).
So usa Pillow + numpy (nada de IA paga, nada de internet). Resultado em cache por arquivo.
"""
import os

import numpy as np
from PIL import Image, ImageFilter

import base

_CACHE = os.path.join(base.DADOS, "enquadrar.json")
_mem = None
N = 256  # lado maior da imagem reduzida usada na analise


def _blur(a, r):
    im = Image.fromarray(np.uint8(np.clip(a / (a.max() + 1e-9) * 255, 0, 255)))
    return np.asarray(im.filter(ImageFilter.GaussianBlur(r)), dtype=np.float32) / 255.0


def _norm(a):
    a = a - a.min()
    return a / (a.max() + 1e-9)


def mapa(arq):
    """Mapa de importancia 0..1 (imagem reduzida)."""
    im = Image.open(arq).convert("RGB")
    im.thumbnail((N, N))
    rgb = np.asarray(im, dtype=np.float32) / 255.0
    g = rgb.mean(axis=2)
    # 1) saliencia por residuo espectral (o que "salta aos olhos")
    f = np.fft.fft2(g)
    la = np.log(np.abs(f) + 1e-9)
    from_blur = _box(la, 3)
    sr = np.abs(np.fft.ifft2(np.exp((la - from_blur) + 1j * np.angle(f)))) ** 2
    sal = _norm(_blur(sr, 4))
    # 2) cor diferente do fundo da imagem
    media = _blur_rgb(rgb, 25)
    cor = _norm(np.sqrt(((rgb - media) ** 2).sum(axis=2)))
    # 3) detalhes (bordas)
    gy, gx = np.gradient(g)
    det = _norm(_blur(np.hypot(gx, gy), 3))
    # 4) pontos muito claros (sol, luz)
    luz = _norm(_blur(np.clip(g - np.percentile(g, 97), 0, None), 3))
    # 5) pele (pessoa / rosto): regra classica em YCbCr
    r, gg, b = rgb[..., 0] * 255, rgb[..., 1] * 255, rgb[..., 2] * 255
    cb = 128 - 0.168736 * r - 0.331264 * gg + 0.5 * b
    cr = 128 + 0.5 * r - 0.418688 * gg - 0.081312 * b
    pele = ((cr > 135) & (cr < 175) & (cb > 85) & (cb < 135) & (r > 60)).astype(np.float32)
    pele = _norm(_blur(pele, 3)) if pele.mean() < 0.35 else np.zeros_like(g)  # imagem toda "cor de pele" = nao conta
    m = 0.30 * sal + 0.25 * cor + 0.15 * det + 0.15 * luz + 0.35 * pele
    return _norm(_blur(m, 2))


def _box(a, k):
    p = np.pad(a, k, mode="edge")
    c = p.cumsum(0).cumsum(1)
    c = np.pad(c, ((1, 0), (1, 0)))
    n = 2 * k + 1
    s = c[n:, n:] - c[:-n, n:] - c[n:, :-n] + c[:-n, :-n]
    return (s / (n * n)).astype(np.float32)


def _blur_rgb(rgb, r):
    im = Image.fromarray(np.uint8(rgb * 255)).filter(ImageFilter.GaussianBlur(r))
    return np.asarray(im, dtype=np.float32) / 255.0


def melhor_janela(m, frac, eixo):
    """frac = tamanho da janela / imagem no eixo que sobra. Devolve o inicio (0..1-frac) da melhor janela."""
    perfil = m.sum(axis=0 if eixo == "x" else 1)
    n = len(perfil)
    w = max(1, int(round(frac * n)))
    if w >= n:
        return 0.0
    c = np.concatenate([[0], np.cumsum(perfil)])
    soma = c[w:] - c[:-w]
    # nao cortar o assunto: penaliza importancia forte logo fora da borda da janela
    fora = np.array([(perfil[max(0, i - 3):i].sum() + perfil[i + w:i + w + 3].sum()) for i in range(n - w + 1)])
    nota = soma - 0.6 * fora
    if eixo == "y":  # na vertical, guardar o topo do assunto (cabeca, ceu com sol): leve preferencia para cima
        topo = np.array([perfil[max(0, i - 6):i].sum() for i in range(n - w + 1)])
        nota = nota - 0.8 * topo
    # empate: fica o mais perto do centro
    centro = (n - w) / 2
    nota = nota - 1e-6 * np.abs(np.arange(n - w + 1) - centro)
    return float(np.argmax(nota)) / n


_MODELO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modelos", "face_detection_yunet_2023mar.onnx")


def rostos(arq):
    """Rostos achados (detector oficial do OpenCV, YuNet), em fracao da imagem: [(x, y, w, h, nota)]."""
    try:
        import cv2
        if not os.path.exists(_MODELO):
            return []
        im = np.asarray(Image.open(arq).convert("RGB"))[:, :, ::-1]
        h, w = im.shape[:2]
        k = 640 / max(h, w)
        if k < 1:
            im = cv2.resize(im, (int(w * k), int(h * k)))
        hh, ww = im.shape[:2]
        det = cv2.FaceDetectorYN.create(_MODELO, "", (ww, hh), 0.85)
        _, f = det.detect(np.ascontiguousarray(im))
        return [(float(r[0]) / ww, float(r[1]) / hh, float(r[2]) / ww, float(r[3]) / hh, float(r[14]))
                for r in (f if f is not None else [])]
    except Exception:
        return []


def _janela_rostos(fs, frac, eixo):
    """Janela que guarda os rostos inteiros (com espaco acima da cabeca). None se nao couber."""
    if eixo == "y":
        ini = min(y - 0.6 * h for x, y, w, h, n in fs)
        fim = max(y + 1.4 * h for x, y, w, h, n in fs)
        cab = min(y for x, y, w, h, n in fs)
    else:
        ini = min(x - 0.3 * w for x, y, w, h, n in fs)
        fim = max(x + 1.3 * w for x, y, w, h, n in fs)
    ini, fim = max(0.0, ini), min(1.0, fim)
    if fim - ini > frac:
        if len(fs) > 1:  # varios rostos nao cabem: fica o maior
            return _janela_rostos([max(fs, key=lambda r: r[4] * r[2] * r[3])], frac, eixo)
        x, y, w, h, n = fs[0]
        c = (y + h * 0.4) if eixo == "y" else (x + w / 2)
        return min(max(0.0, c - frac / 2), 1 - frac)
    if eixo == "y":  # cabeca no terco de cima do quadro, sem cortar o rosto
        t = cab - frac * 0.18
        t = min(t, ini)
        t = max(t, fim - frac)
    else:
        t = (ini + fim) / 2 - frac / 2
        t = min(max(t, fim - frac), ini)
    return min(max(0.0, t), 1 - frac)


def auto(arq, formato):
    """Para o formato do video ('16:9' ou '9:16') devolve {esc, px, py}: preenche a tela, sem deformar,
    com o detalhe mais importante dentro do quadro."""
    global _mem
    if _mem is None:
        _mem = base.ler_json(_CACHE, {})
    st = os.stat(arq)
    k = f"{arq}|{st.st_size}|{int(st.st_mtime)}|{formato}|v3"
    if k in _mem:
        return _mem[k]
    with Image.open(arq) as im:
        iw, ih = im.size
    W, H = (9, 16) if formato == "9:16" else (16, 9)
    fit, cob = min(W / iw, H / ih), max(W / iw, H / ih)
    esc = round(cob / fit * 100, 1)
    px = py = 0.0
    if abs(iw / ih - W / H) > 0.01:
        fs = rostos(arq)
        if iw / ih > W / H:  # sobra na largura: escolher o trecho na horizontal
            wf = (W / cob) / iw
            l = _janela_rostos(fs, wf, "x") if fs else melhor_janela(mapa(arq), wf, "x")
            px = round(((1 - wf) / 2 - l) / wf * 100, 1)
        else:  # sobra na altura
            hf = (H / cob) / ih
            t = _janela_rostos(fs, hf, "y") if fs else melhor_janela(mapa(arq), hf, "y")
            py = round(((1 - hf) / 2 - t) / hf * 100, 1)
    r = {"esc": esc, "px": px, "py": py}
    _mem[k] = r
    base.gravar_json(_CACHE, _mem)
    return r


# ---------------- faixas pretas dentro da propria cena (conferido NA montagem, 11/12/2026) ----------------
def _caixa_util(g):
    """g = luminancia (numpy). Devolve (x0, y0, x1, y1) sem as bordas pretas, ou None se nao ha faixa a tirar."""
    h, w = g.shape
    lin, col = g.mean(axis=1), g.mean(axis=0)
    limite = 12

    def borda(v):
        a = 0
        while a < len(v) * 2 // 5 and v[a] < limite:
            a += 1
        b = len(v)
        while b > len(v) * 3 // 5 and v[b - 1] < limite:
            b -= 1
        return a, b

    y0, y1 = borda(lin)
    x0, x1 = borda(col)
    if (y0 < h * 0.03 and h - y1 < h * 0.03 and x0 < w * 0.03 and w - x1 < w * 0.03) or g.mean() < 20:
        return None
    return x0 - x0 % 2, y0 - y0 % 2, (x1 - x0 + (x0 % 2)) // 2 * 2, (y1 - y0 + (y0 % 2)) // 2 * 2


def sem_faixas(arq, pasta_saida):
    """Cena com faixa preta gravada na propria imagem/video (nao preencheria a tela): devolve uma COPIA recortada em
    pasta_saida (o original em 03_Cenas nunca muda). Sem faixa, ou qualquer falha: devolve o proprio arquivo."""
    import subprocess
    try:
        destino = os.path.join(pasta_saida, os.path.basename(arq))
        if os.path.isfile(destino) and os.path.getmtime(destino) >= os.path.getmtime(arq):
            return destino
        if arq.lower().endswith((".mp4", ".mov", ".webm", ".mkv")):
            r = subprocess.run([base.FFMPEG, "-v", "info", "-ss", "1", "-t", "3", "-i", arq, "-vf", "cropdetect=24:2:0", "-f", "null", "-"],
                               capture_output=True, encoding="utf-8", errors="replace", creationflags=base.SEM_JANELA)
            import re
            m = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", r.stderr)
            if not m:
                return arq
            w, h, x, y = map(int, m[-1])
            r0 = subprocess.run([base.FFMPEG, "-hide_banner", "-i", arq], capture_output=True, encoding="utf-8", errors="replace", creationflags=base.SEM_JANELA)
            mm = re.search(r"(\d{2,5})x(\d{2,5})", r0.stderr.split("Video:")[-1])
            if not mm:
                return arq
            W, H = int(mm.group(1)), int(mm.group(2))
            if w >= W * 0.97 and h >= H * 0.97 or w < W * 0.4 or h < H * 0.4:
                return arq
            os.makedirs(pasta_saida, exist_ok=True)
            subprocess.run([base.FFMPEG, "-v", "error", "-y", "-i", arq, "-vf", f"crop={w}:{h}:{x}:{y}", "-c:v", "libx264", "-preset",
                            "veryfast", "-crf", "18", "-an", destino], check=True, creationflags=base.SEM_JANELA)
            return destino
        with Image.open(arq) as im:
            g = np.asarray(im.convert("L"), dtype=np.float32)
            cx = _caixa_util(g)
            if not cx:
                return arq
            x0, y0, w, h = cx
            os.makedirs(pasta_saida, exist_ok=True)
            im.convert("RGB").crop((x0, y0, x0 + w, y0 + h)).save(destino, quality=95)
        return destino
    except Exception:
        return arq


def _quadros_cinza(arq, k=3):
    """k quadros (15%, 50%, 85%) em cinza reduzido (numpy); foto = ela mesma."""
    import subprocess
    if not arq.lower().endswith((".mp4", ".mov", ".webm", ".mkv")):
        with Image.open(arq) as im:
            im = im.convert("L")
            im.thumbnail((320, 320))
            return [np.asarray(im, dtype=np.float32)]
    import motor
    dur = float(motor.medir(arq).get("dur") or 0) or 6.0
    saidas = []
    for f in (0.15, 0.5, 0.85)[:k]:
        r = subprocess.run([base.FFMPEG, "-v", "error", "-ss", f"{dur * f:.2f}", "-i", arq, "-frames:v", "1", "-vf", "scale=320:-2",
                            "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, creationflags=base.SEM_JANELA)
        if r.stdout:
            saidas.append(np.frombuffer(r.stdout, dtype=np.uint8).astype(np.float32))
    return saidas


def vazia(arq):
    """Cena quase toda preta (so um detalhe pequeno, como uma lua num mundo escuro) ou lisa, sem assunto: nao serve de
    fundo. Mesmo criterio da conferencia final (media < 14 ou desvio < 6), mas feito NA HORA da cena (12/12/2026).
    Devolve o motivo ou ''."""
    try:
        qs = _quadros_cinza(arq)
        if not qs:
            return ""
        media = float(np.mean([q.mean() for q in qs]))
        desvio = float(np.mean([q.std() for q in qs]))
        if media < 14:
            return "cena quase toda preta (só um detalhe pequeno aparece)"
        if desvio < 6:
            return "cena de fundo liso, sem assunto"
    except Exception:
        return ""
    return ""


def _servivel_base(arq, formato="16:9"):
    """Conferencia de ENQUADRAMENTO de UMA cena (foto ou video), feita ao baixar e antes de montar, nunca depois do
    video pronto. (True, "") serve (com ou sem faixa recortavel); (False, motivo) = trocar por outra."""
    import tempfile
    import shutil
    motivo_v = vazia(arq)
    if motivo_v:
        return False, motivo_v
    tmp = tempfile.mkdtemp(prefix="faixas_")
    try:
        novo = sem_faixas(arq, tmp)
        if novo == arq:
            if formato == "9:16":
                try:
                    if arq.lower().endswith((".mp4", ".mov", ".webm", ".mkv")):
                        import subprocess, re
                        r = subprocess.run([base.FFMPEG, "-hide_banner", "-i", arq], capture_output=True, encoding="utf-8", errors="replace", creationflags=base.SEM_JANELA)
                        mm = re.search(r"(\d{2,5})x(\d{2,5})", r.stderr.split("Video:")[-1])
                        hh = int(mm.group(2)) if mm else 9999
                    else:
                        with Image.open(arq) as im:
                            hh = im.size[1]
                    if hh < 720:
                        return False, "a cena é pequena demais para o Short (9:16)"
                except Exception:
                    pass
            return True, ""
        if novo.lower().endswith((".mp4", ".mov", ".webm", ".mkv")):
            import subprocess, re
            r = subprocess.run([base.FFMPEG, "-hide_banner", "-i", novo], capture_output=True, encoding="utf-8", errors="replace", creationflags=base.SEM_JANELA)
            m = re.search(r"(\d{2,5})x(\d{2,5})", r.stderr.split("Video:")[-1])
            w, h = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
        else:
            with Image.open(novo) as im:
                w, h = im.size
        if formato == "9:16" and h < 720:  # janela em pe tirada da cena: abaixo disso estoura a resolucao do Short
            return False, "a cena, sem as faixas pretas, fica pequena demais para o Short (9:16)"
        if w < 1280 and h < 720 or w * h < 0.55 * 1920 * 1080 * 0.6:
            return False, "faixas pretas ocupam boa parte da cena; sobra pouca imagem para preencher a tela"
        return True, ""
    except Exception:
        return True, ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def servivel(arq, formato="16:9"):
    """Portao local da cena: enquadramento + SIMULACAO no video com legenda falsa (simulacao.verdito_local), com os mesmos
    criterios da conferencia final. Passou aqui, a conferencia final nao reprova a imagem (12/12/2026)."""
    ok, motivo = _servivel_base(arq, formato)
    if not ok:
        return ok, motivo
    try:
        import simulacao
        q = simulacao.simular(arq, formato)
        try:
            m = simulacao.verdito_local(q)
        finally:
            os.remove(q)
        if m:
            return False, m
    except Exception:
        pass
    return True, ""
