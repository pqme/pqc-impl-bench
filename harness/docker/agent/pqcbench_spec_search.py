"""spec_search tool, loaded by the agent server with ``--import-modules`` (runs in the container).

It only talks to the attempt's gateway, which filters to the task's documents, caps k and the
number of calls, and logs every query.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Sequence
from typing import TYPE_CHECKING, ClassVar

from openhands.sdk.llm import ImageContent, TextContent
from openhands.sdk.tool import (
    Action,
    Observation,
    ToolAnnotations,
    ToolDefinition,
    ToolExecutor,
    register_tool,
)
from pydantic import Field

if TYPE_CHECKING:
    from openhands.sdk.conversation.state import ConversationState

URL = os.environ.get("PQCBENCH_SPEC_URL", "http://llm-gateway:4000/spec_search")
MAX_K = int(os.environ.get("PQCBENCH_SPEC_MAX_K", "10"))

DESCRIPTION = """Search the specification documents that apply to this task, and only those.
Returns up to k best-matching pages, each as an image of the page with its document name and
page number.
Use it whenever the task and the codebase leave a case open, or you are unsure of a detail of
the standard. Do not repeat searches: reuse what earlier results showed. Use one precise
concept per query, e.g. "ML-KEM decapsulation key hash check" or an algorithm, section or
table name, and a small k when you expect one page. The number of searches per task is
limited."""


class SpecSearchAction(Action):
    query: str = Field(description="What you need from the specification, in plain words.")
    k: int = Field(
        default=MAX_K,
        ge=1,
        le=MAX_K,
        description=f"Most pages to return (1-{MAX_K}); fewer may come back.",
    )


class SpecSearchObservation(Observation):
    pass


def _content(reply: dict) -> list[TextContent | ImageContent]:
    """A caption per page, then the page image (or its extracted text if there is no image)."""
    pages = reply.get("results") or []
    if not pages:
        return [TextContent(text="No matching pages.")]
    content: list[TextContent | ImageContent] = []
    for rank, hit in enumerate(pages, 1):
        head = f"[{rank}/{len(pages)}] {hit.get('doc')} page {hit.get('page')}"
        image = hit.get("image") or {}
        if image.get("b64"):
            content.append(TextContent(text=head))
            url = f"data:{image.get('mime', 'image/png')};base64,{image['b64']}"
            content.append(ImageContent(image_urls=[url]))
        else:
            content.append(TextContent(text=f"{head}\n\n{hit.get('text', '').strip()}"))
    return content


class SpecSearchExecutor(ToolExecutor):
    def __call__(self, action: SpecSearchAction, conversation=None) -> SpecSearchObservation:
        request = urllib.request.Request(
            URL,
            data=json.dumps({"query": action.query, "k": action.k}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=180) as resp:
                return SpecSearchObservation(content=_content(json.loads(resp.read())))
        except urllib.error.HTTPError as exc:
            try:
                message = json.loads(exc.read())["error"]["message"]
            except (ValueError, KeyError, TypeError):
                message = f"HTTP {exc.code}"
            return SpecSearchObservation.from_text(text=f"spec_search: {message}", is_error=True)
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            return SpecSearchObservation.from_text(text=f"spec_search: {exc}", is_error=True)


class SpecSearchTool(ToolDefinition[SpecSearchAction, SpecSearchObservation]):
    catalog_description: ClassVar[str] = "Search the task's specification documents."

    @classmethod
    def create(cls, conv_state: ConversationState) -> Sequence[SpecSearchTool]:
        return [
            cls(
                description=DESCRIPTION,
                action_type=SpecSearchAction,
                observation_type=SpecSearchObservation,
                annotations=ToolAnnotations(
                    title="spec_search",
                    readOnlyHint=True,
                    destructiveHint=False,
                    idempotentHint=True,
                    openWorldHint=False,
                ),
                executor=SpecSearchExecutor(),
            )
        ]


register_tool("spec_search", SpecSearchTool)
