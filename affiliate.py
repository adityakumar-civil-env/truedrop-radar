"""
TrueDrop v3 - Affiliate Link Tagger
Appends Amazon Associates, Flipkart Affiliate, or custom referral tags cleanly
without breaking existing URL query parameters.
"""

from __future__ import annotations

import os
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse


def apply_affiliate_tag(
    url: str,
    store: str,
    amazon_tag: str | None = None,
    flipkart_affid: str | None = None,
    myntra_utm: str | None = None,
) -> str:
    """Return URL with store-specific affiliate query param attached if configured."""
    if not url or not url.startswith(("http://", "https://")):
        return url

    amz = (amazon_tag if amazon_tag is not None else os.getenv("AMAZON_AFFILIATE_TAG", "")).strip()
    flk = (flipkart_affid if flipkart_affid is not None else os.getenv("FLIPKART_AFFID", "")).strip()
    myn = (myntra_utm if myntra_utm is not None else os.getenv("MYNTRA_UTM_SOURCE", "")).strip()

    s = store.lower()
    parsed = urlparse(url)
    params = dict(parse_qsl(parsed.query, keep_blank_values=True))

    if s == "amazon" and amz:
        params["tag"] = amz
    elif s == "flipkart" and flk:
        params["affid"] = flk
    elif s == "myntra" and myn:
        params["utm_source"] = myn
    else:
        return url

    return urlunparse(parsed._replace(query=urlencode(params)))
