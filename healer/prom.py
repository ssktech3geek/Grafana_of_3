"""Thin async clients for Prometheus (diagnosis + verification) and Tempo (culprit traces)."""
from __future__ import annotations

import logging
import math
import time

import httpx

log = logging.getLogger("healer")


class Prom:
    def __init__(self, url: str) -> None:
        self.http = httpx.AsyncClient(base_url=url, timeout=10)

    async def vec(self, expr: str, at: float | None = None) -> list[tuple[dict[str, str], float]]:
        try:
            r = await self.http.get("/api/v1/query", params={"query": expr, **({"time": at} if at else {})})
            r.raise_for_status()
            rows = r.json()["data"]["result"]
        except Exception as exc:  # noqa: BLE001
            log.warning("prometheus query failed (%s): %s", exc, expr[:100])
            return []
        out = []
        for row in rows:
            v = float(row["value"][1])
            if not (math.isnan(v) or math.isinf(v)):
                out.append((row["metric"], v))
        return out

    async def val(self, expr: str, at: float | None = None) -> float | None:
        rows = await self.vec(expr, at)
        return rows[0][1] if rows else None

    async def top(self, expr: str, label: str) -> tuple[str | None, float, float]:
        """For a `sum by (label)(...)` expression: (top label value, its value, total of all values)."""
        rows = [(m.get(label), v) for m, v in await self.vec(expr) if m.get(label)]
        if not rows:
            return None, 0.0, 0.0
        rows.sort(key=lambda r: r[1], reverse=True)
        return rows[0][0], rows[0][1], sum(v for _, v in rows)


class Tempo:
    def __init__(self, url: str) -> None:
        self.http = httpx.AsyncClient(base_url=url, timeout=10)

    async def search(self, traceql: str, limit: int = 3) -> list[dict]:
        now = int(time.time())
        try:
            r = await self.http.get("/api/search", params={"q": traceql, "limit": limit, "start": now - 1800, "end": now})
            r.raise_for_status()
            return r.json().get("traces", [])[:limit]
        except Exception as exc:  # noqa: BLE001
            log.warning("tempo search failed (%s)", exc)
            return []


async def _range(self: "Prom", expr: str, start: float, end: float, step: int) -> list[tuple[dict[str, str], list[tuple[float, float]]]]:
    try:
        r = await self.http.get("/api/v1/query_range", params={"query": expr, "start": start, "end": end, "step": step})
        r.raise_for_status()
        rows = r.json()["data"]["result"]
    except Exception as exc:  # noqa: BLE001
        log.warning("prometheus range query failed (%s): %s", exc, expr[:100])
        return []
    return [(row["metric"], [(float(t), float(v)) for t, v in row["values"] if v not in ("NaN", "+Inf", "-Inf")]) for row in rows]


Prom.range = _range  # type: ignore[attr-defined]
