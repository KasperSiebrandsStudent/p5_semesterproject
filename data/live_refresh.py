"""Publish a separately verified live catalogue from one immutable approved capture."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from data.collectors.live_ard import normalize
from data.live import read_live_catalogue, utc, write_catalogue
from data.live_store import LiveStore
from data.minio_store import sha256
from retrieval.build_live_index import build
from retrieval.live_release import RUN, load_current


def restore_source(store, source_release, destination):
    if not RUN.fullmatch(source_release):
        raise ValueError('Invalid SOURCE_RELEASE')
    destination = Path(destination)
    def get(key, target):
        target.parent.mkdir(parents=True, exist_ok=True)
        store.client.fget_object(store.bucket, key, str(target))
        return target
    release_path = get(f'releases/psm-daily/{source_release}.json', destination / 'source-release.json')
    release = json.loads(release_path.read_text())
    prefix = f'refresh-runs/{source_release}'
    if release.get('release') != source_release or release.get('raw_prefix') != prefix:
        raise ValueError('Source release/raw prefix mismatch')
    report_path = get(prefix + '/report.json', destination / 'source-report.json')
    report = json.loads(report_path.read_text())
    if (report.get('status') != 'passed' or report.get('activated') is not True
            or report.get('run') != source_release or report.get('release') != release):
        raise ValueError('Source capture was not approved')
    ard = destination / 'raw/ard'
    for name in ('requests.jsonl', 'progress.json', 'katalog.json', 'excluded_live.json'):
        get(prefix + '/raw/ard/' + name, ard / name)
    progress = json.loads((ard / 'progress.json').read_text())
    exceptions = json.loads((ard / 'excluded_live.json').read_text())
    if progress.get('quarantined_details', 0):
        get(prefix + '/raw/ard/quarantine.json', ard / 'quarantine.json')
        quarantine = json.loads((ard / 'quarantine.json').read_text())
    else:
        quarantine = []
        (ard / 'quarantine.json').write_text('[]')
    ids = {item['source_id'] for item in exceptions}
    files = {item['source_file'] for item in exceptions + quarantine}
    for row in json.loads((ard / 'katalog.json').read_text()):
        if row['source_id'] in ids:
            files.update(o['source_file'] for o in row['observations'])
    for name in sorted(files):
        if not re.fullmatch(r'raw/\d{6}\.json', name):
            raise ValueError('Unsafe source response path')
        get(prefix + '/raw/ard/' + name, ard / name)
    return report


def check_channel_counts(previous, current):
    counts = lambda rows: Counter(r['source_psm'] for r in rows if r['live_kind'] == 'channel')
    before, after = counts(previous), counts(current)
    if not after or any(after[p] < n * 0.8 for p, n in before.items()):
        raise ValueError('Live channel count fell beyond the 20% review threshold')
    for provider in {r['source_psm'] for r in current}:
        if not after[provider]:
            raise ValueError('Expected nonempty channel catalogue for included live provider')


def refresh(work_root, source_release, *, store=None, historical_pilot=False):
    store = store or LiveStore()
    run = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid4().hex[:12]
    root = Path(work_root).resolve() / run
    root.mkdir(parents=True, exist_ok=False)
    report = dict(run=run, status='running', phase='restore_source', activated=False,
                  source_release=source_release, historical_pilot=historical_pilot,
                  started_at=datetime.now(timezone.utc).isoformat(), model_calls=0,
                  git_commit=os.getenv('GIT_COMMIT'),
                  provider_status={'ard': 'pending', '3cat': 'not_integrated_unverified_service_list_source'})
    def save(phase=None):
        if phase:
            report['phase'] = phase
            print(json.dumps({'run': run, 'phase': phase}), flush=True)
        (root / 'report.json').write_text(json.dumps(report, indent=2))
    save()
    try:
        source_report = restore_source(store, source_release, root)
        as_of = datetime.now(timezone.utc).isoformat()
        save('normalize')
        rows = normalize(root / 'raw/ard', as_of)
        ages = [(utc(as_of) - utc(r['retrieved_at'])).total_seconds() for r in rows]
        if min(ages) < -300 or (not historical_pilot and max(ages) > 36 * 3600):
            raise ValueError('Source observations are not within the 36-hour freshness policy')
        report.update(fresh_source_harvest_verified=not bool(source_report.get('resumed_capture')),
                      counts=dict(Counter(r['source_psm'] for r in rows)),
                      kinds=dict(Counter(r['live_kind'] for r in rows)),
                      eligible_count=sum(r['recommendation_eligible'] for r in rows),
                      oldest_retrieved_at=min(r['retrieved_at'] for r in rows),
                      newest_retrieved_at=max(r['retrieved_at'] for r in rows))
        report['provider_status']['ard'] = 'verified_within_source_capture_scope'
        previous = []
        if store._exists('releases/psm-live/current.json'):
            previous_path = root / 'previous-live.json'
            store.client.fget_object(store.bucket, 'releases/psm-live/current.json', str(previous_path))
            previous_release = json.loads(previous_path.read_text())
            if previous_release.get('kind') != 'psm-live-bm25' or not RUN.fullmatch(previous_release.get('release', '')):
                raise ValueError('Invalid previous live release')
            cat = store.download_dataset(root / 'previous', previous_release['dataset'])
            if sha256(cat / 'catalogue.jsonl') != previous_release.get('catalogue_sha256'):
                raise ValueError('Previous live catalogue checksum mismatch')
            previous = [r for values in read_live_catalogue(cat / 'catalogue.jsonl').values() for r in values]
        check_channel_counts(previous, rows)
        catalogue = write_catalogue(rows, root / 'dataset')
        evidence = dict(source_release=source_release, source_raw_prefix=f'refresh-runs/{source_release}',
                        source_release_sha256=sha256(root / 'source-release.json'),
                        source_report_sha256=sha256(root / 'source-report.json'),
                        files={str(p.relative_to(root)): sha256(p) for p in sorted((root / 'raw').rglob('*')) if p.is_file()})
        (root / 'evidence-manifest.json').write_text(json.dumps(evidence, indent=2))
        save('archive_evidence')
        for path in sorted((root / 'raw').rglob('*')) + [root / n for n in ('source-release.json', 'source-report.json', 'evidence-manifest.json')]:
            if path.is_file():
                store.client.fput_object(store.bucket, f'live-runs/{run}/{path.relative_to(root).as_posix()}', str(path))
        save('publish_dataset')
        dataset = f'psm-live-{run}'
        store.publish_dataset(catalogue, dataset)
        downloaded = store.download_dataset(root / 'downloaded', dataset)
        report['dataset_round_trip_verified'] = True
        save('build_indexes')
        manifest = build(downloaded, root / 'indexes')
        prefix = f'indexes-live/{run}'
        for file in ['manifest.json', *manifest['files']]:
            store.client.fput_object(store.bucket, prefix + '/' + file, str(root / 'indexes' / file))
        release = dict(schema_version=1, kind='psm-live-bm25', release=run, dataset=dataset,
                       index_prefix=prefix, raw_prefix=f'live-runs/{run}', source_release=source_release,
                       counts=report['counts'], included_providers=sorted(report['counts']),
                       provider_status=report['provider_status'],
                       historical_pilot=historical_pilot,
                       git_commit=os.getenv('GIT_COMMIT'),
                       fresh_source_harvest_verified=report['fresh_source_harvest_verified'],
                       created_at=as_of, catalogue_sha256=sha256(downloaded / 'catalogue.jsonl'),
                       index_manifest_sha256=sha256(root / 'indexes/manifest.json'),
                       evidence_manifest_sha256=sha256(root / 'evidence-manifest.json'))
        store._put_json(f'releases/psm-live/{run}.json', release)
        save('verify_published_candidate')
        _, verified_indexes, verified_release = load_current(store, root / 'roundtrip', release_id=run)
        from eval.live_controls import check
        controls = check(verified_indexes, verified_release, as_of)
        (root / 'controls.json').write_text(json.dumps(controls, ensure_ascii=False, indent=2))
        if controls['status'] != 'passed':
            raise ValueError('Live search acceptance checks failed')
        report['index_round_trip_verified'] = True
        store.client.fput_object(store.bucket, f'live-runs/{run}/controls.json', str(root / 'controls.json'))
        # One publisher: candidate verified first, active pointer is the final publication.
        store._put_json('releases/psm-live/current.json', release)
        report.update(status='passed', activated=True, release=release)
        save('complete')
    except Exception as error:
        report.update(status='failed', error=f'{type(error).__name__}: {error}')
        raise
    finally:
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        save()
        try:
            store._put_json(f'live-runs/{run}/report.json', report)
        except Exception as archive_error:
            report['report_archive_error'] = str(archive_error)
            save()
            if not report['activated']:
                print('Failed live run report could not be archived; local Jenkins artifact retained', flush=True)
            else:
                print('Live release is active; report upload failed, local Jenkins artifact retained', flush=True)
    return report


def rollback(work_root, release_id, store=None):
    store = store or LiveStore()
    _, _, release = load_current(store, Path(work_root) / 'rollback-check', release_id=release_id)
    store._put_json('releases/psm-live/current.json', release)
    return {'status': 'passed', 'action': 'rollback', 'release': release_id}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--source-release')
    action.add_argument('--rollback-release')
    parser.add_argument('--work-root', type=Path, default=Path('artifacts/live'))
    parser.add_argument('--historical-pilot', action='store_true')
    args = parser.parse_args()
    result = (rollback(args.work_root, args.rollback_release) if args.rollback_release
              else refresh(args.work_root, args.source_release, historical_pilot=args.historical_pilot))
    print(json.dumps({'status': result['status'], 'release': result.get('run', result.get('release'))}))


if __name__ == '__main__':
    main()
