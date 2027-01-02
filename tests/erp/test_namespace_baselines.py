"""Storage and metadata invariants across the ERP migration providers."""

import re
from importlib import import_module
from io import StringIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from jobs.erp.crm.migrate import migration_providers

from metatables.migrations import alembic_config_for_provider
from src.erp.catalog_bindings import active_catalog_rows, matches_model, relation
from src.erp.modules import MODULES


@pytest.fixture(scope="module")
def providers():
    return [import_module(ref.split(":")[0]).migration for ref in migration_providers(MODULES)]


def _scripts(provider):
    config = alembic_config_for_provider(provider, sqlalchemy_url="postgresql://")
    return ScriptDirectory.from_config(config)


def test_one_namespace_baseline_per_provider(providers):
    assert len({p.migration_namespace for p in providers}) == len(providers) == 15
    for provider in providers:
        directory = _scripts(provider)
        assert directory.get_heads() == ["ns0001"]
        (revision,) = directory.walk_revisions()
        assert revision.down_revision is None
        assert "/baselines/" in revision.path.replace("\\", "/")
        assert provider.version_table_schema == provider.migration_namespace
        assert provider.version_table == "alembic_version"


def test_owned_relations_and_business_vocabulary(providers):
    models = [m for p in providers for m in p.metatable_models]
    assert len({relation(m) for m in models}) == len(models) == 142
    assert len({m.__metatable_identifier__ for m in models}) == 142
    policies = {
        "environment_module_activation": "erp_module_policy",
        "connector_registry_revision": "erp_module_policy",
        "module_admission_lock": "erp_module_admission",
    }
    assert {m.__table__.schema for m in models} == {
        *(p.migration_namespace for p in providers),
        *policies.values(),
    }
    for provider in providers:
        for model in provider.metatable_models:
            name = vars(model)["__tablename__"]
            schema = provider.migration_namespace
            if schema == "erp_user_preferences":
                schema = policies.get(name, schema)
            assert relation(model) == (schema, name)
            assert model.__metatable_namespace__ == schema
            assert re.fullmatch(r"[a-z][a-z0-9_]{0,62}", name) and "__" not in name
            assert model.__metatable_concept_name__.strip()
            assert 0 < len(model.__metatable_description__.strip()) <= 500
            assert 2 <= len(set(model.__metatable_labels__)) <= 6


def _postgresql_sql(providers, operation):
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql",
        opts={"as_sql": True, "output_buffer": output, "literal_binds": True},
    )
    with Operations.context(context):
        for provider in providers:
            module = _scripts(provider).get_revision("ns0001").module
            getattr(module, operation)()
    return output.getvalue()


def test_postgresql_baselines_create_referenced_tables_first(providers):
    expected = {m.__table__.fullname for p in providers for m in p.metatable_models}
    sql = _postgresql_sql(providers, "upgrade")
    created = set()
    for operation, name in re.findall(r'(CREATE TABLE |REFERENCES )([\w."]+)', sql):
        name = name.replace('"', "")
        if operation == "CREATE TABLE ":
            assert name not in created
            created.add(name)
        else:
            assert name in created, name
    assert created == expected
    assert sql.count("REFERENCES ") == 130
    assert "fk_mainsequence_crm__campaign_entry_step" in sql
    assert "ck_mainsequence_crm__google_connection_version" in sql
    for table in ("settings", "pipeline", "stage"):
        assert f"INSERT INTO mainsequence_crm.{table} " in sql
    down = _postgresql_sql(reversed(providers), "downgrade")
    dropped = re.findall(r'DROP TABLE ([\w."]+)', down)
    assert {name.replace('"', "") for name in dropped} == expected
    assert down.index("fk_mainsequence_crm__campaign_entry_step") < down.index(
        "DROP TABLE mainsequence_crm.campaign_step"
    )


