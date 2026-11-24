"""Project display names for already authorized ERP records."""

from itertools import chain
from uuid import UUID


def display_label(*parts: str | None) -> str:
    """Join the record's business name and distinct, readable context."""
    labels = {}
    for part in parts:
        if isinstance(part, str) and (label := part.strip()):
            labels.setdefault(label.casefold(), label)
    return " · ".join(labels.values())


def reference_record(row, *, model=None):
    """Expose the display name of a record already read under the caller's access."""
    candidates = (
        row.get(field)
        for field in ("display_name", "name", "title", "subject", "text", "reference", "code")
    )
    if model is not None:
        # Governed reads return mappings. Build a transient model with the fields
        # already loaded for this response.
        keys = (*model.__mapper__.column_attrs.keys(), *getattr(model, "__display_context__", ()))
        fields = {key: row[key] for key in keys if key in row}
        candidates = chain((model(**fields).display_name,), candidates)
    for value in candidates:
        if not isinstance(value, str) or not (name := value.strip()):
            continue
        try:
            UUID(name)
        except ValueError:
            if name != str(row["uid"]):
                return {**row, "display_name": name}
    return {**row, "display_name": "Unnamed record"}


def reference_page(page, *, model=None):
    """Add the display name while preserving the owner's rows and page metadata."""
    return {**page, "items": [reference_record(row, model=model) for row in page["items"]]}
