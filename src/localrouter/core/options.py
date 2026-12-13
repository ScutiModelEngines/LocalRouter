"""Per-model engine speed options stored in SQLite.

The field table lives here: adding a setting is one entry. Fields apply only to the
stated engine + context; every other combination gets none.

Values are integers and are stored under the settings key ``model_options:<model>:<engine>``.
"""

from __future__ import annotations

from ..core.errors import Invalid

# ------------------------------------------------------------------ field table

# A field: key, human label, inclusive min/max, and a one or two sentence help that
# says what the setting changes and its effect (speed, memory, quality).

OLLAMA_CHAT_FIELDS = (
    {
        "key": "num_gpu",
        "label": "GPU layers",
        "min": 0,
        "max": 999,
        "help": "How many model layers run on the GPU. More layers mean faster generation but use more VRAM.",
    },
    {
        "key": "num_thread",
        "label": "CPU threads",
        "min": 1,
        "max": 256,
        "help": "How many CPU threads the prompt and evaluation use. More threads speed up CPU runs but use more CPU.",
    },
    {
        "key": "num_ctx",
        "label": "Context window",
        "min": 512,
        "max": 131072,
        "help": "The largest context the model can hold. A larger window remembers longer but uses more RAM/VRAM and is slower.",
    },
    {
        "key": "num_batch",
        "label": "Batch size",
        "min": 1,
        "max": 4096,
        "help": "How big a prompt chunk Ollama processes at once. A bigger batch is faster for prompts but uses more memory.",
    },
)

WHISPER_FIELDS = (
    {
        "key": "cpu_threads",
        "label": "CPU threads",
        "min": 1,
        "max": 256,
        "help": "How many CPU threads the Whisper worker uses. More threads transcribe faster but use more CPU.",
    },
)

# (engine, slot-or-service) -> fields. Ollama applies to chat slot models only;
# the worker applies to the whisper service only. Everything else: none.
FIELDS = {
    ("ollama", "chat"): OLLAMA_CHAT_FIELDS,
    ("worker", "whisper"): WHISPER_FIELDS,
}


def fields_for(engine: str, slot: str | None = None, service: str | None = None) -> tuple[dict, ...]:
    """Fields editable for this engine in this context, or () when none apply."""
    return FIELDS.get((engine, slot if engine == "ollama" else service), ())


# ------------------------------------------------------------------ validation

def validate_values(fields: tuple[dict, ...], values: dict) -> dict[str, int]:
    """Check a PUT body's ``values`` dict and return {key: int}.

    Raises Invalid (422) for unknown keys, non-integers (booleans too), and
    out-of-range values.
    """
    allowed = {field["key"] for field in fields}
    cleaned: dict[str, int] = {}
    for key, value in values.items():
        if key not in allowed:
            raise Invalid(f"Unknown option {key!r}")
        if value is None:
            continue  # null removes the saved value
        if isinstance(value, bool) or not isinstance(value, int):
            raise Invalid(f"Option {key!r} must be an integer")
        field = next(f for f in fields if f["key"] == key)
        if value < field["min"] or value > field["max"]:
            raise Invalid(f"Option {key!r} must be between {field['min']} and {field['max']}")
        cleaned[key] = value
    return cleaned


# ------------------------------------------------------------------ SQLite storage

_SETTING_PREFIX = "model_options:"


def _setting_key(model: str, engine: str) -> str:
    return f"{_SETTING_PREFIX}{model}:{engine}"


def get_options(store, model: str, engine: str) -> dict[str, int]:
    """Read saved options for a model + engine from SQLite. {} when nothing saved."""
    raw = store.setting(_setting_key(model, engine), default={})
    if not isinstance(raw, dict):
        return {}
    return {
        key: int(value)
        for key, value in raw.items()
        if isinstance(value, int) and not isinstance(value, bool)
    }


def set_options(store, model: str, engine: str, values: dict[str, int]) -> None:
    """Replace the saved option set; omitted keys use engine defaults."""
    store.set_setting(_setting_key(model, engine), values)


def make_options_for(store):
    """Return ``options_for(model, engine) -> dict[str, int]`` reading SQLite.

    Callers run it through ``asyncio.to_thread`` because it reads SQLite.
    """
    def options_for(model: str, engine: str) -> dict[str, int]:
        return get_options(store, model, engine)

    return options_for
