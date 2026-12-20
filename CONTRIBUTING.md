# Contributing

Thanks for helping. The most valuable contributions are, in order: reports of wrong data, fixes to the registry, and new sources.

## Report wrong data

[Open a data issue](https://github.com/vgharinero/ace-scout/issues/new?template=data_issue.yml) with the tournament, the field, the output of `ace-scout explain KEY FIELD --tour TOUR --season YEAR`, and a link to the right value.

## Set up

```console
$ git clone https://github.com/vgharinero/ace-scout && cd ace-scout
$ python -m venv .venv && . .venv/bin/activate
$ pip install -e ".[dev]"
$ pytest && ruff check .
```

Tests never touch the network: they run against real responses saved in `tests/fixtures`. When you change a parser, save the response that motivated it there and test against it.

## Fix the registry

[`src/ace_scout/data/atp.toml`](src/ace_scout/data/atp.toml) and [`wta.toml`](src/ace_scout/data/wta.toml) tie each source's identifiers to a tournament of each tour. A wrong time zone, a missing id or a tournament marked `*` by the CLI are fixed there by hand. Once a season, regenerate them and review the diff:

```console
$ python scripts/build_registry.py --tour atp --season 2027 > src/ace_scout/data/atp.toml
$ python scripts/build_registry.py --tour wta --season 2027 > src/ace_scout/data/wta.toml
$ git diff src/ace_scout/data/
```

Early in a season the sources are incomplete: Wikidata has no items for the new editions, ESPN lists future events without venues, and a tournament whose venue is not announced has no row in the schedule. Then write the output to a temporary file instead, compare, and carry over only the real changes (new tournaments, new ids, new hosts, categories, surfaces), keeping the ids the new output lacks and the fixes made by hand.

## Add a source

Read [docs/architecture.md](docs/architecture.md#adding-a-source). In short: a `Source` subclass that reports observations and decides nothing, weights per field in `consensus.WEIGHTS`, a saved response and its tests. Sources must be public and free, read with an honest User-Agent, respect robots.txt unless the operator publishes an API policy for bots, and never bypass bot protection.

## Releasing

1. Move the "Unreleased" entries of `CHANGELOG.md` under the new version and date.
2. Bump `__version__` in `src/ace_scout/__init__.py`.
3. Commit, then tag and push: `git tag v0.2.0 && git push origin main v0.2.0`.

The [release workflow](.github/workflows/release.yml) checks that the tag matches the version, builds, publishes to PyPI through trusted publishing and creates the GitHub release with the changelog entry.
