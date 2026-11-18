"""Build the router dataset: questions and the call FunctionGemma should make.

    python -m finetune.build_dataset          # writes finetune/data/{train,val,test}.jsonl

Each example is a question in English, Danish, German or Catalan and the call
the router must make, with the argument values the chat expects (README.md,
"Argument conventions"). The questions come from templates filled with the
values in finetune/vocab.yaml and the channels and broadcasters of
config/psm.yaml. Hand-written examples in finetune/seed.jsonl go to the train
set.

The test set is built from held-out values: every heldout_every-th title,
name, topic, channel ... is never used in train or val. A good test score
then means the model learned to route, not to remember the training values.
"""

import argparse
import random
from collections import Counter

import yaml

from config import ROOT, load_yaml
from finetune.common import load_config, messages, path, read_jsonl, write_jsonl
from models.tool import LLM_ANSWER, SEARCH_DB, TOOLS

LANGUAGES = ("en", "da", "de", "ca")
SEARCH_FIELDS = set(TOOLS[0]["function"]["parameters"]["properties"])

# Questions that need no database. Every heldout_every-th is test only.
CHAT = {
    "en": ["hi", "hello there", "good morning", "thanks a lot", "who are you?", "what can you do?",
           "how are you?", "what is the capital of France?", "tell me a joke", "how do you work?",
           "what is 2 + 2?", "can you help me?", "explain what a public broadcaster is",
           "what time zone is Berlin in?", "goodbye", "what's the weather like?", "write a short poem",
           "how old is the universe?", "translate good night into German", "who won the world cup in 2014?",
           "what does EBU stand for?", "are you a robot?", "nice to meet you", "good evening", "I'm bored"],
    "da": ["hej", "godmorgen", "tak for hjælpen", "hvem er du?", "hvad kan du?", "hvordan har du det?",
           "hvad er hovedstaden i Frankrig?", "fortæl en vittighed", "hvordan virker du?",
           "hvad er 2 + 2?", "kan du hjælpe mig?", "forklar hvad public service er", "farvel",
           "hvordan er vejret?", "skriv et kort digt", "hvor gammelt er universet?", "godaften",
           "hvad står EBU for?", "er du en robot?", "rart at møde dig", "jeg keder mig"],
    "de": ["hallo", "guten Morgen", "danke schön", "wer bist du?", "was kannst du?", "wie geht es dir?",
           "was ist die Hauptstadt von Frankreich?", "erzähl mir einen Witz", "wie funktionierst du?",
           "was ist 2 + 2?", "kannst du mir helfen?", "erkläre, was öffentlich-rechtlicher Rundfunk ist",
           "tschüss", "wie ist das Wetter?", "schreib ein kurzes Gedicht", "wie alt ist das Universum?",
           "guten Abend", "wofür steht EBU?", "bist du ein Roboter?", "freut mich", "mir ist langweilig"],
    "ca": ["hola", "bon dia", "moltes gràcies", "qui ets?", "què pots fer?", "com estàs?",
           "quina és la capital de França?", "explica'm un acudit", "com funciones?",
           "quant fan 2 + 2?", "em pots ajudar?", "explica què és un mitjà públic", "adéu",
           "quin temps fa?", "escriu un poema curt", "quants anys té l'univers?", "bona nit",
           "què vol dir EBU?", "ets un robot?", "encantat de conèixer-te", "m'avorreixo"],
}

