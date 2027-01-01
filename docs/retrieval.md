# Search by concept and measure retrieval

These commands work offline on small [pinned inventories](inventory.md).
Python 3.11 or newer is enough for the invented examples. PDF and Office
sources use the same optional readers as `search`. Keep results private.
Any source marked `search` can appear in ordinary searches, even if it
also belongs to the evaluation partition.

## Find a passage

Run these from the checkout.

```sh
python3 -m englib search examples/inventory.json tag
python3 -m englib semantic examples/inventory.json tag
python3 -m englib semantic examples/inventory.json "Violet tag" --limit 1
```

Literal search finds no occurrence of `tag`. The built-in vocabulary maps
`tag` to `label`, so the second command finds both manual revisions. The
third ranks revision B first because its passage also contains `Violet`.

Each hit includes the unchanged passage, a full citation, the score and
the matched terms after mapping. For `englib verify`, keep just `citation`
and `text` from each hit. Always inspect the original before relying on it.

### Supply a vocabulary

Use `--concepts PATH` to replace the built-in English synonyms. A UTF-8 JSON
object maps each preferred term to a nonempty array of alternative names.
For example, save this map as `concepts.json` outside the checkout.

```json
{
  "panel label": ["display caption", "screen tag"],
  "manual": ["guide"]
}
```

Every normalized phrase must occur just once, including preferred terms.
An empty object disables aliases. The matcher case-folds and normalizes
Unicode to NFC, groups letters and digits into words and treats punctuation
and underscores as separators. It scans left to right, using the longest
matching phrase at each position. A phrase becomes one term in both the
query and the passage. The query needs at least one word.

BM25 ranks passages using each distinct query term once. Its weights favor
terms found in fewer passages and discount repetition and passage length.
The implementation uses `k1 = 1.2`, `b = 0.75` and
`idf = ln(1 + (N - df + 0.5) / (df + 0.5))`, where `N` counts passages
and `df` counts those containing the term. Ties follow source ID and then
reader order. The positive integer `--limit` defaults to 10.

The vocabulary determines which expressions count as equivalent. A word
with multiple meanings can yield irrelevant results, and an unlisted
paraphrase may be missed. Scores depend on the corpus and have no
probability interpretation. The command rebuilds the index in memory on
each run. It uses no language model, embeddings, downloads or service.

## Follow revisions and read surrounding passages

```sh
python3 -m englib related examples/inventory.json manual-1 --depth 2
python3 -m englib related examples/inventory.json manual-2 --location line:2 --radius 1
```

`related` starts at a searchable source and follows undirected links up to
the requested number of hops (default 1). Nodes show source ID, revision
and shortest distance. Edges indicate a shared family (`family`), a
declared link in either direction (`related`) or equal declared fingerprints
(`same_bytes`). A source without search permission cannot serve as a bridge.
The graph uses inventory declarations alone. Family membership can include
variants, and the revision labels imply no chronology or supersession.

With `--location`, the command checks the starting file against its pin and
adds the exact passage and its neighbors, each with a citation. Copy the
location from a search hit. The radius counts extracted passages on each
side and defaults to 1. Use 0 for the cited passage alone. This window can
cross a heading or table boundary and skips blank passages.

## Compare retrieval on held-out questions

Choose a new directory for this invented study. From the checkout, run

```sh
python3 -m englib synthetic ../demo-study
python3 -m englib benchmark ../demo-study/inventory.json ../demo-study/private/evaluation.json --k 1
```

The eight invented questions ask about a `tag` or `hue`. The corresponding
passages use `label` and `color`. This small example illustrates a vocabulary
effect. It gives no estimate of performance on another collection.

| Mode | Matching rule | Hits at 1 |
| --- | --- | --- |
| `literal` | Case-insensitive full query substring in inventory and reader order | 0 of 8 |
| `lexical` | BM25 on words | 4 of 8 |
| `semantic` | BM25 on mapped terms | 8 of 8 |

For your own study, use the private [evaluation key](datasets.md) with
`id`, `question`, `answer` and one complete `citation` per row. Use the same
`--seed` as the split (default `0`). Each cited source must permit search
and be assigned to evaluation. The bundled `examples/evaluation.json` cites
a sheet without search permission, so the benchmark refuses it.

The evaluator checks the keys against the complete passages. Each mode
then receives the question alone and searches the same set of searchable
evaluation passages. A hit requires the exact source, revision, fingerprint
and location. The report contains only aggregate counts, `hit_at_k` (share
of questions with a hit in the first k results) and `mrr_at_k` (mean
reciprocal rank over all questions, with misses worth zero). The positive
cutoff `--k` defaults to 10. At k = 2 the example lexical mode retrieves
every target, half at rank 2, for a mean reciprocal rank of 0.75.

Decide on `--concepts` and the cutoff before using held-out keys. Keep keys
and evaluation sources away from training. These metrics measure retrieval
of one designated passage per question. They cannot credit other valid
sources or establish that an answer is correct.
