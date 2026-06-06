# ╔══════════════════════════════════════╗
# ║  Ryan Wetzstein                      ║
# ║  ArcGIS Parcel Harvester             ║
# ║  June 2026                           ║
# ╚══════════════════════════════════════╝
"""
counties.py — South Dakota county reference list.

All 66 South Dakota county names, in alphabetical order. Provided as
reference data for county-level filtering or validation. Not currently
used in the main harvest pipeline (geographic bounding boxes handle
spatial filtering), but available for county-specific query logic.

For other states, county lists can be sourced from the US Census Bureau
TIGER/Line shapefiles or the FIPS county code database.
"""

# All 66 South Dakota counties, alphabetical order.
COUNTIES = [
    "Aurora",
    "Beadle",
    "Bennett",
    "Bon Homme",
    "Brookings",
    "Brown",
    "Brule",
    "Buffalo",
    "Butte",
    "Campbell",
    "Charles Mix",
    "Clark",
    "Clay",
    "Codington",
    "Corson",
    "Custer",
    "Davison",
    "Day",
    "Deuel",
    "Dewey",
    "Douglas",
    "Edmunds",
    "Fall River",
    "Faulk",
    "Grant",
    "Gregory",
    "Haakon",
    "Hamlin",
    "Hand",
    "Hanson",
    "Harding",
    "Hughes",
    "Hutchinson",
    "Hyde",
    "Jackson",
    "Jerauld",
    "Jones",
    "Kingsbury",
    "Lake",
    "Lawrence",
    "Lincoln",
    "Lyman",
    "Marshall",
    "McCook",
    "McPherson",
    "Meade",
    "Mellette",
    "Miner",
    "Minnehaha",
    "Moody",
    "Oglala Lakota",
    "Pennington",
    "Perkins",
    "Potter",
    "Roberts",
    "Sanborn",
    "Spink",
    "Stanley",
    "Sully",
    "Todd",
    "Tripp",
    "Turner",
    "Union",
    "Walworth",
    "Yankton",
    "Ziebach",
]
