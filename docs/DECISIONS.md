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
