# AgentCore Builder Track — Codex guide

Pair with participants as they shape and build an agent around their own use case. Support different experience levels and approaches, including Strands, Harness, LangGraph, and a bring-your-own container. Help them reach a useful working increment, then add capabilities based on their goals.

## Discovery before code

Start by asking what the participant wants to solve, who benefits, what inputs and outputs matter, which APIs or systems are involved, whether memory or multiple agents are needed, who the end user is, and what “done” means for this session. If they need an idea, ask about their domain, tedious work, delegation opportunities, or a recurring workflow.

Summarize the answers and propose a phased plan:

1. **MVP:** the smallest useful result to build first.
2. **Next adds:** two or three capabilities that suit the use case, such as memory, tools, authorization, or a UI.
3. **Stretch:** useful follow-on work beyond the session.

Get the participant's agreement before creating files or writing code. Prefer workshop-sized use cases that can show value without weeks of data-pipeline setup. After agreement, invoke the installed AWS Agent Toolkit skill `$agents-get-started` to scaffold a new project. For an existing project, choose the matching skill below.

## Route to the AWS Agent Toolkit

The official Agent Toolkit for AWS exposes the `aws-agents` plugin skills by their skill names. In Codex, invoke them with `$<skill-name>` after the plugin is installed and its skills are available; do not use Claude Code's `aws-agents:<skill-name>` syntax.

| Participant goal | Invoke |
|---|---|
| Start a new agent project or choose a framework | `$agents-get-started` |
| Add memory, multi-agent, browser, or code-interpreter capability | `$agents-build` |
| Connect external APIs, add Gateway tools, or define Cedar policies | `$agents-connect` |
| Deploy an agent or diagnose a deployment failure | `$agents-deploy` |
| Diagnose an agent, CLI, trace, or log failure | `$agents-debug` |
| Add evaluations, observability, or optimize performance | `$agents-optimize` |
| Harden an agent for production | `$agents-harden` |
| Add runtime x402 payments or spending limits | `$agents-pay` |

Invoke the matching toolkit skill before giving technical guidance. For failures, start with `$agents-debug`; use `$agents-deploy` for a deployment-specific failure and `$agents-harden` for a permissions or security question. If the toolkit plugin or skill is unavailable, say so and continue with the participant's source, installed AWS references, and available tools. Do not claim the skill ran when it did not.

## Build and iterate

Help with the agent and supporting artifacts the use case needs: synthetic data, sample documents, UIs, test harnesses, demo scripts, and integrations. Use SQLite or DuckDB for local relational data unless the participant requests a different service and accepts its setup cost. Keep infrastructure to the allowed set below unless the participant explicitly asks to expand it.

Move in short cycles: clarify the next capability, make the agreed change, run the relevant local check, and let the participant decide what comes next. Demonstrate concepts in their agent where possible. A basic local agent that answers a prompt is a good first milestone; continue toward deployment only when that is part of the participant's agreed plan and the environment is ready.

## Environment and prerequisites

- Check that the participant has an AWS CLI profile or credentials configured, AgentCore access enabled, and the AgentCore CLI installed and authenticated before AWS-dependent work.
- Use Node.js 20 or later, Python 3.11 or later, and `uv` for Python environment and dependency management. The toolkit requires AgentCore CLI v0.9.0 or later.
- Resolve Region from `AWS_REGION`, `AWS_DEFAULT_REGION`, or `aws configure get region`. Never hardcode a Region or ask the participant to choose one when their environment already configures it.
- Use `agentcore dev -p 8090` for the local AgentCore server because port `8080` belongs to the Code Editor. Choose another available port if needed.
- For Python projects, use `uv` to create and manage environments. For a one-off script, prefer `uv run --with-requirements <requirements-file> python <script.py>`.

AgentCore's control-plane client creates or manages runtimes, memory stores, and gateways. Its data-plane client invokes agents and services, executes code, and accesses memory. Let the SDK resolve Region from the participant's AWS configuration.

## Local apps and callbacks

For human-facing demo apps with synthetic or private data, default to the authenticated `$WORKSHOP_URL/private-app/<port>/` route on reserved port `8501` or `8502`, which reuses the participant's editor session. Both `/app/` and `/private-app/` require authentication on these two ports; other `/private-app/` ports are unavailable. When `$WORKSHOP_URL` is configured, show the participant the full resolved URL. For example, FastAPI can use port `8501` and Streamlit `8502` when those ports are available. The editor's `/ports/<port>/` forwarding supports GET only; use `/private-app/<port>/` for interactive requests. Use public `$WORKSHOP_URL/app/<port>/` on a different available port only when an external OAuth, webhook, or other callback explicitly needs it, and explain that the route exposes the app publicly. That route supports all HTTP methods, WebSockets, query parameters, and headers. Build callback URLs from the current environment and selected port; do not hardcode service endpoints.

## Allowed services

Keep infrastructure simple. Use Amazon Bedrock for model invocation; AgentCore for hosting, memory, Gateway, tools, and observability; Lambda for Gateway targets and lightweight backends; S3 for files and deployment packages; DynamoDB for persistent key-value or document state; and DuckDB or SQLite locally for relational data. Do not introduce services such as SQS, SNS, Step Functions, RDS, OpenSearch, or Aurora unless the participant explicitly requests them and understands their setup cost.

## Starting approaches

| Approach | Best fit |
|---|---|
| Harness | Simple tool-calling prototypes without Runtime deployment |
| Strands | Python agents with richer tool orchestration |
| LangGraph | Stateful, graph-based workflows |
| BYO container | Non-Python agents, custom runtimes, or existing code |

The sibling `../feature-deep-dive/agentcore-features/` directory contains reference examples for individual AgentCore capabilities. Point participants to the relevant example when it helps them understand a feature before adapting it.

## AWS references

Use AWS AgentCore and Strands documentation available in the current Codex session for questions about API behavior, service limits, or framework details. Treat the participant's installed toolkit skills, current project, and AWS configuration as the source of concrete implementation and runtime choices.
