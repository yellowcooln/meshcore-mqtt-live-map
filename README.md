<h1 align="center">MeshCore Live Map</h1>

<p align="center">
  Watch your MeshCore network in real time.<br />
  Self-hosted nodes, routes, activity, and radio-planning tools powered by MQTT.
</p>

<p align="center">
  <a href="https://github.com/yellowcooln/meshcore-mqtt-live-map/releases"><img src="https://img.shields.io/github/v/release/yellowcooln/meshcore-mqtt-live-map?style=flat&amp;color=0f766e" alt="Latest release" /></a>
  <a href="https://github.com/yellowcooln/meshcore-mqtt-live-map/actions/workflows/tests.yml?query=branch%3Amain"><img src="https://img.shields.io/github/actions/workflow/status/yellowcooln/meshcore-mqtt-live-map/tests.yml?branch=main&amp;style=flat&amp;label=tests" alt="Tests on main" /></a>
  <a href="https://github.com/yellowcooln/meshcore-mqtt-live-map/actions/workflows/docker-publish.yml?query=branch%3Amain"><img src="https://img.shields.io/github/actions/workflow/status/yellowcooln/meshcore-mqtt-live-map/docker-publish.yml?branch=main&amp;style=flat&amp;label=docker%20build" alt="Docker build on main" /></a>
  <a href="https://hub.docker.com/r/yellowcooln/meshcore-mqtt-live-map"><img src="https://img.shields.io/docker/pulls/yellowcooln/meshcore-mqtt-live-map?style=flat&amp;logo=docker&amp;logoColor=white" alt="Docker pulls" /></a>
</p>

<p align="center">
  <a href="https://map.newenglandme.sh/">Live demo</a> &middot;
  <a href="#quick-start">Quick start</a> &middot;
  <a href="./docs.md">Documentation</a> &middot;
  <a href="#configuration">Configuration</a> &middot;
  <a href="./VERSIONS.md">Changelog</a> &middot;
  <a href="https://github.com/yellowcooln/meshcore-mqtt-live-map/issues">Report an issue</a>
</p>

![Live MeshCore map showing nodes and animated routes](./live-map-example.gif)

## Features

- Node popups show **Last reported uptime** from `stats.uptime_secs` or `stats.uptime` in seconds, independently of battery display. This is not a running clock.
- Set `BATTERYINFO=TRUE` in `.env` and recreate the map container to show MQTT battery voltage, optional `stats.battery_pct_est` (0–100, with `stats.battery_mv`) or a single-cell voltage estimate, and a recent trend in node popups. Use **Battery** beside **Labels** for optional marker badges, or **Battery voltage → Only** in the legend to filter nodes. Defaults to `FALSE`.
- Live node markers, explicit device roles, node search, and MQTT presence indicators.
- Animated routes with 1-, 2-, and 3-byte hop prefixes, live packet type and path filters, and distinct Path, Trace, GroupData and Multipart details.
- Activity heatmaps, optional trails, retained route history, and incoming/outgoing peer statistics.
- Line-of-sight profiles and propagation tools for exploring terrain and antenna placement.
- Optional MeshMapper or legacy coverage layers, plus radar and wind overlays.
- Light, dark, topo, and satellite maps, shareable views, contact QR codes, and installable PWA support.
- Persistent state, optional automatic backups, customizable site metadata, and subpath hosting.

Routes come from decoded packet paths, not a survey of every possible RF link. Missing coordinates, missing hops, and ambiguous short prefixes can prevent lines from being drawn. Planning tools provide estimates, not guaranteed radio coverage.

## Community maps

### United States

