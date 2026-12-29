"""Read the latest entry per subject, including reviews with no accepted target."""

from sqlalchemy import select

from .metatables import FinanceDecision as Event


def latest(store, scope, kind, *filters, page_index=0):
    newer = Event.__table__.alias("newer")
    return store.read(
        select(Event.__table__)
        .where(
            Event.environment_uid == scope,
            Event.kind.in_(kind) if isinstance(kind, tuple) else Event.kind == kind,
            *filters,
            ~select(newer.c.uid)
            .where(
                newer.c.environment_uid == Event.environment_uid,
                newer.c.kind == Event.kind,
                newer.c.subject_uid == Event.subject_uid,
                newer.c.version > Event.version,
            )
            .exists(),
        )
        .order_by(Event.occurred_at.desc(), Event.uid)
        .offset(page_index * 25)
        .limit(26)
    )
