from typing import get_args

import pytest

from app.companies.activity import ACTIVITY_PROFILES, PKD_PROFILES, ActivityProfile, profiles_for_pkd
from app.companies.schemas import CompanyLookupResponse, Pkd


def test_taxonomy_has_the_24_codes_of_the_pipeline():
    # silver.activity_profile in loader-api and activityProfileLabels in the frontend hold the same codes
    assert len(ACTIVITY_PROFILES) == 24
    assert set(get_args(ActivityProfile)) == set(ACTIVITY_PROFILES)
    assert {p for profiles in PKD_PROFILES.values() for p in profiles} <= set(ACTIVITY_PROFILES)


@pytest.mark.parametrize(
    ("codes", "profiles"),
    [
        (["03.12.Z"], ["FISHING"]),
        (["0322Z"], ["AQUACULTURE"]),
        (["01.50.Z"], ["AGRICULTURE", "LIVESTOCK"]),
        (["01.47.Z"], ["LIVESTOCK"]),
        (["16.10.Z"], ["FORESTRY", "MANUFACTURING"]),
        (["58.29.Z", "58.11.Z"], ["IT", "CREATIVE"]),
        (["62.01.Z", "62.02.Z", "72.19.Z"], ["IT", "RESEARCH"]),
        (["84.11.Z"], []),
        ([], []),
    ],
)
def test_profiles_for_pkd(codes, profiles):
    assert profiles_for_pkd(codes) == profiles


def test_lookup_suggests_profiles_from_the_main_pkd_first():
    response = CompanyLookupResponse(
        pkd=[Pkd(code="47.91.Z"), Pkd(code="62.01.Z", primary=True)],
        sources=["ceidg"],
        fetched_at="2026-12-09T10:00:00Z",
    )
    assert response.model_dump()["activity_profiles"] == ["IT", "TRADE"]
