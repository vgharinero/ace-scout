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

## Change the public API

The public API, the CLI and the output formats are listed under "Stability" in the README; the formats are described in [docs/schema.md](docs/schema.md). `tests/test_api.py` pins them: the names `ace_scout` exports, the keys of the JSON documents, the CSV columns and the `sync` report. When one of those tests fails, the change is visible to users:

- Prefer adding to changing: a new keyword argument with a default, a new model field, a new JSON key, a new CSV column at the end.
- Mark a change that breaks with **Breaking:** in `CHANGELOG.md`. From 1.0 on it waits for the next major version.
- A JSON change that breaks readers also raises `SCHEMA_VERSION` in `sinks/json_sink.py`.
- Never change the Firestore documents or the `sync` report fields Ace Masters reads (`id`, `season`, `detailed`, `results`) without a matching change in Ace Masters.

Everything else (modules, helpers, the registry's content, consensus weights) is internal and can change in any release.

## Releasing

1. In a pull request named "Release X.Y.Z": move the "Unreleased" entries of `CHANGELOG.md` under the new version and date, with its compare link at the end of the file, bump `__version__` in `src/ace_scout/__init__.py`, and, for a final release, the version that [the GitHub Actions example](examples/github-actions/ace-masters-sync.yml) installs.
2. Once it is merged, tag `main` and push the tag: `git tag vX.Y.Z && git push origin vX.Y.Z`.

The [release workflow](.github/workflows/release.yml) checks that the tag matches the version, builds, publishes to PyPI through trusted publishing and creates the GitHub release with the changelog entry.

A pre-release (`1.0.0rc1`, tag `v1.0.0rc1`) goes the same way. pip installs it only when asked for it (`pip install "ace-scout==1.0.0rc1"`), and its GitHub release is marked as a pre-release.
