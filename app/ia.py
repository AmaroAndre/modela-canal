"""CAMADA UNICA DE IA do Modela Canal (copiada do Radar 1.0.30 em 03/12/2026, sem mexer no Radar). Chaves SO do Modela Canal, no cofre dele.

Cada app tem as SUAS chaves (aqui: so do Radar, no cofre dele, protegido pelo Windows). A pessoa escolhe, para cada
tarefa, qual provedor faz; se ele falhar (limite do dia, sem saldo, fora do ar) o app tenta o PROXIMO da lista e avisa,
sem deixar de fazer.

Tarefas:
  texto      -> texto/JSON, com ou sem imagens (modelagem, nicho, temas, prompts)
  transcrever-> letra com o tempo de cada palavra (fala x canto)
  ouvir      -> ouvir um trecho de audio e descrever (voz, instrumentos, estilo)
  imagem     -> gerar logo/banner (com imagem de referencia quando o provedor deixa)

Provedores: openai (padrao, faz tudo), gemini (texto, imagens, ouvir; imagem por API so paga),
groq (texto sem imagens, transcrever), cloudflare (imagem so por texto, sem referencia).
"""
import base64
import io
import json
import re
import time

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# Falha rapida de rede/DNS (ex.: "getaddrinfo failed" por 1 segundo) nao pode parar a producao: tenta de novo
# sozinho ate 5 vezes, esperando 2, 4, 8, 16 s. So repete quando nem chegou a conectar (nao gasta pedido em dobro).
_S = requests.Session()
_S.mount("https://", HTTPAdapter(max_retries=Retry(total=5, connect=5, read=0, status=0, backoff_factor=2,
                                                   # 429 com "espere X s": sem isto virava erro aqui dentro e o
                                                   # app nao trocava para o modelo reserva (14/12/2026)
                                                   respect_retry_after_header=False, allowed_methods=None)))

import cofre

PROVEDORES = {
    "openai": {"nome": "OpenAI", "tarefas": ["texto", "transcrever", "ouvir", "anotar", "olhar", "imagem"],
               "onde": "platform.openai.com → API keys", "pago": "pago"},
    "gemini": {"nome": "Google Gemini", "tarefas": ["texto", "ouvir", "anotar", "olhar", "imagem"],
               "onde": "aistudio.google.com → Get API key", "pago": "tem plano grátis (imagem só no pago)"},
    "groq": {"nome": "Groq", "tarefas": ["texto", "transcrever"],
             "onde": "console.groq.com → API Keys", "pago": "tem plano grátis"},
    "cloudflare": {"nome": "Cloudflare Workers AI", "tarefas": ["imagem"],
                   "onde": "dash.cloudflare.com → Workers AI → Use REST API (ID da conta + token)",
                   "pago": "tem plano grátis (imagem sem referência)"},
}
TAREFAS = {"texto": "Texto e análise (modelagem, nicho, prompts)", "transcrever": "Transcrever letras",
           "ouvir": "Ouvir as músicas", "anotar": "Anotar a pasta de músicas (estilo e voz)",
           "olhar": "Escolher as cenas (olhar as imagens)",
           "imagem": "Gerar logo e banner"}
ORDEM_PADRAO = ["openai", "gemini", "groq", "cloudflare"]
# Divisao automatica (pedido de 03/12/2026: "um fica com a parte fraca do outro"): texto vai primeiro ao Groq
# (gratis, rapido, limite alto) e o Gemini fica de reserva; ouvir vai ao Gemini (o Groq nao ouve).
PADRAO_TAREFA = {"texto": "groq", "transcrever": "groq", "ouvir": "gemini", "anotar": "gemini", "olhar": "gemini", "imagem": "cloudflare"}

AVISOS = []  # o que aconteceu de diferente (plano B), para a tela mostrar


class ErroIA(Exception):
    pass


# ---------------- chaves (so do Radar) ----------------
def _cfg():
    c = cofre.ler_config()
    c.setdefault("ia", {})
    c["ia"].setdefault("chaves", {})
    c["ia"].setdefault("ordem", {})
    c["ia"].setdefault("testes", {})
    return c


def chave(prov):
    return (_cfg()["ia"]["chaves"].get(prov) or "").strip()


def salvar_chave(prov, valor):
    if prov not in PROVEDORES:
        raise ErroIA("Provedor desconhecido.")
    c = _cfg()
    c["ia"]["chaves"][prov] = (valor or "").strip()
    c["ia"]["testes"].pop(prov, None)
    cofre.gravar_config(c)


