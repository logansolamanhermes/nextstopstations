"""Resolve each city to its OSM administrative area (a relation id usable in `area()`).

Writes areas.json: {"Country|City": {"area_id": 3600..., "name": "...", "source": "..."}}

Nominatim is only a hint — every id is verified afterwards by checking that it is a
relation with a boundary=administrative tag and a plausible station count.
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from cities import CITIES  # noqa: E402

OUT = os.path.join(HERE, "areas.json")
UA = {"User-Agent": "nextstopstations/1.0 (city boundary resolution; contact: logan@logansolamanhermes.dev)"}

# Names Nominatim resolves poorly, or where the CSV label is ambiguous.
QUERY = {
    "Hong Kong": "Hong Kong, China",
    "Macau": "Macau, China",
    "Washington DC": "Washington, District of Columbia, United States",
    "New York": "New York City, New York, United States",
    "Mexico City": "Ciudad de México, Mexico",
    "Ho Chi Minh City": "Ho Chi Minh City, Vietnam",
    "Saint Petersburg": "Saint Petersburg, Russia",
    "New Taipei": "New Taipei City, Taiwan",
    "Panama City": "Panamá, Panama",
    "Valencia|Spain": "València, Spain",
    "Valencia|Venezuela": "Valencia, Carabobo, Venezuela",
    "Taizhou|China": "台州市, Zhejiang, China",
    "Gimpo": "김포시, 경기도, South Korea",
    "Copenhagen": "Københavns Kommune, Denmark",
    "Munich": "München, Germany",
    "Nuremberg": "Nürnberg, Germany",
    "Milan": "Milano, Italy",
    "Rome": "Roma, Italy",
    "Turin": "Torino, Italy",
    "Genoa": "Genova, Italy",
    "Naples": "Napoli, Italy",
    "Lisbon": "Lisboa, Portugal",
    "Vienna": "Wien, Austria",
    "Prague": "Praha, Czechia",
    "Warsaw": "Warszawa, Poland",
    "Kyiv": "Kyiv, Ukraine",
    "Kharkiv": "Kharkiv, Ukraine",
    "Dnipro": "Dnipro, Ukraine",
    "Moscow": "Moscow, Russia",
    "Bucharest": "Bucharest, Romania",
    "Sofia": "Sofia, Bulgaria",
    "Athens": "Athens, Greece",
    "Thessaloniki": "Thessaloniki, Greece",
    "Istanbul": "İstanbul, Turkey",
    "Izmir": "İzmir, Turkey",
    "Minsk": "Minsk, Belarus",
    "Almaty": "Almaty, Kazakhstan",
    "Astana": "Astana, Kazakhstan",
    "Tashkent": "Tashkent, Uzbekistan",
    "Tehran": "Tehran, Iran",
    "Mashhad": "Mashhad, Iran",
    "Isfahan": "Isfahan, Iran",
    "Shiraz": "Shiraz, Iran",
    "Karaj": "Karaj, Iran",
    "Tabriz": "Tabriz, Iran",
    "Cairo": "Cairo, Egypt",
    "Algiers": "Alger, Algeria",
    "Doha": "Doha, Qatar",
    "Riyadh": "Riyadh, Saudi Arabia",
    "Mecca": "Mecca, Saudi Arabia",
    "Dubai": "Dubai, United Arab Emirates",
    "Pyongyang": "Pyongyang, North Korea",
    "Seoul": "Seoul, South Korea",
    "Busan": "Busan, South Korea",
    "Daegu": "Daegu, South Korea",
    "Daejeon": "Daejeon, South Korea",
    "Gwangju": "Gwangju, South Korea",
    "Incheon": "Incheon, South Korea",
    "Taipei": "Taipei, Taiwan",
    "Taoyuan": "Taoyuan City, Taiwan",
    "Taichung": "Taichung, Taiwan",
    "Kaohsiung": "Kaohsiung, Taiwan",
    "Tokyo": "Tokyo, Japan",
    "Osaka": "Osaka, Japan",
    "Kyoto": "Kyoto, Japan",
    "Kobe": "Kobe, Japan",
    "Nagoya": "Nagoya, Japan",
    "Fukuoka": "Fukuoka, Japan",
    "Sapporo": "Sapporo, Japan",
    "Sendai": "Sendai, Japan",
    "Yokohama": "Yokohama, Japan",
    "Hiroshima": "Hiroshima, Japan",
    "Bangkok": "Bangkok, Thailand",
    "Manila": "Manila, Philippines",
    "Jakarta": "Jakarta, Indonesia",
    "Palembang": "Palembang, Indonesia",
    "Hanoi": "Hanoi, Vietnam",
    "Lahore": "Lahore, Pakistan",
    "Dhaka": "Dhaka, Bangladesh",
    "Bengaluru": "Bengaluru, India",
    "Mumbai": "Mumbai, India",
    "Delhi": "Delhi, India",
    "New Delhi": "New Delhi, India",
    "Chennai": "Chennai, India",
    "Kolkata": "Kolkata, India",
    "Hyderabad": "Hyderabad, India",
    "Pune": "Pune, India",
    "Ahmedabad": "Ahmedabad, India",
    "Jaipur": "Jaipur, India",
    "Lucknow": "Lucknow, India",
    "Kanpur": "Kanpur, India",
    "Nagpur": "Nagpur, India",
    "Bhopal": "Bhopal, India",
    "Indore": "Indore, India",
    "Patna": "Patna, India",
    "Kochi": "Kochi, India",
    "Agra": "Agra, India",
    "Meerut": "Meerut, India",
    "Noida": "Noida, India",
    "Gurugram": "Gurugram, India",
    "Navi Mumbai": "Navi Mumbai, India",
    "Sydney": "Sydney, New South Wales, Australia",
    "London": "Greater London, England, United Kingdom",
    "Glasgow": "Glasgow, Scotland, United Kingdom",
    "Newcastle": "Newcastle upon Tyne, England, United Kingdom",
    "Toronto": "Toronto, Ontario, Canada",
    "Montreal": "Montréal, Quebec, Canada",
    "Vancouver": "Vancouver, British Columbia, Canada",
    "Chicago": "Chicago, Illinois, United States",
    "Boston": "Boston, Massachusetts, United States",
    "Philadelphia": "Philadelphia, Pennsylvania, United States",
    "San Francisco": "San Francisco, California, United States",
    "Los Angeles": "Los Angeles, California, United States",
    "Atlanta": "Atlanta, Georgia, United States",
    "Baltimore": "Baltimore, Maryland, United States",
    "Miami": "Miami, Florida, United States",
    "Cleveland": "Cleveland, Ohio, United States",
    "Pittsburgh": "Pittsburgh, Pennsylvania, United States",
    "Buffalo": "Buffalo, New York, United States",
    "Honolulu": "Honolulu, Hawaii, United States",
    "Guadalajara": "Guadalajara, Jalisco, Mexico",
    "Monterrey": "Monterrey, Nuevo León, Mexico",
    "Buenos Aires": "Buenos Aires, Argentina",
    "São Paulo": "São Paulo, Brazil",
    "Rio de Janeiro": "Rio de Janeiro, Brazil",
    "Brasília": "Brasília, Brazil",
    "Recife": "Recife, Brazil",
    "Porto Alegre": "Porto Alegre, Brazil",
    "Belo Horizonte": "Belo Horizonte, Brazil",
    "Salvador": "Salvador, Brazil",
    "Fortaleza": "Fortaleza, Brazil",
    "Santiago": "Santiago, Chile",
    "Medellín": "Medellín, Colombia",
    "Santo Domingo": "Santo Domingo, Dominican Republic",
    "Quito": "Quito, Ecuador",
    "Lima": "Lima, Peru",
    "Caracas": "Caracas, Venezuela",
    "Maracaibo": "Maracaibo, Venezuela",
    "Amsterdam": "Amsterdam, Netherlands",
    "Rotterdam": "Rotterdam, Netherlands",
    "Brussels": "Bruxelles, Belgium",
    "Paris": "Paris, France",
    "Lyon": "Lyon, France",
    "Marseille": "Marseille, France",
    "Lille": "Lille, France",
    "Rennes": "Rennes, France",
    "Toulouse": "Toulouse, France",
    "Berlin": "Berlin, Germany",
    "Hamburg": "Hamburg, Germany",
    "Madrid": "Madrid, Spain",
    "Barcelona": "Barcelona, Spain",
    "Bilbao": "Bilbao, Spain",
    "Stockholm": "Stockholm, Sweden",
    "Oslo": "Oslo, Norway",
    "Helsinki": "Helsinki, Finland",
    "Lausanne": "Lausanne, Switzerland",
    "Budapest": "Budapest, Hungary",
    "Brescia": "Brescia, Italy",
    "Catania": "Catania, Italy",
    "Baku": "Baku, Azerbaijan",
    "Yerevan": "Yerevan, Armenia",
    "Tbilisi": "Tbilisi, Georgia",
    "Wuhu": "芜湖市, Anhui, China",
    "Wenzhou": "温州市, Zhejiang, China",
}

# Nominatim's place_rank for the boundary we want: city/municipality level.
PREFER = ("city", "town", "municipality", "administrative", "county", "state", "region", "province")
SKIP_CLASS = ("aeroway", "building", "highway", "amenity", "shop")


def slug(s):
    import re
    import unicodedata
    s = unicodedata.normalize("NFKD", s).lower()
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def lookup(q):
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
        {"q": q, "format": "jsonv2", "limit": 10, "addressdetails": 0}
    )
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=45) as r:
        return json.loads(r.read().decode())


def choose(results):
    rels = [r for r in results if r.get("osm_type") == "relation" and r.get("class") not in SKIP_CLASS]
    for r in rels:
        if r.get("addresstype") in PREFER:
            return r
    return rels[0] if rels else None


def resolve(country, city):
    key = QUERY.get(f"{city}|{country}") or QUERY.get(city) or f"{city}, {country}"
    try:
        res = lookup(key)
    except Exception as e:  # noqa: BLE001
        return {"error": f"nominatim {type(e).__name__}"}
    if not res:
        return {"error": "no result"}
    best = choose(res)
    if not best:
        return {"error": "no relation"}
    return {
        "area_id": 3600000000 + int(best["osm_id"]),
        "name": best.get("display_name", "")[:120],
        "query": key,
    }


def main():
    cache = json.load(open(OUT)) if os.path.exists(OUT) else {}
    todo = [c for c in CITIES if f"{c[0]}|{c[1]}" not in cache or not cache[f"{c[0]}|{c[1]}"].get("area_id")]
    print(f"{len(todo)} cities to resolve, {len(cache)} cached", flush=True)
    for country, city, bbox in todo:
        cache[f"{country}|{city}"] = resolve(country, city)
        r = cache[f"{country}|{city}"]
        print(f'{city:18} {r.get("area_id")} {r.get("name", r.get("error", ""))[:60]}', flush=True)
        json.dump(cache, open(OUT, "w"), ensure_ascii=False, indent=1)
        time.sleep(1.1)
    ok = sum(1 for v in cache.values() if v.get("area_id"))
    print(f"resolved {ok}/{len(cache)}")


if __name__ == "__main__":
    main()