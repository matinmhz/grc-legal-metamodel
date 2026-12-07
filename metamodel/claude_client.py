"""Send a legal text to Claude with the extraction prompt and get one data set back."""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass
from pathlib import Path

import anthropic
from dotenv import dotenv_values

from .schema import EXTRACTION_SCHEMA

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
PROMPT_FILE = ROOT / "data" / "Prompt_norm_to_excel_v2.md"
# Sonnet: half the price of Opus, still strong at careful structured extraction.
DEFAULT_MODEL = "claude-sonnet-5-5"

# The prompt was written for a chat assistant that writes files. Here the application
# writes the files from the returned data set, so this note maps the prompt onto it.
APP_NOTE = """

## How this application uses the prompt

You are called by the application "GRC legal metamodel explorer", not in a chat.
Follow the prompt above for the model, its rules, the procedure and the review.
Do not create files and do not call tools. Return the single data set as JSON
that matches the given schema. The application builds the units workbook, the
YAML file, the review workbook and the Overlaps sheet from it, so all of them
stay identical.

- `law`, `levels`, `units`, `relations` and `labels` are the sheets and YAML keys of the prompt.
- `attributes`: one row per value, as on the Attributes sheet.
- `law.overlap_excluded_articles`: the article keys (CODE-number, for example
  LAW-2) of the scope article and the definitions article, if any.
- `review`: the findings of the review (review workbook). `limits`: its Limits sheet.
- `reply`: the reply to the user, as in "Reply to the user", in plain text with
  "- " bullets. Do not mention sending files.
- Use the model name given by the user only as a hint for `law.code` and `law.title`;
  the code must be letters, digits or underscores.
- Give every level and unit that the relations use. Every relation must point to
  units that exist in `units`.
"""


class ExtractionError(RuntimeError):
    """A failure to show to the user as is."""


@dataclass
class Source:
    """What the user gave: free text and optionally one uploaded file."""
    name: str
    text: str
    file_name: str | None = None
    file_bytes: bytes | None = None
    file_type: str | None = None


def settings() -> dict:
    """Read .env on every call, so a key added while the server runs is used next time."""
    values = {**{k: v for k, v in dotenv_values(ENV_FILE).items() if v}}
    get = lambda key, default=None: (values.get(key) or os.environ.get(key) or default)
    return {
        "api_key": get("ANTHROPIC_API_KEY"),
        "model": get("EXTRACT_MODEL", DEFAULT_MODEL),
        "effort": get("EXTRACT_EFFORT", "high"),
        "max_tokens": int(get("EXTRACT_MAX_TOKENS", "128000")),
    }


def credential_source(config: dict) -> str | None:
    """Where the credentials will come from, for the page; None when there are none."""
    if config["api_key"]:
        return "API key in .env"
    if os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return "ANTHROPIC_AUTH_TOKEN"
    config_dir = Path(os.environ.get("ANTHROPIC_CONFIG_DIR") or Path.home() / ".config" / "anthropic")
    if any((config_dir / "credentials").glob("*.json")):
        return "ant auth login"
    return None


def system_prompt() -> str:
    return PROMPT_FILE.read_text(encoding="utf-8") + APP_NOTE


def user_content(source: Source) -> list[dict]:
    content: list[dict] = []
    if source.file_bytes:
        is_pdf = (source.file_type == "application/pdf") or (source.file_name or "").lower().endswith(".pdf")
        if is_pdf:
            content.append({"type": "document", "title": source.file_name or "legal text",
                            "source": {"type": "base64", "media_type": "application/pdf",
                                       "data": base64.standard_b64encode(source.file_bytes).decode("ascii")}})
        else:
            try:
                text = source.file_bytes.decode("utf-8")
            except UnicodeDecodeError as error:
                raise ExtractionError("The uploaded file is not UTF-8 text or a PDF.") from error
            content.append({"type": "document", "title": source.file_name or "legal text",
                            "source": {"type": "text", "media_type": "text/plain", "data": text}})
    request = [f"Model name given by the user: {source.name}"]
    if source.text.strip():
        request.append(source.text.strip())
    if source.file_bytes:
        request.append(f"The legal text is in the attached document ({source.file_name}).")
    content.append({"type": "text", "text": "\n\n".join(request)})
    return content


def extract(source: Source, on_progress=None) -> tuple[dict, dict]:
    """Return (data set, run info). Raises ExtractionError with a message for the user."""
    config = settings()
    # An explicit key from .env wins; without one the SDK's own lookup still runs
    # (environment variable or an `ant auth login` profile).
    client = anthropic.Anthropic(api_key=config["api_key"]) if config["api_key"] else anthropic.Anthropic()
    try:
        # Streaming: a whole law can take many minutes and a long reply.
        with client.beta.messages.stream(
            model=config["model"],
            max_tokens=config["max_tokens"],
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            thinking={"type": "adaptive"},
            output_config={"effort": config["effort"],
                           "format": {"type": "json_schema", "schema": EXTRACTION_SCHEMA}},
            # The system prompt is the same on every run: cache it.
            system=[{"type": "text", "text": system_prompt(), "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user_content(source)}],
        ) as stream:
            received = 0
            for text in stream.text_stream:
                received += len(text)
                if on_progress:
                    on_progress(received)
            message = stream.get_final_message()
    except anthropic.AuthenticationError as error:
        raise ExtractionError("Claude rejected the API key. Put a valid key in .env as ANTHROPIC_API_KEY=... and try again.") from error
    except anthropic.PermissionDeniedError as error:
        raise ExtractionError(f"The API key may not use this model or feature: {error.message}") from error
    except anthropic.NotFoundError as error:
        raise ExtractionError(f"Model {config['model']} was not found. Check EXTRACT_MODEL in .env.") from error
    except anthropic.RateLimitError as error:
        raise ExtractionError("Claude is rate limiting this key. Wait a minute and try again.") from error
    except anthropic.BadRequestError as error:
        raise ExtractionError(f"Claude rejected the request: {error.message}") from error
    except anthropic.APIStatusError as error:
        raise ExtractionError(f"Claude API error {error.status_code}: {error.message}") from error
    except anthropic.APIConnectionError as error:
        raise ExtractionError("Could not reach the Claude API. Check the internet connection.") from error
    except TypeError as error:
        # The SDK raises this when it finds no credentials at all.
        if "api_key" in str(error) or "auth" in str(error).lower():
            raise ExtractionError("No Claude credentials found. Run `ant auth login`, or put ANTHROPIC_API_KEY=... in the .env file at the project root.") from error
        raise

    info = {
        "model": message.model,
        "stop_reason": message.stop_reason,
        "input_tokens": message.usage.input_tokens,
        "output_tokens": message.usage.output_tokens,
        "cache_read_input_tokens": getattr(message.usage, "cache_read_input_tokens", 0) or 0,
    }
    if message.stop_reason == "refusal":
        details = getattr(message, "stop_details", None)
        reason = getattr(details, "explanation", None) or "no reason given"
        raise ExtractionError(f"Claude declined this request ({reason}).")
    if message.stop_reason == "max_tokens":
        raise ExtractionError(
            f"The answer reached the output limit ({config['max_tokens']} tokens) before it was complete. "
            "Narrow the scope (fewer articles) and try again.")
    text = "".join(block.text for block in message.content if block.type == "text")
    try:
        return json.loads(text), info
    except json.JSONDecodeError as error:
        raise ExtractionError("Claude's answer was not valid JSON. Try again.") from error
