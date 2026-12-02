# Root CI test corpus

`text_chunks.jsonl.gz` is a lossless snapshot of the text corpus used by the
root regression tests. The source `data/data_chunking/text_chunks.jsonl` is
ignored by Git, so a fresh checkout otherwise cannot run the evaluation-set
and violation-code seed tests. The snapshot contains no structured product
records or model weights.

The root CI job restores it to `data/data_chunking/text_chunks.jsonl` and
creates an empty `records/` directory so `chunk_store` selects split storage.
The tests still compare generated evaluation records with the checked-in
evaluation sets; they do not skip corpus-dependent assertions.

When intentionally updating the corpus and its evaluation sets, refresh this
snapshot from the repository root:

```sh
python -c "import gzip; from pathlib import Path; Path('tests/fixtures/text_chunks.jsonl.gz').write_bytes(gzip.compress(Path('data/data_chunking/text_chunks.jsonl').read_bytes(), mtime=0))"
```

Run the root tests after refreshing the snapshot. `mtime=0` avoids embedding
the current timestamp in the gzip header.
