"""Queries for live Directory identity and its retained names."""

from sqlalchemy import func, or_, select

from .metatables import PartyMerge

MERGES = PartyMerge.__table__


def canonical_party_uid(uid):
    return func.coalesce(
        select(MERGES.c.canonical_uid)
        .where(MERGES.c.source_uid == uid)
        .correlate_except(MERGES)
        .scalar_subquery(),
        uid,
    )


def matches_party(column, canonical_uid):
    return or_(
        column == canonical_uid,
        column.in_(select(MERGES.c.source_uid).where(MERGES.c.canonical_uid == canonical_uid)),
    )


def alternate_names(party):
    return (
        select(MERGES.c.previous_name).where(MERGES.c.canonical_uid == party.c.uid).correlate(party)
    )
