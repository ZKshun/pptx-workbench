from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, PositiveInt, StringConstraints


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Asset(Record):
    path: Text
    description: Text
    width: PositiveInt
    height: PositiveInt
    image_type: Literal["diagram", "photograph", "illustration"]
    fit_mode: Literal["contain", "cover"]
    visual_focus: Text


class Section(Record):
    id: Text
    title: Text
    points: list[Text] = Field(min_length=1)


class SourceRef(Record):
    source_id: Text
    locator: Text


class Page(Record):
    page_id: Text
    revision: PositiveInt
    title: Text
    intent: Text
    teaching_goal: Text
    sections: list[Section] = Field(min_length=1)
    asset_ids: list[Text] = []
    table: list[list[Text]] | None = None
    required_terms: list[Text] = []
    speaker_notes: Text
    source_refs: list[SourceRef] = Field(min_length=1)


class Lesson(Record):
    lesson_id: Text
    version: Text
    title: Text
    audience: Text
    unit: Text
    sources: dict[Text, Text]
    assets: dict[Text, Asset]
    pages: list[Page] = Field(min_length=1)


class Slot(Record):
    object_name: Text
    type: Literal["text", "image", "table"]
    visual_role: Literal["title", "heading", "primary_focus", "supporting", "illustration", "data"]
    content_guidance: Text
    font_size: PositiveFloat | None = None
    width_pt: PositiveFloat | None = None
    height_pt: PositiveFloat | None = None
    aspect_ratio: PositiveFloat | None = None
    max_lines: PositiveInt | None = None
    line_chars: PositiveInt | None = None
    rows: PositiveInt | None = None
    columns: PositiveInt | None = None


class Sample(Record):
    sample_id: Text
    name: Text
    source_slide: PositiveInt
    suitable_for: list[Text]
    content_structure: Text
    section_count: PositiveInt
    supported_elements: list[Text]
    required_image_count: int = Field(ge=0)
    preview: Text
    slots: dict[Text, Slot]


class Manifest(Record):
    theme_id: Text
    version: Text
    name: Text
    template_file: Text
    samples: list[Sample] = Field(min_length=1)


class Design(Record):
    page_id: Text
    sample_id: Text
    selection_reason: Text
    presentation_strategy: Text


class Plan(Record):
    pages: list[Design]


class Draft(Record):
    bindings: dict[Text, Text]
    assets: dict[Text, Text]
    speaker_notes: str
    overrides: dict[Text, Text]


class Production(Design):
    revision: PositiveInt
    based_on_content_revision: PositiveInt
    theme_id: Text
    theme_version: Text
    bindings: dict[Text, Text | list[list[Text]]]
    assets: dict[Text, Text]
    speaker_notes: Text
    overrides: dict[Text, Text]
