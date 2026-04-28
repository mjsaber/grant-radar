# NSF Awards Historical Connector Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an NSF Awards historical connector that reads an imported `ResearchProfile`, fetches NSF funded awards, stores auditable raw payloads, and writes normalized `historical_awards` rows.

**Architecture:** Mirror the existing NIH historical connector while keeping NSF-specific behavior isolated in `src/grant_radar/nsf_awards.py`. Reuse existing `RawRecord`, `HistoricalAward`, `RawRecordRepository`, `HistoricalAwardRepository`, profile guard, raw payload store, and test/prod runtime isolation. Add a CLI command under `historical-awards fetch-nsf` with dry-run and production guard behavior matching the existing NIH flow.

**Tech Stack:** Python 3.11+, standard-library `urllib.request`, `urllib.parse`, `json`, `hashlib`, `dataclasses`, `datetime`, `sqlite3`, and `unittest`; no external runtime dependencies.

---

## File Structure

- Create `src/grant_radar/nsf_awards.py` for NSF request planning, HTTP client, parser, runner, summary objects, and helper functions.
- Modify `src/grant_radar/cli.py` to add `historical-awards fetch-nsf` and options.
- Create `tests/test_nsf_awards.py` for query builder, parser, runner, error handling, and repository integration behavior.
- Modify `tests/test_cli.py` for NSF dry-run, missing profile, invalid date, and prod guard behavior.
- Do not modify `deer-wiki/`.
- Do not add a new table; use existing `historical_awards` and `raw_records`.

## Data Contract

`source_system` values:

- NSF historical awards use `nsf_awards`.
- Existing NIH historical awards continue using `nih_reporter`.

Default connector constants:

```python
NSF_AWARDS_ENDPOINT = "https://api.nsf.gov/services/v1/awards.json"
SOURCE_SYSTEM = "nsf_awards"
PARSER_VERSION = "nsf_awards:v1"
DEFAULT_DATE_START = "2021-01-01"
DEFAULT_PAGE_SIZE = 25
```

Official award URL pattern:

```python
https://www.nsf.gov/awardsearch/showAward?AWD_ID=<award_id>
```

Default requested fields:

```python
DEFAULT_PRINT_FIELDS = (
    "id",
    "title",
    "abstractText",
    "agency",
    "awardeeName",
    "awardee",
    "piFirstName",
    "piLastName",
    "pi",
    "poName",
    "poEmail",
    "primaryProgram",
    "program",
    "dirAbbr",
    "divAbbr",
    "orgLongName",
    "orgLongName2",
    "startDate",
    "expDate",
    "date",
    "fundsObligatedAmt",
    "estimatedTotalAmt",
    "transType",
)
```

---

### Task 1: NSF Query Builder and Date Helpers

**Files:**
- Create: `src/grant_radar/nsf_awards.py`
- Test: `tests/test_nsf_awards.py`

- [ ] **Step 1: Write failing query builder tests**

Create `tests/test_nsf_awards.py` with this initial content:

```python
import json
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import connect, initialize_database
from grant_radar.nsf_awards import (
    DEFAULT_DATE_START,
    DEFAULT_PRINT_FIELDS,
    NsfAwardsQueryBuilder,
    date_to_nsf,
    official_url_for_award_id,
    parse_iso_date,
)
from grant_radar.profiles import profile_from_dict


VALID_PROFILE = {
    "profile_id": "deer-profile-test",
    "generated_at": "2026-04-27T12:00:00Z",
    "wiki_commit": "abc123",
    "generator_version": "profile-builder:test",
    "topic_terms": ["nanomedicine", "drug delivery"],
    "query_families": [
        {
            "name": "nanomedicine_translation",
            "terms": ["nanomedicine", "drug delivery"],
            "exclude_terms": ["quantum computing"],
            "source_refs": ["deer-wiki/topics/nanocapsule-platform.md"],
        }
    ],
    "source_refs": ["deer-wiki/index.md"],
    "embedding_refs": [],
    "academic_track": {"agencies": ["NIH", "NSF"], "pi_eligible": True},
    "startup_track": {"mechanisms": ["SBIR", "STTR"]},
    "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
    "negative_filters": [],
}


class NsfAwardsQueryBuilderTests(unittest.TestCase):
    def test_date_helpers_convert_iso_to_nsf_format(self):
        self.assertEqual(parse_iso_date("2026-04-27").isoformat(), "2026-04-27")
        self.assertEqual(date_to_nsf("2026-04-27"), "04/27/2026")
        self.assertEqual(DEFAULT_DATE_START, "2021-01-01")

    def test_date_helpers_reject_invalid_date(self):
        with self.assertRaises(ValueError) as error:
            parse_iso_date("04/27/2026")
        self.assertIn("date must use YYYY-MM-DD", str(error.exception))

    def test_official_url_for_award_id(self):
        self.assertEqual(
            official_url_for_award_id("2544091"),
            "https://www.nsf.gov/awardsearch/showAward?AWD_ID=2544091",
        )

    def test_query_builder_uses_profile_query_families(self):
        profile = profile_from_dict(VALID_PROFILE)
        builder = NsfAwardsQueryBuilder(
            date_start="2021-01-01",
            date_end="2026-04-27",
            page_size=25,
        )

        planned = builder.build(profile)

        self.assertEqual(len(planned), 1)
        self.assertEqual(planned[0].query_family_name, "nanomedicine_translation")
        self.assertEqual(planned[0].params["keyword"], "nanomedicine OR drug delivery")
        self.assertEqual(planned[0].params["dateStart"], "01/01/2021")
        self.assertEqual(planned[0].params["dateEnd"], "04/27/2026")
        self.assertEqual(planned[0].params["offset"], 0)
        self.assertEqual(planned[0].params["printFields"], ",".join(DEFAULT_PRINT_FIELDS))
        self.assertEqual(planned[0].exclude_terms, ("quantum computing",))

    def test_query_builder_falls_back_to_topic_terms(self):
        payload = dict(VALID_PROFILE)
        payload["query_families"] = [{"name": "empty", "terms": []}]
        profile = profile_from_dict(payload)
        builder = NsfAwardsQueryBuilder(
            date_start="2021-01-01",
            date_end="2026-04-27",
            page_size=10,
        )

        planned = builder.build(profile)

        self.assertEqual(len(planned), 1)
        self.assertEqual(planned[0].query_family_name, "topic_terms")
        self.assertEqual(planned[0].params["keyword"], "nanomedicine OR drug delivery")
        self.assertEqual(planned[0].params["offset"], 0)

    def test_query_builder_page_for_sets_offset(self):
        profile = profile_from_dict(VALID_PROFILE)
        builder = NsfAwardsQueryBuilder(
            date_start="2021-01-01",
            date_end="2026-04-27",
            page_size=25,
        )
        planned = builder.build(profile)[0]

        page = builder.page_for(planned, offset=50)

        self.assertEqual(page.params["offset"], 50)
        self.assertEqual(planned.params["offset"], 0)
```

