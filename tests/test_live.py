"""Live metadata, integrity and typed search checks, without model generation."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from data.live import record, state_at, validate_records, write_catalogue, read_live_catalogue
from data.live_store import LiveStore
from data.minio_store import sha256
from data.collectors.ard_quality import live_exclusion
from data.collectors.live_ard import normalize
from data.collectors.live_threecat import normalize as normalize_threecat
from data import live_refresh
from retrieval.build_live_index import build, load_indexes
from retrieval.catalogue_search import CatalogueSearch, InvalidSearch, format_results, request_to_filled
from retrieval.live_release import load_current
from test_minio_integration import ObjectStore

NOW = datetime.now(timezone.utc).isoformat()
RUN = '20261111T072642Z-97977bf99546'


def example(kind='channel', identifier='one'):
    row = record('ard', 'mediathek', identifier, kind, 'Forest news ' + identifier,
                 'https://example.invalid/item/' + identifier, NOW, NOW)
    row['provenance'] = [dict(file='raw/ard/raw/000001.json', url=row['source_url'],
                              retrieved_at=NOW, sha256='a' * 64, role='test_fixture')]
    return row


def capture(root, kind='channel'):
    root.mkdir(parents=True)
    (root / 'raw').mkdir()
    widget = dict(type='player_live', id='one', title='Forest news', synopsis='A live news channel',
                  publicationService={'id': 'service', 'name': 'Test service'},
                  mediaCollection={'embedded': {'meta': {}, 'streams': []}}, broadcastedOn='2026-11-11T16:00:00Z')
    detail = dict(coreAssetType='PERMANENT_LIVESTREAM' if kind == 'channel' else 'EVENT_LIVESTREAM', widgets=[widget])
    (root / 'raw/000001.json').write_text(json.dumps({'teasers': []}))
    (root / 'raw/000002.json').write_text(json.dumps(detail))
    logs = [dict(file=f'raw/{n:06d}.json', url='https://api.ardmediathek.de/item/' + ('one' if n == 2 else 'discovery'),
                 fetched_at=NOW, status=200, kind='programme' if n == 2 else 'category',
                 bytes=(root / f'raw/{n:06d}.json').stat().st_size, sha256=sha256(root / f'raw/{n:06d}.json')) for n in (1, 2)]
    (root / 'requests.jsonl').write_text('\n'.join(json.dumps(r) for r in logs))
    (root / 'progress.json').write_text(json.dumps(dict(completed=True, discovery_completed=True, failures=0, excluded_live=1)))
    (root / 'katalog.json').write_text(json.dumps([dict(source_id='one', detail_status='excluded_live', observations=[
        {'source_file': 'raw/000001.json', 'category': 'Nature'}])]))
    (root / 'excluded_live.json').write_text(json.dumps([live_exclusion(detail, 'one', 'raw/000002.json')]))
    (root / 'quarantine.json').write_text('[]')
    return detail


def store_with_source(tmp_path):
    source = tmp_path / 'source'
    capture(source)
    store = LiveStore.__new__(LiveStore)
    store.bucket, store.client = 'ebu', ObjectStore()
    release = dict(release=RUN, raw_prefix=f'refresh-runs/{RUN}')
    store._put_json(f'releases/psm-daily/{RUN}.json', release)
    store._put_json(f'refresh-runs/{RUN}/report.json', dict(run=RUN, status='passed', activated=True, release=release))
    for p in source.rglob('*'):
        if p.is_file():
            store.client.fput_object(store.bucket, f'refresh-runs/{RUN}/raw/ard/{p.relative_to(source)}', str(p))
    return store


@pytest.mark.parametrize('kind', ['channel', 'event'])
def test_ard_adapter_verifies_identity_and_preserves_unknown_schedule(tmp_path, kind):
    capture(tmp_path / 'capture', kind)
    row, = normalize(tmp_path / 'capture', NOW)
    assert row['content_scope'] == 'live' and row['live_kind'] == kind
    assert row['scheduled_start'] is None and row['temporal_status'] == 'unknown'
    assert row['retrieved_at'] == NOW.replace('+00:00', 'Z')
    assert row['categories'] == ['Nature'] and len(row['provenance']) == 2
    assert row['audio_languages'] == [] and row['duration_s'] is None
    assert row['playback_tested'] is False
    (tmp_path / 'capture/raw/000002.json').write_text('{}')
    with pytest.raises(ValueError, match='evidence'):
        normalize(tmp_path / 'capture', NOW)


def test_threecat_requires_observation_and_distinguishes_stream_from_ait(tmp_path):
    p = tmp_path / 'services.xml'
    p.write_text('''<ServiceList xmlns="urn:test"><Service><UniqueIdentifier>channel:1</UniqueIdentifier>
    <ServiceName>Test channel</ServiceName><ServiceType href="urn:linear"/>
    <ServiceInstance><DASHDeliveryParameters><URI>https://example.invalid/live.mpd</URI></DASHDeliveryParameters></ServiceInstance>
    <RelatedMaterial><MediaUri contentType="application/vnd.dvb.ait+xml">https://example.invalid/app.aitx</MediaUri></RelatedMaterial>
    </Service></ServiceList>''')
    proof = dict(status=200, url='https://example.invalid/services.xml', fetched_at=NOW, bytes=p.stat().st_size, sha256=sha256(p))
    row, = normalize_threecat(p, proof, NOW)
    assert row['source_psm'] == '3cat' and row['live_kind'] == 'channel'
    assert {r['kind'] for r in row['links']} == {'stream', 'hbbtv_ait'}
    assert row['audio_languages'] == [] and row['programme_url'] is None
    for invalid in ({}, dict(proof, historical_reference=True), dict(proof, sha256='0' * 64)):
        with pytest.raises(ValueError):
            normalize_threecat(p, invalid, NOW)


@pytest.mark.parametrize('mutation', [
    {'content_scope': 'vod'}, {'id': 'wrong'}, {'title': ''}, {'duration_s': 0}, {'playback_tested': True},
    {'scheduled_start': '2026-11-12T10:00:00Z', 'scheduled_end': '2026-11-11T10:00:00Z'},
])
def test_live_contract_fails_closed(mutation):
    row = example()
    row.update(mutation)
    with pytest.raises(Exception):
        validate_records([row])


def test_expired_event_is_removed_at_search_time_without_reindexing(tmp_path):
    row = example('event')
    row.update(scheduled_start='2026-11-11T09:00:00Z', scheduled_end='2026-11-11T10:00:00Z')
    path = write_catalogue([row, example(identifier='channel')], tmp_path / 'catalogue')
    build(path, tmp_path / 'indexes')
    indexes = load_indexes(tmp_path / 'indexes', path)
    search = CatalogueSearch(live_indexes=indexes, enable_live=True, clock=lambda: '2026-11-11T09:30:00Z')
    request = {'filters': {'content_scope': 'live', 'live_kind': 'event'}}
    assert len(search.search_request(request)['ard']) == 1
    search.clock = lambda: '2026-11-11T10:00:00Z'
    assert search.search_request(request)['ard'] == []
    assert state_at(row, '2026-11-11T08:00:00Z')['temporal_status'] == 'upcoming'


@pytest.mark.parametrize('filters', [{'source': '3'}, {'content_scope': 'typo'}, {'live_kind': 'event'},
    {'content_scope': 'all', 'live_kind': 'event'}, {'max_duration_minutes': 'nan'},
    {'max_duration_minutes': True}, {'audio_language': 'German'}, {'unexpected': 'ignored'}])
def test_invalid_search_is_not_silently_repaired(filters):
    with pytest.raises(InvalidSearch):
        request_to_filled({'filters': filters})


def test_unknown_metadata_does_not_satisfy_language_or_duration_filters(tmp_path):
    path = write_catalogue([example()], tmp_path / 'catalogue')
    build(path, tmp_path / 'indexes')
    search = CatalogueSearch(live_indexes=load_indexes(tmp_path / 'indexes', path), enable_live=True)
    for key, value in [('audio_language', 'de'), ('subtitle_language', 'de'), ('max_duration_minutes', 30)]:
        assert search.search_request({'filters': {'content_scope': 'live', key: value}})['ard'] == []
    with pytest.raises(InvalidSearch, match='not included'):
        search.search_request({'filters': {'content_scope': 'live', 'source': '3cat'}})


def test_vod_default_and_explicit_live_scope_and_safe_context(tmp_path):
    row = example()
    row['links'] = [{'url': 'https://example.invalid/stream?token=DO_NOT_SEND', 'kind': 'stream', 'source_ref': 'raw/test'}]
    row['raw'] = {'secretish': 'DO_NOT_SEND'}
    path = write_catalogue([row], tmp_path / 'catalogue')
    build(path, tmp_path / 'indexes')
    class Vod:
        release = {'release': 'vod-test'}
        def search(self, filled, limit):
            return {'ard': [(2.0, {'uid': 'vod:id', 'title': 'News', 'content_scope': 'vod'})]}
    indexes = load_indexes(tmp_path / 'indexes', path)
    search = CatalogueSearch(vod=Vod(), live_indexes=indexes, live_release={'release': 'live-test'}, enable_live=True)
    assert search.search_request({})['ard'][0][1]['uid'] == 'vod:id'
    both = search.search_request({'filters': {'content_scope': 'all'}})
    assert {r['content_scope'] for _, r in both['ard']} == {'vod', 'live'}
    assert set(search.releases) == {'vod', 'live'}
    assert 'DO_NOT_SEND' not in format_results(both)
    with pytest.raises(InvalidSearch, match='not enabled'):
        CatalogueSearch(vod=Vod()).search_request({'filters': {'content_scope': 'all'}})


def test_live_snapshot_and_index_tampering_is_rejected(tmp_path):
    path = write_catalogue([example()], tmp_path / 'catalogue')
    store = LiveStore.__new__(LiveStore)
    store.bucket, store.client = 'ebu', ObjectStore()
    store.publish_dataset(path, 'live-test')
    with pytest.raises(ValueError, match='already published'):
        store.publish_dataset(path, 'live-test')
    assert read_live_catalogue(store.download_dataset(tmp_path / 'cache', 'live-test') / 'catalogue.jsonl')['ard']
    store.client.objects['datasets/live-test/catalogue.jsonl'] = b'bad'
    with pytest.raises(ValueError, match='checksum'):
        store.download_dataset(tmp_path / 'cache', 'live-test')
    build(path, tmp_path / 'indexes')
    (tmp_path / 'indexes/ard.pkl').write_bytes(b'bad')
    with pytest.raises(ValueError, match='checksum'):
        load_indexes(tmp_path / 'indexes', path)


@pytest.mark.parametrize('fail', [False, True])
def test_live_publication_does_not_touch_vod_and_preserves_live_on_failure(tmp_path, monkeypatch, fail):
    store = store_with_source(tmp_path)
    vod = 'releases/psm-daily/current.json'
    live = 'releases/psm-live/current.json'
    store.client.objects[vod] = b'unchanged-vod'
    if fail:
        monkeypatch.setattr(live_refresh, 'build', lambda *a: (_ for _ in ()).throw(ValueError('injected index failure')))
        with pytest.raises(ValueError, match='injected'):
            live_refresh.refresh(tmp_path / 'runs', RUN, store=store, historical_pilot=True)
        assert live not in store.client.objects
    else:
        report = live_refresh.refresh(tmp_path / 'runs', RUN, store=store, historical_pilot=True)
        assert report['activated'] and report['index_round_trip_verified'] and report['dataset_round_trip_verified']
        _, indexes, release = load_current(store, tmp_path / 'consumer')
        assert set(indexes) == {'ard'} and release['source_release'] == RUN
        previous = store.client.objects[live]
        monkeypatch.setattr(live_refresh, 'build', lambda *a: (_ for _ in ()).throw(ValueError('injected index failure')))
        with pytest.raises(ValueError):
            live_refresh.refresh(tmp_path / 'runs', RUN, store=store, historical_pilot=True)
        assert store.client.objects[live] == previous
        live_refresh.rollback(tmp_path / 'rollback', release['release'], store)
        assert json.loads(store.client.objects[live]) == release
    assert store.client.objects[vod] == b'unchanged-vod'


def test_capture_path_and_unapproved_source_are_rejected(tmp_path):
    store = store_with_source(tmp_path)
    with pytest.raises(ValueError, match='SOURCE_RELEASE'):
        live_refresh.restore_source(store, '../escape', tmp_path / 'invalid')
    report_key = f'refresh-runs/{RUN}/report.json'
    bad = json.loads(store.client.objects[report_key]); bad['status'] = 'failed'
    store.client.objects[report_key] = json.dumps(bad).encode()
    with pytest.raises(ValueError, match='not approved'):
        live_refresh.restore_source(store, RUN, tmp_path / 'unapproved')


def test_channel_loss_guard_is_not_an_event_count_guard():
    rows = [example(identifier=str(i)) for i in range(10)]
    live_refresh.check_channel_counts(rows + [example('event')], rows)
    with pytest.raises(ValueError, match='20%'):
        live_refresh.check_channel_counts(rows, rows[:7])


def test_published_source_evidence_cannot_be_swapped(tmp_path):
    store = store_with_source(tmp_path)
    result = live_refresh.refresh(tmp_path / 'runs', RUN, store=store, historical_pilot=True)
    key = result['release']['raw_prefix'] + '/evidence-manifest.json'
    store.client.objects[key] = b'{}'
    with pytest.raises(ValueError, match='evidence manifest checksum'):
        load_current(store, tmp_path / 'reader')


def test_stale_capture_cannot_be_presented_as_a_fresh_daily_update(tmp_path):
    store = store_with_source(tmp_path)
    key = f'refresh-runs/{RUN}/raw/ard/requests.jsonl'
    logs = [json.loads(s) for s in store.client.objects[key].splitlines()]
    for entry in logs:
        entry['fetched_at'] = '2020-01-01T00:00:00Z'
    store.client.objects[key] = '\n'.join(json.dumps(r) for r in logs).encode()
    with pytest.raises(ValueError, match='freshness'):
        live_refresh.refresh(tmp_path / 'runs', RUN, store=store)
    assert 'releases/psm-live/current.json' not in store.client.objects


def test_downstream_handoff_is_written_only_after_success(tmp_path, monkeypatch):
    from data import refresh as vod_refresh
    output = tmp_path / 'handoff.json'
    monkeypatch.setattr('sys.argv', ['refresh', '--handoff-file', str(output)])
    monkeypatch.setattr(vod_refresh, 'refresh', lambda *a, **kw: (_ for _ in ()).throw(ValueError('failed harvest')))
    with pytest.raises(ValueError):
        vod_refresh.main()
    assert not output.exists()
    monkeypatch.setattr(vod_refresh, 'refresh', lambda *a, **kw: {'run': RUN, 'release': {'release': RUN}})
    vod_refresh.main()
    assert json.loads(output.read_text())['source_release'] == RUN
