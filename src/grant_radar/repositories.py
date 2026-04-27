from grant_radar.config import AppPaths
from grant_radar.db import connect
from grant_radar.models import EligibilityRule, RawRecord, ResearchProfile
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
