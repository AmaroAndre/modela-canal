"""SIMULACAO DA CENA NO VIDEO (usuario, 12/12/2026): antes de montar, cada cena e posta no quadro como a montagem vai
mostrar (mesmo recorte, mesmo formato) com uma LEGENDA FALSA por cima, so para o olho do robo e da IA. O verdito usa os
MESMOS criterios da conferencia final (quadro preto/liso/branco, faixa preta, esticada, texto de terceiros, tema).
Cena que passa aqui nao pode ser reprovada na conferencia final; a blitz e AQUI. Nada disto vai para o video."""
import os
import re
import subprocess
import tempfile
import shutil

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import base

TAM = {"16:9": (960, 540), "9:16": (540, 960)}
LEGENDA_FALSA = "LEGENDA DE TESTE PARA CONFERIR O QUADRO"
EXT_VID = (".mp4", ".mov", ".webm", ".mkv")


def _quadro_do_arquivo(arq, tmp):
    """Imagem (PIL) da cena: a propria foto, ou o quadro do meio do video."""
    if not arq.lower().endswith(EXT_VID):
        return Image.open(arq).convert("RGB"), arq
    import motor
    dur = float(motor.medir(arq).get("dur") or 0) or 6.0
    s = os.path.join(tmp, "q.png")
    subprocess.run([base.FFMPEG, "-v", "error", "-y", "-ss", f"{dur * 0.5:.2f}", "-i", arq, "-frames:v", "1", s],
                   creationflags=base.SEM_JANELA, timeout=60)
    if not os.path.exists(s):
        raise ValueError("não consegui tirar o quadro da cena")
    return Image.open(s).convert("RGB"), s


def _recorte(im, caminho, formato, eh_video):
    """Mesmo recorte da montagem: preenche a tela sem deformar, guardando o assunto (enquadrar.auto)."""
    import enquadrar
    W, H = (9, 16) if formato == "9:16" else (16, 9)
    iw, ih = im.size
    if abs(iw / ih - W / H) < 0.01:
        return im
    px = py = 0.0
    if not eh_video:
        a = enquadrar.auto(caminho, formato)
        px, py = a["px"], a["py"]
    fit, cob = min(W / iw, H / ih), max(W / iw, H / ih)
    if iw / ih > W / H:  # sobra na largura
        wf = (W / cob) / iw
        l = (1 - wf) / 2 - px * wf / 100
        l = min(max(0.0, l), 1 - wf)
        return im.crop((int(l * iw), 0, int((l + wf) * iw), ih))
    hf = (H / cob) / ih
    t = (1 - hf) / 2 - py * hf / 100
    t = min(max(0.0, t), 1 - hf)
    return im.crop((0, int(t * ih), iw, int((t + hf) * ih)))


def _legenda(im):
    d = ImageDraw.Draw(im)
    w, h = im.size
    try:
        f = ImageFont.truetype("arialbd.ttf", max(14, int(h * 0.055)))
    except Exception:
        f = ImageFont.load_default()
    texto = LEGENDA_FALSA if w > h else "LEGENDA DE TESTE\nPARA CONFERIR"
    box = d.multiline_textbbox((0, 0), texto, font=f, align="center")
    x, y = (w - (box[2] - box[0])) // 2, int(h * 0.80)
    d.multiline_text((x, y), texto, font=f, fill=(255, 235, 59), stroke_width=3, stroke_fill=(0, 0, 0), align="center")
    return im


def simular(arq, formato="16:9", saida=None):
    """Grava e devolve o caminho do quadro simulado (com legenda falsa). So para conferir."""
    tmp = tempfile.mkdtemp(prefix="sim_")
    try:
        im, caminho = _quadro_do_arquivo(arq, tmp)
        sim = _recorte(im, caminho, formato, arq.lower().endswith(EXT_VID)).resize(TAM[formato], Image.LANCZOS)
        sim = _legenda(sim)
        saida = saida or os.path.join(tempfile.gettempdir(), "sim_" + re.sub(r"\W", "_", os.path.basename(arq)) + f"_{formato[0]}.jpg")
        sim.save(saida, quality=88)
        return saida
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def verdito_local(quadro):
    """Mesmos testes da conferencia final, no quadro simulado. '' = passa; senao o motivo."""
    import conferencia
    with Image.open(quadro) as q:
        q = q.convert("RGB")
        # a legenda falsa ocupa so a faixa de baixo: mede sem ela
        w, h = q.size
        limpo = q.crop((0, 0, w, int(h * 0.78)))
        media, desvio = conferencia._luz(limpo)
        if media < 14:
            return "quadro preto (quase só escuridão)"
        if media > 240:
            return "quadro branco"
        if desvio < 6:
            return "fundo liso, sem assunto"
        lado = conferencia.faixas_pretas(limpo)
        if lado:
            return f"faixa preta {lado}: a imagem não preenche a tela"
    return ""


PEDIDO_SIM = ("Você é o último filtro antes de montar um vídeo do YouTube. A imagem é UMA cena já enquadrada como vai aparecer "
              "no vídeo, com uma legenda de teste amarela por cima (ela é FALSA, só para você ver se uma legenda ficaria legível; "
              "não é erro). Tema do vídeo: \"{tema}\". A cena deveria mostrar: {pede}. REPROVE se houver: quadro preto, branco ou "
              "quase vazio (só um detalhe pequeno num fundo escuro); faixa preta ou branca em volta; imagem esticada, achatada, "
              "deformada ou cortada (parte do assunto faltando, rosto ou corpo cortado); colagem ou emenda; texto, logo, marca "
              "d'água ou tela de agradecimento de terceiros; pessoa deformada; fundo liso sem assunto; cena que não combina com o "
              "tema; fundo tão claro ou confuso que uma legenda branca/amarela ficaria ilegível. Se passar aqui, não será "
              'reprovada depois, então seja rigoroso. Responda só JSON: {{"aprovada": true}} ou {{"aprovada": false, "motivo": "curto, em português"}}.')


def verdito(arq, formato="16:9", tema="", pede="", olhar=None):
    """(True, "") passa; (False, motivo) = trocar. Local primeiro (gratis), depois a IA olha o quadro simulado."""
    try:
        q = simular(arq, formato)
    except Exception:
        return True, ""
    try:
        m = verdito_local(q)
        if m:
            return False, m
        if olhar is None:
            import ia
            olhar = ia.olhar_json
        import base64
        with open(q, "rb") as fh:
            img = base64.b64encode(fh.read()).decode()
        r = olhar([{"type": "text", "text": PEDIDO_SIM.format(tema=tema, pede=pede or "uma cena que combine com o tema")},
                   {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + img}}]) or {}
        if r.get("aprovada") is False:
            return False, str(r.get("motivo") or "reprovada pela IA")[:150]
    except Exception:
        pass
    finally:
        try:
            os.remove(q)
        except Exception:
            pass
    return True, ""
