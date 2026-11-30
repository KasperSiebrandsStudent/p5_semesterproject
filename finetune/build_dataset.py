"""Build the router dataset: questions and the call FunctionGemma should make.

    python -m finetune.build_dataset          # writes the configured data directory

Each example is a question in English, Danish, German or Catalan and the call
the router must make. Templates use finetune/vocab.yaml and the broadcasters
in config/psm.yaml. Questions about the results already shown ("why is number 3
not first?") route to llm_answer, which explains them from the earlier search.
Handwritten examples go in the training split. The test
split uses held-out values including titles, names and topics.
"""

import argparse
import random
from collections import Counter

import yaml

from config import ROOT, load_yaml
from finetune.common import load_config, messages, path, read_jsonl, write_jsonl
from finetune.templates import CHAT, FILTER_SEARCH, ORDINALS, RESULT, SEARCH
from models.tool import LLM_ANSWER, SEARCH_DB, TOOLS

LANGUAGES = ("en", "da", "de", "ca")
SEARCH_FIELDS = set(TOOLS[0]["function"]["parameters"]["properties"])

# how often each kind is drawn
WEIGHTS = {
    "chat": 12, "result": 8, "title": 9, "cast": 6, "director": 3, "topic": 9, "genre": 5, "genre_year": 4,
    "genre_cast": 3, "genre_rating": 3, "topic_source": 5, "plot": 4, "language": 3, "age": 2,
    "live_channel": 10, "live_source": 7, "live_topic": 5, "live_only": 4,
    "keywords": 4, "source": 3, "audio_only": 4, "subtitle_only": 3, "duration": 4,
    "source_audio": 4, "source_audio_duration": 5, "topic_source_audio_duration": 5,
    "title_source_duration": 4, "live_source_duration": 4, "live_source_audio_duration": 4,
    "title_audio": 5, "title_subtitles": 12, "title_reply_language": 9,
    "plot_language_clue": 8, "plot_source_duration": 12, "live_source_channel_subtitles": 10,
}

