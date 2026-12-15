"""Informazioni da internet, gratis e senza chiavi: meteo (Open-Meteo), Wikipedia, notizie (ANSA), traduzioni (MyMemory).

Ai servizi arriva solo quello che chiedi (la citta, la parola da cercare, la frase da tradurre).
"""

import json
import logging
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime

from jarvis import events
from jarvis.actions.base import ActionResult
from jarvis.skills import skill

log = logging.getLogger(__name__)
dialog = logging.getLogger("jarvis.dialog")  # le frasi sentite e dette
UA = {"User-Agent": "JarvisVoiceAssistant/1.0 (assistente vocale personale)"}


def _get_json(url: str, timeout: float = 7):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


# ---------------------------------------------------------------------- #
# Meteo
# ---------------------------------------------------------------------- #
_WMO = {0: "sereno", 1: "quasi sereno", 2: "poco nuvoloso", 3: "nuvoloso", 45: "nebbia", 48: "nebbia",
        51: "pioggerella", 53: "pioggerella", 55: "pioggerella fitta", 61: "pioggia debole", 63: "pioggia",
        65: "pioggia forte", 66: "pioggia gelata", 67: "pioggia gelata", 71: "neve debole", 73: "neve",
        75: "neve forte", 77: "nevischio", 80: "rovesci", 81: "rovesci", 82: "rovesci forti", 85: "rovesci di neve",
        86: "rovesci di neve", 95: "temporale", 96: "temporale con grandine", 99: "temporale con grandine"}


def _city_from(m, ctx) -> str:
    city = (m.groupdict().get("city") or "").strip()
    city = re.sub(r"\b(oggi|domani|adesso|ora|stasera|stamattina|questa settimana|dopodomani)\b", "", city).strip()
    return city or str(ctx.config.get("chat", {}).get("city") or "").strip()


def weather_data(city: str) -> dict:
    """Meteo di oggi e dei due giorni dopo, da Open-Meteo (gratis, senza chiave)."""
    geo = _get_json("https://geocoding-api.open-meteo.com/v1/search?count=1&language=it&name="
                    + urllib.parse.quote(city))
    if not geo.get("results"):
        raise LookupError(city)
    place = geo["results"][0]
    data = _get_json(
        "https://api.open-meteo.com/v1/forecast?timezone=auto&forecast_days=3"
        f"&latitude={place['latitude']}&longitude={place['longitude']}"
        "&current=temperature_2m,apparent_temperature,weather_code,wind_speed_10m"
        "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"
    )
    c, d = data["current"], data["daily"]
    return {
        "city": place.get("name", city),
        "temp": round(c["temperature_2m"]),
        "feels": round(c.get("apparent_temperature", c["temperature_2m"])),
        "wind": round(c.get("wind_speed_10m", 0)),
        "code": c["weather_code"],
        "desc": _WMO.get(c["weather_code"], "tempo variabile"),
        "days": [
            {"min": round(d["temperature_2m_min"][i]), "max": round(d["temperature_2m_max"][i]),
             "rain": int(d["precipitation_probability_max"][i] or 0), "code": d["weather_code"][i],
             "desc": _WMO.get(d["weather_code"][i], "tempo variabile")}
            for i in range(min(3, len(d["temperature_2m_max"])))
        ],
    }


def _weather(city: str, when: str) -> str:
    try:
        w = weather_data(city)
    except LookupError:
        return f"Non trovo la città {city}."
    name = w["city"]
    events.card("weather", when=when, **w)
    if when in ("domani", "dopodomani"):
        day = w["days"][1 if when == "domani" else 2]
        return (f"{when.capitalize()} a {name}: {day['desc']}, "
                f"minima {day['min']}, massima {day['max']} gradi, {_rain(day['rain'])}.")
    today = w["days"][0]
    return (f"A {name} ci sono {w['temp']} gradi, {w['desc']}. "
            f"Oggi massima {today['max']}, {_rain(today['rain'])}.")


def _rain(p) -> str:
    p = int(p or 0)
    if p < 10:
        return "niente pioggia"
    return f"pioggia al {p} per cento"


@skill("weather",
       r"(che tempo fa|com e il tempo|come e il tempo|che tempo c e|meteo|previsioni( del tempo)?|che tempo fara)"
       r"( (?P<when>oggi|domani|dopodomani))?( (a|ad|in|di|per|su) (?P<city>.+?))?( (?P<when2>oggi|domani|dopodomani))?",
       r"(piove|pioverà|piovera|nevica|fa freddo|fa caldo|quanti gradi (ci sono|fa|fanno))"
       r"( (?P<when>oggi|domani|dopodomani))?( (a|ad|in) (?P<city>.+?))?( (?P<when2>oggi|domani|dopodomani))?")