- [ ] **Step 2: Run query builder tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_nsf_awards.NsfAwardsQueryBuilderTests -v
```

Expected: fail because `grant_radar.nsf_awards` does not exist.

- [ ] **Step 3: Implement query builder and helpers**

Create `src/grant_radar/nsf_awards.py` with this initial implementation:

```python
import dataclasses
import json
import urllib.parse
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from grant_radar.config import AppPaths
from grant_radar.profiles import stable_json


NSF_AWARDS_ENDPOINT = "https://api.nsf.gov/services/v1/awards.json"
SOURCE_SYSTEM = "nsf_awards"
PARSER_VERSION = "nsf_awards:v1"
DEFAULT_DATE_START = "2021-01-01"
DEFAULT_PAGE_SIZE = 25
DEFAULT_PRINT_FIELDS = (
    "id",
    "title",
    "abstractText",
    "agency",
    "awardeeName",
    "awardee",
    "piFirstName",
    "piLastName",
    "pi",
    "poName",
    "poEmail",
    "primaryProgram",
    "program",
    "dirAbbr",
    "divAbbr",
    "orgLongName",
    "orgLongName2",
    "startDate",
    "expDate",
    "date",
    "fundsObligatedAmt",
    "estimatedTotalAmt",
    "transType",
)


@dataclass(frozen=True)
class NsfAwardsPlannedQuery:
    query_family_name: str
    query_family: dict[str, Any]
    params: dict[str, Any]
    exclude_terms: tuple[str, ...]


def utc_now_timestamp() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"date must use YYYY-MM-DD: {value}") from error


def date_to_nsf(value: str) -> str:
    parsed = parse_iso_date(value)
    return parsed.strftime("%m/%d/%Y")


def today_iso() -> str:
    return datetime.now(UTC).date().isoformat()


def official_url_for_award_id(award_id: str) -> str:
    encoded = urllib.parse.quote(str(award_id).strip(), safe="")
    return f"https://www.nsf.gov/awardsearch/showAward?AWD_ID={encoded}"


def list_of_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def deduplicate(values: list[str]) -> list[str]:
    seen = set()
    result = []
    for value in values:
        if value not in seen:
            result.append(value)
            seen.add(value)
    return result


def query_family_name(query_family: dict[str, Any], index: int) -> str:
    for key in ("name", "id"):
        value = query_family.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return f"query_family_{index + 1}"


def query_family_terms(query_family: dict[str, Any]) -> list[str]:
    terms: list[str] = []
    for key in ("terms", "keywords", "search_terms", "include_terms"):
        terms.extend(list_of_strings(query_family.get(key)))
    return deduplicate(terms)


def query_family_exclude_terms(query_family: dict[str, Any]) -> tuple[str, ...]:
    return tuple(deduplicate(list_of_strings(query_family.get("exclude_terms"))))


class NsfAwardsQueryBuilder:
    def __init__(
        self,
        date_start: str = DEFAULT_DATE_START,
        date_end: str | None = None,
        page_size: int = DEFAULT_PAGE_SIZE,
    ):
        if page_size < 1:
            raise ValueError("page_size must be positive")
        self.date_start = date_start
        self.date_end = date_end or today_iso()
        self.page_size = page_size
        parse_iso_date(self.date_start)
        parse_iso_date(self.date_end)

    def build(self, profile, offset: int = 0) -> list[NsfAwardsPlannedQuery]:
        planned = []
        for index, query_family in enumerate(profile.query_families):
            terms = query_family_terms(query_family)
            if not terms:
                continue
            planned.append(self._planned_query(query_family_name(query_family, index), query_family, terms, offset))
        if planned:
            return planned
        topic_terms = list(profile.topic_terms)
        if topic_terms:
            return [self._planned_query("topic_terms", {"name": "topic_terms"}, topic_terms, offset)]
        return []

    def _planned_query(
        self,
        name: str,
        query_family: dict[str, Any],
        terms: list[str],
        offset: int,
    ) -> NsfAwardsPlannedQuery:
        return NsfAwardsPlannedQuery(
            query_family_name=name,
            query_family=query_family,
            exclude_terms=query_family_exclude_terms(query_family),
            params={
                "keyword": " OR ".join(terms),
                "dateStart": date_to_nsf(self.date_start),
                "dateEnd": date_to_nsf(self.date_end),
                "offset": offset,
                "printFields": ",".join(DEFAULT_PRINT_FIELDS),
            },
        )

    def page_for(self, planned_query: NsfAwardsPlannedQuery, offset: int) -> NsfAwardsPlannedQuery:
        params = json.loads(stable_json(planned_query.params))
        params["offset"] = offset
        return dataclasses.replace(planned_query, params=params)
```

- [ ] **Step 4: Run query builder tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_nsf_awards.NsfAwardsQueryBuilderTests -v
```

