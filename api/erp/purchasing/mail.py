"""Purchasing's bill and receipt commands scoped to the enrolled person."""

from api.erp.catalog.identity import capabilities_for_person as catalog_capabilities
from api.erp.inventory.identity import capabilities_for_person as inventory_capabilities
from api.erp.purchasing.identity import capabilities_for_person
from src.erp.catalog.service import Service as Catalog
from src.erp.catalog.store import Store as CatalogStore
from src.erp.inventory.dependencies import Dependencies as InventoryDependencies
from src.erp.inventory.service import Service as Inventory
from src.erp.inventory.store import Store as InventoryStore
from src.erp.purchasing.dependencies import Dependencies
from src.erp.purchasing.integrations import OwnerPort
from src.erp.purchasing.service import Service
from src.erp.purchasing.store import Store


def mail_service(person, base, finance, *, local):
    actor = base.actor_uid
    catalog = Catalog(
        CatalogStore(local_only=local), actor, catalog_capabilities(person, local=local)
    )

    def inventory():
        return OwnerPort(
            Inventory(
                InventoryStore(local_only=local),
                actor,
                inventory_capabilities(person, local=local),
                InventoryDependencies(base, catalog),
            )
        )

    return Service(
        Store(local_only=local),
        actor,
        capabilities_for_person(person, local=local),
        Dependencies(base, catalog, inventory, (lambda: OwnerPort(finance)) if finance else None),
    )
