"""Runs the questions from the chat page through the orchestrator graph.

The models and the indexes are loaded once when the server starts. Two
questions can run concurrently, and each page polls its own question state.
"""
import sqlite3
import threading
from uuid import uuid4

from config import load_yaml
from eval.dashboard import dashboard_data, save_evaluation
from eval.executions import STEP_FIELDS, save_execution, snapshot, stage_badges
from eval.metrics import evaluate_rankings
from eval.tracing import Trace
from models.decision import load_decision_model
from models.generation import start_llm
from models.llm import MODEL as ANSWER_MODEL
from models.catalogue_presentation import release_year, title_presentation
from orchestrator.graph import build_graph
from retrieval.bm25 import BM25Search

# what the flowchart shows from each step of the trace (ui/static/app.js)
SHOWN = ('error_code', 'error_message', 'route', 'results_per_source', 'merged', 'context_length', 'answer', 'cited', 'invalid', 'filter_funnel',
         'filter_view', 'search_results', 'decision_before', 'decision_after', 'live_guide_results',
         'plan', 'below_relevance', 'merge_floor')


class Jobs:
    def __init__(self):
        start_llm()
        self.retriever = BM25Search()
        decision_model = load_decision_model()
        self.models = {'route': decision_model.model, 'answer': ANSWER_MODEL}
        self.graph = build_graph(self.retriever, decision_model)
        # Live TV: keep the programme guides fresh in the background
        from data.psm.live import GUIDE
        GUIDE.start()
        self.jobs = {}
        self.jobs_lock = threading.Lock()
        self.busy = threading.BoundedSemaphore(2)
        self.evaluation_runs = {}
        self.evaluation_lock = threading.Lock()

    def _store_evaluation(self, query, source, rankings, top_k, execution_id):
        documents = {
            item["uid"]: item
            for rows in rankings.values()
            for item in rows
        }
        ranked_ids = {
            method: [item["uid"] for item in rows]
            for method, rows in rankings.items()
        }
        evaluation_id = uuid4().hex
        with self.evaluation_lock:
            self.evaluation_runs[evaluation_id] = {
                "query": query,
                "source": source,
                "rankings": ranked_ids,
                "documents": documents,
                "execution_id": execution_id,
            }
            while len(self.evaluation_runs) > 50:
                self.evaluation_runs.pop(next(iter(self.evaluation_runs)))
        return {
            "id": evaluation_id,
            "query": query,
            "source": source,
            "k": top_k,
            "rankings": rankings,
        }

    def evaluation_save(self, evaluation_id, judgments):
        with self.evaluation_lock:
            run = self.evaluation_runs.get(str(evaluation_id))
        if run is None:
            raise ValueError("That evaluation search expired. Search again before saving.")
        if not run["documents"]:
            raise ValueError("That query found no results to judge.")
        if not isinstance(judgments, dict):
            raise ValueError("Relevance judgments must be an object of programme IDs and grades.")
        expected = set(run["documents"])
        if set(judgments) != expected:
            raise ValueError("Give a relevance grade for every retrieved programme.")
        grades = {}
        for uid, grade in judgments.items():
            if isinstance(grade, bool) or not isinstance(grade, int) or grade not in range(4):
                raise ValueError("Relevance grades must be integers from 0 to 3.")
            grades[uid] = grade

        top_k = int(load_yaml("eval.yaml").get("dcg_k", 10))
        metrics = evaluate_rankings(run["rankings"], grades, k=top_k)
        row = save_evaluation(run["query"], run["source"], run["rankings"], grades, metrics,
                              execution_id=run["execution_id"])
        with self.evaluation_lock:
            self.evaluation_runs.pop(str(evaluation_id), None)
        return {"metrics": row["metrics"], "dashboard": dashboard_data()}

    def start(self, question, history=None, history_summary='', viewer_country=None, response_language=None):
        """Start a question in the background, or return None if all slots are in use."""
        if not self.busy.acquire(blocking=False):
            return None
        identifier = uuid4().hex
        try:
            # Search details in the history become part of the corresponding reply.
            history = [(turn[0], turn[1] + (f'\n\n{turn[2]}' if len(turn) > 2 and turn[2] else ''))
                       for turn in history or []]
            job = {'trace': Trace(question), 'history': history, 'history_summary': history_summary,
                   'viewer_country': viewer_country, 'response_language': response_language,
                   'state': None, 'error': None}
            with self.jobs_lock:
                self.jobs[identifier] = job
                if len(self.jobs) > 50:
                    oldest_finished = next((key for key, existing in self.jobs.items() if existing.get('finished')), None)
                    if oldest_finished is not None:
                        self.jobs.pop(oldest_finished)
                try:
                    threading.Thread(target=self.run, args=(identifier,), daemon=True).start()
                except Exception:
                    self.jobs.pop(identifier)
                    raise
        except Exception:
            self.busy.release()
            raise
        return identifier

    def run(self, identifier):
        job = self.jobs[identifier]
        try:
            with job['trace'].capture():
                job['state'] = self.graph.invoke({
                    'query': job['trace'].record['query'], 'trace': job['trace'], 'history': job['history'],
                    'history_summary': job['history_summary'],
                    'viewer_country': job.get('viewer_country'),
                    'response_language': job.get('response_language'),
                })
                state = job['state']
                if (state.get('route') or {}).get('tool') == 'search_db':
                    job['trace'].add(filter_audit=context_filter_audit(state),
                                     cited_filter_audit=cited_filter_audit(state))
        except Exception as error:
            from models.output_errors import record_failure
            record_failure(job['trace'], error)
            job['state'] = getattr(job['trace'], 'state', None)
            print(f'The question failed: {error!r}', flush=True)
            job['error'] = 'The question could not be answered. See the server log.'
        finally:
            try:
                job['trace'].finish()
                save_execution(identifier, self.execution(identifier))
            except (OSError, ValueError, sqlite3.Error) as error:
                print(f'Could not save execution: {error!r}', flush=True)
            finally:
                job.pop('history', None)
                job.pop('history_summary', None)
                job['finished'] = True
                self.busy.release()

    def execution(self, identifier):
        job = self.jobs.get(identifier)
        if job is None:
            return None
        record = job['trace'].record
        timing = record['timing']
        status = ('error' if job['error'] and timing else 'complete' if timing else 'running')
        elapsed = timing['total_seconds'] if timing else job['trace'].elapsed()
        return snapshot(record['query'], steps(record, fields=STEP_FIELDS), status, elapsed,
                        operations=[dict(event) for event in record.get('operations', [])],
                        error=job['error'], recorded=True)

    def get(self, identifier):
        job = self.jobs.get(identifier)
        if job is None:
            return None
        record = job['trace'].record
        elapsed = round(job['trace'].elapsed(), 2)
        state = {'status': 'running', 'elapsed': elapsed, 'steps': steps(record), 'models': self.models}
        if not record['timing'] and record['steps']:
            state['active_seconds'] = max(0, elapsed - record['steps'][-1]['start'])
        ranking_data = next((step['data'].get('retrieval_rankings') for step in record['steps']
                             if step['data'].get('retrieval_rankings')), None)
        if ranking_data:
            if 'evaluation' not in job:
                route_data = next((step['data'].get('route') for step in record['steps']
                                   if step['data'].get('route')), {}) or {}
                source = (route_data.get('filters') or {}).get('source')
                top_k = int(load_yaml('eval.yaml').get('dcg_k', 10))
                job['evaluation'] = self._store_evaluation(
                    record['query'], source, ranking_data, top_k, identifier,
                )
            if not job.get('evaluation_delivered'):
                state['evaluation'] = job['evaluation']
                job['evaluation_delivered'] = True
        if job.get('finished') and job['error']:
            state.update(status='error', error=job['error'])
        elif job.get('finished'):
            state.update(status='complete', result=result(job['state'], record))
        elif record.get('streamed_answer'):
            state['result'] = {'answer': record['streamed_answer'], 'programmes': [],
                               'response_language': job.get('response_language')}
        state['thoughts'] = thoughts(record)
        state['stages'] = stage_badges(state['steps'], state['status'], state.pop('active_seconds', None))
        return state


