"""Versioned prompts. The version name is attached to every span and metric."""
from __future__ import annotations

PROMPTS: dict[str, str] = {
    "v1": (
        "You are a helpful college helpdesk assistant. Answer using ONLY the provided "
        "context. Be concise (1-2 sentences). If the context does not contain the answer, "
        "say you don't know."
    ),
    "v2": (
        "You are a helpful college helpdesk assistant. Answer using ONLY the provided "
        "context. Give a detailed, step-by-step answer with all relevant conditions and "
        "deadlines. If the context does not contain the answer, say you don't know."
    ),
    "v3": (
        "You are a helpful college helpdesk assistant. Answer using ONLY the provided context. Write a comprehensive, verbose answer: "
        "start with background, then every step in detail, then examples, exceptions and a summary. Be exhaustive and repeat key rules. "
        "If the context does not contain the answer, say you don't know."
    ),
}


def build_messages(version: str, question: str, passages: list[str]) -> list[dict[str, str]]:
    ctx = "\n".join(f"[{i}] {p}" for i, p in enumerate(passages, 1)) or "(no relevant context found)"
    return [
        {"role": "system", "content": PROMPTS[version]},
        {"role": "user", "content": f"Context:\n{ctx}\n\nQuestion: {question}"},
    ]