def apagar_chave(prov):
    c = _cfg()
    c["ia"]["chaves"].pop(prov, None)
    c["ia"]["testes"].pop(prov, None)
    cofre.gravar_config(c)


def escolher(tarefa, prov):
    """Provedor principal da tarefa (os outros com chave ficam de plano B, na ordem padrao)."""
    c = _cfg()
    c["ia"]["ordem"][tarefa] = prov
    cofre.gravar_config(c)


def _mascara(k):
    return (k[:4] + "…" + k[-4:]) if len(k) > 10 else ("●●●●" if k else "")


def estado():
    c = _cfg()["ia"]
    provs = []
    for p, info in PROVEDORES.items():
        k = (c["chaves"].get(p) or "").strip()
        provs.append({"id": p, **info, "tem": bool(k), "mascara": _mascara(k.split("|")[-1]) if k else "",
                      "teste": c["testes"].get(p)})
    tarefas = []
    for t, nome in TAREFAS.items():
        ordem = ordem_de(t)
        tarefas.append({"id": t, "nome": nome, "principal": c["ordem"].get(t) or (ordem[0] if ordem else ""),
                        "ordem": ordem, "possiveis": [p for p in ORDEM_PADRAO if t in PROVEDORES[p]["tarefas"]]})
    return {"provedores": provs, "tarefas": tarefas, "avisos": AVISOS[-8:]}


def ordem_de(tarefa):
    """Provedores com chave que fazem a tarefa: o escolhido primeiro, depois os outros (plano B)."""
    c = _cfg()["ia"]
    tem = [p for p in ORDEM_PADRAO if tarefa in PROVEDORES[p]["tarefas"] and (c["chaves"].get(p) or "").strip()]
    pref = c["ordem"].get(tarefa) or PADRAO_TAREFA.get(tarefa)
    if pref in tem:
        tem.remove(pref)
        tem.insert(0, pref)
    return tem


def tem(tarefa):
    return bool(ordem_de(tarefa))


def exigir(tarefa):
    if not tem(tarefa):
        raise ErroIA(f"Falta uma chave de IA para \"{TAREFAS[tarefa]}\". Abra Configurações → Chaves de IA, cole a "
                     f"chave de um provedor que faça isso ({', '.join(PROVEDORES[p]['nome'] for p in ORDEM_PADRAO if tarefa in PROVEDORES[p]['tarefas'])}) e clique em Salvar.")


# ---------------- erros ----------------
def _msg_erro(prov, r):
    try:
        j = r.json()
        m = (j.get("error") or {}).get("message") if isinstance(j.get("error"), dict) else (j.get("error") or j.get("errors"))
        m = m if isinstance(m, str) else json.dumps(m)[:200]
    except Exception:
        m = r.text[:200]
    nome = PROVEDORES[prov]["nome"]
    if r.status_code == 429 or re.search(r"rate|limit|quota|exhausted", m or "", re.I):
        if re.search(r"per day|TPD|RPD|daily", m or "", re.I):
            return f"{nome}: acabou o limite grátis do dia (volta sozinho em algumas horas; não é falta de saldo)"
        if re.search(r"insufficient.{0,20}(balance|credit|quota)|no credit|balance is too low", m or "", re.I):
            return f"{nome}: saldo insuficiente (faça uma recarga)"
        return f"{nome}: limite de uso atingido (por minuto ou do dia)"
    if r.status_code in (500, 502, 503) or "high demand" in (m or ""):
        return f"{nome}: sobrecarregado agora (problema do Google/Groq, não seu); tente de novo daqui a pouco"
    if r.status_code in (401, 403):
        return f"{nome}: a chave não foi aceita (confira ou cole de novo)"
    return f"{nome}: {m}"


def _executar(tarefa, fazer):
    """Tenta cada provedor da tarefa na ordem; o primeiro que der certo vale. Avisa quando usou o plano B."""
    exigir(tarefa)
    erros = []
    for i, p in enumerate(ordem_de(tarefa)):
        try:
            r = fazer(p)
            if i:
                AVISOS.append({"quando": time.strftime("%d/%m %H:%M"), "msg": f"{TAREFAS[tarefa]}: "
                               + "; ".join(erros) + f" → usei {PROVEDORES[p]['nome']}."})
                print("IA plano B:", AVISOS[-1]["msg"], flush=True)
            return r
        except _Pular:
            continue
        except requests.exceptions.ConnectionError:
            erros.append(f"{PROVEDORES[p]['nome']}: sem internet no momento (o PC não conseguiu chegar ao site)")
        except requests.exceptions.Timeout:
            erros.append(f"{PROVEDORES[p]['nome']}: demorou demais para responder")
        except Exception as e:
            erros.append(str(e))
    raise ErroIA("Nenhum provedor conseguiu: " + "; ".join(erros) if erros else
                 f"Nenhum provedor com chave faz \"{TAREFAS[tarefa]}\" com estes dados.")


