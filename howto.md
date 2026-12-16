# How-To: MQTT Broker + Live Map

[README](./README.md) · [Configuration and API reference](./docs.md) · [Release history](./VERSIONS.md)

## Start here

To use an existing broker, start with the [prebuilt-image quick start](./README.md#run-the-prebuilt-docker-image). You do not need to deploy your own broker or clone the source to use that image.

This guide includes optional broker setup and more detailed map configuration. Its broker examples describe a separate project; consult that project's current documentation before installing it. Commands and paths below are examples, not verified host settings.

- [Optional broker setup](#1-mqtt-broker-meshcore-mqtt-broker)
- [Map configuration](#2-configure-the-live-map)
- [Source build](#3-run-the-map)
- [Prebuilt image](#3b-use-the-prebuilt-docker-image-instead)
- [Verify data flow](#4-verify-data-flow)
- [Updates and backups](#updates-and-backups)

Useful UI defaults in the live map `.env`:
- `HEAT_DEFAULT_ON=true|false` sets the default Heat toggle state for first load.
- `NODE_MARKER_RADIUS=<pixels>` sets the default node marker size before browser overrides.

## 1) MQTT broker (meshcore-mqtt-broker)

Use the broker repo from Michael Hart.

Install dependencies:

```bash
apt install git curl npm
```

Clone the repo:

```bash
git clone https://github.com/michaelhart/meshcore-mqtt-broker
cd meshcore-mqtt-broker
```

Create the data folder:

```bash
mkdir data
```

Create your `.env`:

```bash
cp .env.example .env
```

Edit `.env` and update the database path (use an absolute path that matches your checkout). While you are there, fill out the rest of the `.env` to your liking, and make sure `AUTH_EXPECTED_AUDIENCE` is set to the hostname of your MQTT server:

```bash
# Abuse Detection - Persistence
ABUSE_PERSISTENCE_PATH=/home/user/meshcore-mqtt-broker/data/abuse-detection.db
```

For the live map, the easiest broker auth setup is a dedicated read-only
subscriber account. Add at least one `SUBSCRIBER_N` entry to the broker
`.env`:

```bash
# Format: SUBSCRIBER_N=username:password:role
# Role 1 = admin (includes /internal + $SYS)
# Role 2 = full_access (recommended for most maps)
# Role 3 = limited (filtered payload fields)
SUBSCRIBER_1=meshmap:change-this-password:2
```

Recommended role:
- Use role `2` for most live maps.
- Use role `1` only if you explicitly want `/internal` topics or admin-only
  broker visibility.

Important:
- The live map does **not** generate MeshCore signed auth tokens on its own.
- Do **not** put a node-style username like `v1_<PUBLIC_KEY>` in the map
  unless you are also handling JWT token generation and rotation elsewhere.
- For normal map deployments against `meshcore-mqtt-broker`, use a
  `SUBSCRIBER_N` username/password pair instead.

Build and run:

```bash
npm install
npm run build
npm start
```

---

### Run it as a systemd service (optional)

Create `/etc/systemd/system/meshcore-mqtt.service`:

```bash
[Unit]
Description=MeshCore MQTT Broker
After=network.target

[Service]
Type=simple
User=user
WorkingDirectory=/home/user/meshcore-mqtt-broker

# Start the broker with node + tsx directly
ExecStart=/home/user/.nvm/versions/node/v22.21.1/bin/node /home/user/meshcore-mqtt-broker/node_modules/.bin/tsx src/server.ts

Restart=always
RestartSec=5
Environment=NODE_ENV=production

# Optional logging to files (you can drop these if you prefer journalctl only)
StandardOutput=append:/var/log/meshcore-mqtt.log
StandardError=append:/var/log/meshcore-mqtt-error.log

[Install]
WantedBy=multi-user.target
```

Enable and start:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now meshcore-mqtt
```

---

### Cloudflare Tunnel for MQTT over TLS (optional)

Follow the broker docs for Cloudflare Tunnel setup:

https://github.com/michaelhart/meshcore-mqtt-broker/blob/main/docs/cloudflare-tunnels.md

Note: You can run plain TCP on port 1883, but using a tunnel (or another TLS front) avoids exposing the port on the host. If you do use TCP, make sure you lock it down.

## 2) Configure the live map

Clone the repo and enter it:

```bash
git clone https://github.com/yellowcooln/meshcore-mqtt-live-map
cd meshcore-mqtt-live-map
```

Copy `.env.example` to `.env` and update MQTT settings to match your broker. The following example uses TLS over WebSockets; TCP is also supported:

```env
MQTT_HOST=your-mqtt-host
MQTT_PORT=443
MQTT_USERNAME=meshmap
MQTT_PASSWORD=change-this-password
MQTT_TRANSPORT=websockets
MQTT_WS_PATH=/
MQTT_TLS=true
# Comma-separated list supported, e.g. meshcore/BOS/#,meshcore/CON/#
MQTT_TOPIC=meshcore/#

# Optional: if you publish the map under a subpath such as
# https://example.com/livemap/, set:
# APP_BASE_PATH=/livemap

# MQTT online presence tuning (v1.5+)
MQTT_ONLINE_SECONDS=300
MQTT_ONLINE_STATUS_TTL_SECONDS=300
MQTT_ONLINE_INTERNAL_TTL_SECONDS=300
MQTT_ACTIVITY_PACKETS_TTL_SECONDS=300
MQTT_STATUS_OFFLINE_VALUES=offline,disconnected
```

Those `MQTT_USERNAME` / `MQTT_PASSWORD` values should match the subscriber
account you created in the broker `.env`, for example:

```env
SUBSCRIBER_1=meshmap:change-this-password:2
```

Authentication summary:
- `meshcore-mqtt-broker` supports signed MeshCore node auth for publishers.
- This live map is normally a read-only subscriber, so it should use a broker
  subscriber account instead.
- If you use subscriber role `3`, some metadata fields are filtered out.
  Role `2` is the recommended default for maps.

### Site icon and link previews

Set `SITE_ICON` once in the map's `.env` to brand the map, browser tab,
verification page, installed app and ordinary chat previews:

```env
SITE_ICON=https://example.com/mesh.png
SITE_OG_IMAGE=
```

Use a public image URL or an app path such as `/static/logo.png`. The app
adds `APP_BASE_PATH` to local paths, so leave the prefix out. For a local
logo, supply `backend/static/logo.png` in a source build or mount a PNG at
`/app/static/logo.png` in Docker. Without a custom logo the map serves the
bundled radio icon. Recreate the service after changing `.env` or mounts
(`docker compose up -d --force-recreate meshmap`).

Set `SITE_OG_IMAGE` only if you want a different banner for link previews.
A visible node or shared location still gets a generated map. If a proxy
serves its own cards, update its branding separately. Chat clients can
cache older previews.

<a id="get-and-configure-a-carto-api-key-for-dark-mode"></a>

### Optional CARTO key for satellite labels and dark previews

The browser's Dark map uses OpenFreeMap and does not require a CARTO key.
`CARTO_BASEMAP_KEY` remains optional for the CARTO label overlay on Satellite
and for server-generated dark social preview tiles. Without it, Satellite still
shows EOX Sentinel-2 imagery without labels and dark previews fall back to
OpenStreetMap.

To enable those optional CARTO surfaces:

1. Request a project key from
   [CARTO's basemap key form](https://carto.com/basemaps/apikey/) and register
   every deployment hostname, including `localhost` when needed for development.
2. Review the
   [CARTO Basemaps Terms](https://carto.com/legal/basemap-terms/) and retain the
   required CARTO and OpenStreetMap attribution.
3. Put the key in the deployment's untracked `.env`:

   ```env
   CARTO_BASEMAP_KEY=your-carto-key
   ```

4. With the intended image already built or pulled, recreate the service so it receives the new environment:

   ```bash
   docker compose up -d --no-build --pull never --force-recreate meshmap
   ```

5. Verify Satellite labels and a shared `lat`/`lon`/`zoom` URL's generated dark
   preview. The normal Dark map should work with or without the key.

Keep the key per-project and out of Git. CARTO's documented browser integration
places it in satellite-label request URLs, so it is not a private server secret
and must not be reused for unrelated projects.

Presence behavior:
- `/status` + `/internal` determine whether a node is shown as **MQTT online**.
- `/packets` is tracked as feed activity and does not, by itself, mark a node online.
- The legend `MQTT online` row has an **Only** button for a temporary
  MQTT-online-only view. It is not saved to browser storage and is not included
  in share links.

Optional coordinate overrides (for fixed node placement):

```env
DEVICE_COORDS_FILE=/data/device_coords.json
```

Optional neighbor override controls (manual + auto):

```env
NEIGHBOR_OVERRIDES_FILE=/data/neighbor_overrides.json
AUTO_NEIGHBOR_OVERRIDES_ENABLED=false
AUTO_NEIGHBOR_OVERRIDES_FILE=/data/neighbor_overrides.auto.json
AUTO_NEIGHBOR_ACTIVE_DAYS=7
AUTO_NEIGHBOR_MIN_EDGE_COUNT=3
AUTO_NEIGHBOR_REFRESH_SECONDS=60
```

Optional channel secrets file (for decrypting sender names from supported group-text packets):

```env
CHANNEL_SECRETS_FILE=/data/channel_secrets.json
```

Copy `channel_secrets.example.json` to your chosen path and keep only the channels you want to ship.

Optional automatic backups:

```env
BACKUP_ENABLED=true
BACKUP_INTERVAL_SECONDS=43200
BACKUP_DIR=/backup
BACKUP_RETENTION_DAYS=7
```

Notes:
- backups are written as timestamped `.tar.gz` archives like `meshmap-backup-2026-03-28T21-15-00.tar.gz`
- only files that currently exist are included
- the default compose setup mounts `./backup:/backup`
- live state stays under `/data`; backups stay under `/backup`

### Beacon and CoreScope links

Analyzer integration is display/navigation only: it does not change MQTT
ingest, node retention, route resolution, or history. Both integrations are
optional and `BEACON_URL` defaults to blank. To select Beacon, set the public
web URL in the deployment's `.env`:

```env
BEACON_URL=https://beacon.example.org/
# Optional server-only API base; normally leave blank.
BEACON_API_URL=
```

Use an absolute `http://` or `https://` URL without credentials or a fragment.
Trailing slashes are accepted. A deployment subpath is preserved. Quote values
containing query parameters, for example
`BEACON_URL="https://beacon.example.org/?iata=BOS"`, to retain region context.
Use the uppercase environment names exactly as shown.

- Packet hashes in Route Details open `?tab=Packets&hash=<hash>&analyze=1`.
- Hop names use the full public key to resolve Beacon's instance-local UUID,
  then open `?tab=Nodes&node=<uuid>`. No prefix/name guessing is used.
- The map makes one read-only lookup only when a hop link is opened, not during
  packet processing or map loading. Lookups have a five-second total deadline,
  a 64 KiB response limit, and four concurrent slots per process.
- By default, lookup uses the public base path plus `/api/v1`, without the
  public URL's query. If an edge challenge blocks server-side requests, set
  `BEACON_API_URL` to an operator-controlled reachable API base, such as
  `http://beacon.internal:8080/api/v1`. This address stays server-side; the
  visitor is still redirected to `BEACON_URL`. Do not disable site protection.
- Lookup requests do not forward map cookies or authentication headers and do
  not follow upstream redirects. An unavailable API or missing node returns
  an explicit error instead of linking to another node.
- The node-navigation endpoint uses the map's browser Turnstile session when
  protection is enabled. This does not alter protected API-token rules.
- With both providers configured, valid Beacon links take precedence over
  CoreScope. A nonblank legacy `PACKET_ANALYZER_URL` still overrides packet
  links only. Clearing `BEACON_URL` retains the existing CoreScope behavior.

After changing `.env`, rebuild if using a source checkout, then recreate the
service so the new environment is loaded:

```sh
# Source installations only:
docker compose build meshmap
# Source or prebuilt-image installations:
docker compose up -d --no-build --pull never --force-recreate meshmap
```

Node popups now copy only the current map origin/path and
`?node=<full-public-key>`. The target is focused when its data arrives, using
the recipient's own view preferences. A hidden target role is revealed for
that visit without rewriting saved role filters. The separate Share button
still includes view coordinates, zoom, layers, filters, and toggles. Existing
long links and supported node-query aliases remain accepted.

When checking a compact link in chat, verify both the title and the actual
`/preview.png?node=…` image. The map server uses the node’s reported position,
not the sender’s viewport. If a proxy generates social cards, configure it to
request only the preview, never the map token or the full snapshot. A cached
chat preview may outlive the device or keep showing its previous position.

Other optional analyzer and map controls:

```env
PACKET_ANALYZER_URL=
CORESCOPE_URL=https://analyzer.newenglandme.sh
QR_CODE_BUTTON_ENABLED=false
PEERS_DEFAULT_LIMIT=8
PEERS_DEFAULT_OPEN=false
MAP_BOUNDARY_MODE=radius
MAP_BOUNDARY_FILE=/data/map_boundary.json
MAP_BOUNDARY_SHOW=false
LOS_CURVATURE_ENABLED=true
LOS_CURVATURE_FACTOR=1.333333
ROUTE_ALLOW_AMBIGUOUS_ONE_BYTE_FALLBACK=false
```

The Peers panel uses the selected node as the title, keeps the `24h window`
label under that title, and shows Rx/Tx packet totals plus peer counts in the
Incoming/Outgoing headings.

LOS note:
- The live map LOS tool now includes Earth curvature by default.
- Leave `LOS_CURVATURE_ENABLED` unset to keep the default `true`.
- Leave `LOS_CURVATURE_FACTOR` unset to keep the default `1.333333`.
- LOS pins can be added from the map or entered directly by latitude/longitude in the LOS panel, with height stored per pin above ground level.

Optional polygon boundary mode:
```env
MAP_BOUNDARY_MODE=polygon
MAP_BOUNDARY_FILE=/data/map_boundary.json
MAP_BOUNDARY_SHOW=true
```

Boundary files:
- Use `map_boundary.example.json` as the schema reference.
- Open `tools/map-boundary-builder.html` directly in a browser, or use the hosted copy at [https://yellowcooln.com/map-boundary-builder/](https://yellowcooln.com/map-boundary-builder/), to click out a polygon and export `map_boundary.json`.

Optional: enable the coverage layer by setting `COVERAGE_API_URL` (the Coverage button hides itself when blank):

```env
COVERAGE_API_URL=https://coverage.example.com
# Keys, sync, cache and quota settings are MeshMapper-only.
# Legacy maps still use COVERAGE_MAX_AGE_DAYS for individual samples.
# Optional for MeshMapper coverage.php requests
COVERAGE_API_KEY=
# Observation window: default 30 days; 0 disables the app's age limit.
COVERAGE_MAX_AGE_DAYS=30
# MeshMapper only: fallback cooldown after HTTP 429 if the API does not report resets_in_hours
COVERAGE_RATE_LIMIT_COOLDOWN_SECONDS=3600
# MeshMapper only: local file used to serve cached coverage to users
COVERAGE_CACHE_FILE=/data/coverage_cache.json
# MeshMapper only: server-side refresh interval; default hourly
COVERAGE_SYNC_INTERVAL_SECONDS=3600
#
# Routing note: on large meshes, ambiguous 1-byte prefixes are handled
# conservatively by default. If your network lost routes after v1.7.0 and you
# need the older behavior back, set:
# ROUTE_ALLOW_AMBIGUOUS_ONE_BYTE_FALLBACK=true
# That restores the legacy closest/time-based fallback for colliding 1-byte
# prefixes.
#
# MeshMapper uses the documented domain:
# COVERAGE_API_URL=https://meshmapper.net
WEATHER_RADAR_COUNTRY_BOUNDS_ENABLED=true
# Optional override. Default is /weather/radar/country-bounds on this app.
# This is an HTTP URL path, not a filesystem directory.
WEATHER_RADAR_COUNTRY_LOOKUP_URL=/weather/radar/country-bounds
WEATHER_WIND_ENABLED=true
WEATHER_WIND_API_URL=https://api.open-meteo.com/v1/forecast
WEATHER_WIND_GRID_SIZE=3
WEATHER_WIND_REFRESH_SECONDS=180
```

### Coverage observation windows

For MeshMapper, use `COVERAGE_API_URL=https://meshmapper.net` and a
single-region or multiregion **group** integration key. A positive
`COVERAGE_MAX_AGE_DAYS` is applied upstream before grid aggregation: whole-day
windows use `f_days`; fractional days use `f_dstart` in Unix milliseconds.
Existing URL filters remain constraints; an explicit start is only tightened,
never widened. NaN and infinite age values are rejected.

`COVERAGE_API_KEYS=first_region_key,second_region_key` fetches independent keys
and merges their results. This is not the same as MeshMapper's multi-region
**key** scope, which rejects all `f_*` filters. If that scope is configured
with a positive age limit, `/coverage` returns `503` with
`coverage_filters_not_supported` when no valid snapshot exists. With usable
filtered data, it continues serving that data and reports
`X-Coverage-Warning: coverage_filters_not_supported`; sync logs identify the
affected key by position, not its secret value. Use region/group keys for
windowed coverage. Choose `COVERAGE_MAX_AGE_DAYS=0` and remove URL filters only
when all-time coverage is explicitly wanted; there is no automatic fallback.

Snapshots describe the observation window at each key's last successful sync.
The cache binds data to the age setting, source URL and configured keys, and
retains valid per-key snapshots during partial failures. Old unversioned or
different-configuration data cannot be reused; key quota/cooldown state is
preserved. During upgrade or after a settings change, coverage can return
`503 coverage_cache_empty` until a successful sync, or `429` while the key is
still rate-limited. Do not delete cooldown state to force requests.

The default refresh is hourly. MeshMapper recommends polling no more often
than every 15 minutes; filtered calls rebuild grids and consume API quota.
The legacy provider retains its existing local per-sample age filtering.
Recreate the service after env changes, using your normal Compose files. For
the standard stack:

```sh
docker compose up -d --force-recreate meshmap
```

Reload an already open map page after a successful sync to request the updated
overlay.

See the [MeshMapper Coverage API](https://github.com/MeshMapper/MeshMapper_Wiki/blob/main/docs/coverage-api.md)
for filters, key scopes and limits.

### Weather (radar and wind)

To limit radar tiles to the bounding box for the country at the map center,
set `WEATHER_RADAR_COUNTRY_BOUNDS_ENABLED=true` and keep the default lookup
URL. Existing installations with this option enabled need no configuration
changes. Country codes ship with the map; no provider account or API key is
required. If the online location or boundary lookup fails, radar still
loads without clipping. Wind is independent of this setting.

```env
# Master radar feature flag.
WEATHER_RADAR_ENABLED=true
# Keep radar clipped to the active country bounds around map center.
WEATHER_RADAR_COUNTRY_BOUNDS_ENABLED=true
# Keep default unless you run your own lookup endpoint.
WEATHER_RADAR_COUNTRY_LOOKUP_URL=/weather/radar/country-bounds

# Enable/disable wind overlay in the Weather panel.
WEATHER_WIND_ENABLED=true
# Open-Meteo compatible wind API endpoint.
WEATHER_WIND_API_URL=https://api.open-meteo.com/v1/forecast
# Wind sampling density (1-5): higher = more arrows + more API load.
WEATHER_WIND_GRID_SIZE=3
# Wind refresh interval in seconds (minimum 30).
WEATHER_WIND_REFRESH_SECONDS=180
```

If both `WEATHER_RADAR_ENABLED=false` and `WEATHER_WIND_ENABLED=false`, the Weather button is hidden.

If you are using plain TCP MQTT, set:

```env
MQTT_TRANSPORT=tcp
MQTT_TLS=false
MQTT_PORT=1883
```

## 3) Run the map

Background (detached):

```bash
docker compose up -d --build
```

Foreground (watch logs):

```bash
docker compose up --build
```

Open the UI at `http://localhost:8080`.

## 3b) Use the prebuilt Docker image instead

If you do not want to clone the repo and build it yourself, use:

```text
yellowcooln/meshcore-mqtt-live-map:latest
```

Deployment examples in this repo:
- `deploy/docker-compose.image.yaml`
- `deploy/swarm-stack.yaml`
- `deploy/kubernetes-meshmap.yaml`

For Docker Compose / Portainer, the image-based service definition is:

```yaml
services:
  meshmap:
    image: yellowcooln/meshcore-mqtt-live-map:latest
    ports:
      - "8080:8080"
    env_file:
      - .env
    restart: unless-stopped
    volumes:
      - ./data:/data
      - ./backup:/backup
```

## 4) Verify data flow

- `/snapshot` should show devices once adverts arrive.
- `/stats` shows ingest totals.

Example:

```bash
curl -s http://localhost:8080/stats | jq
```

Notes:
- The map only places nodes once it decodes adverts that include a valid location.
- If no nodes appear, verify the MQTT topic and that the broker is sending `/packets` data with raw hex payloads.

In production mode, protected data endpoints require `PROD_TOKEN`; a Turnstile browser cookie is not enough. See [production access](./docs.md#production-token). Check logs with `docker compose logs --tail=100 -f meshmap`; `meshmap-live` is the default container name, not the Compose service name.

## Updates and backups

Preserve `.env`, data, backup archives, Compose overrides, and custom assets. Compare new template settings with your configuration instead of overwriting it. For a consistent manual state copy, stop only this service while taking the copy, then start it again.

For published-image installs:

```bash
docker compose pull meshmap
docker compose up -d --no-build --pull never --force-recreate meshmap
```

For source builds, select the intended revision while preserving local configuration, run `docker compose build meshmap`, then use the same recreate command. A plain `docker compose restart` does not reload Compose env-file values.

Do not bind-mount a copied `app.py` over `/app/app.py`: it masks new image fixes. Reconcile any existing whole-file overrides before upgrading. The Compose healthcheck marks MQTT/broadcaster failures unhealthy, but Compose does not restart unhealthy containers automatically.

Optional automatic archives are disabled in the template. To enable them, use `BACKUP_ENABLED=true`, keep `/backup` mounted, and configure interval/retention in `.env`. Verify archives separately from a full application restore. See [configuration reference](./docs.md#configuration-reference).
