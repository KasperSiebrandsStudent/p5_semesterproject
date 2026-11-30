"""Probe whether one targeted epoch improves the existing FunctionGemma adapter."""

import argparse
import json
import random
from itertools import product
from tempfile import mkdtemp

from finetune.benchmark import before_after, git_commit
from finetune.build_dataset import LANGUAGES, question_key
from finetune.common import load_config, messages, path, read_jsonl, write_jsonl
from finetune.evaluate import LocalRouter, evaluate
from finetune.train import train_adapter
from models.tool import SEARCH_DB

# Each set holds the title, source and language fixed while the type of request changes.
FRAMES = {
    "en": ('Can you look up "{title}" in the {source} catalogue',
           " with a {language} soundtrack", " with {language} subtitles",
           "? I'd like the reply in {language}"),
    "da": ('Kan du slå "{title}" op i {source}s katalog',
           " med {language} lydspor", " med {language} undertekster",
           "? Jeg vil gerne have svaret på {language}"),
    "de": ('Kannst du „{title}“ im Katalog von {source} nachschlagen',
           " mit {language} als Audiosprache", " mit {language} als Untertitelsprache",
           "? Bitte gib mir die Antwort auf {language}"),
    "ca": ('Pots cercar «{title}» al catàleg de {source}',
           " amb la pista de so en {language}", " amb els subtítols en {language}",
           "? Vull la resposta en {language}"),
}
LANGUAGE_NAMES = {
    "en": {"en": "English", "da": "Danish", "de": "German", "ca": "Catalan"},
    "da": {"en": "engelsk", "da": "dansk", "de": "tysk", "ca": "catalansk"},
    "de": {"en": "Englisch", "da": "Dänisch", "de": "Deutsch", "ca": "Katalanisch"},
    "ca": {"en": "anglès", "da": "danès", "de": "alemany", "ca": "català"},
}
FOCUS = ("title_audio", "title_subtitles", "title_reply_language",
         "plot_language_clue", "live_source_channel_subtitles")


def probe_rows(train, held_out, rng):
    """Make a small training batch with paired examples and original examples for coverage."""
    seen = {question_key(row["question"]) for row in (*train, *held_out)}
    titles = sorted({row["call"]["arguments"]["title"] for row in train
                     if row["kind"] == "title"})
    rows = []
    for language in LANGUAGES:
        start, audio, subtitle, reply = FRAMES[language]
        options = list(product(titles, ("ARD", "ZDF", "3Cat"), LANGUAGE_NAMES[language]))
        rng.shuffle(options)
        contrasts = 0
        for title, source, code in options:
            base = start.format(title=title, source=source)
            variants = [("title", "", None), ("title_audio", audio, "audio_language"),
                        ("title_subtitles", subtitle, "subtitle_language"),
                        ("title_reply_language", reply, None)]
            questions = [base + suffix.format(language=LANGUAGE_NAMES[language][code]) + punctuation
                         for (_, suffix, _), punctuation in zip(variants, ("?", "?", "?", "."))]
            keys = {question_key(question) for question in questions}
            if keys & seen:
                continue
            seen.update(keys)
            for (kind, _, field), question in zip(variants, questions):
                arguments = {"title": title, "source": source.casefold()}
                if field:
                    arguments[field] = code
                call = {"name": SEARCH_DB, "arguments": arguments}
                rows.append({"question": question, "call": call, "kind": kind, "language": language,
                             "messages": messages(question, call)})
            contrasts += 1
            if contrasts == 18:
                break
        if contrasts < 18:
            raise ValueError(f"Too few distinct training titles to build filter contrasts in {language}.")
    rows.extend(rng.sample(train, 112))
    return rows


def probe_test(test, rng):
    """Sample up to six cases per language and focus group, plus 40 other test cases."""
    rows = []
    for kind in FOCUS:
        for language in LANGUAGES:
            pool = [r for r in test if r["kind"] == kind and r["language"] == language]
            rows.extend(rng.sample(pool, min(len(pool), 6)))
    controls = [r for r in test if r["kind"] not in FOCUS]
    rows.extend(rng.sample(controls, min(len(controls), 40)))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", help="existing local adapter (default: configured output folder's adapter)")
    args = parser.parse_args()

    config = load_config()
    source = path(config["data_dir"])
    output = path(config["output_dir"])
    baseline = path(args.adapter) if args.adapter else output / "adapter"
    if not (baseline / "adapter_model.safetensors").is_file():
        parser.error(f"Saved adapter not found at {baseline}. Pass its directory with --adapter.")

    splits = {name: read_jsonl(source / f"{name}.jsonl") for name in ("train", "val", "test")}
    seed = config["dataset"]["seed"]
    rng = random.Random(seed)
    train = probe_rows(splits["train"], splits["val"] + splits["test"], rng)
    val = rng.sample(splits["val"], min(len(splits["val"]), 100))
    test = probe_test(splits["test"], rng)

    output.mkdir(parents=True, exist_ok=True)
    folder = path(mkdtemp(prefix="one-epoch-probe-", dir=output))
    for name, rows in (("train", train), ("val", val), ("test", test)):
        write_jsonl(folder / f"{name}.jsonl", rows)
    config.update(data_dir=str(folder), output_dir=str(folder))
    config["training"].update(epochs=1, learning_rate=5e-5)
    print(f"Probe folder: {folder}")
    print(f"Training on {len(train)} examples; comparing both adapters on {len(test)} held-out questions.")
    train_adapter(config, initial_adapter=baseline)

    before = evaluate(LocalRouter(baseline), "original adapter", test)
    after = evaluate(LocalRouter(folder / "adapter"), "one-epoch adapter", test)
    report = before_after("test_probe", before, after, seed=seed, commit=git_commit())
    report_path = folder / "comparison.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"\n{'Filter group':30} {'n':>4} {'old exact':>10} {'new exact':>10} {'old F1':>8} {'new F1':>8}")
    for row in report["filter_summary"]:
        if row["by"] != "all" and row["value"] not in FOCUS:
            continue
        old, new = row["base"], row["finetuned"]
        print(f"{row['value']:30} {row['n']:4} {old['exact']:10.1%} {new['exact']:10.1%}"
              f" {old['f1']:8.1%} {new['f1']:8.1%}")
    print(f"Full comparison, including tool and argument scores: {report_path}")


if __name__ == "__main__":
    main()
