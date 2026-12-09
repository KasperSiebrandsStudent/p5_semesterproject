"""Extend a completed suite with Gemini variants of the FunctionGemma pipelines."""

from copy import deepcopy
from pathlib import Path
from shutil import copy2

from eval.benchmark import runs as run_files
from eval.benchmark.freeze import live_sources

EXPERIMENTS = ("dm1", "dm2", "dm3", "rt1", "rt2", "rt3", "rt4")


class GeminiReplay:
    def __init__(self, path, selected=None):
        self.path = Path(path).resolve()
        raw = run_files.raw_folder(self.path)
        manifest = self._read(self.path / "manifest.json", dict)
        if manifest.get("status") != "done" or manifest.get("limit") is not None:
            raise ValueError("The Gemini baseline must be a completed full suite.")
        self.results = self._read(raw / "results.json", dict)
        self.cases = self._read(raw / "cases.json", list)
        self.guides = self._read(raw / "guides.json", dict)
        self.meta = self.results["meta"]
        self.freeze = self.meta["freeze"]
        self.repeats = self.meta["repeats"]
        self.suite = self.meta["suite"]
        self.base_plan = self.meta["plan"]
        self.plan = self._plan(selected)
        self._validate()

    @staticmethod
    def _read(path, expected_type):
        value = run_files.read_json(path)
        if not isinstance(value, expected_type) or not value:
            raise ValueError(f"Gemini replay requires the baseline file {path}.")
        return value

    def _validate(self):
        if len(self.cases) != self.meta["cases"]["questions"]:
            raise ValueError("The saved case count differs from the baseline metadata.")
        if (not self.freeze.get("before") or self.freeze.get("before") != self.freeze.get("after")
                or self.freeze.get("changed_during_run")
                or not self.guides.get("fetched_at") or self.guides["fetched_at"] != self.freeze.get("frozen_at")):
            raise ValueError("The baseline needs a stable catalogue fingerprint and matching guide timestamp.")
        guides = self.guides.get("guides") or {}
        if set(guides) != set(live_sources()) or any(
                not rows or len(rows) != self.freeze["guides"].get(source) for source, rows in guides.items()):
            raise ValueError("The saved guide does not match the baseline programme counts.")
        expected = {(case["id"], case["question"], repeat) for case in self.cases
                    for repeat in range(1, self.repeats + 1)}
        actual = {}
        for row in self.results["runs"]:
            actual.setdefault(row["variant"], []).append((row["id"], row["question"], row["repeat"]))
        for variant in self.base_plan["variants"]:
            rows = actual.get(variant["name"], [])
            if len(rows) != len(expected) or set(rows) != expected:
                raise ValueError(f"Baseline variant {variant['name']} does not cover the saved cases and repeats.")

    def _plan(self, selected):
        from models.gemini_decision import DECISION_MODEL, EXTRACTION_MODEL

        base_experiments = self.base_plan["experiments"]
        selected = selected or [tag for tag in EXPERIMENTS if tag in base_experiments]
        if not selected or set(selected) - (set(EXPERIMENTS) & base_experiments.keys()):
            raise ValueError("Select completed DM or RT experiments from the baseline (dm1–dm3, rt1–rt4).")
        base = self.suite["base_setup"]
        variants = {variant["name"]: variant for variant in self.base_plan["variants"]}
        added, experiments = {}, {}
        for tag in dict.fromkeys(selected):
            names = []
            for name in base_experiments[tag]:
                original = variants[name]
                if original["setup"] != base or original["router"] != "functiongemma":
                    continue
                suffix = name.removeprefix(base)
                new_name = "gemini" + suffix
                if new_name in variants:
                    raise ValueError(f"The baseline already contains {new_name}.")
                added[new_name] = dict(original, name=new_name, setup="gemini", router=DECISION_MODEL,
                                       router_think=None, router_provider="google",
                                       router_extraction_model=EXTRACTION_MODEL)
                names.append(new_name)
            if not names:
                raise ValueError(f"The baseline has no fine-tuned FunctionGemma variant for {tag}.")
            experiments[tag] = names
        return {"experiments": experiments, "variants": list(added.values()), "selected": list(experiments),
                "finetune": None, "graded_experiments": []}

    def combined_plan(self):
        plan = deepcopy(self.base_plan)
        for tag, names in self.plan["experiments"].items():
            plan["experiments"][tag].extend(names)
        plan["variants"].extend(self.plan["variants"])
        return plan

    def copy_artifacts(self, folder):
        raw = run_files.raw_folder(self.path)
        target_raw = run_files.raw_folder(folder)
        target_raw.mkdir(parents=True, exist_ok=True)
        for name in ("cases.json", "guides.json", "live_evidence.json", "missing_title_evidence.json",
                     "training_separation.json"):
            if (raw / name).is_file():
                copy2(raw / name, target_raw / name)
        for grade in run_files.grades_folder(self.path).glob("*.json"):
            target = run_files.grades_folder(folder)
            target.mkdir(parents=True, exist_ok=True)
            copy2(grade, target / grade.name)
