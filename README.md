<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/vgharinero/ace-scout/main/docs/assets/logo-dark.svg">
  <img src="https://raw.githubusercontent.com/vgharinero/ace-scout/main/docs/assets/logo-light.svg" alt="ace-scout" width="380">
</picture>

**Tennis calendar, draws and results from free public sources, reconciled by consensus.**

[![PyPI](https://img.shields.io/pypi/v/ace-scout?color=0073e5)](https://pypi.org/project/ace-scout/)
[![Python](https://img.shields.io/pypi/pyversions/ace-scout?color=0073e5)](https://pypi.org/project/ace-scout/)
[![CI](https://github.com/vgharinero/ace-scout/actions/workflows/ci.yml/badge.svg)](https://github.com/vgharinero/ace-scout/actions/workflows/ci.yml)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-3fb950)](https://github.com/vgharinero/ace-scout/blob/main/pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-ff7a1a)](https://github.com/vgharinero/ace-scout/blob/main/LICENSE)

<img src="https://raw.githubusercontent.com/vgharinero/ace-scout/main/docs/assets/show.svg" alt="ace-scout show wimbledon --tour atp: every field of Wimbledon 2026 with its status, the sources that agree and the one that was unavailable" width="100%">

</div>

No single free source gets tennis data right all the time. A draw page is edited late, a feed lists the wrong seed, an API spells a name without its accents, a site stops answering. **ace-scout asks several sources the same question, compares their answers field by field, and tells you what it settled on, how sure it is, and who agreed.**

- **ATP and WTA.** The tour-level events of both tours, each with its own registry. Every command and every call names its tour: `--tour atp` or `--tour wta`.
- **Multi-source, with voting.** Every value is an observation from a source, weighted per source and per field. Each field comes out `confirmed`, `provisional`, `disputed` or `unknown`, and `explain` shows why.
- **One identity per player.** "Jiri Lehecka" on ESPN, "Jiří Lehečka" on Wikipedia and the ATP's `L0BV` are the same player. Names are matched across accents, word order and middle names, then anchored to the official ATP or WTA id through Wikidata.
- **Built around the tournament lifecycle.** `scheduled` → `voting` (the draw is out) → `live` (the first main-draw match started) → `completed` (results confirmed). That's what a prediction game, a newsletter or a bot needs to know.
- **No dependencies.** Standard library only, Python 3.11+. Responses are cached on disk, requests are rate limited per host, and a failing source is remembered instead of retried on every run.
- **Polite by design.** Official APIs where they exist, an honest User-Agent, robots.txt honoured, bot protection never bypassed.

## Install

```console
$ pipx install ace-scout
```

Or `pip install ace-scout`. To write to Firestore, add the extra: `pip install "ace-scout[firestore]"`.

## Tour

### A whole season, from two requests

<img src="https://raw.githubusercontent.com/vgharinero/ace-scout/main/docs/assets/calendar.svg" alt="ace-scout calendar --tour atp --season 2027: every ATP tournament of 2027 with start date, category, surface and phase" width="100%">

Start times are local to each tournament. Add `--format csv` or `--format json` to feed a spreadsheet or another program.

### A tournament before its draw is out

<img src="https://raw.githubusercontent.com/vgharinero/ace-scout/main/docs/assets/upcoming.svg" alt="ace-scout show brisbane --tour atp --season 2027: category and surface confirmed, no draw yet, and the voting close estimated and marked provisional" width="100%">

Until the order of play is published, the start of the main draw is estimated conservatively (local midnight of the first main-draw day) and marked `provisional`. When ESPN publishes the real time, it becomes `confirmed`.

### Why a value won

<img src="https://raw.githubusercontent.com/vgharinero/ace-scout/main/docs/assets/explain.svg" alt="ace-scout explain brisbane results --tour atp: ESPN and Wikipedia agree on the champion, runner-up and semifinalists, each with its weight and source link" width="100%">

Every observation links back to the page it came from.

### The draw, with official ids

<img src="https://raw.githubusercontent.com/vgharinero/ace-scout/main/docs/assets/draw.svg" alt="ace-scout draw wta-finals --tour wta: the nine players of the 2026 WTA Finals, the alternate included, with seeds, countries and WTA ids" width="100%">

`--format csv` and `--format json` give one entry per draw slot, byes and qualifier slots included. Once rounds are played, an `out` column says where each player went out.

### Every match, with times and scores

<img src="https://raw.githubusercontent.com/vgharinero/ace-scout/main/docs/assets/matches.svg" alt="ace-scout matches brisbane --tour atp --round sf: both semifinals of Brisbane 2026 with local start time, winner, score and the three sources that agree" width="100%">

Each match is settled on its own: the sources that report it vote on the winner and the score, and the start time comes from the one that publishes the order of play. Upcoming matches show `vs` and their time.

### Keep a database up to date

```console
$ ace-scout sync --tour atp --season 2027 --out data/ --report report.json
Wrote 60 files to data

$ ace-scout sync --tour atp --sink firestore --dry-run --season 2026
Would write 59 documents (0 with players, 59 with results)
[ { "path": "tournaments/2026/tour/339", "document": { "name": "Brisbane International", … } }, … ]
```

Files are named by tour, season and key (`atp-2027-brisbane.json`), so both tours can share a directory. The JSON documents, the CSV tables, the report and the Firestore documents are described in [docs/schema.md](https://github.com/vgharinero/ace-scout/blob/main/docs/schema.md). `sync` gives the full multi-source treatment to tournaments around today (starting within 10 days or finished in the last 7) and calendar-level data to the rest. Run it on a schedule: see [the GitHub Actions example](https://github.com/vgharinero/ace-scout/blob/main/examples/github-actions/firestore-sync.yml).

| Command | What it does |
| --- | --- |
| `ace-scout calendar` | Every tournament of a season |
| `ace-scout show KEY` | One tournament, field by field, with status and sources |
| `ace-scout draw KEY` | The main draw, with seeds and player ids |
| `ace-scout matches KEY` | Every main-draw match, with local start time, winner and score |
| `ace-scout explain KEY [FIELD]` | How each source voted, and why a value won |
| `ace-scout sources` | What is read, and under which license |
| `ace-scout sync` | Write a season to JSON files or to Firestore |

Every command but `sources` needs `--tour atp` or `--tour wta`. Common options: `--season`, `--disable SOURCE` (repeatable), `--offline` (cached responses only), `--no-cache`, `--cache-dir`, `--user-agent`. Colours turn off with `NO_COLOR=1`.

## Library

```python
from ace_scout import Scout, edition_dict

scout = Scout()                         # Scout(disabled=["espn"]) to skip a source

for edition in scout.calendar(2027, "atp"):  # or "wta"
    print(edition.key, edition["category"], edition.starts_at, edition.phase())

us_open = scout.edition("us-open", 2026, "atp")
us_open.facts["draw"].status            # 'confirmed'
us_open.facts["draw"].sources           # ['espn', 'wikipedia']
us_open.results.champion.key            # 'atp:Z355'
[p.short_name for p in us_open.draw.players][:3]
us_open.losers("QF")                    # who lost in the quarterfinals, once all four are played
us_open.exits["atp:Z355"]               # 'W': the round each player went out in
us_open.matches[-1].score               # the final, from the winner's side: '6-3 7-6(2) 5-7 6-2'
us_open.most_aces                       # StatLeader(player=..., value=...): the tournament's leader
us_open.explain("results")              # the raw observations behind a field
us_open.errors                          # sources that could not be read this time
edition_dict(us_open)                   # the JSON document, as `show --format json` prints it
```

Each field of an `Edition` is a `Fact` with `value`, `status`, `sources` and `dissent`. The losers of each round are facts too (`losers_R32`, `losers_QF`...), settled once every match of the round is over. `Scout(client=HttpClient(cache_dir=None))` reads without a cache, and `Scout(client=HttpClient(offline=True))` from the cache only. The package is typed (`py.typed`), and its models take keyword arguments only.

## Stability

From 1.0, ace-scout follows [semantic versioning](https://semver.org/): a release that breaks any of these is a new major version.

- **The Python API:** the names `ace_scout` exports (`ace_scout.__all__`), with their documented attributes, methods and parameters. That is `Scout`, `Edition`, `Fact`, the models (`Player`, `Draw`, `Entry`, `Match`, `Results`, `StatLeader`, `Observation`, `MatchReport`), `Registry`, `TournamentInfo`, `HttpClient` and its errors, `edition_dict`, and the types and constants beside them.
- **The CLI:** its commands, their flags and the values the flags take.
- **The formats:** the JSON documents (with their `schema_version`), the CSV columns, the `sync` report and the Firestore documents, as [docs/schema.md](https://github.com/vgharinero/ace-scout/blob/main/docs/schema.md) describes them.

Minor releases can add names, keyword arguments with defaults, model fields, JSON keys, CSV columns at the end, and values to the literal types (a new event, a new category). Player keys are opaque strings: compare them, never parse them.

Not covered: the modules inside `ace_scout` (`ace_scout.sources`, `ace_scout.consensus`...), even names without an underscore; the tables, messages and colours of the CLI; the content of the registry; the consensus weights and thresholds, and so the status a given set of observations gets; and the data itself.

## How it works

<img src="https://raw.githubusercontent.com/vgharinero/ace-scout/main/docs/assets/pipeline.svg" alt="The Brisbane International 2026 draw through ace-scout: Wikipedia and ESPN report it, consensus adds their weights (0.9 + 0.7) and confirms it, players from every source get one ATP id, and the edition gets its phase before going to JSON files or Firestore" width="100%">

1. **Sources report, they never decide.** Each one turns what it reads into observations: "ESPN says the Brisbane draw has these 32 players", with a link.
2. **Consensus.** Observations of a field are grouped by equivalence (two draws match when 90% of their players do) and each group scores the weights of its sources. The best group wins. It is `confirmed` with two sources, or one that is the authority for that field; `provisional` with a single weaker source; `disputed` when the losing side has at least half the winning weight.
3. **Identity.** Players from every source are merged and keyed by official ATP or WTA id (`atp:S0AG`, `wta:320760`), or by name when no id is known yet.
4. **Lifecycle.** The draw state and the start of the main draw give each edition its phase.

Tournaments come from a [registry](https://github.com/vgharinero/ace-scout/tree/main/src/ace_scout/data), one file per tour, that ties each source's identifiers together. Identifiers drift (sponsors come and go, ESPN renumbers events, the Paris Masters moves to Nanterre in 2027), so lookups fall back from ids to names to cities. A tour-level tournament the registry does not know shows up marked `*` instead of being dropped. More in [docs/architecture.md](https://github.com/vgharinero/ace-scout/blob/main/docs/architecture.md).

## Sources

| Source | Gives | Weight | Terms |
| --- | --- | --- | --- |
| [Wikipedia](https://en.wikipedia.org/) (MediaWiki API) | Season calendar with category, surface, week and finals; draw pages with seeds and every round | category, surface 1.0 · draw 0.7 · results 0.8 · rounds, matches 0.7 | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |
| [ESPN](https://www.espn.com/tennis/) scoreboard API | The whole season in one request: draws, UTC match times, results | start time 1.0 · draw 0.9 · results, rounds, matches 0.9 | Undocumented public API |
| [Wikidata](https://www.wikidata.org/) Query Service | Official ATP and WTA ids of the players linked from Wikipedia | identity | [CC0](https://creativecommons.org/publicdomain/zero/1.0/) |
| Grand Slam feeds (US Open, Wimbledon) | Official draws with official player ids | 1.0 | Public JSON of the official sites |
| [Tennis Abstract](https://www.tennisabstract.com/) | ATP only. Every main-draw match played in a tournament, with the winner and the score; each player's aces and double faults | results, rounds, matches 0.8 · statistics 1.0 | Facts only; its data comes from Jeff Sackmann's projects ([CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)) |
| [WTA](https://www.wtatennis.com/) scores API | WTA only. Results with WTA player ids, and each match's aces and double faults | results, statistics 1.0 | Undocumented public API |
| Built-in registry | City, country, time zone and each source's ids for 60 ATP and 55 WTA tournaments | category, surface 0.6 | MIT, this project |

> [!NOTE]
> ESPN's API is public but undocumented. ace-scout reads facts from it (who plays, when, who won) for personal and non-commercial use. If that does not fit your project, run with `--disable espn`: the calendar and the draws still come from Wikipedia.

> [!NOTE]
> The Grand Slam feeds do not always answer automated clients. At the time of writing Wimbledon redirects ace-scout to its robots.txt and the US Open does not respond. The source gives up after 10 seconds, remembers the failure for six hours and reports it under "unavailable sources", and everything else carries on. Skip it with `--disable slams`.

> [!TIP]
> Running ace-scout on a schedule? Put your own contact in the User-Agent with `--user-agent` or `ACE_SCOUT_USER_AGENT`, as the [Wikimedia policy](https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy) asks. Keep it honest: never pass ace-scout off as a web browser.

Not used: sites whose robots.txt or bot protection says no (atptour.com among them), paid APIs and betting sites. Match statistics are scarce: ESPN publishes none for tennis, the Grand Slam statistics feeds refuse automated clients and atptour.com's robots.txt disallows its match stats pages. That leaves one open source per tour, the authority for its tour: Tennis Abstract's tournament totals for the ATP, and the WTA's own match statistics for the WTA. Data derived from Wikipedia is CC BY-SA: if you republish it, credit Wikipedia and share alike.

## Tournament lifecycle

| Phase | When | What an app can do |
| --- | --- | --- |
| `scheduled` | On the calendar, no main draw yet | Show it as coming up |
| `voting` | Main draw confirmed (qualifier slots may be open), play not started | Accept predictions |
| `live` | The first main-draw match has started | Lock predictions |
| `completed` | Champion, runner-up and semifinalists confirmed | Score predictions |

Voting closes with the **first main-draw match**, not the start of the event: Wimbledon 2026 began on June 22 with qualifying, but its main draw started on June 29 at 10:05 UTC.

## Built for Ace Masters

ace-scout started as the data pipeline of [Ace Masters](https://github.com/vgharinero/ace-masters), a prediction game for friends: before each tournament you pick the champion, the finalist and the semifinalists, plus two extra picks, the player with the most aces and the one with the most double faults. The points depend on the category, and achievements keep count of things like how often your picks fall in the first round. The game is played on the ATP tour, so the Firestore sink writes the game's schema for ATP tournaments only (`--tour atp`) and follows the lifecycle above:

- **Calendar fields** are written always.
- **`players`** is written once the draw is confirmed, which opens voting in the app.
- **`results`** is written once confirmed, which is what the game's scoring reads. It includes `first_round_losers` once the sources agree on every first-round match, spelled like `players[].draw_name`.
- **`results.most_aces`** and **`results.most_double_faults`** are written once confirmed, which can be after the rest of `results` (merges add them later). They come from Tennis Abstract's tournament statistics, the only open source for them, read only for a finished tournament whose every match is in the table, and only when the same page backs the confirmed results. A tie has no leader, and the game scores without one.

Writes are merged, so fields the app owns are never touched. `FIRESTORE_EMULATOR_HOST` is honoured for local development. Ace Masters runs the sync every hour from GitHub Actions, then scores the tournaments that have results: see its [`sync.yml`](https://github.com/vgharinero/ace-masters/blob/main/.github/workflows/sync.yml), or the general example in [`examples/github-actions`](https://github.com/vgharinero/ace-scout/blob/main/examples/github-actions/firestore-sync.yml).

## Contributing

Wrong data is the most useful bug report: [open a data issue](https://github.com/vgharinero/ace-scout/issues/new?template=data_issue.yml) with the tournament, the field and a link to the right value. To add a source, fix the registry or run the tests, see [CONTRIBUTING.md](https://github.com/vgharinero/ace-scout/blob/main/CONTRIBUTING.md). Tests run offline against real responses saved in `tests/fixtures`.

**Roadmap:** more sources (TheSportsDB, Tennis Abstract Elo forecasts, more official draw feeds), a second source of ATP statistics, doubles and qualifying draws.

## History

The first version (2024) scraped the ATP website once a day from a Docker container. When that site put its pages behind bot protection, the scraper stopped working, and the rewrite became this: several open sources instead of one closed one, reconciled instead of trusted.

## License

MIT. Not affiliated with the ATP, the WTA, ESPN, the Grand Slams or the Wikimedia Foundation. Tournament and player names belong to their owners.
