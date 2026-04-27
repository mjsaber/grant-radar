import dataclasses
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from typing import Any, Callable
from urllib.request import Request, urlopen

from grant_radar.config import AppPaths
from grant_radar.live_opportunities import LiveFetchSummary, assign_group_for_opportunity
from grant_radar.models import LiveOpportunity, RawRecord
from grant_radar.opportunity_identity import normalize_opportunity_number
from grant_radar.profiles import require_research_profile, stable_json
from grant_radar.raw_store import write_raw_payload
from grant_radar.repositories import LiveOpportunityRepository, RawRecordRepository


NIH_GUIDE_FEED_URL = "https://grants.nih.gov/grants/guide/newsfeed/fundingopps.xml"
NSF_FUNDING_FEED_URL = "https://www.nsf.gov/rss/rss_www_funding_pgm_annc_inf.xml"
NSF_DUE_DATES_FEED_URL = "https://www.nsf.gov/rss/rss_www_funding_upcoming.xml"


class RssClient:
    def __init__(self, user_agent: str = "grant-radar/0.1", timeout_seconds: int = 30):
        self.user_agent = user_agent
        self.timeout_seconds = timeout_seconds

    def fetch(self, url: str) -> bytes:
        request = Request(url, headers={"User-Agent": self.user_agent})
        with urlopen(request, timeout=self.timeout_seconds) as response:
            return response.read()


def utc_now_timestamp() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def relative_raw_path(paths: AppPaths, raw_path) -> str:
    try:
        return raw_path.relative_to(paths.repo_root).as_posix()
    except ValueError:
        return raw_path.as_posix()


def parse_rss_items(body: bytes) -> list[dict[str, str]]:
    root = ET.fromstring(body)
    items = []
    for item in root.findall(".//item"):
        items.append(
            {
                "title": item.findtext("title") or "",
                "link": item.findtext("link") or "",
                "description": item.findtext("description") or "",
                "pubDate": item.findtext("pubDate") or "",
            }
        )
    return items


def rss_pubdate_to_date(value: str) -> str | None:
    if not value:
        return None
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (TypeError, ValueError):
        return None


def stable_rss_source_id(item: dict[str, str]) -> str:
    number = normalize_opportunity_number(
        " ".join((item.get("title", ""), item.get("link", "")))
    )
    if number:
        return number
    digest = hashlib.sha256(
        (item.get("link") or item.get("title") or "").encode("utf-8")
    ).hexdigest()[:16]
    return f"rss-{digest}"


def parse_close_date_from_description(value: str) -> str | None:
    match = re.search(r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})", value)
    if not match:
        return None
    return datetime.strptime(match.group(1), "%B %d, %Y").date().isoformat()


def hash_rss_parsed_payload(payload: dict[str, Any]) -> str:
    return hashlib.sha256(stable_json(payload).encode("utf-8")).hexdigest()


def parse_nih_guide_item(item: dict[str, str], raw_record_id: int) -> LiveOpportunity:
    title = item.get("title", "").strip()
    link = item.get("link", "").strip()
    if not title:
        raise ValueError("NIH Guide RSS item missing title")
    if not link.startswith(("http://", "https://")):
        raise ValueError("NIH Guide RSS item missing official link")
    source_record_id = stable_rss_source_id(item)
    parsed_payload = {"source_record_id": source_record_id, **item}
    return LiveOpportunity(
        raw_record_id=raw_record_id,
        source_system="nih_guide",
        source_record_id=source_record_id,
        official_url=link,
        title=title,
        synopsis=item.get("description") or None,
        agency="NIH",
        mechanism=normalize_opportunity_number(title + " " + link),
        applicant_types_json=(),
        eligibility_text=None,
        posted_date=rss_pubdate_to_date(item.get("pubDate", "")),
        close_date=None,
        status="posted",
        parsed_fields_hash=hash_rss_parsed_payload(parsed_payload),
        parser_version="nih-guide-rss:v1",
        parse_status="parsed",
        parse_notes=None,
    )


def parse_nsf_funding_item(item: dict[str, str], raw_record_id: int) -> LiveOpportunity:
    title = item.get("title", "").strip()
    link = item.get("link", "").strip()
    if not title:
        raise ValueError("NSF Funding RSS item missing title")
    if not link.startswith(("http://", "https://")):
        raise ValueError("NSF Funding RSS item missing official link")
    source_record_id = stable_rss_source_id(item)
    parsed_payload = {"source_record_id": source_record_id, **item}
    return LiveOpportunity(
        raw_record_id=raw_record_id,
        source_system="nsf_funding",
        source_record_id=source_record_id,
        official_url=link,
        title=title,
        synopsis=item.get("description") or None,
        agency="NSF",
        mechanism=normalize_opportunity_number(title + " " + link),
        applicant_types_json=(),
        eligibility_text=None,
        posted_date=rss_pubdate_to_date(item.get("pubDate", "")),
        close_date=None,
        status="posted",
        parsed_fields_hash=hash_rss_parsed_payload(parsed_payload),
        parser_version="nsf-funding-rss:v1",
        parse_status="parsed",
        parse_notes=None,
    )


