"""Enable ``python -m arcgis_harvester`` alongside the installed console script."""

from arcgis_harvester.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
