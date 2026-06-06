# ╔══════════════════════════════════════╗
# ║  Ryan Wetzstein                      ║
# ║  ArcGIS Parcel Harvester             ║
# ║  June 2026                           ║
# ╚══════════════════════════════════════╝
"""
categorize.py — Layer name → data category classifier.

Maps an ArcGIS layer name or service slug to one of 12 target data
categories using keyword matching. Categories align to the four sections
of a standard farmland parcel dataset:

  Section 1 — Spatial & Geometric:   parcels, plss, boundaries, census
  Section 2 — Ownership & Contact:   parcels
  Section 3 — Tax & Assessment:      parcels
  Section 4 — Land Use & Char.:      soils, agricultural, conservation,
                                     landcover, flood, hydro, schools, tribal

Returns "other" when no keyword matches — those layers are skipped by
the harvest loop (but not marked done, so re-categorization is possible
by improving the keyword lists below).
"""

# ── Category keyword registry ──────────────────────────────────────────────────
# Each category maps to a list of lowercase substrings. A layer is assigned
# to the first category whose keyword list contains a match anywhere in the
# normalized layer name/slug. Order matters — more specific categories should
# come before broader ones to avoid false positives.

CATEGORIES = {

    # ── Sections 1-3: Parcel / ownership / tax ───────────────────────────────
    # Catches parcel boundaries, ownership records, assessor data, and tax
    # district layers from state DOR/assessor systems.
    "parcels": [
        "parcel", "ownership", "cadastre", "tax", "property",
        "dor", "rv25", "assessor", "deed", "apn", "taxmatch",
    ],

    # ── Section 1: Public Land Survey System grid ────────────────────────────
    # PLSS provides the legal township/range/section framework that all
    # rural property descriptions reference.
    "plss": [
        "plss", "cadnsdi", "quarter_quarter", "quarter_section",
        "plss_section", "plss_township",
    ],

    # ── Section 1: Administrative & political boundaries ─────────────────────
    # County, city, state, and zip code boundaries used for spatial joins
    # and jurisdictional lookups.
    "boundaries": [
        "boundary_county", "boundary_state", "boundary_city",
        "city_boundary", "municipal", "state_boundary",
        "countiesplss", "county_boundaries", "zip_code", "zip_codes",
    ],

    # ── Section 4: Soils ─────────────────────────────────────────────────────
    # USDA NRCS soil survey data (SSURGO field-scale, STATSGO regional).
    # Critical for evaluating farmland productivity and capability class.
    "soils": [
        "soil", "ssurgo", "statsgo", "gssurgo", "mupolygon",
        "mapunit", "survey_area",
    ],

    # ── Section 4: Agricultural land use ─────────────────────────────────────
    # Farm tracts, grazing allotments, cropland classification, and
    # irrigation infrastructure layers.
    "agricultural": [
        "farm", "ranch", "crop", "grain", "irrigat", "livestock",
        "allotment", "pasture", "graz", "agriculture", "agr_",
        "mlra", "major_land_resource", "cropland", "taylor_grazing",
    ],

    # ── Section 4: Conservation easements & programs ─────────────────────────
    # NRCS easements, ACEP enrollments, wildlife management areas, and
    # other voluntary land protection programs that affect use rights.
    "conservation": [
        "conservation", "easement", "nrcs", "bmp", "wetland_reserve",
        "wre", "acep", "usfws", "game_production", "nature_conservancy",
    ],

    # ── Section 4: Land cover & federal land ownership ───────────────────────
    # NLCD land cover classifications, zoning, BLM/USFS surface management,
    # and federal land status layers.
    "landcover": [
        "landcover", "land_cover", "landuse", "land_use", "nlcd",
        "vegetation", "zoning", "federal_land", "land_use_plan",
        "surface_mgmt", "surface_management", "sma_natl", "land_stewardship",
    ],

    # ── Section 4: Flood zones ───────────────────────────────────────────────
    # FEMA FIRM flood zone maps and special flood hazard areas (SFHA).
    # Important for insurance requirements and lender due diligence.
    "flood": [
        "flood", "fema", "firm", "floodplain", "sfha", "nfhl",
    ],

    # ── Section 4: Hydrology & wetlands ─────────────────────────────────────
    # National Wetlands Inventory (NWI), NHD stream networks, HUC watersheds,
    # and other water feature layers.
    "hydro": [
        "wetland", "nwi", "riparian", "huc", "watershed",
        "river", "lake", "stream", "waterway", "waterbody",
        "hydro", "nhd", "waterways",
    ],

    # ── Section 4: School & special tax districts ────────────────────────────
    # School district boundaries and special taxing districts that appear
    # on property tax bills and affect land value.
    "schools": [
        "school_and_public", "school_district", "schooldistrict",
        "public_land", "special_tax_district",
    ],

    # ── Section 4: Tribal lands ──────────────────────────────────────────────
    # Tribal nation boundaries and reservation lands, which carry distinct
    # ownership, jurisdictional, and leasing considerations.
    "tribal": [
        "tribe", "tribal", "reservation", "nation", "sioux",
        "lakota", "oglala", "rosebud", "indian",
    ],

    # ── Section 1: Census geography ──────────────────────────────────────────
    # Census tracts, block groups, and demographic boundaries used for
    # population and market analysis.
    "census": [
        "census", "tract", "block_group", "demographic",
        "population", "acs",
    ],
}


def categorize(text):
    """
    Classify a layer name or service slug into a data category.

    Normalizes the input text (lowercase, spaces/hyphens → underscores)
    then checks each category's keyword list for a substring match.
    Returns the first matching category, or "other" if none match.

    Args:
        text: Layer name, service slug, or any descriptive string to classify.

    Returns:
        Category name string, e.g. "parcels", "soils", or "other".

    Example:
        >>> categorize("SD_Hosted_DOR_Parcels_FeatureServer / Tax Parcels")
        'parcels'
        >>> categorize("Wildlife Habitat Distribution")
        'other'
    """
    # Normalize: lowercase and collapse spaces/hyphens to underscores so
    # "School District" and "school_district" both match the keyword.
    text = text.lower().replace(" ", "_").replace("-", "_")

    for category, keywords in CATEGORIES.items():
        if any(k in text for k in keywords):
            return category

    return "other"
