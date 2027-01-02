"""Resolve ERP models by their logical namespace and table on the selected source."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from itertools import batched, groupby

from metatables import MetaTable
from metatables.contracts.namespaces import relation_filters

CATALOG_BATCH_SIZE = 80


def relation(model):
    return model.__table__.schema, model.__table__.name


def matches_model(row, model):
    schema, name = relation(model)
    return (
        row.relation == (schema, name)
        and row.namespace == schema
        and row.provisioning_status == "active"
        and row.management_mode == "platform_managed"
        and row.schema_management_mode == "alembic_managed"
        and row.identifier == model.__metatable_identifier__
        and bool(row.data_source_uid)
    )


def active_catalog_rows(models, *, catalog=None, source_uid=None):
    keys = {relation(model) for model in models}
    if not keys:
        return []
    if catalog is not None:
        return [row for key in keys for row in catalog.get(key, ())]
    schemas = sorted({schema for schema, _ in keys})
    filters = {"namespace": schemas[0]} if len(schemas) == 1 else {"namespace__in": schemas}
    if source_uid is not None:
        filters["data_source__uid"] = str(source_uid)
    rows = MetaTable.filter(
        **filters, **relation_filters(sorted(keys)), provisioning_status="active"
    )
    # The independent schema and name filters also match cross-products. Compare
    # exact pairs and keep duplicates so a module can reject ambiguous sources.
    return [row for row in rows if row.relation in keys]


def load_active_catalog(models, *, source_uid=None):
    by_key = {relation(model): model for model in models}
    # Keep a schema together when possible. A split namespace can return the
    # same table in both responses when its name is also used in other schemas.
    batches = []
    for _, keys in groupby(sorted(by_key), key=lambda key: key[0]):
        for group in batched((by_key[key] for key in keys), CATALOG_BATCH_SIZE):
            if not batches or len(batches[-1]) + len(group) > CATALOG_BATCH_SIZE:
                batches.append([])
            batches[-1].extend(group)
    if not batches:
        return {}

    catalog = defaultdict(list)
    # Propagate the caller's authority and deadline to each worker.
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [
            pool.submit(copy_context().run, active_catalog_rows, batch, source_uid=source_uid)
            for batch in batches
        ]
        for result in pending:
            for row in result.result():
                catalog[row.relation].append(row)
    return catalog
