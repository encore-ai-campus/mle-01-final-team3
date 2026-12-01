"""Validate evaluation records against the actual chunk corpus."""
import importlib.util
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "evaluation_generator", ROOT / "scripts/generate_search_evaluation_set.py"
)
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)


class SearchEvaluationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chunks = generator.load_chunks(ROOT)
        cls.records = generator.build_jsonl_records(
            cls.chunks, ROOT / "data/data_chunking/text_chunks.jsonl"
        )
        cls.samples = {
            r.get("case_id", r.get("sample_id")): r
            for r in cls.records
            if r["record_type"] in {"search_evaluation_case", "violation_label_sample"}
        }

    def test_actual_corpus_and_metadata(self):
        metadata = self.records[0]
        self.assertTrue(Path(metadata["source_chunks"]).is_file())
        self.assertEqual(metadata["source_chunk_count"], len(self.chunks))
        self.assertEqual(len(self.samples), 15)

    def test_precise_chunks_and_allowed_answers(self):
        for rid, suffix in [("Q02", "R025"), ("L02", "R025"),
                            ("Q03", "R012"), ("L03", "R012")]:
            r = self.samples[rid]
            expected = "426e03491e10c123:B001:" + suffix
            actual = (r["answer"]["relevant_chunk_ids"][0]
                      if rid.startswith("Q") else r["source"]["chunk_id"])
            self.assertEqual(actual, expected, rid)
        self.assertIn("7d237411cc7cb62e:A008:P001:I005",
                      self.samples["Q02"]["answer"]["allowed_answer_chunk_ids"])
        self.assertIn("426e03491e10c123:B001",
                      self.samples["Q03"]["answer"]["allowed_answer_chunk_ids"])

    def test_quotes_locations_and_expressions(self):
        compact = lambda s: re.sub(r"\s+", "", s)
        for rid, r in self.samples.items():
            with self.subTest(record=rid):
                if rid.startswith("Q"):
                    a = r["answer"]
                    ids = a["relevant_chunk_ids"]
                    quote = a["citation"]
                    locations = a["source_locations"]
                    for cid in a["allowed_answer_chunk_ids"]:
                        self.assertIn(cid, self.chunks)
                else:
                    ids = [r["source"]["chunk_id"]]
                    quote = r["evidence_quote"]
                    locations = [r["source"]]
                self.assertTrue(quote)
                self.assertTrue(any(compact(quote) in compact(self.chunks[cid]["text"])
                                    for cid in ids))
                for cid in ids:
                    self.assertNotEqual(compact(quote), compact(self.chunks[cid]["text"]))
                for loc in locations:
                    chunk = self.chunks[loc["chunk_id"]]
                    for key in ("source_page", "source_span", "source_path"):
                        self.assertEqual(loc[key], chunk.get(key))
                    self.assertTrue((ROOT / loc["source_path"]).is_file())
                for expression in r["violation_expression"].split(";"):
                    self.assertIn(expression.strip(), r["advertisement_copy"])

    def test_examples_include_governing_item(self):
        for rid in ("L08", "L09"):
            quote = self.samples[rid]["evidence_quote"]
            self.assertTrue(quote.startswith("나. "), rid)
            self.assertIn("(예시)", quote)

    def test_l10_uses_explicit_statutory_example(self):
        r = self.samples["L10"]
        self.assertEqual(r["violation_type_code"], "5-다")
        self.assertEqual(r["source"]["chunk_id"], "426e03491e10c123:B001:R026")
        self.assertEqual(r["advertisement_copy"], "단체추천")
        self.assertEqual(r["violation_expression"], "단체추천")
        self.assertIn('"단체추천"', r["evidence_quote"])
        self.assertFalse(r["hold_review"])
        self.assertIsNone(r["hold_reason"])
        definitions = next(r for r in self.records if r["record_type"] == "violation_label_definitions")
        self.assertIn("5-다", {d["code"] for d in definitions["definitions"]})

    def test_checked_in_jsonl_matches_generator(self):
        expected_types = [
            ("검색_평가셋_5건.jsonl", {"metadata", "search_evaluation_case"}),
            ("검색_평가셋_위반라벨_10건.jsonl",
             {"metadata", "violation_label_definitions", "violation_label_sample", "golden_set_policy"}),
        ]
        for name, types in expected_types:
            saved = [json.loads(line) for line in
                     (ROOT / "data/data_evaluation" / name).read_text(encoding="utf-8").splitlines()]
            # Absolute corpus paths may differ between checkouts.
            saved[0]["source_chunks"] = self.records[0]["source_chunks"]
            self.assertEqual(saved, [r for r in self.records if r["record_type"] in types])


if __name__ == "__main__":
    unittest.main()