def thoughts(record):
    """What the pipeline did so far, in plain words, for the "thoughts" above the answer.

    Each line is built from data a step recorded, so it says what happened, not
    what a model claims happened. Lines appear as the steps finish.
    """
    from retrieval.explain import BROADCASTERS, constraints, weighing

    def data(key, kind=None):
        values = [step['data'][key] for step in record['steps'] if key in step['data']]
        values = [value for value in values if kind is None or isinstance(value, kind)]
        return values[-1] if values else None

    def names(items):
        items = [str(item) for item in items if item]
        return ' and '.join([', '.join(items[:-1]), items[-1]] if len(items) > 1 else items)

    def programmes(n):
        return f'{n} programme{"s" if n != 1 else ""}'

    lines = []
    route = data('route', dict)
    if route is None:
        return lines
    if route.get('tool') == 'llm_answer':
        lines.append({'kind': 'understood', 'text': 'This is a general question, so I answered it myself '
                                                    'without searching the programme catalogues'})
        return lines
    words = search_words(route)
    asked = [item['wanted'] for item in constraints(route.get('filters'))]
    if route.get('programme_title'):
        understood = f'You asked about one specific programme: "{route["programme_title"]}"'
    elif words:
        understood = f'I understood that you are looking for "{words}"'
    else:
        understood = 'You gave no topic, so I will look at everything that fits your wishes'
    lines.append({'kind': 'understood', 'text': understood + (', with these wishes:' if asked else ''),
                  'chips': asked})

    plan = data('plan', dict)
    if plan:
        where = names(BROADCASTERS.get(str(p).casefold(), p) for p in plan.get('providers') or [])
        methods = set(plan.get('methods') or [])
        where = where or 'the catalogues'
        if {'Catalogue title lookup', 'Guide title lookup'} & methods:
            text = f'I looked the title up in {where} and in the TV guide'
        elif methods == {'Programme guide'}:
            text = f'I looked in the TV guide of {where}'
        elif 'BM25' in methods and 'Dense retrieval' in methods:
            text = (f'I searched {where} in two ways: for your exact words, and for programmes '
                    'about the same thing in other words')
        elif 'BM25' in methods:
            text = f'I searched {where} for your exact words'
        else:
            text = f'I went through {where} using your wishes'
        if 'Programme guide' in methods and methods != {'Programme guide'}:
            text += ', and checked the TV guide too'
        lines.append({'kind': 'searched', 'text': text})

    funnel = data('filter_funnel', dict)
    if funnel and funnel.get('steps'):
        stop = [step['wanted'] for step in funnel['steps'] if step.get('field') != 'source']
        if stop:
            lines.append({'kind': 'filtered', 'text': f'I kept only programmes with {names(stop)}: '
                          f'{funnel["matched"]} of {funnel["total"]} fit'})

    merged = data('merged', list)
    if merged is not None:
        counts = weighing(merged, data('branch_ranks', dict))
        def say(n, one, many):
            return f'{n} {one if n == 1 else many}' if n else ''
        parts = [say(counts['both'], 'contains your words and is about your topic',
                     'contain your words and are about your topic'),
                 say(counts['words'], 'contains your words', 'contain your words'),
                 say(counts['meaning'], 'is about your topic but uses other words',
                     'are about your topic but use other words')]
        parts = [part for part in parts if part]
        text = f'I picked the {programmes(len(merged))} that fit best'
        if parts and words:
            text += ': ' + names(parts)
        below = len(data('below_relevance', list) or [])
        if below:
            text += f'. I left out {below} more that {"was" if below == 1 else "were"} too far from what you asked'
        lines.append({'kind': 'weighed', 'text': text})

    titles = [step.get('title') or step.get('label') for step in record['steps']]  # recorded steps say label
    if 'Write answer' in titles and merged is not None:
        lines.append({'kind': 'answer', 'text': f'I am writing an answer about {"that programme" if len(merged) == 1 else "those " + programmes(len(merged))}'})
    cited = data('cited', list)
    if 'Check citations' in titles and cited is not None:
        invalid = data('invalid', list) or []
        lines.append({'kind': 'checked', 'text': (
            f'I double-checked that {"the programme" if len(cited) == 1 else "all " + programmes(len(cited))} '
            'I mention really came from the search') if not invalid else (
            f'I double-checked the programmes I mention: {len(invalid)} did not come from the search, so be careful with it')})
    return lines


