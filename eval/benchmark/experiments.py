"""The experiments of the benchmark suite: tag, question, reason and metrics.

What each experiment varies is in config/eval.yaml (benchmark.suite.experiments),
under the same tag. This file says why it is run and how it is read, for the
benchmark page, the final results and the report.

Tags by part of the system:

    dm   decision model: the router that picks the tool, search words and filters
    rt   retrieval: the searches, their depth, the fusion, the metadata they search
    gn   generation: what the answer model gets
    pl   whole pipelines (router + answer model), one tag per pipeline, compared
         together and graded by hand

The dm, rt and gn experiments change one thing of the chat as it runs today
(pl1: fine-tuned FunctionGemma routes, gpt-oss:20b answers, both searches, the
chat's limits), so a difference comes from that one thing. Each table in the
final results also splits by question language, category, first turn or
follow-up, and broadcaster.
"""

GROUPS = {
    "dm": "Decision model (router)",
    "rt": "Retrieval",
    "gn": "Answer generation",
    "pl": "Whole pipelines",
}

# what a metric is about, in the order the page lists them
KINDS = {
    "routing": "Routing",
    "retrieval": "Retrieval",
    "faithfulness": "Faithfulness: does the answer stay with its sources?",
    "fact_check": "Fact check: is the answer true?",
    "similarity": "Semantic similarity (BGE-M3)",
    "quality": "Answer quality by hand",
    "language": "Reply language",
    "cost": "Speed and cost",
    "finetune": "Router test set",
}

# metric key -> (label, which direction is better, what it measures, kind)
METRICS = {
    # routing
    "tool_ok": ("Right tool", "higher", "the router chose the expected tool (search or direct answer)", "routing"),
    "query_f1": ("Search words F1", "higher", "overlap of the router's search words with the expected ones", "routing"),
    "filters_exact": ("Filters exact", "higher", "every expected filter and no extra one", "routing"),
    "filters_f1": ("Filters F1", "higher", "partly right filters, field=value by field=value", "routing"),
    # retrieval
    "pooled_ndcg": ("Pooled nDCG@5", "higher",
                    "order of the top 5 against the team's grades of every programme any pipeline found", "retrieval"),
    "pooled_precision": ("Pooled precision@5", "higher", "share of the top 5 the team graded as fitting", "retrieval"),
    "pooled_recall": ("Pooled recall", "higher",
                      "share of the fitting programmes in the pool that this pipeline found (what it missed)",
                      "retrieval"),
    "ranking_ndcg": ("nDCG@10 (expected titles)", "higher", "the CSV's expected titles in the fused top 10", "retrieval"),
    "ranking_recall": ("Recall@10 (expected titles)", "higher", "share of the expected titles in the fused top 10",
                       "retrieval"),
    "requirements_share": ("Meets filters", "higher",
                           "share of the programmes given to the answer that meet the filters", "retrieval"),
    # faithfulness: the answer stays with what it was given
    "human_supported": ("Supported by the sources (hand)", "lower",
                        "every factual claim is in what the model was given; 1 yes, 3 no", "faithfulness"),
    "citations_valid": ("Valid citations", "higher",
                        "share of citations that point to a programme the answer was given", "faithfulness"),
    "answer_programmes_similarity": ("Semantic faithfulness", "higher",
                                     "meaning similarity of the answer and the programmes it cites "
                                     "(the pipeline's own faithfulness check)", "faithfulness"),
    "explanation_grounded": ("Explanation grounded", "higher",
                             "in an explanation of earlier results: card numbers, the titles named with them and "
                             "search ranks match the search details; the reason itself is the hand grade "
                             "Explanation", "faithfulness"),
    # fact check: the answer is true
    "human_correct": ("Correct (hand fact check)", "lower",
                      "the facts are true (titles, years, lengths, languages, times); 1 good, 3 bad", "fact_check"),
    "must_contain": ("Expected facts present", "higher", "share of the CSV's answer_must_contain words in the answer",
                     "fact_check"),
    # only citations and cards are checked: a recommendation written without a citation still passes, so
    # whether an answer recommends something wrong is the hand grade Relevant (3: "recommends something
    # when nothing fits")
    "no_results_ok": ("No programmes cited or shown", "higher",
                      "for a question nothing fits: the answer cites no programme and shows no card. It does not "
                      "catch a recommendation written without a citation; the hand grade Relevant does",
                      "faithfulness"),
    # semantic similarity
    "expected_answer_similarity": ("Similarity to the reference answer", "higher",
                                   "meaning similarity of the answer and the CSV's expected_answer", "similarity"),
    "question_answer_similarity": ("Question-answer similarity", "higher",
                                   "meaning similarity of the question and the answer: does it talk about what "
                                   "was asked?", "similarity"),
    # answer quality by hand
    "human_relevant": ("Relevant (hand)", "lower", "the answer gives what was asked; 1 good, 3 bad", "quality"),
    "human_clear": ("Clear (hand)", "lower", "the answer is easy to follow; 1 good, 3 bad", "quality"),
    "human_explanation": ("Explanation (hand)", "lower",
                          "an explanation of earlier results is right; 1 good, 3 bad", "quality"),
    # language
    "reply_language_ok": ("Right reply language", "higher", "the answer is in the language it should be in",
                          "language"),
    "human_language": ("Reply language (hand)", "lower", "the answer is in the right language; 1 yes, 3 no",
                       "language"),
    # speed and cost
    "route_seconds": ("Routing time (s)", "lower", "seconds the router needs", "cost"),
    "search_seconds": ("Search time (s)", "lower", "seconds of both searches", "cost"),
    "fusion_seconds": ("Fusion time (s)", "lower", "seconds of merging the two rankings (RRF)", "cost"),
    "answer_seconds": ("Answer time (s)", "lower", "seconds the answer model writes", "cost"),
    "first_token_seconds": ("First word (s)", "lower",
                            "seconds from the question until the user sees the first word (routing and search "
                            "included)", "cost"),
    "router_ttft_seconds": ("Router time to first token (s)", "lower",
                            "the router model's time to its first token: loading and reading the prompt "
                            "(Ollama's own measurement, no network)", "cost"),
    "answer_ttft_seconds": ("Answer time to first token (s)", "lower",
                            "the answer model's time to its first token: loading and reading the prompt with "
                            "the programmes (Ollama's own measurement, no network)", "cost"),
    "query_to_answer_seconds": ("Question to answer (s)", "lower", "seconds from the question to the written answer",
                                "cost"),
    "input_tokens": ("Input tokens", "lower", "tokens sent to the models per question", "cost"),
    # fine-tuning (dm1, from finetune/benchmark.py)
    "parsed": ("Valid tool call", "higher", "share of answers that are a tool call the pipeline can read", "finetune"),
    "tool": ("Right tool", "higher", "share with the expected tool", "finetune"),
    "exact": ("Exact call", "higher", "tool and every argument as expected", "finetune"),
    "f1": ("Argument F1", "higher", "partly right arguments", "finetune"),
}

