# Learn OpsPilot from one alert

Imagine the Messaging App is running and its Redis dependency stops
responding. How does OpsPilot notice? How can you tell whether its
diagnosis is supported?

1. **M1. Observe.** Prometheus samples measurements such as Redis
   availability. Alloy forwards API request logs to Loki. Prometheus
   raises the alert after the rule condition holds. [M1](M1.md)
2. **M2. Remember and investigate.** Alertmanager makes an authenticated
   HTTP request to OpsPilot. The API stores the incident and pending job
   together. A worker picks up the job and investigates. [M2](M2.md)
3. **M3. Read evidence.** MCP gives the worker a fixed set of queries. The
   report links to their sanitized results. [M3](M3.md)
4. **M4. Handle failure.** A lease allows another worker attempt after
   interruption. Explicit limits bound investigation time and model cost.
   [M4](M4.md)
5. **M5. Review.** An operator inspects the evidence and can record feedback.
   Evaluation fixtures exercise the same report checks repeatedly. [M5](M5.md)
6. **M6. Deliver.** The project defines a full local Compose demo.
   Kubernetes deployment is pending discussion. [M6](M6.md)

**Try it.** Alertmanager posts the same alert twice. How many jobs should
OpsPilot create? **Answer.** One for that fingerprint and start time. The
database enforces the unique pair, even when delivery is concurrent.

Open the [study index](INDEX.md) or [follow the code](code-explained/README.md).
