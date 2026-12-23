"""P2-17 OpenAI-family token-estimate accuracy regression tests.

These tests compare the committed deterministic corpus, whose exact counts came
from the repository's offline Go tokenizer, against services/context estimates
and the configured family safety buffers. Claude and proxy budget admission are
explicitly outside this slice.
"""

from __future__ import annotations

import hashlib
import json
import unittest
from dataclasses import dataclass
from pathlib import Path

from app.budget import BudgetCalculator, BudgetRequest, Message
from app.capability_catalog import (
    CapabilityCatalog,
    ModelCapability,
    TokenizerFamilyPolicy,
    default_catalog,
)
from app.estimate import ESTIMATE_CHARS_DIV_4, estimate_tokens

_ROOT = Path(__file__).resolve().parents[3]
_CORPUS_PATH = (
    _ROOT / "engineering" / "evidence" / "p2-17-token-estimate-accuracy" / "corpus.v1.json"
)
_OPENAI_FAMILIES = ("o200k_base", "cl100k_base")
_REQUIRED_CATEGORIES = [
    "ascii_prose",
    "cjk_non_ascii",
    "code_json_punctuation",
    "emoji",
    "long_near_window",
]
_TOKENIZER_MAX_INPUT_BYTES = 100 * 1024
_EXPECTED_SOURCE_COMMIT = "d906966b397adb01768f3719dc40cbb3d3bac2b7"
_EXPECTED_VECTOR_ERRORS = {
    "o200k_base": {
        "ascii_prose_s1": (-7, 7),
        "ascii_prose_m10": (-72, 72),
        "ascii_prose_l100": (-724, 724),
        "code_json_s1": (11, 11),
        "code_json_m10": (117, 117),
        "code_json_l50": (587, 587),
        "cjk_s1": (44, 44),
        "cjk_m5": (220, 220),
        "cjk_l10": (440, 440),
        "emoji_s1": (27, 27),
        "emoji_m5": (136, 136),
        "emoji_l10": (272, 272),
        "long_near_window_prose_n440": (-3189, 3189),
        "long_near_window_prose_n939": (-6807, 6807),
    },
    "cl100k_base": {
        "ascii_prose_s1": (-7, 7),
        "ascii_prose_m10": (-72, 72),
        "ascii_prose_l100": (-724, 724),
        "code_json_s1": (9, 9),
        "code_json_m10": (97, 97),
        "code_json_l50": (487, 487),
        "cjk_s1": (75, 75),
        "cjk_m5": (375, 375),
        "cjk_l10": (750, 750),
        "emoji_s1": (45, 45),
        "emoji_m5": (226, 226),
        "emoji_l10": (452, 452),
        "long_near_window_prose_n440": (-3189, 3189),
        "long_near_window_prose_n939": (-6807, 6807),
    },
}
_WORST_UNDERCOUNT = {
    "o200k_base": (587, "code_json_l50", "code_json_punctuation"),
    "cl100k_base": (750, "cjk_l10", "cjk_non_ascii"),
}
_EXPECTED_ERRORS = {
    "o200k_base": (-6807, 587, 6807),
    "cl100k_base": (-6807, 750, 6807),
}
_EXPECTED_SIZES = {
    "ascii_prose_s1": (109, 109),
    "ascii_prose_m10": (1090, 1090),
    "ascii_prose_l100": (10900, 10900),
    "code_json_s1": (125, 125),
    "code_json_m10": (1250, 1250),
    "code_json_l50": (6250, 6250),
    "cjk_s1": (88, 250),
    "cjk_m5": (440, 1250),
    "cjk_l10": (880, 2500),
    "emoji_s1": (23, 76),
    "emoji_m5": (115, 380),
    "emoji_l10": (230, 760),
    "long_near_window_prose_n440": (47960, 47960),
    "long_near_window_prose_n939": (102351, 102351),
}


@dataclass(frozen=True)
class _Measurement:
    vector_id: str
    category: str
    estimated: int
    exact: int

    @property
    def signed_error(self) -> int:
        return self.exact - self.estimated

    @property
    def absolute_error(self) -> int:
        return abs(self.signed_error)

    @property
    def undercount(self) -> int:
        return max(0, self.signed_error)


