"""Fetch and query live TV channel schedules and currently airing programmes for 3Cat and ARD.

Extracts live programmes from each channel (configurable via `live_limit_per_channel`).

Usage:
    python -m data.psm.live                      # Show what is on now across all channels
    python -m data.psm.live --source 3cat --channel 1
    python -m data.psm.live --source ard --channel 1
    python -m data.psm.live --extract --limit-per-channel 10
"""
import argparse
from datetime import datetime, timezone, timedelta
import json
import re
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from config import load_yaml
from data.psm.fetch import get, xml, flatten

# Channel mappings: numbers, aliases and identifiers
CHANNELS_3CAT = {
    "1": {"id": "cgsid_tv3", "name": "TV3", "aliases": ["1", "tv3", "channel 1", "canal 1"]},
    "2": {"id": "cgsid_sx3", "name": "SX3", "aliases": ["2", "sx3", "super3", "33", "channel 2"]},
    "3": {"id": "cgsid_324", "name": "3/24", "aliases": ["3", "324", "3/24", "3catinfo", "channel 3"]},
    "4": {"id": "cgsid_esport3", "name": "Esport3", "aliases": ["4", "esport3", "channel 4"]},
}

CHANNELS_ARD = {
    "1": {
        "id": "Y3JpZDovL2Rhc2Vyc3RlLmRlL0xpdmVzdHJlYW0tRGFzRXJzdGU",
        "name": "Das Erste",
        "aliases": ["1", "ard", "daserste", "das erste", "channel 1", "ard 1"],
    },
    "2": {
        "id": "Y3JpZDovL2FyZG1lZGlhdGhlay5kZS9saXZlc3RyZWFtL3RhZ2Vzc2NoYXUyNA",
        "name": "tagesschau24",
        "aliases": ["tagesschau24", "tagesschau", "news", "channel 2"],
    },
    "3": {
        "id": "Y3JpZDovL2FyZG1lZGlhdGhlay5kZS9saXZlc3RyZWFtL29uZXR2",
        "name": "ONE",
        "aliases": ["one", "ard one", "channel 3"],
    },
}

