r"""MOTOR DE MONTAGEM do Automatc Editor (plano, secao 4). A previa (tela) e o video final saem da MESMA receita
(o projeto). Aqui: medir midias, montar o video com o ffmpeg, vigia e conferencias.

PROJETO (receita unica, JSON):
{
 "id", "nome", "canal", "formato": "16:9"|"9:16", "qualidade": "1080p"|"720p",
 "abertura": {"arq": capa, "dur": 3} ou null,              # capa no comeco (1 capa = 1 video no lote)
 "repetir_fundo": true|false,                               # o fundo se repete ate o fim da musica (ciclo)
 "video":  [{"id","arq","tipo":"imagem"|"video","dur","corte":0,"mov":"aproximar"|"afastar"|"parado","trans":1.5}],
 "musica": [{"id","arq","dur","corte":0,"vol":100,"trans":4}],     # em sequencia, "trans" = fusao com a anterior
 "texto":  [{"id","texto","ini","dur","x":50,"y":85,"tam":5,"cor":"#ffffff"}],
 "fim_fade": 4
}
Faixas de video e musica sao em SEQUENCIA (como a faixa principal de um editor): a ordem da lista e a ordem no
tempo; "trans" e quanto o item entra por cima do anterior (fusao). Textos ficam livres no tempo (ini).
"""
import tempfile
import json
import os
import random
import re
import subprocess
import threading
import time

import base
import controle

RES = {("16:9", "1080p"): (1920, 1080), ("16:9", "720p"): (1280, 720),
       ("9:16", "1080p"): (1080, 1920), ("9:16", "720p"): (720, 1280)}
FPS = 30
MAX_MB_MIN = 25  # V69: passou muito de ~25 MB por minuto -> comprimir mais


# ---------------- medir ----------------
_MEDIDAS = {}   # 09/12/2026: a Producao media as 24 cenas de novo a cada abertura (6 s); agora lembra enquanto o arquivo nao mudar


def medir(arq):
    """Duracao (s), largura/altura e se tem som. Imagem: duracao 0."""
    try:
        e = os.stat(arq)
        chave = (arq, e.st_mtime_ns, e.st_size)
    except OSError:
        chave = None
    if chave and chave in _MEDIDAS:
        return dict(_MEDIDAS[chave])
    r = _medir(arq)
    if chave:
        _MEDIDAS[chave] = r
    return dict(r)


def _medir(arq):
    r = subprocess.run([base.FFPROBE, "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
                        "-of", "json", arq], capture_output=True, encoding="utf-8", errors="replace", creationflags=base.SEM_JANELA)
    d = json.loads(r.stdout or "{}")
    st = d.get("streams") or []
    v = next((s for s in st if s.get("codec_type") == "video"), {})
    dur = float((d.get("format") or {}).get("duration") or 0)
    t = base.tipo(arq)
    return {"dur": 0 if t == "imagem" else round(dur, 2), "w": v.get("width"), "h": v.get("height"),
            "som": any(s.get("codec_type") == "audio" for s in st), "tipo": t}


def silencio_pontas(arq, limiar="-45dB"):
    """Quanto silencio ha no comeco e no fim da musica (para emendar sem buraco; tecnica do mix.py do SL03)."""
    r = subprocess.run([base.FFMPEG, "-hide_banner", "-i", arq, "-af", f"silencedetect=n={limiar}:d=0.3", "-f", "null", "-"],
                       capture_output=True, encoding="utf-8", errors="replace", creationflags=base.SEM_JANELA)
    ini = fim = 0.0
    total = medir(arq)["dur"]
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    if starts and starts[0] <= 0.05 and ends:
        ini = ends[0]
    if starts and len(starts) > len(ends):  # silencio que vai ate o fim
        fim = max(0.0, total - starts[-1])
    return round(ini, 2), round(fim, 2)


_PONTAS = {}


def faixa_dj(arq):
    """Musica pronta para a emenda de DJ: sem o silencio do comeco e do fim; a proxima entra cheia enquanto a anterior some."""
    chave = (arq, os.path.getmtime(arq))
    if chave not in _PONTAS:
        _PONTAS[chave] = silencio_pontas(arq)
    ini, fim = _PONTAS[chave]
    return {"arq": arq, "corte": ini, "dur": round(max(1.0, medir(arq)["dur"] - ini - fim), 2), "vol": 100}


