# GIS Farmland Parcel Harvester

Scrapes ArcGIS FeatureLayer data relevant to farmland parcel research from state and national GIS servers. Works for any US state.

## Quick Start

```bash
# Run from the sd-gis-harvester/ directory
python scripts/harvest.py --state SD
```

The script prints a full pre-run summary — servers, bounding box, output directory, resume status — and asks for confirmation before downloading anything.

---

## Usage

```
python scripts/harvest.py --state <STATE> [options]
```

### Arguments

| Flag | Short | Description |
|---|---|---|
| `--state STATE` | `-s` | **Required.** 2-letter abbreviation (`SD`) or full name (`South Dakota`) |
| `--output DIR` | `-o` | Root output directory. Default: `data/<STATE>/` |
| `--categories CAT ...` | `-c` | Limit to specific data categories (space-separated). Default: all 12 |
| `--yes` | `-y` | Skip the confirmation prompt and start immediately |
| `--dry-run` | | Enumerate services and print what would be downloaded — writes nothing |

### Examples

```bash
# South Dakota — full harvest, confirm before starting
python scripts/harvest.py --state SD

# Texas — full name also works
python scripts/harvest.py --state Texas

# Montana — skip confirmation
python scripts/harvest.py --state MT --yes

# Colorado — parcels, PLSS, and boundaries only
python scripts/harvest.py --state CO --categories parcels plss boundaries

# North Dakota — see what would be downloaded without fetching anything
python scripts/harvest.py --state ND --dry-run

# South Dakota — use the original flat data/ directory (backward compat)
python scripts/harvest.py --state SD --output data/
```

---

## Data Categories

| Category | Contents |
|---|---|
| `parcels` | Parcel boundaries, tax districts, ownership records |
| `plss` | Public Land Survey System grid (sections, townships, quarter-quarters) |
| `boundaries` | County, state, city, zip code, administrative boundaries |
| `census` | Census block groups, demographic areas |
| `soils` | Soil survey data (STATSGO/SSURGO) |
| `agricultural` | BLM grazing allotments, cropland |
| `conservation` | Conservation easements, districts |
| `landcover` | Land use and land cover classification |
| `flood` | FEMA flood zones |
| `hydro` | Wetlands (NWI), rivers, streams, watersheds |
| `schools` | School district boundaries |
| `tribal` | Tribal lands and reservations |

---

## Data Sources

### National Servers (all states, filtered to state bounding box)

| Label | Server | Coverage |
|---|---|---|
| NRCS-Soils | `nrcsgeoservices.sc.egov.usda.gov/.../soils` | USDA soil surveys |
| NRCS-Easements | `nrcsgeoservices.sc.egov.usda.gov/.../easements` | USDA conservation easements |
| NRCS-LandUse | `nrcsgeoservices.sc.egov.usda.gov/.../land_use_land_cover` | Land use/cover |
| BLM-Cadastral | `gis.blm.gov/.../Cadastral` | PLSS survey grid |
| BLM-Lands | `gis.blm.gov/.../lands` | Federal land ownership |
| BLM-Range | `gis.blm.gov/.../range` | Grazing allotments |

### State-Specific Servers (South Dakota — pre-configured)

| Label | Server | Contents |
|---|---|---|
| SD-GIS | `sdgis.sd.gov/arcgis1/rest/services` | Parcels, boundaries, admin layers |
| SD-GFP | `ert.gfp.sd.gov/arcgis/rest/services` | Game, Fish & Parks — wildlife, wetlands |
| SD-Hosted | `sdgis.sd.gov/host/rest/services/Hosted` | DOR parcels/tax, PLSS, conservation districts |

---

## Output

Files are saved as **GeoPackage (.gpkg)** in CRS **EPSG:4326** (WGS84):

```
data/<STATE>/
├── parcels/
│   └── <service_slug>_<layer_id>_<layer_name>.gpkg
├── plss/
├── boundaries/
├── soils/
├── agricultural/
├── conservation/
├── landcover/
├── flood/
├── hydro/
├── schools/
├── tribal/
├── census/
└── progress.json        ← resume tracking
```

Progress is saved after every layer, so interrupted runs resume automatically.

---

## Adding a New State

National servers (NRCS/BLM) already work for every state via bounding-box filtering. To also pull from a state's own GIS portal:

1. Open `scripts/config/states.json`
2. Find the state entry (e.g. `"TX": { ... }`)
3. Add entries to `state_servers`:

```json
"TX": {
  "name": "Texas",
  "abbrev": "TX",
  "bbox": [-106.65, 25.84, -93.51, 36.50],
  "state_servers": [
    {
      "crawl_root": "https://txgis.example.gov/arcgis/rest/services",
      "server_base": null,
      "label": "TX-GIS",
      "description": "Texas GIS Portal",
      "bbox_filter": false
    }
  ]
}
```

Then run: `python scripts/harvest.py --state TX`

> **Tip:** Use `python scripts/harvest.py --state TX --dry-run` first to confirm the server is reachable and enumerate available layers before committing to a full download.

---

## Other Scripts

| Script | Purpose |
|---|---|
| `scripts/harvest_state.py` | Deprecated — redirects to `harvest.py --state SD` |
| `scripts/merge.py` | Concatenates all parcel `.gpkg` files into one statewide file |
| `scripts/discover_arcgis.py` | Searches for state GIS/ArcGIS URLs to help discover new servers |
| `scripts/categorize.py` | Layer name → category keyword classifier (state-agnostic) |

---

## Python Environment

Requires Python 3.13+ with `requests` and `geopandas`. A virtual environment keeps
the dependencies isolated and works the same on Linux, macOS, and Windows:

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/harvest.py --state SD
```

If you see `No module named 'requests'`, the script is running under a different
interpreter than the one you installed into — activate the venv (or invoke its
`python` directly) and retry.
