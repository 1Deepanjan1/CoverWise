"""Grounded explanations for advisory agents (shared by the Fraud and KYC agents).

The facts are numbered sources written by deterministic rules. With AI_PROVIDER=fake (the default) the caller's
template is used and no model is called. With a real model, every sentence must cite a source and pass the shared
grounding check (numbers and wording must come from the cited source); sentences that fail are dropped. Budget,
guardrail, provider errors or an empty grounded answer fall back to the template, so an explanation always exists and
never says more than the evidence.
"""

import logging

logger = logging.getLogger("agent.explain")


def messages(system: str, sources: dict[int, str], question: str) -> list[dict]:
    blocks = "\n".join(f'<document index="{i}" title="fact {i}">{text}</document>' for i, text in sources.items())
    user = f"{blocks}\nQUESTION: {question}"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def grounded(system: str, sources: dict[int, str], question: str, fallback: str, model=None) -> dict:
    """Returns {text, explained_by: template|model, dropped_sentences[, model_error]}."""
    result = {"text": fallback, "explained_by": "template", "dropped_sentences": 0}
    if model is None:
        from coverwise_ai import settings as ai_settings

        if ai_settings.provider() == "fake":
            return result  # default: no model call, no cost
        from coverwise_ai.chat import get_chat_model

        model = get_chat_model()
    from coverwise_ai.grounding import ground_answer
    from coverwise_ai.guardrails import check_model_output

    try:
        answer = model.complete(messages(system, sources, question), max_tokens=400)
    except Exception as exc:  # noqa: BLE001 - budget, network or provider errors: the template is always available
        logger.warning("explain_failed", extra={"error": type(exc).__name__})
        return {**result, "model_error": type(exc).__name__}
    if not check_model_output(answer).allowed:
        return {**result, "model_error": "OUTPUT_BLOCKED"}
    report = ground_answer(answer, sources)
    if not report.answer.strip():
        return {**result, "dropped_sentences": report.dropped, "model_error": "NOT_GROUNDED"}
    return {"text": report.answer, "explained_by": "model", "dropped_sentences": report.dropped}
