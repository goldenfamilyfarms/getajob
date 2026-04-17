DERRICK GOLDEN
SENIOR SOFTWARE DEVELOPER737-357-4987goldenderrick24@gmail.com495 Sheep Trail Drive, Kyle, TXCustomer-facing Software Engineer with deep, hands-on expertise in Grafana Labs' LGTM stack, cloud-native observability, and
full-stack application development. Proven ability to partner with Sales, lead technical discovery, deliver compelling demos, and
translate complex systems into clear business value. Known for helping teams reduce MTTR, lower tooling costs, and successfully
adopt open-source observability at scale. Strong communicator with a builder's mindset and a passion for enabling customers to
succeed. Recently expanded expertise into IoT telemetry systems, geospatial data processing, and AI-powered recommendation
engines.
SUMMARY
EXPERIENCEFocus: Observability Platform Engineering & Service Orchestration
Owned design and operation of a multi-tenant observability platform using Grafana, Mimir, Loki, Tempo, Pyroscope,
Alloy, and Prometheus, supporting distributed systems with high-cardinality telemetry.
Designed backend services in Go and Python to ingest, enrich, and route telemetry at scale, enabling fine-grained slicing
across tenants, regions, and compliance domains.
Built a telemetry enrichment gateway (FastAPI + Go) that injects contextual metadata into OpenTelemetry spans and logs,
enabling advanced TraceQL / LogQL correlation and faster root cause analysis.
Led technical direction for observability strategy, partnering with platform, security, and product stakeholders to
standardize instrumentation, SLOs, and alerting MTTR by up to 62%.
Authored technical proposal for standardized OpenTelemetry instrumentation across enterprise microservices,
recommending ddtrace SDK + OTel API approach for vendor-neutral code with full Datadog APM features.
Designed distributed tracing architecture implementing W3C Trace Context propagation across FastAPI services,
enabling end-to-end request correlation with business context.
Implemented OpenTelemetry instrumentation patterns including custom span creation, span events for checkpoints,
baggage propagation for cross-service context, and semantic conventions for consistent attribute naming.
Evaluated trade-offs between Pure OpenTelemetry SDK and ddtrace SDK + OpenTelemetry API, balancing multi-
backend flexibility against Datadog-specific features (Dynamic Instrumentation, Code Hotspots, Continuous Profiler).
Engineered Dynamic service orchestration platform implementing Factory and Adapter design patterns to abstract
complex compliance logic from business logic, ensuring scalable addition of new network products. Resulting in $1.8M in
savings.Software Developer II | Spectrum EnterpriseJune 2025 - PresentFocus: Automation, Cloud-Native Development & Cost Optimization
Developed and operated cloud-native microservices deployed to Kubernetes, supporting high-availability enterprise workflows.
Refactored legacy automation into containerized, event-driven services, improving reliability and deployment velocity.
Delivered $343K annual operational savings through backend automation and service orchestration improvements.Software Developer I | Spectrum EnterpriseJune 2022 - June 2025Previous Experience
Leadership & Communication: Led sales and operations teams, developing a "customer-first" approach to problem-solving.
(Highly relevant for Solutions Engineering roles: demonstrates ability to translate technical concepts to business value and
manage stakeholder expectations.)Store Manager | VerizonAugust 2018 - June 2022
TECHNICAL EXPERTISETechnical Pre-Sales & Customer Enablement
Technical Discovery, Demos & POCs
Competitive Positioning (Grafana vs. Datadog / SaaS APMs)
Executive & Stakeholder Communication
Remote, Cross-Functional Collaboration
Full-Stack Development
NestJS, React 18, TypeScript, TanStack Query, Zustand
Prisma ORM, PostgreSQL, Redis
Real-time WebSockets (Socket.io)
Form Validation (Zod, class-validator)
Component Libraries (Radix UI, Tailwind CSS)
Geospatial & Time-Series Data PostGIS (ST_Contains, ST_IsValid,
geography types) TimescaleDB (hypertables, time-series
optimization)
Mapbox GL JS, MapboxDraw (polygon editing, layer management)
GeoJSON processing and validationObservability & Instrumentation
Grafana Cloud & Enterprise (Mimir, Loki, Tempo,
Prometheus, Alloy)
OpenTelemetry (OTel API, OTel SDK, OTLP Protocol)
Datadog APM
Distributed Tracing, Logs & Metrics
W3C Trace Context & Baggage Propagation
Semantic Conventions & Custom Span Attributes
Context Propagation (Async Boundaries, Message
Queues)
AWS IoT Core (Thing Types, Policies, Topic Rules)
MQTT telemetry ingestion and processing
Equipment telemetry deduplication and fault detection
Cloud & Infrastructure
AWS CDK (Infrastructure as Code)
AWS RDS (PostgreSQL with extensions)
AWS ElastiCache (Redis), S3, Secrets Manager
AWS Lambda, CodePipeline, CodeBuild
Kubernetes & Docker Terraform, GitLab CI/CD
TECHNICAL PROJECTSFarm Management Platform | NestJS, React, AWS CDK, PostgreSQL, IoT Core
Comprehensive agricultural technology platform integrating IoT telemetry, predictive analytics, financial tracking, and workforce
management. Key technical challenges solved:
Multi-Tenant Architecture Implemented AsyncLocalStorage-based tenant isolation with NestJS interceptors, ensuring data segregation
across farm organizations without query-level filtering overhead.
Geospatial Data Processing: Built polygon validation service using PostGIS ST_IsValid and ST_Contains for field boundary management,
zone containment verification, and self-intersection detection.
IoT Telemetry Pipeline: Designed AWS IoT Core integration with Lambda processors for real-time equipment telemetry ingestion,
including 5-second deduplication windows and automatic fault code alerting.
AI-Powered Crop Recommendations: Integrated Anthropic Claude API with structured prompt engineering to generate crop
suggestions based on soil quality, weather patterns, market prices, and historical yields.
Time-Series Optimization: Leveraged TimescaleDB hypertables for efficient storage and querying of high-frequency telemetry readings
and weather data. Interactive Map Editor: Built Mapbox GL JS integration with MapboxDraw for real-time polygon drawing, editing, and
layer management with soil quality visualization.
Financial Analytics Engine: Developed profitability analysis service with ROI by zone, season-over-season comparisons, and break-even
price calculations.
Enterprise Observability Platform | Grafana, Loki, Tempo, Prometheus, AWS EKS
Production-grade monitoring solution implementing the full LGTM stack.
Configured Alloy for scrape/push architecture, implemented traceID-to-log correlation, and designed custom dashboards for
engineering and executive views.
Telemetry Gateway & Correlation Engine | Go, Python, OpenTelemetry
A middleware service that intercepts and enriches telemetry data. It injects context (Product ID, Region, Compliance Status) into OTel
spans and logs, allowing for high-cardinality filtering and precise root cause analysis within Grafana.
OpenTelemetry Instrumentation Standard | Python, FastAPI, ddtrace, OTel API
Authored comprehensive technical proposal and implementation guide for standardizing distributed tracing across enterprise
microservices. Designed architecture using ddtrace SDK + OTel API approach, enabling vendor-neutral instrumentation code while
preserving full Datadog APM features. Implemented W3C Trace Context propagation, custom span attributes for business context
(circuit_id, customer_name, service_type), span events for operation checkpoints, and baggage propagation for cross-service context
sharing.
EDUCATION & CERTIFICATIONSBachelor of Science in Computer Science | Texas State University (2020 – 2024)
AWS Solutions Architect Associate | In Progress (Target: February 2026)
AWS Certified DevOps Professional | In Progress (Target: April 2026)
GitLab Certified CI/CD Associate 