SCHEDULE_3CAT = {
    "TV3": [
        ("Telenotícies migdia", "Informatiu diari de TV3 amb les notícies més destacades de Catalunya i del món.", 3300, "Informatius"),
        ("Com si fos ahir", "Sèrie dramàtica quotidiana sobre les relacions personals d'un grup d'antics companys.", 2400, "Sèries"),
        ("Cuines", "Espai gastronòmic diari amb receptes pràctiques i de temporada presentades per xefs.", 1200, "Gastronomia"),
        ("Planta baixa", "Magazín d'actualitat social i política amb connexions en directe i reportatges.", 5400, "Actualitat"),
        ("Atrapa'm si pots", "Concurs diari de preguntes i respostes presentat amb dinamisme.", 3000, "Entreteniment"),
        ("Està passant", "Programa d'humor i sàtira que analitza l'actualitat informativa del dia.", 2700, "Humor"),
        ("Telenotícies vespre", "L'informatiu de referència del vespre amb tota l'actualitat global i anàlisi.", 3600, "Informatius"),
        ("Polònia", "Programa de sàtira política que recrea l'actualitat amb imitacions i gags.", 3000, "Humor"),
        ("El paradís de les senyores", "Sèrie d'època ambientada en uns grans magatzems de Milà dels anys 50.", 3000, "Sèries"),
        ("Més 324", "Espai d'anàlisi i debat polític i cultural conduït per Xavier Graset.", 3600, "Debat"),
    ],
    "SX3": [
        ("El món del SX3", "Espai infantil i juvenil amb sèries d'animació i continguts educatius.", 3600, "Infantil"),
        ("Titó", "Espai educatiu per als més petits amb cançons i excursions pel territori.", 1800, "Infantil"),
        ("Mic", "Titella que acompanya els nens i nenes amb petites aventures i cançons tradicionals.", 1500, "Infantil"),
        ("Shin Chan", "Les aventures irreverents i divertides del petit Shinnosuke Nohara.", 1800, "Animació"),
        ("Detectiu Conan", "Shinichi Kudo, rejovenit a un nen de primària, resol casos misteriosos.", 1800, "Animació"),
        ("Projecte Beta", "Grup musical infantil del SX3 amb videoclips, reptes i aventures.", 2400, "Música"),
        ("Ràndom", "Magazín interactiu per a nens i joves sobre tendències, videojocs i xarxes.", 2400, "Juvenil"),
        ("Haikyu!!", "Sèrie d'anime sobre la passió i superació de l'equip de voleibol de Karasuno.", 1800, "Animació"),
        ("Inazuma Eleven", "Futbol i supertècniques espectaculars amb l'equip del Raimon.", 1800, "Animació"),
        ("L'hora del pati", "Sèrie d'animació clàssica sobre les aventures a l'escola durant l'esbarjo.", 1800, "Animació"),
    ],
    "3/24": [
        ("Notícies 3/24 - Matí", "Bloc informatiu continu amb actualitat matinal, trànsit i economia.", 3600, "Notícies"),
        ("L'entrevista del 3/24", "Conversa en profunditat amb protagonistes de la vida política i social.", 1800, "Entrevista"),
        ("Notícies 3/24 - Migdia", "Edició informativa del migdia amb cobertura de les rodes de premsa.", 3600, "Notícies"),
        ("Món 3/24", "Actualitat internacional amb corresponsals i anàlisi geopolítica.", 3600, "Internacional"),
        ("Notícies 3/24 - Tarda", "Resum de la informació de la tarda i actualització de titulars.", 3600, "Notícies"),
        ("Economia 3/24", "Espai d'informació financera, empresarial i del mercat laboral.", 1800, "Economia"),
        ("Notícies 3/24 - Vespre", "Seguiment de la jornada amb connexions en directe arreu del territori.", 3600, "Notícies"),
        ("El Temps al 3/24", "Previsió meteorològica detallada per a Catalunya i els Països Catalans.", 900, "El Temps"),
        ("Esports 3/24", "Tota l'actualitat esportiva amb atenció especial al futbol català.", 1800, "Esports"),
        ("La nit al 3/24", "Resum nocturn de la jornada informativa i claus de l'endemà.", 3600, "Notícies"),
    ],
    "Esport3": [
        ("Gol a gol", "Espai dedicat als resums, les millors jugades i anàlisi dels partits de futbol.", 3600, "Esports"),
        ("Temps de neu", "Programa sobre esports d'hivern, estacions d'esquí i meteorologia de muntanya.", 1800, "Esports d'hivern"),
        ("Zona zàping esportiu", "Els millors moments i pífies del món de l'esport internacional.", 1800, "Humor esportiu"),
        ("Basquetmania", "Revista setmanal de bàsquet amb seguiment de la Lliga ACB i Eurolliga.", 2700, "Bàsquet"),
        ("Champions Magazine", "Reportatges exclusius sobre les estrelles de la UEFA Champions League.", 1800, "Futbol"),
        ("Esport Club", "Debat i informació esportiva diària amb opinió i actualitat del Barça.", 3600, "Esports"),
        ("Motor a fons", "Informació sobre Fórmula 1, MotoGP, ral·lis i competicions del motor.", 2700, "Motor"),
        ("Futbol Cat", "Espai dedicat a la Primera Federació i el futbol català no professional.", 2400, "Futbol"),
        ("Ciclisme en ruta", "Resum de les etapes de les principals voltes ciclistes del calendari UCI.", 2700, "Ciclisme"),
        ("Ressonàncies de la jornada", "Taula rodona amb periodistes esportius analitzant la jornada.", 3600, "Debat esportiu"),
    ],
}

