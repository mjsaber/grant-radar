import json

from grant_radar.config import AppPaths
from grant_radar.db import connect

from grant_radar.models import (
    EligibilityRule,
    FundingPath,
    HistoricalAward,
    LiveOpportunity,
    MatchDossier,
    OpportunityAlias,
    OpportunityGroup,
    RawRecord,
    ResearchProfile,
    ScoreWeights,
)
from grant_radar.profiles import (
    ProfileNotFoundError,
    profile_content_signature,
    profile_from_row,
    profile_json_columns,
)


class RawRecordRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert(self, record: RawRecord) -> int:
        with connect(self.paths) as connection:
            connection.execute(
                """
                insert into raw_records (
                    source_system,
                    source_record_id,
                    official_url,
                    fetched_at,
                    retrieval_query,
                    raw_payload_path,
                    parsed_fields_hash,
                    parser_version,
                    source_status,
                    content_sha256
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                on conflict(source_system, source_record_id, fetched_at) do update set
                    official_url = excluded.official_url,
                    retrieval_query = excluded.retrieval_query,
                    raw_payload_path = excluded.raw_payload_path,
                    parsed_fields_hash = excluded.parsed_fields_hash,
                    parser_version = excluded.parser_version,
                    source_status = excluded.source_status,
                    content_sha256 = excluded.content_sha256
                """,
                (
                    record.source_system,
                    record.source_record_id,
                    record.official_url,
                    record.fetched_at,
                    record.retrieval_query,
                    record.raw_payload_path,
                    record.parsed_fields_hash,
                    record.parser_version,
                    record.source_status,
                    record.content_sha256,
                ),
            )
            row = connection.execute(
                """
                select id from raw_records
                where source_system = ?
                  and source_record_id = ?
                  and fetched_at = ?
                """,
                (record.source_system, record.source_record_id, record.fetched_at),
            ).fetchone()
        return int(row[0])

    def get_by_id(self, record_id: int) -> RawRecord:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select
                    source_system,
                    source_record_id,
                    official_url,
                    fetched_at,
                    retrieval_query,
                    raw_payload_path,
                    parsed_fields_hash,
                    parser_version,
                    source_status,
                    content_sha256
                from raw_records
                where id = ?
                """,
                (record_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"raw record not found: {record_id}")
        return RawRecord(*row)


def historical_award_from_row(row) -> HistoricalAward:
    return HistoricalAward(
        raw_record_id=row[0],
        source_system=row[1],
        source_record_id=row[2],
        official_url=row[3],
        title=row[4],
        abstract=row[5],
        agency=row[6],
        institute_or_division=row[7],
        program=row[8],
        mechanism_or_award_type=row[9],
        opportunity_number=row[10],
        study_section=row[11],
        program_officers_json=tuple(json.loads(row[12])),
        pi_names_json=tuple(json.loads(row[13])),
        awardee=row[14],
        start_date=row[15],
        end_date=row[16],
        fiscal_year=row[17],
        amount=row[18],
        parsed_fields_hash=row[19],
        parser_version=row[20],
        parse_status=row[21],
        parse_notes=row[22],
    )


class HistoricalAwardRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert(self, award: HistoricalAward) -> int:
        with connect(self.paths) as connection:
            exact = connection.execute(
                """
                select id, is_current
                from historical_awards
                where source_system = ?
                  and source_record_id = ?
                  and parsed_fields_hash = ?
                  and parser_version = ?
                """,
                (
                    award.source_system,
                    award.source_record_id,
                    award.parsed_fields_hash,
                    award.parser_version,
                ),
            ).fetchone()
            if exact is not None and exact[1] == 1:
                return int(exact[0])

            connection.execute(
                """
                update historical_awards
                set is_current = 0,
                    superseded_at = current_timestamp
                where source_system = ?
                  and source_record_id = ?
                  and is_current = 1
                """,
                (award.source_system, award.source_record_id),
            )

            if exact is not None:
                connection.execute(
                    """
                    update historical_awards
                    set is_current = 1,
                        superseded_at = null
                    where id = ?
                    """,
                    (exact[0],),
                )
                return int(exact[0])

            connection.execute(
                """
                insert into historical_awards (
                    raw_record_id,
                    source_system,
                    source_record_id,
                    official_url,
                    title,
                    abstract,
                    agency,
                    institute_or_division,
                    program,
                    mechanism_or_award_type,
                    opportunity_number,
                    study_section,
                    program_officers_json,
                    pi_names_json,
                    awardee,
                    start_date,
                    end_date,
                    fiscal_year,
                    amount,
                    parsed_fields_hash,
                    parser_version,
                    parse_status,
                    parse_notes,
                    is_current
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    award.raw_record_id,
                    award.source_system,
                    award.source_record_id,
                    award.official_url,
                    award.title,
                    award.abstract,
                    award.agency,
                    award.institute_or_division,
                    award.program,
                    award.mechanism_or_award_type,
                    award.opportunity_number,
                    award.study_section,
                    json.dumps(list(award.program_officers_json), sort_keys=True),
                    json.dumps(list(award.pi_names_json), sort_keys=True),
                    award.awardee,
                    award.start_date,
                    award.end_date,
                    award.fiscal_year,
                    award.amount,
                    award.parsed_fields_hash,
                    award.parser_version,
                    award.parse_status,
                    award.parse_notes,
                    1,
                ),
            )
            row = connection.execute(
                """
                select id
                from historical_awards
                where source_system = ?
                  and source_record_id = ?
                  and parsed_fields_hash = ?
                  and parser_version = ?
                """,
                (
                    award.source_system,
                    award.source_record_id,
                    award.parsed_fields_hash,
                    award.parser_version,
                ),
            ).fetchone()
        return int(row[0])

    def list_current(self) -> list[HistoricalAward]:
        with connect(self.paths) as connection:
            rows = connection.execute(
                """
                select
                    raw_record_id,
                    source_system,
                    source_record_id,
                    official_url,
                    title,
                    abstract,
                    agency,
                    institute_or_division,
                    program,
                    mechanism_or_award_type,
                    opportunity_number,
                    study_section,
                    program_officers_json,
                    pi_names_json,
                    awardee,
                    start_date,
                    end_date,
                    fiscal_year,
                    amount,
                    parsed_fields_hash,
                    parser_version,
                    parse_status,
                    parse_notes
                from historical_awards
                where is_current = 1
                order by source_system, source_record_id
                """
            ).fetchall()
        return [historical_award_from_row(row) for row in rows]

    def list_current_with_raw_records(self) -> list[tuple[HistoricalAward, RawRecord]]:
        with connect(self.paths) as connection:
            rows = connection.execute(
                """
                select
                    ha.raw_record_id,
                    ha.source_system,
                    ha.source_record_id,
                    ha.official_url,
                    ha.title,
                    ha.abstract,
                    ha.agency,
                    ha.institute_or_division,
                    ha.program,
                    ha.mechanism_or_award_type,
                    ha.opportunity_number,
                    ha.study_section,
                    ha.program_officers_json,
                    ha.pi_names_json,
                    ha.awardee,
                    ha.start_date,
                    ha.end_date,
                    ha.fiscal_year,
                    ha.amount,
                    ha.parsed_fields_hash,
                    ha.parser_version,
                    ha.parse_status,
                    ha.parse_notes,
                    rr.source_system,
                    rr.source_record_id,
                    rr.official_url,
                    rr.fetched_at,
                    rr.retrieval_query,
                    rr.raw_payload_path,
                    rr.parsed_fields_hash,
                    rr.parser_version,
                    rr.source_status,
                    rr.content_sha256
                from historical_awards ha
                join raw_records rr on rr.id = ha.raw_record_id
                where ha.is_current = 1
                order by ha.source_system, ha.source_record_id
                """
            ).fetchall()
        return [
            (historical_award_from_row(row[:23]), RawRecord(*row[23:]))
            for row in rows
        ]

    def count_current(self, source_system: str, source_record_id: str) -> int:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select count(*)
                from historical_awards
                where source_system = ?
                  and source_record_id = ?
                  and is_current = 1
                """,
                (source_system, source_record_id),
            ).fetchone()
        return int(row[0])

    def count_all(self, source_system: str, source_record_id: str) -> int:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select count(*)
                from historical_awards
                where source_system = ?
                  and source_record_id = ?
                """,
                (source_system, source_record_id),
            ).fetchone()
        return int(row[0])


