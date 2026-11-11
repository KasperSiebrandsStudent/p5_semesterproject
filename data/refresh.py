"""Harvest both providers, validate, build and publish one complete daily release."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from pathlib import PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

from data.minio_store import MinioStore, sha256
from data.prepare_psm import prepare
from data.psm import read_catalogue
from retrieval.build_index import build
from data.collectors.ard_quality import validate_exceptions

TOOLS = Path(__file__).parent / 'collectors'


def normalize(root, as_of):
    root = Path(root).resolve()
    (root / 'normalized').mkdir(exist_ok=True)
    env = dict(os.environ, P5_REFRESH_ROOT=str(root))
    for name, args in [('normalize_input.py', []), ('normalize.py', ['--as-of', as_of])]:
        subprocess.run([sys.executable, str(TOOLS / name), *args], env=env, check=True)
    return root / 'normalized/katalog_normaliseret.jsonl'


def check_source_states(root):
    cat = json.loads((root / 'raw/3cat/search/katalog_fuldt_status.json').read_text())
    enrichment = json.loads((root / 'raw/3cat/search/katalog_beriget_status.json').read_text())
    ard = json.loads((root / 'raw/ard/progress.json').read_text())
    if not cat.get('traversal_completed') or cat.get('stop_reason'):
        raise ValueError('3Cat traversal incomplete; keeping previous release')
    if not enrichment.get('attempt_completed') or enrichment.get('stop_reason'):
        raise ValueError('3Cat enrichment incomplete; keeping previous release')
    if not ard.get('completed') or ard.get('stop_reason') or ard.get('failures'):
        raise ValueError('ARD traversal/details incomplete; keeping previous release')
    exceptions = validate_exceptions(root / 'raw/ard', ard)
    return {'3cat': cat, '3cat_enrichment': enrichment, 'ard': ard, 'ard_exceptions': exceptions}


def restore_capture(store, run, destination):
    if not re.fullmatch(r'\d{8}T\d{6}Z-[a-f0-9]{12}', run):
        raise ValueError('Invalid saved refresh run ID')
    prefix = f'refresh-runs/{run}/'
    report_file = destination / 'resumed_source_report.json'
    store.client.fget_object(store.bucket, prefix + 'report.json', str(report_file))
    previous = json.loads(report_file.read_text())
    started = datetime.fromisoformat(previous['started_at'])
    age = (datetime.now(timezone.utc) - started).total_seconds()
    if (previous.get('run') != run or previous.get('status') != 'failed'
            or not previous.get('partial_raw_archived') or not 0 <= age <= 86400):
        raise ValueError('Resume requires an archived failed capture less than 24 hours old')
    count = 0
    for item in store.client.list_objects(store.bucket, prefix=prefix + 'raw/', recursive=True):
        relative = PurePosixPath(item.object_name).relative_to(prefix)
        if '..' in relative.parts or relative.is_absolute() or len(relative.parts) < 3 or relative.parts[:2] not in (('raw','3cat'),('raw','ard')):
            raise ValueError('Invalid archived capture object path')
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        store.client.fget_object(store.bucket, item.object_name, str(target))
        count += 1
        if count % 500 == 0:
            print(f'Restored {count} archived source objects', flush=True)
    cat = json.loads((destination / 'raw/3cat/search/katalog_fuldt_status.json').read_text())
    enriched = json.loads((destination / 'raw/3cat/search/katalog_beriget_status.json').read_text())
    ard = json.loads((destination / 'raw/ard/progress.json').read_text())
    if (not cat.get('traversal_completed') or cat.get('stop_reason')
            or not enriched.get('attempt_completed') or enriched.get('stop_reason')
            or not ard.get('discovery_completed') or not ard.get('completed') or ard.get('stop_reason')):
        raise ValueError('Archived source traversal was not completed; start a fresh harvest')
    return {'run': run, 'objects_restored': count, 'original_started_at': previous['started_at'],
            'observation_timestamps_preserved': True}


def check_counts(previous, current, max_drop=0.2):
    for provider in ('3cat', 'ard'):
        if not current[provider] or current[provider] < previous[provider] * (1 - max_drop):
            raise ValueError(f'{provider} catalogue count fell beyond the configured threshold')


def refresh(work_root, resume_run=None):
    if os.getenv('P5_SOURCE_ACCESS_CONFIRMED') != 'true':
        raise ValueError('Explicit operator source-access confirmation required')
    os.environ['CATALOG_FORMAT'] = 'psm-jsonl'
    run = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid4().hex[:12]
    root = Path(work_root).resolve() / run
    root.mkdir(parents=True, exist_ok=False)
    store = MinioStore()
    report = {'run': run, 'status': 'running', 'phase': 'baseline',
              'started_at': datetime.now(timezone.utc).isoformat(), 'activated': False}
    report_path = root / 'report.json'

    def status(phase):
        report['phase'] = phase
        report_path.write_text(json.dumps(report, indent=2))
        print(json.dumps({'run': run, 'phase': phase}), flush=True)

    try:
        # Resolve the previously approved dataset, not merely yesterday's attempted harvest.
        try:
            pointer = root / 'previous.json'
            store.client.fget_object(store.bucket, 'releases/psm-daily/current.json', str(pointer))
            previous = json.loads(pointer.read_text())
            os.environ['MINIO_DATASET'] = previous['dataset']
        except Exception as error:
            from minio.error import S3Error
            if not isinstance(error, S3Error) or error.code not in ('NoSuchKey', 'NoSuchObject'):
                raise
        report['baseline_dataset'] = os.environ.get('MINIO_DATASET')
        baseline = store.download_dataset(root / 'baseline')
        previous_records = read_catalogue(baseline / 'catalogue.jsonl')
        previous_counts = {p: len(rows) for p, rows in previous_records.items()}
        cat = root / 'raw/3cat'
        env = dict(os.environ, P5_REFRESH_ROOT=str(root))

        def execute(name, *args):
            subprocess.run([sys.executable, str(TOOLS / name), *map(str, args)], env=env, check=True)

        if resume_run:
            status('restore_capture')
            report['resumed_capture'] = restore_capture(store, resume_run, root)
        else:
            (cat / 'inputs').mkdir(parents=True)
            shutil.copyfile(TOOLS / 'threecat_service_seed.xml', cat / 'inputs/pilot_dvbi_3cat.xml')
            status('harvest_3cat')
            execute('threecat.py')
        cat_status = json.loads((cat / 'search/katalog_fuldt_status.json').read_text())
        if not cat_status.get('traversal_completed') or cat_status.get('stop_reason'):
            raise ValueError('3Cat traversal did not complete')
        if not resume_run:
            status('enrich_3cat')
            execute('threecat_enrich.py')
        enriched = json.loads((cat / 'search/katalog_beriget_status.json').read_text())
        if not enriched.get('attempt_completed') or enriched.get('stop_reason'):
            raise ValueError('3Cat enrichment did not complete')
        status('harvest_ard')
        execute('ard.py', '--resume' if resume_run else '--out', root / 'raw/ard')
        states = check_source_states(root)
        exceptions = states['ard_exceptions']
        report['quality_status'] = 'approved_item_quarantine' if exceptions['quarantine'] else 'verified'
        report['ard_exceptions'] = exceptions
        report['sources'] = {
            '3cat': {'complete_within_configured_scope': True, 'whole_provider_coverage_verified': False,
                     'requests': states['3cat'].get('request_count')},
            'ard': {'complete_within_configured_scope': not bool(exceptions['quarantine']),
                    'accepted_under_explicit_policy': True, 'whole_provider_coverage_verified': False,
                    'requests': states['ard'].get('http_requests'),
                    'excluded_live': exceptions['excluded_live'],
                    'quarantined_details': len(exceptions['quarantine'])},
        }
        ard_rows = json.loads((root / 'raw/ard/katalog.json').read_text())
        (root / 'raw/ard/programmer.json').write_text(json.dumps([r['metadata'] for r in ard_rows
                                                               if r.get('detail_status') == 'verified']))
        status('normalize')
        as_of = datetime.now(timezone.utc).isoformat()
        catalogue = normalize(root, as_of)
        records = read_catalogue(catalogue)
        counts = {p: len(rows) for p, rows in records.items()}
        check_counts(previous_counts, counts)
        fields = ('title', 'description', 'categories', 'duration_s', 'audio_languages',
                  'subtitle_languages', 'age_min', 'programme_url', 'availability_status',
                  'available_from', 'available_to')
        changes = {}
        for provider in ('3cat', 'ard'):
            before = {r['id']: r for r in previous_records[provider]}
            after = {r['id']: r for r in records[provider]}
            common = before.keys() & after.keys()
            changes[provider] = {
                'added': len(after.keys() - before.keys()),
                'removed': len(before.keys() - after.keys()),
                'changed_content': sum(any(before[key].get(f) != after[key].get(f) for f in fields)
                                       for key in common),
                'field_coverage': {f: sum(r.get(f) is not None and r.get(f) != [] and r.get(f) != ''
                                          for r in after.values()) for f in fields},
                'latest_retrieved_at': max((r.get('retrieved_at') or '' for r in after.values()), default=''),
            }
        report['changes'] = changes
        report.update(counts=counts, previous_counts=previous_counts, availability_reference=as_of)

        status('archive_raw')
        archive_prefix = f'refresh-runs/{run}'
        for file in sorted((root / 'raw').rglob('*')):
            if file.is_file():
                store.client.fput_object(store.bucket, f'{archive_prefix}/{file.relative_to(root).as_posix()}', str(file))
        dataset = f'psm-3cat-ard-{run}'
        os.environ['MINIO_DATASET'] = dataset
        status('publish_dataset')
        output = root / 'dataset'
        prepare(catalogue, TOOLS / 'schema.json', output)
        store.publish_dataset(output)
        output = store.download_dataset(root / 'published-dataset-check', dataset=dataset)
        report['dataset_round_trip_verified'] = True
        os.environ.update(DATA_BACKEND='local', CATALOG_DIR=str(output), RETRIEVAL_DENSE='false')
        status('build_and_verify_indexes')
        indexes = build(root / 'indexes', publish=True, store=store)
        release = {'schema_version': 1, 'release': run, 'dataset': dataset,
                   'index_prefix': indexes['published_prefix'], 'mode': 'bm25', 'counts': counts,
                   'index_manifest_sha256': sha256(root / 'indexes/manifest.json'),
                   'catalogue_sha256': sha256(output / 'catalogue.jsonl'),
                   'raw_prefix': archive_prefix, 'git_commit': os.getenv('GIT_COMMIT'),
                   'quality_status': report['quality_status'], 'ard_exceptions': exceptions,
                   'created_at': datetime.now(timezone.utc).isoformat()}
        # One publisher, immutable objects first, active pointer last.
        store._put_json(f'releases/psm-daily/{run}.json', release)
        store._put_json('releases/psm-daily/current.json', release)
        report.update(status='passed', activated=True, release=release)
        status('complete')
        return report
    except Exception as error:
        report.update(status='failed', error=f'{type(error).__name__}: {error}')
        report_path.write_text(json.dumps(report, indent=2))
        raise
    finally:
        if report['status'] == 'failed':
            try:
                for file in sorted((root / 'raw').rglob('*')):
                    if file.is_file():
                        store.client.fput_object(store.bucket,
                            f'refresh-runs/{run}/{file.relative_to(root).as_posix()}', str(file))
                report['partial_raw_archived'] = True
            except Exception as archive_error:
                report['partial_raw_archive_error'] = str(archive_error)
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        report_path.write_text(json.dumps(report, indent=2))
        store._put_json(f'refresh-runs/{run}/report.json', report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work-root', type=Path, default=Path('artifacts/refresh'))
    parser.add_argument('--resume-run', help='Explicitly restore an archived completed capture, preserving actual observation times')
    parser.add_argument('--handoff-file', type=Path, help='Write this build-specific downstream release handoff after success')
    args = parser.parse_args()
    report = refresh(args.work_root, resume_run=args.resume_run)
    if args.handoff_file:
        args.handoff_file.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.handoff_file.with_suffix('.tmp')
        temporary.write_text(json.dumps({'source_release': report['run'], 'release': report['release']}, indent=2))
        temporary.replace(args.handoff_file)


if __name__ == '__main__':
    main()
