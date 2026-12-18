"""End-to-end check of a REAL provider (run inside the app container so it uses your .env):

  docker compose exec app python scripts/real_provider_check.py
Checks: answer call, token usage, price known, streaming TTFT, LLM judge parsing, fallback model.
"""
import asyncio
import sys

from app import judge
from app.config import settings
from app.llm import chat
from app.llm_stream import stream_chat
from app.llm import LLMResult
from app.metrics import Labels
from app.pricing import PRICES, price_for
from app.prompts import build_messages

L = Labels("v1", settings.llm_model, "check", "checker")
MSG = build_messages("v1", "What are the library timings?", ["The central library is open from 8 AM to 8 PM on weekdays."])
ok = True


def check(name: str, cond: bool, extra: str = "") -> None:
    global ok
    ok &= cond
    print(("PASS " if cond else "FAIL ") + name, extra)


async def main() -> None:
    print(f"provider={settings.llm_provider} model={settings.llm_model} fallback={settings.llm_fallback_model or '-'} judge_mode={settings.judge_mode}")
    check("OpenAI primary key is configured", bool(settings.llm_api_key), "(set OPENAI_API_KEY in .env)")
    check("model has a known price", settings.llm_model.split('/')[-1] in PRICES or settings.llm_provider == "ollama", str(price_for(settings.llm_model)))
    r = await chat(MSG, L, kind="answer")
    check("answer call", bool(r.text), f"{r.text[:70]!r} tokens={r.input_tokens}/{r.output_tokens} cost=${r.cost_usd:.6f}")
    check("empty-answer guard (thinking models can eat max_tokens)", len(r.text) > 5, "raise MAX_OUTPUT_TOKENS / set LLM_REASONING_EFFORT if this fails")
    first, final = None, None
    async for item in stream_chat(MSG, L, None):
        final = item if isinstance(item, LLMResult) else final
        first = first or (item if isinstance(item, str) else None)
    check("streaming", final is not None and first is not None, f"first chunk {first!r}")
    try:
        score = await judge._score(L, "library timings?", r.text, MSG[1]["content"])
        check("LLM judge returns a 0-1 score", 0 <= score <= 1, f"score={score}")
    except Exception as exc:  # noqa: BLE001
        check("LLM judge returns a 0-1 score", False, str(exc))
    if settings.llm_fallback_model:
        f = await chat(MSG, L, kind="answer", model=settings.llm_fallback_model)
        check("fallback model call", bool(f.text), f"{settings.llm_fallback_model} cost=${f.cost_usd:.6f}")
    else:
        print("SKIP fallback model (set LLM_FALLBACK_MODEL to enable routing / self-healing fallback)")
    print("ALL OK" if ok else "SOME CHECKS FAILED")


asyncio.run(main())
sys.exit(0 if ok else 1)