def funding_path_from_row(row) -> FundingPath:
    return FundingPath(
        path_id=row[0],
        query_family=row[1],
        agency=row[2],
        institute_or_division=row[3],
        program=row[4],
        mechanism=row[5],
        opportunity_numbers_json=tuple(json.loads(row[6])),
        study_sections_json=tuple(json.loads(row[7])),
        program_officers_json=tuple(json.loads(row[8])),
        keywords_json=tuple(json.loads(row[9])),
        supporting_award_ids_json=tuple(json.loads(row[10])),
        precedent_strength_score=row[11],
        path_miner_version=row[12],
        generated_at=row[13],
    )


class FundingPathRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert(self, path: FundingPath) -> str:
        with connect(self.paths) as connection:
            connection.execute(
                """
                insert into funding_paths (
                    path_id,
                    query_family,
                    agency,
                    institute_or_division,
                    program,
                    mechanism,
                    opportunity_numbers_json,
                    study_sections_json,
                    program_officers_json,
                    keywords_json,
                    supporting_award_ids_json,
                    precedent_strength_score,
                    path_miner_version,
                    generated_at
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                on conflict(path_id) do update set
                    query_family = excluded.query_family,
                    agency = excluded.agency,
                    institute_or_division = excluded.institute_or_division,
                    program = excluded.program,
                    mechanism = excluded.mechanism,
                    opportunity_numbers_json = excluded.opportunity_numbers_json,
                    study_sections_json = excluded.study_sections_json,
                    program_officers_json = excluded.program_officers_json,
                    keywords_json = excluded.keywords_json,
                    supporting_award_ids_json = excluded.supporting_award_ids_json,
                    precedent_strength_score = excluded.precedent_strength_score,
                    path_miner_version = excluded.path_miner_version,
                    generated_at = excluded.generated_at
                """,
                (
                    path.path_id,
                    path.query_family,
                    path.agency,
                    path.institute_or_division,
                    path.program,
                    path.mechanism,
                    json.dumps(list(path.opportunity_numbers_json), sort_keys=True),
                    json.dumps(list(path.study_sections_json), sort_keys=True),
                    json.dumps(list(path.program_officers_json), sort_keys=True),
                    json.dumps(list(path.keywords_json), sort_keys=True),
                    json.dumps(list(path.supporting_award_ids_json), sort_keys=True),
                    path.precedent_strength_score,
                    path.path_miner_version,
                    path.generated_at,
                ),
            )
        return path.path_id

    def list_all(self) -> list[FundingPath]:
        with connect(self.paths) as connection:
            rows = connection.execute(
                """
                select
                    path_id,
                    query_family,
                    agency,
                    institute_or_division,
                    program,
                    mechanism,
                    opportunity_numbers_json,
                    study_sections_json,
                    program_officers_json,
                    keywords_json,
                    supporting_award_ids_json,
                    precedent_strength_score,
                    path_miner_version,
                    generated_at
                from funding_paths
                order by path_id
                """
            ).fetchall()
        return [funding_path_from_row(row) for row in rows]

    def count_all(self) -> int:
        with connect(self.paths) as connection:
            row = connection.execute("select count(*) from funding_paths").fetchone()
        return int(row[0])

    def delete_by_version(self, path_miner_version: str) -> int:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select count(*)
                from funding_paths
                where path_miner_version = ?
                """,
                (path_miner_version,),
            ).fetchone()
            connection.execute(
                """
                delete from funding_paths
                where path_miner_version = ?
                """,
                (path_miner_version,),
            )
        return int(row[0])


class ScoreWeightRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def get_active(self) -> ScoreWeights:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select
                    version_id,
                    scientific_fit_weight,
                    historical_precedent_weight,
                    eligibility_mechanism_weight,
                    strategic_value_weight,
                    deadline_effort_weight
                from score_weight_versions
                where is_active = 1
                """
            ).fetchone()
        if row is None:
            raise ValueError("No active score weight version found. Run init-storage first.")
        return ScoreWeights(*row)


