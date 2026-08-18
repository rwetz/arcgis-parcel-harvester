"""Classify an ArcGIS layer name into one of twelve farmland data categories.

The classifier is deliberately keyword-based rather than statistical. Layer names
on public GIS servers are short, abbreviation-heavy, and inconsistent between
agencies, so there is nothing for a model to learn from; what actually works is a
curated vocabulary maintained by someone who knows the domain.

Two rules make that vocabulary behave predictably:

**Keywords match on token boundaries, not raw substrings.** A naive
``"dor" in name`` check files every *corridor* layer under parcels, and
``"indian" in name`` files every *Indiana* layer under tribal. Keywords here must
begin and end at a word boundary unless they are written with a trailing ``*``,
which marks an intentional stem (``graz*`` covers grazing and grazed).

**The longest matching keyword wins, not the first category declared.** Without
this, ``special_tax_district`` matches the parcels keyword ``tax`` before it ever
reaches the schools keyword that describes it exactly. Specificity beats
declaration order; ties fall back to declaration order so results stay
deterministic.
"""

from __future__ import annotations

import re
from functools import lru_cache

#: Keyword vocabulary per category.
#:
#: A bare keyword must match a whole token: ``tax`` matches "Tax_Rates" but not
#: "Taxonomy". A trailing ``*`` makes it a stem: ``graz*`` matches "Grazing".
#: Multi-word keywords use underscores; input is normalised to match.
#:
#: Formatting is frozen below: one keyword per line would run to 250 lines and
#: bury the grouping that makes this vocabulary reviewable by someone checking it
#: against a server's actual layer names.
# fmt: off
CATEGORIES: dict[str, list[str]] = {
    # Sections 1 to 3 of a parcel dataset: geometry, ownership, and assessment
    # all arrive together from county assessor and state revenue systems.
    "parcels": [
        "parcel*", "ownership", "owner", "property",
        # "cadastre" is the land registry sense of the word. Note that
        # "cadastral" is deliberately absent: see the plss entry below.
        "cadastre*",
        "tax", "tax_district*", "tax_rate*", "taxroll", "taxmatch",
        "dor", "rv25", "assessor", "assessment", "deed*", "apn",
    ],
    # Section 1: the legal township/range/section framework that every rural
    # property description in the US is written against.
    #
    # "cadastral" lives here rather than under parcels because in US federal
    # usage it names the survey framework, not the registry: BLM's Cadastral
    # Survey program publishes the PLSS grid, and its CadNSDI standard is the
    # PLSS data model. Filing those layers under parcels would put the survey
    # grid where the ownership records belong.
    "plss": [
        "plss*", "cadastral*", "cadnsdi", "quarter_quarter", "quarter_section",
        "township*", "section_line*", "survey_grid",
    ],
    # Section 1: administrative geography used for spatial joins.
    "boundaries": [
        "boundary*", "boundaries", "county_boundar*", "state_boundar*",
        "city_boundar*", "municipal*", "corporate_limit*",
        "zip_code*", "zipcode*", "jurisdiction*",
    ],
    # Section 4: USDA soil surveys. Capability class and productivity index are
    # the primary drivers of farmland value.
    "soils": [
        "soil*", "ssurgo", "gssurgo", "statsgo", "mupolygon", "mapunit",
        "survey_area", "land_capability",
    ],
    # Section 4: working agricultural land use.
    "agricultural": [
        "farm*", "ranch*", "crop*", "cropland", "grain*", "irrigat*",
        "livestock", "allotment*", "pasture*", "graz*", "agricultur*",
        "agr_", "mlra", "major_land_resource", "taylor_grazing",
    ],
    # Section 4: voluntary protection programmes that bind future land use and
    # therefore travel with the title.
    "conservation": [
        "conservation*", "easement*", "nrcs", "acep", "bmp",
        "wetland_reserve", "wre", "usfws", "game_production",
        "nature_conservancy",
    ],
    # Section 4: land cover classification and federal surface management.
    "landcover": [
        "landcover", "land_cover", "landuse", "land_use", "land_use_plan*",
        "nlcd", "vegetation", "zoning", "federal_land*", "public_land*",
        "surface_mgmt", "surface_management", "sma_natl", "land_stewardship",
    ],
    # Section 4: FEMA flood hazard, which drives insurance and lender terms.
    "flood": [
        "flood*", "fema", "firm", "sfha", "nfhl",
    ],
    # Section 4: water features, wetlands, and watersheds.
    "hydro": [
        "wetland*", "nwi", "riparian", "huc*", "watershed*", "river*",
        "lake*", "stream*", "waterway*", "waterbody*", "hydro*", "nhd",
        "aquifer*",
    ],
    # Section 4: districts that appear as line items on a property tax bill.
    "schools": [
        "school*", "school_district*", "schooldistrict", "school_and_public",
        "special_tax_district*", "special_district*",
    ],
    # Section 4: tribal land carries distinct jurisdiction and leasing rules.
    "tribal": [
        "tribe*", "tribal*", "reservation*", "indian", "indian_land*",
        "indian_reservation*", "bia_", "sioux", "lakota", "oglala", "rosebud",
    ],
    # Section 1: census geography for population and market analysis.
    "census": [
        "census*", "tract*", "block_group*", "blockgroup*",
        "demographic*", "population", "acs",
    ],
}
# fmt: on

