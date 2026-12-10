"""Lines of business (activity profiles): one taxonomy for the company and the call.

The same 24 codes live in the data pipeline (silver.activity_profile, filled by the model's guess about
who a call is for) and in the frontend (activityProfileLabels): a change here needs a change there too.

A company declares its profiles in the form; PKD_PROFILES only suggests them from the registry's PKD codes
and stands in when the company has not chosen any. PKD is not enough on its own: a fish farm and an inland
fishery are both division 03, and "hodowla" has no PKD of its own outside agriculture.
"""

import re
from typing import Literal, get_args

ActivityProfile = Literal[
    "AGRICULTURE",
    "LIVESTOCK",
    "AQUACULTURE",
    "FISHING",
    "FORESTRY",
    "FOOD_PROCESSING",
    "MANUFACTURING",
    "CONSTRUCTION",
    "ENERGY",
    "ENVIRONMENT",
    "TRADE",
    "TRANSPORT",
    "TOURISM",
    "IT",
    "CREATIVE",
    "PROFESSIONAL",
    "RESEARCH",
    "FINANCE",
    "REAL_ESTATE",
    "HEALTH",
    "SOCIAL_CARE",
    "EDUCATION",
    "SPORT",
    "PERSONAL_SERVICES",
]

ACTIVITY_PROFILES: dict[str, str] = {
    "AGRICULTURE": "Rolnictwo – uprawy",
    "LIVESTOCK": "Hodowla zwierząt",
    "AQUACULTURE": "Akwakultura (chów i hodowla ryb, organizmów wodnych)",
    "FISHING": "Rybołówstwo i rybactwo",
    "FORESTRY": "Leśnictwo i przemysł drzewny",
    "FOOD_PROCESSING": "Przetwórstwo spożywcze",
    "MANUFACTURING": "Produkcja przemysłowa i wydobycie",
    "CONSTRUCTION": "Budownictwo",
    "ENERGY": "Energetyka i OZE",
    "ENVIRONMENT": "Gospodarka odpadami, wodno-ściekowa, ochrona środowiska",
    "TRADE": "Handel",
    "TRANSPORT": "Transport i logistyka",
    "TOURISM": "Turystyka, hotelarstwo i gastronomia",
    "IT": "IT, oprogramowanie i telekomunikacja",
    "CREATIVE": "Kultura, media i przemysły kreatywne",
    "PROFESSIONAL": "Usługi profesjonalne i biznesowe",
    "RESEARCH": "Badania naukowe i prace rozwojowe",
    "FINANCE": "Finanse i ubezpieczenia",
    "REAL_ESTATE": "Nieruchomości",
    "HEALTH": "Ochrona zdrowia",
    "SOCIAL_CARE": "Pomoc społeczna i opieka",
    "EDUCATION": "Edukacja i szkolenia",
    "SPORT": "Sport i rekreacja",
    "PERSONAL_SERVICES": "Usługi dla ludności",
}
assert set(ACTIVITY_PROFILES) == set(get_args(ActivityProfile))


def _divisions(first: int, last: int, *profiles: str) -> dict[str, tuple[str, ...]]:
    return {f"{division:02d}": profiles for division in range(first, last + 1)}


# PKD 2007 division ("62") or group ("011", for 01.1) -> profiles. The longest matching prefix wins.
# Divisions with no line of business of their own (84 public administration, 94 membership
# organisations, 97-99 households and extraterritorial bodies) suggest nothing.
PKD_PROFILES: dict[str, tuple[str, ...]] = {
    "011": ("AGRICULTURE",),
    "012": ("AGRICULTURE",),
    "013": ("AGRICULTURE",),
    "014": ("LIVESTOCK",),
    "015": ("AGRICULTURE", "LIVESTOCK"),
    "016": ("AGRICULTURE",),
    "017": ("LIVESTOCK",),  # hunting
    "02": ("FORESTRY",),
    "031": ("FISHING",),
    "032": ("AQUACULTURE",),
    **_divisions(5, 9, "MANUFACTURING"),
    **_divisions(10, 11, "FOOD_PROCESSING"),
    **_divisions(12, 33, "MANUFACTURING"),
    "16": ("FORESTRY", "MANUFACTURING"),
    "35": ("ENERGY",),
    **_divisions(36, 39, "ENVIRONMENT"),
    **_divisions(41, 43, "CONSTRUCTION"),
    **_divisions(45, 47, "TRADE"),
    **_divisions(49, 53, "TRANSPORT"),
    **_divisions(55, 56, "TOURISM"),
    "581": ("CREATIVE",),
    "582": ("IT",),
    **_divisions(59, 60, "CREATIVE"),
    **_divisions(61, 63, "IT"),
    **_divisions(64, 66, "FINANCE"),
    "68": ("REAL_ESTATE",),
    **_divisions(69, 71, "PROFESSIONAL"),
    "72": ("RESEARCH",),
    **_divisions(73, 75, "PROFESSIONAL"),
    **_divisions(77, 78, "PROFESSIONAL"),
    "79": ("TOURISM",),
    **_divisions(80, 82, "PROFESSIONAL"),
    "85": ("EDUCATION",),
    "86": ("HEALTH",),
    **_divisions(87, 88, "SOCIAL_CARE"),
    **_divisions(90, 91, "CREATIVE"),
    "93": ("SPORT",),
    **_divisions(95, 96, "PERSONAL_SERVICES"),
}


def _digits(code: str) -> str:
    return re.sub(r"\D", "", code)


def profiles_for_pkd(codes: list[str] | tuple[str, ...]) -> list[str]:
    """Profiles the PKD codes suggest, in the order of the codes (the main one first), without repeats."""
    found: list[str] = []
    for code in codes:
        digits = _digits(code)
        profiles = PKD_PROFILES.get(digits[:3]) or PKD_PROFILES.get(digits[:2]) or ()
        found.extend(profiles)
    return list(dict.fromkeys(found))