Expected: pass.

- [ ] **Step 5: Commit**

Run:

```bash
git add src/grant_radar/nsf_awards.py tests/test_nsf_awards.py
git commit -m "feat: add nsf awards query builder"
```

---

### Task 2: NSF Award Parser

**Files:**
- Modify: `src/grant_radar/nsf_awards.py`
- Test: `tests/test_nsf_awards.py`

- [ ] **Step 1: Write failing parser tests**

Append to `tests/test_nsf_awards.py`:

```python
from grant_radar.nsf_awards import NsfAwardsParser, should_exclude_award


def sample_award(**overrides):
    award = {
        "id": "2544091",
        "title": "CAREER: Decoding Polymer-Drug Interactions with AI for Rational Carrier Design",
        "abstractText": "Many promising medicines fail because they do not dissolve well in water.",
        "agency": "NSF",
        "awardeeName": "Arizona State University",
        "piFirstName": "Richard",
        "piLastName": "d'Arcy",
        "pi": ["Richard d'Arcy richard.darcy@asu.edu"],
        "poName": "Daniel Savin",
        "poEmail": "dsavin@nsf.gov",
        "primaryProgram": ["01002930DB NSF RESEARCH & RELATED ACTIVIT"],
        "program": "Materials AI, CAREER-Faculty Erly Career Dev, BIO-RELATED MATERIALS RESEARCH",
        "dirAbbr": "MPS",
        "divAbbr": "DMR",
        "orgLongName": "Directorate for Mathematical and Physical Sciences",
        "orgLongName2": "Division Of Materials Research",
        "startDate": "05/01/2026",
        "expDate": "04/30/2031",
        "date": "01/20/2026",
        "fundsObligatedAmt": "373802",
        "estimatedTotalAmt": "681682",
        "transType": "Continuing Grant",
    }
    award.update(overrides)
    return award


class NsfAwardsParserTests(unittest.TestCase):
    def test_parser_maps_nsf_award_to_historical_award(self):
        parser = NsfAwardsParser()

        parsed = parser.parse(sample_award(), raw_record_id=42)

        self.assertEqual(parsed.award.raw_record_id, 42)
        self.assertEqual(parsed.award.source_system, "nsf_awards")
        self.assertEqual(parsed.award.source_record_id, "2544091")
        self.assertEqual(parsed.award.agency, "NSF")
        self.assertEqual(parsed.award.institute_or_division, "MPS / DMR")
        self.assertIn("Materials AI", parsed.award.program)
        self.assertEqual(parsed.award.mechanism_or_award_type, "Continuing Grant")
        self.assertEqual(parsed.award.program_officers_json, ("Daniel Savin <dsavin@nsf.gov>",))
        self.assertEqual(parsed.award.pi_names_json, ("Richard d'Arcy richard.darcy@asu.edu",))
        self.assertEqual(parsed.award.awardee, "Arizona State University")
        self.assertEqual(parsed.award.start_date, "2026-05-01")
        self.assertEqual(parsed.award.end_date, "2031-04-30")
        self.assertEqual(parsed.award.fiscal_year, 2026)
        self.assertEqual(parsed.award.amount, 373802.0)
        self.assertEqual(parsed.award.parse_status, "parsed")
        self.assertEqual(len(parsed.award.parsed_fields_hash), 64)

    def test_parser_marks_missing_optional_fields_partial(self):
        parser = NsfAwardsParser()

        parsed = parser.parse(
            sample_award(poName="", poEmail="", fundsObligatedAmt=""),
            raw_record_id=42,
        )

        self.assertEqual(parsed.award.parse_status, "partial")
        self.assertIn("program officer", parsed.award.parse_notes)
        self.assertIsNone(parsed.award.amount)

    def test_parser_rejects_award_without_id(self):
        parser = NsfAwardsParser()

        with self.assertRaises(ValueError) as error:
            parser.parse(sample_award(id=""), raw_record_id=42)

        self.assertIn("NSF award id is required", str(error.exception))

    def test_parser_rejects_award_without_title(self):
        parser = NsfAwardsParser()

        with self.assertRaises(ValueError) as error:
            parser.parse(sample_award(title=""), raw_record_id=42)

        self.assertIn("title is required", str(error.exception))

    def test_should_exclude_award_matches_title_and_abstract(self):
        self.assertTrue(
            should_exclude_award(sample_award(title="Quantum computing compiler"), ("quantum computing",))
        )
        self.assertFalse(should_exclude_award(sample_award(), ("quantum computing",)))
```

- [ ] **Step 2: Run parser tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_nsf_awards.NsfAwardsParserTests -v
```

Expected: fail because `NsfAwardsParser` and `should_exclude_award` do not exist.

- [ ] **Step 3: Implement parser**

Append to `src/grant_radar/nsf_awards.py`:

```python
import hashlib

from grant_radar.models import HistoricalAward


@dataclass(frozen=True)
class ParsedNsfAward:
    award: HistoricalAward