def live_opportunity_from_row(row) -> LiveOpportunity:
    return LiveOpportunity(
        raw_record_id=row[0],
        source_system=row[1],
        source_record_id=row[2],
        official_url=row[3],
        title=row[4],
        synopsis=row[5],
        agency=row[6],
        mechanism=row[7],
        applicant_types_json=tuple(json.loads(row[8])),
        eligibility_text=row[9],
        posted_date=row[10],
        close_date=row[11],
        status=row[12],
        parsed_fields_hash=row[13],
        parser_version=row[14],
        parse_status=row[15],
        parse_notes=row[16],
    )


class LiveOpportunityRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert(self, opportunity: LiveOpportunity) -> int:
        with connect(self.paths) as connection:
            exact = connection.execute(
                """
                select id, is_current
                from live_opportunities
                where source_system = ?
                  and source_record_id = ?
                  and parsed_fields_hash = ?
                  and parser_version = ?
                """,
                (
                    opportunity.source_system,
                    opportunity.source_record_id,
                    opportunity.parsed_fields_hash,
                    opportunity.parser_version,
                ),
            ).fetchone()
            if exact is not None and exact[1] == 1:
                return int(exact[0])

            connection.execute(
                """
                update live_opportunities
                set is_current = 0,
                    superseded_at = current_timestamp
                where source_system = ?
                  and source_record_id = ?
                  and is_current = 1
                """,
                (opportunity.source_system, opportunity.source_record_id),
            )

            if exact is not None:
                connection.execute(
                    """
                    update live_opportunities
                    set is_current = 1,
                        superseded_at = null
                    where id = ?
                    """,
                    (exact[0],),
                )
                return int(exact[0])

            connection.execute(
                """
                insert into live_opportunities (
                    raw_record_id,
                    source_system,
                    source_record_id,
                    official_url,
                    title,
                    synopsis,
                    agency,
                    mechanism,
                    applicant_types_json,
                    eligibility_text,
                    posted_date,
                    close_date,
                    status,
                    parsed_fields_hash,
                    parser_version,
                    parse_status,
                    parse_notes,
                    is_current
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    opportunity.raw_record_id,
                    opportunity.source_system,
                    opportunity.source_record_id,
                    opportunity.official_url,
                    opportunity.title,
                    opportunity.synopsis,
                    opportunity.agency,
                    opportunity.mechanism,
                    json.dumps(list(opportunity.applicant_types_json), sort_keys=True),
                    opportunity.eligibility_text,
                    opportunity.posted_date,
                    opportunity.close_date,
                    opportunity.status,
                    opportunity.parsed_fields_hash,
                    opportunity.parser_version,
                    opportunity.parse_status,
                    opportunity.parse_notes,
                    1,
                ),
            )
            row = connection.execute(
                """
                select id
                from live_opportunities
                where source_system = ?
                  and source_record_id = ?
                  and parsed_fields_hash = ?
                  and parser_version = ?
                """,
                (
                    opportunity.source_system,
                    opportunity.source_record_id,
                    opportunity.parsed_fields_hash,
                    opportunity.parser_version,
                ),
            ).fetchone()
        return int(row[0])

    def list_current(self) -> list[LiveOpportunity]:
        with connect(self.paths) as connection:
            rows = connection.execute(
                """
                select
                    raw_record_id,
                    source_system,
                    source_record_id,
                    official_url,
                    title,
                    synopsis,
                    agency,
                    mechanism,
                    applicant_types_json,
                    eligibility_text,
                    posted_date,
                    close_date,
                    status,
                    parsed_fields_hash,
                    parser_version,
                    parse_status,
                    parse_notes
                from live_opportunities
                where is_current = 1
                order by source_system, source_record_id
                """
            ).fetchall()
        return [live_opportunity_from_row(row) for row in rows]

    def list_current_with_ids_and_raw_records(
        self,
    ) -> list[tuple[int, LiveOpportunity, RawRecord]]:
        with connect(self.paths) as connection:
            rows = connection.execute(
                """
                select
                    lo.id,
                    lo.raw_record_id,
                    lo.source_system,
                    lo.source_record_id,
                    lo.official_url,
                    lo.title,
                    lo.synopsis,
                    lo.agency,
                    lo.mechanism,
                    lo.applicant_types_json,
                    lo.eligibility_text,
                    lo.posted_date,
                    lo.close_date,
                    lo.status,
                    lo.parsed_fields_hash,
                    lo.parser_version,
                    lo.parse_status,
                    lo.parse_notes,
                    rr.source_system,
                    rr.source_record_id,
                    rr.official_url,
                    rr.fetched_at,
                    rr.retrieval_query,
                    rr.raw_payload_path,
                    rr.parsed_fields_hash,
                    rr.parser_version,
                    rr.source_status,
                    rr.content_sha256
                from live_opportunities lo
                join raw_records rr on rr.id = lo.raw_record_id
                where lo.is_current = 1
                order by lo.source_system, lo.source_record_id
                """
            ).fetchall()
        return [
            (int(row[0]), live_opportunity_from_row(row[1:18]), RawRecord(*row[18:]))
            for row in rows
        ]

    def count_current(self, source_system: str, source_record_id: str) -> int:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select count(*)
                from live_opportunities
                where source_system = ?
                  and source_record_id = ?
                  and is_current = 1
                """,
                (source_system, source_record_id),
            ).fetchone()
        return int(row[0])

    def count_all(self, source_system: str, source_record_id: str) -> int:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select count(*)
                from live_opportunities
                where source_system = ?
                  and source_record_id = ?
                """,
                (source_system, source_record_id),
            ).fetchone()
        return int(row[0])

    def mark_unobserved_current_stale_by_retrieval_scope(
        self,
        source_system: str,
        retrieval_scope: dict[str, object],
        observed_source_record_ids: set[str],
    ) -> int:
        if not retrieval_scope:
            return 0
        observed = {str(source_record_id) for source_record_id in observed_source_record_ids}
        with connect(self.paths) as connection:
            rows = connection.execute(
                """
                select lo.id, lo.source_record_id, rr.retrieval_query
                from live_opportunities lo
                join raw_records rr on rr.id = lo.raw_record_id
                where lo.source_system = ?
                  and lo.is_current = 1
                """,
                (source_system,),
            ).fetchall()
            stale_ids = []
            for row in rows:
                source_record_id = str(row[1])
                if source_record_id in observed:
                    continue
                try:
                    retrieval_query = json.loads(row[2])
                except (TypeError, json.JSONDecodeError):
                    continue
                if not isinstance(retrieval_query, dict):
                    continue
                if all(
                    retrieval_query.get(key) == value
                    for key, value in retrieval_scope.items()
                ):
                    stale_ids.append(int(row[0]))

            for stale_id in stale_ids:
                connection.execute(
                    """
                    update live_opportunities
                    set is_current = 0,
                        superseded_at = current_timestamp
                    where id = ?
                    """,
                    (stale_id,),
                )
        return len(stale_ids)


MATCH_DOSSIER_SORT_COLUMNS = {
    "total_score",
    "scientific_fit_score",
    "historical_precedent_score",
    "eligibility_mechanism_score",
    "strategic_value_score",
    "deadline_effort_score",
    "confidence_score",
}


def match_dossier_from_row(row) -> MatchDossier:
    return MatchDossier(
        opportunity_id=row[0],
        profile_id=row[1],
        score_weight_version_id=row[2],
        track=row[3],
        bucket=row[4],
        total_score=row[5],
        scientific_fit_score=row[6],
        historical_precedent_score=row[7],
        eligibility_mechanism_score=row[8],
        strategic_value_score=row[9],
        deadline_effort_score=row[10],
        risk_penalty=row[11],
        confidence_score=row[12],
        matched_funding_paths_json=tuple(json.loads(row[13])),
        matched_deer_sources_json=tuple(json.loads(row[14])),
        precedent_award_links_json=tuple(json.loads(row[15])),
        official_opportunity_link=row[16],
        raw_payload_link=row[17],
        applied_rule_versions_json=tuple(json.loads(row[18])),
        scoring_engine_version=row[19],
        eligibility_caveats_json=tuple(json.loads(row[20])),
        why_fit_summary=row[21],
        why_not_summary=row[22],
        recommended_next_action=row[23],
        generated_at=row[24],
    )


class MatchDossierRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert(self, dossier: MatchDossier) -> int:
        with connect(self.paths) as connection:
            connection.execute(
                """
                insert into match_dossiers (
                    opportunity_id,
                    profile_id,
                    score_weight_version_id,
                    track,
                    bucket,
                    total_score,
                    scientific_fit_score,
                    historical_precedent_score,
                    eligibility_mechanism_score,
                    strategic_value_score,
                    deadline_effort_score,
                    risk_penalty,
                    confidence_score,
                    matched_funding_paths_json,
                    matched_deer_sources_json,
                    precedent_award_links_json,
                    official_opportunity_link,
                    raw_payload_link,
                    applied_rule_versions_json,
                    scoring_engine_version,
                    eligibility_caveats_json,
                    why_fit_summary,
                    why_not_summary,
                    recommended_next_action,
                    generated_at
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                on conflict(
                    opportunity_id,
                    track,
                    profile_id,
                    score_weight_version_id,
                    scoring_engine_version,
                    generated_at
                ) do update set
                    bucket = excluded.bucket,
                    total_score = excluded.total_score,
                    scientific_fit_score = excluded.scientific_fit_score,
                    historical_precedent_score = excluded.historical_precedent_score,
                    eligibility_mechanism_score = excluded.eligibility_mechanism_score,
                    strategic_value_score = excluded.strategic_value_score,
                    deadline_effort_score = excluded.deadline_effort_score,
                    risk_penalty = excluded.risk_penalty,
                    confidence_score = excluded.confidence_score,
                    matched_funding_paths_json = excluded.matched_funding_paths_json,
                    matched_deer_sources_json = excluded.matched_deer_sources_json,
                    precedent_award_links_json = excluded.precedent_award_links_json,
                    official_opportunity_link = excluded.official_opportunity_link,
                    raw_payload_link = excluded.raw_payload_link,
                    applied_rule_versions_json = excluded.applied_rule_versions_json,
                    eligibility_caveats_json = excluded.eligibility_caveats_json,
                    why_fit_summary = excluded.why_fit_summary,
                    why_not_summary = excluded.why_not_summary,
                    recommended_next_action = excluded.recommended_next_action
                """,
                (
                    dossier.opportunity_id,
                    dossier.profile_id,
                    dossier.score_weight_version_id,
                    dossier.track,
                    dossier.bucket,
                    dossier.total_score,
                    dossier.scientific_fit_score,
                    dossier.historical_precedent_score,
                    dossier.eligibility_mechanism_score,
                    dossier.strategic_value_score,
                    dossier.deadline_effort_score,
                    dossier.risk_penalty,
                    dossier.confidence_score,
                    json.dumps(list(dossier.matched_funding_paths_json), sort_keys=True),
                    json.dumps(list(dossier.matched_deer_sources_json), sort_keys=True),
                    json.dumps(list(dossier.precedent_award_links_json), sort_keys=True),
                    dossier.official_opportunity_link,
                    dossier.raw_payload_link,
                    json.dumps(list(dossier.applied_rule_versions_json), sort_keys=True),
                    dossier.scoring_engine_version,
                    json.dumps(list(dossier.eligibility_caveats_json), sort_keys=True),
                    dossier.why_fit_summary,
                    dossier.why_not_summary,
                    dossier.recommended_next_action,
                    dossier.generated_at,
                ),
            )
            row = connection.execute(
                """
                select id from match_dossiers
                where opportunity_id = ?
                  and track = ?
                  and profile_id = ?
                  and score_weight_version_id = ?
                  and scoring_engine_version = ?
                  and generated_at = ?
                """,
                (
                    dossier.opportunity_id,
                    dossier.track,
                    dossier.profile_id,
                    dossier.score_weight_version_id,
                    dossier.scoring_engine_version,
                    dossier.generated_at,
                ),
            ).fetchone()
        return int(row[0])

    def list_all(self, sort_by: str = "total_score") -> list[MatchDossier]:
        if sort_by not in MATCH_DOSSIER_SORT_COLUMNS:
            raise ValueError(f"unsupported dossier sort column: {sort_by}")
        with connect(self.paths) as connection:
            rows = connection.execute(
                f"""
                select
                    opportunity_id,
                    profile_id,
                    score_weight_version_id,
                    track,
                    bucket,
                    total_score,
                    scientific_fit_score,
                    historical_precedent_score,
                    eligibility_mechanism_score,
                    strategic_value_score,
                    deadline_effort_score,
                    risk_penalty,
                    confidence_score,
                    matched_funding_paths_json,
                    matched_deer_sources_json,
                    precedent_award_links_json,
                    official_opportunity_link,
                    raw_payload_link,
                    applied_rule_versions_json,
                    scoring_engine_version,
                    eligibility_caveats_json,
                    why_fit_summary,
                    why_not_summary,
                    recommended_next_action,
                    generated_at
                from match_dossiers
                order by {sort_by} desc, total_score desc, opportunity_id asc, track asc
                """
            ).fetchall()
        return [match_dossier_from_row(row) for row in rows]

    def count_all(self) -> int:
        with connect(self.paths) as connection:
            row = connection.execute("select count(*) from match_dossiers").fetchone()
        return int(row[0])


class OpportunityGroupRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert_group(self, group: OpportunityGroup) -> str:
        with connect(self.paths) as connection:
            connection.execute(
                """
                insert into opportunity_groups (
                    group_id,
                    canonical_key,
                    canonical_opportunity_number,
                    agency,
                    title,
                    status
                ) values (?, ?, ?, ?, ?, ?)
                on conflict(canonical_key) do update set
                    canonical_opportunity_number = excluded.canonical_opportunity_number,
                    agency = excluded.agency,
                    title = excluded.title,
                    status = excluded.status,
                    updated_at = current_timestamp
                """,
                (
                    group.group_id,
                    group.canonical_key,
                    group.canonical_opportunity_number,
                    group.agency,
                    group.title,
                    group.status,
                ),
            )
            row = connection.execute(
                "select group_id from opportunity_groups where canonical_key = ?",
                (group.canonical_key,),
            ).fetchone()
        return str(row[0])

    def upsert_alias(self, alias: OpportunityAlias) -> None:
        with connect(self.paths) as connection:
            connection.execute(
                """
                insert into opportunity_aliases (
                    group_id,
                    live_opportunity_id,
                    source_system,
                    source_record_id,
                    match_basis,
                    confidence
                ) values (?, ?, ?, ?, ?, ?)
                on conflict(source_system, source_record_id) do update set
                    group_id = excluded.group_id,
                    live_opportunity_id = excluded.live_opportunity_id,
                    match_basis = excluded.match_basis,
                    confidence = excluded.confidence
                """,
                (
                    alias.group_id,
                    alias.live_opportunity_id,
                    alias.source_system,
                    alias.source_record_id,
                    alias.match_basis,
                    alias.confidence,
                ),
            )

    def list_aliases(self, group_id: str) -> list[OpportunityAlias]:
        with connect(self.paths) as connection:
            rows = connection.execute(
                """
                select
                    group_id,
                    live_opportunity_id,
                    source_system,
                    source_record_id,
                    match_basis,
                    confidence
                from opportunity_aliases
                where group_id = ?
                order by source_system, source_record_id
                """,
                (group_id,),
            ).fetchall()
        return [OpportunityAlias(*row) for row in rows]


class EligibilityRuleRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert(self, rule: EligibilityRule) -> None:
        with connect(self.paths) as connection:
            existing = connection.execute(
                """
                select
                    track,
                    condition,
                    outcome,
                    severity,
                    official_policy_url,
                    manual_confirmation_required
                from eligibility_rules
                where rule_id = ? and rule_version = ?
                """,
                (rule.rule_id, rule.rule_version),
            ).fetchone()
            if existing is not None:
                existing_agencies = tuple(
                    row[0]
                    for row in connection.execute(
                        """
                        select agency
                        from eligibility_rule_agencies
                        where rule_id = ? and rule_version = ?
                        order by agency
                        """,
                        (rule.rule_id, rule.rule_version),
                    ).fetchall()
                )
                existing_mechanisms = tuple(
                    row[0]
                    for row in connection.execute(
                        """
                        select mechanism
                        from eligibility_rule_mechanisms
                        where rule_id = ? and rule_version = ?
                        order by mechanism
                        """,
                        (rule.rule_id, rule.rule_version),
                    ).fetchall()
                )
                existing_rule = EligibilityRule(
                    rule_id=rule.rule_id,
                    rule_version=rule.rule_version,
                    track=existing[0],
                    agencies=existing_agencies,
                    mechanisms=existing_mechanisms,
                    condition=existing[1],
                    outcome=existing[2],
                    severity=existing[3],
                    official_policy_url=existing[4],
                    manual_confirmation_required=bool(existing[5]),
                )
                normalized_rule = EligibilityRule(
                    rule_id=rule.rule_id,
                    rule_version=rule.rule_version,
                    track=rule.track,
                    agencies=tuple(sorted(rule.agencies)),
                    mechanisms=tuple(sorted(rule.mechanisms)),
                    condition=rule.condition,
                    outcome=rule.outcome,
                    severity=rule.severity,
                    official_policy_url=rule.official_policy_url,
                    manual_confirmation_required=rule.manual_confirmation_required,
                )
                if existing_rule != normalized_rule:
                    raise ValueError(
                        "existing eligibility rule version differs; bump rule_version"
                    )
                return

            connection.execute(
                """
                insert into eligibility_rules (
                    rule_id,
                    rule_version,
                    track,
                    condition,
                    outcome,
                    severity,
                    official_policy_url,
                    manual_confirmation_required
                ) values (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rule.rule_id,
                    rule.rule_version,
                    rule.track,
                    rule.condition,
                    rule.outcome,
                    rule.severity,
                    rule.official_policy_url,
                    int(rule.manual_confirmation_required),
                ),
            )
            connection.execute(
                """
                delete from eligibility_rule_agencies
                where rule_id = ? and rule_version = ?
                """,
                (rule.rule_id, rule.rule_version),
            )
            connection.execute(
                """
                delete from eligibility_rule_mechanisms
                where rule_id = ? and rule_version = ?
                """,
                (rule.rule_id, rule.rule_version),
            )
            connection.executemany(
                """
                insert into eligibility_rule_agencies (
                    rule_id,
                    rule_version,
                    agency
                ) values (?, ?, ?)
                """,
                [(rule.rule_id, rule.rule_version, agency) for agency in rule.agencies],
            )
            connection.executemany(
                """
                insert into eligibility_rule_mechanisms (
                    rule_id,
                    rule_version,
                    mechanism
                ) values (?, ?, ?)
                """,
                [
                    (rule.rule_id, rule.rule_version, mechanism)
                    for mechanism in rule.mechanisms
                ],
            )

    def list_all(self) -> list[EligibilityRule]:
        with connect(self.paths) as connection:
            rows = connection.execute(
                """
                select
                    rule_id,
                    rule_version,
                    track,
                    condition,
                    outcome,
                    severity,
                    official_policy_url,
                    manual_confirmation_required
                from eligibility_rules
                order by rule_id, rule_version
                """
            ).fetchall()
            agencies_by_rule = {
                (row[0], row[1]): tuple(
                    agency_row[0]
                    for agency_row in connection.execute(
                        """
                        select agency
                        from eligibility_rule_agencies
                        where rule_id = ? and rule_version = ?
                        order by agency
                        """,
                        (row[0], row[1]),
                    ).fetchall()
                )
                for row in rows
            }
            mechanisms_by_rule = {
                (row[0], row[1]): tuple(
                    mechanism_row[0]
                    for mechanism_row in connection.execute(
                        """
                        select mechanism
                        from eligibility_rule_mechanisms
                        where rule_id = ? and rule_version = ?
                        order by mechanism
                        """,
                        (row[0], row[1]),
                    ).fetchall()
                )
                for row in rows
            }
        return [
            EligibilityRule(
                rule_id=row[0],
                rule_version=row[1],
                track=row[2],
                agencies=agencies_by_rule[(row[0], row[1])],
                mechanisms=mechanisms_by_rule[(row[0], row[1])],
                condition=row[3],
                outcome=row[4],
                severity=row[5],
                official_policy_url=row[6],
                manual_confirmation_required=bool(row[7]),
            )
            for row in rows
        ]


class ResearchProfileRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert(self, profile: ResearchProfile) -> str:
        columns = profile_json_columns(profile)
        with connect(self.paths) as connection:
            existing = connection.execute(
                """
                select
                    profile_id,
                    generated_at,
                    wiki_commit,
                    generator_version,
                    topic_terms_json,
                    query_families_json,
                    source_refs_json,
                    embedding_refs_json,
                    academic_track_json,
                    startup_track_json,
                    eligibility_refs_json,
                    negative_filters_json
                from research_profiles
                where wiki_commit = ? and generator_version = ?
                """,
                (profile.wiki_commit, profile.generator_version),
            ).fetchone()
            if existing is not None:
                existing_profile = profile_from_row(existing)
                if profile_content_signature(existing_profile) != profile_content_signature(
                    profile
                ):
                    raise ValueError(
                        "existing research profile differs for wiki_commit and "
                        "generator_version"
                    )
                return existing_profile.profile_id

            connection.execute(
                """
                insert into research_profiles (
                    profile_id,
                    generated_at,
                    wiki_commit,
                    generator_version,
                    topic_terms_json,
                    query_families_json,
                    source_refs_json,
                    embedding_refs_json,
                    academic_track_json,
                    startup_track_json,
                    eligibility_refs_json,
                    negative_filters_json
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile.profile_id,
                    profile.generated_at,
                    profile.wiki_commit,
                    profile.generator_version,
                    columns["topic_terms_json"],
                    columns["query_families_json"],
                    columns["source_refs_json"],
                    columns["embedding_refs_json"],
                    columns["academic_track_json"],
                    columns["startup_track_json"],
                    columns["eligibility_refs_json"],
                    columns["negative_filters_json"],
                ),
            )
        return profile.profile_id

    def exists(self) -> bool:
        with connect(self.paths) as connection:
            row = connection.execute("select 1 from research_profiles limit 1").fetchone()
        return row is not None

    def get_by_id(self, profile_id: str) -> ResearchProfile:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select
                    profile_id,
                    generated_at,
                    wiki_commit,
                    generator_version,
                    topic_terms_json,
                    query_families_json,
                    source_refs_json,
                    embedding_refs_json,
                    academic_track_json,
                    startup_track_json,
                    eligibility_refs_json,
                    negative_filters_json
                from research_profiles
                where profile_id = ?
                """,
                (profile_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"research profile not found: {profile_id}")
        return profile_from_row(row)

    def get_latest(self) -> ResearchProfile:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select
                    profile_id,
                    generated_at,
                    wiki_commit,
                    generator_version,
                    topic_terms_json,
                    query_families_json,
                    source_refs_json,
                    embedding_refs_json,
                    academic_track_json,
                    startup_track_json,
                    eligibility_refs_json,
                    negative_filters_json
                from research_profiles
                order by generated_at desc, profile_id desc
                limit 1
                """
            ).fetchone()
        if row is None:
            raise ProfileNotFoundError("no research profile found")
        return profile_from_row(row)
