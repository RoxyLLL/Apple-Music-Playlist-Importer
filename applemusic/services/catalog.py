"""Manual catalog lookup with at most one subtitle fallback."""

import re
from typing import Optional

from applemusic.client import AppleMusicClient
from applemusic.matcher.cleaner import TextCleaner
from applemusic.models import CatalogSearchOutcome

SEARCH_FAILURES = {"rate_limited", "auth_failed", "upstream_error", "network_error", "timeout"}


def _subtitle_query(raw_q: str, primary: str) -> Optional[str]:
    bracket_matches = re.findall(r"[\(（【\[]([^()（）【\]]*)[\)）】\]]", raw_q)
    seen_queries = {primary.lower(), raw_q.lower()}
    for b_text in bracket_matches:
        b_clean = re.sub(r"[()（）【】\[\]《》「」『』\"]", " ", b_text).strip()
        if len(b_clean) < 2:
            continue

        # Candidate query extraction: if bracket contains a dash (e.g. "The Show - Live at Wembley"),
        # try the base song title first if not a version note
        candidate_b_queries = [b_clean]
        parts = TextCleaner.split_title_segments(b_clean)
        if len(parts) > 1 and not TextCleaner.is_version_or_context_note(parts[0]):
            candidate_b_queries.insert(0, parts[0].strip())

        for cand_q in candidate_b_queries:
            if len(cand_q) < 2:
                continue
            # Skip if version info, venue/tour note, work source, or credit/cover annotation
            if TextCleaner.is_version_or_context_note(cand_q):
                continue

            b_lower = cand_q.lower()
            if b_lower in seen_queries:
                continue

            return cand_q
    return None


def search_manual_catalog(
    client: AppleMusicClient, query: str, storefront: str, limit: int
) -> CatalogSearchOutcome:
    raw_q = query.strip()
    clean_q = re.sub(r"[()（）【】\[\]《》「」『』\"]", " ", raw_q)
    clean_q = re.sub(r"\s+", " ", clean_q).strip()
    query_to_use = clean_q if len(clean_q) >= 2 else raw_q

    outcome = client.search_catalog(query_to_use, storefront, limit)
    if outcome.kind == "no_hits":
        subtitle = _subtitle_query(raw_q, query_to_use)
        if subtitle:
            fallback = client.search_catalog(subtitle, storefront, limit)
            if fallback.kind in SEARCH_FAILURES or (fallback.kind == "ok" and fallback.tracks):
                return fallback
    return outcome
