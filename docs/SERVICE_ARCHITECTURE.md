# LMDistill Service Architecture - CLI + Background Service

## Current Problem

The current architecture has everything in one process, which doesn't work well for production:

- ❌ CLI and service logic are mixed
- ❌ No separation between runtime (A/B routing, judging) and management (CLI commands)
- ❌ Hard to integrate with different frameworks (FastAPI, gRPC, etc.)
- ❌ No way to scale the judging workers independently

## Proposed Architecture

Split LMDistill into **3 components**:

1. **Background Service** (`lmdistilld`) - Always running, handles A/B routing and judging
2. **CLI Client** (`lmdistill`) - Management interface, communicates with service via NNG
3. **Integration Libraries** - REST/gRPC/Python SDKs for application integration

---

## Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────────────┐
│                           YOUR APPLICATION                               │
│  (llmprogram, FastAPI, gRPC service, Django, etc.)                      │
└────────────────┬────────────────────┬──────────────────────────────────┘
                 │                     │
                 │ REST/gRPC          │ Python SDK (optional)
                 │                     │
                 ▼                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                      LMDISTILL BACKGROUND SERVICE                        │
│                           (lmdistilld)                                   │
│                                                                          │
│  ┌────────────────────┐  ┌────────────────────┐  ┌──────────────────┐ │
│  │   REST API         │  │   gRPC API         │  │   Python SDK     │ │
│  │   (FastAPI)        │  │   (grpc-python)    │  │   (direct call)  │ │
│  └────────┬───────────┘  └────────┬───────────┘  └────────┬─────────┘ │
│           │                        │                        │           │
│           └────────────────────────┴────────────────────────┘           │
│                                    │                                    │
│                          ┌─────────▼──────────┐                        │
│                          │  Router API        │                        │
│                          │  - select_model()  │                        │
│                          │  - execute()       │                        │
│                          └─────────┬──────────┘                        │
│                                    │                                    │
│         ┌──────────────────────────┼──────────────────────────┐        │
│         │                          │                           │        │
│    ┌────▼─────┐          ┌────────▼────────┐       ┌─────────▼──────┐│
│    │ A/B      │          │ Shadow          │       │ Judge Workers  ││
│    │ Router   │          │ Executor        │       │ (async pool)   ││
│    └──────────┘          └─────────────────┘       └────────────────┘│
│         │                          │                        │          │
│         └──────────────────────────┴────────────────────────┘          │
│                                    │                                    │
│                          ┌─────────▼──────────┐                        │
│                          │  ProgramRegistry   │                        │
│                          │  (DuckDB)          │                        │
│                          └────────────────────┘                        │
│                                                                          │
│  ┌─────────────────────────────────────────────────────────────────┐  │
│  │                      NNG IPC Interface                           │  │
│  │  (for CLI communication: rep/req pattern)                        │  │
│  └───────────────────────────────────┬─────────────────────────────┘  │
└──────────────────────────────────────┼────────────────────────────────┘
                                       │
                                       │ NNG IPC
                                       │
┌──────────────────────────────────────▼────────────────────────────────┐
│                         LMDISTILL CLI                                  │
│                         (lmdistill)                                    │
│                                                                         │
│  Commands:                                                             │
│  - lmdistill status          (sends request via NNG)                  │
│  - lmdistill register        (sends request via NNG)                  │
│  - lmdistill run             (sends request via NNG)                  │
│  - lmdistill metrics         (sends request via NNG)                  │
│  - lmdistill promote         (sends request via NNG)                  │
│  - lmdistill rollback        (sends request via NNG)                  │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## Component Details

### 1. Background Service (`lmdistilld`)

**Purpose**: Always-running daemon that handles runtime operations.

**Responsibilities**:
- A/B routing (select which model to use)
- Shadow execution (run teacher + student in parallel)
- Async judging (queue + workers)
- Distillation cycle execution (weekly fine-tuning)
- Metrics aggregation

**APIs Exposed**:

#### REST API (Port 8765)
```
POST /api/v1/select_model
POST /api/v1/execute
POST /api/v1/record_judgment
GET  /api/v1/status
GET  /api/v1/metrics
```

#### gRPC API (Port 50051)
```
rpc SelectModel(SelectModelRequest) returns (SelectModelResponse)
rpc Execute(ExecuteRequest) returns (ExecuteResponse)
rpc RecordJudgment(JudgmentRequest) returns (JudgmentResponse)
```

#### Python SDK (in-process)
```python
from lmdistill.client import LMDistillClient

client = LMDistillClient("http://localhost:8765")
model, variant_id = await client.select_model(program_name, request_id)
```

