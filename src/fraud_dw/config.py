import os
from dataclasses import dataclass, field

MIN_KEY_LENGTH = 32


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    card_hash_key: bytes = field(repr=False)
    max_reject_ratio: float = 0.05

    @classmethod
    def from_env(cls) -> "Settings":
        url = os.environ.get("DATABASE_URL", "")
        key = os.environ.get("CARD_HASH_KEY", "")
        raw_ratio = os.environ.get("MAX_REJECT_RATIO", "0.05")
        if not url:
            raise ConfigError("DATABASE_URL is required")
        if len(key) < MIN_KEY_LENGTH:
            raise ConfigError(f"CARD_HASH_KEY must have at least {MIN_KEY_LENGTH} characters")
        try:
            ratio = float(raw_ratio)
        except ValueError:
            ratio = -1
        if not 0 <= ratio <= 1:
            raise ConfigError("MAX_REJECT_RATIO must be a number between 0 and 1")
        return cls(url, key.encode(), ratio)
