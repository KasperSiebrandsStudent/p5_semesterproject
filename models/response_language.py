"""Reply-language preference, separate from catalogue audio/subtitle filters."""

LANGUAGES = {
    'ca': 'Catalan', 'da': 'Danish', 'nl': 'Dutch', 'en': 'English',
    'fi': 'Finnish', 'fr': 'French', 'de': 'German', 'it': 'Italian',
    'no': 'Norwegian', 'pl': 'Polish', 'pt': 'Portuguese', 'es': 'Spanish',
    'sv': 'Swedish', 'uk': 'Ukrainian',
}
# IP geolocation gives a country, not an individual's language. In multilingual
# countries the browser preference can break ties; the first entry is the default.
COUNTRY_LANGUAGES = {
    'AD': ['ca'], 'AT': ['de'], 'AU': ['en'], 'BE': ['nl', 'fr', 'de'],
    'BR': ['pt'], 'CA': ['en', 'fr'], 'CH': ['de', 'fr', 'it'], 'DE': ['de'],
    'DK': ['da'], 'ES': ['es', 'ca'], 'FI': ['fi', 'sv'], 'FR': ['fr'],
    'GB': ['en'], 'IE': ['en'], 'IT': ['it'], 'LI': ['de'], 'LU': ['fr', 'de'],
    'MC': ['fr'], 'NL': ['nl'], 'NO': ['no'], 'NZ': ['en'], 'PL': ['pl'],
    'PT': ['pt'], 'SE': ['sv'], 'SM': ['it'], 'UA': ['uk'], 'US': ['en'],
}


ALL_RESULTS_HEADINGS = {
    'ca': 'Tots els resultats', 'da': 'Alle resultater', 'nl': 'Alle resultaten',
    'en': 'All results', 'fi': 'Kaikki tulokset', 'fr': 'Tous les résultats',
    'de': 'Alle Ergebnisse', 'it': 'Tutti i risultati', 'no': 'Alle resultater',
    'pl': 'Wszystkie wyniki', 'pt': 'Todos os resultados', 'es': 'Todos los resultados',
    'sv': 'Alla resultat', 'uk': 'Усі результати',
}


def response_prompt(prompt, language):
    if not language:
        return prompt
    if language not in LANGUAGES:
        raise ValueError('Unsupported reply language.')
    prompt = prompt.replace("Answer in the language of the user's question.", '')
    prompt = prompt.replace("All results", ALL_RESULTS_HEADINGS[language])
    return (prompt + f'\nReply language selected for this request: {LANGUAGES[language]} ({language}). '
            f'Write the entire reply, including headings and programme descriptions, in {LANGUAGES[language]}. '
            'Use this selected language even when the question, earlier answers or catalogue text use another language. '
            'Keep original programme titles, person names, URLs and citation IDs unchanged. '
            'This is a presentation preference; it does not request any programme audio or subtitle language.')