#### NNG IPC Interface (for CLI)
```
ipc:///tmp/lmdistill.ipc (REP/REQ pattern)

Commands:
- STATUS
- REGISTER_PROGRAM
- RUN_CYCLE
- GET_METRICS
- PROMOTE_VARIANT
- ROLLBACK_VARIANT
```

**Configuration**:
```yaml
# lmdistilld.yaml
service:
  db_path: "lmdistill.duckdb"

  rest_api:
    enabled: true
    host: "0.0.0.0"
    port: 8765

  grpc_api:
    enabled: true
    host: "0.0.0.0"
    port: 50051

  nng_ipc:
    enabled: true
    socket_path: "/tmp/lmdistill.ipc"

  judge_workers:
    pool_size: 10
    max_queue_size: 10000
```

---

### 2. CLI Client (`lmdistill`)

**Purpose**: Management interface for operators.

**Communication**: NNG IPC (fast, local-only)

**Commands**:

```bash
# Daemon management
lmdistill start          # Start background service
lmdistill stop           # Stop background service
lmdistill restart        # Restart background service
lmdistill status         # Service status + program status

# Program management
lmdistill register <program> --model <model> --daily-requests <n>
lmdistill list           # List all programs

# Distillation operations
lmdistill run            # Trigger distillation cycle
lmdistill jobs           # List fine-tuning jobs

# Metrics & monitoring
lmdistill metrics <program> --days 7
lmdistill export --format csv

# Variant management
lmdistill promote <program> <variant_id>
lmdistill rollback <program>
```

**Implementation**:
```python
# cli.py

import pynng

async def send_command(command: str, args: dict) -> dict:
    """Send command to service via NNG."""
    with pynng.Req0() as sock:
        sock.dial("ipc:///tmp/lmdistill.ipc")

        request = {
            "command": command,
            "args": args,
        }

        sock.send(json.dumps(request).encode())
        response = sock.recv()

        return json.loads(response.decode())

@click.command()
def status():
    """Get service status."""
    response = asyncio.run(send_command("STATUS", {}))

    # Display formatted output
    click.echo(f"Service: {response['service_status']}")
    click.echo(f"Programs: {len(response['programs'])}")
    # ...
```

---

### 3. Integration Libraries

#### 3.1 REST API (for any language)

**Endpoint**: `POST /api/v1/select_model`

**Request**:
```json
{
  "program_name": "sentiment_analysis",
  "request_id": "req-abc123"  // Can be user_id, session_id, anything
}
```

**Response**:
```json
{
  "model_name": "gpt-4o-mini",
  "variant_id": null,  // or "variant-abc123" if in A/B test
  "is_baseline": true
}
```

**Endpoint**: `POST /api/v1/execute`

**Request**:
```json
{
  "program_name": "sentiment_analysis",
  "request_id": "req-abc123",
  "inputs": {"text": "This product is great!"},
  "teacher_result": {"sentiment": "positive"},
  "student_result": {"sentiment": "positive"},
  "variant_id": "variant-abc123"
}
```

**Response**:
```json
{
  "status": "queued_for_judging",
  "execution_id": "exec-xyz789"
}
```

**Example Integration (curl)**:
```bash
# Select model
curl -X POST http://localhost:8765/api/v1/select_model \
  -H "Content-Type: application/json" \
  -d '{
    "program_name": "sentiment_analysis",
    "request_id": "user-123"
  }'

# Returns: {"model_name": "gpt-4o-mini", "variant_id": null}
```

**Example Integration (Python)**:
```python
import httpx

async def sentiment_analysis(text: str, user_id: str):
    # 1. Select model
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            "http://localhost:8765/api/v1/select_model",
            json={
                "program_name": "sentiment_analysis",
                "request_id": user_id,
            }
        )
        data = resp.json()
        model = data["model_name"]
        variant_id = data["variant_id"]

    # 2. Execute (your existing logic)
    if variant_id:
        # Run both teacher and student
        teacher_result = await call_openai("gpt-4o-mini", text)
        student_result = await call_openai(model, text)

        # Report for judging
        await client.post(
            "http://localhost:8765/api/v1/execute",
            json={
                "program_name": "sentiment_analysis",
                "request_id": user_id,
                "inputs": {"text": text},
                "teacher_result": teacher_result,
                "student_result": student_result,
                "variant_id": variant_id,
            }
        )

        return student_result
    else:
        # Just baseline
        return await call_openai(model, text)
```

#### 3.2 gRPC API (for high-performance)

