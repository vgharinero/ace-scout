# Output formats

What ace-scout writes for other programs: JSON documents, CSV tables, the `sync` report and the Firestore documents. They are covered by the stability policy in the README: from 1.0, a change that breaks a reader of them comes with a new major version. New keys and new CSV columns (at the end) can come in any minor release, so readers should ignore what they do not know.

Times are ISO 8601 in UTC (`2026-01-04T07:05:00Z`). Rounds are `R128`, `R64`, `R32`, `R16`, `QF`, `SF` and `F`. Statuses are `confirmed`, `provisional`, `disputed` and `unknown`. Player keys (`atp:S0AG`, `wta:320760`, `name:j-sinner`) are opaque: compare them, never parse them.

## JSON

`show --format json` prints one edition document, `calendar --format json` a list of them without `draw` and `matches`, and `sync --sink json` writes one per file, named `{tour}-{season}-{key}.json`. `draw --format json` prints the document's `draw`, and `matches --format json` its `matches`.

### Edition document

| Key | Value |
| --- | --- |
| `schema_version` | `1`. It goes up with any change that breaks a reader |
| `key` | Tournament key, unique within a tour (`brisbane`) |
| `season` | Year |
| `tour` | `atp` or `wta` |
| `event` | `singles` (see "Doubles" in [architecture.md](architecture.md)) |
| `name`, `category`, `surface`, `indoor` | Settled by consensus. Categories: `250`, `500`, `1000`, `GS`, `WC` (tour finals), `OS` (Olympics), `NG` (Next Gen Finals), `TEAM`. Surfaces: `Hard`, `Clay`, `Grass` |
| `city`, `country`, `country_code`, `timezone` | From the registry: country name, IOC code, IANA time zone |
| `ids` | The tournament's identifiers in each source, by source name (`atp` or `wta`, `espn`, `wikipedia`...) |
| `registered` | `false` for a tournament the registry does not know yet |
| `phase` | `scheduled`, `voting`, `live` or `completed` |
| `draw_state` | `none`, `partial`, `awaiting_qualifiers` or `complete` |
| `starts_at` | Start of the first main draw match, or an early estimate (see `provenance`) |
| `ends_at` | End of the tournament |
| `results` | `{champion, runner_up, semifinalists: [two players]}`, or `null` |
| `first_round_losers` | List of players, or `null` until every first round match is over |
| `rounds` | The losers of each round settled so far, by round |
| `stats` | `most_aces` and `most_double_faults`, each `{player, value}`, once known |
| `provenance` | For each field above that comes from the sources (and `losers_R32`... once known): `{status, sources, dissent}`, `dissent` being the sources that reported a different value |
| `draw` | `{size, entries}`, or `null`. One entry per slot, in draw order: `{player, seed, placeholder, exit}`. `placeholder` is `qualifier`, `bye`, `tbd` or `null`; `exit` the round the player lost in, `W` for the champion, `RR` for the round robin, or `null` |
| `matches` | Main draw matches, by round and time |
| `errors` | Sources that could not be read, with the reason |

A **player** is `{key, name, short_name, country, ids}`: `country` is the IOC code or `null`, `ids` the player's id in each source. A **match** is `{round, players, winner, score, scheduled_at, status, score_status, sources}`: `players` are two players, the winner first once there is one, `winner` is the winner's key, `score` is written from the winner's side (`6-2 7-6(1)`), and `status` and `score_status` are those of the winner and the score.

## CSV

`calendar --format csv`, one row per tournament:

```
tour,season,key,name,category,surface,indoor,city,country,country_code,starts_at,ends_at,phase,champion,runner_up
```

`draw --format csv`, one row per slot, byes and open slots included:

```
slot,seed,player,short_name,country,player_key,placeholder,exit
```

`champion`, `runner_up` and `player` are full names, and `country` in the draw is the player's IOC code.

## The `sync` report

`sync --report FILE` writes a list with one entry per tournament written: `{key, tour, season, detailed, phase}`, `detailed` being whether it got the full multi-source treatment. With `--sink firestore`, each entry adds `id` (the document id), `players` and `results` (whether the document has them). The entries with `detailed` and `results` are the tournaments whose results just landed.

## Firestore

`sync --sink firestore` merges one document per playable ATP tournament (categories `250`, `500`, `1000`, `GS`, `WC`, `OS`) into `tournaments/{season}/tour/{id}`, `id` being the ATP tournament id, else the key:

| Field | Value |
| --- | --- |
| `id`, `code_name` | The document id and the tournament key |
| `name`, `cities`, `country`, `flag`, `surface`, `type`, `outdoor`, `season` | Calendar fields: `type` is the category, `flag` the lower case IOC code of the country |
| `start`, `end` | Unix seconds: `start` is when voting closes |
| `players` | `[{draw_name, flag}]`, once the draw is confirmed, with a `Qualifier` entry (flag `other`) while qualifier slots are open. A player's `flag` is the lower case IOC code, `wld` when unknown, `rus-deactive` or `blr-deactive` for players competing as neutrals |
| `results` | `{winner, finalist, semifinalists}`, once confirmed, plus `first_round_losers`, `most_aces` and `most_double_faults` once each is confirmed. Players are written as `draw_name` |
