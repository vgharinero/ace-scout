"""Bootstrap src/ace_scout/data/tournaments.toml from a reference season.

Joins ESPN's events, Wikipedia's season schedule and Wikidata's ATP tournament ids, then
writes a registry that is reviewed by hand. Run it again when the calendar changes:

    python scripts/build_registry.py --season 2026 > src/ace_scout/data/tournaments.toml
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
from ace_scout.identity import strip_accents  # noqa: E402
from ace_scout.sources.espn import BASE_URL, parse_time  # noqa: E402
from ace_scout.sources.wikipedia import API_POLICY, API_URL, api_params, parse_season  # noqa: E402

WDQS_POLICY = "https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy"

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
}

# Display names Ace Masters showed for the host cities, where Wikipedia uses the venue's municipality
DISPLAY_CITY = {"Miami Gardens": "Miami", "Mason": "Cincinnati", "Nanterre": "Paris", "Roquebrune-Cap-Martin": "Monte Carlo", "Hong Kong SAR": "Hong Kong", "New York City": "New York", "Santa Ponsa": "Mallorca", "Washington, D.C.": "Washington"}
ALTERNATING = {"Montreal": ("Montreal", "Toronto")}
# Short keys, close to the code names the ATP uses. Everything else is keyed by its city.
KEYS = {
    "Australian Open": "australian-open",
    "French Open": "roland-garros",
    "Wimbledon Championships": "wimbledon",
    "US Open (tennis)": "us-open",
    "Rolex Paris Masters": "paris-masters",
    "Queen's Club Championships": "queens",
    "ATP Finals": "atp-finals",
    "Next Gen ATP Finals": "next-gen-finals",
    "National Bank Open": "canada",
    "Monte-Carlo Masters": "monte-carlo",
}
SLAM_FEEDS = {"US Open": "usopen", "Wimbledon Championships": "wimbledon"}


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]{3,}", strip_accents(text).lower())) - {"open", "the", "tennis", "championships", "presented", "international"}


def slug(text: str) -> str:
    text = re.sub(r"\s*\(.*?\)", "", strip_accents(text)).lower().replace("'", "")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def series_title(edition: str) -> str:
    return re.sub(r"^\d{4}\s+", "", edition)


def atp_ids(client: HttpClient, editions: list[str]) -> dict[str, str]:
    """Edition article -> ATP tournament id, through the edition's series in Wikidata (P179 -> P3456)."""
    values = " ".join(f"<https://en.wikipedia.org/wiki/{e.replace(' ', '_')}>" for e in editions)
    query = f"""
    SELECT ?article ?atp WHERE {{
      VALUES ?article {{ {values} }}
      ?article schema:about ?edition .
      {{ ?edition wdt:P31|wdt:P179 ?series . ?series wdt:P3456 ?atp . }}
      UNION {{ ?edition wdt:P527 ?part . ?part wdt:P31|wdt:P179 ?series . ?series wdt:P3456 ?atp . }}
    }}"""
    data = client.get_json("https://query.wikidata.org/sparql", {"query": query, "format": "json"}, ttl=7 * 86400, api_policy=WDQS_POLICY)
    found = {}
    for row in data["results"]["bindings"]:
        title = row["article"]["value"].rsplit("/wiki/", 1)[1].replace("_", " ")
        atp = row["atp"]["value"].rsplit("/", 1)[-1]  # some entries look like "brisbane/339"
        if atp.isdigit():
            found.setdefault(title, atp)
    return found


def atp_ids_by_series(client: HttpClient) -> dict[str, str]:
    """Series article -> ATP tournament id, for every series item that has one."""
    query = """
    SELECT ?article ?atp WHERE {
      ?series wdt:P3456 ?atp . FILTER NOT EXISTS { ?series wdt:P576 ?dissolved }
      ?article schema:about ?series ; schema:isPartOf <https://en.wikipedia.org/> .
    }"""
    data = client.get_json("https://query.wikidata.org/sparql", {"query": query, "format": "json"}, ttl=7 * 86400, api_policy=WDQS_POLICY)
    found = {}
    for row in data["results"]["bindings"]:
        title = unquote(row["article"]["value"].rsplit("/wiki/", 1)[1]).replace("_", " ")
        atp = row["atp"]["value"].rsplit("/", 1)[-1]
        if atp.isdigit():
            found.setdefault(title, atp)
    return found


# ATP ids the joins above miss: Wikidata has them under older series names, or they come
# from the tournament URLs on atptour.com
MANUAL_ATP_IDS = {
    "indian-wells": "404", "acapulco": "807", "queens": "311", "tokyo": "329", "los-cabos": "7480", "estoril": "7290",
    "doha": "451", "miami": "403", "barcelona": "425", "stuttgart": "321", "s-hertogenbosch": "440", "gstaad": "314",
    "umag": "439", "kitzbuhel": "319", "washington": "418", "lyon": "7694",
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--season", type=int, default=2026)
    args = parser.parse_args()

    client = HttpClient()
    rows = parse_season(client.get_json(API_URL, api_params(f"{args.season} ATP Tour"), api_policy=API_POLICY)["parse"]["wikitext"], args.season)
    events = client.get_json(BASE_URL.format(tour="atp"), {"dates": args.season})["events"]
    events = [e for e in events if any(g["grouping"]["displayName"] == "Men's Singles" for g in e.get("groupings", []))]

    ids = {unquote(k): v for k, v in atp_ids(client, [r["edition"] for r in rows]).items()}
    by_series = atp_ids_by_series(client)
    used: set[str] = set()
    out: list[str] = []

    for row in rows:
        week = row["week"]
        candidates = []
        for event in events:
            start = parse_time(event["date"]).date()
            if event["id"] in used or not (week - timedelta(days=12) <= start <= week + timedelta(days=3)):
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
        atp = ids.get(row["edition"]) or by_series.get(series) or MANUAL_ATP_IDS.get(key)
        if atp:
            out.append(f'atp = "{atp}"')
        else:
            print(f"# WARNING: no ATP id for {series}", file=sys.stderr)
        if event:
            out.append(f'espn = "{event["id"].split("-")[0]}"')
        else:
            print(f"# WARNING: no ESPN event for {row['edition']}", file=sys.stderr)
        out.append(f'wikipedia = "{series}"')
        feed = next((v for k, v in SLAM_FEEDS.items() if k in series), None)
        if feed:
            out.append(f'feed = "{feed}"')
        out.append("")

    print("# Tour-level tournaments. Generated by scripts/build_registry.py, then reviewed by hand.")
    print("# Edit freely: a pull request that fixes an id or a timezone is very welcome.\n")
    print("\n".join(out))


if __name__ == "__main__":
    main()
