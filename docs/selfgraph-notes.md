# SelfGraph notes (verified)

Pinned to commit `c4008cd8863b7143299dc23a27da67edb8510eba` (2026-12-14), version string `0.3.1.dev0` (D-023).
Every signature below was read in the SelfGraph docs and executed on `SQLiteStore`
(`tests/integration/test_graph_sqlite.py`); the time reads, supersede, namespace isolation and
`check_answerable` were also run on HydraDB 0.5.0 (`tests/integration/test_graph_live.py`, `HYDRADB_LIVE=1`).
Our wrapper is `throughline.graph.open_graph(namespace)`.

## Opening a graph

```python
SelfGraph(store, *, namespace="default", schema=None, schema_mode="warn", contradiction=None, ...)
SQLiteStore(path="selfgraph.sqlite", *, read_only=False)        # one file, many namespaces
HydraDBStore(uri, *, auth=("neo4j", token), database=None)      # constructing does not connect
async with open_graph("user_ab12") as graph: ...                # ours: schema + supersede preset
```

- `async with SelfGraph(...)` initialises the store and closes it on exit.
- Namespaces: SelfGraph only requires a non-empty string without surrounding whitespace or control
  characters. We restrict ours to `[a-z0-9_]{1,63}` (`validate_namespace`).
- `contradiction="supersede"` is not the default (the default `warn` keeps both facts current).

## Writing facts

```python
r = await graph.insert.facts(
    {
        "entities": [
            {"type": "Organization", "name": "Acme Corp"},
            {"type": "Person", "name": "Ann"},
        ],
        "relations": [
            {
                "from_entity": "person:ann",
                "type": "CEO_OF",
                "to_entity": "organization:acme",
                "event_time": "2020-01-01",
            }
        ],
    },
    source_id="https://news.example/story",  # article URL
)
r.warnings  # e.g. relation_superseded
```

- `entity_id(type, name)` builds ids; company suffixes drop (`Organization`+`Roundtrip Co` ->
  `organization:roundtrip`). Always use `throughline.graph.batching.make_entity_id`.
- Relations must reference entities in the same call or already stored; otherwise the whole batch fails.
- `event_time` is ISO 8601 text; no offset means UTC.
- A relation's `evidence: [{"quote": ...}]` is accepted but the quote does not show up in `retrieve`
  context or `evidence`. Passages come only from `insert.text` (next section).

## Passages: `insert.text(..., facts=...)`

```python
await graph.insert.text(article_text, source_id=url, facts=facts, event_time="2023-10-07")
res = await graph.retrieve("who acquired Beta Inc", numbered=True)
[e for e in res.evidence if e.kind == "passage"]  # text = stored passage, source_id = url
```

