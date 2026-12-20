# Changelog

All notable changes to ace-scout are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [semantic versioning](https://semver.org/).

## [Unreleased]

### Changed

- The GitHub Actions example is now [`examples/github-actions/firestore-sync.yml`](examples/github-actions/firestore-sync.yml): a general hourly sync to Firestore that lists the tournaments whose results just landed.
- With `FIRESTORE_EMULATOR_HOST` and no `FIREBASE_PROJECT_ID`, the Firestore sink uses the project `demo-ace-scout`.

## [1.0.0rc1] - 2026-12-20

The candidate for 1.0: a review of the frozen API, the CLI against the live sources, the package and the documentation. The API and the output formats do not change.

### Fixed

- The Next Gen ATP Finals get their draw from Wikipedia too: it is on the edition page, as the event has no separate singles page. The 2026 draw was provisional, from ESPN alone.
- Names with German umlauts match their spelled-out form ("Schwärzler" and ESPN's "Schwaerzler"), so draws, results and players agree across sources.
- `show`, `draw`, `matches` and `explain` work for a tournament the registry does not know yet (marked `*` by `calendar`): `Scout.edition` reads the season calendars before it looks the key up.
- The CLI stops with a message, never a traceback, when a path cannot be written (`--out`, `--report`, `--cache-dir`) or when interrupted (exit status 130). `sync` checks `--out` and `--report` before reading the sources.
- `calendar` and `sync` report the sources they could not read, on standard error, and stop with an error when no tournament is found (a season without tournaments, or every source failing) instead of printing an empty table or writing nothing. `draw` and `matches` report their unavailable sources too.
- `explain` lists the fields it knows when given an unknown one. Error messages start with `ace-scout: error:`.
- The Firestore sink says which variable is missing when `FIREBASE_ADMIN_PRIVATE_KEY` is set without `FIREBASE_ADMIN_CLIENT_EMAIL`.
- The GitHub release of a pre-release (`1.0.0rc1`) is marked as a pre-release.

### Changed

- `tests/test_api.py` pins the whole stable surface: the fields of every model, the signatures of the public methods, every key of the JSON documents (players, entries, matches, provenance), the JSON of `show`, `draw`, `matches` and `calendar`, and the Firestore documents.
- The README links work on PyPI, the package description names every source, and `docs/schema.md` documents the Firestore flags. CONTRIBUTING describes releasing through a pull request, pre-releases included.
- The CI lists what the sdist and the wheel contain, checks that the wheel has `py.typed` and both registries, and that `ace-scout --version` gives the package version.
- The GitHub Actions example uses the current versions of its actions.

## [0.8.0] - 2026-12-20

The API freeze before 1.0: everything public is now as it is meant to stay. The README's new "Stability" section says what semantic versioning covers from 1.0, and [docs/schema.md](docs/schema.md) describes the output formats. No new features.

### Changed

- **Breaking:** the public API is what `ace_scout` exports. Besides `Scout` and `Edition`, it now exports `Fact`, the models (`Player`, `Draw`, `Entry`, `Match`, `MatchReport`, `Results`, `StatLeader`, `Observation`), `Registry`, `TournamentInfo`, `HttpClient`, `SourceError`, `SourceNotFound`, `SourceBlocked`, `edition_dict`, `SCHEMA_VERSION`, and the types and constants beside them (`Tour`, `Event`, `Round`, `Category`, `Surface`, `Placeholder`, `FactStatus`, `Phase`, `DrawState`, `TOURS`, `ROUNDS`, `CATEGORIES`, `SURFACES`). The modules inside the package are internal, `ace_scout.sources` included: sources are added to this repository, not plugged in.
- **Breaking:** `SettledMatch`, the match of `Edition.matches`, is now `Match`. The old `Match`, a match as a source lists it with the source's ids, is internal (`BracketMatch` in `sources/base.py`).
- **Breaking:** `Draw.matches` is gone. It held the matches of whichever source's draw won, with that source's player ids, which matched nothing else; `Edition.matches` has them settled.
- **Breaking:** the models, `Edition`, `TournamentInfo` and `HttpClient` take keyword arguments only, so that fields can be added in any order, doubles' among them.
- **Breaking:** `Scout(client=..., registry=..., disabled=...)` takes keyword arguments only. `disabled` takes any iterable of names and raises `ValueError` for an unknown one, which it used to ignore. `Scout.sources` and `Scout.disabled` are internal; `client` and `registry` stay.
- **Breaking:** `Scout.calendar` and `Scout.edition` raise `ValueError` for an unknown tour, instead of returning nothing or a `KeyError`.
- **Breaking:** `Fact.score` is now `Fact.support`: it is the summed weight of the sources behind the value, and `score` already meant a match's score.
- **Breaking:** `HttpClient.get_json` and `get_text` take everything after `params` as keyword arguments, and `get_json` names them instead of passing `**options` on.
- **Breaking:** `edition_dict(edition, *, now=None, with_draw=True)` takes `now` and `with_draw` as keywords.
- **Breaking:** `Registry.discover` is internal: only the sources that read season calendars add tournaments.
- **Breaking:** the JSON document has `schema_version` (1) and `event` (`"singles"`); it drops `voting`, which repeated `phase` and `starts_at`; `provenance` always has `dissent`, `errors` is always there, and `draw` and `matches` are `null` and `[]` when there are none (the calendar still leaves them out).
- **Breaking:** the calendar CSV has the country's name in `country`, as the JSON does, and its IOC code in a new `country_code` column. `country` held the code.
- **Breaking:** `--disable` accepts only source names, and `matches --round` only round names, in any case: a typo used to be ignored.
- The `sync` report has the same fields with both sinks: `key`, `tour`, `season`, `detailed` and `phase`, plus `id`, `players` and `results` with Firestore. The Firestore report gains `tour` and `phase`; its other fields do not change.
- `Edition.event` is `"singles"`, and `TournamentInfo.category` and `surface`, `Match.round` and `Entry.placeholder` have literal types. `docs/architecture.md` explains how doubles would fit in a 1.x release without breaking anything: a second event of each tournament, with teams in the place of players.

## [0.7.0] - 2026-12-20

### Added

- The WTA's scores API (`wtatennis`) as a source for WTA tournaments: results with WTA player ids, and each match's aces and double faults. `most_aces` and `most_double_faults` now cover the WTA: they are read once the final is over (one request per main draw singles match, cached for good) and reported only when every match played has its statistics.
- The 2027 season in the registries: the Philippine Women's Open (Manila, WTA 250) joins the WTA tour.

### Changed

- Registries for 2027: the Canadian Open alternates (the ATP in Toronto, the WTA in Montreal), the WTA Finals move to Charlotte, indoors, and ESPN gives Båstad a new event id. Names follow Wikipedia's 2027 schedule, which drops several sponsors (Vienna Open, Stuttgart Open, Paris Masters, Shanghai Masters, Canadian Open). Keys do not change.
- `scripts/build_registry.py` takes the WTA ids from the wtatennis.com pages that Wikipedia's WTA schedule cites, reads ESPN's future events, which have no draws yet, and knows the 2027 host cities.

### Fixed

- WTA ids: three were stale (Abu Dhabi, Ostrava, Memphis) and twelve tournaments had none, Indian Wells and Miami among them.
- ESPN's WTA 125 events are skipped: the January WTA 125 in Manila was taken for the Philippine Women's Open.

## [0.6.0] - 2026-12-20

### Added

- WTA: the tour-level tournaments of the WTA tour in a registry of their own (`data/wta.toml`), with WTA player ids from Wikidata (`wta:320760`). Wikipedia, ESPN, Wikidata and the Grand Slam feeds read both tours; Tennis Abstract, and with it `most_aces` and `most_double_faults`, stays ATP only.
- `scripts/build_registry.py --tour wta` builds the WTA registry, with Wikidata's WTA tournament ids (P3469).

### Changed

- **Breaking:** the tour is always named. `--tour atp` or `--tour wta` is required by every command but `sources`, and `Scout.calendar(season, tour)` and `Scout.edition(key, season, tour)` have no default tour.
- **Breaking:** the registry has one file per tour (`data/atp.toml` replaces `data/tournaments.toml`), keys are unique within a tour, `TournamentInfo.tour` replaces `tours` and `Registry.get(tour, key)` takes the tour.
- **Breaking:** the JSON sink names its files `{tour}-{season}-{key}.json`, and the calendar CSV and the `sync` report have a `tour` column.
- The Firestore sink writes ATP tournaments only: `sync --sink firestore --tour wta` stops with an error.

### Fixed

- ESPN's season request asks for every event: it returned the first 100, which cut the WTA season in October.
- Wikipedia week cells written month first ("Jan 5", on the WTA pages), a two-week event's second week, and a season that opens in late December.

## [0.5.0] - 2026-12-19

### Added

- Tournament statistics: `most_aces` and `most_double_faults`, the leaders of the main draw (`Edition.most_aces`, a `StatLeader` with the player and the total), from Tennis Abstract's statistics table. They are reported only for a finished tournament whose table covers every match, never for a tie, and stay provisional unless the same page backs the confirmed results.
- The Firestore sink writes them to `results.most_aces` and `results.most_double_faults` once confirmed; `show`, `explain` and the JSON output include them.

### Changed

- Logo: the hat has a scout shape.

## [0.4.0] - 2026-12-19

### Added

- Matches: `Edition.matches` lists every main-draw match with its round, players, winner, score and start time, each settled by consensus among the sources that report it. Scores are written from the winner's side (`6-2 7-6(1)`).
- `ace-scout matches KEY [--round R]`, and a `matches` list in the JSON output.
- ESPN, Wikipedia, the Grand Slam feeds and Tennis Abstract report scores.

### Fixed

- A match that a source files under the wrong round is kept once, in the round the other sources agree on.

### Changed

- At round robin events, players who did not make the knockout stage go out in `RR`.
- `ace-scout show` leaves out the `disagreeing` column when no source disagrees, and `explain` aligns long source names.
- The README images share a wider canvas.

## [0.3.0] - 2026-12-19

### Added

- Tennis Abstract as a source: the results page of each ATP tournament, addressed by its ATP id, with every main-draw match played. It votes on results and on rounds.
- Rounds: the losers of every round (`losers_R128` to `losers_F`) are settled by consensus once all of the round's matches are over, with `Edition.losers(round)` and `Edition.exits`, the round each player went out in. `ace-scout draw` shows it in an `out` column, and the JSON and CSV outputs include it.
- `first_round_losers` is now the losers of the draw's first round, whatever its size.

### Changed

- Player names match when one drops a second family name ("Daniel Merida Aguilar" and "Daniel Merida").

## [0.2.0] - 2026-12-18

### Added

- `first_round_losers`: the players who lost their first main-draw match, from Wikipedia, ESPN and the Grand Slam feeds, reported once every first-round match is over and written to the Firestore `results` when confirmed.

### Fixed

- The Grand Slam feeds count retirements and walkovers as finished matches.

### Changed

- The README has a logo, and its terminal images share one scale.
- Test fixtures keep only the fields and the tournament the tests read, and say where each comes from.

## [0.1.0] - 2026-12-18

First public release: a single-site crawler rewritten as a multi-source aggregator.

### Added

- Sources: Wikipedia (MediaWiki API), ESPN's scoreboard API, Wikidata, and the US Open and Wimbledon draw feeds.
- Consensus per field, with weights per source and field, and a status for every value: `confirmed`, `provisional`, `disputed` or `unknown`.
- Player identity across sources, keyed by official ATP id through Wikidata.
- Tournament lifecycle (`scheduled`, `voting`, `live`, `completed`), with voting closing at the first main-draw match.
- A registry of the 60 ATP tour-level tournaments, with fallbacks for renamed, renumbered or moved events, and discovery of tournaments it does not know.
- Round robin events (ATP Finals) and Wikipedia seasons still being written.
- CLI: `calendar`, `show`, `draw`, `explain`, `sources` and `sync`, with table, CSV and JSON output and colours in terminals.
- Sinks: JSON files, CSV, and Firestore.
- HTTP client with disk cache, per-host rate limit, robots.txt, remembered failures and a configurable User-Agent.

[Unreleased]: https://github.com/vgharinero/ace-scout/compare/v1.0.0rc1...HEAD
[1.0.0rc1]: https://github.com/vgharinero/ace-scout/compare/v0.8.0...v1.0.0rc1
[0.8.0]: https://github.com/vgharinero/ace-scout/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/vgharinero/ace-scout/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/vgharinero/ace-scout/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/vgharinero/ace-scout/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/vgharinero/ace-scout/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/vgharinero/ace-scout/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/vgharinero/ace-scout/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/vgharinero/ace-scout/releases/tag/v0.1.0