# what every whole pipeline is measured on: quality by hand, faithfulness, fact check, similarity, cost
PIPELINE_METRICS = ["human_correct", "human_supported", "human_relevant", "human_language", "human_clear",
                    "human_explanation", "citations_valid", "answer_programmes_similarity", "explanation_grounded",
                    "must_contain", "no_results_ok", "expected_answer_similarity", "question_answer_similarity",
                    "reply_language_ok", "tool_ok", "pooled_ndcg", "router_ttft_seconds", "answer_ttft_seconds",
                    "query_to_answer_seconds", "first_token_seconds", "input_tokens"]

EXPERIMENTS = {
    "dm1": {
        "group": "dm", "title": "FunctionGemma before and after fine-tuning",
        "compares": "the base FunctionGemma against the chat's fine-tuned FunctionGemma on the benchmark questions",
        "question": "Did fine-tuning make the small router better at our tool calls?",
        "why": "The pipeline relies on a 270M-parameter router. Fine-tuning is only worth its cost if it clearly "
               "improves valid calls, the right tool and the right filters on questions it was not trained on.",
        "metrics": ["tool_ok", "query_f1", "filters_exact", "filters_f1", "router_ttft_seconds"],
        "read": "Compare both routers on the same benchmark questions; missing reference fields are not scored.",
    },
    "dm2": {
        "group": "dm", "title": "Router: fine-tuned FunctionGemma vs gpt-oss:20b vs Gemma 4 E4B",
        "compares": "three routers on the benchmark questions; the answer is always written by gpt-oss:20b, "
                    "so with the gpt-oss router this is also the pipeline where gpt-oss does both jobs",
        "question": "Is the small fine-tuned router as good as a large or a mid-sized general model at routing, "
                    "how much faster is it, and does a routing difference reach the answer?",
        "why": "Routing decides everything after it: a wrong tool or filter cannot be repaired by the answer. A "
               "small router is cheap and fast; this shows what it costs in quality against the alternatives. "
               "It also answers whether a separate router is needed at all, or the large model can route itself.",
        "metrics": ["tool_ok", "query_f1", "filters_exact", "filters_f1", "requirements_share", "pooled_ndcg",
                    "citations_valid", "answer_programmes_similarity", "question_answer_similarity",
                    "route_seconds", "router_ttft_seconds", "query_to_answer_seconds", "input_tokens"],
        "read": "McNemar on right tool and exact filters says whether a difference is more than chance. The "
                "answer metrics show whether a routing difference changes the answer; the answers are not graded "
                "by hand here, as the answer model is the same as pl1's.",
    },
    "dm3": {
        "group": "dm", "title": "Keyword rules after the router: off vs on",
        "compares": "the fine-tuned router alone against the router corrected by the hand-written keyword rules",
        "question": "Do the hand-written rules still fix router mistakes after fine-tuning, or do they cause new ones?",
        "why": "Rules are brittle and language-specific. If the fine-tuned router no longer needs them, they can go.",
        "metrics": ["tool_ok", "filters_exact", "filters_f1", "requirements_share", "pooled_ndcg"],
        "read": "Look at the split by language and by category (result questions) as well as the total.",
    },
    "rt1": {
        "group": "rt", "title": "Search: keyword vs meaning vs both",
        "compares": "BM25 alone, BGE-M3 dense search alone, and both fused with RRF (the chat)",
        "question": "Does each search add something, and is the fused (hybrid) ranking better than either alone?",
        "why": "Hybrid search costs a second index and a fusion step. It is only justified if it finds programmes "
               "one search alone misses, e.g. Danish questions about German or Catalan programmes.",
        "metrics": ["pooled_ndcg", "pooled_recall", "pooled_precision", "ranking_ndcg", "ranking_recall",
                    "requirements_share", "search_seconds"],
        "read": "The split by question language shows the cross-lingual effect of the meaning search.",
    },
    "rt2": {
        "group": "rt", "title": "Search depth: 5 vs 10 vs 20 programmes per search and broadcaster",
        "compares": "how many candidates each search fetches per broadcaster before the fusion",
        "question": "How deep must each search go before the fused top list stops improving?",
        "why": "A deeper search can find more, but costs time. This sets the limit with evidence instead of a guess.",
        "metrics": ["pooled_ndcg", "pooled_recall", "ranking_recall", "search_seconds", "fusion_seconds",
                    "query_to_answer_seconds"],
        "read": "Choose the smallest depth whose pooled recall is not clearly lower than the deepest.",
    },
    "rt3": {
        "group": "rt", "title": "Answer context: 5 vs 10 vs 20 programmes given to the answer",
        "compares": "how many fused programmes the answer model gets",
        "question": "Does the answer get better with more programmes, or only longer, slower and less faithful?",
        "why": "More context means more tokens and more chances to cite the wrong programme.",
        "metrics": ["pooled_ndcg", "pooled_recall", "citations_valid", "answer_programmes_similarity",
                    "question_answer_similarity", "input_tokens", "answer_ttft_seconds", "answer_seconds",
                    "first_token_seconds"],
        "read": "Pooled nDCG@5 compares the top 5 of each; recall shows what the extra programmes add.",
    },
    "rt4": {
        "group": "rt", "title": "Metadata for the keyword search: one field left out at a time",
        "compares": "the BM25 search with one metadata field (title, director, cast, genres, keywords, content type, "
                    "description) weighted 0",
        "question": "Which metadata fields help the keyword search find the right programme?",
        "why": "The field weights (title 3, people and genres 2, keywords 1.5, description 1) were set by hand. "
               "A field whose removal changes nothing can be dropped; one whose removal hurts deserves its weight.",
        "metrics": ["pooled_ndcg", "pooled_recall", "ranking_ndcg", "ranking_recall", "requirements_share"],
        "read": "The heatmap shows each field's removal minus the chat: red where leaving it out hurts.",
    },
    "gn1": {
        "group": "gn", "title": "Metadata for the answer: one group left out at a time",
        "compares": "the answer model without the description, people, genres, languages, availability, "
                    "duration or age rating of the programmes (they read \"unknown\")",
        "question": "Which metadata does the answer model need, and does it invent facts when a field is missing?",
        "why": "The catalogues of the broadcasters are incomplete. This shows which missing fields hurt the answer "
               "most, i.e. which metadata is worth completing.",
        "metrics": ["citations_valid", "answer_programmes_similarity", "must_contain", "question_answer_similarity",
                    "expected_answer_similarity", "reply_language_ok", "input_tokens", "answer_ttft_seconds",
                    "answer_seconds"],
        "read": "Retrieval is the same in every variant, so differences come from the answer alone. A drop in "
                "semantic faithfulness with a field missing points to invented facts.",
    },
    "pl1": {
        "group": "pl", "title": "Fine-tuned FunctionGemma + gpt-oss:20b (the chat today)",
        "compares": "our design: a small fine-tuned router and a large answer model",
        "question": "How good, faithful and fast is the pipeline we built?",
        "why": "The reference every other pipeline is compared with.",
        "metrics": PIPELINE_METRICS, "read": "", "graded": True,
    },
    "pl2": {
        "group": "pl", "title": "Fine-tuned FunctionGemma + Gemma 4 E4B",
        "compares": "the same router as pl1, with a small model writing the answer",
        "question": "Can a small answer model replace the 20B one when the routing stays the same?",
        "why": "A small answer model needs far less hardware and is faster. This shows what that costs in "
               "correctness and faithfulness.",
        "metrics": PIPELINE_METRICS, "read": "", "graded": True,
    },
}