def _load_corpus() -> dict:
    return json.loads(_CORPUS_PATH.read_text(encoding="utf-8"))


def _expanded_text(vector: dict) -> str:
    return str(vector["unit"]) * int(vector["repeat"])


def _corpus_hash(vectors: list[dict]) -> str:
    digest = hashlib.sha256()
    for vector in vectors:
        exact = vector["exact_tokens"]
        digest.update(
            (
                f"{vector['id']}\n{vector['category']}\n{vector['unit']}\n"
                f"{vector['repeat']}\n{vector['char_count']}\n{vector['byte_count']}\n"
                f"{exact['o200k_base']}\n{exact['cl100k_base']}\n"
            ).encode()
        )
    return digest.hexdigest()


def _measure_family(
    vectors: list[dict], family: str
) -> tuple[TokenizerFamilyPolicy, list[_Measurement]]:
    catalog = default_catalog()
    policy = catalog.family_policy(family)
    measurements: list[_Measurement] = []
    for vector in vectors:
        estimate, kind = estimate_tokens(_expanded_text(vector), policy)
        if kind != policy.estimate_kind:
            raise AssertionError(f"{vector['id']} estimate kind {kind!r} != {policy.estimate_kind!r}")
        measurements.append(
            _Measurement(
                vector_id=vector["id"],
                category=vector["category"],
                estimated=estimate,
                exact=vector["exact_tokens"][family],
            )
        )
    return policy, measurements


def _production_safety_buffer(
    catalog: CapabilityCatalog,
    model: ModelCapability,
    policy: TokenizerFamilyPolicy,
) -> int:
    budget = BudgetCalculator(catalog).calculate(
        BudgetRequest(model=model.model_id, messages=(), directive="")
    )
    expected = int(model.context_window * policy.safety_buffer_fraction)
    if budget.safety_buffer != expected:
        raise AssertionError(
            f"{model.model_id} production safety_buffer {budget.safety_buffer} != "
            f"catalog safety_buffer {expected}"
        )
    return budget.safety_buffer


def _assert_buffers_cover(
    catalog: CapabilityCatalog,
    family: str,
    policy: TokenizerFamilyPolicy,
    measurements: list[_Measurement],
) -> _Measurement:
    models = [m for m in catalog.models.values() if m.tokenizer_family == family]
    if not models:
        raise AssertionError(f"no models configured for tokenizer family {family}")
    worst = max(measurements, key=lambda m: (m.undercount, m.vector_id))
    for model in models:
        buffer_tokens = _production_safety_buffer(catalog, model, policy)
        if worst.undercount > buffer_tokens:
            raise AssertionError(
                f"{family} worst undercount {worst.undercount} tokens "
                f"({worst.vector_id}/{worst.category}) exceeds {model.model_id} safety "
                f"buffer {buffer_tokens} tokens "
                f"({model.context_window} * {policy.safety_buffer_fraction:.2f})"
            )
    return worst


class TokenEstimateAccuracyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.corpus = _load_corpus()
        self.vectors = self.corpus["vectors"]

    def test_corpus_provenance_and_categories(self) -> None:
        self.assertEqual(self.corpus["schema_version"], 1)
        provenance = self.corpus["provenance"]
        self.assertEqual(provenance["generator"], "packages/tokenizer/scripts/export_estimate_corpus")
        self.assertEqual(provenance["source_commit"], _EXPECTED_SOURCE_COMMIT)
        self.assertIn("export_estimate_corpus", provenance["command"])
        self.assertIn(provenance["source_commit"], provenance["command"])
        self.assertEqual(provenance["sample_count"], len(self.vectors))
        self.assertEqual(provenance["sample_count"], 14)
        self.assertEqual(provenance["categories"], _REQUIRED_CATEGORIES)
        self.assertEqual(_corpus_hash(self.vectors), provenance["corpus_sha256"])
        ids = [v["id"] for v in self.vectors]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual({v["category"] for v in self.vectors}, set(_REQUIRED_CATEGORIES))
        sizes = {v["id"]: (v["char_count"], v["byte_count"]) for v in self.vectors}
        self.assertEqual(sizes, _EXPECTED_SIZES)
        for vector in self.vectors:
            text = _expanded_text(vector)
            self.assertGreater(vector["repeat"], 0)
            self.assertEqual(vector["char_count"], len(text))
            self.assertEqual(vector["byte_count"], len(text.encode("utf-8")))
            self.assertLessEqual(vector["byte_count"], _TOKENIZER_MAX_INPUT_BYTES)
            self.assertEqual(set(vector["exact_tokens"]), set(_OPENAI_FAMILIES))
            for count in vector["exact_tokens"].values():
                self.assertGreater(count, 0)

    def test_long_near_window_vector_is_under_tokenizer_cap(self) -> None:
        long_vectors = [v for v in self.vectors if v["category"] == "long_near_window"]
        self.assertTrue(long_vectors)
        self.assertTrue(all(v["byte_count"] <= _TOKENIZER_MAX_INPUT_BYTES for v in long_vectors))
        near = next(v for v in long_vectors if v["id"] == "long_near_window_prose_n440")
        text = _expanded_text(near)
        budget = BudgetCalculator().calculate(
            BudgetRequest(
                model="gpt-3.5-turbo",
                messages=[Message(role="user", content=text)],
                directive="",
            )
        )
        available_before_prompt = budget.context_window - budget.response_reserve - budget.safety_buffer
        self.assertGreater(budget.messages_tokens, int(available_before_prompt * 0.8))
        self.assertLessEqual(budget.messages_tokens, available_before_prompt)
        self.assertGreater(budget.usable_budget, 0)

    def test_openai_family_buffers_cover_measured_corpus(self) -> None:
        catalog = default_catalog()
        for family in _OPENAI_FAMILIES:
            policy, measurements = _measure_family(self.vectors, family)
            self.assertEqual(policy.estimate_kind, ESTIMATE_CHARS_DIV_4)
            per_vector = {
                m.vector_id: (m.signed_error, m.absolute_error) for m in measurements
            }
            self.assertEqual(per_vector, _EXPECTED_VECTOR_ERRORS[family])
            signed = [m.signed_error for m in measurements]
            self.assertTrue(any(value < 0 for value in signed))
            self.assertTrue(any(value > 0 for value in signed))
            actual_errors = (min(signed), max(signed), max(abs(value) for value in signed))
            expected_errors = _EXPECTED_ERRORS[family]
            self.assertEqual(actual_errors, expected_errors)
            worst = _assert_buffers_cover(catalog, family, policy, measurements)
            expected_tokens, expected_id, expected_category = _WORST_UNDERCOUNT[family]
            self.assertEqual(
                (worst.undercount, worst.vector_id, worst.category),
                (expected_tokens, expected_id, expected_category),
            )

    def test_configured_buffer_exceedance_and_equality_boundary(self) -> None:
        policy = TokenizerFamilyPolicy(ESTIMATE_CHARS_DIV_4, 0.10)
        catalog = CapabilityCatalog(
            schema_version=1,
            source="test",
            models={
                "tiny": ModelCapability(
                    model_id="tiny",
                    provider="test",
                    context_window=100,
                    max_output_tokens=10,
                    supports_tools=False,
                    supports_vision=False,
                    supports_streaming=True,
                    tokenizer_family="o200k_base",
                )
            },
            tokenizer_families={"o200k_base": policy},
        )
        equal = _Measurement(vector_id="v1", category="emoji", estimated=10, exact=20)
        self.assertEqual(_assert_buffers_cover(catalog, "o200k_base", policy, [equal]).undercount, 10)
        exceeded = _Measurement(vector_id="v2", category="emoji", estimated=10, exact=21)
        with self.assertRaises(AssertionError):
            _assert_buffers_cover(catalog, "o200k_base", policy, [exceeded])


if __name__ == "__main__":
    unittest.main()