# ---------------- tempo ----------------
def duracao_musica(p):
    m = p.get("musica") or []
    if not m:
        return 0.0
    return sum(x["dur"] for x in m) - sum(min(x.get("trans", 0), x["dur"] / 2) for x in m[1:])


def duracao_video_faixa(p):
    v = p.get("video") or []
    if not v:
        return 0.0
    return sum(x["dur"] for x in v) - sum(min(x.get("trans", 0), x["dur"] / 2) for x in v[1:])


def duracao_total(p):
    ab = (p.get("abertura") or {}).get("dur") or 0 if (p.get("abertura") or {}).get("arq") else 0
    mus = duracao_musica(p)
    vid = duracao_video_faixa(p)
    txt = max([t["ini"] + t["dur"] for t in p.get("texto") or []] or [0])
    if mus:
        return round(max(mus, txt), 2)  # a musica manda no tempo (o fundo se repete ou para no ultimo quadro)
    return round(max(ab + vid, txt), 2)


# ---------------- montar ----------------
def _quadro(k, c, W, H):
    """Enquadramento igual ao CapCut: a imagem NUNCA deforma. 'esc' = tamanho em % (100 = ajustada inteira na tela;
    maior corta as sobras); 'px'/'py' = deslocamento em % da tela; 'fundo' das sobras = desfoque | preto | cor.
    Projeto antigo com enq='preencher' e sem 'esc' continua preenchendo a tela."""
    if "esc" not in c and c.get("enq") != "inteira":
        return f"[{k}:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    e = max(0.05, float(c.get("esc", 100)) / 100)
    ox, oy = float(c.get("px", 0)) * W / 100, float(c.get("py", 0)) * H / 100
    f = f"min({W}/iw,{H}/ih)*{e:.4f}"
    fg = f"scale=w='trunc(iw*{f}/2)*2':h='trunc(ih*{f}/2)*2'"
    fundo = c.get("fundo") or "preto"
    if fundo == "desfoque":
        bg = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=20:2,eq=brightness=-0.08"
    else:
        cor = "black" if fundo == "preto" else (c.get("fundo_cor") or "#000000").replace("#", "0x")
        bg = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},drawbox=c={cor}:t=fill"
    return (f"[{k}:v]split=2[f{k}][g{k}];[f{k}]{bg}[fb{k}];[g{k}]{fg}[fg{k}];"
            f"[fb{k}][fg{k}]overlay=x='(W-w)/2+{ox:.1f}':y='(H-h)/2+{oy:.1f}'")


def _filtro_clipe(k, c, W, H, primeiro):
    """Um item da faixa de video: enquadrado (preencher ou inteira), zoom lento alternado ou parado."""
    dur = max(0.5, float(c["dur"]))
    fr = int(round(dur * FPS))
    mov = c.get("mov") or "aproximar"
    if c.get("tipo") == "video":
        return (f"{_quadro(k, c, W, H)},fps={FPS},setsar=1,"
                f"trim=duration={dur},setpts=PTS-STARTPTS,format=yuv420p[v{k}]")
    if mov == "parado":
        return (f"{_quadro(k, c, W, H)},setsar=1,fps={FPS},"
                f"trim=duration={dur},setpts=PTS-STARTPTS,format=yuv420p[v{k}]")
    z = f"1+0.15*on/{fr}" if mov == "aproximar" else f"1.15-0.15*on/{fr}"
    return (f"{_quadro(k, c, W * 2, H * 2)},"
            f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={fr}:s={W}x{H}:fps={FPS},setsar=1,"
            f"trim=duration={dur},setpts=PTS-STARTPTS,format=yuv420p[v{k}]")


def _entradas(clips):
    inp = []
    for c in clips:
        if c.get("tipo") == "video":
            inp += ["-ss", str(c.get("corte") or 0), "-t", str(c["dur"] + 0.5), "-i", c["arq"]]
        else:
            inp += ["-loop", "1", "-framerate", str(FPS), "-t", str(c["dur"] + 0.5), "-i", c["arq"]]
    return inp


