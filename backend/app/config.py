from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    database_url: str = "sqlite:///./krikbuzz.db"
    secret_key: str = "CHANGE_ME_BEFORE_DEPLOYMENT"
    token_expiry_minutes: int = 60 * 24 * 7
    simulator_interval_seconds: float = 3.0
    ai_provider: str = "none"
    gemini_api_key: str = ""
    groq_api_key: str = ""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
