# CloudPulse

## Cloud-Native Network & Infrastructure Monitoring Platform

CloudPulse is a portfolio project designed to demonstrate practical Google Cloud architecture skills. The application monitors a local network, sends telemetry to Google Cloud, processes and stores the data, and displays network health through a web dashboard.

The main goal is not just to build an application. It is to demonstrate the ability to design, explain, secure, deploy, monitor, and improve a cloud architecture.

---

## 1. The Problem

Businesses can have many offices, stores, or remote locations with their own internet connections and network devices.

When something goes wrong, IT teams need to answer questions such as:

- Is the location online?
- Is latency unusually high?
- Is there packet loss?
- Is DNS working?
- Which devices are online or offline?
- When did the problem begin?
- Is the issue isolated to one device or affecting the whole network?

CloudPulse provides a centralized dashboard where these networks can be monitored.

---

## 2. Example Scenario

Imagine a company called **NovaRetail** with 75 stores.

Each store may contain:

- POS terminals
- Employee computers
- Printers
- Wi-Fi access points
- Routers
- Local servers
- Security systems

Each location runs a lightweight CloudPulse monitoring agent.

The agent collects network information and sends it to Google Cloud.

Corporate IT can then open one dashboard and see the health of every location.

Example:

```text
NYC-001    HEALTHY      21 ms
NYC-002    DEGRADED     115 ms
NYC-003    HEALTHY      19 ms
NJ-001     OFFLINE      ----
NJ-002     HEALTHY      27 ms
```

---

## 3. Basic Architecture

The first version should stay simple.

```text
LOCAL NETWORK
     |
     v
Python Monitoring Agent
     |
     | HTTPS
     v
Google Cloud Run
Backend API
     |
     v
Firestore
     |
     v
Next.js Dashboard
```

As the project becomes more advanced:

```text
LOCAL NETWORK
     |
     v
Python Monitoring Agent
     |
     | HTTPS
     v
+----------------------+
|      Cloud Run       |
|     Backend API      |
+----------+-----------+
           |
           v
+----------------------+
|       Pub/Sub        |
|     Event Queue      |
+----------+-----------+
           |
           v
+----------------------+
|      Cloud Run       |
|       Worker         |
+----------+-----------+
           |
           v
+----------------------+
|      Firestore       |
|       Database       |
+----------+-----------+
           |
           v
+----------------------+
|       Next.js        |
|      Dashboard       |
+----------------------+
```

---

# 4. Technology Stack

## Python

### Purpose

Python will be used to create the monitoring agent.

The agent runs inside the network being monitored.

It can collect information such as:

- Ping/latency
- Packet loss
- DNS response time
- Internet availability
- Device availability
- Service availability

Example telemetry:

```json
{
  "location": "home",
  "latency_ms": 18,
  "packet_loss_percent": 0.2,
  "dns_status": "healthy",
  "devices_online": 12
}
```

### Why do we need it?

Google Cloud cannot automatically see what is happening inside a customer's private network.

Something inside the network must perform the tests and report the results.

That is the job of the CloudPulse agent.

---

## FastAPI

### Purpose

FastAPI will be used to build the backend API in Python.

The monitoring agent can make requests such as:

```text
POST /api/v1/metrics
POST /api/v1/devices
POST /api/v1/heartbeat
```

The dashboard may make requests such as:

```text
GET /api/v1/networks
GET /api/v1/networks/{id}
GET /api/v1/incidents
```

### Why do we need it?

The monitoring agents and dashboard need a controlled way to communicate with the cloud application.

The API becomes the entry point into CloudPulse.

---

## Docker

### Purpose

Docker packages the backend application and its dependencies into a container.

Conceptually:

```text
+--------------------------+
| Docker Container         |
|                          |
| Python                   |
| FastAPI                  |
| CloudPulse Backend       |
| Python Dependencies      |
+--------------------------+
```

### Why do we need it?

Docker makes the application reproducible and portable.

Instead of manually configuring every server, Cloud Run can simply run the container.

---

## Google Cloud Run

### Purpose

Cloud Run hosts the CloudPulse backend API and eventually background workers.

The flow becomes:

```text
Monitoring Agent
       |
       v
   Internet
       |
       v
Google Cloud Run
       |
       v
CloudPulse API
```

### Why do we need it?

The application needs a publicly reachable backend.

Cloud Run provides managed application hosting without requiring us to manually maintain virtual machines.

It also provides features such as automatic scaling.

---

## Google Cloud Firestore

### Purpose

Firestore stores CloudPulse data.

Possible information includes:

- Users
- Organizations
- Networks
- Locations
- Devices
- Current device status
- Incidents
- Alerts
- Configuration

Example structure:

```text
organizations
|
+-- nova-retail
    |
    +-- locations
        |
        +-- nyc-001
            |
            +-- status: healthy
            +-- latency: 21
            |
            +-- devices
                |
                +-- router
                |   +-- status: online
                |
                +-- printer
                    +-- status: offline
```

### Why do we need it?