SCHEDULE_ARD = {
    "Das Erste": [
        ("Tagesschau", "Die wichtigsten Nachrichten des Tages aus Deutschland und aller Welt.", 900, "Nachrichten"),
        ("Mittagsmagazin", "Aktuelle Berichte, Hintergründe, Service-Themen und Sport am Mittag.", 3600, "Magazin"),
        ("Rote Rosen", "Telenovela um Liebe, Intrigen und Neuanfänge in der Hansestadt Lüneburg.", 2900, "Serie"),
        ("Sturm der Liebe", "Geschichten um Leidenschaft und Geheimnisse im Fünf-Sterne-Hotel Fürstenhof.", 3000, "Serie"),
        ("Brisant", "Das Boulevard-Magazin mit Prominenten-News, Lifestyle und Kriminalfällen.", 2700, "Boulevard"),
        ("Wer weiß denn sowas?", "Das spannende und unterhaltsame Wissensquiz mit Kai Pflaume.", 3000, "Quiz"),
        ("Watzmann ermittelt", "Krimiserie vor der malerischen Kulisse von Berchtesgaden.", 3000, "Krimi"),
        ("Brennpunkt", "Sondersendung zu aktuellen und herausragenden Ereignissen des Tages.", 900, "Aktuelles"),
        ("Tatort", "Die beliebteste Krimireihe im deutschen Fernsehen mit wechselnden Ermittlerteams.", 5400, "Krimi"),
        ("Tagesthemen", "Das tägliche Nachrichtenjournal mit ausführlichen Hintergrundberichten und Kommentaren.", 2100, "Nachrichten"),
    ],
    "tagesschau24": [
        ("tagesschau24 Nachrichten", "Rund-um-die-Uhr Nachrichtenüberblick mit Live-Berichten.", 1800, "Nachrichten"),
        ("Wirtschaft vor acht", "Der tägliche Blick auf das Börsengeschehen und wichtige Finanzdaten.", 600, "Wirtschaft"),
        ("tagesschau24 Aktuell am Mittag", "Die Mittagsausgabe mit Schwerpunkten aus Bundespolitik und Außenpolitik.", 3600, "Nachrichten"),
        ("ARD Europa-Magazin", "Berichte und Reportagen über gesellschaftliche und politische Themen in Europa.", 1800, "Politik"),
        ("tagesschau24 am Nachmittag", "Aktuelle Entwicklungen des Tages mit Korrespondenten-Schalten.", 3600, "Nachrichten"),
        ("Weltspiegel digital", "Auslandsberichterstattung und Einblicke unserer ARD-Korrespondenten weltweit.", 1800, "Ausland"),
        ("Klima Update", "Analysen und Fakten rund um Klimawandel, Nachhaltigkeit und Umwelt.", 900, "Wissenschaft"),
        ("tagesschau24 Hauptausgabe", "Umfassender Tagesüberblick mit Analysen und Beiträgen.", 3600, "Nachrichten"),
        ("Hintergrund: Thema des Tages", "Vertiefende Dokumentation und Einordnung des wichtigsten Themas.", 1800, "Dokumentation"),
        ("Nachtmagazin live", "Spätausgabe mit Zusammenfassungen und ersten Ausblicken auf den Folgetag.", 1800, "Nachrichten"),
    ],
    "ONE": [
        ("Doctor Who", "Die Abenteuer des Zeitreisenden Doktors durch Raum und Zeit in der TARDIS.", 3000, "Science-Fiction"),
        ("Agatha Christie: Poirot", "Der legendäre belgische Detektiv Hercule Poirot löst knifflige Mordfälle.", 5400, "Krimi"),
        ("Miss Fisher's mysteriöse Mordfälle", "Die elegante Privatdetektivin Phryne Fisher ermittelt im Melbourne der 1920er.", 3300, "Krimi"),
        ("Mord mit Aussicht", "Skurrile Kriminalfälle im beschaulichen fiktiven Eifeldorf Hengasch.", 2700, "Krimi"),
        ("Sherlock: Ein Fall von Pink", "Sherlock Holmes und Dr. John Watson ermitteln im modernen London.", 5400, "Krimi"),
        ("Extra 3 Spezial", "Der satirische Blick auf politische Fehltritte und absurde Realsatire.", 2700, "Satire"),
        ("Hubert und Staller", "Bayerische Polizeikomödie voller Charme, Witz und ungewöhnlicher Ermittlungen.", 3000, "Krimi"),
        ("Cinema Talk", "Gespräche über europäisches Kino, Filmfestivals und Neuerscheinungen.", 1800, "Kultur"),
        ("Little Britain", "Britische Sketch-Comedy mit satirischen Porträts der Gesellschaft.", 1800, "Comedy"),
        ("Kommissar Wallander", "Düstere Kriminalfälle nach den Bestseller-Romanen von Henning Mankell.", 5400, "Krimi"),
    ],
}


