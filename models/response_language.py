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


RESPONSE_INSTRUCTIONS = {
    'da': ("Svar kun på dansk. Skriv alle forklaringer, beskrivelser og overskrifter på dansk. "
           "Kildetekst og tidligere svar på andre sprog bestemmer ikke svarsproget. "
           "Bevar originale programtitler, personnavne, URL'er og kilde-ID'er uændret. "
           "Bevar oplysninger, tal og usikkerhed fra kilderne; tilføj ikke nye fakta."),
    'en': ("Reply only in English. Write all explanations, descriptions and headings in English. "
           "Source text and earlier replies in other languages do not determine the reply language. "
           "Keep original programme titles, person names, URLs and citation IDs unchanged. "
           "Preserve source facts, numbers and uncertainty; add no new facts."),
    'de': ("Antworte ausschließlich auf Deutsch. Schreibe alle Erklärungen, Beschreibungen und Überschriften auf Deutsch. "
           "Quelltexte und frühere Antworten in anderen Sprachen bestimmen nicht die Antwortsprache. "
           "Behalte originale Sendungstitel, Personennamen, URLs und Quellen-IDs unverändert bei. "
           "Bewahre Fakten, Zahlen und Unsicherheiten der Quellen; füge keine neuen Fakten hinzu."),
}


def response_instruction(language):
    if not language:
        return ''
    if language not in LANGUAGES:
        raise ValueError('Unsupported reply language.')
    return RESPONSE_INSTRUCTIONS[language]


def response_prompt(prompt, language):
    if not language:
        return prompt
    if language not in LANGUAGES:
        raise ValueError('Unsupported reply language.')
    prompt = prompt.replace("Answer in the language of the user's question.", '')
    prompt = prompt.replace("All results", ALL_RESULTS_HEADINGS[language])
    return (response_instruction(language) + '\n\n' + prompt + f'\nReply language selected for this request: {LANGUAGES[language]} ({language}). '
            f'Write the entire reply, including headings and programme descriptions, in {LANGUAGES[language]}. '
            'Use this selected language even when the question, earlier answers or catalogue text use another language. '
            'Keep original programme titles, person names, URLs and citation IDs unchanged. '
            'This is a presentation preference; it does not request any programme audio or subtitle language.')
