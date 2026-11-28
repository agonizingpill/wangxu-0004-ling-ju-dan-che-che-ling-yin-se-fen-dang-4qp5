from core.errors import DomainError


def match(lead, echo):
    if lead["band"] != echo["band"]:
        raise DomainError(409, "The kit bells must share a tone band")
    if abs(lead["pitch_hz"] - echo["pitch_hz"]) > 180:
        raise DomainError(409, "The pair is too far apart in pitch for a teaching kit")
    if abs(lead["sustain_ms"] - echo["sustain_ms"]) > 90:
        raise DomainError(409, "The pair differs too much in sustain")
    if max(lead["distance"], echo["distance"]) > 1.25:
        raise DomainError(409, "At least one bell is too distant from its reference tone")