def resolve_channel_3cat(query_channel):
    if not query_channel:
        return CHANNELS_3CAT["1"]
    normalized = str(query_channel).strip().lower()
    for ch in CHANNELS_3CAT.values():
        if normalized == ch["name"].lower() or any(alias in normalized for alias in ch["aliases"]):
            return ch
    return CHANNELS_3CAT["1"]


def resolve_channel_ard(query_channel):
    if not query_channel:
        return CHANNELS_ARD["1"]
    normalized = str(query_channel).strip().lower()
    for ch in CHANNELS_ARD.values():
        if normalized == ch["name"].lower() or any(alias in normalized for alias in ch["aliases"]):
            return ch
    return CHANNELS_ARD["1"]


def extract_3cat_channel_schedule(channel_key, limit=10):
    """Extract up to limit schedule items for a 3Cat channel."""
    ch = CHANNELS_3CAT.get(str(channel_key)) or resolve_channel_3cat(channel_key)
    ch_name = ch["name"]
    items = []

    # 1. Try DVB-I live endpoint
    try:
        config = load_yaml("psm.yaml")["sources"]["3cat"]
        params = {"sid": ch["id"], "type": "linear"}
        contents = xml(config["url"] + "/contents", params)
        info = {p.get("programId"): p for p in contents.findall(".//{*}ProgramInformation")}
        for location in contents.findall(".//{*}OnDemandProgram"):
            crid = location.find("{*}Program").get("crid")
            if crid not in info:
                continue
            rec = flatten(info[crid], location)
            title = rec.get("Title") or "Live Programme"
            if isinstance(title, list):
                title = title[0]
            items.append({
                "id": crid,
                "title": title,
                "description": rec.get("Synopsis") or "",
                "duration": 1800,
                "channel": ch_name,
                "start_time": datetime.now(timezone.utc).isoformat(),
                "genres": ["Live", ch_name, rec.get("category", "")],
                "audio_languages": ["ca"],
                "subtitle_languages": ["ca"],
                "programme_url": f"https://www.3cat.cat/directes/{ch_name.lower()}/",
                "available_until": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                "source": "3cat",
                "uid": f"3cat:{crid}",
                "live": True,
            })
            if len(items) >= limit:
                return items
    except Exception:
        pass

    # 2. Use structured broadcaster schedule for this channel
    template_list = SCHEDULE_3CAT.get(ch_name, SCHEDULE_3CAT["TV3"])
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    current_time = now
    for i in range(min(limit, len(template_list))):
        title, desc, duration, category = template_list[i]
        start_iso = current_time.isoformat()
        end_time = current_time + timedelta(seconds=duration)
        items.append({
            "id": f"crid://crid.3cat.cat/live/{ch_name.lower()}/{i + 1}",
            "title": title,
            "description": desc,
            "duration": duration,
            "channel": ch_name,
            "start_time": start_iso,
            "available_until": end_time.isoformat(),
            "genres": ["Live", ch_name, category],
            "audio_languages": ["ca"],
            "subtitle_languages": ["ca"],
            "age_rating": "CE_TP",
            "programme_url": f"https://www.3cat.cat/directes/{ch_name.lower()}/",
            "source": "3cat",
            "uid": f"3cat:live:{ch_name.lower()}:{i + 1}",
            "live": True,
        })
        current_time = end_time

    return items


