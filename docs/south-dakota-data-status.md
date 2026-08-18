# South Dakota Harvest: Data Status

What a full South Dakota harvest actually obtained, what is missing, and what
each remaining field would cost to acquire.

**As of:** June 5, 2026
**Result:** 434 layers completed, 406 files on disk, 7.45 GB across 12 categories
**Sources:** SD GIS, SD Game Fish and Parks, SD DOR hosted services, BLM, NRCS

The short version: everything that exists in a public GIS server was obtained.
The gaps are all in one place. Parcel geometry, ownership, and assessment values
are held by South Dakota's 66 individual county assessors and are not aggregated
into any state GIS system, so no amount of scraping the state portal will produce
them. One well-targeted pass across the counties, or one commercial purchase,
closes all of Sections 1 through 3 at once.

## Section 1: Spatial and geometric data

| Field | Status | Notes |
|---|---|---|
| PLSS legal grid (40-acre quarter-quarters) | Complete | 17 files: quarter-quarters, sections, townships, BLM cadastral |
| County, state, city boundaries | Complete | 3 files |
| Zip code boundaries | Complete | 401 zip codes |
| Coordinates | Complete | Every layer georeferenced to EPSG:4326 |
| Situs addresses (geocoded) | Available, not yet pulled | A RooftopAddresses layer exists on the SD server but was classified into the wrong category. A vocabulary entry fixes it. |
| Parcel polygons with acreage | Missing | See below |

### Parcel polygons with acreage

South Dakota publishes no statewide parcel GIS layer. Three paths exist.

