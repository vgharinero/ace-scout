# Architecture

```mermaid
flowchart LR
    subgraph sources
        W[Wikipedia] & E[ESPN] & S[Grand Slam feeds] & T[Tennis Abstract] & WT[WTA]
    end
    R[(registry)] --> O
    sources -- observations --> O[observations]
    O --> C{consensus}
    C -- facts --> I[identity] --> Ed[Edition]
    WD[Wikidata] -. official ids .-> I
    Ed --> L[lifecycle]
    Ed --> sinks[JSON · CSV · Firestore]
```

| Module | Role |
| --- | --- |
| `http.py` | The only door to the network: rate limit per host, retries with backoff, disk cache, robots.txt, blocks reported as `SourceBlocked` |
| `registry.py`, `data/atp.toml`, `data/wta.toml` | The tournaments of each tour with stable keys, city, time zone and the ids each source uses for them. Keys are unique within a tour: `stuttgart` is a different tournament on each |
| `sources/` | One module per source. A source **reports observations and decides nothing** |
| `consensus.py` | Weights per source and field, equivalence, statuses |
| `identity.py` | Player matching across sources and canonical keys (`atp:S0AG`, `wta:320760`, else `name:j-sinner`) |
| `lifecycle.py` | Draw state and tournament phase |
| `scout.py` | The `Scout` facade: asks the sources, resolves, assembles `Edition`s |
| `sinks/` | Output formats, described in [schema.md](schema.md). The Firestore sink writes the Ace Masters schema, ATP only |

The public API is what `ace_scout` exports (`ace_scout.__all__`). The modules above are internal, even where their names have no underscore: see "Stability" in the README.

## Observations and facts

An `Observation` is one source's claim about one field of one tournament:

```python
Observation(subject="atp/2026/wimbledon", field="draw", value=Draw(...), source="espn", url="https://...")
```

`consensus.resolve(field, observations)` turns a list of them into a `Fact`:

1. Values are grouped by equivalence. Strings compare without case, results compare player by player whatever the order of the semifinalists and the spelling of the names, lists of players (the losers of a round) agree only when they hold the same players, and draws compare by overlap.
2. Each group scores the sum of `WEIGHTS[source][field]`.
3. The best group wins. If it has two sources or more, or one with weight 1.0 (the authority for that field), it is `confirmed`, otherwise `provisional`. If the runner-up group scores at least half as much, it is `disputed`, and `dissent` says who disagreed and with what.

For draws, the winning group returns its most complete member: a draw with the qualifiers already placed beats one that still has open slots.

Matches are settled one by one. Each source reports the matches whose two players it knows; after identity, a match is its round plus its pair of players. The sources that report it vote on the winner and, among those that agree on the winner, on the score (always written from the winner's side, `7-6(4)` with the loser's tie-break points). The start time comes from the source with the highest weight for start times. Two players meet once per tournament, so a pair filed under two rounds keeps the round with the most support: a source that misfiles a match does not create a second one.

Tournament statistics (`most_aces`, `most_double_faults`) have one open source per tour, which is therefore the authority for them: Tennis Abstract for the ATP, and the WTA's scores API (`wtatennis`) for the WTA. Three checks stand in for a second source. A source reports a leader only for a finished tournament whose totals cover every match: Tennis Abstract's statistics table must cover every row of its results table (round robin matches and walkovers included, two players per match), and the WTA must give the statistics of every match played (walkovers are not). It reports one only when one player leads alone. And `Scout` keeps the value `confirmed` only if the same source also backs the confirmed results, otherwise it is `provisional`.

## Identity

Sources disagree on names: accents, middle names, family name first, hyphens. `same_name` compares names token by token, without accents, allowing missing middle names and initials, a dropped second family name ("Daniel Merida Aguilar" and "Daniel Merida"), a different order, and joined tokens ("SoonWoo" and "Soon-woo"). `PlayerIndex` merges the players of every observation of an edition, using the country to keep namesakes apart, and keeps every id it has seen. Official ATP and WTA ids come from the Grand Slam feeds or from Wikidata, through the Wikipedia article each draw links to.