def test_catalog_requires_exact_pairs_and_stable_identifiers(providers, monkeypatch):
    models = {m.__table__.fullname: m for p in providers for m in p.metatable_models}
    order = models["erp_sales.sales_order"]
    audit = models["erp_base.audit_event"]
    source = uuid4()
    candidate = SimpleNamespace(
        relation=relation(order),
        namespace="erp_sales",
        provisioning_status="active",
        management_mode="platform_managed",
        schema_management_mode="alembic_managed",
        identifier="erp_sales.order",
        data_source_uid=source,
    )

    def rows(**filters):
        assert filters["data_source__uid"] == str(source)
        assert set(filters["namespace__in"]) == {"erp_base", "erp_sales"}
        return [SimpleNamespace(relation=("erp_sales", "audit_event")), candidate]

    monkeypatch.setattr("src.erp.catalog_bindings.MetaTable.filter", rows)
    assert active_catalog_rows([order, audit], source_uid=source) == [candidate]
    assert matches_model(candidate, order)
    candidate.namespace = "erp_base"
    assert not matches_model(candidate, order)
    candidate.namespace = "erp_sales"
    candidate.identifier = "erp_sales.sales_order"
    assert not matches_model(candidate, order)


def test_postgresql_email_detail_joins_use_the_crm_schema(monkeypatch):
    from src.erp.crm.emails.store import EmailStore

    queries = []
    uid = uuid4()

    def operation(**values):
        queries.append(values["sql"])
        return {"rows": [{"interaction_uid": uid}] if len(queries) == 1 else []}

    store = EmailStore(SimpleNamespace(data_source_uid=uuid4()))
    monkeypatch.setattr(store, "_operation", operation)
    assert store.detail(uid)["lead_uids"] == []
    assert "FROM mainsequence_crm.email_message e" in queries[0]
    assert "JOIN mainsequence_crm.email_thread t" in queries[0]
    assert "JOIN mainsequence_crm.interaction i" in queries[0]
    assert "FROM mainsequence_crm.email_lead_link " in queries[1]
    with pytest.raises(ValueError, match="Unknown email context"):
        store.context_rows("other.interaction", uid)


def test_installed_local_baselines_reconcile_in_place(providers, monkeypatch):
    """Opt in with a verified local source already containing every ERP module."""
    import os

    from jobs.erp.crm.migrate import main

    from api.erp.user_preferences.main import ready_modules
    from metatables import MetaTable, configure_local_client
    from src.erp.user_preferences.scope import (
        HOSTED_SCOPE_SETTING,
        MODULES_SETTING,
        SOURCE_SETTING,
        configured_source,
    )
    from src.erp.user_preferences.store import configured_store

    expected = os.environ.get("ERP_BASELINE_LOCAL_SOURCE_UID")
    if not expected:
        pytest.skip("Set ERP_BASELINE_LOCAL_SOURCE_UID to an initialized local ERP source")
    assert not os.environ.get(HOSTED_SCOPE_SETTING)
    configure_local_client()
    monkeypatch.setenv(SOURCE_SETTING, expected)
    monkeypatch.setenv(MODULES_SETTING, ",".join(MODULES))
    assert str(configured_source(local=True)) == expected

    models = [m for p in providers for m in p.metatable_models]
    identifiers = {m.__metatable_identifier__ for m in models}
    identifiers.update(p.alembic_registry.__metatable_identifier__ for p in providers)

    def verify():
        assert str(configured_source(local=True)) == expected
        rows = [
            row
            for row in MetaTable.filter(data_source__uid=expected, provisioning_status="active")
            if row.identifier in identifiers
        ]
        catalog = {row.identifier: row for row in rows}
        assert len(rows) == len(catalog) == len(identifiers) == 157
        for model in models:
            row = catalog[model.__metatable_identifier__]
            assert matches_model(row, model)
            assert row.concept_name == model.__metatable_concept_name__
            assert row.description == model.__metatable_description__
            assert set(row.labels) == set(model.__metatable_labels__)
        assert ready_modules(configured_store(local=True), local=True) == MODULES.keys()
        return {key: row.uid for key, row in catalog.items()}

    before = verify()
    main(local=True)
    assert verify() == before
