#!/usr/bin/env python3
"""Hent en afgrænset metadata-prøve fra ARD Mediathek (kun standardbiblioteket)."""

import argparse
import base64
import datetime as dt
import json
from pathlib import Path
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser


API = 'https://api.ardmediathek.de'
ROOT = Path(os.environ['P5_REFRESH_ROOT'])
USER_AGENT = 'P5-Metadata-Research/1.0'


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def item_links(data):
    items = {}
    for node in walk(data):
        links = node.get('links') or {}
        target = links.get('target') or {}
        url = target.get('href', '')
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != 'https' or parsed.netloc != 'api.ardmediathek.de':
            continue
        if not parsed.path.startswith('/page-gateway/pages/') or '/item/' not in parsed.path:
            continue
        # Teaser-ID kan være et præsentations-ID: deduplikér på linkets program-ID.
        source_id = parsed.path.rsplit('/', 1)[-1]
        items.setdefault(source_id, {'source_id': source_id, 'teaser_id': node.get('id'), 'url': url})
    return list(items.values())


def normalize(data, item, raw_file):
    widget = next((w for w in data.get('widgets', []) if w.get('type') == 'player_ondemand'), None)
    if widget is None:
        raise ValueError('Svaret mangler en player_ondemand-widget')
    source_id = widget.get('id')
    if source_id != item['source_id']:
        raise ValueError('Player-ID matcher ikke programlinkets ID')
    try:
        decoded = base64.urlsafe_b64decode(source_id + '=' * (-len(source_id) % 4)).decode('utf-8')
    except (ValueError, UnicodeError):
        decoded = None
    media = (widget.get('mediaCollection') or {}).get('embedded') or {}
    meta = media.get('meta') or {}
    audio_tracks = []
    for stream in media.get('streams') or []:
        for variant in stream.get('media') or []:
            for audio in variant.get('audios') or []:
                if audio not in audio_tracks:
                    audio_tracks.append(audio)
    return {
        'id': source_id, 'decoded_source_id': decoded,
        'teaser_id': item.get('teaser_id'),
        'title': widget.get('title'), 'description': widget.get('synopsis'),
        'core_asset_type': data.get('coreAssetType'),
        'publication_service': widget.get('publicationService'),
        'series': (widget.get('show') or {}).get('title'),
        'duration_seconds': meta.get('durationSeconds'),
        'available_to': widget.get('availableTo'),
        'media_available_to': meta.get('availableToDateTime'),
        'broadcasted_on': widget.get('broadcastedOn'),
        'media_broadcasted_on': meta.get('broadcastedOnDateTime'),
        'age_rating': widget.get('maturityContentRating'),
        'media_age_rating': meta.get('maturityContentRating'),
        'geoblocked': widget.get('geoblocked'), 'media_geoblocked': media.get('isGeoBlocked'),
        'binary_features': widget.get('binaryFeatures'),
        'subtitles': media.get('subtitles'),
        'audio_tracks': audio_tracks,
        'audio_languages': sorted({a['languageCode'] for a in audio_tracks if a.get('languageCode')}),
        'stream_languages': sorted({s['videoLanguageCode'] for s in media.get('streams', [])
                                    if s.get('videoLanguageCode')}),
        'source_url': item['url'], 'source_file': raw_file,
    }