# the whole pipelines are compared with each other in one table (final.py); this is that table's description
PIPELINE_COMPARISON = {
    "tag": "pl", "group": "pl", "title": "Whole pipelines compared",
    "compares": "the ticked pl pipelines on the same questions: pl1 is the chat, pl2 changes the answer model "
                "(a router change is dm2)",
    "question": "Which pipeline gives the best trade-off between correct, faithful answers and speed?",
    "why": "This tests the design decision of the project end to end. The answers are graded by hand, blind.",
    "metrics": PIPELINE_METRICS,
    "read": "Hand grades and the faithfulness metrics decide quality; the times and tokens decide cost. "
            "Pairs of pipelines are compared on the same questions (McNemar for right/wrong scores).",
}

# analyses every experiment's tables include, not experiments of their own
CROSS_CUTTING = [
    ("Language", "every table split by the language of the question (da, en, de, ca)"),
    ("Follow-up", "first turn against follow-up turns of a chat"),
    ("Category", "by the CSV's category: title, filters, live, result, no-results, small talk ..."),
    ("Broadcasters", "how often and how high each broadcaster's programmes are given to the answer and shown"),
    ("Timing", "seconds per component (route, search, fusion, answer, checks) and from question to answer"),
    ("Agreement", "how much the graders agree (weighted Cohen's kappa); aim for 0.6 or more"),
    ("Similarity check", "whether the automatic similarities follow the hand grades (ROC AUC): can semantic "
                         "similarity stand in for the hand fact check?"),
]


