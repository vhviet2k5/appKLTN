"""News/Event Crawler sub-agent.

Own focused pipeline: RSS crawl -> location filter -> crowd estimate.
Returns a structured digest for the supervisor agent to synthesize.
"""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

from viettravel.tools.crowd_estimator import estimate_crowd
from viettravel.tools.news_crawler import digest_for_location


async def run_news_agent(location: str, visit_date: date | None = None) -> dict[str, Any]:
    """Returns {location, level, reasons, related_news_titles, news_items}."""
    news_digest = await asyncio.to_thread(digest_for_location, location)
    crowd = await estimate_crowd(location, visit_date, news_digest=news_digest)
    return {
        "location": location,
        "level": crowd["level"],
        "reasons": crowd["reasons"],
        "related_news_titles": crowd["related_news_titles"],
        "news_items": news_digest.get("items", []),
    }