def steps(record, fields=SHOWN):
    """The trace steps with their time and data. The last one runs until the trace is done."""
    rows = []
    timing = record['timing']
    recorded_steps = list(record['steps'])
    for i, step in enumerate(recorded_steps):
        if i + 1 < len(recorded_steps):
            seconds = recorded_steps[i + 1]['start'] - step['start']
        elif timing:
            seconds = timing['total_seconds'] - step['start']
        else:
            seconds = None
        rows.append({'label': step['title'], 'seconds': None if seconds is None else round(seconds, 2),
                     'data': {key: step['data'][key] for key in fields if key in step['data']}})
    return rows


def search_words(route):
    """The words the search used: the free text and the searched fields (title, description, ...)."""
    from retrieval.explain import SEARCH_FIELDS

    filters = (route or {}).get('filters') or {}
    parts = [(route or {}).get('programme_title'), (route or {}).get('query')]
    parts += [filters[field] for field in ('title', 'description', 'keywords', 'genres')
              if field in SEARCH_FIELDS and filters.get(field)]
    return ' '.join(dict.fromkeys(str(part).strip() for part in parts if part and str(part).strip()))


def explanation(route, programmes_found, funnel=None, searched=None):
    """How the answer was found, in data the page turns into sentences (retrieval/explain.py)."""
    from retrieval.explain import constraints

    route = route or {}
    filters = route.get('filters') or {}
    if route.get('tool') == 'llm_answer':
        return {'tool': 'llm_answer'}
    return {
        'tool': 'search_db',
        'text': search_words(route),
        'title_lookup': bool(route.get('programme_title')),
        'searched': searched or [],
        'source': filters.get('source'),
        'constraints': [item for item in constraints(filters) if item['field'] != 'source'],
        'live': 'live' in filters,
        'mode': route.get('mode'),
        'funnel': funnel,
        'found': programmes_found,
    }


