from grant_radar.config import AppPaths
from grant_radar.db import connect
from grant_radar.models import EligibilityRule, RawRecord


class RawRecordRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert(self, record: RawRecord) -> int:
        with connect(self.paths) as connection:
            connection.execute(
                """
                insert or ignore into raw_records (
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
                on conflict(rule_id, rule_version) do update set
                    track = excluded.track,
                    condition = excluded.condition,
                    outcome = excluded.outcome,
                    severity = excluded.severity,
                    official_policy_url = excluded.official_policy_url,
                    manual_confirmation_required = excluded.manual_confirmation_required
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
