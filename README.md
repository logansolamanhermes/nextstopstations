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
