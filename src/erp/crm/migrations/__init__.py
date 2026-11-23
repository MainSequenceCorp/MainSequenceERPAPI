from __future__ import annotations

from metatables.migrations import (
    build_alembic_version_metatable,
    build_metatable_migration_provider,
)
from metatables.migrations.alembic import metadata_for_models
from src.erp.crm.migrations.registry import metatable_provider_models

CodeRepositoryAlembicVersion = build_alembic_version_metatable(
    class_name="CodeRepositoryAlembicVersion",
    namespace="mainsequence-crm",
    identifier="mainsequence_crm.alembic_version",
    schema=None,
    table_name="mainsequence_crm__alembic_version",
)

models = metatable_provider_models()
migration = build_metatable_migration_provider(
    # Persisted catalog identity; independent of the provider's import location.
    package="src.crm",
    migration_namespace="mainsequence-crm",
    script_location="src.erp.crm.migrations:",
    version_location_prefix="src.erp.crm.migrations:versions",
    target_metadata=metadata_for_models(models),
    alembic_registry=CodeRepositoryAlembicVersion,
    metatable_models=models,
)


__all__ = ["CodeRepositoryAlembicVersion", "migration"]
