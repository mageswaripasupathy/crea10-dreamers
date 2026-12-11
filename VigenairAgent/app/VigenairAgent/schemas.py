from typing import List

from pydantic import BaseModel, Field


class SelectedScene(BaseModel):
    start_time: float = Field(
        description="Start timestamp in seconds. Must be copied exactly from a "
        "timestamp present in the input frame/transcript data, never invented."
    )
    end_time: float = Field(
        description="End timestamp in seconds. Must be copied exactly from a "
        "timestamp present in the input frame/transcript data, never invented."
    )
    reason: str = Field(description="Why this scene was selected.")
    purpose: str = Field(
        description="The narrative/marketing purpose this scene serves, "
        "e.g. 'Attract', 'Explain', 'Call to action'."
    )


class VideoAnalysisResult(BaseModel):
    video_summary: str = Field(
        description="Short description of the video's storyline, based only "
        "on the provided input data."
    )
    selected_scenes: List[SelectedScene]
    target_duration: int
    aspect_ratio: str
    creative_rationale: str = Field(
        description="Explanation of why these scenes, in this order, satisfy "
        "the creative prompt and target duration while preserving the "
        "original campaign message."
    )


class TranslationResult(BaseModel):
    translations: List[str] = Field(
        description="Translated lines, in the exact same order as the input "
        "lines - one translation per input line, same length as the input."
    )