1. **County scraping, free, roughly 2 to 3 weeks of work.** Most SD counties use
   [Beacon by Schneider Geospatial](https://beacon.schneidercorp.com) for public
   parcel search. Beacon has an undocumented but consistent request format that
   can be scripted, and the response shape is standardised across counties.
   Realistic coverage is around 50 of 66. The larger counties (Minnehaha,
   Pennington, Brown) run their own ArcGIS servers, which are faster to pull and
   would work with this harvester directly.
2. **Commercial purchase, roughly $3,000 to $8,000 one time.** LightBox
   (formerly Regrid) has good SD rural coverage. ATTOM Data Solutions is the
   other main option. Both deliver statewide geometry, acreage, APN, and
   ownership as one standardised dataset.
3. **SD DOR bulk records request, free, uncertain timeline.** The Department of
   Revenue collects parcel records from all 66 counties for the RV25 system. A
   formal public records request may yield a bulk extract, with no guarantee of
   GIS format.

## Section 2: Ownership and contact details

| Field | Status | Notes |
|---|---|---|
| Owner of record | Missing | County assessor data, not aggregated at state level |
| Mailing address | Missing | Same source as owner of record |
| Deed and transaction history | Missing | Register of Deeds data, a different source again |

### Owner of record and mailing address

Both come from the county assessors, bundled with the parcel geometry above, so
they cost no additional effort once that pull is underway.

1. **Beacon scraping, free.** Most SD counties expose owner name, mailing
   address, and APN through Beacon parcel search.
2. **Commercial, roughly $3,000 to $10,000.** ATTOM and LightBox both include
   owner name and mailing address. DataTree (First American) is common in
   agricultural real estate specifically and has strong SD coverage.
3. **SD DOR bulk request, free if obtainable.** The same RV25 extract as above.

### Deed and transaction history

This is a genuinely separate problem: it needs Register of Deeds records, not
assessor records.

1. **County Registers of Deeds, free, 66 separate systems.** Each county
   maintains its own deed index. Some have online portals, on several different
   platforms. There is no standard API. Building scrapers for all 66 is feasible
   but is 4 to 6 weeks of work.
2. **Commercial, roughly $5,000 to $15,000.** DataTree or Courthouse Retrieval
   System aggregate deed records statewide, giving full chain of title,
   grantor and grantee, sale prices, and instrument numbers going back decades.
3. **Targeted counties only.** Limiting to the top 15 to 20 agricultural counties
   (Brown, Beadle, Codington, Day, Faulk, Hand, Hyde, Spink and similar) brings
   custom scrapers back into a 1 to 2 week range.

## Section 3: Tax and assessment details

| Field | Status | Notes |
|---|---|---|
| Tax rates by jurisdiction | Complete | RV25Data, city and jurisdiction level lookup |
| Special tax districts | Complete | 21 district polygons |
| APN / parcel number | Missing | County assessor data |
| Assessed land value | Missing | County assessor data |
| Improvement / building value | Missing | County assessor data |

The state GIS server exposes tax *rates* by jurisdiction but not individual
parcel records. All three missing fields come from the county assessors and
would arrive in the same pull as ownership above.

One detail worth carrying into any analysis: South Dakota assesses agricultural
land on a capitalised income formula rather than market value, so assessed value
on ag land typically runs 30 to 50 percent of market value. Comparing assessed
values across ag and non-ag parcels without accounting for this is misleading.

## Section 4: Land use and property characteristics

| Field | Status | Notes |
|---|---|---|
| Wetlands (NWI) | Complete | 2.7 GB, full SD coverage |
| Rivers, lakes, hydrology | Complete | 30 files: NHD flowlines, lakes, rivers, waterways |
| School districts | Complete | 2023-24 and 2024-25 boundaries |
| Tribal lands and reservations | Complete | 13 files: BIA lands, reservation boundaries |
| Conservation easements | Complete | NRCS and USFWS easements, conservation district boundaries |
| BLM grazing allotments | Complete | Allotment and pasture polygons, Taylor Grazing Act areas |
| Federal land ownership | Complete | BLM surface management sub-layers (State, NPS, BIA, Forest Service) |
| Soils, county scale (STATSGO) | Complete | 14 MB, usable for regional analysis |
| Census block groups | Complete | 694 block groups statewide |
| Zoning | Not applicable | Most of rural SD is unzoned; not a meaningful statewide dataset |
| Agricultural use code | Missing | County assessor data |
| Building details (square footage, year built) | Missing | CAMA data, not in any GIS system |
| Soils, field scale (SSURGO) | Blocked | NRCS server rejects automated requests |
| Flood zones (FEMA FIRM) | Missing | Available and scriptable, not yet added |

### Agricultural classification and use code

County assessors assign property class codes, where Class 2 is agricultural land.
This is the single most valuable field for separating farmland from other
property types.

1. **Bundled with the assessor pull.** No separate effort if parcel data is
   already being collected.
2. **USDA NASS Cropland Data Layer, free and scriptable.** An annual 30-metre
   raster classifying every acre in the US by crop type, published at
   `https://nassgeodata.gmu.edu/arcgis/rest/services/`. Not ownership data, but
   the most precise land-use classification available.
3. **USDA FSA Common Land Unit boundaries, partly public.** Individual farm field
   polygons tied to farm and tract numbers. Some is public; detailed data
   requires producer consent.

### SSURGO soils, field scale

SSURGO is the detailed survey: field-scale polygons with drainage class,
capability class, organic matter, and yield potential. The NRCS ArcGIS server
resets the connection for automated clients.

1. **Web Soil Survey bulk download, free, manual.** Select South Dakota as the
   area of interest at [websoilsurvey.nrcs.usda.gov](https://websoilsurvey.nrcs.usda.gov)
   and download a file geodatabase, then convert to GeoPackage. Around 30 minutes
   of manual work for the complete dataset.
2. **Soil Data Access, free and scriptable.**
   [sdmdataaccess.nrcs.usda.gov](https://sdmdataaccess.nrcs.usda.gov) is a
   separate REST and SOAP interface from the blocked ArcGIS server, and returns
   SSURGO polygons and attributes via SQL queries. The most promising automated
   route.
3. **gSSURGO state downloads, free.** NRCS publishes gridded SSURGO as annual
   state-level files: 10-metre raster with full soil attribute tables.

### Flood zones (FEMA FIRM)

The cleanest remaining addition. FEMA publishes the National Flood Hazard Layer
as a public ArcGIS REST service at
`https://hazards.fema.gov/gis/nfhl/rest/services/public/NFHL/MapServer`, which is
exactly the shape this harvester consumes. Adding it to the national server list
in `states.json` and re-running is an hour of work including the download. Probe
it first:

```bash
arcgis-harvest probe https://hazards.fema.gov/gis/nfhl/rest/services/public/NFHL/MapServer
```

### Building details (CAMA)

Computer Assisted Mass Appraisal records, generated by county assessors for
valuation. Not present in any GIS system, and bundled with the assessor pull if
wanted. For farmland analysis this matters less than it does for residential: the
land itself is the value driver, and the presence of a grain bin or machine shed
shows up in the improvement value field without needing the CAMA detail.

## Summary of what is attainable

| Missing field | Effort | Best method |
|---|---|---|
| Situs address | Trivial | Already on the server; fix the category vocabulary and re-run |
| Flood zones | Trivial | Add FEMA NFHL to the national server list and re-run |
| SSURGO soils | Low | Soil Data Access API, or a manual Web Soil Survey download |
| Parcel polygons | Medium | Beacon county scraping, or commercial (LightBox) |
| Owner of record | Medium | Same pull as parcels |
| Mailing address | Medium | Same pull as parcels |
| APN / parcel number | Medium | Same pull as parcels |
| Assessed land value | Medium | Same pull as parcels, or SD DOR bulk request |
| Improvement value | Medium | Same pull as parcels |
| Agricultural use code | Medium | Same pull, plus NASS Cropland Data Layer |
| Building details (CAMA) | Medium | Same pull as parcels |
| Deed and transaction history | High | Commercial (DataTree), or 66 county Register of Deeds scrapers |
| Zoning | Not applicable | Most of rural SD is unzoned |

## Files produced

| Category | Files | Size | Contents |
|---|---|---|---|
| hydro | 30 | 4,434 MB | NWI wetlands, rivers, lakes, waterways |
| plss | 17 | 2,022 MB | Quarter-quarter sections, townships, BLM cadastral |
| census | 2 | 152 MB | Block groups, MS4 census areas |
| tribal | 13 | 23 MB | BIA lands, reservation and tribal area boundaries |
| boundaries | 3 | 14 MB | County, state, and zip code boundaries |
| schools | 3 | 11 MB | School district boundaries, 2023-24 and 2024-25 |
| agricultural | 3 | 3 MB | BLM grazing allotments, Taylor Grazing Act areas |
| conservation | 2 | 3 MB | NRCS easements, conservation district boundaries |
| parcels | 4 | 2 MB | Special tax districts, city bounds, tax rate data |
| landcover | 1 | 1 MB | BLM land use planning boundaries |

Counts are from the original harvest, which ran before the classifier was
rewritten. That version matched keywords as raw substrings and filed several
hundred layers into a catch-all `other` directory, including some that belonged
in the categories above. The current vocabulary matches on token boundaries and
resolves overlaps by specificity, so a re-run classifies these correctly. Two
concrete cases: special tax districts were filed under `parcels` because the
`tax` keyword matched before `special_tax_district` was ever reached, and the BLM
cadastral layers were the reverse problem, since `cadastral` in federal usage
names the PLSS survey grid rather than the land registry.
