import hashlib
import re
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from grant_radar.models import LiveOpportunity


NIH_NUMBER_RE = re.compile(
    r"\b(RFA-[A-Z]{2}-\d{2}-\d{3}|PAR-\d{2}-\d{3}|PA-\d{2}-\d{3}|NOT-[A-Z]{2}-\d{2}-\d{3})\b",
    re.IGNORECASE,
)
NSF_NUMBER_RE = re.compile(r"\bNSF[ -]?(\d{2})[- ](\d{3})\b", re.IGNORECASE)
NSF_PD_RE = re.compile(r"\bPD[ -]?(\d{2})[- ]?([A-Z0-9]+)\b", re.IGNORECASE)


@dataclass(frozen=True)
class OpportunityGroupKey:
    canonical_key: str
    canonical_opportunity_number: str | None
    match_basis: str
    confidence: float


def normalize_opportunity_number(value: str | None) -> str | None:
    if not value:
        return None
    text = value.upper().replace("_", "-")
    nih = NIH_NUMBER_RE.search(text)
    if nih:
        return nih.group(1).upper()
    nsf = NSF_NUMBER_RE.search(text)
    if nsf:
        return f"NSF {nsf.group(1)}-{nsf.group(2)}"
    pd = NSF_PD_RE.search(text)
    if pd:
        return f"PD {pd.group(1)}-{pd.group(2).upper()}"
    return None


def normalize_title(value: str) -> str:
    normalized = re.sub(r"[^a-zA-Z0-9]+", " ", value.lower())
    return " ".join(normalized.split())


def canonical_url_key(url: str) -> str:
    parts = urlsplit(url)
    path = parts.path.rstrip("/") or "/"
    canonical = urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, "", ""))
    return f"url:{canonical}"


def url_looks_like_stable_opportunity(url: str) -> bool:
    lowered = url.lower()
    stable_fragments = (
        "/grants/guide/",
        "/funding/opportunities/",
        "search-results-detail",
    )
    return any(fragment in lowered for fragment in stable_fragments)


def group_key_for_opportunity(
    opportunity: LiveOpportunity,
    allow_title_fallback: bool = False,
) -> OpportunityGroupKey:
    combined = " ".join(
        part
        for part in (
            opportunity.source_record_id,
            opportunity.official_url,
            opportunity.title,
            opportunity.mechanism,
        )
        if part
    )
    number = normalize_opportunity_number(combined)
    if number:
        return OpportunityGroupKey(
            canonical_key=f"number:{number}",
            canonical_opportunity_number=number,
            match_basis="opportunity_number",
            confidence=1.0,
        )
    if opportunity.source_system == "grants_gov" and opportunity.mechanism:
        return OpportunityGroupKey(
            canonical_key=f"source_number:{opportunity.mechanism.strip().upper()}",
            canonical_opportunity_number=opportunity.mechanism.strip().upper(),
            match_basis="source_number",
            confidence=0.95,
        )
    if opportunity.source_system == "grants_gov" and opportunity.source_record_id:
        return OpportunityGroupKey(
            canonical_key=f"source_number:grants_gov:{opportunity.source_record_id}",
            canonical_opportunity_number=None,
            match_basis="source_number",
            confidence=0.95,
        )
    if url_looks_like_stable_opportunity(opportunity.official_url):
        return OpportunityGroupKey(
            canonical_key=canonical_url_key(opportunity.official_url),
            canonical_opportunity_number=None,
            match_basis="canonical_url",
            confidence=0.9,
        )
    if allow_title_fallback and opportunity.agency and opportunity.close_date:
        return OpportunityGroupKey(
            canonical_key=(
                f"title:{opportunity.agency}:{normalize_title(opportunity.title)}:"
                f"{opportunity.close_date}"
            ),
            canonical_opportunity_number=None,
            match_basis="title_close_date",
            confidence=0.7,
        )
    return OpportunityGroupKey(
        canonical_key=canonical_url_key(opportunity.official_url),
        canonical_opportunity_number=None,
        match_basis="canonical_url",
        confidence=0.9,
    )


def build_group_id(canonical_key: str) -> str:
    digest = hashlib.sha256(canonical_key.encode("utf-8")).hexdigest()[:16]
    return f"grp_{digest}"
