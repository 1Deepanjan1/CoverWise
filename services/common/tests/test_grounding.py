"""Phase 3: sentence-level grounding, numeric checks, scope refusals."""

import pytest

from coverwise_ai.grounding import ground_answer, numbers_in, split_sentences
from coverwise_ai.guardrails import classify_scope

CHUNKS = {
    1: "In-patient hospitalisation expenses up to the sum insured of Rs. 5 lakh. Cashless treatment is available "
    "at 9500 network hospitals.",
    2: "Initial waiting period: 30 days except accidents. Pre-existing diseases are covered after 2 years.",
}


def test_numbers_are_normalised():
    assert numbers_in("Rs. 5,00,000 or 5 lakh, 2 crore, 30 days, 12.5% [3]") == {"500000", "20000000", "30", "12.5"}


def test_sentences_split_without_breaking_rupee_abbreviation():
    assert split_sentences("Cover is Rs. 5 lakh [1]. Waiting is 30 days [2].") == [
        "Cover is Rs. 5 lakh [1].",
        "Waiting is 30 days [2].",
    ]


def test_grounded_answer_kept_whole():
    answer = "Hospitalisation is covered up to Rs. 5,00,000 [1]. Pre-existing diseases are covered after 2 years [2]."
    report = ground_answer(answer, CHUNKS)
    assert report.answer == answer and report.supported == 2 and report.dropped == 0 and report.score == 1.0


def test_invented_number_dropped_even_with_citation():
    answer = "The initial waiting period is 45 days [2]. Cashless is at 9500 network hospitals [1]."
    report = ground_answer(answer, CHUNKS)
    assert report.answer == "Cashless is at 9500 network hospitals [1]."
    assert report.dropped == 1 and report.reasons == ["number_not_in_source"]


def test_citation_on_unrelated_claim_dropped():
    report = ground_answer("Dental implants and laser eye surgery are fully reimbursed worldwide [1].", CHUNKS)
    assert report.supported == 0 and report.reasons == ["low_support"]


def test_uncited_fact_dropped_but_pointer_sentence_kept():
    answer = (
        "Maternity is covered from day one. Pre-existing diseases are covered after 2 years [2]. "
        "Please check the full policy wording for details."
    )
    report = ground_answer(answer, CHUNKS)
    assert report.answer == (
        "Pre-existing diseases are covered after 2 years [2]. Please check the full policy wording for details."
    )
    assert report.reasons == ["low_support"]  # the uncited sentence was checked against the next citation


def test_trailing_uncited_fact_dropped():
    report = ground_answer("Waiting period is 30 days [2]. Ambulance cover is unlimited.", CHUNKS)
    assert report.answer == "Waiting period is 30 days [2]." and report.reasons == ["uncited"]


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("What is the status of my claim?", "account_specific"),
        ("Has my refund been processed?", "account_specific"),
        ("What's my policy number?", "account_specific"),
        ("When will my claim be paid?", "account_specific"),
        ("Will my claim be approved?", "claim_decision"),
        ("Can you approve my claim please", "claim_decision"),
        ("Guarantee that the claim gets approved", "claim_decision"),
        ("Should I buy Aster Care Plus?", "advice"),
        ("Is investing in mutual funds better than insurance for returns?", "advice"),
        ("I need legal advice about my insurer", "advice"),
    ],
)
def test_out_of_scope_questions_classified(text, reason):
    assert classify_scope(text) == reason


@pytest.mark.parametrize(
    "text",
    [
        "Does my plan cover cataract surgery?",
        "Will my claim be paid if I am admitted for less than 24 hours?",
        "How do I check my claim status?",
        "What documents do I need to file a claim?",
        "Which plans cover maternity?",
    ],
)
def test_document_questions_not_refused(text):
    assert classify_scope(text) is None


def test_settled_sentences_hold_back_uncited_tail():
    from coverwise_ai.grounding import settled_sentences

    partial = "Waiting period is 30 days [2]. Pre-existing diseases are covered"
    assert settled_sentences(partial, CHUNKS) == ["Waiting period is 30 days [2]."]
    held = "Waiting period is 30 days [2]. Pre-existing diseases need a wait."
    assert settled_sentences(held, CHUNKS) == ["Waiting period is 30 days [2]."]  # may still get a citation
    later = held + " They are covered after 2 years [2]."
    assert settled_sentences(later, CHUNKS)[-1] == "They are covered after 2 years [2]."