def string_value(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def nsf_date_to_iso(value: Any) -> str | None:
    text = string_value(value)
    if not text:
        return None
    try:
        return datetime.strptime(text, "%m/%d/%Y").date().isoformat()
    except ValueError:
        return None


def numeric_amount(value: Any) -> float | None:
    text = string_value(value)
    if not text:
        return None
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return None


def fiscal_year_from_date(value: Any) -> int | None:
    iso = nsf_date_to_iso(value)
    if not iso:
        return None
    return int(iso[:4])


def tuple_from_nsf_people(value: Any) -> tuple[str, ...]:
    if isinstance(value, list):
        return tuple(str(item).strip() for item in value if str(item).strip())
    text = string_value(value)
    return (text,) if text else ()


def program_officer_tuple(award: dict[str, Any]) -> tuple[str, ...]:
    name = string_value(award.get("poName"))
    email = string_value(award.get("poEmail"))
    if name and email:
        return (f"{name} <{email}>",)
    if name:
        return (name,)
    if email:
        return (email,)
    return ()


def pi_tuple(award: dict[str, Any]) -> tuple[str, ...]:
    pi = tuple_from_nsf_people(award.get("pi"))
    if pi:
        return pi
    first = string_value(award.get("piFirstName"))
    last = string_value(award.get("piLastName"))
    name = " ".join(part for part in (first, last) if part)
    return (name,) if name else ()


def institute_or_division(award: dict[str, Any]) -> str | None:
    dir_abbr = string_value(award.get("dirAbbr"))
    div_abbr = string_value(award.get("divAbbr"))
    if dir_abbr and div_abbr:
        return f"{dir_abbr} / {div_abbr}"
    return dir_abbr or div_abbr or string_value(award.get("orgLongName2")) or string_value(award.get("orgLongName"))


def program_value(award: dict[str, Any]) -> str | None:
    program = string_value(award.get("program"))
    if program:
        return program
    primary = award.get("primaryProgram")
    if isinstance(primary, list):
        joined = "; ".join(str(item).strip() for item in primary if str(item).strip())
        return joined or None
    return string_value(primary)


def should_exclude_award(award: dict[str, Any], exclude_terms: tuple[str, ...]) -> bool:
    haystack = " ".join(
        text for text in (string_value(award.get("title")), string_value(award.get("abstractText"))) if text
    ).lower()
    return any(term.lower() in haystack for term in exclude_terms if term.strip())


class NsfAwardsParser:
    def parse(self, award: dict[str, Any], raw_record_id: int) -> ParsedNsfAward:
        source_id = string_value(award.get("id"))
        if source_id is None:
            raise ValueError("NSF award id is required")
        title = string_value(award.get("title"))
        if title is None:
            raise ValueError("title is required")

        missing_optional = []
        officers = program_officer_tuple(award)
        if not officers:
            missing_optional.append("program officer")
        pis = pi_tuple(award)
        if not pis:
            missing_optional.append("principal investigator")
        amount = numeric_amount(award.get("fundsObligatedAmt"))
        if amount is None:
            amount = numeric_amount(award.get("estimatedTotalAmt"))
        if amount is None:
            missing_optional.append("amount")

        parsed_fields = {
            "source_system": SOURCE_SYSTEM,
            "source_record_id": source_id,
            "official_url": official_url_for_award_id(source_id),
            "title": title,
            "abstract": string_value(award.get("abstractText")),
            "agency": "NSF",
            "institute_or_division": institute_or_division(award),
            "program": program_value(award),
            "mechanism_or_award_type": string_value(award.get("transType")),
            "opportunity_number": None,
            "study_section": None,
            "program_officers_json": officers,
            "pi_names_json": pis,
            "awardee": string_value(award.get("awardeeName")) or string_value(award.get("awardee")),
            "start_date": nsf_date_to_iso(award.get("startDate")),
            "end_date": nsf_date_to_iso(award.get("expDate")),
            "fiscal_year": fiscal_year_from_date(award.get("date")),
            "amount": amount,
            "parser_version": PARSER_VERSION,
        }
        parsed_fields_hash = hashlib.sha256(stable_json(parsed_fields).encode("utf-8")).hexdigest()
        parse_status = "partial" if missing_optional else "parsed"
        parse_notes = "missing optional fields: " + ", ".join(missing_optional) if missing_optional else None
        return ParsedNsfAward(
            award=HistoricalAward(
                raw_record_id=raw_record_id,
                source_system=SOURCE_SYSTEM,
                source_record_id=source_id,
                official_url=parsed_fields["official_url"],
                title=title,
                abstract=parsed_fields["abstract"],
                agency="NSF",
                institute_or_division=parsed_fields["institute_or_division"],
                program=parsed_fields["program"],
                mechanism_or_award_type=parsed_fields["mechanism_or_award_type"],
                opportunity_number=None,
                study_section=None,
                program_officers_json=officers,
                pi_names_json=pis,
                awardee=parsed_fields["awardee"],
                start_date=parsed_fields["start_date"],
                end_date=parsed_fields["end_date"],
                fiscal_year=parsed_fields["fiscal_year"],
                amount=amount,
                parsed_fields_hash=parsed_fields_hash,
                parser_version=PARSER_VERSION,
                parse_status=parse_status,
                parse_notes=parse_notes,
            )
        )
```

- [ ] **Step 4: Run parser tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_nsf_awards.NsfAwardsParserTests -v
```

Expected: pass.

- [ ] **Step 5: Run query builder regression tests**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_nsf_awards.NsfAwardsQueryBuilderTests -v
```

Expected: pass.

- [ ] **Step 6: Commit**

Run:

```bash
git add src/grant_radar/nsf_awards.py tests/test_nsf_awards.py
git commit -m "feat: add nsf award parser"
```

---

### Task 3: NSF Client, Response Extraction, and Runner

**Files:**
- Modify: `src/grant_radar/nsf_awards.py`
- Test: `tests/test_nsf_awards.py`

- [ ] **Step 1: Write failing runner tests**

Append to `tests/test_nsf_awards.py`:

```python
from grant_radar.nsf_awards import (
    NsfAwardsError,
    NsfAwardsInvalidJsonError,
    NsfAwardsPage,
    extract_awards,
    run_nsf_awards_fetch,
)
from grant_radar.repositories import HistoricalAwardRepository, RawRecordRepository, ResearchProfileRepository
from grant_radar.models import RawRecord


def sample_response():
    return {"response": {"award": [sample_award()]}}


class FakeNsfAwardsClient:
    def __init__(self, pages):
        self.pages = list(pages)
        self.requests = []

    def search(self, params):
        self.requests.append(params)
        page = self.pages.pop(0)
        if isinstance(page, Exception):
            raise page
        return page


class NsfAwardsRunnerTests(unittest.TestCase):
    def test_extract_awards_reads_response_award_list(self):
        awards = extract_awards(sample_response())
        self.assertEqual(len(awards), 1)
        self.assertEqual(awards[0]["id"], "2544091")

    def test_runner_requires_profile_before_network(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            client = FakeNsfAwardsClient([])

            with self.assertRaises(Exception) as error:
                run_nsf_awards_fetch(
                    paths,
                    client=client,
                    fetched_at="2026-04-27T12:00:00Z",
                    max_pages=1,
                )

            self.assertIn("No research profile found", str(error.exception))
            self.assertEqual(client.requests, [])

    def test_runner_stores_raw_payload_and_award(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            summary = run_nsf_awards_fetch(
                paths,
                client=FakeNsfAwardsClient([NsfAwardsPage(sample_response(), b'{"response":{"award":[]}}')]),
                fetched_at="2026-04-27T12:00:00Z",
                date_start="2021-01-01",
                date_end="2026-04-27",
                max_pages=1,
                page_size=25,
            )

            awards = HistoricalAwardRepository(paths).list_current()
            self.assertEqual(summary.awards_parsed, 1)
            self.assertEqual(summary.raw_records_written, 1)
            self.assertEqual(awards[0].source_system, "nsf_awards")
            self.assertEqual(awards[0].source_record_id, "2544091")
            self.assertTrue(next(paths.raw_dir.rglob("*.json")).exists())

    def test_runner_dry_run_makes_no_network_or_database_writes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
            client = FakeNsfAwardsClient([NsfAwardsPage(sample_response(), b"{}")])

            summary = run_nsf_awards_fetch(
                paths,
                client=client,
                dry_run=True,
                max_pages=1,
            )

            with connect(paths) as connection:
                raw_count = connection.execute("select count(*) from raw_records").fetchone()[0]
            self.assertEqual(client.requests, [])
            self.assertGreater(summary.queries_planned, 0)
            self.assertEqual(raw_count, 0)

    def test_runner_applies_exclude_terms_before_writes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
            excluded = sample_award(title="Quantum computing compiler")

            summary = run_nsf_awards_fetch(
                paths,
                client=FakeNsfAwardsClient([NsfAwardsPage({"response": {"award": [excluded]}}, b"{}")]),
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
            )

            with connect(paths) as connection:
                raw_count = connection.execute("select count(*) from raw_records").fetchone()[0]
            self.assertEqual(summary.awards_skipped, 1)
            self.assertEqual(raw_count, 0)

    def test_runner_stores_parse_error_raw_record_without_award(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
            bad_award = sample_award(id="")

            summary = run_nsf_awards_fetch(
                paths,
                client=FakeNsfAwardsClient([NsfAwardsPage({"response": {"award": [bad_award]}}, b"{}")]),
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
            )

            with connect(paths) as connection:
                raw_status = connection.execute("select source_status from raw_records").fetchone()[0]
                award_count = connection.execute("select count(*) from historical_awards").fetchone()[0]
            self.assertEqual(summary.awards_parse_errors, 1)
            self.assertEqual(raw_status, "parse_error")
            self.assertEqual(award_count, 0)

    def test_runner_stores_invalid_json_page_as_diagnostic_raw_record(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            summary = run_nsf_awards_fetch(
                paths,
                client=FakeNsfAwardsClient([NsfAwardsInvalidJsonError("invalid", b"not json")]),
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
            )

            with connect(paths) as connection:
                row = connection.execute(
                    "select source_record_id, source_status from raw_records"
                ).fetchone()
            self.assertEqual(summary.awards_parse_errors, 1)
            self.assertTrue(row[0].startswith("page:"))
            self.assertEqual(row[1], "parse_error")
```

- [ ] **Step 2: Run runner tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_nsf_awards.NsfAwardsRunnerTests -v
```

Expected: fail because runner/client objects do not exist.

- [ ] **Step 3: Implement client, response extraction, and runner**

Append to `src/grant_radar/nsf_awards.py`:

```python
import time
import urllib.error
import urllib.request

from grant_radar.models import RawRecord
from grant_radar.profiles import require_research_profile
from grant_radar.raw_store import write_raw_payload
from grant_radar.repositories import HistoricalAwardRepository, RawRecordRepository


class NsfAwardsError(RuntimeError):
    pass


class NsfAwardsInvalidJsonError(NsfAwardsError):
    def __init__(self, message: str, response_bytes: bytes):
        super().__init__(message)
        self.response_bytes = response_bytes


@dataclass(frozen=True)
class NsfAwardsPage:
    payload: dict[str, Any]
    response_bytes: bytes


@dataclass(frozen=True)
class NsfAwardsFetchSummary:
    profile_id: str
    queries_planned: int
    query_family_names: tuple[str, ...]
    pages_fetched: int = 0
    awards_seen: int = 0
    awards_skipped: int = 0
    raw_records_written: int = 0
    awards_parsed: int = 0
    awards_partial: int = 0
    awards_parse_errors: int = 0
    errors: tuple[str, ...] = ()


class NsfAwardsClient:
    def __init__(
        self,
        endpoint: str = NSF_AWARDS_ENDPOINT,
        user_agent: str = "grant-radar/0.1",
        timeout_seconds: int = 30,
        request_delay_seconds: float = 1.0,
    ):
        self.endpoint = endpoint
        self.user_agent = user_agent
        self.timeout_seconds = timeout_seconds
        self.request_delay_seconds = request_delay_seconds
        self._last_request_time: float | None = None

    def search(self, params: dict[str, Any]) -> NsfAwardsPage:
        self._sleep_if_needed()
        query = urllib.parse.urlencode(params, doseq=False)
        request = urllib.request.Request(
            f"{self.endpoint}?{query}",
            headers={"User-Agent": self.user_agent},
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                response_bytes = response.read()
        except (TimeoutError, OSError, urllib.error.URLError) as error:
            raise NsfAwardsError(f"NSF Awards request failed: {error}") from error
        finally:
            self._last_request_time = time.monotonic()
        try:
            decoded = json.loads(response_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise NsfAwardsInvalidJsonError("NSF Awards returned invalid JSON", response_bytes) from error
        if not isinstance(decoded, dict):
            raise NsfAwardsError("NSF Awards response must be a JSON object")
        return NsfAwardsPage(payload=decoded, response_bytes=response_bytes)

    def _sleep_if_needed(self) -> None:
        if self._last_request_time is None or self.request_delay_seconds <= 0:
            return
        elapsed = time.monotonic() - self._last_request_time
        remaining = self.request_delay_seconds - elapsed
        if remaining > 0:
            time.sleep(remaining)


def relative_raw_path(paths: AppPaths, raw_path: Path) -> str:
    try:
        return raw_path.relative_to(paths.repo_root).as_posix()
    except ValueError:
        return raw_path.as_posix()


def stable_json_bytes(value: Any) -> bytes:
    return stable_json(value).encode("utf-8")


def extract_awards(page_payload: dict[str, Any]) -> list[dict[str, Any]]:
    response = page_payload.get("response")
    if not isinstance(response, dict):
        raise NsfAwardsError("NSF Awards response missing response object")
    awards = response.get("award", [])
    if not isinstance(awards, list):
        raise NsfAwardsError("NSF Awards response award field must be a list")
    return [award for award in awards if isinstance(award, dict)]


def retrieval_query_json(profile, planned_query: NsfAwardsPlannedQuery) -> str:
    return stable_json(
        {
            "profile_id": profile.profile_id,
            "wiki_commit": profile.wiki_commit,
            "query_family_name": planned_query.query_family_name,
            "query_family": planned_query.query_family,
            "dateStart": planned_query.params["dateStart"],
            "dateEnd": planned_query.params["dateEnd"],
            "offset": planned_query.params["offset"],
            "printFields": planned_query.params["printFields"],
            "exclude_terms": list(planned_query.exclude_terms),
            "nsf_request_params": planned_query.params,
        }
    )


def diagnostic_page_record_id(planned_query: NsfAwardsPlannedQuery) -> str:
    query_hash = hashlib.sha256(stable_json_bytes(planned_query.params)).hexdigest()[:16]
    return f"page:{query_hash}:{planned_query.params['offset']}"


def run_nsf_awards_fetch(
    paths: AppPaths,
    *,
    client: Any | None = None,
    date_start: str = DEFAULT_DATE_START,
    date_end: str | None = None,
    page_size: int = DEFAULT_PAGE_SIZE,
    max_pages: int | None = None,
    fetched_at: str | None = None,
    dry_run: bool = False,
    request_delay_seconds: float = 1.0,
) -> NsfAwardsFetchSummary:
    if max_pages is not None and max_pages < 1:
        raise ValueError("max_pages must be positive when provided")
    profile = require_research_profile(paths)
    fetched_at = fetched_at or utc_now_timestamp()
    builder = NsfAwardsQueryBuilder(date_start=date_start, date_end=date_end, page_size=page_size)
    planned_queries = builder.build(profile)
    if dry_run:
        return NsfAwardsFetchSummary(
            profile_id=profile.profile_id,
            queries_planned=len(planned_queries),
            query_family_names=tuple(query.query_family_name for query in planned_queries),
        )

    active_client = client or NsfAwardsClient(request_delay_seconds=request_delay_seconds)
    parser = NsfAwardsParser()
    raw_repository = RawRecordRepository(paths)
    award_repository = HistoricalAwardRepository(paths)
    pages_fetched = 0
    awards_seen = 0
    awards_skipped = 0
    raw_record_ids_written: set[int] = set()
    awards_parsed = 0
    awards_partial = 0
    awards_parse_errors = 0
    errors: list[str] = []

    for planned_query in planned_queries:
        offset = 0
        pages_for_query = 0
        while max_pages is None or pages_for_query < max_pages:
            paged_query = builder.page_for(planned_query, offset)
            try:
                page = active_client.search(paged_query.params)
            except NsfAwardsInvalidJsonError as error:
                raw_payload = write_raw_payload(paths, SOURCE_SYSTEM, fetched_at, error.response_bytes, "application/json")
                raw_record_id = raw_repository.upsert(
                    RawRecord(
                        source_system=SOURCE_SYSTEM,
                        source_record_id=diagnostic_page_record_id(paged_query),
                        official_url=NSF_AWARDS_ENDPOINT,
                        fetched_at=fetched_at,
                        retrieval_query=retrieval_query_json(profile, paged_query),
                        raw_payload_path=relative_raw_path(paths, raw_payload.path),
                        parsed_fields_hash=None,
                        parser_version=PARSER_VERSION,
                        source_status="parse_error",
                        content_sha256=raw_payload.content_sha256,
                    )
                )
                raw_record_ids_written.add(raw_record_id)
                awards_parse_errors += 1
                errors.append(f"{planned_query.query_family_name}: {error}")
                break
            except NsfAwardsError as error:
                errors.append(f"{planned_query.query_family_name}: {error}")
                break

            pages_fetched += 1
            pages_for_query += 1
            awards = extract_awards(page.payload)
            awards_seen += len(awards)
            for award_payload in awards:
                if should_exclude_award(award_payload, paged_query.exclude_terms):
                    awards_skipped += 1
                    continue
                award_bytes = stable_json_bytes(award_payload)
                source_id = string_value(award_payload.get("id")) or "unknown:" + hashlib.sha256(award_bytes).hexdigest()[:16]
                raw_payload = write_raw_payload(paths, SOURCE_SYSTEM, fetched_at, award_bytes, "application/json")
                try:
                    parsed = parser.parse(award_payload, raw_record_id=0)
                    raw_record = RawRecord(
                        source_system=SOURCE_SYSTEM,
                        source_record_id=parsed.award.source_record_id,
                        official_url=parsed.award.official_url,
                        fetched_at=fetched_at,
                        retrieval_query=retrieval_query_json(profile, paged_query),
                        raw_payload_path=relative_raw_path(paths, raw_payload.path),
                        parsed_fields_hash=parsed.award.parsed_fields_hash,
                        parser_version=parsed.award.parser_version,
                        source_status=parsed.award.parse_status,
                        content_sha256=raw_payload.content_sha256,
                    )
                    raw_record_id = raw_repository.upsert(raw_record)
                    raw_record_ids_written.add(raw_record_id)
                    award = dataclasses.replace(parsed.award, raw_record_id=raw_record_id)
                    award_repository.upsert(award)
                    if award.parse_status == "partial":
                        awards_partial += 1
                    else:
                        awards_parsed += 1
                except ValueError as error:
                    raw_record = RawRecord(
                        source_system=SOURCE_SYSTEM,
                        source_record_id=source_id,
                        official_url=official_url_for_award_id(source_id),
                        fetched_at=fetched_at,
                        retrieval_query=retrieval_query_json(profile, paged_query),
                        raw_payload_path=relative_raw_path(paths, raw_payload.path),
                        parsed_fields_hash=None,
                        parser_version=PARSER_VERSION,
                        source_status="parse_error",
                        content_sha256=raw_payload.content_sha256,
                    )
                    raw_record_id = raw_repository.upsert(raw_record)
                    raw_record_ids_written.add(raw_record_id)
                    awards_parse_errors += 1
            offset += page_size
            if len(awards) < page_size:
                break

    return NsfAwardsFetchSummary(
        profile_id=profile.profile_id,
        queries_planned=len(planned_queries),
        query_family_names=tuple(query.query_family_name for query in planned_queries),
        pages_fetched=pages_fetched,
        awards_seen=awards_seen,
        awards_skipped=awards_skipped,
        raw_records_written=len(raw_record_ids_written),
        awards_parsed=awards_parsed,
        awards_partial=awards_partial,
        awards_parse_errors=awards_parse_errors,
        errors=tuple(errors),
    )
```

- [ ] **Step 4: Run runner tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_nsf_awards.NsfAwardsRunnerTests -v
```

Expected: pass.

- [ ] **Step 5: Run all NSF tests**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_nsf_awards -v
```

Expected: pass.

- [ ] **Step 6: Commit**

Run:

```bash
git add src/grant_radar/nsf_awards.py tests/test_nsf_awards.py
git commit -m "feat: add nsf awards fetch runner"
```

---

### Task 4: CLI Integration

**Files:**
- Modify: `src/grant_radar/cli.py`
- Modify: `tests/test_cli.py`

- [ ] **Step 1: Write failing CLI tests**

Append to `tests/test_cli.py`:

```python
    def test_fetch_nsf_dry_run_reports_planned_queries_without_raw_writes(self):
        profile_payload = {
            "profile_id": "deer-profile-2026-04-27",
            "generated_at": "2026-04-27T12:00:00Z",
            "wiki_commit": "abc123",
            "generator_version": "profile-builder:v1",
            "topic_terms": ["nanomedicine"],
            "query_families": [
                {
                    "name": "nanomedicine_translation",
                    "terms": ["nanomedicine", "drug delivery"],
                    "source_refs": ["deer-wiki/topics/nanocapsule-platform.md"],
                }
            ],
            "source_refs": ["deer-wiki/index.md"],
            "embedding_refs": [],
            "academic_track": {},
            "startup_track": {},
            "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
            "negative_filters": [],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text(json.dumps(profile_payload), encoding="utf-8")
            import_result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "profile",
                    "import",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--profile-json",
                    str(profile_path),
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "historical-awards",
                    "fetch-nsf",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--date-start",
                    "2021-01-01",
                    "--date-end",
                    "2026-04-27",
                    "--max-pages",
                    "1",
                    "--page-size",
                    "2",
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            database_path = Path(tmpdir) / ".grant-radar" / "test" / "grant-radar.sqlite3"
            with sqlite3.connect(database_path) as connection:
                raw_count = connection.execute("select count(*) from raw_records").fetchone()[0]

        self.assertEqual(import_result.returncode, 0, import_result.stderr)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("NSF Awards dry run", result.stdout)
        self.assertIn("nanomedicine_translation", result.stdout)
        self.assertEqual(raw_count, 0)

    def test_fetch_nsf_requires_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "historical-awards",
                    "fetch-nsf",
                    "--repo-root",
                    tmpdir,
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Run profile import", result.stderr)

    def test_fetch_nsf_rejects_prod_environment_before_profile_or_network(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "historical-awards",
                    "fetch-nsf",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "prod",
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("production NSF Awards fetches are disabled", result.stderr)
        self.assertNotIn("Run profile import", result.stderr)

    def test_fetch_nsf_rejects_invalid_date(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "historical-awards",
                    "fetch-nsf",
                    "--repo-root",
                    tmpdir,
                    "--date-start",
                    "04/27/2026",
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("date must use YYYY-MM-DD", result.stderr)
```

- [ ] **Step 2: Run NSF CLI tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_cli.CliTests.test_fetch_nsf_dry_run_reports_planned_queries_without_raw_writes tests.test_cli.CliTests.test_fetch_nsf_requires_profile tests.test_cli.CliTests.test_fetch_nsf_rejects_prod_environment_before_profile_or_network tests.test_cli.CliTests.test_fetch_nsf_rejects_invalid_date -v
```

Expected: fail because `fetch-nsf` CLI command does not exist.

- [ ] **Step 3: Implement CLI command**

Modify `src/grant_radar/cli.py` imports:

```python
from grant_radar.nsf_awards import DEFAULT_DATE_START, run_nsf_awards_fetch
```

Add parser setup next to `fetch-nih`:

```python
    fetch_nsf = historical_subparsers.add_parser("fetch-nsf")
    fetch_nsf.add_argument("--repo-root", required=True)
    fetch_nsf.add_argument("--env", choices=("test", "prod"), default="test")
    fetch_nsf.add_argument("--date-start", default=DEFAULT_DATE_START)
    fetch_nsf.add_argument("--date-end", default=None)
    fetch_nsf.add_argument("--max-pages", type=int, default=None)
    fetch_nsf.add_argument("--page-size", type=int, default=25)
    fetch_nsf.add_argument("--dry-run", action="store_true")
```

Add branch inside `if args.command == "historical-awards"`:

```python
        if args.historical_awards_command == "fetch-nsf":
            if args.env == "prod":
                print(
                    "production NSF Awards fetches are disabled during test phase",
                    file=sys.stderr,
                )
                return 1
            try:
                summary = run_nsf_awards_fetch(
                    paths,
                    date_start=args.date_start,
                    date_end=args.date_end,
                    max_pages=args.max_pages,
                    page_size=args.page_size,
                    dry_run=args.dry_run,
                )
            except (ValueError, ProfileNotFoundError) as error:
                print(str(error), file=sys.stderr)
                return 1

            mode = "dry run" if args.dry_run else "fetch"
            print(
                f"NSF Awards {mode}: profile={summary.profile_id} "
                f"queries={summary.queries_planned} "
                f"pages={summary.pages_fetched} "
                f"awards={summary.awards_seen} "
                f"skipped={summary.awards_skipped} "
                f"raw_records={summary.raw_records_written} "
                f"awards_parsed={summary.awards_parsed} "
                f"awards_partial={summary.awards_partial} "
                f"parse_errors={summary.awards_parse_errors}"
            )
            if summary.query_family_names:
                print("planned query families: " + ", ".join(summary.query_family_names))
            if summary.errors:
                for error in summary.errors:
                    print(error, file=sys.stderr)
                return 1
            return 0
```

- [ ] **Step 4: Run NSF CLI tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_cli.CliTests.test_fetch_nsf_dry_run_reports_planned_queries_without_raw_writes tests.test_cli.CliTests.test_fetch_nsf_requires_profile tests.test_cli.CliTests.test_fetch_nsf_rejects_prod_environment_before_profile_or_network tests.test_cli.CliTests.test_fetch_nsf_rejects_invalid_date -v
```

Expected: pass.

- [ ] **Step 5: Run CLI regression tests**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_cli -v
```

Expected: pass.

- [ ] **Step 6: Commit**

Run:

```bash
git add src/grant_radar/cli.py tests/test_cli.py
git commit -m "feat: add nsf awards fetch cli"
```

---

### Task 5: Verification With Generated Deer Profile

**Files:**
- No production code changes expected.
- Runtime data remains under `.grant-radar/test/`.

- [ ] **Step 1: Run full unit suite**

Run:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Expected: all tests pass.

- [ ] **Step 2: Verify generated deer profile exists in test DB**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli profile check --repo-root . --env test
```

Expected output contains:

```text
deer-profile-2026-04-27-70d6e5ea
```

- [ ] **Step 3: Run NSF Awards dry-run against generated profile**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli historical-awards fetch-nsf --repo-root . --env test --date-start 2021-01-01 --date-end 2026-04-27 --max-pages 1 --page-size 1 --dry-run
```

Expected output starts with:

```text
NSF Awards dry run: profile=deer-profile-2026-04-27-70d6e5ea queries=
```

Expected output includes planned query-family names.

- [ ] **Step 4: Run one limited NSF live test fetch in test environment**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli historical-awards fetch-nsf --repo-root . --env test --date-start 2021-01-01 --date-end 2026-04-27 --max-pages 1 --page-size 1
```

Expected:

- Command exits `0` if NSF Awards API is reachable.
- Output includes `NSF Awards fetch:`.
- Output includes `raw_records=` and `awards_` counters.
- If the live API is unavailable, do not change code based only on live instability; record the source error in the handoff.

- [ ] **Step 5: Verify prod guard**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli historical-awards fetch-nsf --repo-root . --env prod --dry-run
```

Expected: nonzero exit and stderr contains:

```text
production NSF Awards fetches are disabled during test phase
```

- [ ] **Step 6: Inspect test DB counts**

Run:

```bash
python3 - <<'PY'
import sqlite3
from pathlib import Path
path = Path('.grant-radar/test/grant-radar.sqlite3')
with sqlite3.connect(path) as connection:
    for source in ('nih_reporter', 'nsf_awards'):
        raw_count = connection.execute(
            'select count(*) from raw_records where source_system = ?',
            (source,),
        ).fetchone()[0]
        award_count = connection.execute(
            'select count(*) from historical_awards where source_system = ?',
            (source,),
        ).fetchone()[0]
        print(source, 'raw_records', raw_count, 'historical_awards', award_count)
PY
```

Expected: counts print successfully. `nsf_awards` counts may be zero after dry-run-only verification and positive after the limited live fetch.

- [ ] **Step 7: Check worktree state**

Run:

```bash
git status --short
```

Expected: no tracked source changes. Runtime writes under `.grant-radar/test/` are ignored.

---

## Plan Self-Review

- Spec coverage: this plan covers profile guard, NSF query planning, raw audit persistence, normalized historical awards, per-award parse errors, invalid JSON diagnostics, dry-run, CLI access, and production guard.
- Scope control: this plan does not implement funding path mining, scoring, dashboard behavior, LLM eligibility interpretation, or live NSF opportunity changes.
- Marker scan: no incomplete implementation markers remain.
- Type consistency: `NsfAwardsQueryBuilder`, `NsfAwardsParser`, `NsfAwardsClient`, `NsfAwardsFetchSummary`, and `run_nsf_awards_fetch` names are consistent across tests, implementation, and CLI.
- Test strategy: each implementation task starts with failing tests, verifies red, implements minimal behavior, verifies green, and commits independently.