**Proto Definition** (`lmdistill.proto`):
```protobuf
syntax = "proto3";

package lmdistill;

service LMDistill {
  rpc SelectModel(SelectModelRequest) returns (SelectModelResponse);
  rpc Execute(ExecuteRequest) returns (ExecuteResponse);
}

message SelectModelRequest {
  string program_name = 1;
  string request_id = 2;
}

message SelectModelResponse {
  string model_name = 1;
  optional string variant_id = 2;
  bool is_baseline = 3;
}

message ExecuteRequest {
  string program_name = 1;
  string request_id = 2;
  map<string, string> inputs = 3;
  map<string, string> teacher_result = 4;
  map<string, string> student_result = 5;
  string variant_id = 6;
}

message ExecuteResponse {
  string status = 1;
  string execution_id = 2;
}
```

**Example Integration (Python)**:
```python
import grpc
import lmdistill_pb2
import lmdistill_pb2_grpc

async def sentiment_analysis(text: str, user_id: str):
    async with grpc.aio.insecure_channel('localhost:50051') as channel:
        stub = lmdistill_pb2_grpc.LMDistillStub(channel)

        # Select model
        response = await stub.SelectModel(
            lmdistill_pb2.SelectModelRequest(
                program_name="sentiment_analysis",
                request_id=user_id,
            )
        )

        model = response.model_name
        variant_id = response.variant_id

        # Execute...
```

**Example Integration (Go)**:
```go
import (
    pb "github.com/yourorg/lmdistill/proto"
    "google.golang.org/grpc"
)

func SentimentAnalysis(text, userID string) (string, error) {
    conn, _ := grpc.Dial("localhost:50051", grpc.WithInsecure())
    defer conn.Close()

    client := pb.NewLMDistillClient(conn)

    // Select model
    resp, _ := client.SelectModel(context.Background(), &pb.SelectModelRequest{
        ProgramName: "sentiment_analysis",
        RequestId:   userID,
    })

    // Execute...
}
```

#### 3.3 Python SDK (for llmprogram and Python apps)

**Direct in-process** or **HTTP client**:

```python
from lmdistill.client import LMDistillClient

# Option 1: HTTP client (recommended)
client = LMDistillClient("http://localhost:8765")

# Option 2: In-process (if service running in same process)
# client = LMDistillClient(registry=registry, router=router)

async def sentiment_analysis(text: str, user_id: str):
    # Select model
    model, variant_id = await client.select_model(
        program_name="sentiment_analysis",
        request_id=user_id,
    )

    # Execute with shadow if variant
    if variant_id:
        result = await client.execute_with_shadow(
            program_name="sentiment_analysis",
            request_id=user_id,
            variant_id=variant_id,
            teacher_fn=lambda: call_openai("gpt-4o-mini", text),
            student_fn=lambda: call_openai(model, text),
            inputs={"text": text},
        )
    else:
        result = await call_openai(model, text)

    return result
```

---

## Request ID (not User ID)

**Key Point**: We don't need user_id specifically. Any ID works for consistent A/B assignment:

- `user_id` - For user-level experiments
- `session_id` - For session-level experiments
- `request_id` - For request-level (random assignment)
- `tenant_id` - For multi-tenant apps
- `device_id` - For mobile apps
- `ip_hash` - For anonymous apps

**Hash-based assignment**:
```python
def select_variant(program_name: str, request_id: str) -> Optional[str]:
    """Consistent assignment based on any ID."""
    hash_input = f"{program_name}:{request_id}"
    hash_value = hashlib.md5(hash_input.encode()).hexdigest()
    hash_int = int(hash_value[:8], 16)
    bucket = (hash_int % 100) / 100.0  # 0.0 to 1.0

    # Get traffic allocation for this program
    allocations = get_traffic_allocations(program_name)

    cumulative = 0.0
    for alloc in allocations:
        cumulative += alloc.traffic_percentage
        if bucket < cumulative:
            return alloc.variant_id

    return None  # Baseline
```

---

## Implementation Plan

### Phase 1: Split Service & CLI

**Week 1**: Service Daemon
- ✅ Create `lmdistilld` daemon
- ✅ REST API with FastAPI
- ✅ NNG IPC interface for CLI
- ✅ Systemd service file

**Week 2**: CLI Client
- ✅ Refactor CLI to use NNG IPC
- ✅ Daemon management commands (start/stop/restart)
- ✅ All existing commands via NNG

### Phase 2: Integration APIs

**Week 3**: REST API Polish
- ✅ Complete REST API documentation
- ✅ OpenAPI spec
- ✅ Example integrations (curl, Python, Node.js)

**Week 4**: gRPC API
- ✅ Proto definitions
- ✅ gRPC server
- ✅ Example integrations (Python, Go, Java)

### Phase 3: Python SDK

**Week 5**: Client SDK
- ✅ LMDistillClient (HTTP-based)
- ✅ Helper functions for common patterns
- ✅ Integration with llmprogram

---

## File Structure (After Split)

