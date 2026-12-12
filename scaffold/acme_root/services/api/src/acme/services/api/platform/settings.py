"""The platform's API settings, a section of their own that `ApiSettings`
takes in under its prefix and its file: the key a live-read handle is
signed with, and the origin a session's port is served under."""

from urllib.parse import urlsplit

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class PlatformApiSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ACME_", env_file=".env", extra="ignore")

    # The key a live-read handle is signed with, the same in every API
    # process, so any of them reads a handle another issued: at least 32
    # characters, a process credential injected at start like the edge
    # secret. No default: a process without it refuses every live read, and
    # says so.
    live_read_key: SecretStr | None = None

    @field_validator("live_read_key")
    @classmethod
    def a_live_read_key_is_long_enough(cls, value: SecretStr | None) -> SecretStr | None:
        """A short key is guessed: a process with one refuses to start."""
        if value is not None and len(value.get_secret_value()) < 32:
            raise ValueError("live_read_key is shorter than 32 characters")
        return value

    # The origin each session's port is served under: the session's id is
    # one label before its host name, so `https://api.example.com` serves a
    # session's port at `https://<session id>.api.example.com`, a host name
    # the deployment's wildcard record and certificate take. None mints no
    # handle to a port, and says so.
    port_origin: str | None = None

    @field_validator("port_origin")
    @classmethod
    def a_port_origin_is_an_origin(cls, value: str | None) -> str | None:
        """An origin alone: a scheme of the web, a host, and no path,
        credential, query, or fragment."""
        if value is None:
            return None
        parts = urlsplit(value)
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or "@" in parts.netloc
            or parts.path not in ("", "/")
            or parts.query
            or parts.fragment
        ):
            raise ValueError(f"port_origin {value} is no origin: a scheme and a host alone")
        return value
