"""
Metrics til at vurdere retrieval-resultater: precision, recall og F1.

Precision: hvor mange af de funde chunks var faktisk relevante?
Recall:    hvor mange af de RELEVANTE film (facit) blev fundet?
F1:        det harmoniske gennemsnit af precision og recall - straffer hårdt,
           hvis den ene af dem er meget lav, selv hvis den anden er høj.

Et chunk regnes som "relevant", hvis en af facit-titlerne indgår i starten
af chunk-teksten (chunks starter altid med "{title}. {overview}...", se
extract_text() i build_rag.py).
"""


def get_relevant_found(retrieved_chunks, relevant_titles):
    """Returnerer listen af facit-titler, der rent faktisk blev fundet blandt de hentede chunks."""
    found = []
    for title in relevant_titles:
        title_lower = title.strip().lower()
        for chunk in retrieved_chunks:
            if title_lower in chunk.lower():
                found.append(title)
                break
    return found


def precision(retrieved_chunks, relevant_titles):
    if not retrieved_chunks:
        return 0.0
    found = get_relevant_found(retrieved_chunks, relevant_titles)
    return len(found) / len(retrieved_chunks)


def recall(retrieved_chunks, relevant_titles):
    if not relevant_titles:
        return 0.0
    found = get_relevant_found(retrieved_chunks, relevant_titles)
    return len(found) / len(relevant_titles)


def f1_score(precision_value, recall_value):
    if precision_value + recall_value == 0:
        return 0.0
    return 2 * (precision_value * recall_value) / (precision_value + recall_value)


def evaluate_retrieval(retrieved_chunks, relevant_titles):
    """Regner precision, recall og F1 ud på én gang og returnerer dem som et dict."""
    p = precision(retrieved_chunks, relevant_titles)
    r = recall(retrieved_chunks, relevant_titles)
    f1 = f1_score(p, r)
    return {"precision": p, "recall": r, "f1": f1}


def evaluate_query_result(result, relevant_titles):
    """
    Tager det dict, en query_experiment_X-funktion allerede returnerer (med
    nøglen "resultater" = de fundne chunks), regner precision/recall/F1 ud,
    printer dem, og lægger dem ind i dict'et under "metrics".

    Kaldestedet (run_pipeline.py) 
    """
    metrics = evaluate_retrieval(result["resultater"], relevant_titles)
    result["metrics"] = metrics
    print(f"Precision: {metrics['precision']:.2f}  Recall: {metrics['recall']:.2f}  F1: {metrics['f1']:.2f}")
    return result


# ---------------------------------------------------------------------------
# Id-baserede metrics.
#
# Titel-matchningen ovenfor tæller et chunk som relevant, hvis facit-titlen indgår
# som delstreng i teksten. Det giver massevis af falske positiver: titlen "Ed"
# matcher 75% af alle chunks, "Ran" matcher 20%. Funktionerne herunder matcher i
# stedet på filmens TMDB-id, som ligger i chunk-metadata (se build_rag.py).
#
# Alt regnes på UNIKKE film, ikke på chunks: en film der er delt i tre chunks
# tæller én gang, og to ens resultatsæt scorer ikke forskelligt bare fordi den ene
# films overview var længere.
# ---------------------------------------------------------------------------


def get_relevant_found_ids(retrieved_ids, relevant_id_sets):
    """Returnerer de facit-film (som id-mængder), der rent faktisk blev hentet."""
    unique_ids = set(retrieved_ids)

    found = []
    for id_set in relevant_id_sets:
        if unique_ids & id_set:
            found.append(id_set)

    return found


def precision_ids(retrieved_ids, relevant_id_sets):
    unique_ids = set(retrieved_ids)
    if not unique_ids:
        return 0.0
    found = get_relevant_found_ids(retrieved_ids, relevant_id_sets)
    return len(found) / len(unique_ids)


def recall_ids(retrieved_ids, relevant_id_sets):
    if not relevant_id_sets:
        return 0.0
    found = get_relevant_found_ids(retrieved_ids, relevant_id_sets)
    return len(found) / len(relevant_id_sets)


def evaluate_retrieval_ids(retrieved_ids, relevant_id_sets):
    p = precision_ids(retrieved_ids, relevant_id_sets)
    r = recall_ids(retrieved_ids, relevant_id_sets)
    f1 = f1_score(p, r)
    return {"precision": p, "recall": r, "f1": f1}


def evaluate_query_result_ids(result, relevant_id_sets):
    """Som evaluate_query_result, men matcher på result["movie_ids"] i stedet for titler."""
    metrics = evaluate_retrieval_ids(result["movie_ids"], relevant_id_sets)
    result["metrics"] = metrics
    print(f"Precision: {metrics['precision']:.2f}  Recall: {metrics['recall']:.2f}  F1: {metrics['f1']:.2f}")
    return result