def parse_nsf_due_date_item(item: dict[str, str], raw_record_id: int) -> LiveOpportunity:
    parsed = parse_nsf_funding_item(item, raw_record_id)
    return dataclasses.replace(
        parsed,
        source_system="nsf_due_dates",
        status="upcoming_due_date",
        close_date=parse_close_date_from_description(item.get("description", "")),
        parsed_fields_hash=hash_rss_parsed_payload(
            {"source_system": "nsf_due_dates", "source_record_id": parsed.source_record_id, **item}
        ),
        parser_version="nsf-due-dates-rss:v1",
    )


def item_matches_profile(item: dict[str, str], profile) -> bool:
    haystack = " ".join(item.values()).lower()
    terms = [str(term).lower() for term in profile.topic_terms]
    for family in profile.query_families:
        terms.extend(str(term).lower() for term in family.get("terms", ()))
    terms.extend(("sbir", "sttr", "nanomedicine", "drug delivery", "biomaterial"))
    return any(term and term in haystack for term in terms)


def run_rss_live_source(
    paths: AppPaths,
    *,
    source_name: str,
    feed_url: str,
    parser: Callable[[dict[str, str], int], LiveOpportunity],
    client: Any | None = None,
    fetched_at: str | None = None,
    dry_run: bool = False,
) -> LiveFetchSummary:
    profile = require_research_profile(paths)
    if dry_run:
        return LiveFetchSummary(profile_id=profile.profile_id, sources_planned=(source_name,))

    fetched_at = fetched_at or utc_now_timestamp()
    active_client = client or RssClient()
    body = active_client.fetch(feed_url)
    raw_repository = RawRecordRepository(paths)
    try:
        items = parse_rss_items(body)
    except ET.ParseError as error:
        raw_payload = write_raw_payload(
            paths,
            source_name,
            fetched_at,
            body,
            "application/rss+xml",
        )
        source_record_id = (
            "feed:" + hashlib.sha256(feed_url.encode("utf-8")).hexdigest()[:16]
        )
        raw_record_id = raw_repository.upsert(
            RawRecord(
                source_system=source_name,
                source_record_id=source_record_id,
                official_url=feed_url,
                fetched_at=fetched_at,
                retrieval_query=stable_json({"feed_url": feed_url}),
                raw_payload_path=relative_raw_path(paths, raw_payload.path),
                parsed_fields_hash=None,
                parser_version=f"{source_name}:v1",
                source_status="parse_error",
                content_sha256=raw_payload.content_sha256,
            )
        )
        return LiveFetchSummary(
            profile_id=profile.profile_id,
            sources_planned=(source_name,),
            sources_fetched=1,
            raw_records_written=1 if raw_record_id else 0,
            parse_errors=1,
            errors=(f"{source_name}: invalid RSS XML: {error}",),
        )
    matched_items = [item for item in items if item_matches_profile(item, profile)]

    opportunity_repository = LiveOpportunityRepository(paths)
    raw_record_ids_written: set[int] = set()
    opportunities_parsed = 0
    opportunities_partial = 0
    groups_assigned = 0
    errors: list[str] = []

    for item in matched_items:
        source_record_id = stable_rss_source_id(item)
        item_bytes = stable_json(item).encode("utf-8")
        raw_payload = write_raw_payload(
            paths,
            source_name,
            fetched_at,
            item_bytes,
            "application/json",
        )
        try:
            parsed = parser(item, raw_record_id=0)
            raw_record = RawRecord(
                source_system=source_name,
                source_record_id=parsed.source_record_id,
                official_url=parsed.official_url,
                fetched_at=fetched_at,
                retrieval_query=stable_json(
                    {"feed_url": feed_url, "filter": "profile_terms"}
                ),
                raw_payload_path=relative_raw_path(paths, raw_payload.path),
                parsed_fields_hash=parsed.parsed_fields_hash,
                parser_version=parsed.parser_version,
                source_status=parsed.parse_status,
                content_sha256=raw_payload.content_sha256,
            )
            raw_record_id = raw_repository.upsert(raw_record)
            raw_record_ids_written.add(raw_record_id)
            opportunity = dataclasses.replace(parsed, raw_record_id=raw_record_id)
            opportunity_id = opportunity_repository.upsert(opportunity)
            assign_group_for_opportunity(paths, opportunity_id, opportunity)
            groups_assigned += 1
            if opportunity.parse_status == "parsed":
                opportunities_parsed += 1
            else:
                opportunities_partial += 1
        except ValueError as error:
            official_url = item.get("link") or feed_url
            if not official_url.startswith(("http://", "https://")):
                official_url = feed_url
            raw_record = RawRecord(
                source_system=source_name,
                source_record_id=source_record_id,
                official_url=official_url,
                fetched_at=fetched_at,
                retrieval_query=stable_json(
                    {"feed_url": feed_url, "filter": "profile_terms"}
                ),
                raw_payload_path=relative_raw_path(paths, raw_payload.path),
                parsed_fields_hash=None,
                parser_version=f"{source_name}:v1",
                source_status="parse_error",
                content_sha256=raw_payload.content_sha256,
            )
            raw_record_id = raw_repository.upsert(raw_record)
            raw_record_ids_written.add(raw_record_id)
            errors.append(f"{source_name}: {error}")

    return LiveFetchSummary(
        profile_id=profile.profile_id,
        sources_planned=(source_name,),
        sources_fetched=1,
        items_seen=len(matched_items),
        raw_records_written=len(raw_record_ids_written),
        opportunities_parsed=opportunities_parsed,
        opportunities_partial=opportunities_partial,
        parse_errors=len(errors),
        groups_assigned=groups_assigned,
        errors=tuple(errors),
    )
