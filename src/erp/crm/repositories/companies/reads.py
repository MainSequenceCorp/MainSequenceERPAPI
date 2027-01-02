"""Company projection, including active contact and deal counts."""

from __future__ import annotations

from ...metatables import MODELS


def company_projection() -> str:
    table = MODELS["company"].sql_name(dialect="postgresql")
    contact = MODELS["contact"].sql_name(dialect="postgresql")
    affiliation = MODELS["contact_company_affiliation"].sql_name(dialect="postgresql")
    deal = MODELS["deal"].sql_name(dialect="postgresql")
    return (
        f'SELECT t.*, (SELECT count(DISTINCT c.uid) FROM {contact} c '
        f'JOIN {affiliation} a ON a.contact_uid=c.uid '
        "WHERE c.archived_at IS NULL AND a.company_uid=t.uid "
        "AND a.status='current' AND a.archived_at IS NULL) AS contact_count, "
        f'(SELECT count(*) FROM {deal} d WHERE d.company_uid=t.uid) '
        f'AS deal_count FROM {table} t'
    )
