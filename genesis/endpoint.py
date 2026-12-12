from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator


class Endpoint(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    url: str = Field(default="", max_length=300)

    @field_validator("url")
    @classmethod
    def loopback(cls, url):
        if not url:
            return ""
        u = urlsplit(url)
        if (
            u.scheme != "http"
            or u.hostname not in ("127.0.0.1", "::1")
            or not u.port
            or u.username is not None
            or u.query
            or u.fragment
            or "\\" in url
            or "%" in url
            or not u.path.rstrip("/").endswith("/v1")
        ):
            raise ValueError("Use a loopback HTTP base URL with port and /v1")
        return url.rstrip("/")

    def models(self):
        if not self.url:
            return ["offline-v1"]
        with httpx.Client(trust_env=False, timeout=5) as client:
            data = client.get(self.url + "/models").raise_for_status().json()["data"]
            return [
                item["id"]
                for item in data
                if isinstance(item.get("id"), str) and item["id"] != "offline-v1"
            ]