# (template, arguments): slot names in braces; the arguments say which slots
# become which tool fields. "live" and "source" are filled specially.
SEARCH = {
    "title": {
        "en": ["I want to watch {title}", "is {title} available?", "find {title}", "show me {title}",
               "{title}", "I'm looking for the programme called {title}"],
        "da": ["jeg vil se {title}", "har I {title}?", "find {title}", "vis mig {title}", "{title}",
               "jeg leder efter programmet {title}"],
        "de": ["ich möchte {title} sehen", "gibt es {title}?", "finde {title}", "zeig mir {title}",
               "{title}", "ich suche die Sendung {title}"],
        "ca": ["vull veure {title}", "teniu {title}?", "busca {title}", "mostra'm {title}", "{title}",
               "busco el programa {title}"],
    },
    "cast": {
        "en": ["movies with {cast}", "something starring {cast}", "I want to see a film with {cast}"],
        "da": ["film med {cast}", "noget hvor {cast} medvirker", "jeg vil se en film med {cast}"],
        "de": ["Filme mit {cast}", "etwas mit {cast} in der Hauptrolle", "ich will einen Film mit {cast} sehen"],
        "ca": ["pel·lícules amb {cast}", "alguna cosa amb {cast}", "vull veure una pel·lícula amb {cast}"],
    },
    "director": {
        "en": ["films by {director}", "something directed by {director}"],
        "da": ["film af {director}", "noget instrueret af {director}"],
        "de": ["Filme von {director}", "etwas von Regisseur {director}"],
        "ca": ["pel·lícules de {director}", "alguna cosa dirigida per {director}"],
    },
    "topic": {
        "en": ["a movie about {topic}", "something about {topic}", "I want to watch something about {topic}",
               "programmes about {topic}"],
        "da": ["en film om {topic}", "noget om {topic}", "jeg vil se noget om {topic}", "programmer om {topic}"],
        "de": ["ein Film über {topic}", "etwas über {topic}", "ich möchte etwas über {topic} sehen",
               "Sendungen über {topic}"],
        "ca": ["una pel·lícula sobre {topic}", "alguna cosa sobre {topic}", "vull veure alguna cosa sobre {topic}",
               "programes sobre {topic}"],
    },
    "genre": {
        "en": ["I'd like to watch a {genre}", "recommend a {genre}", "any good {genre}?"],
        "da": ["jeg vil gerne se en {genre}", "anbefal en {genre}", "har I en god {genre}?"],
        "de": ["ich möchte eine {genre} sehen", "empfiehl mir eine {genre}", "gibt es eine gute {genre}?"],
        "ca": ["m'agradaria veure un {genre}", "recomana'm un {genre}", "teniu algun bon {genre}?"],
    },
    "genre_year": {
        "en": ["a {genre} from after {year}", "a {genre} made since {year}"],
        "da": ["en {genre} fra efter {year}", "en {genre} lavet siden {year}"],
        "de": ["eine {genre} nach {year}", "eine {genre} seit {year}"],
        "ca": ["un {genre} posterior a {year}", "un {genre} des de {year}"],
    },
    "genre_cast": {
        "en": ["a {genre} with {cast}"],
        "da": ["en {genre} med {cast}"],
        "de": ["eine {genre} mit {cast}"],
        "ca": ["un {genre} amb {cast}"],
    },
    "genre_rating": {
        "en": ["a {genre} with a rating of at least {rating}", "a {genre} rated {rating} or more"],
        "da": ["en {genre} med en rating på mindst {rating}", "en {genre} med rating {rating} eller mere"],
        "de": ["eine {genre} mit einer Bewertung von mindestens {rating}", "eine {genre} ab Bewertung {rating}"],
        "ca": ["un {genre} amb una valoració d'almenys {rating}", "un {genre} amb nota {rating} o més"],
    },
    "topic_source": {
        "en": ["{topic} on {source}", "something about {topic} from {source}"],
        "da": ["{topic} på {source}", "noget om {topic} fra {source}"],
        "de": ["{topic} bei {source}", "etwas über {topic} von {source}"],
        "ca": ["{topic} a {source}", "alguna cosa sobre {topic} de {source}"],
    },
    "plot": {
        "en": ["a film where {plot}", "the one where {plot}"],
        "da": ["en film hvor {plot}", "den hvor {plot}"],
        "de": ["ein Film, in dem {plot}", "der Film, wo {plot}"],
        "ca": ["una pel·lícula on {plot}", "aquella on {plot}"],
    },
    "language": {
        "en": ["{audio} programmes with {subtitle} subtitles", "something in {audio} with {subtitle} subtitles"],
        "da": ["programmer på {audio} med {subtitle} undertekster", "noget på {audio} med {subtitle} undertekster"],
        "de": ["Sendungen auf {audio} mit {subtitle} Untertiteln", "etwas auf {audio} mit {subtitle} Untertiteln"],
        "ca": ["programes en {audio} amb subtítols en {subtitle}", "alguna cosa en {audio} amb subtítols en {subtitle}"],
    },
    "age": {
        "en": ["programmes with age rating {age}", "something rated {age}"],
        "da": ["programmer med aldersmærkning {age}", "noget mærket {age}"],
        "de": ["Sendungen mit Altersfreigabe {age}", "etwas mit {age}"],
        "ca": ["programes amb qualificació {age}", "alguna cosa qualificada {age}"],
    },
    "live_channel": {
        "en": ["what is on {channel} {when}", "what's playing on {channel} {when}", "what can I watch on {channel} {when}"],
        "da": ["hvad kører på {channel} {when}", "hvad sender {channel} {when}", "hvad kan jeg se på {channel} {when}"],
        "de": ["was läuft auf {channel} {when}", "was kommt {when} auf {channel}", "was zeigt {channel} {when}"],
        "ca": ["què fan a {channel} {when}", "què emet {channel} {when}", "què puc veure a {channel} {when}"],
    },
    "live_source": {
        "en": ["what is on {source} {when}", "I want to watch something on {source} {when}"],
        "da": ["hvad kører på {source} {when}", "jeg vil se noget fra {source} {when}"],
        "de": ["was läuft bei {source} {when}", "ich will {when} etwas bei {source} sehen"],
        "ca": ["què fan a {source} {when}", "vull veure alguna cosa de {source} {when}"],
    },
    "live_topic": {
        "en": ["is there {genre} on {channel} {when}?", "any {genre} on {channel} {when}?"],
        "da": ["er der {genre} på {channel} {when}?", "sender {channel} {genre} {when}?"],
        "de": ["gibt es {when} {genre} auf {channel}?", "läuft {when} {genre} auf {channel}?"],
        "ca": ["hi ha {genre} a {channel} {when}?", "fan {genre} a {channel} {when}?"],
    },
}

