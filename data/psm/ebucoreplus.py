"""Map the catalogue's normalized metadata to a JSON-LD editorial object."""

from datetime import datetime

from config import load_yaml

PROFILE = load_yaml("fields.yaml")["ebucoreplus"]


def language_track(kind, code):
    return {
        "@type": kind,
        "ec:hasLanguage": {"@type": "ec:Language", "skos:notation": code},
    }


def editorial_object(programme):
    """Represent the metadata supplied by the broadcaster using EBUCorePlus."""
    metadata = {"@context": PROFILE["context"], "@type": "ec:EditorialObject"}
    if programme.get("id"):
        metadata["ec:hasIdentifier"] = {
            "@type": "ec:Identifier",
            "ec:identifierValue": str(programme["id"]),
        }
    if programme.get("title"):
        metadata["ec:title"] = programme["title"]
    if programme.get("season_number") is not None:
        metadata["ec:seasonNumber"] = programme["season_number"]
    if programme.get("episode_number") is not None:
        metadata["ec:episodeNumber"] = programme["episode_number"]
    if programme.get("description"):
        metadata["ec:contentDescription"] = programme["description"]
    if programme.get("duration") is not None:
        metadata["ec:hasDuration"] = {
            "@type": "ec:TimelinePoint",
            "ec:equivalentTime": programme["duration"],
        }
    if programme.get("genres"):
        metadata["ec:hasGenre"] = [
            {"@type": "skos:Concept", "skos:prefLabel": genre}
            for genre in programme["genres"]
        ]
    if programme.get("audio_languages"):
        metadata["ec:isInstantiatedBy"] = {
            "@type": "ec:MediaResource",
            "ec:hasAudioTrack": [
                language_track("ec:AudioTrack", code) for code in programme["audio_languages"]
            ],
        }
    if programme.get("subtitle_languages"):
        metadata["ec:hasSubtitling"] = [
            language_track("ec:Subtitling", code) for code in programme["subtitle_languages"]
        ]
    if programme.get("age_rating"):
        metadata["ec:hasRating"] = {
            "@type": "ec:Rating",
            "ec:ratingValue": programme["age_rating"],
        }
    if programme.get("programme_url"):
        metadata["rdfs:seeAlso"] = {"@id": programme["programme_url"]}
    event = {"@type": "ec:PublicationEvent"}
    if programme.get("publication_region"):
        event["ec:hasPublicationRegion"] = {
            "@type": "ec:Location", "ec:name": programme["publication_region"],
        }
    for field, property_name in (("available_from", "time:hasBeginning"), ("available_until", "time:hasEnd")):
        if not programme.get(field):
            continue
        try:
            moment = datetime.fromisoformat(programme[field])
        except (TypeError, ValueError):
            moment = None
        if moment is not None and moment.tzinfo is not None:
            event[property_name] = {
                "@type": "time:Instant",
                "time:inXSDDateTimeStamp": moment.isoformat(),
            }
    if len(event) > 1:
        metadata["ec:hasPublicationHistory"] = {
            "@type": "ec:PublicationHistory", "ec:hasPublicationEvent": event,
        }
    return metadata