class _Pular(Exception):
    """Este provedor nao faz este pedido (ex.: texto com imagens num provedor sem visao)."""


# ---------------- clientes compativeis com a OpenAI ----------------
BASES = {"openai": "https://api.openai.com/v1", "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
         "groq": "https://api.groq.com/openai/v1"}
_MODELOS = {}


def _modelos(prov):
    if prov not in _MODELOS:
        r = _S.get(BASES[prov] + "/models", headers={"Authorization": "Bearer " + chave(prov)}, timeout=60)
        if r.status_code != 200:
            raise ErroIA(_msg_erro(prov, r))
        _MODELOS[prov] = [m["id"].replace("models/", "") for m in r.json().get("data", [])]
    return _MODELOS[prov]


_FORA = set()  # modelos que o provedor recusou ("no longer available"): nao usar de novo


def _escolher_modelo(prov, prefs, filtro):
    ids = [x for x in _modelos(prov) if x not in _FORA and _CHEIO.get(x, 0) < time.time()] or [x for x in _modelos(prov) if x not in _FORA]
    m = next((x for x in prefs if x in ids), None)
    if not m:
        cands = sorted([x for x in ids if filtro(x)], reverse=True)
        m = cands[0] if cands else None
    if not m:
        raise ErroIA(f"{PROVEDORES[prov]['nome']}: sua conta não tem um modelo para esta tarefa.")
    return m