SOURCE_NAMES = {"3cat": ["3Cat", "3cat", "3 Cat"], "ard": ["ARD", "ard"], "zdf": ["ZDF", "zdf"]}
LANGUAGE_CLUES = {
    "en": "a choir rehearsing in {language} before its first concert",
    "da": "et kor, der øver på {language} før sin første koncert",
    "de": "einen Chor, der vor dem ersten Konzert auf {language} probt",
    "ca": "un cor que assaja en {language} abans del primer concert",
}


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
        self.test = side == "test"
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
        self.durations = pick(vocab["max_durations_minutes"])
        self.chat = {lang: pick(v) for lang, v in CHAT.items()}
        self.result = {lang: pick(v) for lang, v in RESULT.items()}

        psm = load_yaml("psm.yaml")["sources"]
        written = []
        for source, config in psm.items():
            for name, channel in (config.get("channels") or {}).items():
                for alias in [name, *channel.get("aliases", [])]:
                    if not alias.lower().startswith(("channel ", "canal ")):  # ambiguous across broadcasters
                        written.append(alias)
        self.channels = pick(sorted(set(written)))
        self.subtitle_channels = [
            (source, name)
            for source in ("3cat", "zdf")
            for name in pick(sorted(name for name, channel in psm[source]["channels"].items()
                                    if channel.get("sid")))
        ]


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
    if kind == "result":
        # a question about the results already shown: no new search, even with a title or a number in it
        question = rng.choice(values.result[lang]).format(
            n=rng.randint(2, 10), ordinal=rng.choice(ORDINALS[lang]), title=rng.choice(values.titles))
        if rng.random() < 0.3:
            question = question.lower()
        elif rng.random() < 0.5:
            question = question[0].upper() + question[1:]
        return question, {"name": LLM_ANSWER, "arguments": {}}

    slots, args = {}, {}
    template = FILTER_SEARCH[kind][lang][values.test] if kind in FILTER_SEARCH else rng.choice(SEARCH[kind][lang])
    if "{title}" in template:
        slots["title"] = args["title"] = rng.choice(values.titles)
    if "{cast}" in template:
        slots["cast"] = args["cast"] = rng.choice(values.cast)
    if "{director}" in template:
        slots["director"] = args["director"] = rng.choice(values.directors)
    if "{topic}" in template:
        slots["topic"] = args["query"] = rng.choice(values.topics[lang])
    if "{keyword}" in template:
        slots["keyword"] = args["keywords"] = rng.choice(values.topics[lang])
    if "{plot}" in template:
        slots["plot"] = args["query" if kind == "plot_source_duration" else "description"] = rng.choice(values.plots[lang])
    if "{genre}" in template:
        slots["genre"] = rng.choice(values.genres[lang])
        # on live TV the genre is search text: guide entries have no genres
        args["query" if kind.startswith("live") else "genres"] = slots["genre"]
    if "{year}" in template:
        slots["year"] = args["releaseDate"] = rng.randint(1980, 2024)
    if "{rating}" in template:
        rating = rng.choice([2, 2.5, 3, 3.5, 4])
        slots["rating"], args["rating"] = f"{rating:g}", rating
    if "{dated}" in template:
        source, slots["channel"] = rng.choice(values.subtitle_channels)
        args.update(source=source, channel=slots["channel"])
        slots["source"] = rng.choice(SOURCE_NAMES[source])
        day = f"2027-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
        clock = f"{rng.choice(values.hours):02d}:{rng.choice(values.minutes)}"
        slots["dated"] = args["live"] = f"{day}T{clock}"
    if "{source}" in template and "source" not in args:
        names = SOURCE_NAMES
        # ARD guide entries do not provide audio metadata.
        choices = ["3cat", "zdf"] if kind == "live_source_audio_duration" else list(names)
        source = rng.choice(choices)
        slots["source"], args["source"] = rng.choice(names[source]), source
    if "{channel}" in template and "channel" not in args:
        slots["channel"] = args["channel"] = rng.choice(values.channels)
    if "{when}" in template:
        slots["when"], args["live"] = when_phrase(values, rng, lang)
    names = values.languages[lang]
    if "{reply}" in template:
        slots["reply"] = rng.choice(list(names))
    if "{clue}" in template:
        slots["clue"] = args["query"] = LANGUAGE_CLUES[lang].format(language=rng.choice(list(names)))
    if "{audio}" in template:
        audio = slots["audio"] = rng.choice(list(names))
        args["audio_language"] = names[audio]
    if "{subtitle}" in template:
        subtitle = slots["subtitle"] = rng.choice([name for name in names if name != slots.get("audio")])
        args["subtitle_language"] = names[subtitle]
    if "{duration}" in template:
        slots["duration"] = args["max_duration_minutes"] = rng.choice(values.durations)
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
    assert set(args) <= SEARCH_FIELDS, args
    return question, {"name": SEARCH_DB, "arguments": args}


def question_key(question):
    return question.rstrip(" ?!.").casefold()


def generate(count, values, rng, seen):
    kinds, weights = zip(*WEIGHTS.items())
    rows = []
    for _ in range(count * 12):
        if len(rows) >= count:
            break
        kind = rng.choices(kinds, weights)[0]
        lang = rng.choice(LANGUAGES)
        question, call = example(kind, lang, values, rng)
        key = question_key(question)
        if key in seen:
            continue
        seen.add(key)
        rows.append({"kind": kind, "language": lang, "question": question, "call": call,
                     "messages": messages(question, call)})
    if len(rows) != count:
        raise RuntimeError(f"Generated only {len(rows)} of {count} unique questions.")
    return rows


def build_splits(settings):
    rng = random.Random(settings["seed"])
    with (ROOT / "finetune" / "vocab.yaml").open(encoding="utf-8") as stream:
        vocab = yaml.safe_load(stream)

    every = settings["heldout_every"]
    train_values, test_values = Values(vocab, "train", every), Values(vocab, "test", every)

    seeds = read_jsonl(ROOT / "finetune" / "seed.jsonl")
    for row in seeds:
        row.update(kind="seed", messages=messages(row["question"], row["call"]))
    seen = {question_key(row["question"]) for row in seeds}
    rows = generate(settings["train_size"], train_values, rng, seen)
    rng.shuffle(rows)
    n_val = int(len(rows) * settings["val_fraction"])
    test = generate(settings["test_size"], test_values, rng, seen)
    return {"train": rows[n_val:] + seeds, "val": rows[:n_val], "test": test}


def main():
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    config = load_config()
    data_dir = path(config["data_dir"])
    for name, part in build_splits(config["dataset"]).items():
        write_jsonl(data_dir / f"{name}.jsonl", part)
        kinds = Counter(row["kind"] for row in part)
        print(f"{name}: {len(part)} examples | " + ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())))
    print(f"Written to {data_dir}")


if __name__ == "__main__":
    main()
