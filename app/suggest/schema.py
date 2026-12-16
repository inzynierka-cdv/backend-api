"""What the model may suggest from a project's description: only codes of the form's own lists."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Theme = Literal[
    "DIGITALISATION", "R_AND_D", "ENERGY_EFFICIENCY", "RENEWABLES", "EXPORT", "TRAINING", "INVESTMENT", "STARTUP"
]
CostType = Literal[
    "EQUIPMENT",
    "CONSTRUCTION",
    "REAL_ESTATE",
    "INTANGIBLE",
    "SOFTWARE",
    "STAFF",
    "RD_SERVICES",
    "ADVISORY",
    "TRAINING",
    "PROMOTION",
    "ENERGY_INSTALLATIONS",
    "WORKING_CAPITAL",
]
Specialisation = Literal[
    "KIS1", "KIS2", "KIS3", "KIS4", "KIS5", "KIS6", "KIS7", "KIS8", "KIS9", "KIS10", "KIS11", "KIS12", "KIS13"
]
RdScope = Literal["NONE", "RD_WORKS", "RD_IMPLEMENTATION"]


class ProjectSuggestion(BaseModel):
    """Suggestions only: the form shows them and saves what the user accepts."""

    model_config = ConfigDict(extra="forbid")

    themes: list[Theme] = Field(
        description=(
            "Tematyka projektu: DIGITALISATION (cyfryzacja), R_AND_D (badania i rozwój), ENERGY_EFFICIENCY "
            "(efektywność energetyczna), RENEWABLES (OZE), EXPORT (eksport, rynki zagraniczne), TRAINING (szkolenia), "
            "INVESTMENT (inwestycje w zakład, maszyny, budynki), STARTUP (nowa firma, start działalności)."
        )
    )
    costTypes: list[CostType] = Field(
        description=(
            "Wydatki, które projekt wymienia: EQUIPMENT (maszyny, urządzenia, sprzęt), CONSTRUCTION (roboty "
            "budowlane), REAL_ESTATE (zakup nieruchomości, gruntów), INTANGIBLE (licencje, patenty, know-how), "
            "SOFTWARE (oprogramowanie, usługi IT), STAFF (wynagrodzenia), RD_SERVICES (usługi badawcze), ADVISORY "
            "(doradztwo), TRAINING (szkolenia), PROMOTION (promocja, targi), ENERGY_INSTALLATIONS (OZE, "
            "efektywność energetyczna), WORKING_CAPITAL (kapitał obrotowy)."
        )
    )
    specialisations: list[Specialisation] = Field(
        description=(
            "Krajowe inteligentne specjalizacje, w które projekt wyraźnie się wpisuje: KIS1 Zdrowe społeczeństwo, "
            "KIS2 Nowoczesne rolnictwo, leśnictwo i żywność, KIS3 Zrównoważone (bio)produkty, (bio)procesy i "
            "środowisko, KIS4 Zrównoważona energia, KIS5 Inteligentne budownictwo zeroemisyjne, KIS6 Transport "
            "przyjazny środowisku, KIS7 Gospodarka o obiegu zamkniętym, KIS8 Zaawansowane materiały i "
            "nanotechnologia, KIS9 Elektronika i fotonika, KIS10 Technologie informacyjne, komunikacyjne oraz "
            "geoinformacyjne, KIS11 Automatyzacja i robotyka, KIS12 Przemysły kreatywne, KIS13 Technologie morskie."
        )
    )
    rdScope: RdScope | None = Field(
        description=(
            "RD_WORKS: projekt obejmuje badania przemysłowe lub prace rozwojowe; RD_IMPLEMENTATION: wdraża gotowe "
            "wyniki prac B+R; NONE: bez B+R; null: opis nie pozwala ocenić."
        )
    )