def weather(m, raw, ctx):
    city = _city_from(m, ctx)
    if not city:
        return ActionResult(False, "Di quale città? Dimmi per esempio: che tempo fa a Roma. "
                                   "Puoi anche impostare la tua città nel pannello.")
    when = m.groupdict().get("when") or m.groupdict().get("when2") or "oggi"
    try:
        return ActionResult(True, _weather(city, when))
    except Exception as e:  # noqa: BLE001
        log.warning("Meteo: %s", e)
        return ActionResult(False, "Non riesco a leggere il meteo adesso.")


# ---------------------------------------------------------------------- #
# Wikipedia
# ---------------------------------------------------------------------- #
def _wiki_summary(query: str) -> str | None:
    search = _get_json("https://it.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=1&srsearch="
                       + urllib.parse.quote(query))
    hits = search.get("query", {}).get("search", [])
    if not hits:
        return None
    title = hits[0]["title"]
    page = _get_json("https://it.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(title.replace(" ", "_")))
    text = page.get("extract", "")
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return " ".join(sentences[:2])[:400] or None


@skill("wikipedia",
       r"(chi e|chi era|chi sono|chi erano|chi e stato|chi e stata|cos e|cosa e|che cos e|che cosa e|cosa sono|che cosa sono"
       r"|cos era|dimmi (qualcosa|tutto) su|parlami di|raccontami di|spiegami cos e|spiegami chi e|cerca su wikipedia|wikipedia) (?P<q>.+)",
       # "cosa e successo nel mondo" sono le notizie, non Wikipedia
       check=lambda m: not m.group("q").startswith(("successo", "succede")))
def wikipedia(m, raw, ctx):
    q = m.group("q").strip()
    if q in ("sei", "tu", "jarvis", "questo", "questa"):
        return ActionResult(True, "Sono Jarvis, il tuo assistente.")
    try:
        summary = _wiki_summary(q)
    except Exception as e:  # noqa: BLE001
        log.warning("Wikipedia: %s", e)
        return ActionResult(False, "Non riesco a raggiungere Wikipedia adesso.")
    return ActionResult(True, summary) if summary else ActionResult(False, f"Non trovo niente su {q}.")


# ---------------------------------------------------------------------- #
# Notizie
# ---------------------------------------------------------------------- #
_FEEDS = {
    None: "https://www.ansa.it/sito/notizie/topnews/topnews_rss.xml",
    "sport": "https://www.ansa.it/sito/notizie/sport/sport_rss.xml",
    "calcio": "https://www.ansa.it/sito/notizie/sport/calcio/calcio_rss.xml",
    "tecnologia": "https://www.ansa.it/sito/notizie/tecnologia/tecnologia_rss.xml",
    "economia": "https://www.ansa.it/sito/notizie/economia/economia_rss.xml",
    "mondo": "https://www.ansa.it/sito/notizie/mondo/mondo_rss.xml",
    "politica": "https://www.ansa.it/sito/notizie/politica/politica_rss.xml",
    "cultura": "https://www.ansa.it/sito/notizie/cultura/cultura_rss.xml",
}


@skill("news",
       r"(dimmi |leggimi |dammi |quali sono )?(le )?(ultime )?(notizie|news)( di oggi| del giorno| principali)?( (di|del|della|sullo|sul|sulla) (?P<topic>\w+))?",
       r"(cosa|che) (succede|e successo|c e di nuovo)( nel mondo| oggi| in italia)?",
       r"(novita|aggiornamenti) (di oggi|del giorno)")
def news(m, raw, ctx):
    topic = m.groupdict().get("topic")
    url = _FEEDS.get(topic, _FEEDS[None])
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=7) as r:
            root = ET.fromstring(r.read())
        titles = [i.findtext("title", "").strip() for i in root.iter("item")][:4]
    except Exception as e:  # noqa: BLE001
        log.warning("Notizie: %s", e)
        return ActionResult(False, "Non riesco a leggere le notizie adesso.")
    if not titles:
        return ActionResult(False, "Non trovo notizie.")
    events.card("news", topic=topic if topic in _FEEDS else None, items=titles)
    intro = f"Le ultime notizie{' di ' + topic if topic and topic in _FEEDS else ''}, dall'ANSA. "
    return ActionResult(True, intro + " ... ".join(t.rstrip(".") + "." for t in titles))


# ---------------------------------------------------------------------- #
# Traduzioni
# ---------------------------------------------------------------------- #
LANGS = {
    "inglese": ("en", "en-GB-RyanNeural"), "spagnolo": ("es", "es-ES-AlvaroNeural"),
    "francese": ("fr", "fr-FR-HenriNeural"), "tedesco": ("de", "de-DE-ConradNeural"),
    "portoghese": ("pt", "pt-BR-AntonioNeural"), "giapponese": ("ja", "ja-JP-KeitaNeural"),
    "cinese": ("zh", "zh-CN-YunxiNeural"), "russo": ("ru", "ru-RU-DmitryNeural"),
    "arabo": ("ar", "ar-SA-HamedNeural"), "olandese": ("nl", "nl-NL-MaartenNeural"),
    "polacco": ("pl", "pl-PL-MarekNeural"), "rumeno": ("ro", "ro-RO-EmilNeural"),
    "turco": ("tr", "tr-TR-AhmetNeural"), "greco": ("el", "el-GR-NestorasNeural"),
    "coreano": ("ko", "ko-KR-InJoonNeural"), "italiano": ("it", None),
}
_LANG_RE = "|".join(LANGS)