def _encurtar(cmd):
    """O Windows nao aceita comando com mais de 32 mil letras (WinError 206, 48 cenas + 24 audios): o filtro vai num
    arquivo e o ffmpeg le de la (-/filter_complex). Devolve (comando, arquivo temporario ou None)."""
    if "-filter_complex" not in cmd or len(subprocess.list2cmdline(cmd)) < 30000:
        return cmd, None
    i = cmd.index("-filter_complex")
    fd, arq = tempfile.mkstemp(suffix=".txt", prefix="filtro_")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(cmd[i + 1])
    return cmd[:i] + ["-/filter_complex", arq] + cmd[i + 2:], arq


def _vigiar(cmd, total_s, avisar, rotulo, parar=None, sem_avanco=180):
    """Roda o ffmpeg mostrando o andamento. Sem avancar por 3 min (V68) -> para e devolve erro (quem chamou refaz)."""
    cmd, filtro = _encurtar(cmd)
    p = subprocess.Popen(cmd + ["-progress", "pipe:1", "-nostats"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         encoding="utf-8", errors="replace", creationflags=base.SEM_JANELA)
    controle.prender(p)
    c = controle.atual()
    err = []
    threading.Thread(target=lambda: err.extend(p.stderr.readlines()), daemon=True).start()
    ultimo, quando = -1.0, time.time()
    estado = {"t": 0.0}

    def ler():
        for ln in p.stdout:
            if ln.startswith("out_time_us="):
                try:
                    estado["t"] = int(ln.split("=")[1]) / 1e6
                except ValueError:
                    pass
    threading.Thread(target=ler, daemon=True).start()
    def matar():
        p.kill()
        p.wait()
        if filtro:
            os.remove(filtro)

    while p.poll() is None:
        if c and c.pausado and not c.cancelar:  # congela no ponto em que esta; o vigia nao conta o tempo parado
            controle.suspender(p, True)
            while c.pausado and not c.cancelar:
                time.sleep(0.5)
            controle.suspender(p, False)
            quando = time.time()
        if c and c.cancelar:
            matar()
            raise controle.Cancelado()
        time.sleep(1)
        t = estado["t"]
        if t > ultimo + 0.01:
            ultimo, quando = t, time.time()
        avisar(min(99, t / total_s * 100) if total_s else 0, f"Montando o vídeo · {rotulo}: {_mmss(t)} de {_mmss(total_s)}")
        if parar and parar():
            p.kill()
            raise InterruptedError("Parado pelo usuário.")
        if time.time() - quando > sem_avanco:
            p.kill()
            raise RuntimeError(f"{rotulo}: a montagem parou de avançar por {sem_avanco // 60} min (vigia).")
    if filtro:
        os.remove(filtro)  # temporario criado por _encurtar
    if p.returncode != 0:
        raise RuntimeError(f"{rotulo}: o ffmpeg falhou: " + "".join(e for e in err if "rror" in e or "nvalid" in e or "match" in e)[-900:])


def _mmss(s):
    s = int(max(0, s))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _faixa_video(p, W, H, saida, avisar, parar):
    """Abertura (capa) + itens da faixa de video com fusao, num arquivo so (sem som e sem nada por cima)."""
    clips = []
    ab = p.get("abertura") or {}
    if ab.get("arq"):
        clips.append({"arq": ab["arq"], "tipo": "imagem", "dur": float(ab.get("dur") or 3), "mov": "parado", "trans": 0})
    clips += [dict(c) for c in p.get("video") or []]
    if not clips:  # sem fundo: tela preta do tamanho do video
        clips = [{"arq": None, "tipo": "cor", "dur": 1}]
        subprocess.run([base.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r={FPS}:d=2",
                        "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", saida], check=True,
                       creationflags=base.SEM_JANELA)
        return 2.0
    f, off, lab = [], 0.0, None
    for k, c in enumerate(clips):
        f.append(_filtro_clipe(k, c, W, H, k == 0))
    for k, c in enumerate(clips):
        if k == 0:
            lab, off = "v0", float(c["dur"])
            continue
        tr = min(float(c.get("trans") or 0), float(c["dur"]) / 2, float(clips[k - 1]["dur"]) / 2)
        if tr >= 0.1:
            off -= tr
            f.append(f"[{lab}][v{k}]xfade=transition=fade:duration={tr:.2f}:offset={off:.3f}[x{k}]")
        else:
            f.append(f"[{lab}][v{k}]concat=n=2:v=1:a=0,settb=1/{FPS}[x{k}]")
        lab = f"x{k}"
        off += float(c["dur"])
    f.append(f"[{lab}]trim=duration={off:.3f},setpts=PTS-STARTPTS[o]")
    cmd = [base.FFMPEG, "-v", "error", "-y", "-nostdin"] + _entradas(clips) + [
        "-filter_complex", ";".join(f), "-map", "[o]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
        "-pix_fmt", "yuv420p", "-an", saida]
    _vigiar(cmd, off, avisar, "Fundo (imagens e vídeos)", parar)
    return off


def _faixa_musica(p, saida, avisar, parar):
    """Musicas em sequencia: corta o silencio das pontas, iguala o volume, fusao entre elas e final suave."""
    m = p.get("musica") or []
    if not m:
        return 0.0
    inp, f = [], []
    for k, c in enumerate(m):
        inp += ["-ss", str(c.get("corte") or 0), "-t", str(c["dur"]), "-i", c["arq"]]
        vol = float(c.get("vol", 100)) / 100
        f.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol:.2f}[a{k}]")
    lab = "a0"
    for k in range(1, len(m)):
        tr = min(float(m[k].get("trans") or 0), m[k]["dur"] / 2, m[k - 1]["dur"] / 2)
        if tr >= 0.1:
            f.append(f"[{lab}][a{k}]acrossfade=d={tr:.2f}:c1=qsin:c2=nofade[m{k}]")
        else:
            f.append(f"[{lab}][a{k}]concat=n=2:v=0:a=1[m{k}]")
        lab = f"m{k}"
    total = duracao_musica(p)
    fade = float(p.get("fim_fade", 4) or 0)
    fim = f",afade=t=out:st={max(0, total - fade):.2f}:d={fade}" if fade else ""
    f.append(f"[{lab}]loudnorm=I=-14:TP=-1.5:LRA=11{fim},aresample=48000[ao]")
    cmd = [base.FFMPEG, "-v", "error", "-y", "-nostdin"] + inp + ["-filter_complex", ";".join(f), "-map", "[ao]",
                                                                  "-c:a", "pcm_s16le", saida]
    _vigiar(cmd, total, avisar, "Músicas (fusão e volume)", parar)
    return total


