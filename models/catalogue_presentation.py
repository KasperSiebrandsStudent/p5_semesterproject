"""Source-backed presentation values; never mutate or filter catalogue records."""
import re

TITLE_LABELS = {
    'da': ('Programtitel mangler', 'sæson {0}, episode {1}'),
    'en': ('Programme title unavailable', 'season {0}, episode {1}'),
    'de': ('Sendungstitel nicht verfügbar', 'Staffel {0}, Folge {1}'),
}
EPISODE = re.compile(r'(?:\d{2}\s*)?T(\d+)\s*[x×]\s*C(\d+)(?:(?:\s*[-–—:]\s*|\s+)(.*))?', re.I)


def source_name(movie):
    return str(movie.get('source') or movie.get('source_psm') or str(movie.get('uid') or '').split(':')[0]).casefold()


def release_year(movie):
    value = str(movie.get('releaseDate') or '').strip()
    if re.match(r'^\d{4}(?:$|[-/])', value) and 1000 <= int(value[:4]) <= 9999:
        return value[:4]
    return None


def title_presentation(movie, language=None):
    language = language if language in TITLE_LABELS else 'en'
    raw = str(movie.get('title') or '').strip()
    match = EPISODE.fullmatch(raw) if source_name(movie) == '3cat' else None
    placeholder = not raw
    title = raw
    season = episode = None
    if match:
        name = (match.group(3) or '').strip()
        if name:
            title = name
        else:
            placeholder = True
            season, episode = int(match.group(1)), int(match.group(2))
            # Conflicting explicit metadata is not silently resolved in a label.
            if any(movie.get(field) is not None and str(movie[field]) != str(number)
                   for field, number in [('season_number', season), ('episode_number', episode)]):
                season = episode = None
    if placeholder:
        label, numbers = TITLE_LABELS[language]
        title = label + (' — ' + numbers.format(season, episode) if season is not None else '')
    return {'title': title, 'original_title': raw, 'title_is_placeholder': placeholder,
            'title_season_number': season, 'title_episode_number': episode}
