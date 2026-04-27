from grant_radar.config import AppPaths
from grant_radar.db import connect
from grant_radar.models import ScoreWeights


DEFAULT_SCORE_WEIGHTS = ScoreWeights(
    version_id="initial-2026-04-26",
    scientific_fit_weight=0.30,
    historical_precedent_weight=0.25,
    eligibility_mechanism_weight=0.20,
    strategic_value_weight=0.15,
    deadline_effort_weight=0.10,
)


def seed_default_score_weights(paths: AppPaths) -> None:
    with connect(paths) as connection:
        row = connection.execute(
            """
            select
                scientific_fit_weight,
                historical_precedent_weight,
                eligibility_mechanism_weight,
                strategic_value_weight,
                deadline_effort_weight,
                is_active
            from score_weight_versions
            where version_id = ?
            """,
            (DEFAULT_SCORE_WEIGHTS.version_id,),
        ).fetchone()

        expected = (
            DEFAULT_SCORE_WEIGHTS.scientific_fit_weight,
            DEFAULT_SCORE_WEIGHTS.historical_precedent_weight,
            DEFAULT_SCORE_WEIGHTS.eligibility_mechanism_weight,
            DEFAULT_SCORE_WEIGHTS.strategic_value_weight,
            DEFAULT_SCORE_WEIGHTS.deadline_effort_weight,
            1,
        )
        if row is not None:
            if tuple(row) != expected:
                raise ValueError(
                    "existing score weight version differs; create a new version_id"
                )
            return

        connection.execute(
            """
            insert into score_weight_versions (
                version_id,
                scientific_fit_weight,
                historical_precedent_weight,
                eligibility_mechanism_weight,
                strategic_value_weight,
                deadline_effort_weight,
                is_active
            ) values (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                DEFAULT_SCORE_WEIGHTS.version_id,
                DEFAULT_SCORE_WEIGHTS.scientific_fit_weight,
                DEFAULT_SCORE_WEIGHTS.historical_precedent_weight,
                DEFAULT_SCORE_WEIGHTS.eligibility_mechanism_weight,
                DEFAULT_SCORE_WEIGHTS.strategic_value_weight,
                DEFAULT_SCORE_WEIGHTS.deadline_effort_weight,
                1,
            ),
        )