Without a database, CloudPulse would forget information after processing it.

The database allows the dashboard to retrieve current and historical information.

---

## Google Cloud Pub/Sub

### Purpose

Pub/Sub provides asynchronous messaging between components.

Instead of the API performing every task immediately:

```text
Receive telemetry
      |
Analyze telemetry
      |
Detect outage
      |
Store results
      |
Generate alerts
```

the API can publish an event:

```text
Agent
  |
  v
API
  |
  v
Pub/Sub
  |
  +----> Worker A
  |
  +----> Worker B
  |
  +----> Worker C
```

### Why do we need it?

It decouples the system.

If thousands of monitoring events arrive simultaneously, Pub/Sub can buffer events while workers process them.

This makes the architecture more scalable and resilient.

### Important

Pub/Sub is **not required for V1**.

It should be introduced after the simple architecture works so its benefits can be demonstrated and explained.

---

## Next.js

### Purpose

Next.js will be used to create the CloudPulse web dashboard.

The dashboard may display:

- Overall network health
- Online/offline devices
- Latency graphs
- Packet loss
- DNS health
- Historical metrics
- Active incidents
- Previous incidents
- Multiple locations

Example:

```text
------------------------------------------------
 CloudPulse
------------------------------------------------

 Home Network                         HEALTHY

 Network Health
 +------------------------------------------+
 |                 98 / 100                 |
 |                  Healthy                 |
 +------------------------------------------+

 Average Latency:     18 ms
 Packet Loss:         0.2%
 DNS:                 Healthy
 Devices Online:      12 / 13

 Devices

 MacBook                                  ONLINE
 iPhone                                   ONLINE
 Desktop                                  ONLINE
 Printer                                 OFFLINE

 Recent Incidents

 Printer became unreachable
 High latency detected
```

### Why do we need it?

The dashboard turns raw monitoring data into information that a customer or IT administrator can understand.

---

# 5. Infrastructure as Code

## Terraform

Terraform will eventually be used to define the Google Cloud infrastructure.

Instead of manually creating everything through the Google Cloud Console, infrastructure can be represented as code.

Example project structure:

```text
terraform/
|
+-- cloud-run.tf
+-- firestore.tf
+-- pubsub.tf
+-- iam.tf
+-- networking.tf
+-- variables.tf
+-- outputs.tf
```

Conceptually:

```text
Terraform
    |
    v
Google Cloud
    |
    +-- Cloud Run
    +-- Pub/Sub
    +-- Firestore
    +-- IAM
    +-- Networking
```

### Why do we need it?

Infrastructure as Code makes infrastructure:

- Reproducible
- Documented
- Version controlled
- Easier to review
- Easier to recreate

It also demonstrates an important cloud architecture and DevOps skill.

---

# 6. CI/CD

GitHub Actions can eventually automatically build and deploy CloudPulse.

Example:

```text
Developer pushes code
        |
        v
      GitHub
        |
        v
 GitHub Actions
        |
        +--> Run tests
        |
        +--> Build Docker image
        |
        +--> Push image
        |
        +--> Deploy Cloud Run
```

This removes the need to manually deploy every application update.

---

# 7. Google Cloud Observability

CloudPulse should also monitor itself.

Google Cloud Logging and Cloud Monitoring can be used to answer questions such as:

- Is the API responding?
- Are requests failing?
- How long do requests take?
- Are workers processing events?
- Are errors increasing?
- How many Cloud Run instances are running?

This creates two monitoring layers:

```text
CloudPulse
    |
    +--> monitors customer networks

Google Cloud Monitoring
    |
    +--> monitors CloudPulse
```

---

# 8. Security

Security should be added intentionally rather than as an afterthought.

Possible technologies and concepts include:

### IAM

Controls which Google Cloud resources and services can access other resources.

Use least-privilege permissions.

### Secret Manager

Stores sensitive credentials and secrets instead of putting them directly in source code.

### Authentication

Users must authenticate before accessing their organization's dashboard.

Monitoring agents should also authenticate when submitting telemetry.

### HTTPS

Communication between agents, users, and CloudPulse should be encrypted.

### Cloud Armor

Can eventually provide additional protection for internet-facing services.

---

# 9. Development Roadmap

## V1 - Make It Work

Goal: Create a complete end-to-end system.

Build:

- Python monitoring agent
- Ping monitoring
- DNS monitoring
- Basic device monitoring
- FastAPI backend
- Docker container
- Cloud Run deployment
- Firestore database
- Basic Next.js dashboard

Architecture:

```text
Agent
  |
  v
Cloud Run
  |
  v
Firestore
  |
  v
Dashboard
```

The goal is to understand every component before adding complexity.

---

## V2 - Event-Driven Architecture

Add:

- Pub/Sub
- Background workers
- Event processing
- Incident detection
- Retry handling
- Dead-letter handling
- Better historical metrics

Architecture:

```text
Agent
  |
  v
Cloud Run API
  |
  v
Pub/Sub
  |
  v
Cloud Run Workers
  |
  v
Firestore
```