## Adding a source

Sources live in this repository: `Scout` has no hook for outside ones, so `Source` and the helpers of `sources/base.py` are internal and can change in any release.

1. Create `sources/<name>.py` with a `Source` subclass and its `SourceInfo` (name, license, fields).
2. `season()` returns cheap season-wide observations, and `edition()` returns detail for one tournament. Either can return `[]`. A source that lists a draw's matches keeps them as `BracketMatch`es, with its own player ids: `draw_round_losers`, `round_losers` and `match_observation` turn them into round losers and `matches` observations.
3. Map the source's tournaments to registry keys with `self.registry.find(...)`. If the source has its own ids, add them to the registry builder.
4. Give it weights in `consensus.WEIGHTS`, field by field, and register it in `scout.SOURCES`.
5. Save one real response in `tests/fixtures` and test the parser against it.

Rules for any source: public and free, an honest User-Agent, robots.txt honoured unless the operator publishes an API policy for bots (the `api_policy` argument of `HttpClient`), and no bypassing of bot protection. If a source blocks ace-scout or does not answer, the edition lists it in `errors` and the others carry on. For a source that is often slow or unavailable, pass `timeout`, `retries=0` and `failure_ttl` to `HttpClient.get_json`, so a failure is remembered instead of paid for on every run.

## Tournaments the registry does not know

Wikipedia's season table is read first. A row whose category is tour-level and that matches no registry entry by id, name or city is *discovered*: the registry keeps it for the run with `registered=False` and a timezone of UTC+14, the earliest on Earth, so that estimated voting closes can only be early. The other sources then match it by name and city like any other tournament, and `Scout.edition` reads the season calendars before it looks the key up, so a discovered tournament has its details too. The CLI marks discovered tournaments with `*`; the fix is a registry entry.

## Doubles

ace-scout reads singles only. Doubles are not implemented, but the models leave room for them, so that they can arrive in a 1.x release without breaking anything:

- **An edition is one event.** `Edition.event`, and `event` in the JSON document, are `"singles"`. Doubles would be a second event of the same tournament: `Scout.edition(key, season, tour, event="doubles")`, a keyword argument whose default stays singles, with `"doubles"` added to `Event`. Each event has its own facts, under the same names (`draw`, `results`, `losers_QF`...), its own matches and its own phase, since the doubles draw comes out later. `Scout.calendar` keeps one singles edition per tournament.
- **A team takes the place of a player.** In a doubles edition, every place that holds a `Player` holds a team instead: `Entry.player`, `Match.players` and `Match.winner`, `Results`, the losers of each round and `Edition.exits`. A team is a `Player` with one more field, `members`: its two players, in draw order. Its key joins the members' keys, sorted, with `+` (`atp:M0AH+atp:P0B5`), its name and short name join theirs with ` / `, and its country is theirs if they share one. Singles players have no members. `Draw`, `Entry`, `Match` and `Results` keep their types, so code that reads a singles draw reads a doubles one.
- **Outputs only grow.** A doubles JSON document has `"event": "doubles"` and `members` in each team; `sync` names its file `{tour}-{season}-{key}-doubles.json`, and singles files keep their names. The calendar and the Firestore sink stay singles: Ace Masters plays singles.
- Statistics leaders (`most_aces`, `most_double_faults`) belong to one player, and stay singles only.

Rejected:

- A `partner` field on `Entry`, `Match` and `Results`: every reader would look in two places, and `Results` would need a partner for each of its players.
- A `Team` type beside `Player` (`Entry.player: Player | Team`): it changes the type of fields that singles code already reads, which breaks type-checked programs.
- Generic containers (`Draw[Team]`): a lot of machinery for one more event.

What 0.8.0 changed for this: `Edition.event` and the `event` key; keyword-only models, so that `members` or any other field can be added in any position; and player keys documented as opaque strings, since a team's key holds two.