#: One-line summary per category, used by the CLI and kept beside the keywords so
#: the two cannot drift apart.
CATEGORY_DESCRIPTIONS: dict[str, str] = {
    "parcels": "Parcel boundaries, ownership records, tax districts and rates",
    "plss": "Public Land Survey System grid: sections, townships, quarter-quarters",
    "boundaries": "County, state, city, zip code, and administrative boundaries",
    "census": "Census tracts, block groups, demographic areas",
    "soils": "USDA soil surveys (SSURGO, STATSGO, gSSURGO)",
    "agricultural": "Cropland, grazing allotments, farm tracts, irrigation",
    "conservation": "Conservation easements, districts, and reserve programmes",
    "landcover": "Land use and land cover classification, federal surface management",
    "flood": "FEMA flood hazard zones",
    "hydro": "Wetlands (NWI), rivers, streams, lakes, watersheds",
    "schools": "School district and special tax district boundaries",
    "tribal": "Tribal lands and reservation boundaries",
}

#: The full set of categories the harvester will save. Anything else is "other".
ALL_CATEGORIES: frozenset[str] = frozenset(CATEGORIES)

#: Sentinel returned when nothing matches. Layers classified as "other" are not
#: saved and are not recorded as done, so improving the vocabulary above and
#: re-running will pick them up.
UNCATEGORIZED = "other"

_NORMALISE = re.compile(r"[^a-z0-9]+")


def _compile_rules() -> list[tuple[re.Pattern[str], int, int, str]]:
    """Build (pattern, keyword length, declaration order, category) tuples.

    Sorting by length descending and order ascending at build time means
    :func:`categorize` can return on its first match.
    """
    rules: list[tuple[re.Pattern[str], int, int, str]] = []
    for order, (category, keywords) in enumerate(CATEGORIES.items()):
        for keyword in keywords:
            stem = keyword.endswith("*")
            literal = keyword.rstrip("*")
            # Left boundary always; right boundary only for non-stem keywords.
            # "_" counts as a boundary because normalisation joins words with it.
            trailing = "" if stem else r"(?![a-z0-9])"
            pattern = re.compile(rf"(?<![a-z0-9]){re.escape(literal)}{trailing}")
            rules.append((pattern, len(literal), order, category))
    rules.sort(key=lambda rule: (-rule[1], rule[2]))
    return rules


_RULES = _compile_rules()


def normalize(text: str) -> str:
    """Lowercase ``text`` and collapse every run of punctuation to one ``_``.

    "SD Hosted / DOR-Parcels (2024)" becomes "sd_hosted_dor_parcels_2024_", so a
    single boundary rule covers spaces, slashes, hyphens, and parentheses alike.
    """
    return _NORMALISE.sub("_", text.lower())


@lru_cache(maxsize=4096)
def categorize(text: str) -> str:
    """Return the data category for a layer name, or ``"other"``.

    Args:
        text: A layer name, service slug, or the two joined together. Passing
            both gives the classifier more to work with, since service names
            often carry the subject ("DOR_Parcels") while layer names carry only
            a generic label ("Layer 0").

    Returns:
        A key of :data:`CATEGORIES`, or :data:`UNCATEGORIZED`.

    Examples:
        >>> categorize("SD_Hosted_DOR_Parcels / Tax Parcels")
        'parcels'
        >>> categorize("Special Tax Districts")   # not parcels: longest match wins
        'schools'
        >>> categorize("US 12 Wildlife Corridor")  # not parcels: 'dor' is not a token
        'other'
        >>> categorize("Indiana County Boundaries")  # not tribal: 'indian' is not a token
        'boundaries'
    """
    haystack = normalize(text)
    for pattern, _length, _order, category in _RULES:
        if pattern.search(haystack):
            return category
    return UNCATEGORIZED