With `facts=` no LLM runs. The text is stored as the source, so retrieval returns passage records.
A graph written only with `insert.facts` has relation and entity records with a `source_id` but no
passages. The writer (#8) must therefore call `insert.text(..., facts=...)` to show a supporting passage.
Both `insert.facts` and `insert.text` obey the graph's contradiction mode.

## `retrieve` and numbered evidence

```python
res = await graph.retrieve(query, *, entity_ids=None, depth=3, k=20, max_nodes=200,
                           budget_tokens=3000, as_of=None, known_at=None, numbered=False,
                           skip_hubs=False, context_format="prompt", ...)
res.reason          # None, "empty_graph", "no_seeds_matched", "no_visible_context"
res.context         # "SOURCE #1 | ..." / "GRAPH #2 | A -[CEO_OF]-> B" lines
res.evidence        # only with numbered=True: [ContextEvidence(n, kind, id, text, source_id,
                    #   source_version, source_ids)], kind in passage|relation|preference|decision|entity
res.context_records # same records with `labels`, also when not numbered
```

- `source_id` is the article URL. `source_version` is set for passages only.
- Real behaviour that differs from the original design: `source_ids` are the sources whose evidence is current at
  the read time. With `as_of` earlier than the date the fact was written (a backfilled article read at its
  publication date), relation records come back with `source_ids == []`. Use `known_at`, or
  attribute sources from our own app DB (`article.source_url`), to cite those. Tested.
- Records beyond `budget_tokens` are neither included nor numbered.

## `as_of` and `known_at`

```python
await graph.retrieve(q, as_of="2023-10-01")  # valid then, using everything stored since
await graph.retrieve(q, known_at=stamp)  # what the graph held at `stamp`
await graph.check_answerable(q, as_of=..., known_at=...)
```

- `as_of` hides a relation until its `event_time`. A newer write (later `event_time`) retires an older
  single-valued relation from that time on; earlier `as_of` still shows the older one.
- `known_at` takes an ISO timestamp; with no digits past milliseconds it covers that whole millisecond.
  Capture it as `datetime.now(UTC).isoformat()` and leave a few ms either side (tests sleep 50 ms).
  `as_of` defaults to `known_at` when only `known_at` is given.
- Verified on both stores: write fact A, stamp, write fact B, `known_at=stamp` shows only A.

## `check_answerable`

```python
rep = await graph.check_answerable("who acquired Beta Inc", *, terms=None, as_of=None,
                                   known_at=None, depth=3)
rep.verdict   # "answerable" | "partial" | "uncertain" | "not_answerable"
rep.missing   # uncovered terms; rep.terms[i].status in entity|type|relation|property|passage|schema_only|missing
```

- It is a lexical term-coverage check. Our spec's "not grounded -> abstain" maps to `not_answerable`
  (verified: an unknown entity gives `not_answerable`, a known one `answerable`, and `as_of` before
  any fact gives `not_answerable`). `partial` and `uncertain` need a policy in the answer issue.
- A schema type that nothing stored uses (`schema_only`) counts as missing: a schema never makes a
  question answerable on its own.
- It is a method on the graph. The original design said "on the question terms"; the question text is enough.

## `check_citations`

```python
rep = await graph.check_citations(answer_text, res)  # or the module function; res or res.evidence
rep.ok, rep.unknown, rep.uncited, rep.unsupported  # lists of numbers / sentences
```

- No LLM. `uncited` = sentences without `[n]`; `unknown` = numbers not in the evidence;
  `unsupported` = sentence words absent from every cited record (word match, plural-insensitive).
- Passage citations are the safe path: `"Acme Corp acquired Beta Inc [1]."` passes against the passage.
  A paraphrase of a relation line (`Ann leads Acme`) fails against `Ann -[CEO_OF]-> Acme`.
  It does not understand negation. It raises `ValidationError` when the result has no numbered evidence.

## Single-valued relations

```python
{"type": "CEO_OF", "to": {"max_count": 1}}  # one current CEO per organization
{"type": "WORKS_AT", "from": {"max_count": 1}}  # one employer per person
SelfGraph(store, schema=schema, contradiction="supersede")
```

- With `supersede`, a newer relation (by `event_time`, then write order) retires older ones past
  `max_count`; the write result has a `relation_superseded` warning. The retired version keeps
  `is_current=False`, `invalidated_by`, `invalidated_at`, and is listed by
  `relations.list(include_invalidated=True)`. Default `relations.list` shows current ones only.
- In `warn` mode both stay current and `retrieve` marks them `[conflict]`.

## Other facts we depend on

- Namespaces share one SQLite file and one HydraDB database; reads and writes are per namespace
  (isolation tested on both). On HydraDB every namespace shares one write lease: one write at a time
  per database.
- SelfGraph splits Bolt write batches itself (1,000 rows, under the 2 MiB message cap) on HydraDB.
  Our `split_facts` keeps our payloads below 1,000 relations anyway (HydraDB #1476).
- `graph.drop_namespace(confirm=ns)` exists. We do not use it on HydraDB (D-010, issues #1477/#1478);
  it was not exercised here.
- `SQLiteStore` has no Cypher; use the typed calls.

## Writer facts (issue #8, verified by execution on SQLite and HydraDB 0.5.0)

- `insert.text(..., facts=..., replace_source=True)` returns `status` in `created | updated | unchanged`. The same text again is `unchanged` with no `source_unchanged` warning and zero created rows, even though the docs say text given with `facts` is always written.
- `facts={"entities": [], "relations": []}` keeps the spaCy/regex extractor out; with `facts=None` it runs and writes junk relations.
- Relation evidence `{source_id, quote}` is stored (`relations.evidence`) but the quote is not returned by `retrieve`.
- A relation dated before its article (relation 2023-09-10, article 2023-10-07): `as_of` between the two returns the relation with `source_id=None`, `source_ids=[]` and no passage. `as_of` after the article date returns all of them. See `graph/provenance.py`.
- Numbered evidence on HydraDB matched SQLite for the sample: same kinds, counts and numbering, `check_citations` ok for a quoted passage sentence, not ok for an invented claim. `check_answerable` gave `partial` (not `not_answerable`) for an off-topic question whose words were partly in the graph.
- Chunk count is not on the result; we report `len(chunk_text(body))` (512 tokens, 64 overlap).
