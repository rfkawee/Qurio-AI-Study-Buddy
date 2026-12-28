import pytest
from app.config import settings


@pytest.fixture(autouse=True)
def local_dev_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    """Default tes: mode development tanpa Supabase, terlepas dari isi .env pengembang."""
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "SUPABASE_URL", "")
    monkeypatch.setattr(settings, "SUPABASE_ANON_KEY", "")
