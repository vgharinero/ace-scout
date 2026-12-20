"""Bootstrap a tour's registry, src/ace_scout/data/{atp,wta}.toml, from a reference season.

Joins ESPN's events, Wikipedia's season schedule and the tour's tournament ids (Wikidata's,
and for the WTA the wtatennis.com pages the schedule cites), then writes a registry that is
reviewed by hand. Run it again when the calendar changes:

    python scripts/build_registry.py --tour atp --season 2026 > src/ace_scout/data/atp.toml
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import timedelta
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ace_scout.http import HttpClient  # noqa: E402
from ace_scout.registry import slug, words  # noqa: E402
from ace_scout.sources.espn import BASE_URL, SEASON_LIMIT, SINGLES, parse_time  # noqa: E402
from ace_scout.sources.wikipedia import API_POLICY, API_URL, api_params, parse_season  # noqa: E402

WDQS_POLICY = "https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy"
# Wikidata properties of the tours' tournament ids
TOURNAMENT_ID = {"atp": "P3456", "wta": "P3469"}

# IANA timezone and IOC code of every host city. Keyed by the city Wikipedia uses.
CITIES = {
    "Hong Kong SAR": ("Asia/Hong_Kong", "HKG", "Hong Kong"),
    "Brisbane": ("Australia/Brisbane", "AUS", "Australia"),
    "Adelaide": ("Australia/Adelaide", "AUS", "Australia"),
    "Auckland": ("Pacific/Auckland", "NZL", "New Zealand"),
    "Melbourne": ("Australia/Melbourne", "AUS", "Australia"),
    "Montpellier": ("Europe/Paris", "FRA", "France"),
    "Dallas": ("America/Chicago", "USA", "United States"),
    "Rotterdam": ("Europe/Amsterdam", "NED", "Netherlands"),
    "Buenos Aires": ("America/Argentina/Buenos_Aires", "ARG", "Argentina"),
    "Doha": ("Asia/Qatar", "QAT", "Qatar"),
    "Rio de Janeiro": ("America/Sao_Paulo", "BRA", "Brazil"),
    "Delray Beach": ("America/New_York", "USA", "United States"),
    "Dubai": ("Asia/Dubai", "UAE", "United Arab Emirates"),
    "Acapulco": ("America/Mexico_City", "MEX", "Mexico"),
    "Santiago": ("America/Santiago", "CHI", "Chile"),
    "Indian Wells": ("America/Los_Angeles", "USA", "United States"),
    "Miami Gardens": ("America/New_York", "USA", "United States"),
    "Houston": ("America/Chicago", "USA", "United States"),
    "Marrakesh": ("Africa/Casablanca", "MAR", "Morocco"),
    "Marrakech": ("Africa/Casablanca", "MAR", "Morocco"),
    "Bucharest": ("Europe/Bucharest", "ROU", "Romania"),
    "Roquebrune-Cap-Martin": ("Europe/Monaco", "MON", "Monaco"),
    "Barcelona": ("Europe/Madrid", "ESP", "Spain"),
    "Munich": ("Europe/Berlin", "GER", "Germany"),
    "Madrid": ("Europe/Madrid", "ESP", "Spain"),
    "Rome": ("Europe/Rome", "ITA", "Italy"),
    "Hamburg": ("Europe/Berlin", "GER", "Germany"),
    "Geneva": ("Europe/Zurich", "SUI", "Switzerland"),
    "Paris": ("Europe/Paris", "FRA", "France"),
    "Stuttgart": ("Europe/Berlin", "GER", "Germany"),
    "'s-Hertogenbosch": ("Europe/Amsterdam", "NED", "Netherlands"),
    "Halle": ("Europe/Berlin", "GER", "Germany"),
    "London": ("Europe/London", "GBR", "United Kingdom"),
    "Santa Ponsa": ("Europe/Madrid", "ESP", "Spain"),
    "Eastbourne": ("Europe/London", "GBR", "United Kingdom"),
    "Båstad": ("Europe/Stockholm", "SWE", "Sweden"),
    "Gstaad": ("Europe/Zurich", "SUI", "Switzerland"),
    "Umag": ("Europe/Zagreb", "CRO", "Croatia"),
    "Kitzbühel": ("Europe/Vienna", "AUT", "Austria"),
    "Estoril": ("Europe/Lisbon", "POR", "Portugal"),
    "Washington, D.C.": ("America/New_York", "USA", "United States"),
    "Los Cabos": ("America/Mazatlan", "MEX", "Mexico"),
    "Montreal": ("America/Toronto", "CAN", "Canada"),
    "Toronto": ("America/Toronto", "CAN", "Canada"),
    "Mason": ("America/New_York", "USA", "United States"),
    "Winston-Salem": ("America/New_York", "USA", "United States"),
    "New York City": ("America/New_York", "USA", "United States"),
    "Chengdu": ("Asia/Shanghai", "CHN", "China"),
    "Hangzhou": ("Asia/Shanghai", "CHN", "China"),
    "Beijing": ("Asia/Shanghai", "CHN", "China"),
    "Tokyo": ("Asia/Tokyo", "JPN", "Japan"),
    "Shanghai": ("Asia/Shanghai", "CHN", "China"),
    "Almaty": ("Asia/Almaty", "KAZ", "Kazakhstan"),
    "Lyon": ("Europe/Paris", "FRA", "France"),
    "Brussels": ("Europe/Brussels", "BEL", "Belgium"),
    "Basel": ("Europe/Zurich", "SUI", "Switzerland"),
    "Vienna": ("Europe/Vienna", "AUT", "Austria"),
    "Nanterre": ("Europe/Paris", "FRA", "France"),
    "Stockholm": ("Europe/Stockholm", "SWE", "Sweden"),
    "Turin": ("Europe/Rome", "ITA", "Italy"),
    "Reggio Calabria": ("Europe/Rome", "ITA", "Italy"),
    # WTA host cities, spelled as the WTA season pages spell them
    "Hong Kong": ("Asia/Hong_Kong", "HKG", "Hong Kong"),
    "Hobart": ("Australia/Hobart", "AUS", "Australia"),
    "Abu Dhabi": ("Asia/Dubai", "UAE", "United Arab Emirates"),
    "Ostrava": ("Europe/Prague", "CZE", "Czech Republic"),
    "Cluj-Napoca": ("Europe/Bucharest", "ROU", "Romania"),
    "Mérida": ("America/Merida", "MEX", "Mexico"),
    "Austin": ("America/Chicago", "USA", "United States"),
    "Charleston": ("America/New_York", "USA", "United States"),
    "Bogotá": ("America/Bogota", "COL", "Colombia"),
    "Linz": ("Europe/Vienna", "AUT", "Austria"),
    "Rouen": ("Europe/Paris", "FRA", "France"),
    "Strasbourg": ("Europe/Paris", "FRA", "France"),
    "Rabat": ("Africa/Casablanca", "MAR", "Morocco"),
    "Rosmalen": ("Europe/Amsterdam", "NED", "Netherlands"),
    "Berlin": ("Europe/Berlin", "GER", "Germany"),
    "Nottingham": ("Europe/London", "GBR", "United Kingdom"),
    "Bad Homburg": ("Europe/Berlin", "GER", "Germany"),
    "Iași": ("Europe/Bucharest", "ROU", "Romania"),
    "Athens": ("Europe/Athens", "GRE", "Greece"),
    "Prague": ("Europe/Prague", "CZE", "Czech Republic"),
    "Washington DC": ("America/New_York", "USA", "United States"),
    "Memphis": ("America/Chicago", "USA", "United States"),
    "Monterrey": ("America/Monterrey", "MEX", "Mexico"),
    "Guadalajara": ("America/Mexico_City", "MEX", "Mexico"),
    "São Paulo": ("America/Sao_Paulo", "BRA", "Brazil"),
    "Singapore": ("Asia/Singapore", "SGP", "Singapore"),
    "Seoul": ("Asia/Seoul", "KOR", "South Korea"),
    "Wuhan": ("Asia/Shanghai", "CHN", "China"),
    "Ningbo": ("Asia/Shanghai", "CHN", "China"),
    "Osaka": ("Asia/Tokyo", "JPN", "Japan"),
    "Guangzhou": ("Asia/Shanghai", "CHN", "China"),
    "Chennai": ("Asia/Kolkata", "IND", "India"),
    "New York": ("America/New_York", "USA", "United States"),
    "Miami": ("America/New_York", "USA", "United States"),
    "Wimbledon": ("Europe/London", "GBR", "United Kingdom"),
    "Cincinnati": ("America/New_York", "USA", "United States"),
    "Manila": ("Asia/Manila", "PHI", "Philippines"),
    "Charlotte": ("America/New_York", "USA", "United States"),
}

# Display names Ace Masters showed for the host cities, where Wikipedia uses the venue's municipality
DISPLAY_CITY = {"Miami Gardens": "Miami", "Mason": "Cincinnati", "Nanterre": "Paris", "Roquebrune-Cap-Martin": "Monte Carlo", "Hong Kong SAR": "Hong Kong", "New York City": "New York", "Santa Ponsa": "Mallorca", "Washington, D.C.": "Washington", "Washington DC": "Washington", "Rosmalen": "'s-Hertogenbosch", "Marrakech": "Marrakesh", "Wimbledon": "London"}
ALTERNATING = {"Montreal": ("Montreal", "Toronto"), "Toronto": ("Toronto", "Montreal")}
# Short keys, close to the code names the ATP uses. Everything else is keyed by its city.
KEYS = {
    "Australian Open": "australian-open",
    "French Open": "roland-garros",
    "Wimbledon Championships": "wimbledon",
    "US Open (tennis)": "us-open",
    "Rolex Paris Masters": "paris-masters",
    "Paris Masters": "paris-masters",
    "Queen's Club Championships": "queens",
    "ATP Finals": "atp-finals",
    "WTA Finals": "wta-finals",
    "Next Gen ATP Finals": "next-gen-finals",
    "National Bank Open": "canada",
    "Canadian Open (tennis)": "canada",
    "Monte-Carlo Masters": "monte-carlo",
}
SLAM_FEEDS = {"US Open": "usopen", "Wimbledon Championships": "wimbledon"}


def series_title(edition: str) -> str:
    return re.sub(r"^\d{4}\s+", "", edition)


def tour_ids(client: HttpClient, editions: list[str], prop: str) -> dict[str, str]:
    """Edition article -> the tour's tournament id, through the edition's series in Wikidata (P179 -> prop)."""
    values = " ".join(f"<https://en.wikipedia.org/wiki/{e.replace(' ', '_')}>" for e in editions)
    query = f"""
    SELECT ?article ?id WHERE {{
      VALUES ?article {{ {values} }}
      ?article schema:about ?edition .
      {{ ?edition wdt:P31|wdt:P179 ?series . ?series wdt:{prop} ?id . }}
      UNION {{ ?edition wdt:P527 ?part . ?part wdt:P31|wdt:P179 ?series . ?series wdt:{prop} ?id . }}
    }}"""
    data = client.get_json("https://query.wikidata.org/sparql", {"query": query, "format": "json"}, ttl=7 * 86400, api_policy=WDQS_POLICY)
    found = {}
    for row in data["results"]["bindings"]:
        title = row["article"]["value"].rsplit("/wiki/", 1)[1].replace("_", " ")
        tour_id = row["id"]["value"].rsplit("/", 1)[-1]  # some entries look like "brisbane/339"
        if tour_id.isdigit():
            found.setdefault(title, tour_id)
    return found


def tour_ids_by_series(client: HttpClient, prop: str) -> dict[str, str]:
    """Series article -> the tour's tournament id, for every series item that has one."""
    query = f"""
    SELECT ?article ?id WHERE {{
      ?series wdt:{prop} ?id . FILTER NOT EXISTS {{ ?series wdt:P576 ?dissolved }}
      ?article schema:about ?series ; schema:isPartOf <https://en.wikipedia.org/> .
    }}"""
    data = client.get_json("https://query.wikidata.org/sparql", {"query": query, "format": "json"}, ttl=7 * 86400, api_policy=WDQS_POLICY)
    found = {}
    for row in data["results"]["bindings"]:
        title = unquote(row["article"]["value"].rsplit("/wiki/", 1)[1]).replace("_", " ")
        tour_id = row["id"]["value"].rsplit("/", 1)[-1]
        if tour_id.isdigit():
            found.setdefault(title, tour_id)
    return found


