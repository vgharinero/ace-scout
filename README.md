# ace-scout

**Tennis calendar, draws and results from several free public sources, reconciled by consensus.**

No single free source gets tennis data right all the time. A draw page is edited late, a feed lists the wrong seed, an API spells a name without its accents. ace-scout asks several sources the same question, compares their answers field by field, and tells you what it settled on, how sure it is, and who agreed.

```console
$ ace-scout show wimbledon --season 2026
Wimbledon 2026 · London, United Kingdom
phase: completed · draw: complete
voting closes: Mon 29 Jun 11:05 local (confirmed, espn)

field      status         value                                             sources              disagreeing
---------  -------------  ------------------------------------------------  -------------------  -----------
category   ✓ confirmed    GS                                                registry, wikipedia
surface    ✓ confirmed    Grass                                             registry, wikipedia
indoor     ✓ confirmed    False                                             registry, wikipedia
starts_at  ✓ confirmed    2026-06-29 10:05 UTC                              espn
ends_at    ~ provisional  2026-07-13 03:59 UTC                              espn
draw       ✓ confirmed    128 players ([1] J. Sinner, [2] A. Zverev…)       espn, wikipedia
results    ✓ confirmed    J. Sinner d. A. Zverev · SF A. Fery, N. Djokovic  espn, wikipedia

unavailable sources: slams: www.wimbledon.com redirected the request to robots.txt: https://...
```

- **Multi-source with voting.** Every value is an observation from a source. Observations are weighted per source and per field, then grouped by equivalence: a draw matches another draw when 90% of the players match. The result is `confirmed`, `provisional`, `disputed` or `unknown`, and you can always see why: `ace-scout explain`.
- **One identity per player.** "Jiri Lehecka" on ESPN, "Jiří Lehečka" on Wikipedia and `atp:L0BV` are the same player. Names are matched without accents, word order or middle names, then anchored to the official ATP id through Wikidata.
- **Built around the tournament lifecycle.** A tournament goes from `scheduled` to `voting` (the draw is out) to `live` (the first main-draw match started) to `completed` (the results are confirmed). That is what a prediction game, a newsletter or a bot needs to know, and ace-scout computes it for you.
- **Zero dependencies.** The standard library only, Python 3.11+. Responses are cached on disk and requests are rate limited per host.
- **Polite by design.** It uses official APIs where they exist, sends an honest User-Agent, honours robots.txt and never tries to get past bot protection.

## Install

```bash
pipx install ace-scout          # or: pip install ace-scout
pip install "ace-scout[firestore]"   # to write to Firestore
```

From a checkout: `pip install -e .`, or `python -m ace_scout` from `src/` with no install at all.

## Command line

```bash
ace-scout calendar --season 2027              # every ATP tournament of the season
ace-scout calendar --format csv > 2027.csv
ace-scout show indian-wells                   # one tournament, field by field
ace-scout draw us-open --season 2026          # the main draw, with seeds and player ids
ace-scout explain brisbane results            # how each source voted
ace-scout sources                             # what is read, and under which license
ace-scout sync --out data/                    # one JSON file per tournament
```

Common options: `--season`, `--disable SOURCE` (repeatable), `--offline` (cached responses only), `--no-cache`, `--cache-dir`, `--user-agent`.

`calendar` makes only season-wide requests (two in total). `show`, `draw` and `explain` add the singles draw page and a Wikidata lookup for that tournament.

## Library

```python
from ace_scout import Scout

scout = Scout()
for edition in scout.calendar(2027):
    print(edition.key, edition["category"], edition.starts_at, edition.phase())

wimbledon = scout.edition("wimbledon", 2026)
wimbledon.facts["draw"].status          # 'confirmed'
wimbledon.facts["draw"].sources         # ['espn', 'wikipedia']
wimbledon.results.champion.key          # 'atp:S0AG'
[p.short_name for p in wimbledon.draw.players][:3]
```

`Edition` exposes every field as a `Fact` (`value`, `status`, `sources`, `dissent`) and keeps the raw observations for `explain()`.

## Sources

