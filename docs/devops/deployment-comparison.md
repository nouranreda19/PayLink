# Deployment Options Comparison

## Purpose
Compare three deployment options for PayLink: local Docker Compose, a virtual machine (VM), and a managed container service.

| Factor | Local Docker Compose | Virtual Machine (VM) | Managed Container Service |
|---|---|---|---|
| Cost | Lowest additional cost when using an existing computer; includes electricity and maintenance. | Medium; recurring compute, storage, network, and backup costs. | Variable; compute, orchestration, networking, logging, and other managed-service charges. |
| Scaling | Mainly manual; limited by the computer's resources. | Vertical scaling is straightforward; horizontal scaling requires additional configuration and instances. | Supports easier horizontal scaling and, depending on the platform, autoscaling. |
| Operations | Developer manages Docker, configuration, and machine availability. | Team manages the OS, Docker, patching, security, backups, and monitoring. | Provider manages much of the infrastructure and orchestration; team still manages application configuration and security. |
| Availability | Depends on the local machine and network; unsuitable for production availability requirements. | Can provide better availability, but requires backups and potentially multiple instances. | Can provide stronger availability through managed infrastructure and multiple instances, depending on configuration. |
| Main risks | Machine failure, limited resources, and manual recovery. | OS maintenance, misconfiguration, single-instance failure, and infrastructure costs. | Vendor lock-in, more complex configuration, provider dependency, and potentially unpredictable costs. |

## Recommendation

For the current PayLink project, **Docker Compose locally** is the most practical option for development, integration testing, and demonstrating the services together.

For a small cloud deployment, a **VM** is a reasonable next step because it offers more control while keeping the deployment model relatively simple.

A **managed container service** is the stronger long-term option if PayLink needs easier scaling and reduced infrastructure maintenance. It should be considered when the expected traffic and operational requirements justify its additional cost and configuration complexity.

## Scope and Assumptions

This is a design comparison, not evidence that PayLink has been deployed to a cloud provider. Actual costs depend on the provider, region, resource sizes, traffic, storage, and availability configuration. No provider-specific price estimates are assumed.