def _esc_txt(t):
    return (t or "").replace("\\", "\\\\").replace(":", r"\:").replace("'", "’").replace("%", r"\%").replace(",", r"\,")


def _fonte():
    return (base.FONTE or "").replace("\\", "/").replace(":", r"\:")


def montar(p, saida, avisar=lambda pct, msg: None, parar=None, pasta_tmp=None, camadas=None, efeitos=None):
    """Monta o video final do projeto. Devolve o resultado das conferencias."""
    W, H = RES.get((p.get("formato") or "16:9", p.get("qualidade") or "1080p"), (1920, 1080))
    tmp = pasta_tmp or (os.path.splitext(saida)[0] + "_tmp")
    os.makedirs(tmp, exist_ok=True)
    os.makedirs(os.path.dirname(saida), exist_ok=True)
    fundo, som = os.path.join(tmp, "fundo.mp4"), os.path.join(tmp, "musica.wav")
    total = duracao_total(p)
    if total <= 0:
        raise ValueError("O projeto está vazio: adicione imagens/vídeos ou músicas.")
    etapa = lambda a, b: (lambda pct, msg: avisar(a + (b - a) * pct / 100, msg))
    d_fundo = _faixa_video(p, W, H, fundo, etapa(0, 35), parar)
    # conferencia de tela preta NO FUNDO, sem nada por cima (texto/logo esconderiam a tela preta)
    avisar(36, "Conferindo tela preta no fundo…")
    pretos = tela_preta(fundo)
    if efeitos:  # efeitos visuais uma vez so no ciclo das cenas (depois ele se repete ate o fim)
        fundo = efeitos(fundo, W, H, tmp, etapa(36, 37), parar)
    d_mus = _faixa_musica(p, som, etapa(37, 50), parar) if p.get("musica") else 0
    # video final: fundo (repetido ate o fim, se pedido) + textos + musica, compressao leve (V69)
    inp = []
    repetir = p.get("repetir_fundo", True) and total > d_fundo + 0.5
    if repetir:
        # a abertura (capa) nao repete: o ciclo e so a parte depois dela
        ab = float((p.get("abertura") or {}).get("dur") or 0) if (p.get("abertura") or {}).get("arq") else 0
        if ab and d_fundo - ab > 2:
            ciclo = os.path.join(tmp, "ciclo.mp4")
            subprocess.run([base.FFMPEG, "-v", "error", "-y", "-ss", f"{ab:.3f}", "-i", fundo, "-c:v", "libx264",
                            "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", ciclo], check=True,
                           creationflags=base.SEM_JANELA)
            lista = os.path.join(tmp, "lista.txt")
            vezes = int((total - ab) // max(1, d_fundo - ab)) + 2
            with open(lista, "w", encoding="utf-8") as fh:
                fh.write(f"file '{fundo.replace(chr(92), '/')}'\n")
                fh.write("".join(f"file '{ciclo.replace(chr(92), '/')}'\n" for _ in range(vezes)))
            inp += ["-f", "concat", "-safe", "0", "-i", lista]
        else:
            inp += ["-stream_loop", "-1", "-i", fundo]
    else:
        inp += ["-i", fundo]
    if d_mus:
        inp += ["-i", som]
    vf = ["[0:v]fps=%d" % FPS]
    if not repetir and total > d_fundo:
        vf.append(f"tpad=stop_mode=clone:stop_duration={total - d_fundo + 1:.2f}")
    for t in p.get("texto") or []:
        if not (t.get("texto") or "").strip():
            continue
        tam = max(8, int(H * float(t.get("tam") or 5) / 100))
        ini, fim = float(t.get("ini") or 0), float(t.get("ini") or 0) + float(t.get("dur") or 3)
        cor = (t.get("cor") or "#ffffff").lstrip("#")
        vf.append(f"drawtext=fontfile='{_fonte()}':text='{_esc_txt(t['texto'].upper() if t.get('caixa') == 'alta' else t['texto'])}':fontsize={tam}:fontcolor=0x{cor}:"
                  f"x=(w-text_w)*{float(t.get('x', 50)) / 100:.3f}:y=(h-text_h)*{float(t.get('y', 85)) / 100:.3f}:"
                  f"shadowcolor=black@0.8:shadowx=2:shadowy=2:enable='between(t,{ini:.2f},{fim:.2f})'")
    grafo = ",".join(vf) + ",format=yuv420p[vo]"
    if camadas:
        # o que vai por cima (editor do Modela): espectro, marca d'agua, legenda, Inscreva-se, efeitos
        avisar(50, "Preparando legenda, espectro e o que vai por cima…")
        n_in = sum(1 for x in inp if x == "-i")
        mais_inp, mais_grafo = camadas(n_in, "base", som if d_mus else None, total, W, H, tmp, etapa(50, 51), parar)
        grafo = ",".join(vf) + "[base];" + mais_grafo if mais_grafo else grafo
        inp += mais_inp
    cmd = [base.FFMPEG, "-v", "error", "-y", "-nostdin"] + inp + ["-filter_complex", grafo, "-map", "[vo]"]
    if d_mus:
        cmd += ["-map", "1:a", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-maxrate", "4M",
            "-bufsize", "8M", "-pix_fmt", "yuv420p", "-movflags", "+faststart", saida]
    _vigiar(cmd, total, etapa(51, 96), "Vídeo final (compressão leve)", parar)
    avisar(97, "Conferindo o vídeo pronto…")
    conf = conferir(saida, total, bool(d_mus))
    conf["tela_preta_fundo"] = pretos
    if pretos:
        conf["ok"] = False
        conf["problemas"].append(f"tela preta no fundo em {', '.join(_mmss(a) for a, _ in pretos[:5])}")
    return conf


def _codificar(cmd_ini, grafo, dur, saida, avisar, rotulo, parar):
    cmd = cmd_ini + ["-filter_complex", grafo, "-map", "[vo]", "-t", f"{dur:.3f}", "-r", str(FPS),
                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-maxrate", "4M", "-bufsize", "8M",
                     "-g", str(FPS * 2), "-pix_fmt", "yuv420p", "-an", saida]
    _vigiar(cmd, dur, avisar, rotulo, parar)


def montar_rapido(p, saida, avisar=lambda pct, msg: None, parar=None, pasta_tmp=None, fixas=None, efeitos=None,
                  periodo=0.0, inicio_periodo=0.0):
    """MODO RAPIDO (06/12/2026), como os programas de video em massa: em vez de refazer o video inteiro quadro a quadro,
    monta so o COMECO (capa + cenas) e UM BLOCO de cenas (com marca d'agua e Inscreva-se) e emenda copias do bloco
    ate o fim do audio SEM comprimir de novo (-c copy). So o audio percorre o video todo.
    fixas(n_in, rot, W, H, tmp, eh_bloco) -> (entradas, grafo ate [vo]): o que vai por cima e nao muda com o tempo.
    periodo: tamanho do bloco (ex.: Inscreva-se a cada 5 min = 300 s); 0 = o proprio ciclo das cenas."""
    W, H = RES.get((p.get("formato") or "16:9", p.get("qualidade") or "1080p"), (1920, 1080))
    tmp = pasta_tmp or (os.path.splitext(saida)[0] + "_tmp")
    os.makedirs(tmp, exist_ok=True)
    os.makedirs(os.path.dirname(saida), exist_ok=True)
    fundo, som = os.path.join(tmp, "fundo.mp4"), os.path.join(tmp, "musica.wav")
    total = duracao_total(p)
    if total <= 0:
        raise ValueError("O projeto está vazio: adicione imagens/vídeos ou músicas.")
    etapa = lambda a, b: (lambda pct, msg: avisar(a + (b - a) * pct / 100, msg))
    d_fundo = _faixa_video(p, W, H, fundo, etapa(0, 40), parar)
    avisar(41, "Conferindo tela preta no fundo…")
    pretos = tela_preta(fundo)
    if efeitos:
        fundo = efeitos(fundo, W, H, tmp, etapa(41, 55), parar)
    d_mus = _faixa_musica(p, som, etapa(55, 65), parar) if p.get("musica") else 0
    ab = float((p.get("abertura") or {}).get("dur") or 0) if (p.get("abertura") or {}).get("arq") else 0
    # ciclo = as cenas depois da capa (o que se repete)
    ciclo = fundo
    if ab and d_fundo - ab > 2:
        ciclo = os.path.join(tmp, "ciclo.mp4")
        subprocess.run([base.FFMPEG, "-v", "error", "-y", "-ss", f"{ab:.3f}", "-i", fundo, "-c:v", "libx264",
                        "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", ciclo], check=True,
                       creationflags=base.SEM_JANELA)
    d_ciclo = medir(ciclo)["dur"] or d_fundo
    lista_fundo = os.path.join(tmp, "lista_fundo.txt")
    with open(lista_fundo, "w", encoding="utf-8") as fh:
        fh.write(f"file '{fundo.replace(chr(92), '/')}'\n")
        fh.write("".join(f"file '{ciclo.replace(chr(92), '/')}'\n" for _ in range(int(total // max(1, d_ciclo)) + 3)))

    def grafo_de(eh_bloco, n_in=1):
        if fixas:
            inp2, g2 = fixas(n_in, "base", W, H, tmp, eh_bloco)
            if g2:
                return inp2, f"[0:v]fps={FPS},setsar=1[base];" + g2
        return [], f"[0:v]fps={FPS},setsar=1,format=yuv420p[vo]"
    base_cmd = [base.FFMPEG, "-v", "error", "-y", "-nostdin"]
    # 1) COMECO: capa + cenas ate o inicio do 1o bloco (ou o fundo inteiro, se nao ha bloco periodico)
    comeco = os.path.join(tmp, "comeco.mp4")
    d_com = min(total, max(inicio_periodo, ab) if periodo else d_fundo)  # a capa sempre fica no comeco
    if d_com > 0.05:
        inp2, g = grafo_de(False)
        _codificar(base_cmd + ["-f", "concat", "-safe", "0", "-i", lista_fundo] + inp2, g, d_com, comeco,
                   etapa(65, 80), "Começo do vídeo", parar)
    # 2) BLOCO que se repete
    bloco = os.path.join(tmp, "bloco.mp4")
    d_bloco = periodo or d_ciclo
    restante = total - d_com
    if restante > 0.05:
        inp2, g = grafo_de(True)
        _codificar(base_cmd + ["-stream_loop", "-1", "-i", ciclo] + inp2, g, min(d_bloco, restante), bloco,
                   etapa(80, 93), "Bloco que se repete", parar)
    # 3) EMENDA sem comprimir de novo + o audio
    avisar(94, "Emendando os blocos e juntando o áudio…")
    lista = os.path.join(tmp, "lista_final.txt")
    with open(lista, "w", encoding="utf-8") as fh:
        if d_com > 0.05:
            fh.write(f"file '{comeco.replace(chr(92), '/')}'\n")
        if restante > 0.05:
            fh.write("".join(f"file '{bloco.replace(chr(92), '/')}'\n" for _ in range(int(restante // d_bloco) + 1)))
    cmd = base_cmd + ["-f", "concat", "-safe", "0", "-i", lista]
    if d_mus:
        cmd += ["-i", som, "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-c:v", "copy", "-t", f"{total:.3f}", "-movflags", "+faststart", saida]
    _vigiar(cmd, total, etapa(94, 97), "Emendando", parar)
    avisar(97, "Conferindo o vídeo pronto…")
    conf = conferir(saida, total, bool(d_mus))
    conf["tela_preta_fundo"] = pretos
    if pretos:
        conf["ok"] = False
        conf["problemas"].append(f"tela preta no fundo em {', '.join(_mmss(a) for a, _ in pretos[:5])}")
    return conf


# ---------------- conferencias (plano 4, item 6) ----------------
def tela_preta(arq, minimo=0.5, miolo=False):
    # miolo: olha so a faixa do meio, para legenda, logo ou botao nao esconderem uma cena preta
    corte = "fps=4,scale=320:-2,crop=iw:ih*0.5:0:ih*0.2," if miolo else ""
    r = subprocess.run([base.FFMPEG, "-hide_banner", "-i", arq, "-vf", f"{corte}blackdetect=d={minimo}:pix_th=0.10", "-an", "-f", "null", "-"],
                       capture_output=True, encoding="utf-8", errors="replace", creationflags=base.SEM_JANELA)
    return [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", r.stderr)]


def silencios(arq, minimo=2.0):
    r = subprocess.run([base.FFMPEG, "-hide_banner", "-i", arq, "-af", f"silencedetect=n=-50dB:d={minimo}", "-vn", "-f", "null", "-"],
                       capture_output=True, encoding="utf-8", errors="replace", creationflags=base.SEM_JANELA)
    return [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]


def conferir(arq, esperado, com_som=True):
    m = medir(arq)
    prob = []
    if abs(m["dur"] - esperado) > 1.5:
        prob.append(f"duração {_mmss(m['dur'])} (esperado {_mmss(esperado)})")
    sil = silencios(arq) if com_som else []
    # o fade final pode dar um silencio curto no ultimo segundo: so conta o que comeca antes do fim
    sil = [s for s in sil if s < m["dur"] - 3]
    if sil:
        prob.append(f"silêncio de mais de 2 s em {', '.join(_mmss(s) for s in sil[:5])}")
    # o video INTEIRO, nao so um quadro por cena (o escurecer do ultimo segundo nao conta)
    pretos = [(a, b) for a, b in tela_preta(arq, miolo=True) if a < m["dur"] - 3]
    if pretos:
        prob.append(f"tela preta em {', '.join(_mmss(a) for a, _ in pretos[:5])}")
    mb = os.path.getsize(arq) / 1048576
    por_min = mb / max(1 / 60, m["dur"] / 60)
    if por_min > MAX_MB_MIN * 1.2:
        prob.append(f"arquivo pesado: {por_min:.0f} MB por minuto (alvo até {MAX_MB_MIN})")
    return {"ok": not prob, "problemas": prob, "dur": m["dur"], "mb": round(mb, 1), "mb_min": round(por_min, 1)}


def novo_id():
    return "%x%04x" % (int(time.time() * 1000), random.randint(0, 0xFFFF))
