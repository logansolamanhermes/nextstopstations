# Next Stop Stations

Station and exit index for every city with a metro, light-metro or urban
rapid-transit network — one row per **(line, station, exit)**.

**Explorer:** https://logansolamanhermes.github.io/nextstopstations/

| File | What it is |
| --- | --- |
| `docs/index.html` | Browse by country → city, search any station/line/exit, per-city coverage |
| `metro_stations_exits.csv` | The flat dataset (UTF-8 + BOM, opens cleanly in Excel) |
| `coverage.csv` | Per-city station / exit counts so a thin city reads as thin |
| `data/` | One JSON per city: stations, their lines, their exits |

## Status: rebuild in progress

The first published version of this dataset had a **contamination bug**: each city was
extracted from a **bounding box**, and the boxes overlapped. Hong Kong's rectangle ran
north to 22.57°N, straight into Shenzhen, so its file carried 131 Shenzhen stations
(Bao'an Center, Chegongmiao, Civic Center, Chiwan…). Nine other city pairs overlapped
the same way: Guangzhou/Dongguan, Guangzhou/Foshan, Suzhou/Wuxi, Delhi/Gurugram,
Delhi/Noida, Mumbai/Navi Mumbai, Tokyo/Yokohama, Seoul/Gimpo, Taipei/New Taipei.

The rebuild fixes the cause:

1. **Administrative area, not bbox.** Every city is clipped to its OSM
   `boundary=administrative` relation (`area(id)`), so neighbouring networks cannot
   leak in. `boundaries.py` resolves and caches those ids in `areas.json`.
2. **Route membership, not proximity.** A station's line now comes from being a member
   of that line's route relation. The previous version guessed by distance, which is
   why Hong Kong's Central, Admiralty and Mong Kok were missing entirely — HK tags its
   core stations as `railway=stop` route members, not `railway=station` nodes.
3. **Validated against official counts.** `refs.json` holds the operator's published
   station count per city with its source in `refs-sources.csv`. A city is only marked
   `ok` when the extraction is within 35% of that number.

`runner.py` works the queue unattended, retries failures up to 4 passes, and records
every outcome in `state.json`. Cities not yet re-verified are withheld from the site
rather than shown wrong, and the page carries a banner saying so.

## Columns

`Country, City, Line, Station, Exit`

A station on three lines with eight exits is 24 rows (3 × 8). Stations with no mapped
exit keep one row with an empty `Exit`. If a station's line could not be resolved from
OSM route relations, `Line` is empty rather than guessed.

## Method

`extract.py` requests each city's `railway=station` nodes tagged
subway/light-rail/monorail, its `railway=subway_entrance` nodes, and the route
relations passing through the city box. A route is attached to a station when one of
its stop members lies within 260 m; exits attach to the nearest station within 240 m.
`lineutil.py` collapses route labels ("MTR Tsuen Wan Line (Southbound)",
"地铁 3号线：… → …", "Ligne A : … ⇒ …") to one line name. `build_site.py` writes the
page and the CSVs.

Interchange stations on the same footprint are merged; labels that turn out to be
terminus station names rather than line names are dropped.

## Coverage

- **216 cities / 64 countries, 12,797 stations, 22,871 exits.**
- Exit data is good where OSM contributors mapped entrances — Hong Kong, Tokyo, Seoul,
  Taipei, London, Paris, Vienna, Brussels, most of Europe and Japan.
- Many Chinese, Indian, Iranian, African and Middle Eastern networks have stations but
  few or no lettered exits; those rows are present with a blank `Exit`.
- ~5% of stations have no resolvable line (mostly under-construction lines and
  interchanges where no route relation passes close enough). `coverage.csv` and the
  explorer's Coverage tab show exactly where.

Excluded on purpose: airport people-movers, funiculars, heritage lines, and
conventional trams (except where the "tram" is the city's only rapid-transit line,
e.g. Hiroshima's Astram).

## Licence

Data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors,
[ODbL 1.0](https://opendatacommons.org/licenses/odbl/). This derived dataset carries
the same licence.
