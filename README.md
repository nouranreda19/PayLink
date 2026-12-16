# PayLink

PayLink is a Bill Payment System that allows users to manage and pay their bills through a centralized platform.

## Project Setup

The project uses:
- Python
- FastAPI
- Microsoft SQL Server
- Docker and Docker Compose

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

Create a `.env` file in the project root directory and add:

```env
DB_PASSWORD=YourStrongPassword123!
```

Replace the example password with your own strong SQL Server password.

Do not commit the `.env` file to GitHub.

### 3. Build and start the containers

Run the following command:

```bash
docker compose up --build
```

This command builds the application image and starts the application and SQL Server containers.

### 4. Access the application

Open your browser and visit:

http://localhost:8000
## Docker Image Versioning and Rollback

PayLink Docker images are tagged with the Git commit SHA in CI.
This allows a specific application version to be identified and restored.

### Build a versioned image locally

```powershell
$commit = git rev-parse HEAD
docker build -t paylink-app:$commit .
```

### Roll back on Windows

```powershell
.\rollback.ps1 -PreviousTag "backup-before-working-4b68406"
```

### Roll back on Linux

```bash
chmod +x rollback.sh
./rollback.sh <previous-image-tag>
```

### Verify the rollback

```bash
docker compose ps app
```

Check the application health endpoint:

```bash
curl http://localhost:8000/health
```

The rollback script changes only the PayLink application container.
It does not recreate the database or RabbitMQ containers.


## DevOps – Load Testing

Load testing was performed using Locust 2.48.0 against the ElectroCo and AquaCo mock biller endpoints.

- Duration: 60 seconds
- Concurrent users: 40
- Total requests: 5,479
- Average throughput: 96.30 requests/second
- Failed requests: 0 (0%)
- Average response time: 327 ms

The test reached over 100 requests/second during several intervals, but the overall average remained below the 100 requests/second target.

**Detailed report and evidence:** [Load Test Results](docs/devops/load-test-results/load-test-report.md)
