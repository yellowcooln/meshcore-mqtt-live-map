"""Resolve map public keys to Beacon's instance-local node UUIDs on click."""

import asyncio
import json
import re
from threading import BoundedSemaphore
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID

import httpx
from fastapi import HTTPException


_LOOKUP_SLOTS = BoundedSemaphore(4)
_LOOKUP_TIMEOUT = 5.0
_MAX_LOOKUP_BYTES = 64 * 1024


def _base_url(value, allow_query=False):
  try:
    parts = urlsplit(value.strip())
    if (
      parts.scheme not in ("http", "https") or not parts.hostname or
      parts.username is not None or parts.password is not None or
      parts.fragment or (parts.query and not allow_query)
    ):
      raise ValueError("invalid base URL")
    # Validate the port even though urlsplit does not need it for parsing.
    _ = parts.port
    return parts._replace(path=parts.path.rstrip("/"))
  except ValueError:
    raise HTTPException(503, "beacon_url_not_configured") from None


async def resolve_node_url(public_key, beacon_url, beacon_api_url=""):
  """One bounded exact-key lookup; no caller-selected host or credentials."""
  if not re.fullmatch(r"[0-9a-fA-F]{64}", public_key):
    raise HTTPException(400, "invalid_public_key")
  public_base = _base_url(beacon_url, allow_query=True)
  api_base = _base_url(beacon_api_url) if beacon_api_url else (
    public_base._replace(
      path=public_base.path + "/api/v1", query="", fragment="")
  )
  if not _LOOKUP_SLOTS.acquire(blocking=False):
    raise HTTPException(503, "beacon_lookup_busy")
  try:
    async with asyncio.timeout(_LOOKUP_TIMEOUT):
      async with httpx.AsyncClient(
        timeout=_LOOKUP_TIMEOUT, follow_redirects=False, trust_env=False
      ) as client:
        async with client.stream(
          "GET", api_base.geturl() + "/nodes",
          params={"pubkey": public_key.lower(), "limit": 1},
          headers={"Accept": "application/json"},
        ) as response:
          if response.status_code != 200:
            raise HTTPException(502, "beacon_lookup_unavailable")
          body = bytearray()
          async for chunk in response.aiter_bytes():
            if len(body) + len(chunk) > _MAX_LOOKUP_BYTES:
              raise HTTPException(502, "beacon_lookup_invalid_response")
            body.extend(chunk)
    page = json.loads(body)
  except (httpx.HTTPError, TimeoutError, ValueError):
    raise HTTPException(502, "beacon_lookup_unavailable") from None
  finally:
    _LOOKUP_SLOTS.release()

  items = page.get("items") if isinstance(page, dict) else None
  if not isinstance(items, list) or page.get("hasMore") is not False:
    raise HTTPException(502, "beacon_lookup_invalid_response")
  if not items:
    raise HTTPException(404, "beacon_node_not_found")
  node = items[0]
  if (
    len(items) != 1 or not isinstance(node, dict) or
    not isinstance(node.get("publicKey"), str) or
    node["publicKey"].lower() != public_key.lower()
  ):
    raise HTTPException(502, "beacon_lookup_invalid_response")
  try:
    node_id = str(UUID(node["id"]))
  except (ValueError, TypeError, KeyError, AttributeError):
    raise HTTPException(502, "beacon_lookup_invalid_response") from None

  # Preserve configured region context, not an old packet/panel selection.
  selection_params = {
    "tab", "node", "hash", "analyze", "observation", "path", "view",
    "observer", "observerId", "statsTab", "route", "routeIata",
  }
  query = [
    (key, value) for key, value in parse_qsl(
      public_base.query, keep_blank_values=True)
    if key not in selection_params
  ]
  query.extend([("tab", "Nodes"), ("node", node_id)])
  return urlunsplit(public_base._replace(
    path=public_base.path + "/", query=urlencode(query)))