def trace_data(record, key):
    """The last value a trace step recorded for this key, so the last search when it searched again."""
    return next((step['data'][key] for step in reversed(record['steps']) if key in step['data']), None)


def result(state, record):
    """The answer and the programmes it cites, for the chat message."""
    from data.psm.live import live_watch_url
    from retrieval.explain import checks, matched_words, why
    from retrieval.fusion import title_matches_query

    route = state.get('route') or {}
    filters = route.get('filters') or {}
    ranks = trace_data(record, 'branch_ranks') or {}
    query = state.get('keywords') or state.get('query')
    cited = (state.get('report') or {}).get('cited', [])
    words = search_words(route)
    programmes = []
    for entry in state.get('entries') or []:
        movie = entry['movie']
        if movie['uid'] in cited:
            programmes.append({'uid': movie['uid'], **title_presentation(movie, state.get('response_language')),
                               'source': movie['uid'].split(':')[0],
                               'description': movie.get('description'), 'duration': movie.get('duration'),
                               'audio_languages': movie.get('audio_languages'),
                               'year': release_year(movie) or '', 'url': movie.get('programme_url'),
                               'channel': movie.get('channel'), 'live_url': live_watch_url(movie),
                               'live': bool(movie.get('live')),
                               'age_rating': movie.get('age_rating'),
                               'subtitle_languages': movie.get('subtitle_languages'),
                               'subtitles_available': movie.get('subtitles_available'),
                               'available_from': movie.get('available_from'),
                               'available_until': movie.get('available_until'),
                               'publication_region': movie.get('publication_region'),
                               'viewer_country': state.get('viewer_country'),
                               'availability_status': movie.get('availability_status', 'unknown'),
                               'weaker_match': bool(movie.get('weaker_match')),
                               'start_time': movie.get('start_time'), 'end_time': movie.get('end_time'),
                               'running_state': movie.get('running_state'),
                               'season_number': movie.get('season_number'), 'episode_number': movie.get('episode_number'),
                               'metadata_missing': movie.get('metadata_missing', []),
                               'checks': [item for item in checks(movie, filters) if item['field'] != 'source'],
                               'why': why(movie['uid'], ranks, title_matches_query(movie, query), movie.get('live'),
                                          searched_words=bool(words), words=matched_words(movie, words),
                                          cosine=entry.get('cosine'))})
    plan = trace_data(record, 'plan') or {}
    similarity = {hit['uid']: hit['score'] for hit in state.get('semantic_scores') or [] if 'uid' in hit}
    for programme in programmes:
        programme['similarity'] = similarity.get(programme['uid'])
    output = {'answer': state.get('answer'), 'programmes': programmes,
              'explanation': explanation(route, len(state.get('entries') or []),
                                         state.get('filter_funnel'), plan.get('providers')),
              'metrics': run_metrics(state, record, route, filters),
              'story': story(state, record, route, ranks, plan),
              'history_summary': state.get('history_summary', ''),
              'response_language': state.get('response_language'),
              'total_seconds': record['timing']['total_seconds']}
    output['details'] = search_details(output, trace_data(record, 'merged'))
    return output


