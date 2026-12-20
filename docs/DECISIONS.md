# Decisions

## Reuse Messaging App alert rules

OpsPilot's local Compose overlay adds Alertmanager routing to Prometheus and
mounts the existing Messaging App rule file through its monitoring overlay.
The OpsPilot demo therefore uses the same thresholds as the target and needs
the two checkouts side by side. The scrape settings in OpsPilot's Prometheus
config should follow changes to the target's Compose service and metrics port.

## Capture deliveries in logs for M1

Alertmanager sends its shared secret using bearer authentication. The
receiver logs a compact summary on a successful delivery. M2 will use the
alert fingerprint and lifecycle timestamps to manage durable incidents and
deduplicate retries.

## Keep PostgreSQL authoritative for alert delivery

Intake commits an incident, run, and outbox row together. Redis dispatch is
retried while the outbox row remains. The worker claims a run with a
time-limited lease and publishes a report only while its lease token matches.
This accommodates concurrent delivery and separates target Redis from the
investigation queue.

## Replay by default

Local and CI defaults use deterministic investigation decisions. Live demos
opt into a configured model provider and configure a price table before sending a request.
The agent reaches observability backends through MCP. The tool server
handles query construction and truncation, and the API retains the trace
for report review.