def translate(text: str, target: str, source: str = "it") -> str:
    pair = f"{source}|{target}"
    data = _get_json("https://api.mymemory.translated.net/get?langpair=" + urllib.parse.quote(pair)
                     + "&q=" + urllib.parse.quote(text[:450]))
    out = (data.get("responseData") or {}).get("translatedText") or ""
    if not out or "MYMEMORY WARNING" in out.upper() or "INVALID" in out.upper():
        raise RuntimeError(out or "nessuna traduzione")
    return out


def _speak_in(ctx, text: str, lang: str) -> bool:
    """Dice la traduzione con una voce madrelingua (l'inglese con un accento british, da vero Jarvis)."""
    voice_id = LANGS.get(lang, (None, None))[1]
    speaker = getattr(ctx, "speaker", None)
    if not voice_id or speaker is None or getattr(speaker, "muted", False):
        return False
    try:
        from jarvis.tts.speaker import EdgeVoice

        voice = EdgeVoice(dict(ctx.config.get("tts", {}), edge_voice=voice_id, edge_rate="+0%", edge_pitch="+0Hz"))
        dialog.info("Jarvis (%s): %s", lang, text)
        with speaker._lock:
            voice.say(text)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("Voce %s non disponibile: %s", voice_id, e)
        return False


def _raw_after(raw: str, words: str) -> str:
    """Il testo originale (con maiuscole e punteggiatura) dopo le parole indicate."""
    m = re.search(words, raw, re.I)
    return raw[m.end():].strip(" :,.") if m else raw


@skill("translate_clipboard",
       rf"traduci (gli |il |quello che c e negli )?(appunti|copiato|testo copiato|messaggio copiato)( in (?P<lang>{_LANG_RE}))?",
       rf"traducimi (gli |il )?(appunti|copiato|testo copiato|messaggio)( in (?P<lang>{_LANG_RE}))?",
       r"cosa (dice|c e scritto) (il messaggio copiato|negli appunti)")
def translate_clipboard(m, raw, ctx):
    from jarvis.input.clipboard import read_text

    text = read_text().strip()
    if not text:
        return ActionResult(False, "Gli appunti sono vuoti: copia prima il testo con Ctrl+C.")
    lang = m.groupdict().get("lang") or "italiano"
    try:
        out = translate(text, LANGS[lang][0], "autodetect" if lang == "italiano" else "it")
    except Exception as e:  # noqa: BLE001
        log.warning("Traduzione: %s", e)
        return ActionResult(False, "Non riesco a tradurre adesso.")
    if lang != "italiano" and _speak_in(ctx, out, lang):
        return ActionResult(True, "")
    return ActionResult(True, out)


@skill("translate",
       rf"(traduci|traducimi|come si dice|come dico|come si scrive) (in (?P<lang1>{_LANG_RE}) )?(?P<t>.+?)( in (?P<lang2>{_LANG_RE}))?",
       rf"(?P<t>.+) in (?P<lang3>{_LANG_RE}) come si dice",
       check=lambda m: any(m.groupdict().get(k) for k in ("lang1", "lang2", "lang3")))
def translate_phrase(m, raw, ctx):
    g = m.groupdict()
    lang = g.get("lang1") or g.get("lang2") or g.get("lang3")
    if not lang:
        return ActionResult(False, "In che lingua? Per esempio: come si dice buongiorno in inglese.")
    # Il testo da tradurre dalla frase originale, senza "traduci" e senza "in inglese"
    text = _raw_after(raw, r"(traduci(mi)?|come si dice|come dico|come si scrive)\s+(in\s+\w+\s+)?")
    text = re.sub(rf"\s+in\s+({_LANG_RE})\s*[?.!]*$", "", text, flags=re.I).strip(" ?.!\"'") or g.get("t", "")
    try:
        out = translate(text, LANGS[lang][0], "it" if lang != "italiano" else "autodetect")
    except Exception as e:  # noqa: BLE001
        log.warning("Traduzione: %s", e)
        return ActionResult(False, "Non riesco a tradurre adesso.")
    if lang != "italiano":
        ctx.say(f"In {lang}:")
        if _speak_in(ctx, out, lang):
            return ActionResult(True, "")
    return ActionResult(True, out)


@skill("date_today",
       r"(che giorno e|che giorno e oggi|che data e|che data e oggi|quanti ne abbiamo( oggi)?|in che giorno siamo)")
def date_today(m, raw, ctx):
    from jarvis.actions.chat import GIORNI, MESI

    now = datetime.now()
    return ActionResult(True, f"Oggi è {GIORNI[now.weekday()]} {now.day} {MESI[now.month - 1]} {now.year}.")