def _modelo_texto(prov, com_imagem):
    if prov == "openai":
        return "gpt-4o"
    if prov == "gemini":
        return _escolher_modelo("gemini", ["gemini-flash-latest", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3-flash"],
                                lambda x: x.startswith("gemini") and "flash" in x and not re.search(r"image|tts|live|audio|lite|embed", x))
    if prov == "groq":
        if com_imagem:
            raise _Pular()
        return _escolher_modelo("groq", ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"],
                                lambda x: not re.search(r"whisper|tts|guard|vision", x))
    raise _Pular()


# Modelos de reserva do MESMO provedor: cada modelo tem o seu limite gratis separado (03/12/2026: o Groq acabou o
# limite do dia do llama-3.3-70b no meio de uma coletanea de 12 faixas).
RESERVAS = {"groq": ["llama-3.3-70b-versatile", "openai/gpt-oss-120b", "meta-llama/llama-4-maverick-17b-128e-instruct",
                     "qwen/qwen3-32b", "llama-3.1-8b-instant"],
            "gemini": ["gemini-flash-latest", "gemini-3.5-flash", "gemini-3-flash", "gemini-3.5-flash-lite", "gemini-flash-lite-latest"]}
_CHEIO = {}  # modelo -> hora em que pode tentar de novo


def _post_chat(prov, corpo):
    """Manda o pedido; se o modelo estiver no limite (429) ou sobrecarregado (503), passa para o proximo modelo do
    mesmo provedor antes de desistir. Modelo aposentado (404) sai da lista."""
    tentados, r = set(), None
    for volta in range(8):
        m = corpo["model"]
        tentados.add(m)
        r = _S.post(BASES[prov] + "/chat/completions", headers={"Authorization": "Bearer " + chave(prov)},
                          json=corpo, timeout=300)
        if r.status_code == 200:
            return r.json()["choices"][0]["message"]["content"] or ""
        if r.status_code == 404 or "no longer available" in r.text or "decommissioned" in r.text:
            _FORA.add(m)
        elif r.status_code in (429, 500, 502, 503) or "high demand" in r.text:
            _CHEIO[m] = time.time() + (3600 if re.search(r"per day|TPD|RPD|daily", r.text, re.I) else 60)
        else:
            break
        try:
            ids = _modelos(prov)
        except Exception:
            ids = []
        prox = next((x for x in RESERVAS.get(prov, []) if x in ids and x not in tentados and x not in _FORA
                     and _CHEIO.get(x, 0) < time.time()), None)
        if not prox:
            if r.status_code == 503 and volta == 0:
                time.sleep(20)
                tentados.discard(m)
                continue
            break
        corpo["model"] = prox
    raise ErroIA(_msg_erro(prov, r))


def _json_de(txt):
    try:
        return json.loads(txt)
    except ValueError:
        i, j = txt.find("{"), txt.rfind("}")
        if i >= 0 and j > i:
            return json.loads(txt[i:j + 1])
        raise


# ---------------- 1) texto / JSON (com ou sem imagens) ----------------
def chat_json(conteudo):
    """conteudo: lista no formato da OpenAI ([{type:text}, {type:image_url}]) ou texto. Devolve o JSON da resposta."""
    if isinstance(conteudo, str):
        conteudo = [{"type": "text", "text": conteudo}]
    com_imagem = any(c.get("type") == "image_url" for c in conteudo)

    def fazer(p):
        corpo = {"model": _modelo_texto(p, com_imagem), "response_format": {"type": "json_object"},
                 "messages": [{"role": "user", "content": conteudo if com_imagem or p != "groq" else
                               "\n".join(c["text"] for c in conteudo if c.get("type") == "text")}]}
        if p == "gemini" and com_imagem:  # o Gemini nao busca imagem por link: manda os bytes
            corpo["messages"][0]["content"] = [_inline_imagem(c) for c in conteudo]
        erro = None
        for _ in range(2):  # resposta com JSON quebrado: tenta de novo uma vez
            try:
                return _json_de(_post_chat(p, corpo))
            except ValueError as e:
                erro = e
        raise ErroIA(f"{PROVEDORES[p]['nome']}: resposta sem JSON válido ({erro})")
    return _executar("texto", fazer)


def _inline_imagem(c):
    if c.get("type") != "image_url":
        return c
    u = c["image_url"]["url"]
    if u.startswith("data:"):
        return c
    try:
        r = _S.get(u, timeout=30)
        tipo = r.headers.get("Content-Type", "image/jpeg").split(";")[0]
        return {"type": "image_url", "image_url": {"url": f"data:{tipo};base64," + base64.b64encode(r.content).decode()}}
    except Exception:
        return {"type": "text", "text": "(imagem indisponível)"}


# ---------------- 2) transcrever (com o tempo de cada palavra) ----------------
def transcrever(wav, nome="a.wav"):
    def fazer(p):
        modelo = {"openai": "whisper-1", "groq": "whisper-large-v3"}.get(p)
        if not modelo:
            raise _Pular()
        r = _S.post(BASES[p] + "/audio/transcriptions", headers={"Authorization": "Bearer " + chave(p)}, timeout=600,
                          files={"file": (nome, wav, "audio/mpeg" if nome.lower().endswith(".mp3") else "audio/wav")},
                          data={"model": modelo, "response_format": "verbose_json",
                                "timestamp_granularities[]": ["word", "segment"]})
        if r.status_code != 200:
            raise ErroIA(_msg_erro(p, r))
        return r.json()
    with _UMA_TRANSCRICAO:  # nunca duas transcricoes juntas (regra do usuario)
        return _executar("transcrever", fazer)


_UMA_TRANSCRICAO = __import__("threading").Lock()


# ---------------- 3) ouvir um trecho de audio ----------------
def ouvir_json(wav, pedido):
    def fazer(p):
        if p == "openai":
            modelo, extra = "gpt-audio-mini", {"modalities": ["text"]}
        elif p == "gemini":
            modelo, extra = _modelo_texto("gemini", False), {}
        else:
            raise _Pular()
        corpo = {"model": modelo, **extra, "messages": [{"role": "user", "content": [
            {"type": "text", "text": pedido},
            {"type": "input_audio", "input_audio": {"data": base64.b64encode(wav).decode(), "format": "wav"}}]}]}
        erro = None
        for _ in range(2):
            try:
                return _json_de(_post_chat(p, corpo))
            except ValueError as e:
                erro = e
        raise ErroIA(f"{PROVEDORES[p]['nome']}: resposta sem JSON válido ({erro})")
    return _executar("ouvir", fazer)


def ouvir_json_anotar(wav, pedido):
    """Anotar a pasta de musicas (06/12/2026): faz quem o usuario escolheu no seletor (padrao: Gemini gratis).
    Plano B so para provedor gratis: nunca cai sozinho numa IA paga que o usuario nao escolheu."""
    exigir("anotar")
    ordem = ordem_de("anotar")
    ordem = ordem[:1] + [p for p in ordem[1:] if PROVEDORES[p]["pago"] != "pago"]
    erros = []
    for p in ordem:
        modelo, extra = ("gpt-audio-mini", {"modalities": ["text"]}) if p == "openai" else (_modelo_texto(p, False), {})
        corpo = {"model": modelo, **extra, "messages": [{"role": "user", "content": [
            {"type": "text", "text": pedido},
            {"type": "input_audio", "input_audio": {"data": base64.b64encode(wav).decode(), "format": "wav"}}]}]}
        try:
            return _json_de(_post_chat(p, corpo))
        except Exception as e:
            erros.append(str(e))
    raise ErroIA("; ".join(erros) or "Nenhum provedor para anotar as músicas.")
def olhar_json(conteudo):
    """Escolher cenas olhando as imagens (06/12/2026, "app 100% inteligente"): quem o usuario escolheu no seletor
    (padrao Gemini gratis); plano B so gratis. conteudo: [{type:text}, {type:image_url}...]."""
    exigir("olhar")
    ordem = ordem_de("olhar")
    ordem = ordem[:1] + [p for p in ordem[1:] if PROVEDORES[p]["pago"] != "pago"]
    erros = []
    for p in ordem:
        corpo = {"model": _modelo_texto(p, True), "response_format": {"type": "json_object"},
                 "messages": [{"role": "user", "content": [_inline_imagem(c) for c in conteudo] if p == "gemini" else conteudo}]}
        try:
            return _json_de(_post_chat(p, corpo))
        except Exception as e:
            erros.append(str(e))
    raise ErroIA("; ".join(erros) or "Nenhum provedor para olhar as cenas.")


def ouvir_youtube(url, pedido):
    """O Gemini assiste o video do YouTube pelo link (sem baixar nada) e responde em JSON. So o Gemini faz isso.
    Se o Google recusar o modelo (aposentado), marca e tenta o proximo mais novo."""
    if not (chave("gemini") or "").strip():
        raise ErroIA("Para ouvir os vídeos falta a chave do Google Gemini (grátis) em Configurações → Chaves de IA.")
    corpo = {"contents": [{"parts": [{"file_data": {"file_uri": url}}, {"text": pedido}]}],
             "generationConfig": {"responseMimeType": "application/json"}}
    ids = [x for x in _modelos("gemini") if x not in _FORA]
    cands = [x for x in ["gemini-flash-latest", "gemini-3.5-flash", "gemini-3-flash", "gemini-3.5-flash-lite", "gemini-flash-lite-latest"] if x in ids]         or [_modelo_texto("gemini", False)]
    ultimo = ""
    for volta in range(3):  # "muita procura" no Google: espera e tenta de novo, passando pelos outros modelos
        for m in cands:
            if m in _FORA:
                continue
            r = _S.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                              headers={"x-goog-api-key": chave("gemini")}, json=corpo, timeout=600)
            if r.status_code == 404 or "no longer available" in r.text:
                _FORA.add(m)
                continue
            if r.status_code in (429, 500, 503) or "high demand" in r.text:
                ultimo = _msg_erro("gemini", r)
                continue
            if r.status_code != 200:
                raise ErroIA(_msg_erro("gemini", r))
            try:
                return _json_de("".join(x.get("text", "") for x in r.json()["candidates"][0]["content"]["parts"]))
            except (KeyError, IndexError, ValueError) as e:
                raise ErroIA(f"Google Gemini: resposta sem JSON válido ({e})")
        time.sleep(15 * (volta + 1))
    if ultimo:
        raise ErroIA(ultimo)
    raise ErroIA("Google Gemini: nenhum modelo disponível na sua conta para ouvir vídeos.")