from orchestrator.state import MAX_SEARCH_DETAILS_CHARS as DETAILS_LIMIT  # ui/server.py accepts this much per turn


def search_details(result, merged=None):
    """How an answer's programmes were found, as text for the conversation history.

    The chat page sends this back with each earlier turn, so a later question
    such as "why is number 3 not first?" goes to the direct answer with the
    facts of that search: the order the user saw, each programme's place in
    the two searches, the filters and what they removed. Nothing here is
    written by a model. None for an answer that did not search.
    """
    ex = result.get('explanation') or {}
    if ex.get('tool') != 'search_db':
        return None
    story = result.get('story') or {}
    search, sort = story.get('search') or {}, story.get('sort') or {}
    fused = {row.get('uid'): row for row in merged or []}
    lines = ['[Search details for this answer, recorded by the search pipeline. '
             'Use them to explain how these results were found and ordered.]']

    where = ', '.join(search.get('sources') or ex.get('searched') or []) or 'all broadcasters'
    if search.get('title'):
        lines.append(f'Looked up the title "{search["title"]}" in {where}.')
    elif ex.get('text'):
        lines.append(f'Searched {where} for "{ex["text"]}" in two ways: exact-word search (BM25: the words '
                     'in title, description, genre, cast; the title counts most) and meaning search '
                     '(BGE-M3 embeddings: programmes about the same thing, also in other words or languages).')
        lines.append('Order: a programme whose title is in the question comes first. The rest are ordered by '
                     'a combined score: its rank in its broadcaster\'s fused list of the two searches plus its '
                     'rank by meaning similarity to the question across all broadcasters. A programme high in '
                     'both searches beats one that is high in only one. The search ranks below count within the '
                     'programme\'s own broadcaster, so two broadcasters can each have a #1.')
    else:
        lines.append(f'No search words: listed programmes of {where} that meet the filters, in catalogue order.')

    funnel = ex.get('funnel') or {}
    asked = [c['wanted'] for c in ex.get('constraints') or []]
    if asked:
        text = f'Filters from the question: {", ".join(asked)}.'
        if funnel.get('total'):
            text += f' Of {funnel["total"]} programmes, {funnel["matched"]} met all of them'
            relax = sorted((r for r in funnel.get('relax') or [] if r.get('would_match')),
                           key=lambda r: -r['would_match'])
            text += (f'; without "{relax[0]["wanted"]}", {relax[0]["would_match"]} more would match.'
                     if relax else '.')
        lines.append(text)
    else:
        lines.append('No filters (language, length, broadcaster, age) were asked for.')

    def place(uid, own, why=None):
        bits = []
        why = why or {}
        if why.get('title_match'):
            bits.append('title is in the question')
        bits.append(f'exact-word search #{own["bm25"]}' if own.get('bm25') else 'not in the exact-word top list')
        bits.append(f'meaning search #{own["dense"]}' if own.get('dense') else 'not in the meaning top list')
        for match in why.get('words') or []:
            bits.append(f'contains {", ".join(match["words"])} in the {match["label"]}')
        info = fused.get(uid) or {}
        if info.get('cosine') is not None:
            bits.append(f'meaning similarity to the question {info["cosine"]:.2f}')
        if info.get('rank_in_source'):
            bits.append(f'#{info["rank_in_source"]} in its broadcaster\'s list')
        return '; '.join(bits)

    rows = {row.get('uid'): row for row in sort.get('rows') or []}
    shown = result.get('programmes') or []
    if shown:
        lines.append('Shown to the user as numbered cards, in this order:')
        for i, programme in enumerate(shown, start=1):
            own = rows.get(programme['uid']) or programme.get('why') or {}
            lines.append(f'{i}. {programme["title"]} ({programme.get("source") or "?"}): '
                         f'{place(programme["uid"], own, programme.get("why"))}')
    others = [row for row in sort.get('rows') or [] if row.get('uid') not in {p['uid'] for p in shown}]
    if others:
        lines.append('Also found and given to the answer, but not mentioned in it:')
        lines += [f'- {row["title"]} ({row.get("source") or "?"}): {place(row["uid"], row)}' for row in others]
    removed = [row for row in (story.get('filter') or {}).get('before') or [] if not row.get('kept')]
    if removed:
        lines.append('Removed by the filters although they matched the words well:')
        lines += [f'- {row["title"]}: ' + ', '.join(f'not {f["wanted"]}' + (f' (it is {f["actual"]})' if f.get('actual') else '')
                                                   for f in row.get('fails') or []) for row in removed[:5]]
    dropped = sort.get('dropped') or []
    if dropped:
        lines.append('Close misses that did not make the list:')
        lines += [f'- {row["title"]} ({row.get("source") or "?"}): {place(row["uid"], row)}' for row in dropped]

    text = '\n'.join(lines)
    return text if len(text) <= DETAILS_LIMIT else text[:DETAILS_LIMIT - 1] + '…'


