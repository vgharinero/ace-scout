"""Wikidata: official player ids.

Wikipedia draws link every player to their article. Wikidata maps those articles to the
official ATP (P536) and WTA (P597) player ids, so a player gets the same canonical key whatever
source reported them. Data is CC0.
"""

from __future__ import annotations

from urllib.parse import quote, unquote

from ..http import HttpClient

SPARQL_URL = "https://query.wikidata.org/sparql"
POLICY = "https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy"
PROPERTIES = {"atp": "P536", "wta": "P597"}


def official_ids(client: HttpClient, articles: list[str], tour: str = "atp", batch: int = 60) -> dict[str, str]:
    """English Wikipedia article title -> official player id."""
    found: dict[str, str] = {}
    unique = sorted(set(articles))
    for start in range(0, len(unique), batch):
        chunk = unique[start : start + batch]
        values = " ".join(f"<https://en.wikipedia.org/wiki/{_iri(title)}>" for title in chunk)
        query = f"""
        SELECT ?article ?id WHERE {{
          VALUES ?article {{ {values} }}
          ?article schema:about ?player .
          ?player wdt:{PROPERTIES[tour]} ?id .
        }}"""
        data = client.get_json(SPARQL_URL, {"query": query, "format": "json"}, ttl=7 * 86400, api_policy=POLICY)
        for row in data["results"]["bindings"]:
            iri = row["article"]["value"].rsplit("/wiki/", 1)[1]
            found[unquote(iri).replace("_", " ")] = row["id"]["value"].upper()
    return found


def _iri(title: str) -> str:
    # Wikidata stores sitelinks percent-encoded, keeping only a few punctuation marks as is
    return quote(title.replace(" ", "_"), safe="_()-.,:!")
