# South Dakota GIS Data Harvest — Status Report

**As of:** June 5, 2026
**Total files on disk:** 406 files across 12 categories
**Total size:** 7.45 GB
**Layers completed:** 434

**Sources:** SD GIS (sdgis.sd.gov), SD Game Fish & Parks, SD DOR Hosted Services, BLM, NRCS

---

## Section 1 — Spatial & Geometric Data

| Field | Status | Notes |
|---|---|---|
| PLSS legal grid (40-acre QQ blocks) | ✅ Have it | 17 files — quarter-quarters, sections, townships, BLM cadastral |
| County / state / city boundaries | ✅ Have it | 3 files |
| Zip code boundaries | ✅ Have it | 401 zip codes |
| Parcel polygons with acreage | ❌ Missing | See attainability below |
| Situs addresses (geocoded rooftop) | ⚠️ Needs fix | RooftopAddresses layer exists on SD server, miscategorized — one-line code fix |
| Coordinates | ✅ Derived | All layers georeferenced (EPSG:4326) |

### How to get what's missing

**Parcel polygons with acreage**
SD does not publish a statewide parcel GIS layer. Three paths exist:

1. **County scraping (free, ~2–3 weeks of work):** The majority of SD counties use [Beacon by Schneider Geospatial](https://beacon.schneidercorp.com) for public parcel search. Beacon has an undocumented but consistent API that can be scripted. Each county requires its own request but the response format is standardized. Estimated coverage: ~50 of 66 counties. Larger counties (Minnehaha, Pennington, Brown) may have their own ArcGIS servers that are faster to pull.

2. **Commercial purchase (~$3,000–$8,000 one-time):** LightBox (formerly RegridData) specializes in parcel data and has good SD rural coverage. ATTOM Data Solutions is another option. Both provide statewide coverage in a single standardized dataset with geometry, acreage, APN, and ownership.

3. **SD DOR bulk data request (free, uncertain timeline):** The SD Department of Revenue collects parcel records from all 66 counties for the RV25 system. A formal public records request may yield a bulk extract. No guarantee of GIS format.

---

## Section 2 — Ownership & Contact Details

| Field | Status | Notes |
|---|---|---|
| Owner of record (individual or entity) | ❌ Missing | See attainability below |
| Mailing address | ❌ Missing | See attainability below |
| Deed / transaction history | ❌ Missing | See attainability below |

### How to get what's missing

**Owner of record & mailing address**
This data exists at the county assessor level across all 66 SD counties. It is not aggregated at the state level in any public GIS system.

1. **County scraping via Beacon (free):** Most SD counties expose owner name, mailing address, and APN through Beacon's parcel search. Data is publicly visible but requires scripted requests per county. Same effort as parcel polygons above — these fields come bundled together.

2. **Commercial (~$3,000–$10,000):** ATTOM and LightBox both include owner name and mailing address. DataTree (First American) is commonly used in agricultural real estate specifically and has strong SD coverage.

3. **SD DOR bulk request (free, uncertain):** Same RV25 extract as above — if obtained, would include owner name, mailing address, and APN for all parcels statewide.

**Deed & transaction history**
This is fundamentally different from the above — it requires Register of Deeds data, not assessor data.

1. **County Register of Deeds (free, 66 different systems):** Each SD county maintains its own deed index. Some counties have online search portals (Laramie, iDoc, custom systems). No standard API exists. Building scrapers for all 66 is feasible but would take 4–6 weeks.

2. **Commercial (~$5,000–$15,000):** DataTree (First American) or Courthouse Retrieval System (CRS) aggregate deed records for all SD counties. These provide full chain of title, grantor/grantee, sale prices, and instrument numbers going back decades.

3. **Targeted counties only:** If only the top 15–20 agricultural counties are needed (Brown, Beadle, Codington, Day, Faulk, Hand, Hyde, Spink, etc.), custom scrapers for just those counties are realistic in 1–2 weeks.

---

## Section 3 — Tax & Assessment Details

| Field | Status | Notes |
|---|---|---|
| APN / Parcel number | ❌ Missing | See attainability below |
| Assessed land value | ❌ Missing | See attainability below |
| Improvement / building value | ❌ Missing | See attainability below |
| Tax rates by jurisdiction | ✅ Have it | RV25Data — city/jurisdiction-level tax rate lookup |
| Special tax districts (boundaries) | ✅ Have it | 21 district polygons |

> SD's RV25 property assessment system is maintained at the county level. The state GIS server exposes tax *rates* by jurisdiction but not individual parcel records.

### How to get what's missing

**APN, assessed land value, improvement value**
All three come from the same source — county assessors — and would be obtained in the same pull as ownership data above.

1. **County scraping via Beacon (free):** Beacon parcel pages include APN, assessed land value, and total assessed value. Agricultural land in SD is assessed using a capitalized income formula (not market value), so assessed value on ag land is typically 30–50% of market value. This distinction matters for farmland analysis.

2. **Commercial:** ATTOM and LightBox both carry assessed values. CoreLogic is another option with strong assessor data coverage.

3. **SD DOR RV25 bulk extract (free if obtainable):** Would be the most complete source — includes every parcel in the state with APN, owner, assessed value, property class code, and ag use classification. Contact: SD Department of Revenue, Property Tax Division, Pierre SD.

---

## Section 4 — Land Use & Property Characteristics

| Field | Status | Notes |
|---|---|---|
| Wetlands (NWI) | ✅ Strong | 2.7 GB — complete SD coverage |
| Rivers, lakes, hydro | ✅ Strong | 30 files — NHD flowlines, lakes, rivers, waterways |
| School districts | ✅ Have it | 2023-24 and 2024-25 boundaries |
| Tribal lands / reservations | ✅ Have it | 13 files — BIA lands, reservation boundaries |
| Conservation easements | ✅ Have it | NRCS + USFWS easements + conservation district boundaries |
| BLM grazing allotments | ✅ Have it | Allotment polygons, pasture polygons, Taylor Grazing Act |
| Federal land ownership | ✅ Have it | BLM SMA sub-layers (State, NPS, BIA, Forest Service) |
| Soils — county scale (STATSGO) | ✅ Have it | 14 MB — usable for regional analysis |
| Census block groups | ✅ Have it | 694 block groups statewide |
| Ag classification / use code | ❌ Missing | See attainability below |
| Zoning | ❌ Largely N/A | Most of rural SD is unzoned; not a meaningful dataset |
| Building details (sq ft, yr built) | ❌ Not in GIS | CAMA only — see attainability below |
| Soils — field scale (SSURGO) | ❌ Blocked | See attainability below |
| Flood zones (FEMA FIRM) | ❌ Missing | See attainability below |

### How to get what's missing

**Agricultural classification / use code**
SD county assessors assign property class codes (e.g., Class 2 = agricultural land). This is the single most important field for distinguishing farmland from other property types.

1. **County scraping / commercial (same pull as APN/owner above):** Ag use codes come bundled with the assessor parcel record. No separate effort required if you're already pulling parcel data.

2. **USDA NASS Cropland Data Layer (free, already scriptable):** The USDA National Agricultural Statistics Service publishes an annual 30-meter raster layer classifying every acre of the US by crop type (corn, soybeans, wheat, pasture, etc.). Available via ArcGIS REST API at `https://nassgeodata.gmu.edu/arcgis/rest/services/`. Not ownership data, but the most precise ag land-use classification available.

3. **USDA FSA Farm Tract data (partially public):** FSA maintains Common Land Unit (CLU) boundaries — individual farm field polygons tied to farm/tract numbers. Some CLU data is available publicly; detailed data requires a producer consent form. Worth investigating for large-scale farmland analysis.

**Building details (square footage, year built, bedrooms)**
This is CAMA (Computer Assisted Mass Appraisal) data — generated by county assessors for property valuation. It is not in any GIS system.

1. **County scraping / commercial:** CAMA records come from the same county assessor data pull. Beacon pages often include improvement details. Note: for agricultural land, building details are less relevant than for residential — the primary value driver is the land itself.

2. **Not critical for farmland analysis:** For most farmland research purposes, land value and ag classification matter far more than building characteristics. A farmstead with a grain bin and machine shed is valued very differently from one without, but that distinction shows up in the improvement value field (assessor data) more than in CAMA detail.

**SSURGO soils (field-scale)**
SSURGO is the most detailed soil survey available — field-scale polygons with full soil series data (drainage class, capability class, organic matter, yield potential). The NRCS ArcGIS server is actively blocking automated requests.

1. **NRCS Web Soil Survey bulk download (free, manual):** Go to [websoilsurvey.nrcs.usda.gov](https://websoilsurvey.nrcs.usda.gov) → Area of Interest → select all of SD → download as file geodatabase. Can then be converted to GeoPackage. Takes 20–30 minutes manually but gets the complete dataset.

2. **Soil Data Mart API (free, scriptable):** `https://sdmdataaccess.nrcs.usda.gov/` uses a REST/SOAP interface separate from the blocked ArcGIS server. Can return SSURGO polygons and attribute tables via SQL queries. Worth attempting as an alternative scraping target.

3. **USDA Box/AWS download (free):** NRCS publishes gSSURGO (gridded SSURGO) as annual state-level downloads. SD gSSURGO is available at [nrcs.usda.gov/resources/data-and-reports/gridded-soil-survey-geographic-gssurgo-database](https://www.nrcs.usda.gov/resources/data-and-reports/gridded-soil-survey-geographic-gssurgo-database). 10-meter resolution raster with full soil attribute tables.

**Flood zones (FEMA FIRM)**
FEMA publishes the National Flood Hazard Layer (NFHL) as a public ArcGIS REST service.

1. **Scriptable, free — add to scraper:** FEMA's NFHL service at `https://hazards.fema.gov/gis/nfhl/rest/services/public/NFHL/MapServer` can be added directly to the SERVERS list in `harvest_state.py`. SD bbox filter will limit it to SD parcels only. Estimated download: 30–60 minutes. This is the cleanest next addition.

---

## Summary: What's Attainable and How

| Missing Field | Attainable? | Effort | Best Method |
|---|---|---|---|
| Parcel polygons | ✅ Yes | Medium | County scraping (Beacon) or commercial (LightBox) |
| Situs address | ✅ Yes — already on server | Trivial | One-line code fix, re-run scraper |
| Owner of record | ✅ Yes | Medium | Same pull as parcels — Beacon or ATTOM |
| Mailing address | ✅ Yes | Medium | Same pull |
| APN / Parcel number | ✅ Yes | Medium | Same pull |
| Assessed land value | ✅ Yes | Medium | Same pull; or SD DOR bulk request |
| Improvement value | ✅ Yes | Medium | Same pull |
| Ag use code | ✅ Yes | Medium | Same pull + NASS Cropland Data Layer |
| Deed / transaction history | ✅ Yes | High | Commercial (DataTree) or county ROD scraping |
| Building details (CAMA) | ✅ Yes | Medium | Same assessor pull |
| SSURGO soils | ✅ Yes | Low | Manual WSS download or gSSURGO state file |
| Flood zones | ✅ Yes | Trivial | Add FEMA NFHL to scraper, re-run |
| Zoning | ⚠️ Partial | Low | Most rural SD is unzoned — not meaningful statewide |

**Key insight:** The parcel/ownership/assessment fields (Sections 1–3) all come from the same county assessor data source. One well-targeted scraping pass across SD's 66 counties — or a single commercial purchase — gets all of them at once.

---

## File Structure

```
data/
  agricultural/     3 files       3 MB    BLM grazing allotments, Taylor Grazing Act
  boundaries/       3 files      14 MB    County, state, zip code boundaries
  census/           2 files     152 MB    Block groups, MS4 census areas
  conservation/     2 files       3 MB    NRCS easements, conservation district boundaries
  hydro/           30 files   4,434 MB    NWI wetlands, rivers, lakes, waterways
  landcover/        1 file        1 MB    BLM land use planning boundaries
  other/          322 files     928 MB    Legacy files from before filtering
  parcels/          4 files       2 MB    Special tax districts, city bounds, tax rate data
  plss/            17 files   2,022 MB    QQ sections, townships, BLM PLSS cadastral
  roads/            6 files      35 MB    Broadband coverage (legacy)
  schools/          3 files      11 MB    School district boundaries (2023-24, 2024-25)
  tribal/          13 files      23 MB    BIA lands, reservation boundaries, tribal areas
```

---

## Sources

| Server | Coverage | Status |
|---|---|---|
| SD GIS (`sdgis.sd.gov/arcgis1`) | SD state layers | ✅ Complete |
| SD Game, Fish & Parks (`ert.gfp.sd.gov`) | Wildlife + environmental | ✅ Complete (filtered) |
| SD Hosted Services (`sdgis.sd.gov/host`) | DOR, PLSS, boundaries | ✅ Complete |
| BLM Cadastral (`gis.blm.gov/Cadastral`) | PLSS survey grid | ✅ Complete |
| BLM Lands (`gis.blm.gov/lands`) | Federal land ownership | ✅ Mostly complete |
| BLM Range (`gis.blm.gov/range`) | Grazing allotments | ✅ Complete |
| FEMA NFHL (`hazards.fema.gov`) | Flood zones | ⚠️ Not yet added to scraper |
| NRCS Soils (`nrcsgeoservices.sc.egov.usda.gov`) | SSURGO soils | ❌ Blocking — use WSS bulk download instead |
| NRCS Easements | ACEP / wetland reserve easements | ❌ Blocking — same server |
| NRCS Land Use | Land capability, crop potential | ❌ Blocking — same server |
| County assessors (×66) | Parcels, ownership, assessed values | ⚠️ Not yet scraped |
