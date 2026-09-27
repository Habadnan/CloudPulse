# CloudPulse

A cloud-native network and infrastructure monitoring platform, planned as a Google Cloud architecture portfolio project.

## Project status

Planning stage. The application has not been implemented yet.

## Planned first version

- Python monitoring agent for latency, packet loss, DNS, and device availability
- FastAPI backend hosted on Google Cloud Run
- Firestore for monitoring data
- Next.js dashboard for network health

```text
Local network → Python agent → Cloud Run API → Firestore → Next.js dashboard
```

Later phases explore Pub/Sub workers, security and observability, Terraform, GitHub Actions, reliability testing, and cost analysis.

See [the project plan](CLOUDPULSE_PROJECT.md) for the architecture, technology choices, and roadmap.
