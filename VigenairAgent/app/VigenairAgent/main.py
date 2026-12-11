import json
from typing import Any, Dict, List

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from pydantic import ValidationError
from strands import Agent

from model.load import load_model
from prompts import SYSTEM_PROMPT, TRANSLATION_SYSTEM_PROMPT
from schemas import TranslationResult, VideoAnalysisResult

app = BedrockAgentCoreApp()
log = app.logger

VALID_TARGET_DURATIONS = (6, 15)
VALID_ASPECT_RATIOS = ("16:9", "9:16", "1:1", "4:5")


def _format_frames(frames: List[Dict[str, Any]]) -> str:
    return "\n".join(
        f"- [{frame.get('start_time')}s - {frame.get('end_time')}s] "
        f"{frame.get('description', '').strip()}"
        for frame in frames
    )


def _format_transcript(transcript: List[Dict[str, Any]]) -> str:
    if not transcript:
        return "(no transcript / no voice-over)"
    return "\n".join(
        f"- [{entry.get('start_time')}s - {entry.get('end_time')}s] "
        f"{entry.get('text', '').strip()}"
        for entry in transcript
    )


def _build_prompt(payload: Dict[str, Any]) -> str:
    frames = payload.get("frames", [])
    transcript = payload.get("transcript", [])
    target_duration = payload.get("target_duration")
    aspect_ratio = payload.get("aspect_ratio")
    creative_prompt = (payload.get("creative_prompt") or "").strip()

    if not frames:
        raise ValueError(
            "'frames' must be a non-empty list of scene descriptions with timestamps"
        )
    if target_duration not in VALID_TARGET_DURATIONS:
        raise ValueError(f"'target_duration' must be one of {VALID_TARGET_DURATIONS}")
    if aspect_ratio not in VALID_ASPECT_RATIOS:
        raise ValueError(f"'aspect_ratio' must be one of {VALID_ASPECT_RATIOS}")

    return f"""Analyse the following video ad data and select scenes for a new variant.

TARGET DURATION: {target_duration} seconds
ASPECT RATIO: {aspect_ratio}
CREATIVE PROMPT: {creative_prompt or "(none provided - preserve the original storyline and message)"}

SCENE / FRAME DESCRIPTIONS (the only source of visual information - timestamps in seconds):
{_format_frames(frames)}

TRANSCRIPT (the only source of spoken dialogue - timestamps in seconds):
{_format_transcript(transcript)}

Select scenes strictly from the timestamps listed above, order them logically, and respond using the required structured output schema.
"""


def _build_translation_prompt(payload: Dict[str, Any]) -> str:
    lines = payload.get("lines", [])
    language = (payload.get("language") or "").strip()

    if not lines:
        raise ValueError("'lines' must be a non-empty list of strings")
    if not language:
        raise ValueError("'language' is required")

    return f"""Translate each of the following {len(lines)} on-screen ad text lines \
into {language}.

Lines (JSON array, translate every element):
{json.dumps(lines, ensure_ascii=False)}

Respond using the required structured output schema: a `translations` array with \
exactly {len(lines)} entries, same order as the input lines above.
"""


def _is_ascii_alpha(text: str) -> bool:
    return any(c.isalpha() for c in text) and all(ord(c) < 128 for c in text)


def _untranslated_indices(lines: List[str], translations: List[str], language: str) -> List[int]:
    """Indices where the model echoed the source line back unchanged instead
    of actually translating it - the concrete failure mode behind "text not
    converted properly". The caller has already stripped every brand/product
    term out of `lines` before they ever reach this agent (see
    localizer.py's is_protected_text filtering), so there is no legitimate
    proper-noun exception left to account for here: any non-English target
    whose output is still identical (ignoring case/whitespace) to a source
    line with real alphabetic content is a missed translation, full stop."""
    if language.strip().lower() == "english":
        return []
    return [
        i for i, (src, out) in enumerate(zip(lines, translations))
        if src.strip() and src.strip().lower() == out.strip().lower() and _is_ascii_alpha(src)
    ]


def _build_retry_prompt(lines: List[str], language: str, indices: List[int]) -> str:
    retry_lines = [lines[i] for i in indices]
    return f"""Translate each of the following {len(retry_lines)} on-screen ad text \
lines into {language}. These were left untranslated (identical to the English \
source) in a previous attempt - that was wrong. None of these lines are brand or \
product names (those are never sent to you). Translate every line fully into \
{language} this time, with no exceptions.

Lines (JSON array, translate every element):
{json.dumps(retry_lines, ensure_ascii=False)}

Respond using the required structured output schema: a `translations` array with \
exactly {len(retry_lines)} entries, same order as the input lines above.
"""


async def _run_structured(agent: Agent, schema, prompt: str):
    # Bedrock tool-use occasionally returns a nested field serialized as a
    # JSON string instead of its real type, which fails Pydantic validation.
    # One retry clears this in practice; a second failure is treated as a
    # real error rather than retried indefinitely.
    try:
        return await agent.structured_output_async(schema, prompt)
    except ValidationError:
        log.warning("Structured output validation failed, retrying once...")
        return await agent.structured_output_async(schema, prompt)


@app.entrypoint
async def invoke(payload: Dict[str, Any], context: Any) -> Dict[str, Any]:
    # Payload shape decides the task: scene-selection payloads carry
    # 'frames'; text-localization payloads carry 'lines' + 'language'
    # instead. One deployed agent, two structured jobs - no separate
    # AgentCore Runtime needed just for translation.
    if "lines" in payload:
        log.info("Invoking Text Localization Agent...")
        try:
            prompt = _build_translation_prompt(payload)
        except ValueError as exc:
            return {"error": str(exc)}

        agent = Agent(model=load_model(), system_prompt=TRANSLATION_SYSTEM_PROMPT, tools=[])
        result = await _run_structured(agent, TranslationResult, prompt)
        if len(result.translations) != len(payload["lines"]):
            return {
                "error": (
                    f"Translation count mismatch: {len(payload['lines'])} lines in, "
                    f"{len(result.translations)} out"
                )
            }

        lines = payload["lines"]
        language = (payload.get("language") or "").strip()
        translations = list(result.translations)
        bad_indices = _untranslated_indices(lines, translations, language)
        if bad_indices:
            log.warning(
                "%d of %d lines came back untranslated, retrying just those...",
                len(bad_indices), len(lines),
            )
            retry_agent = Agent(model=load_model(), system_prompt=TRANSLATION_SYSTEM_PROMPT, tools=[])
            retry_prompt = _build_retry_prompt(lines, language, bad_indices)
            retry_result = await _run_structured(retry_agent, TranslationResult, retry_prompt)
            if len(retry_result.translations) == len(bad_indices):
                for idx, retranslated in zip(bad_indices, retry_result.translations):
                    translations[idx] = retranslated
            else:
                log.warning("Retry translation count mismatch, keeping original output.")

        return TranslationResult(translations=translations).model_dump()

    log.info("Invoking Video Analysis Agent...")
    try:
        prompt = _build_prompt(payload)
    except ValueError as exc:
        return {"error": str(exc)}

    agent = Agent(model=load_model(), system_prompt=SYSTEM_PROMPT, tools=[])
    result = await _run_structured(agent, VideoAnalysisResult, prompt)
    return result.model_dump()


if __name__ == "__main__":
    app.run()
