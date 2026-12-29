"""Application configuration via environment variables."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    log_level: str = "INFO"
    log_format: str = "json"
    host: str = "0.0.0.0"
    port: int = 8000

    browser_origin: str = ""
    browser_csrf_secret: SecretStr = SecretStr("")
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: SecretStr = SecretStr("")
    oidc_allowed_emails: list[str] = []

    # Fernet key that encrypts service connection secrets (the Spotify client
    # secret and refresh token) at rest. Generate with
    # `uv run python -c "from cryptography.fernet import Fernet;
    # print(Fernet.generate_key().decode())"`. Without it, Spotify cannot connect.
    connection_secret_key: SecretStr = SecretStr("")
    spotify_accounts_url: str = "https://accounts.spotify.com"
    spotify_api_url: str = "https://api.spotify.com/v1"

    # Open music databases (services/sources.py): MusicBrainz, ListenBrainz and
    # Wikidata need no key, but their terms require a User-Agent with a contact.
    sources_user_agent: str = (
        "Palinsesto/0.1.0 ( https://github.com/mattjmcnaughton/palinsesto )"
    )
    musicbrainz_url: str = "https://musicbrainz.org/ws/2"
    listenbrainz_url: str = "https://labs.api.listenbrainz.org"
    listenbrainz_api_url: str = "https://api.listenbrainz.org"
    wikidata_sparql_url: str = "https://query.wikidata.org/sparql"
    wikidata_api_url: str = "https://www.wikidata.org/w/api.php"

    # Background jobs (services/jobs.py). A step must finish well inside its lease.
    job_concurrent_steps: int = 2
    job_step_timeout: float = 240
    job_stale_after: float = 600
    # How long the runner waits to try again after a pass that failed.
    job_poll_interval: float = 30
    # The Maestro (built-in agent). Each User's turns run on their own
    # OpenRouter key, which the operator provisions with a spend limit
    # (python -m palinsesto.model_keys) using the management key below. There
    # is no shared key. `stub` is a deterministic test model for local work.
    producer_model: str = "openai/gpt-6-luna"
    openrouter_api_url: str = "https://openrouter.ai/api/v1"
    openrouter_management_key: SecretStr = SecretStr("")
    # Web search and page fetch through OpenRouter's Exa engine. Off by default:
    # OpenRouter's zero-data-retention routing covers the model, not Exa, which
    # keeps its own retention. Production turns it on (Matt approved).
    producer_web_tools: bool = False
    producer_daily_messages: int = 200
    producer_reply_timeout: int = 90

    # Where the public profile pages are written; served from disk alone.
    public_profile_dir: str = "public-profiles"
    # Request access: emails wait in this file until the database is awake, and
    # at most this many new ones an hour are accepted, from everyone.
    access_request_inbox: str = "access-requests.jsonl"
    access_requests_per_hour: int = 100

    database_url: str = (
        "postgresql+asyncpg://postgres:postgres@127.0.0.1:5433/palinsesto"
    )

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
