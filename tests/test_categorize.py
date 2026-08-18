"""Tests for the layer classifier.

The cases below are mostly regressions. A keyword vocabulary looks obviously
correct right up to the point where a three-letter abbreviation matches the
middle of an unrelated word, so the substring collisions that the token-boundary
rule exists to prevent are pinned here by name.
"""

from __future__ import annotations

import pytest

from arcgis_harvester.categorize import (
    ALL_CATEGORIES,
    CATEGORIES,
    CATEGORY_DESCRIPTIONS,
    UNCATEGORIZED,
    categorize,
    normalize,
)


class TestNormalize:
    def test_collapses_every_separator_to_underscore(self):
        assert normalize("SD Hosted / DOR-Parcels (2024)") == "sd_hosted_dor_parcels_2024_"

    def test_is_case_insensitive(self):
        assert normalize("PARCELS") == normalize("parcels") == "parcels"


class TestKnownLayers:
    """Real layer names taken from the configured SD, BLM, and NRCS servers."""

    @pytest.mark.parametrize(
        ("layer_name", "expected"),
        [
            ("SD_Hosted_DOR_Parcels_FeatureServer / Tax Parcels", "parcels"),
            ("Cadastral_CadastralReference / PLSS Township", "plss"),
            ("SD_All_Boundary_County / County Boundaries", "boundaries"),
            ("soils_gssurgo / Map Unit Polygons", "soils"),
            ("range_BLM_Natl_Grazing_Allotment / Allotments", "agricultural"),
            ("easements_NRCS_Easements / ACEP Wetland Reserve", "conservation"),
            ("lands_SMA_Natl / Surface Management Agency", "landcover"),
            ("FEMA_NFHL / Flood Hazard Zones", "flood"),
            ("SD_All_NWI / National Wetlands Inventory", "hydro"),
            ("SD_Hosted_Schools / School District Boundaries 2024-25", "schools"),
            ("BIA_Lands / Indian Reservations", "tribal"),
            ("Census_2020 / Block Groups", "census"),
        ],
    )
    def test_classifies_real_layer_names(self, layer_name, expected):
        assert categorize(layer_name) == expected


class TestSubstringCollisions:
    """Each of these was misfiled by the original raw-substring matcher."""

    def test_corridor_does_not_match_the_dor_abbreviation(self):
        # "dor" is the SD Department of Revenue folder; it appears inside
        # "corridor", "condor", and "door".
        assert categorize("US 12 Wildlife Corridor") == UNCATEGORIZED
        assert categorize("Emergency Door Locations") == UNCATEGORIZED

    def test_dor_still_matches_as_a_whole_token(self):
        assert categorize("DOR_Parcels") == "parcels"
        assert categorize("SD Hosted DOR Tax Rates") == "parcels"

    def test_indiana_is_not_tribal(self):
        # "indian" is a substring of "Indiana" and of "Indianapolis".
        assert categorize("Indiana County Boundaries") == "boundaries"
        assert categorize("Indianapolis Zoning") == "landcover"

    def test_indian_still_matches_as_a_whole_token(self):
        assert categorize("Indian Reservations") == "tribal"
        assert categorize("Indian_Lands_BIA") == "tribal"

    def test_stem_keywords_still_match_suffixes(self):
        # graz* is an intentional stem, unlike the bare tokens above.
        for name in ("Grazing Allotments", "Grazed Pasture", "Grazing"):
            assert categorize(name) == "agricultural"


class TestSpecificityBeatsDeclarationOrder:
    def test_special_tax_district_is_a_school_district_not_a_parcel(self):
        # "tax" (parcels) is declared before "special_tax_district" (schools),
        # so a first-match-wins classifier files this under parcels. It is a
        # district boundary, not a parcel.
        assert categorize("Special Tax Districts") == "schools"

    def test_wetland_reserve_easement_is_conservation_not_hydro(self):
        # "wetland" alone is hydro; "wetland_reserve" is an NRCS easement
        # programme and belongs with the other easements.
        assert categorize("Wetland Reserve Easements") == "conservation"

    def test_plain_wetlands_are_still_hydro(self):
        assert categorize("NWI Wetlands") == "hydro"

    def test_blm_cadastral_is_the_survey_grid_not_the_registry(self):
        """Caught by probing the live BLM server.

        In US federal usage "Cadastral" names the survey program that publishes
        the PLSS grid. Treating it as a synonym for the land registry files the
        section grid under parcels, where an analyst looking for ownership
        records will find townships instead.
        """
        assert categorize("Cadastral_BLM_Natl_PLSS_CadNSDI_MapServer / PLSS Section") == "plss"
        assert categorize("BLM Cadastral Survey") == "plss"

    def test_cadastre_in_the_registry_sense_is_still_parcels(self):
        assert categorize("County Cadastre") == "parcels"

    def test_ties_fall_back_to_declaration_order_deterministically(self):
        # "parcel" and "county" are both six characters; parcels is declared
        # first, so a county parcel layer files under parcels rather than
        # boundaries. The point is that the answer never varies between runs.
        assert categorize("County Parcel Map") == "parcels"
        assert categorize("County Parcel Map") == categorize("county parcel map")


class TestFallback:
    @pytest.mark.parametrize(
        "layer_name",
        [
            "Sage Grouse Habitat",
            "Broadband Coverage 2024",
            "Historic Bridge Survey",
            "",
            "   ",
            "12345",
        ],
    )
    def test_unmatched_names_return_other(self, layer_name):
        assert categorize(layer_name) == UNCATEGORIZED

    def test_other_is_not_a_harvestable_category(self):
        # The harvest loop filters on ALL_CATEGORIES; "other" must stay outside
        # it or every unclassified layer would be downloaded.
        assert UNCATEGORIZED not in ALL_CATEGORIES


class TestVocabularyIntegrity:
    def test_every_category_has_a_description(self):
        assert set(CATEGORY_DESCRIPTIONS) == set(CATEGORIES)

    def test_all_categories_matches_the_keyword_table(self):
        assert frozenset(CATEGORIES) == ALL_CATEGORIES

    def test_no_category_is_unreachable(self):
        """Every category must be reachable by at least one of its own keywords.

        A keyword shadowed by a longer one in another category would make its
        category dead code, which is invisible until data goes missing.
        """
        reachable = set()
        for category, keywords in CATEGORIES.items():
            for keyword in keywords:
                if categorize(keyword.rstrip("*")) == category:
                    reachable.add(category)
                    break
        assert reachable == set(CATEGORIES), f"unreachable: {set(CATEGORIES) - reachable}"

    def test_keywords_are_lowercase_and_non_empty(self):
        for category, keywords in CATEGORIES.items():
            for keyword in keywords:
                assert keyword == keyword.lower(), f"{category}: {keyword!r} is not lowercase"
                assert keyword.rstrip("*"), f"{category}: bare wildcard would match everything"

    def test_no_duplicate_keywords_within_a_category(self):
        for category, keywords in CATEGORIES.items():
            assert len(keywords) == len(set(keywords)), f"{category} has duplicates"