Questions to understand:

- Why use asynchronous processing?
- What happens when a worker crashes?
- What happens when traffic suddenly increases?
- How do we prevent duplicate processing?
- How should failed messages be handled?

---

## V3 - Security & Observability

Add:

- IAM
- Service accounts
- Secret Manager
- Authentication
- Cloud Logging
- Cloud Monitoring
- Alerts
- Dashboards
- Cloud Armor if appropriate

Questions to understand:

- Who can access each service?
- How are credentials protected?
- How would we know CloudPulse itself is failing?
- How would we investigate an incident?

---

## V4 - Infrastructure & DevOps

Add:

- Terraform
- GitHub Actions
- Automated testing
- Automated deployment
- Development and production environments

Questions to understand:

- Can the entire environment be recreated?
- What happens when a deployment fails?
- How do we roll back?
- How are development and production separated?

---

## V5 - Architecture Testing

Test the system rather than simply showing that it works.

Examples:

- Send thousands of telemetry events
- Simulate an offline network
- Simulate high latency
- Kill a worker
- Send duplicate events
- Send invalid data
- Test authentication failures
- Measure API response time
- Measure scaling behavior

Document what happens.

---

## V6 - Cost & Architecture Analysis

Create documentation covering:

- Estimated monthly cost
- Cost at different customer sizes
- Scaling assumptions
- Security decisions
- Reliability decisions
- Architecture tradeoffs
- Disaster recovery
- Known limitations

Example scenarios:

```text
Small Customer
5 locations

Medium Customer
100 locations

Large Customer
1,000 locations
```

Explain how CloudPulse would behave at each scale.

---

# 10. Possible Advanced Features

These should only be added after the core platform works.

## Incident Detection

Automatically detect:

- Network outages
- High latency
- Packet loss
- DNS failures
- Device outages

## Notifications

Send alerts when important incidents occur.

Possible channels:

- Email
- Slack
- SMS

## BigQuery

Long-term telemetry could eventually be moved into BigQuery for analytics.

Possible analysis:

- Average latency by location
- Outage frequency
- Network reliability
- Device failure trends
- Historical performance

## Vertex AI

AI can eventually help summarize incidents.

Example:

```text
INCIDENT #3821

Location:
NYC-002

Symptoms:
- Packet loss increased to 18%
- DNS latency increased significantly
- 12 devices became unreachable

Possible Cause:
Local gateway connectivity problem

Suggested Investigation:
1. Check gateway connectivity
2. Check router health
3. Verify ISP connectivity
4. Escalate if outage continues
```

AI should enhance the monitoring system rather than being the main purpose of the project.

---

# 11. Proposed Repository Structure

```text
cloudpulse/
|
+-- README.md
|
+-- agent/
|   +-- src/
|   +-- tests/
|   +-- Dockerfile
|
+-- backend/
|   +-- app/
|   +-- tests/
|   +-- Dockerfile
|
+-- frontend/
|   +-- app/
|   +-- components/
|   +-- public/
|
+-- workers/
|   +-- telemetry/
|   +-- incidents/
|
+-- terraform/
|   +-- modules/
|   +-- environments/
|       +-- dev/
|       +-- prod/
|
+-- docs/
|   +-- architecture.md
|   +-- security.md
|   +-- networking.md
|   +-- reliability.md
|   +-- cost-analysis.md
|   +-- disaster-recovery.md
|   +-- architecture-decisions/
|
+-- diagrams/
|   +-- architecture.png
|   +-- network.png
|   +-- data-flow.png
|
+-- .github/
    +-- workflows/
```

---

# 12. Interview Goal

By the end of the project, every major component should be explainable with three questions:

### 1. What does it do?

Explain the purpose of the technology.

### 2. Why did I use it?

Explain the requirement or problem that caused the architectural decision.

### 3. What would happen if I removed it?

Explain the tradeoff.

For example:

### Pub/Sub

**What does it do?**

Provides asynchronous messaging between the API and processing workers.

**Why did I use it?**

To decouple telemetry ingestion from processing and handle bursts of incoming events.

**What if I removed it?**

The API could process telemetry directly, which would make the architecture simpler but would more tightly couple ingestion and processing and make traffic spikes harder to handle.

---

# 13. Architecture Philosophy

Do not add a technology simply because it looks impressive.

Every service should solve a specific problem.

The project should evolve like this:

```text
Simple
  |
  v
Working
  |
  v
Scalable
  |
  v
Secure
  |
  v
Observable
  |
  v
Automated
  |
  v
Tested
  |
  v
Well Documented
```

The final project should demonstrate more than coding.

It should demonstrate the ability to:

- Understand a customer's problem
- Gather requirements
- Design an architecture
- Select appropriate cloud services
- Explain tradeoffs
- Design for security
- Design for reliability
- Consider scalability
- Consider cost
- Automate infrastructure
- Monitor production systems
- Troubleshoot failures
- Communicate technical decisions

That is the central goal of **CloudPulse**.
