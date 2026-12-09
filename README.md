# ZoneSense: Smart Zone Environmental Monitoring and HVAC Control System

**Author:** Ghala Bin Salim

ZoneSense is a single-building environmental monitoring and human-supervised HVAC control platform built for **CS3151 Software Engineering** at Effat University. It tracks temperature, CO2, humidity, and sound levels across up to 20 zones, alerts staff when thresholds are violated, and ensures that no HVAC command is ever executed without explicit approval from an authorized Building Resident.

## Quick Start

1. On Windows, extract the entire release ZIP into a writable folder. For offline setup, use [64-bit Python 3.12](https://www.python.org/downloads/windows/). The release includes the matching dependency wheels. Other supported Python versions and platforms use PyPI for the initial install.
2. Double-click `START.bat` and open the local address printed in the terminal, usually `http://127.0.0.1:5000/`. Press Ctrl+C in the terminal to stop the server.
3. Select **Dashboard** and choose a demo role on the sign-in page.

| Role | Username | Password |
|---|---|---|
| Building Resident | `resident` | `resident123` |
| HVAC Technician | `technician` | `tech123` |

On macOS or Linux, run `python3 start_zonesense.py` from the extracted folder with Python 3.11 or newer. The launcher creates a project-local virtual environment and installs the pinned runtime from `requirements.txt`.

ZoneSense creates `zonesense.db` locally on first launch and populates it with demo accounts, six zones, and synthetic sensor readings. Subsequent runs use the same database. The demo uses SQLite and simulated hardware, and needs no external account, API key, or `.env` file. `.env.example` lists optional overrides. Timed sessions reset at server restart unless you set a persistent `ZONESENSE_SECRET_KEY`. The launcher serves the demo on localhost by default.

For a quick installation check, run `START.bat --check` on Windows or `python3 start_zonesense.py --check` on macOS or Linux. The check exercises the demo login and forecast using a temporary in-memory database.

## Key Features

- **Real-Time 4-Sensor Zone Monitoring**: Tracks temperature, CO2, humidity, and sound level across up to 20 zones (80 sensor streams).
- **Local AI Insights**: Fits short-range forecasts to recent sensor history, displays approximate prediction bands, and suggests actions based on configured thresholds.
- **Strict Zone Status Priority**: Every zone displays one clear status (`critical`, `warning`, `unavailable`, or `normal`), where `critical > warning > unavailable > normal`, so missing sensor data never hides a known hazard.
- **Human-in-the-Loop HVAC Control**: Proposes an HVAC action for controllable conditions (temperature, CO2, humidity) and waits for a Building Resident to approve or reject it before any command is sent.
- **Privacy-First Acoustic Monitoring**: Sound-level alerts trigger investigation only, with zero HVAC control actions and zero audio recordings stored.
- **Smart Repeat-Alert Suppression**: Suppresses duplicate notifications of unchanged severity within a configurable 1 to 60 minute window while still recording every violation in alert history.
- **Technician Incident Workspace**: Allows HVAC Maintenance Technicians to inspect environmental incidents, view prior control actions, and document repair work and resolution status.
- **Role-Based Security and Audit Trail**: Uses salted PBKDF2-SHA256 password hashing, role-based access control (`Building Resident` and `HVAC Maintenance Technician`), and a 12-month immutable audit log.

---

## Application Pages & Features

### 1. Public Landing Page (`/`)
![ZoneSense Landing Page](docs/images/landing.png)

- **Living Architecture Editorial Design**: Standalone photographic public site with architectural imagery, responsive WebP assets, and reduced-motion support.
- **Interactive Sensor Explorer**: Switch between temperature, CO2, humidity, and sound-level streams with live illustrative readings and room photography.
- **Animated Building Analytics**: Interactive charts showing environmental load, comfort index, thermal comfort bands, and time-series trends.
- **3-Floor Interactive SVG Building Model**: Scroll-linked and clickable floor explorer (`Floor 2`, `Floor 1`, `Ground Floor`) with per-floor status summaries.
- **Decision Workflow & Role Previews**: Step-by-step walkthrough of the human-approved HVAC control loop, privacy commitments, FAQ accordion, and direct sign-in links for residents and technicians.

---

### 2. Sign-In & Role Access (`/login`)
![ZoneSense Sign-In](docs/images/login.png)

- **Role-Based Authentication**: Salted PBKDF2-SHA256 credential verification with secure session cookies and automatic redirection to the requested console view (`?view=...`).
- **One-Click Demo Role Access**: Instant sign-in buttons for **Building Resident** (`resident`) and **HVAC Technician** (`technician`) demo accounts.
- **Accessible Form Controls**: Password visibility toggle (`Show`/`Hide`), keyboard focus management, skip link, and clear inline error alerts.

---

### 3. Building Overview (`/dashboard`)
![Building Overview](docs/images/overview.png)

- **Real-Time KPI Strip**: Live counts of monitored zones (up to 20), normal vs. warning/critical zones, estimated HVAC energy usage (kWh), flagged energy-waste zones, and pending approvals.
- **6 Live Telemetry Visuals**: Building comfort gauge, CO2 & humidity spline chart, 4-sensor balance radar, color-coded sensor readings matrix by zone, environmental load comparison, and thermal comfort range bullets.
- **Pending Approvals & Recent Activity Rails**: Quick jump links to open HVAC control proposals and recent audit events.
- **Searchable & Filterable Zone Grid**: Filter all zones by status (`All`, `Critical`, `Warning`, `Unavailable`, `Normal`) or search by name, with click-through zone history drawers.

---

### 4. Digital Twin & Energy Analytics (`/dashboard/twin`)
![Digital Twin and Energy Analytics](docs/images/digital-twin.png)

- **Interactive Multi-Floor Schematic Plan**: Floor tabs (`Floor 2`, `Floor 1`, `Ground Floor`, `Basement`) displaying live room temperatures, estimated energy use, and color-coded status priority.
- **Zone Inspector & Attention Queue**: Click any room to view all 4 sensor streams, current HVAC state, rated power, runtime, waste warnings, and historical trends.
- **Isolated What-If Simulation Sandbox**: Residents can test hypothetical HVAC actions, sensor readings, or threshold changes with zero impact on live equipment or stored history.
- **Energy Analytics Tab**: Dedicated energy breakdown with estimated kWh vs. rated kW and runtime charts, runtime distribution donut, per-zone energy ranking, and prolonged-runtime waste diagnostics.

---

### 5. Alerts & HVAC Decisions (`/dashboard/alerts`)
![Environmental Alerts and HVAC Approvals](docs/images/alerts-approvals.png)

- **Prioritized Alert Inbox**: Sort alerts by priority score or recency and filter by `All`, `Pending`, or `Reviewed` status.
- **Explainable Control Proposals**: Displays the triggering reading, priority score, repeat-alert suppression count, rationale, expected recovery, and estimated energy impact.
- **Human-in-the-Loop Lifecycle**: Visualizes the `Proposed → Approved → Sent → Executed` pipeline with explicit **Approve & execute**, **Reject**, and **Simulate** actions for residents.
- **Acoustic Privacy Guard**: Sound-level alerts trigger investigation only and never generate HVAC control proposals.

---

### 6. Incidents & Maintenance (`/dashboard/maintenance`)
![Incidents and Maintenance](docs/images/maintenance.png)

- **Incident Workspace**: Lists active and historical environmental incidents with severity badges, triggering sensor readings, priority scores, and current zone status.
- **Diagnostic Context**: Shows linked HVAC proposal outcomes, active HVAC state, rated power, estimated energy use, runtime, and waste flags for each incident.
- **Technician Work Logging & History**: HVAC Maintenance Technicians can document repair work performed, update resolution status, and review the full maintenance history table.

---

### 7. Thresholds & Power Configuration (`/dashboard/config`)
![Zone and Threshold Configuration](docs/images/thresholds.png)

- **Zone Capacity Management**: Create and manage up to 20 monitored zones (`+ New Zone` modal and zone list selector; restricted to Building Residents).
- **Per-Zone Rated HVAC Power**: Configure rated kW per zone to drive accurate hourly energy and waste estimates.
- **Granular 4-Sensor Threshold Editor**: Set two-sided (`Warning low`, `Warning high`, `Critical low`, `Critical high`) ranges for temperature and humidity, upper-limit thresholds for CO2 and sound level, and per-sensor repeat-alert suppression windows (`1–60` minutes).

---

### 8. Audit Log & Live Simulator (`/dashboard/audit`)
![Audit Log and Live Simulator](docs/images/audit-simulator.png)

- **Interactive Sensor Simulator**: Residents can inject custom readings for any zone and sensor, simulate 3+ missed sensor intervals (triggering `unavailable` status), restore sensors, or trigger a normal reading tick.
- **HVAC Adapter Switcher**: Toggle live between the `Simulated` and `Vendor` HVAC controller adapters to test adapter isolation.
- **12-Month Immutable Audit Log**: Chronological record of all authentication events, threshold updates, alerts, approval decisions, HVAC dispatches, and maintenance actions.

### 9. AI Insights (`/dashboard/insights`)

Choose a zone and measurement to see the next five minutes of estimated readings, an approximate 95% prediction band, and a threshold-based recommendation. A local linear time-series model refits on each refresh using up to 120 readings from the last 30 minutes. It needs eight distinct, recent samples. The bundled synthetic history gives every demo zone an initial forecast, and newly added zones build their history as readings arrive.

Residents can preview a suggested HVAC action in the Digital Twin. HVAC execution follows the approval workflow in **Alerts & Decisions**. Sound recommendations direct staff to investigate the noise. Both bundled HVAC adapters simulate execution.

---

## Architecture and Design Patterns

ZoneSense is structured as a **4-layer modular monolith** with internal event-driven alert handling:

1. **Presentation Layer** (`zonesense/presentation/`): Flask REST API controllers, authentication/RBAC gateway, and the web dashboard.
2. **Application Services Layer** (`zonesense/application/`): Sensor ingestion, threshold monitoring, alert management, control proposals, approval workflow, maintenance/history, and audit logging.
3. **Domain Layer** (`zonesense/domain/`): Core models and three GoF design patterns:
   - **Strategy** (`ThresholdRule`, `RangeRule`, `UpperLimitRule`, `ZoneStatusEvaluator`): Evaluates two-sided and upper-limit thresholds from live configuration.
   - **Observer** (`AlertManager`, `ControlProposalService`, `AuditLogger`): Decouples alert generation from downstream reactions with per-observer exception isolation.
   - **Adapter** (`HVACController`, `SimulatedHVACAdapter`, `VendorHVACAdapter`): Isolates approval logic from third-party HVAC APIs.
4. **Data and Integration Layer** (`zonesense/data/`): SQLAlchemy relational schema (supporting PostgreSQL 16 and SQLite) and repository layer for all 12 domain entities.

---

## Optional Docker Setup

To run ZoneSense with PostgreSQL 16 in Docker:

```bash
docker compose up --build
```

Compose serves the local demo at `http://127.0.0.1:5000/` and keeps its PostgreSQL data in a Docker volume. The Windows launcher and Docker image use the Waitress WSGI server for the default HTTP setup.

---

## Running Tests

In an activated development virtual environment, install test dependencies and run the unit and integration suite.

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -v
```

Optional standalone JavaScript interaction check (requires Node.js):

```bash
node tests/landing_motion.test.cjs
```