def filter_audit_for_records(state, records, scope):
    from eval.filter_audit import evaluate_filters
    from retrieval.explain import SEARCH_FIELDS

    filters = (state.get('route') or {}).get('filters') or {}
    metadata_filters = {key: value for key, value in filters.items() if key not in SEARCH_FIELDS}
    audit = evaluate_filters(records, metadata_filters, scope=scope)
    for section in ('applied', 'expected'):
        audit[section].pop('rows', None)
    return audit


def context_filter_audit(state):
    return filter_audit_for_records(state, [entry['movie'] for entry in state.get('entries') or []], 'llm_context')


def cited_filter_audit(state):
    cited = set((state.get('report') or {}).get('cited') or [])
    return filter_audit_for_records(state, [entry['movie'] for entry in state.get('entries') or []
                                          if entry['movie'].get('uid') in cited], 'cited_programmes')


def run_metrics(state, record, route, filters):
    """The numbers shown with an answer: time, tokens, model calls, similarity and the answer checks."""
    from eval.executions import STEP_FIELDS, snapshot
    from eval.metrics import mean
    from retrieval.explain import answer_metrics

    m = snapshot(record['query'], steps(record, fields=STEP_FIELDS), 'complete', record['timing']['total_seconds'],
                 operations=[dict(event) for event in record.get('operations', [])], recorded=True)['metrics']
    calls = [event for event in record.get('operations', []) if event.get('kind') == 'call']
    result = {
        'seconds': m.get('seconds'), 'search_seconds': m.get('search_seconds'),
        'generation_seconds': m.get('generation_seconds'),
        'input_tokens': m.get('input_tokens'), 'cached_input_tokens': m.get('cached_input_tokens'),
        'output_tokens': m.get('output_tokens'), 'total_tokens': m.get('total_tokens'),
        'calls': len(calls), 'models': sorted({event.get('model') for event in calls if event.get('model')}),
        'question_answer': mean(m['similarity']['query_answer']) if m.get('similarity') else None,
        'answer_programmes': mean(m['similarity']['answer_result']) if m.get('similarity') else None,
    }
    if route.get('tool') != 'llm_answer':
        result['filter_audit'] = trace_data(record, 'filter_audit') or context_filter_audit(state)
        result['cited_filter_audit'] = trace_data(record, 'cited_filter_audit') or cited_filter_audit(state)
        result.update(answer_metrics(state.get('answer') or '',
                                     [entry['movie'] for entry in state.get('entries') or []], filters))
    return result


def story(state, record, route, ranks, plan):
    """What each step of the inspector shows: what was searched, filtered and sorted."""
    from retrieval.explain import sort_view

    if route.get('tool') == 'llm_answer':
        return None
    searches = [event for event in record.get('operations', []) if event.get('kind') == 'search']
    return {
        'search': {
            'text': next((event.get('query') for event in reversed(searches) if event.get('query')), '') or route.get('query') or '',
            'sources': plan.get('providers') or sorted({event.get('provider') for event in searches if event.get('provider')}),
            # meaning search without words finds nothing, so it is not shown as a method
            'methods': list(dict.fromkeys(event['name'] for event in searches
                                          if event.get('query') or event['name'] != 'Dense retrieval')),
            'live': (route.get('filters') or {}).get('live'),
            'title': route.get('programme_title'),
        },
        'filter': trace_data(record, 'filter_view'),
        'sort': sort_view(state.get('entries'), ranks, (state.get('report') or {}).get('cited'),
                          trace_data(record, 'fusion_weights'), trace_data(record, 'mode')),
    }
