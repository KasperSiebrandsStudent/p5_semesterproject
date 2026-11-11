"""Interactive terminal access to the existing PSM query pipeline."""
import argparse
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--daily', action='store_true', help='Use the approved daily MinIO release instead of the local historical baseline')
    parser.add_argument('--check', action='store_true', help='Check catalogue and installed models without generating an answer')
    parser.add_argument('--question', help='Run one question and exit')
    args = parser.parse_args()
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    os.environ.update(CATALOG_FORMAT='psm-jsonl', RETRIEVAL_DENSE='false', DECISION_MODEL='functiongemma')
    if args.daily:
        if not all(os.getenv(key) for key in ('MINIO_ACCESS_KEY', 'MINIO_SECRET_KEY')):
            parser.error('Daily mode needs MINIO_ACCESS_KEY and MINIO_SECRET_KEY in your local .env; do not paste them into chat.')
        os.environ.update(DATA_BACKEND='minio', MINIO_RELEASE='psm-daily')
    else:
        os.environ.update(DATA_BACKEND='local', MINIO_RELEASE='', CATALOG_DIR=str(ROOT / 'data/psm'))
    # Initialise only after selecting the PSM contract: router tools depend on it at import.
    from retrieval.bm25 import BM25Search
    from retrieval.catalogue_search import CatalogueSearch
    from models.decision import DecisionModel, FUNCTIONGEMMA_MODEL
    from models.llm import MODEL, client
    import orchestrator
    search = BM25Search()
    if search.release:
        print(f'Data: approved daily release {search.release["release"]}')
    else:
        references = sorted({row.get('availability_evaluated_at') or 'unknown'
                             for rows in search.programmes.values() for row in rows})
        print(f'Data: LOCAL HISTORICAL BASELINE; metadata reference {", ".join(references)}')
    print('Programmes: ' + ', '.join(f'{name}: {len(index.movies)}' for name, index in search.indexes.items()))
    models = {item['model'] for item in client.list()['models']}
    missing = {MODEL, FUNCTIONGEMMA_MODEL} - models
    if missing:
        raise RuntimeError(f'Models unavailable: {sorted(missing)}. Ask the model operator to prepare them.')
    print(f'Models available: {FUNCTIONGEMMA_MODEL}, {MODEL}. Retrieval: BM25.')
    if args.check:
        print('Ready. No generation calls made.')
        return
    router = DecisionModel()
    # live channels and events come from the daily live release
    catalogue = CatalogueSearch(vod=search, enable_live=args.daily)
    orchestrator.PRINT_SEARCH = False
    print('Ask in Danish or English. Type exit to finish. Each question is independent.')
    print('Example: Find programmer fra ARD med tysk lyd på højst 30 minutter.')
    while True:
        try:
            query = args.question if args.question is not None else input('\nDu: ').strip()
            if query.casefold() in {'exit', 'quit', 'afslut'}:
                return
            if not query:
                continue
            trace = orchestrator.answer_query(query, catalogue, router)
            trace.save()
            trace.print_timing_summary()
            if args.question is not None:
                return
        except (EOFError, KeyboardInterrupt):
            print('\nChat closed.')
            return


if __name__ == '__main__':
    main()