# The WTA season pages cite each tournament's page on wtatennis.com, whose URL holds its WTA id
SITE_URL = {"wta": re.compile(r"wtatennis\.com/tournaments/(\d+)/")}


def cited_ids(wikitext: str, editions: list[str], tour: str) -> dict[str, str]:
    """Edition article -> the tour's tournament id, from the tour's URL cited in its schedule cell."""
    found: dict[str, str] = {}
    if tour not in SITE_URL:
        return found
    for edition in editions:
        start = wikitext.find(f"[[{edition}|")
        if start < 0:
            start = wikitext.find(f"[[{edition}]]")
        if start < 0:
            continue
        cell = wikitext[start : wikitext.find("\n|", start)]
        if url := SITE_URL[tour].search(cell):
            found[edition] = url.group(1)
    return found


# Tour ids the joins above miss: Wikidata has them under older series names, or they come
# from the tournament URLs on atptour.com
MANUAL_IDS = {
    "atp": {
        "indian-wells": "404", "acapulco": "807", "queens": "311", "tokyo": "329", "los-cabos": "7480", "estoril": "7290",
        "doha": "451", "miami": "403", "barcelona": "425", "stuttgart": "321", "s-hertogenbosch": "440", "gstaad": "314",
        "umag": "439", "kitzbuhel": "319", "washington": "418", "lyon": "7694",
    },
    "wta": {},
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tour", choices=["atp", "wta"], required=True)
    parser.add_argument("--season", type=int, default=2026)
    args = parser.parse_args()
    tour = args.tour

    client = HttpClient()
    wikitext = client.get_json(API_URL, api_params(f"{args.season} {tour.upper()} Tour"), api_policy=API_POLICY)["parse"]["wikitext"]
    rows = parse_season(wikitext, args.season)
    events = client.get_json(BASE_URL.format(tour=tour), {"dates": args.season, "limit": SEASON_LIMIT})["events"]
    # Events of the tour's singles, and future events, which ESPN lists without draws
    events = [e for e in events if not e.get("groupings") or any(g["grouping"]["displayName"] == SINGLES[tour] for g in e["groupings"])]
    events = [e for e in events if not re.search(r"\b125\b", e["name"])]  # WTA 125 events, below tour level

    cited = cited_ids(wikitext, [r["edition"] for r in rows], tour)
    ids = {unquote(k): v for k, v in tour_ids(client, [r["edition"] for r in rows], TOURNAMENT_ID[tour]).items()}
    by_series = tour_ids_by_series(client, TOURNAMENT_ID[tour])
    used: set[str] = set()
    out: list[str] = []

    for row in rows:
        week = row["week"]
        candidates = []
        for event in events:
            start = parse_time(event["date"]).date()
            if event["id"] in used or not (week - timedelta(days=12) <= start <= week + timedelta(days=5)):
                continue
            venue = event.get("venue", {}).get("displayName", "")
            ours = row["name"] + " " + row["city"] + " " + DISPLAY_CITY.get(row["city"], "") + " " + " ".join(ALTERNATING.get(row["city"], ()))
            score = len(words(event["name"] + " " + venue) & words(ours))
            candidates.append((score, event))
        candidates.sort(key=lambda item: item[0], reverse=True)
        event = candidates[0][1] if candidates and candidates[0][0] > 0 else None
        if event:
            used.add(event["id"])

        if row["city"] not in CITIES:
            print(f"# WARNING: no timezone for {row['city']}", file=sys.stderr)
            continue
        timezone, code, country = CITIES[row["city"]]
        series = series_title(row["edition"])
        display_city = DISPLAY_CITY.get(row["city"], row["city"])
        key = KEYS.get(series, slug(display_city))

        out.append(f"[{key}]")
        out.append(f'name = "{series.replace(" (tennis)", "")}"')
        out.append(f'city = "{display_city}"')
        if row["city"] in ALTERNATING:
            out.append(f"cities = {list(ALTERNATING[row['city']])}".replace("'", '"'))
        out.append(f'country = "{country}"')
        out.append(f'country_code = "{code}"')
        out.append(f'timezone = "{timezone}"')
        out.append(f'category = "{row["category"]}"')
        out.append(f'surface = "{row["surface"]}"')
        if row["indoor"]:
            out.append("indoor = true")
        out.append(f"[{key}.ids]")
        # The cited URL first: Wikidata has a few stale WTA ids
        tour_id = cited.get(row["edition"]) or ids.get(row["edition"]) or by_series.get(series) or MANUAL_IDS[tour].get(key)
        if tour_id:
            out.append(f'{tour} = "{tour_id}"')
        else:
            print(f"# WARNING: no {tour.upper()} id for {series}", file=sys.stderr)
        if event:
            out.append(f'espn = "{event["id"].split("-")[0]}"')
            out.append(f'espn_name = "{event["name"]}"')
        else:
            print(f"# WARNING: no ESPN event for {row['edition']}", file=sys.stderr)
        out.append(f'wikipedia = "{series}"')
        feed = next((v for k, v in SLAM_FEEDS.items() if k in series), None)
        if feed:
            out.append(f'feed = "{feed}"')
        out.append("")

    print(f"# {tour.upper()} tour-level tournaments. Generated by scripts/build_registry.py, then reviewed by hand.")
    print("# Edit freely: a pull request that fixes an id or a timezone is very welcome.\n")
    print("\n".join(out))


if __name__ == "__main__":
    main()