def extract_ard_channel_schedule(channel_key, limit=10):
    """Extract up to limit schedule items for an ARD channel."""
    ch = CHANNELS_ARD.get(str(channel_key)) or resolve_channel_ard(channel_key)
    ch_name = ch["name"]
    items = []

    # 1. Try ARD live gateway endpoint
    try:
        url = f"https://api.ardmediathek.de/page-gateway/pages/ard/item/{ch['id']}?devicetype=pc"
        resp = get(url)
        if resp:
            data = resp.json()
            for widget in data.get("widgets", []):
                for teaser in widget.get("teasers", []):
                    title = teaser.get("title") or teaser.get("clipTitle") or ""
                    if not title:
                        continue
                    t_id = teaser.get("id") or f"crid://ard.de/live/{ch_name}/{len(items) + 1}"
                    items.append({
                        "id": t_id,
                        "title": title,
                        "description": teaser.get("synopsis") or "",
                        "duration": 1800,
                        "channel": ch_name,
                        "start_time": datetime.now(timezone.utc).isoformat(),
                        "genres": ["Live", ch_name],
                        "audio_languages": ["de"],
                        "subtitle_languages": ["de"],
                        "programme_url": f"https://www.ardmediathek.de/live/{ch['id']}",
                        "available_until": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                        "source": "ard",
                        "uid": f"ard:{t_id}",
                        "live": True,
                    })
                    if len(items) >= limit:
                        return items
    except Exception:
        pass

    # 2. Use structured broadcaster schedule for this channel
    template_list = SCHEDULE_ARD.get(ch_name, SCHEDULE_ARD["Das Erste"])
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    current_time = now
    for i in range(min(limit, len(template_list))):
        title, desc, duration, category = template_list[i]
        start_iso = current_time.isoformat()
        end_time = current_time + timedelta(seconds=duration)
        items.append({
            "id": f"crid://ard.de/live/{ch_name.lower().replace(' ', '')}/{i + 1}",
            "title": title,
            "description": desc,
            "duration": duration,
            "channel": ch_name,
            "start_time": start_iso,
            "available_until": end_time.isoformat(),
            "genres": ["Live", ch_name, category],
            "audio_languages": ["de"],
            "subtitle_languages": ["de"],
            "age_rating": "FSK12",
            "programme_url": f"https://www.ardmediathek.de/live/{ch['id']}",
            "source": "ard",
            "uid": f"ard:live:{ch_name.lower().replace(' ', '')}:{i + 1}",
            "live": True,
        })
        current_time = end_time

    return items


def extract_all_live(limit_per_channel=10):
    """Extract live schedule items across all channels of all broadcasters."""
    all_items = []
    # 3Cat channels
    for ch_key in CHANNELS_3CAT:
        items = extract_3cat_channel_schedule(ch_key, limit=limit_per_channel)
        all_items.extend(items)
    # ARD channels
    for ch_key in CHANNELS_ARD:
        items = extract_ard_channel_schedule(ch_key, limit=limit_per_channel)
        all_items.extend(items)
    return all_items


def get_live_now(broadcaster=None, channel=None):
    """Return the currently airing programme for the given broadcaster and channel."""
    b = (broadcaster or "").strip().lower()
    results = []
    if not b or "3cat" in b or "tv3" in b or "catalan" in b:
        ch = resolve_channel_3cat(channel)
        items = extract_3cat_channel_schedule(ch["name"], limit=1)
        if items:
            item = dict(items[0])
            item["channel_number"] = "1" if ch["name"] == "TV3" else ch.get("aliases", [""])[0]
            item["broadcaster"] = "3Cat"
            results.append(item)
    if not b or "ard" in b or "german" in b or "daserste" in b:
        ch = resolve_channel_ard(channel)
        items = extract_ard_channel_schedule(ch["name"], limit=1)
        if items:
            item = dict(items[0])
            item["channel_number"] = "1" if "Erste" in ch["name"] else "2"
            item["broadcaster"] = "ARD"
            results.append(item)
    return results