# ---------------- 4) imagem (logo / banner) ----------------
def imagem(prompt, size, refs=()):
    """Devolve PIL.Image RGB. size no formato da OpenAI ("1024x1024", "1536x1024"). refs = bytes de imagens de referencia."""
    from PIL import Image

    def fazer(p):
        if p == "openai":
            return _img_openai(prompt, size, refs)
        if p == "gemini":
            return _img_gemini(prompt, size, refs)
        if p == "cloudflare":
            return _img_cloudflare(prompt, size)
        raise _Pular()
    img = _executar("imagem", fazer)
    return img if isinstance(img, Image.Image) else Image.open(io.BytesIO(img)).convert("RGB")


def _img_openai(prompt, size, refs):
    from PIL import Image
    k = chave("openai")
    m = _escolher_modelo("openai", ["gpt-image-2", "gpt-image-1.5", "gpt-image-1", "gpt-image-1-mini"],
                         lambda x: x.startswith("gpt-image"))
    h = {"Authorization": "Bearer " + k}
    if refs:
        files = [("image[]", (f"ref{i}.png", b, "image/png")) for i, b in enumerate(refs)]
        r = _S.post(BASES["openai"] + "/images/edits", headers=h, timeout=300,
                          data={"model": m, "prompt": prompt, "size": size, "quality": "medium"}, files=files)
    else:
        r = _S.post(BASES["openai"] + "/images/generations", headers=h, timeout=300,
                          json={"model": m, "prompt": prompt, "size": size, "quality": "medium"})
    if r.status_code != 200:
        raise ErroIA(_msg_erro("openai", r))
    return Image.open(io.BytesIO(base64.b64decode(r.json()["data"][0]["b64_json"]))).convert("RGB")