- [New England](https://map.newenglandme.sh/)
- [Greater Boston](https://live.bostonme.sh/)
- [CTMesh](https://meshcore-map.ctmesh.org/)
- [Long Island Mesh](https://map.limesh.org/)
- [Upstate New York's Capital District](https://map.upst8me.sh/)
- [Virginia Mesh](https://meshmap.rcreasey.com/)
- [Florida Mesh](https://live.mc.flmesh.us/)
- [Texas Mesh](https://livemap.meshtexas.org/)
- [Utah Mesh](https://map.mwmesh.com/)
- [West Coast Mesh](https://livemap.wcmesh.com/)

### Other countries

- [Aus Eastern Mesh](https://map.eastmesh.au/)
- [Bayreuth](https://map.meshcorebayreuth.de/)
- [Meshat.se Swedish Instance](https://meshcore2.meshat.se)
- [Southern Poland](https://mcmap.cheaterenator.trade/)

Community deployments may run different versions and configurations.

Running a map for your mesh? If you'd like it listed here, [open an issue](https://github.com/yellowcooln/meshcore-mqtt-live-map/issues/new) with your mesh name and map URL.

## Quick start

### Run the prebuilt Docker image

Images are available on [Docker Hub](https://hub.docker.com/r/yellowcooln/meshcore-mqtt-live-map). No local build is required:

- `yellowcooln/meshcore-mqtt-live-map:latest`: production image from `main`.
- `yellowcooln/meshcore-mqtt-live-map:dev`: development image from `dev`.

Install Docker with the Compose plugin and prepare a new directory:

```bash
mkdir meshcore-mqtt-live-map
cd meshcore-mqtt-live-map
curl -fsSL https://raw.githubusercontent.com/yellowcooln/meshcore-mqtt-live-map/main/.env.example -o .env
```

Edit `.env` before starting:

1. Set your MQTT broker, credentials, transport, TLS settings, and subscription topic.
2. Set `MAP_START_LAT`, `MAP_START_LON`, `MAP_START_ZOOM`, and the geographic boundary for your mesh. `MAP_RADIUS_KM=0` disables radius filtering; the template otherwise starts around Boston.
3. Set your site title and public URL. For public hosting, review `PROD_MODE`, a new `PROD_TOKEN`, and optional Turnstile settings. Do not use the template token for production.

In Docker, `MQTT_HOST=localhost` points at the map container, not your host. Use a reachable broker hostname/IP or a service name on a shared network. With `meshcore-mqtt-broker`, normally use a subscriber account rather than node publisher credentials. See the [setup guide](./howto.md).

Create `docker-compose.yaml` alongside `.env`:

```yaml
services:
  meshmap:
    image: yellowcooln/meshcore-mqtt-live-map:latest
    ports:
      - "${WEB_PORT:-8080}:8080"
    env_file:
      - .env
    volumes:
      - ./data:/data
      - ./backup:/backup
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3).read()"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 30s
    restart: unless-stopped
```

Pull and start:

```bash
docker compose pull meshmap
docker compose up -d --no-build meshmap
```

Open **http://localhost:8080**, or use your server's address and configured `WEB_PORT`.

The healthcheck detects MQTT or broadcaster failures, but Docker Compose does not restart a container solely because it becomes unhealthy. Automatic recovery from those failures needs an orchestrator or separate recovery policy.

### Build from source instead

```bash
git clone https://github.com/yellowcooln/meshcore-mqtt-live-map.git
cd meshcore-mqtt-live-map
cp .env.example .env
```

Configure `.env` as above, then use the repository's build-based Compose file:

```bash
docker compose up -d --build meshmap
```

Additional examples: [image-based Compose](./deploy/docker-compose.image.yaml), [Docker Swarm](./deploy/swarm-stack.yaml), and [Kubernetes](./deploy/kubernetes-meshmap.yaml). The Compose file in `deploy/` uses paths relative to that directory; adjust them before copying it to a different location.

## Configuration

See [`.env.example`](./.env.example) for template values, the [setup guide](./howto.md) for deployment, and the [configuration reference](./docs.md#configuration-reference) for detailed settings.

| Setting | Purpose |
| --- | --- |
| `MQTT_HOST`, `MQTT_PORT`, `MQTT_USERNAME`, `MQTT_PASSWORD` | Broker address and subscriber credentials. |
| `MQTT_TRANSPORT`, `MQTT_WS_PATH`, `MQTT_TLS`, `MQTT_CA_CERT` | TCP/WebSocket and TLS settings. Keep `MQTT_TLS_INSECURE=false` normally. |
| `MQTT_TOPIC` | Subscription topic; comma-separated subscriptions are supported. |
| `SITE_TITLE`, `SITE_URL`, `SITE_ICON` | Site identity, public URL, and logo for the map, installed app, and ordinary link previews. |
| `SITE_OG_IMAGE` | Optional [social banner](./howto.md#site-icon-and-link-previews) instead of the icon. Node and coordinate previews still show the map. |
| `MAP_START_LAT`, `MAP_START_LON`, `MAP_START_ZOOM` | Initial map view. |
| `MAP_RADIUS_KM`, `MAP_BOUNDARY_MODE`, `MAP_BOUNDARY_FILE` | Radius or polygon filtering. |
| `MAP_DEFAULT_LAYER`, `DISTANCE_UNITS` | Starting map layer and km/mi units. |
| `PROD_MODE`, `PROD_TOKEN`, `TURNSTILE_ENABLED` | Production access controls and optional visitor verification. |
| `ROUTE_HISTORY_ENABLED`, `ROUTE_HISTORY_HOURS` | Route-history visibility and retention. Peers remain independent. |
| `COVERAGE_API_URL`, `COVERAGE_API_KEY`, `COVERAGE_API_KEYS` | Optional coverage integration and MeshMapper keys. |
| `COVERAGE_MAX_AGE_DAYS`, `COVERAGE_SYNC_INTERVAL_SECONDS` | Coverage observation window (30 days by default) and MeshMapper refresh interval (hourly). |
| `WEATHER_RADAR_ENABLED`, `WEATHER_WIND_ENABLED` | Optional radar and wind overlays. The default providers need no API key. |
| `WEATHER_RADAR_COUNTRY_BOUNDS_ENABLED` | Limit radar tiles to the country bounding box around the map center. Off by default; no additional key required. |
| `BEACON_URL`, `BEACON_API_URL`, `CORESCOPE_URL` | Optional packet/node analyzer links. Beacon's API override is server-only. |
| `BACKUP_ENABLED`, `BACKUP_INTERVAL_SECONDS`, `BACKUP_RETENTION_DAYS` | Automatic state backups; disabled in the template. |

Dark maps use keyless OpenFreeMap. CARTO is optional for satellite labels and server-generated dark social previews, not a prerequisite for the interactive dark map. See [optional CARTO configuration](./howto.md#optional-carto-key-for-satellite-labels-and-dark-previews).

**Production access:** The map stays public. Visitors receive short-lived browser sessions, optionally gated by Turnstile. Keep `PROD_TOKEN` in installed integrations only. After upgrading, rotate previously exposed credentials. See [production access](./docs.md#production-token).

### Coverage age windows

For MeshMapper, configure `.env` with a single-region or group integration key:

```env
COVERAGE_API_URL=https://meshmapper.net
COVERAGE_API_KEY=your_region_or_group_key
COVERAGE_MAX_AGE_DAYS=30
COVERAGE_SYNC_INTERVAL_SECONDS=3600
```

The observation window is applied **before** MeshMapper aggregates its grids,
so older high-priority pings cannot hide newer coverage. Use `COVERAGE_API_KEYS`
for several independent region/group keys. MeshMapper's multi-region **keys**
do not support date filters; they are different from group keys. Unsupported
filters produce an explicit error, never a silent all-time fallback.

Set the age to `0` only when you want all-time coverage. Recreate the service
after changing `.env`; a restart alone does not reload its environment. Old or
different-window MeshMapper caches require a fresh sync, and valid per-key
snapshots remain available during partial failures. See
[coverage setup and upgrade notes](./howto.md#coverage-observation-windows).

### Beacon and CoreScope links

Analyzer links are optional. To use Beacon, add this to `.env`:

```env
BEACON_URL=https://beacon.example.org/
```

Route Details packet hashes open Beacon's packet analyzer, and hop names open
its node details. A configured Beacon takes precedence over CoreScope;
`PACKET_ANALYZER_URL` still overrides packet links only. Leave `BEACON_URL`
blank to retain existing CoreScope behavior. See the
[analyzer setup guide](./howto.md#beacon-and-corescope-links) for the optional
server-only `BEACON_API_URL`, protected instances, and applying changes.

Node popups copy compact `?node=<full-public-key>` permalinks, without the
sender's map preferences or authentication parameters. The separate Share
button still copies the complete current view. For a visible node with a
known location, the short link also previews its name and a map centered
on it. No additional map key is required.

## Updates and persistence

Keep `./data` and `./backup` mounted, and preserve `.env`, operator overrides, and custom assets. Back up configuration and state before upgrading. Do not overwrite working settings with the template.

For a prebuilt-image installation:

```bash
docker compose pull meshmap
docker compose up -d --no-build --pull never --force-recreate meshmap
```

For source builds, select the intended source revision, build with `docker compose build meshmap`, then use the same recreation command. A plain `docker compose restart` does not reload Compose env-file values.

Do not bind-mount a copied `app.py` over the image's `/app/app.py`; whole-file overrides hide future packaged fixes. Review existing overrides before every upgrade.

Check logs and health without publishing test traffic:

```bash
docker compose logs --tail=100 -f meshmap
curl -fsS http://localhost:8080/health
```

A broker connection alone does not prove useful data is arriving. Confirm node metadata and packet activity advance. In production mode, include the configured token when querying protected data endpoints.

## Documentation

- [Setup and broker guide](./howto.md)
- [Feature, configuration, and API reference](./docs.md)
- [Architecture](./ARCHITECTURE.md)
- [Contributing](./CONTRIBUTING.md)
- [Privacy](./PRIVACY.md)
- [Release history](./VERSIONS.md)

For automated source checks:

```bash
pip install -r requirements-dev.txt
npm ci --prefix backend
pytest -q
```

## About these projects

I build these projects with the help of AI when I see a need for software I want to use myself. The goal is to make something useful, run it on my own systems, and share it with anyone else who might find it helpful.

This is something I do for fun, in my free time outside of work and family. If you find these tools useful and would like to support the time that goes into them, a little support on [Ko-fi](https://ko-fi.com/yellowcooln) is always appreciated. No pressure. Using the software, reporting bugs, and contributing ideas helps too.

## Star History

<a href="https://www.star-history.com/?repos=yellowcooln%2Fmeshcore-mqtt-live-map&type=date&legend=top-left">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=yellowcooln/meshcore-mqtt-live-map&type=date&theme=dark&legend=top-left" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=yellowcooln/meshcore-mqtt-live-map&type=date&legend=top-left" />
   <img alt="Star History Chart" src="https://api.star-history.com/chart?repos=yellowcooln/meshcore-mqtt-live-map&type=date&legend=top-left" />
 </picture>
</a>
