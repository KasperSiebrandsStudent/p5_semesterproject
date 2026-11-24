"""Reply-language preference, separate from catalogue audio/subtitle filters."""

LANGUAGES = {
    'da': 'Danish', 'en': 'English', 'de': 'German',
}
# IP geolocation gives a country, not an individual's language. In multilingual
# countries the browser preference can break ties; the first entry is the default.
COUNTRY_LANGUAGES = {
    'AT': ['de'], 'AU': ['en'], 'CA': ['en'], 'CH': ['de'], 'DE': ['de'],
    'DK': ['da'], 'GB': ['en'], 'IE': ['en'], 'LI': ['de'], 'NZ': ['en'],
    'US': ['en'],
}


ALL_RESULTS_HEADINGS = {
    'da': 'Alle resultater', 'en': 'All results', 'de': 'Alle Ergebnisse',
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