| Source | What it gives | Weight | License / terms |
| --- | --- | --- | --- |
| [Wikipedia](https://en.wikipedia.org/) (MediaWiki API) | Season calendar with category, surface, indoor, week, qualifying size and finals; singles draw pages with seeds | category/surface 1.0, draw 0.7, results 0.8 | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |
| [ESPN](https://www.espn.com/tennis/) scoreboard API | The whole season in one request: draws, UTC match times, results | start time 1.0, draw 0.9, results 0.9 | Undocumented public API, see below |
| [Wikidata](https://www.wikidata.org/) Query Service | Official ATP/WTA player ids for players linked from Wikipedia | identity | [CC0](https://creativecommons.org/publicdomain/zero/1.0/) |
| Grand Slam feeds (US Open, Wimbledon) | Official draws with official player ids | 1.0 | Public JSON of the official sites, see below |
| Built-in registry | City, country, time zone and the ids each source uses for the 60 tour-level tournaments | category/surface 0.6 | MIT, part of this project |

A value with a single source is `confirmed` only when that source is the authority for the field (ESPN's order of play for start times, for example). Otherwise it needs two sources. When the sources split and the losing side carries at least half of the winning weight, the fact is `disputed`.

**About ESPN.** ESPN's API is public but undocumented. ace-scout reads facts from it (who plays, when, who won) for personal and non-commercial use. If that does not fit your project, run with `--disable espn`: calendar and draws still come from Wikipedia.

**About the Grand Slam feeds.** They are the best source for their own events, but they do not always answer automated clients: at the time of writing Wimbledon redirects ace-scout to its robots.txt and the US Open leaves the connection hanging. The source gives up after 10 seconds, remembers the failure for six hours, and shows it under "unavailable sources"; everything else carries on. Skip it altogether with `--disable slams`.

**About the User-Agent.** ace-scout introduces itself as `ace-scout/<version> (+https://github.com/vgharinero/ace-scout)`. If you run it on a schedule, add your own contact with `--user-agent` or `ACE_SCOUT_USER_AGENT`, as the [Wikimedia policy](https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy) asks. Keep it honest: passing ace-scout off as a web browser to get past a site that refuses it goes against everything this project stands for.

**Not used:** sites whose robots.txt or bot protection says no (atptour.com among them), paid APIs, and betting sites.

Derived data from Wikipedia is CC BY-SA: if you republish it, credit Wikipedia and share alike.

### Tournaments

The registry ties the sources together: ESPN calls Brisbane `970`, the ATP `339`, Wikipedia "Brisbane International". Identifiers drift from one season to the next (sponsors come and go, ESPN renumbers some events, the Paris Masters moves to Nanterre in 2027), so lookups fall back from ids to names to cities. A tour-level tournament that Wikipedia lists but the registry does not know is not dropped: it shows up marked with `*`, with a conservative time zone, until the registry is updated.

## The tournament lifecycle

| Phase | When | What an app can do |
| --- | --- | --- |
| `scheduled` | On the calendar, the main draw is not out | Show it as coming up |
| `voting` | The main draw is confirmed (qualifier slots may still be open) and play has not started | Accept predictions |
| `live` | The first main-draw match has started | Lock predictions |
| `completed` | Champion, runner-up and semifinalists are confirmed | Score predictions |

Voting closes with the **first main-draw match**, not with the start of the event. Wimbledon 2026 began on June 22 with qualifying, but the main draw started on June 29 at 10:05 UTC. Until the order of play is out, the close is estimated conservatively and marked `provisional`: local midnight of the first main-draw day if ESPN lists it, or else of the day before the tournament week.

## Ace Masters

ace-scout started as the data pipeline of [Ace Masters](https://github.com/vgharinero/ace-masters), a prediction game for friends: before each tournament you pick the champion, the finalist and the semifinalists, and points depend on the tournament category. The Firestore sink writes the game's schema and follows the phases above:

```bash
export FIREBASE_PROJECT_ID=... FIREBASE_ADMIN_CLIENT_EMAIL=... FIREBASE_ADMIN_PRIVATE_KEY=...
ace-scout sync --sink firestore --dry-run     # print what would be written
ace-scout sync --sink firestore               # tournaments around now get draws and results
```

- The calendar fields are always written.
- `players` is written only once the draw is confirmed, which opens voting in the app.
- `results` is written only once they are confirmed, which is what the game's scoring script reads.

Writes are merged, so fields the app writes are never touched. [`examples/github-actions/ace-masters-sync.yml`](examples/github-actions/ace-masters-sync.yml) runs this every hour on GitHub Actions and triggers scoring when results land.

`FIRESTORE_EMULATOR_HOST` is honoured for local development.

## Development

```bash
python -m unittest discover -s tests -t .     # or: pytest
python scripts/build_registry.py --season 2026 > src/ace_scout/data/tournaments.toml
```

Tests run offline, against real responses saved in `tests/fixtures`. The registry builder joins the Wikipedia calendar, ESPN's events and Wikidata's tournament ids; run it once per season and review the diff. [docs/architecture.md](docs/architecture.md) explains how the pieces fit together and how to add a source.

## Roadmap

- WTA (the model and the sources already handle it, the registry does not yet)
- More sources: TheSportsDB, Tennis Abstract Elo forecasts, more official draw feeds
- Doubles, qualifying draws and live scores

## History

The first version (2024) scraped the ATP website once a day from a Docker container to feed Ace Masters. When that site put its pages behind bot protection, the scraper stopped working, and the rewrite became this: several open sources instead of one closed one, reconciled instead of trusted.

## License

MIT. Not affiliated with the ATP, the WTA, ESPN, the Grand Slams or the Wikimedia Foundation. Tournament and player names belong to their owners.