def _proporcao(size):
    w, h = (int(x) for x in size.split("x"))
    return "1:1" if abs(w - h) < 10 else ("16:9" if w > h else "9:16")


def _img_gemini(prompt, size, refs):
    k = chave("gemini")
    m = _escolher_modelo("gemini", ["gemini-2.5-flash-image"], lambda x: x.startswith("gemini") and "image" in x)
    partes = [{"text": prompt}] + [{"inline_data": {"mime_type": "image/png", "data": base64.b64encode(b).decode()}} for b in refs]
    r = _S.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                      headers={"x-goog-api-key": k}, timeout=300,
                      json={"contents": [{"parts": partes}],
                            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": _proporcao(size)}}})
    if r.status_code != 200:
        raise ErroIA(_msg_erro("gemini", r))
    for c in r.json().get("candidates") or []:
        for pt in (c.get("content") or {}).get("parts") or []:
            d = pt.get("inline_data") or pt.get("inlineData")
            if d:
                return base64.b64decode(d["data"])
    raise ErroIA("Google Gemini: não devolveu imagem (o plano grátis não gera imagem pela API).")


def _cf():
    k = chave("cloudflare")
    if "|" not in k:
        raise ErroIA("Cloudflare: falta o ID da conta junto com o token.")
    conta, token = k.split("|", 1)
    return conta.strip(), token.strip()


def _img_cloudflare(prompt, size):
    conta, token = _cf()
    r = _S.post(f"https://api.cloudflare.com/client/v4/accounts/{conta}/ai/run/@cf/black-forest-labs/flux-1-schnell",
                      headers={"Authorization": "Bearer " + token}, json={"prompt": prompt[:2000], "steps": 8}, timeout=300)
    if r.status_code != 200:
        raise ErroIA(_msg_erro("cloudflare", r))
    return base64.b64decode(r.json()["result"]["image"])


# ---------------- testar uma chave ----------------
def testar(prov):
    """Confere a chave na hora (pedido minimo) e anota o que ela faz."""
    k = chave(prov)
    if not k:
        raise ErroIA("Cole a chave e clique em Salvar primeiro.")
    _MODELOS.pop(prov, None)
    faz, obs = [], []
    if prov == "cloudflare":
        conta, token = _cf()
        r = _S.get(f"https://api.cloudflare.com/client/v4/accounts/{conta}/ai/models/search?search=flux",
                         headers={"Authorization": "Bearer " + token}, timeout=60)
        if r.status_code != 200:
            raise ErroIA(_msg_erro("cloudflare", r))
        faz = ["imagem"]
        obs.append("imagem só a partir de texto (sem imagem de referência)")
    else:
        ids = _modelos(prov)
        corpo = {"model": _modelo_texto(prov, False), "messages": [{"role": "user", "content": "Responda só: ok"}]}
        corpo["max_completion_tokens" if prov == "openai" else "max_tokens"] = 5
        _post_chat(prov, corpo)  # gasta quase nada: confirma chave E saldo/limite
        faz.append("texto")
        if prov == "openai":
            faz += ["transcrever", "ouvir"] + (["imagem"] if any(x.startswith("gpt-image") for x in ids) else [])
        elif prov == "gemini":
            faz.append("ouvir")
            if any("image" in x for x in ids):
                faz.append("imagem")
                obs.append("imagem só funciona com cobrança ativada no Google")
        elif prov == "groq":
            if any("whisper" in x for x in ids):
                faz.append("transcrever")
            obs.append("texto sem imagens")
    c = _cfg()
    c["ia"]["testes"][prov] = {"quando": time.strftime("%d/%m/%Y %H:%M"), "faz": faz, "obs": "; ".join(obs)}
    cofre.gravar_config(c)
    return c["ia"]["testes"][prov]
