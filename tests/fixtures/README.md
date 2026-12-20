# Test fixtures

Responses saved from the real sources, so the tests run offline. They are cut down to the fields ace-scout reads.

| Files | Source | License |
| --- | --- | --- |
| `wikipedia_*.json` | [English Wikipedia](https://en.wikipedia.org/) through the MediaWiki API: the pages *2026 ATP Tour*, *2027 ATP Tour*, *2026 WTA Tour* (four tournaments of its schedule), *2026 Brisbane International – Men's singles*, *2026 BNP Paribas Open – Men's singles*, *2026 ATP Finals – Singles* and the draw section of *2026 Next Gen ATP Finals* | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), by the Wikipedia contributors |
| `wikidata_brisbane_ids.json` | [Wikidata](https://www.wikidata.org/) Query Service, ATP player ids (P536) | [CC0](https://creativecommons.org/publicdomain/zero/1.0/) |
| `espn_scoreboard_*.json` | ESPN's public scoreboard API, Brisbane International only | Match facts (players, dates, results, scores) |
| `usopen_2026_ms.json` | The US Open's public draw feed, men's singles | Match facts (players, ids, results, scores) |
| `wtatennis_2026_brisbane_*.json` | The WTA's scores API for Brisbane 2026: the match list (main draw singles, one qualifying and one doubles match) and each main draw singles match's statistics, the whole-match row only | Match facts (players, ids, results, aces, double faults) |
| `tennisabstract_2026_brisbane.html` | [Tennis Abstract](https://www.tennisabstract.com/)'s results page for Brisbane 2026: the title, the first columns of the singles results table and of the stat summaries | Match facts (players, rounds, scores, aces, double faults) |
