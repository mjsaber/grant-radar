from datetime import datetime


def validate_utc_timestamp(value: str) -> None:
    if len(value) < 20 or value[10] != "T" or not value.endswith("Z"):
        raise ValueError(
            f"timestamp must be ISO-8601 UTC with a T separator and Z suffix: {value}"
        )
    try:
        datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as error:
        raise ValueError(f"timestamp must be valid ISO-8601 UTC: {value}") from error
