"""One signing key per single-worker map, independent of machine access."""
import ipaddress
import secrets
import time

from itsdangerous import BadData, URLSafeTimedSerializer

COOKIE = "meshmap_session"
TTL = 900
_signer = URLSafeTimedSerializer(secrets.token_bytes(32), salt="map-browser-v1")


def origin(conn):
  # Public DNS is HTTPS even behind an HTTP ingress. Direct loopback,
  # single-label hosts and private addresses also support local HTTP.
  host = conn.url.hostname or ""
  try:
    local = ipaddress.ip_address(host).is_private
  except ValueError:
    local = "." not in host or host.endswith((".local", ".localhost"))
  secure = conn.url.scheme in ("https", "wss") or not local
  scheme = "https" if secure else "http"
  return f"{scheme}://{conn.headers['host'].lower()}"


def issue(conn, response, path):
  site = origin(conn)
  value = _signer.dumps([site, path, secrets.token_urlsafe(24)])
  response.set_cookie(
    COOKIE, value, max_age=TTL, path=path, httponly=True,
    secure=site.startswith("https:"), samesite="lax",
  )
  return response


def remaining(conn, path):
  value = conn.cookies.get(COOKIE, "")
  if not value or not value.isascii():
    return 0
  try:
    data, issued = _signer.loads(value, max_age=TTL, return_timestamp=True)
  except (BadData, ValueError, OverflowError):
    return 0
  if data[:2] != [origin(conn), path]:
    return 0
  return max(0, issued.timestamp() + TTL - time.time())
