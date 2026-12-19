# Changelog

All notable changes to ace-scout are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [semantic versioning](https://semver.org/).

## [Unreleased]

## [0.2.0] - 2026-12-18

### Added

- `first_round_losers`: the players who lost their first main-draw match, from Wikipedia, ESPN and the Grand Slam feeds, reported once every first-round match is over and written to Ace Masters' `results` when confirmed.

### Fixed

- The Grand Slam feeds count retirements and walkovers as finished matches.

### Changed

- The README has a logo, and its terminal images share one scale.
- Test fixtures keep only the fields and the tournament the tests read, and say where each comes from.

## [0.1.0] - 2026-12-18

First public release: a rewrite of the Ace Masters crawler as a multi-source aggregator.

### Added

- Sources: Wikipedia (MediaWiki API), ESPN's scoreboard API, Wikidata, and the US Open and Wimbledon draw feeds.
- Consensus per field, with weights per source and field, and a status for every value: `confirmed`, `provisional`, `disputed` or `unknown`.
- Player identity across sources, keyed by official ATP id through Wikidata.
- Tournament lifecycle (`scheduled`, `voting`, `live`, `completed`), with voting closing at the first main-draw match.
- A registry of the 60 ATP tour-level tournaments, with fallbacks for renamed, renumbered or moved events, and discovery of tournaments it does not know.
- Round robin events (ATP Finals) and Wikipedia seasons still being written.
- CLI: `calendar`, `show`, `draw`, `explain`, `sources` and `sync`, with table, CSV and JSON output and colours in terminals.
- Sinks: JSON files, CSV, and Firestore in the Ace Masters schema.
- HTTP client with disk cache, per-host rate limit, robots.txt, remembered failures and a configurable User-Agent.

[Unreleased]: https://github.com/vgharinero/ace-scout/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/vgharinero/ace-scout/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/vgharinero/ace-scout/releases/tag/v0.1.0
