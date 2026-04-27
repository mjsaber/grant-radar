import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.profiles import profile_from_dict
from grant_radar.repositories import ResearchProfileRepository
from grant_radar.db import connect
from grant_radar.rss_live_sources import (
    parse_nih_guide_item,
    parse_nsf_due_date_item,
    parse_nsf_funding_item,
    parse_rss_items,
    run_rss_live_source,
)
from tests.test_grants_gov import VALID_PROFILE


NIH_RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel>
<item>
<title>PAR-26-123 Nanomedicine Delivery Program</title>
<link>https://grants.nih.gov/grants/guide/pa-files/PAR-26-123.html</link>
<description>Supports nanomedicine and drug delivery.</description>
<pubDate>Fri, 24 Apr 2026 17:38:04 GMT</pubDate>
</item>
</channel></rss>"""

NSF_FUNDING_RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel>
<item>
<title>Safety, Security, and Privacy of Open-Source Ecosystems (Safe-OSE)</title>
<link>https://www.nsf.gov/funding/opportunities/safe-ose-safety-security-privacy-open-source-ecosystems/nsf24-608</link>
<description>Supports translational open-source ecosystem security.</description>
<pubDate>Fri, 24 Apr 2026 18:24:33 GMT</pubDate>
</item>
</channel></rss>"""

NSF_DUE_RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel>
<item>
<title>NSF 24-608 Safe-OSE due date</title>
<link>https://www.nsf.gov/funding/opportunities/safe-ose-safety-security-privacy-open-source-ecosystems/nsf24-608</link>
<description>Full Proposal Deadline Date: June 30, 2026</description>
<pubDate>Fri, 24 Apr 2026 18:24:33 GMT</pubDate>
</item>
</channel></rss>"""


class FakeRssClient:
    def __init__(self, body):
        self.body = body
        self.requests = []

    def fetch(self, url):
        self.requests.append(url)
        return self.body


class RssLiveSourceTests(unittest.TestCase):
    def test_parse_rss_items_extracts_item_fields(self):
        items = parse_rss_items(NIH_RSS)

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "PAR-26-123 Nanomedicine Delivery Program")
        self.assertEqual(
            items[0]["link"],
            "https://grants.nih.gov/grants/guide/pa-files/PAR-26-123.html",
        )

    def test_nih_parser_extracts_notice_id(self):
        item = parse_rss_items(NIH_RSS)[0]

        parsed = parse_nih_guide_item(item, raw_record_id=42)

        self.assertEqual(parsed.source_system, "nih_guide")
        self.assertEqual(parsed.source_record_id, "PAR-26-123")
        self.assertEqual(parsed.agency, "NIH")
        self.assertEqual(parsed.status, "posted")
        self.assertEqual(parsed.posted_date, "2026-04-24")
        self.assertEqual(parsed.parse_status, "parsed")

    def test_nsf_funding_parser_extracts_program_number(self):
        item = parse_rss_items(NSF_FUNDING_RSS)[0]

        parsed = parse_nsf_funding_item(item, raw_record_id=42)

        self.assertEqual(parsed.source_system, "nsf_funding")
        self.assertEqual(parsed.source_record_id, "NSF 24-608")
        self.assertEqual(parsed.agency, "NSF")
        self.assertEqual(parsed.status, "posted")

    def test_nsf_due_date_parser_extracts_close_date(self):
        item = parse_rss_items(NSF_DUE_RSS)[0]

        parsed = parse_nsf_due_date_item(item, raw_record_id=42)

        self.assertEqual(parsed.source_system, "nsf_due_dates")
        self.assertEqual(parsed.source_record_id, "NSF 24-608")
        self.assertEqual(parsed.status, "upcoming_due_date")
        self.assertEqual(parsed.close_date, "2026-06-30")

    def test_rss_runner_filters_by_profile_terms_and_writes_records(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            summary = run_rss_live_source(
                paths,
                source_name="nih_guide",
                feed_url="https://grants.nih.gov/grants/guide/newsfeed/fundingopps.xml",
                parser=parse_nih_guide_item,
                client=FakeRssClient(NIH_RSS),
                fetched_at="2026-04-27T12:00:00Z",
                dry_run=False,
            )

            self.assertEqual(summary.sources_fetched, 1)
            self.assertEqual(summary.items_seen, 1)
            self.assertEqual(summary.raw_records_written, 1)
            self.assertEqual(summary.opportunities_parsed, 1)
            self.assertEqual(summary.groups_assigned, 1)

    def test_rss_runner_dry_run_makes_no_client_request(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
            client = FakeRssClient(NIH_RSS)

            summary = run_rss_live_source(
                paths,
                source_name="nih_guide",
                feed_url="https://grants.nih.gov/grants/guide/newsfeed/fundingopps.xml",
                parser=parse_nih_guide_item,
                client=client,
                fetched_at="2026-04-27T12:00:00Z",
                dry_run=True,
            )

            self.assertEqual(client.requests, [])
            self.assertEqual(summary.sources_fetched, 0)
            self.assertEqual(summary.items_seen, 0)

    def test_rss_runner_stores_diagnostic_raw_record_for_invalid_feed(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            summary = run_rss_live_source(
                paths,
                source_name="nih_guide",
                feed_url="https://grants.nih.gov/grants/guide/newsfeed/fundingopps.xml",
                parser=parse_nih_guide_item,
                client=FakeRssClient(b"<rss><channel>"),
                fetched_at="2026-04-27T12:00:00Z",
                dry_run=False,
            )

            with connect(paths) as connection:
                row = connection.execute(
                    """
                    select source_record_id, source_status, official_url
                    from raw_records
                    where source_system = ?
                    """,
                    ("nih_guide",),
                ).fetchone()

        self.assertEqual(summary.sources_fetched, 1)
        self.assertEqual(summary.items_seen, 0)
        self.assertEqual(summary.raw_records_written, 1)
        self.assertEqual(summary.parse_errors, 1)
        self.assertTrue(row[0].startswith("feed:"))
        self.assertEqual(row[1], "parse_error")
        self.assertEqual(
            row[2], "https://grants.nih.gov/grants/guide/newsfeed/fundingopps.xml"
        )
