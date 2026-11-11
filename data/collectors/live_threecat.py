"""Parse an actually observed DVB-I service list; a local seed is insufficient."""
from pathlib import Path
from xml.etree import ElementTree as ET

from data.live import record, validate_records, web_url
from data.minio_store import sha256


def normalize(path, observation, as_of):
    path = Path(path)
    if (observation.get('status') != 200 or not web_url(observation.get('url'))
            or not observation.get('fetched_at') or observation.get('historical_reference')
            or path.stat().st_size != observation.get('bytes') or sha256(path) != observation.get('sha256')):
        raise ValueError('3Cat live requires an observed HTTP 200 service list with timestamp and checksum; not a seed')
    root = ET.fromstring(path.read_bytes())
    if root.tag.split('}')[-1] != 'ServiceList':
        raise ValueError('Expected a DVB-I ServiceList')
    namespace = root.tag.split('}')[0] + '}' if '}' in root.tag else ''
    rows = []
    for service in root.findall(namespace + 'Service'):
        types = service.findall(namespace + 'ServiceType')
        if not any(t.get('href', '').endswith(':linear') for t in types):
            continue
        identifier = service.findtext(namespace + 'UniqueIdentifier')
        title = service.findtext(namespace + 'ServiceName')
        row = record('3cat', 'dvbi', identifier, 'channel', title,
                     observation['url'], observation['fetched_at'], as_of)
        row.update(service_id=identifier, service_name=title)
        source_ref = 'raw/3cat/live/service-list.xml'
        row['provenance'] = [dict(file=source_ref, url=observation['url'],
                                 retrieved_at=row['retrieved_at'], sha256=observation['sha256'],
                                 role='threecat_live_service_list')]
        for instance in service.findall(namespace + 'ServiceInstance'):
            for delivery in ('DASHDeliveryParameters', 'HLSTransportParameters', 'HLSDeliveryParameters'):
                for node in instance.findall('.//' + namespace + delivery):
                    for uri in node.iter():
                        if uri.tag.split('}')[-1] in ('URI', 'MediaUri') and web_url(uri.text):
                            row['links'].append(dict(url=uri.text, kind='stream', source_ref=source_ref))
        for material in service.findall(namespace + 'RelatedMaterial'):
            for node in material.iter():
                if node.get('contentType') == 'application/vnd.dvb.ait+xml' and web_url(node.text):
                    row['links'].append(dict(url=node.text, kind='hbbtv_ait', source_ref=source_ref))
        row['raw'] = {'service_version': service.get('version'),
                      'content_guide_service_ref': service.findtext(namespace + 'ContentGuideServiceRef'),
                      'programme_guide_loaded': False}
        rows.append(row)
    validate_records(rows)
    return rows
