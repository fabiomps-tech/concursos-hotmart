"""Cliente opcional Bluesky (ATProto) via handle + app password."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import requests

from config import get_bluesky_app_password, get_bluesky_handle
from copywriter import build_bluesky_post

BSKY_API = "https://bsky.social/xrpc"


def post_course_to_bluesky(
    course: dict[str, Any],
    *,
    handle: str | None = None,
    app_password: str | None = None,
) -> dict[str, Any]:
    h = (handle if handle is not None else get_bluesky_handle()).strip()
    pw = (app_password if app_password is not None else get_bluesky_app_password()).strip()
    if not (h and pw):
        return {"status": "skipped", "reason": "Credenciais Bluesky não configuradas"}

    sess = requests.post(
        f"{BSKY_API}/com.atproto.server.createSession",
        json={"identifier": h, "password": pw},
        timeout=20,
    )
    sess.raise_for_status()
    session_data = sess.json()
    jwt = session_data["accessJwt"]
    did = session_data["did"]

    record = {
        "$type": "app.bsky.feed.post",
        "text": build_bluesky_post(course),
        "langs": ["pt"],
        "createdAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
    }
    resp = requests.post(
        f"{BSKY_API}/com.atproto.repo.createRecord",
        headers={"Authorization": f"Bearer {jwt}"},
        json={"repo": did, "collection": "app.bsky.feed.post", "record": record},
        timeout=20,
    )
    resp.raise_for_status()
    return {"status": "posted", "platform": "bluesky", "uri": resp.json().get("uri", "")}