```
lmdistill/
├── lmdistill/
│   ├── __init__.py
│   ├── core/                    # Core logic (shared)
│   │   ├── models.py
│   │   ├── registry.py
│   │   ├── shadow_executor.py
│   │   ├── ab_router.py
│   │   └── coordinator.py
│   │
│   ├── service/                 # Background service
│   │   ├── __init__.py
│   │   ├── daemon.py            # Main daemon
│   │   ├── rest_api.py          # FastAPI routes
│   │   ├── grpc_api.py          # gRPC server
│   │   ├── nng_ipc.py           # NNG IPC handler
│   │   └── worker_pool.py       # Judge workers
│   │
│   ├── cli/                     # CLI client
│   │   ├── __init__.py
│   │   ├── client.py            # NNG client
│   │   └── commands.py          # CLI commands
│   │
│   └── client/                  # Python SDK
│       ├── __init__.py
│       ├── http_client.py       # HTTP client
│       └── helpers.py           # Helper functions
│
├── proto/                       # gRPC definitions
│   └── lmdistill.proto
│
├── examples/
│   ├── rest_integration.py
│   ├── grpc_integration.py
│   └── sdk_integration.py
│
└── scripts/
    ├── lmdistilld              # Daemon starter script
    └── systemd/
        └── lmdistill.service   # Systemd service
```

---

## Deployment Models

### Model 1: Single Server (Development)

```
┌────────────────────────────┐
│     Your App               │
│  (port 8000)               │
└────────┬───────────────────┘
         │ HTTP
         ▼
┌────────────────────────────┐
│  LMDistill Service         │
│  (port 8765)               │
│  - REST API                │
│  - Judge workers (10)      │
│  - DuckDB                  │
└────────────────────────────┘
```

### Model 2: Distributed (Production)

```
┌────────────────┐  ┌────────────────┐  ┌────────────────┐
│  Your App 1    │  │  Your App 2    │  │  Your App 3    │
└────────┬───────┘  └────────┬───────┘  └────────┬───────┘
         │                   │                    │
         │                   │ HTTP/gRPC          │
         └───────────────────┼────────────────────┘
                             ▼
                    ┌────────────────────┐
                    │  Load Balancer     │
                    └────────┬───────────┘
                             │
         ┌───────────────────┼───────────────────┐
         ▼                   ▼                   ▼
┌────────────────┐  ┌────────────────┐  ┌────────────────┐
│ LMDistill 1    │  │ LMDistill 2    │  │ LMDistill 3    │
│ - REST API     │  │ - REST API     │  │ - REST API     │
│ - Judge pool   │  │ - Judge pool   │  │ - Judge pool   │
└────────┬───────┘  └────────┬───────┘  └────────┬───────┘
         │                   │                    │
         └───────────────────┼────────────────────┘
                             ▼
                    ┌────────────────────┐
                    │  Shared Database   │
                    │  (PostgreSQL)      │
                    └────────────────────┘
```

---

## Questions to Discuss

### 1. NNG vs Other IPC?

**NNG Pros**:
- ✅ Fast (local IPC)
- ✅ Simple REQ/REP pattern
- ✅ Works well for CLI ↔ Service

**Alternatives**:
- Unix sockets (simpler, but less features)
- Redis (need external dependency)
- Direct HTTP (slower for local CLI)

**Recommendation**: Start with NNG for CLI, keep HTTP/gRPC for application integration.

### 2. Database for Production?

**Current**: DuckDB (file-based, single-writer)

**For distributed deployment**:
- PostgreSQL (multi-writer, ACID)
- MySQL
- CockroachDB (distributed SQL)

**Recommendation**: Support both via adapter pattern.

### 3. Judge Worker Pool?

**Options**:
- In-process async workers (simple, limited)
- Celery + Redis (standard, more overhead)
- RQ (simpler than Celery)
- Custom queue + workers (full control)

**Recommendation**: Start with in-process, add Celery for scale.

### 4. Authentication?

**For REST/gRPC APIs**:
- API keys (simple)
- JWT tokens (standard)
- mTLS (for gRPC)

**Recommendation**: API keys initially, JWT for multi-tenant.

---

## Summary

**Proposed Architecture**:
1. ✅ Split into `lmdistilld` (service) + `lmdistill` (CLI)
2. ✅ Service exposes REST + gRPC + Python SDK
3. ✅ CLI communicates via NNG IPC (fast, local)
4. ✅ Applications integrate via REST/gRPC/SDK
5. ✅ Request ID (not user ID) - any ID works
6. ✅ Scales horizontally with shared database

**Next Steps**:
1. Discuss and refine architecture
2. Decide on IPC mechanism (NNG vs alternatives)
3. Decide on database for production (add PostgreSQL adapter?)
4. Implement Phase 1 (service/CLI split)

What do you think? Any concerns or suggestions?