def metric_details(keys):
    return [{"key": key, "label": METRICS[key][0], "better": METRICS[key][1], "meaning": METRICS[key][2],
             "kind": METRICS[key][3], "kind_title": KINDS[METRICS[key][3]]} for key in keys if key in METRICS]


def describe(tag):
    """An experiment's description with its metrics spelled out (also for an unknown tag)."""
    about = PIPELINE_COMPARISON if tag == "pl" else EXPERIMENTS.get(
        tag, {"group": tag[:2], "title": tag, "compares": "", "question": "", "why": "", "metrics": [], "read": ""})
    return {**about, "tag": tag, "group_title": GROUPS.get(about["group"], about["group"]),
            "metric_details": metric_details(about["metrics"])}


def catalogue(config, setups=None):
    """Every experiment of the config with its description, in the config's order, for the page.

    setups: config/eval.yaml benchmark.setups, to name the models of each pl pipeline.
    """
    setups = setups or {}
    listed = []
    for tag, options in config["experiments"].items():
        info = describe(tag)
        info.update(options=options or {}, graded=tag in (config.get("graded_experiments") or []))
        # the models of a pipeline, for the page
        if info["group"] == "pl" and options and options.get("setups"):
            setup = setups.get(options["setups"][0], {})
            info["models"] = {"router": setup.get("router"), "answer": setup.get("answer")}
        listed.append(info)
    return listed
