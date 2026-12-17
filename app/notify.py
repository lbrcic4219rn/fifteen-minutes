"""Minimal ntfy client: publishes a JSON message to the configured server and topic."""

import json
import logging
from dataclasses import dataclass, field

import httpx

from app.config import Settings

log = logging.getLogger(__name__)

MAX_ACTIONS = 3  # ntfy limit


@dataclass(frozen=True)
class HttpAction:
    """A notification button that makes the phone POST JSON to `url` when tapped."""

    label: str
    url: str
    body: dict

    def to_ntfy(self) -> dict:
        return {
            "action": "http",
            "label": self.label,
            "url": self.url,
            "method": "POST",
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(self.body),
            "clear": True,  # dismiss the notification after a successful tap
        }


@dataclass(frozen=True)
class Message:
    title: str
    message: str
    click: str | None = None
    tags: list[str] = field(default_factory=list)
    actions: list[HttpAction] = field(default_factory=list)


def ntfy_payload(msg: Message, topic: str) -> dict:
    payload: dict = {"topic": topic, "title": msg.title, "message": msg.message}
    if msg.click:
        payload["click"] = msg.click
    if msg.tags:
        payload["tags"] = msg.tags
    if msg.actions:
        payload["actions"] = [a.to_ntfy() for a in msg.actions[:MAX_ACTIONS]]
    return payload


def publish(msg: Message, settings: Settings, client: httpx.Client | None = None) -> None:
    """POST the message to ntfy. Raises httpx.HTTPError on failure."""
    headers = {}
    if settings.ntfy_token:
        headers["Authorization"] = f"Bearer {settings.ntfy_token}"
    payload = ntfy_payload(msg, settings.ntfy_topic)
    own_client = client is None
    client = client or httpx.Client(timeout=10)
    try:
        resp = client.post(settings.ntfy_url.rstrip("/") + "/", json=payload, headers=headers)
        resp.raise_for_status()
    finally:
        if own_client:
            client.close()