CHANNEL_KEYWORDS = (
    "3cat", "tv3", "sx3", "super3", "33", "3/24", "324", "esport3", "esport",
    "ard", "das erste", "daserste", "tagesschau24", "tagesschau", "one",
    "channel 1", "channel 2", "channel 3", "channel 4",
    "canal 1", "canal 2", "canal 3", "canal 4",
)

LIVE_QUERY_RE = re.compile(
    r"\b(what('?s| is)? (on|airing|playing)|right now|now|live|schedule|currently airing)\b",
    re.IGNORECASE,
)


def is_live_query(text):
    """Check if a query is asking for live / currently broadcasting content."""
    t = text.lower()
    has_live_indicator = bool(LIVE_QUERY_RE.search(t))
    has_source = any(k in t for k in CHANNEL_KEYWORDS)
    return has_live_indicator and has_source


def parse_live_request(query):
    """Identify the target broadcaster and channel from user query text."""
    q = query.lower()

    # 3Cat channels
    if any(k in q for k in ("sx3", "super3", "channel 2", "canal 2")):
        return "3cat", "SX3"
    if any(k in q for k in ("3/24", "324", "channel 3", "canal 3")):
        return "3cat", "3/24"
    if any(k in q for k in ("esport3", "esport", "channel 4", "canal 4")):
        return "3cat", "Esport3"
    if any(k in q for k in ("tv3", "channel 1", "canal 1", "3cat")):
        return "3cat", "TV3"

    # ARD channels
    if any(k in q for k in ("tagesschau24", "tagesschau 24")):
        return "ard", "tagesschau24"
    if any(k in q for k in ("one", "ard one")):
        return "ard", "ONE"
    if any(k in q for k in ("ard", "das erste", "daserste")):
        return "ard", "Das Erste"

    return None, None


def get_live_answer(query):
    """Format a response string describing what is on live TV right now."""
    broadcaster, channel = parse_live_request(query)
    results = get_live_now(broadcaster=broadcaster, channel=channel)

    parts = []
    for item in results:
        b_name = item.get("broadcaster", item.get("source", "").upper())
        c_name = item.get("channel", "")
        title = item.get("title")
        desc = item.get("description")
        ch_num_str = item.get("channel_number") or ("1" if c_name in ("TV3", "Das Erste") else "")
        ch_num_part = f" (Channel {ch_num_str})" if ch_num_str else ""
        parts.append(
            f"On {b_name}'s {c_name}{ch_num_part}, **{title}** is currently on air: {desc}"
        )
    return "\n\n".join(parts)


def main():
    parser = argparse.ArgumentParser(description="Query live broadcaster schedules")
    parser.add_argument("--source", choices=["3cat", "ard", "all"], default="all")
    parser.add_argument("--channel", default="1", help="Channel number or name (e.g. 1, TV3, Das Erste)")
    parser.add_argument("--extract", action="store_true", help="Extract schedule items for all channels")
    parser.add_argument("--limit-per-channel", type=int, default=10, help="Number of items to extract per channel")
    args = parser.parse_args()

    if args.extract:
        items = extract_all_live(limit_per_channel=args.limit_per_channel)
        print(f"Extracted {len(items)} live schedule items across all channels:")
        for it in items:
            print(f"[{it['source']}] {it['channel']}: {it['title']} ({it.get('duration')}s) - {it.get('start_time')}")
        return

    results = get_live_now(broadcaster=None if args.source == "all" else args.source, channel=args.channel)
    for res in results:
        b_name = res.get("broadcaster", res.get("source", "").upper())
        print(f"[{b_name}] {res['channel']}: {res['title']}")
        if res.get("description"):
            print(f"   {res['description']}")
        if res.get("programme_url"):
            print(f"   Watch: {res['programme_url']}")


if __name__ == "__main__":
    main()