# how often each kind is drawn
WEIGHTS = {
    "chat": 12, "title": 9, "cast": 6, "director": 3, "topic": 9, "genre": 5, "genre_year": 4,
    "genre_cast": 3, "genre_rating": 3, "topic_source": 5, "plot": 4, "language": 3, "age": 2,
    "live_channel": 10, "live_source": 7, "live_topic": 5,
}

SOURCE_NAMES = {"3cat": ["3Cat", "3cat", "3 Cat"], "ard": ["ARD", "ard"]}


def split(values, every):
    """(train values, test values): every n-th value is test only."""
    values = list(values)
    test = [v for i, v in enumerate(values) if i % every == every - 1]
    train = [v for i, v in enumerate(values) if i % every != every - 1]
    return train or values, test or values


class Values:
    """The fillable values for one side of the split (train or test)."""

    def __init__(self, vocab, side, every):
        pick = (lambda values: split(values, every)[0 if side == "train" else 1])
        self.titles = pick(vocab["titles"])
        self.cast = pick(vocab["cast"])
        self.directors = pick(vocab["directors"])
        self.genres = {lang: pick(v) for lang, v in vocab["genres"].items()}
        self.topics = {lang: pick(v) for lang, v in vocab["topics"].items()}
        self.plots = {lang: pick(v) for lang, v in vocab["plots"].items()}
        self.languages = vocab["languages"]
        self.age_ratings = pick(vocab["age_ratings"])
        self.when = vocab["when"]
        self.clock = vocab["clock"]
        self.hours = vocab["hours"]
        self.minutes = vocab["minutes"]
        self.chat = {lang: pick(v) for lang, v in CHAT.items()}

        psm = load_yaml("psm.yaml")["sources"]
        written = []
        for source, config in psm.items():
            for name, channel in (config.get("channels") or {}).items():
                for alias in [name, *channel.get("aliases", [])]:
                    if not alias.lower().startswith(("channel ", "canal ")):  # ambiguous across broadcasters
                        written.append(alias)
        self.channels = pick(sorted(set(written)))


def when_phrase(values, rng, lang):
    """(text, live value): a period ("tonight") or a clock time ("kl. 20.00")."""
    if rng.random() < 0.35:
        hour, minute = rng.choice(values.hours), rng.choice(values.minutes)
        pattern = rng.choice(values.clock[lang])
        if "{h12}" in pattern and not 13 <= hour <= 23:
            hour = rng.choice([18, 19, 20, 21, 22])
        if "{m}" not in pattern:
            minute = "00"
        text = pattern.format(h=hour, m=minute, h12=hour - 12 if hour > 12 else hour)
        return text, f"{hour:02d}:{minute}"
    live = rng.choice(list(values.when[lang]))
    return rng.choice(values.when[lang][live]), live


