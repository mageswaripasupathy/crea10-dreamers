"""Client for invoking the deployed Strands Video Analysis Agent.

Uses the `bedrock-agentcore` data-plane client (NOT `bedrock-agentcore-control`,
which is for managing resources) to call the running AgentCore Runtime.
"""

import json
import uuid
from typing import Any, Dict

import boto3

import config as ConfigService


def select_scenes(
    frames: list,
    transcript: list,
    target_duration: int,
    aspect_ratio: str,
    creative_prompt: str,
) -> Dict[str, Any]:
  """Invokes the deployed agent and returns its structured JSON response."""
  if not ConfigService.AGENT_RUNTIME_ARN:
    raise RuntimeError(
        "VIDEO_AGENT_RUNTIME_ARN is not set - deploy the agent first "
        "(agentcore deploy in the VigenairAgent project) and set this env var "
        "to its runtime ARN."
    )

  client = boto3.client("bedrock-agentcore", region_name=ConfigService.AWS_REGION)
  payload = {
      "frames": frames,
      "transcript": transcript,
      "target_duration": target_duration,
      "aspect_ratio": aspect_ratio,
      "creative_prompt": creative_prompt,
  }

  response = client.invoke_agent_runtime(
      agentRuntimeArn=ConfigService.AGENT_RUNTIME_ARN,
      runtimeSessionId=f"{uuid.uuid4()}-{uuid.uuid4()}",
      contentType="application/json",
      accept="application/json",
      payload=json.dumps(payload).encode("utf-8"),
  )
  body = response["response"].read()
  result = json.loads(body.decode("utf-8"))
  if "error" in result:
    raise ValueError(f"Agent returned an error: {result['error']}")
  return result


def translate_lines(lines: list, language: str) -> list:
  """Invokes the same deployed agent's text-localization task (payload shape
  with 'lines' instead of 'frames' routes it there - see VigenairAgent's
  main.py) to translate on-screen caption/text-patch lines."""
  if not lines:
    return []
  if not ConfigService.AGENT_RUNTIME_ARN:
    raise RuntimeError(
        "VIDEO_AGENT_RUNTIME_ARN is not set - deploy the agent first "
        "(agentcore deploy in the VigenairAgent project) and set this env var "
        "to its runtime ARN."
    )

  client = boto3.client("bedrock-agentcore", region_name=ConfigService.AWS_REGION)
  payload = {"lines": lines, "language": language}

  response = client.invoke_agent_runtime(
      agentRuntimeArn=ConfigService.AGENT_RUNTIME_ARN,
      runtimeSessionId=f"{uuid.uuid4()}-{uuid.uuid4()}",
      contentType="application/json",
      accept="application/json",
      payload=json.dumps(payload).encode("utf-8"),
  )
  body = response["response"].read()
  result = json.loads(body.decode("utf-8"))
  if "error" in result:
    raise ValueError(f"Agent returned an error: {result['error']}")
  translations = result["translations"]
  if len(translations) != len(lines):
    raise ValueError(
        f"Translation count mismatch: {len(lines)} lines in, {len(translations)} out"
    )
  return translations
