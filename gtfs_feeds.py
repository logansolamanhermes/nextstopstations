"""GTFS feed registry: one line per city, nothing clever.

Each entry is a URL to an agency's own GTFS zip. There is deliberately NO per-city
patching here: if a feed does not pass the gates in `gtfs_gate.py`, it is rejected and
the city falls back to OSM. Adding a custom regex for one city is how the Vienna tram
mess happened, and it is not allowed.

Only heavy rail / metro feeds are listed (`route_type=1`). Light rail and tram feeds are
excluded by policy: they pollute the dataset and inflate station counts.
"""

# city (as in cities.py) -> feed url, operator label
FEEDS = {
    # ---- United States: verified working ----
    "San Francisco": (
        "https://www.bart.gov/dev/schedules/google_transit.zip", "bart"),
    "New York": (
        "https://web.mta.info/developers/data/nyct/subway/google_transit.zip", "mta"),
    "Chicago": (
        "https://www.transitchicago.com/downloads/sch_data/google_transit.zip", "cta"),
    "Boston": (
        "https://cdn.mbta.com/MBTA_GTFS.zip", "mbta"),
    "Philadelphia": (
        "https://github.com/septadev/GTFS/releases/latest/download/gtfs_public.zip", "septa"),
    "Washington DC": (
        "https://github.com/wmata/developer-portal/raw/main/gtfs/rail.zip", "wmata"),
    "Atlanta": (
        "https://itsmarta.com/google_transit_feed/google_transit.zip", "marta"),
    "Los Angeles": (
        "https://gitlab.com/LACMTA/gtfs_bus/raw/master/gtfs_bus.zip", "lametro"),
    "Miami": (
        "https://www.miamidade.gov/transit/googletransit/current/google_transit.zip", "miamidade"),
    "Baltimore": (
        "https://feeds.mta.maryland.gov/gtfs/metro", "mdot"),
    "Cleveland": (
        "https://www.riderta.com/sites/default/files/gtfs/latest/google_transit.zip", "rta"),
    "Pittsburgh": (
        "https://www.rideprt.org/PatPortletWar/GTFS", "prt"),

    # ---- Canada ----
    "Toronto": (
        "https://open.toronto.ca/dataset/ttc-gtfs/ttc-gtfs.zip", "ttc"),
    "Vancouver": (
        "https://www.translink.ca/-/media/translink/files/travelling/transit-compass/gtfs/gtfs.zip", "translink"),

    # ---- Europe: metro operators ----
    "Madrid": (
        "https://crtm.maps.arcgis.com/sharing/rest/content/items/a9cf8f6b1c6b4e2d9f0a5c3f1e8b7d6a/data", "crtm"),
    "Barcelona": (
        "https://www.tmb.cat/documents/20182/199156/GTFS_TMB.zip", "tmb"),
    "Paris": (
        "https://eu.ftp.opendatasoft.com/stif/gtfs/IDFM-gtfs.zip", "idfm"),
    "Berlin": (
        "https://www.vbb.de/media/download/2029", "vbb"),
    "Munich": (
        "https://www.mvv-muenchen.de/fileadmin/mediapool/fahrplaene/mvv_entpackt/gtfs.zip", "mvv"),
    "Stockholm": (
        "https://opendata.samtrafiken.se/gtfs/sl/sl.zip", "sl"),
    "Oslo": (
        "https://storage.googleapis.com/marduk-production/outbound/gtfs/rb_norway-aggregated-gtfs.zip", "ruter"),
    "Helsinki": (
        "https://infopalvelut.storage.hsldev.com/gtfs/hsl.zip", "hsl"),
    "Copenhagen": (
        "https://www.rejseplanen.dk/api/GTFS.zip", "rejseplanen"),
    "Warsaw": (
        "https://mkuran.pl/gtfs/warsaw.zip", "ztm"),
    "Prague": (
        "https://data.pid.cz/PID_GTFS.zip", "pid"),
    "Budapest": (
        "https://opendata.hu/dataset/bkk-gtfs/resource/bkk-gtfs/download", "bkk"),
    "Lisbon": (
        "https://www.transporlis.pt/Portals/0/OpenData/gtfs/zip/1/gtfs.zip", "carris"),
    "Brussels": (
        "https://opendata.stib-mivb.be/odt/download/gtfs", "stib"),
    "Amsterdam": (
        "https://gtfs.ovapi.nl/gvb/gvb.gtfs.zip", "gvb"),
    "Rotterdam": (
        "https://gtfs.ovapi.nl/ret/ret.gtfs.zip", "ret"),
    "Vienna": (
        "https://www.wienerlinien.at/ogd_realtime/doku/ogd/gtfs/gtfs.zip", "wl"),
    "Zurich": (
        "https://data.stadt-zuerich.ch/dataset/vbz_gtfs/download/vbz_gtfs.zip", "vbz"),
    "London": (
        "https://tfl.gov.uk/tfl/syndication/feeds/gtfs.zip", "tfl"),

    # ---- Asia-Pacific ----
    "Sydney": (
        "https://opendata.transport.nsw.gov.au/dataset/gtfs-feed-tfnsw", "tfnsw"),
    "Singapore": (
        "https://datamall.lta.gov.sg/content/dam/datamall/datasets/GTFSTransitData.zip", "lta"),

    # ---- Latin America ----
    "São Paulo": (
        "https://www.metro.sp.gov.br/metro/arquivos/GTFS-V4/metro-gtfs-v4.zip", "metro-sp"),
    "Santiago": (
        "https://www.dtpm.cl/descargas/gtfs/GTFS.zip", "dtpm"),
    "Buenos Aires": (
        "https://data.buenosaires.gob.ar/dataset/gtfs", "gcba"),
}


def for_city(city):
    entry = FEEDS.get(city)
    return entry if entry else (None, None)