def example(kind, lang, values, rng):
    """One question and its call."""
    if kind == "chat":
        question = rng.choice(values.chat[lang]).rstrip("?!.") + rng.choice(["", "", "?", "!", "."])
        if rng.random() < 0.4:
            question = question[0].upper() + question[1:]
        return question, {"name": LLM_ANSWER, "arguments": {}}

    slots, args = {}, {}
    template = rng.choice(SEARCH[kind][lang])
    if "{title}" in template:
        slots["title"] = args["title"] = rng.choice(values.titles)
    if "{cast}" in template:
        slots["cast"] = args["cast"] = rng.choice(values.cast)
    if "{director}" in template:
        slots["director"] = args["director"] = rng.choice(values.directors)
    if "{topic}" in template:
        slots["topic"] = args["query"] = rng.choice(values.topics[lang])
    if "{plot}" in template:
        slots["plot"] = args["description"] = rng.choice(values.plots[lang])
    if "{genre}" in template:
        slots["genre"] = rng.choice(values.genres[lang])
        # on live TV the genre is search text: guide entries have no genres
        args["query" if kind.startswith("live") else "genres"] = slots["genre"]
    if "{year}" in template:
        slots["year"] = args["releaseDate"] = rng.randint(1980, 2024)
    if "{rating}" in template:
        rating = rng.choice([2, 2.5, 3, 3.5, 4])
        slots["rating"], args["rating"] = f"{rating:g}", rating
    if "{source}" in template:
        source = rng.choice(list(SOURCE_NAMES))
        slots["source"], args["source"] = rng.choice(SOURCE_NAMES[source]), source
    if "{channel}" in template:
        slots["channel"] = args["channel"] = rng.choice(values.channels)
    if "{when}" in template:
        slots["when"], args["live"] = when_phrase(values, rng, lang)
    if "{audio}" in template:
        names = values.languages[lang]
        audio, subtitle = rng.sample(list(names), 2)
        slots["audio"], slots["subtitle"] = audio, subtitle
        args["audio_language"], args["subtitle_language"] = names[audio], names[subtitle]
    if "{age}" in template:
        slots["age"] = args["age_rating"] = rng.choice(values.age_ratings)

    question = template.format(**slots)
    if rng.random() < 0.25:
        # a lowercase question gets lowercase values: the model copies, it does not guess capitals
        question = question.lower()
        args = {k: v.lower() if isinstance(v, str) and k not in ("live", "source") else v
                for k, v in args.items()}
    elif rng.random() < 0.5:
        question = question[0].upper() + question[1:]
        # a value at the start of the question gets the capital letter it now has
        args = {k: v[0].upper() + v[1:] if isinstance(v, str) and v and v not in question
                and question.startswith(v[0].upper() + v[1:]) else v for k, v in args.items()}
    assert set(args) <= SEARCH_FIELDS | {"query"}, args
    return question, {"name": SEARCH_DB, "arguments": args}


def generate(count, values, rng):
    kinds, weights = zip(*WEIGHTS.items())
    rows, seen = [], set()
    for _ in range(count * 3):
        if len(rows) >= count:
            break
        kind = rng.choices(kinds, weights)[0]
        lang = rng.choice(LANGUAGES)
        question, call = example(kind, lang, values, rng)
        key = question if kind == "chat" else question.casefold()  # chat varies only in case and punctuation
        if key in seen:
            continue
        seen.add(key)
        rows.append({"kind": kind, "language": lang, "question": question, "call": call,
                     "messages": messages(question, call)})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args()
    config = load_config()
    settings = config["dataset"]
    rng = random.Random(settings["seed"])
    with (ROOT / "finetune" / "vocab.yaml").open(encoding="utf-8") as stream:
        vocab = yaml.safe_load(stream)

    every = settings["heldout_every"]
    train_values, test_values = Values(vocab, "train", every), Values(vocab, "test", every)

    rows = generate(settings["train_size"], train_values, rng)
    seed_file = ROOT / "finetune" / "seed.jsonl"
    if seed_file.exists():
        for seed in read_jsonl(seed_file):
            rows.append({"kind": "seed", "language": seed.get("language", "?"), "question": seed["question"],
                         "call": seed["call"], "messages": messages(seed["question"], seed["call"])})
    rng.shuffle(rows)
    n_val = int(len(rows) * settings["val_fraction"])
    val, train = rows[:n_val], rows[n_val:]

    known = {row["question"].rstrip("?!.").casefold() for row in rows}
    test = [row for row in generate(settings["test_size"] * 2, test_values, rng)
            if row["question"].rstrip("?!.").casefold() not in known][:settings["test_size"]]

    data_dir = path(config["data_dir"])
    for name, part in (("train", train), ("val", val), ("test", test)):
        write_jsonl(data_dir / f"{name}.jsonl", part)
        kinds = Counter(row["kind"] for row in part)
        print(f"{name}: {len(part)} examples | " + ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())))
    print(f"Written to {data_dir}")


if __name__ == "__main__":
    main()
