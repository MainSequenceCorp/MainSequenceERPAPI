"""Build literal source passages for owner-only test fixtures."""

from erp_mail_contracts import ImportCommand


def evidenced(assertion):
    citations = []

    def visit(path, value):
        if isinstance(value, dict):
            for k, v in value.items():
                visit(f"{path}/{k}", v)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                visit(f"{path}/{i}", v)
        elif value is not None:
            citations.append({"path": path, "part": "fixture", "quote": str(value)})

    for key in ("classification", "source_facts", "record"):
        visit("/" + key, assertion[key])
    return {**assertion, "evidence": citations}


def command(**kwargs):
    return ImportCommand.model_validate({**kwargs, "assertion": evidenced(kwargs["assertion"])})
