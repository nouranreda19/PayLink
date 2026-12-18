# PayLink

PayLink is a Bill Payment System that allows users to manage and pay their bills through a centralized platform.

## Technology Stack

- Python
- FastAPI
- Microsoft SQL Server
- Docker and Docker Compose
- RabbitMQ
- Locust

## Prerequisites

Before running the project, make sure you have:

- Git installed
- Docker Desktop installed and running

## Installation and Setup

### 1. Clone the repository

```bash
git clone https://github.com/nouranreda19/PayLink.git
cd PayLink
```

### 2. Configure environment variables

Create a `.env` file in the project root directory and configure the required environment variables.

```env
DB_PASSWORD=YourStrongPassword123!
JWT_SECRET_KEY=ReplaceWithGeneratedSecret
RABBITMQ_USER=YourRabbitMQUsername
RABBITMQ_PASSWORD=YourRabbitMQPassword
TOPUP_NET_CALLBACK_SECRET=ReplaceWithGeneratedCallbackSecret
```

Replace the example values with your own configuration.
The RabbitMQ credentials must match an existing broker user
with permissions for the configured virtual host.

The `TOPUP_NET_CALLBACK_SECRET` is required for HMAC-SHA256
authentication of TopUpNet callbacks. Docker Compose passes
the same secret to both the PayLink application and the
TopUpNet mock biller.

Use strong, independently generated secrets for JWT
authentication and callback authentication.

Do not commit the `.env` file or actual secrets to GitHub.

### 3. Build and start the containers

```bash
docker compose up --build
```

Docker Compose starts the PayLink application and its supporting services, including the database, mock billers, RabbitMQ, and background workers.

### 4. Access the application

Application:

http://localhost:8000

Health endpoint:

http://localhost:8000/health

## Docker Deployment and Rollback

PayLink uses versioned Docker images published through its CI workflow.

Images are tagged using Git commit identifiers so that specific application versions can be identified.

### Deploy a version

On Windows PowerShell:

```powershell
.\deploy.ps1 -ImageTag "<image-tag>"
```

The deployment script:

- Pulls the specified image from GitHub Container Registry.
- Saves the currently deployed image with a rollback tag.
- Updates the application and three background services.
- Checks application health and database connectivity.
- Attempts automatic rollback if deployment verification fails.

### Roll back on Windows

Use the rollback tag printed by the deployment script:

```powershell
.\rollback.ps1 -PreviousTag "<rollback-tag>"
```

### Roll back on Linux

```bash
chmod +x rollback.sh
./rollback.sh <rollback-tag>
```

Both rollback scripts restore the four PayLink application services:

- App
- Notifications worker
- Reconciliation consumer
- Reconciliation scheduler

The database, RabbitMQ, and mock biller containers are not recreated by these rollback commands.

### Verify deployment or rollback

Check running containers:

```bash
docker compose ps
```

Check application health:

```bash
curl http://localhost:8000/health
```

The expected health response indicates that the application is running and the database is connected.

## DevOps – NFR-2 Load Testing

Load testing was performed using Locust 2.48.0 against the ElectroCo, AquaCo, and TopUpNet mock biller endpoints.

### Test Configuration

- Duration: 60 seconds
- Concurrent users: 40
- Mock billers: 3

### Results

| Metric | Result |
|---|---:|
| Total requests | 9,999 |
| Throughput | 193.93 requests/second |
| Average response time | 67 ms |
| Median response time | 58 ms |
| 95th percentile | 120 ms |
| 99th percentile | 320 ms |
| Failed requests | 0 |
| Failure rate | 0% |

### Conclusion

The direct mock-biller load test exceeded the NFR-2 target of 100 requests per second over 60 seconds, with zero failed requests.

**Scope limitation:** This benchmark measures direct mock-biller endpoint throughput. It does not represent end-to-end PayLink payment throughput. TopUpNet results measure accepted requests, not completed asynchronous callbacks.

### Test Evidence

- `reports/nfr2-40users.txt`
- `reports/nfr2-summary.md`
- `locustfile.py`
