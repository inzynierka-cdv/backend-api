"""Code lists the loader publishes and the matcher compares with. Each is a copy: the loader is the owner.

- BENEFICIARY_TYPES: silver.beneficiary_type (loader-api, migration 018) with its `business` column: 'yes' means a
  company may apply, 'maybe' that some companies fall into the type, 'no' that no company does.
- COST_TYPES: silver.cost_type (loader-api, migration 021); the same list is in frontend-app (costTypeLabels).
- SPECIALISATIONS: the national smart specialisations (KIS) valid from 13.02.2023, silver.specialisation (migration 023).
- AID_BASES: the legal basis of the aid, as the loader's extraction names it (criterion AID_BASIS).
"""

BENEFICIARY_TYPES: dict[str, tuple[str, str]] = {
    "enterprise": ("przedsiębiorstwa", "yes"),
    "any_entity": ("każdy podmiot", "yes"),
    "public_service_company": ("przedsiębiorstwa realizujące cele publiczne", "maybe"),
    "financial_institution": ("instytucje finansowe", "maybe"),
    "business_support": ("instytucje otoczenia biznesu", "maybe"),
    "partnership": ("partnerstwa, konsorcja i klastry", "maybe"),
    "labour_market": ("instytucje rynku pracy", "maybe"),
    "health_care": ("podmioty lecznicze", "maybe"),
    "education": ("szkoły i ośrodki kształcenia", "maybe"),
    "culture_sport": ("kultura i sport", "maybe"),
    "social_economy": ("ekonomia społeczna", "maybe"),
    "farmer": ("rolnicy", "maybe"),
    "fisher": ("rybacy", "maybe"),
    "other": ("inne podmioty", "maybe"),
    "research_body": ("uczelnie i organizacje badawcze", "no"),
    "local_authority": ("samorządy", "no"),
    "public_body": ("administracja publiczna", "no"),
    "ngo": ("organizacje pozarządowe", "no"),
    "social_partner": ("izby gospodarcze i związki zawodowe", "no"),
    "church": ("kościoły i związki wyznaniowe", "no"),
    "individual": ("osoby fizyczne", "no"),
    "housing": ("wspólnoty i spółdzielnie mieszkaniowe", "no"),
}

COST_TYPES: dict[str, str] = {
    "EQUIPMENT": "Maszyny, urządzenia i sprzęt",
    "CONSTRUCTION": "Roboty budowlane: budowa, przebudowa, modernizacja",
    "REAL_ESTATE": "Zakup nieruchomości i gruntów",
    "INTANGIBLE": "Wartości niematerialne i prawne: licencje, patenty, know-how",
    "SOFTWARE": "Oprogramowanie i usługi IT",
    "STAFF": "Wynagrodzenia personelu projektu",
    "RD_SERVICES": "Usługi badawcze i podwykonawstwo prac B+R",
    "ADVISORY": "Usługi doradcze i eksperckie",
    "TRAINING": "Szkolenia",
    "PROMOTION": "Promocja, targi i działania na rynkach zagranicznych",
    "ENERGY_INSTALLATIONS": "Instalacje OZE i poprawa efektywności energetycznej",
    "WORKING_CAPITAL": "Kapitał obrotowy i koszty bieżące",
}

SPECIALISATIONS: dict[str, str] = {
    "KIS1": "Zdrowe społeczeństwo",
    "KIS2": "Nowoczesne rolnictwo, leśnictwo i żywność",
    "KIS3": "Zrównoważone (bio)produkty, (bio)procesy i środowisko",
    "KIS4": "Zrównoważona energia",
    "KIS5": "Inteligentne budownictwo zeroemisyjne",
    "KIS6": "Transport przyjazny środowisku",
    "KIS7": "Gospodarka o obiegu zamkniętym",
    "KIS8": "Zaawansowane materiały i nanotechnologia",
    "KIS9": "Elektronika i fotonika",
    "KIS10": "Technologie informacyjne, komunikacyjne oraz geoinformacyjne",
    "KIS11": "Automatyzacja i robotyka",
    "KIS12": "Przemysły kreatywne",
    "KIS13": "Technologie morskie",
}

AID_BASES: dict[str, str] = {
    "de_minimis": "pomoc de minimis",
    "gber_regional": "regionalna pomoc inwestycyjna",
    "gber_sme": "pomoc dla MŚP",
    "gber_rd": "pomoc na B+R",
    "gber_innovation": "pomoc na innowacje",
    "gber_training": "pomoc szkoleniowa",
    "gber_environment": "pomoc na ochronę środowiska",
    "not_state_aid": "nie jest pomocą publiczną",
    "other": "inna podstawa",
}


def applicant_types(farmer: bool = False) -> tuple[str, ...]:
    """Beneficiary types a company falls into. Every legal form the profile offers (JDG, SC, SP_JAWNA,
    SP_KOMANDYTOWA, SP_ZOO, SA, OTHER) is a business; a farmer is also eligible where only farmers may apply."""
    return ("enterprise", "farmer") if farmer else ("enterprise",)
