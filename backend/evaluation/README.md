# Retrieval evaluation

Run from `backend/`:

```bash
python -m app.rag.evaluation --output evaluation/ci-results.json --baseline evaluation/results.json
# Optional: actual semantic model, may download weights; never silently falls back.
python -m app.rag.evaluation --semantic --output evaluation/semantic-results.json
```

`queries.json` v2 contains **102 author-labeled queries** against **19,180 entries**: the original 24 natural-language cases, 48 bilingual rule lookups, and 30 bilingual catalog lookups across 15 categories. This is not a held-out benchmark, exhaustive relevance labeling, or a source fact check. Exact-title and alias lookups make part of the set easier; do not advertise this as overall product accuracy.

Reviewed v2 baseline (`top_k=3`, actual lexical engines, no LLM or embeddings):

| Mode | Hit@3 | Recall@3 | MRR@3 | nDCG@3 |
| --- | ---: | ---: | ---: | ---: |
| TF-IDF | 0.9412 | 0.9167 | 0.8971 | 0.8931 |
| BM25 | 0.9706 | 0.9559 | 0.9461 | 0.9403 |
| Lexical RRF | 0.9608 | 0.9461 | 0.9444 | 0.9365 |

BM25 outperforms fusion on this set. Known fusion misses: colloquial monthly knife rental, Howl history, a Krakow souvenir package, and The Phoenix Collection. Large catalog relations can outrank an intended guide or collection. Category/type filters help; independent paraphrase labeling and title-aware ranking remain useful follow-ups. No weights were tuned to these queries.

The corpus and label set changed, so v1/v2 overall percentages are **not directly comparable**. `archive/v1-results.json` preserves the old report; `results.json` is the explicitly reviewed v2 baseline. Every result includes expected/returned IDs, engine ranks and language breakdown. Out-of-vocabulary rejection is covered by regression tests, separately from this positive-query benchmark.

- Hit@k: whether at least one labeled relevant document appears.
- Recall@k: fraction of all labeled relevant documents retrieved.
- MRR@k: reciprocal rank of the first relevant document, or zero.
- nDCG@k: binary relevance, log-discounted gain normalized by the ideal ranking.
- All aggregates include misses. Duplicate IDs cannot inflate metrics.
- Latency excludes initialization/model loading and is machine dependent; it is informational and not gated.
- Corpus and dataset SHA-256 hashes plus k must match before baseline comparison. CI fails if a recorded ranking metric drops. Changing corpus/labels requires explicit baseline review.
- `--semantic` refuses to report hybrid results if FAISS initialization or any semantic query fails. The default report evaluates the lexical fallback only.

Next useful evaluation: independently label more paraphrases and out-of-domain questions; test the real multilingual model; use a separate tuning split; measure answer citation accuracy independently of retrieval ranking.
