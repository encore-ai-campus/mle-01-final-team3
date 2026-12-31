"""검증기 구성 N을 fvsrc 사본 위에서 불러온다 (원본: integ_1226/scripts/probe.py·run.py의 load)."""
import importlib

verifier = importlib.import_module("fvcore2.verifier")
fixed = importlib.import_module("fvcore_fix.candidates")
verifier.candidates = fixed.candidates
schema = importlib.import_module("fvcore2.schema")
extractors = importlib.import_module("fvcore_fix.extractors")
statements = importlib.import_module("fvcore2.statements")


class Extractor:
    name = "rules"

    def extract(self, text, *, case, candidates, source):
        out = extractors.RuleExtractor().extract(text, case=case, candidates=candidates, source=source)
        return schema.Extraction(relations=[schema.Relation(**vars(r)) for r in out.relations],
                                 ingredients=[schema.IngredientMention(**vars(m)) for m in out.ingredients])


_extractor = Extractor()


def judge(case: dict, confirmed_facts=None) -> dict:
    return verifier.verify(case, _extractor, confirmed_facts=confirmed_facts)


def product_statements(product: dict) -> list:
    return [s for value in product["info"].values() if isinstance(value, str)
            for s, kind in statements.classify_info(value) if kind == "USER_STATEMENT"]
