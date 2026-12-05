"""Report and resolve existing Person email collisions before Base revision 0004."""

import argparse
import json
from collections import defaultdict
from uuid import UUID

from sqlalchemy import and_, or_, select

from api.erp.base.identity import capabilities_for_person
from mainsequence.client import User
from metatables import configure_local_client, get_runtime_status
from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.identity_contracts import email_key, email_keys
from src.erp.base.metatables import RESOURCES, Allocation, AuditEvent, PartyMerge
from src.erp.base.person_emails import without_emails
from src.erp.base.service import BaseError, Service
from src.erp.base.store import Store
from src.erp.identity_composition import identity_consumers


class LegacyStore(Store):
    models = [*RESOURCES.values(), Allocation, AuditEvent, PartyMerge]
    revision = "0003"


def report(service):
    service.require("base.configure")
    party = service.table("parties")
    query = (
        select(party.c.uid, party.c.version, party.c.archived_at, party.c.emails)
        .where(party.c.kind == "person")
        .order_by(party.c.uid)
        .limit(100)
    )
    owners = defaultdict(list)
    after = None
    while True:
        rows = service.store.read(query if after is None else query.where(party.c.uid > after))
        for row in rows:
            owner = {
                "uid": row["uid"],
                "version": row["version"],
                "archived": bool(row["archived_at"]),
            }
            for key in email_keys(row["emails"]):
                owners[key].append(owner)
        if len(rows) < 100:
            break
        after = UUID(rows[-1]["uid"])
    return {key: owners[key] for key in sorted(owners) if len(owners[key]) > 1}


def remove_duplicate(service, email, remove_uid, remove_version, keep_uid, keep_version):
    service.require("base.configure")
    key = email_key(email)
    remove = service._get("parties", remove_uid)
    keep = service._get("parties", keep_uid)
    if remove_uid == keep_uid or any(
        row["kind"] != "person" or key not in email_keys(row["emails"]) for row in (remove, keep)
    ):
        raise BaseError(
            422, "invalid_owners", "Choose two different People who both hold the address"
        )
    if (remove["version"], keep["version"]) != (remove_version, keep_version):
        raise BaseError(409, "stale_version", "A person changed. Run the report again.")
    party = service.table("parties")
    service.transact(
        [
            GuardedStatement(
                select(party.c.uid)
                .where(
                    or_(
                        and_(party.c.uid == remove_uid, party.c.version == remove_version),
                        and_(party.c.uid == keep_uid, party.c.version == keep_version),
                    )
                )
                .order_by(party.c.uid)
                .with_for_update(),
                expect_rows=2,
                label="person_email_version",
            ),
            *service.plan_person_email_edit(
                remove, remove_version, without_emails(remove, {key}), "email-release"
            ),
        ]
    )
    return {"uid": str(remove_uid), "version": remove_version + 1}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    runtime = parser.add_mutually_exclusive_group(required=True)
    runtime.add_argument("--local", action="store_true")
    runtime.add_argument("--environment-uid", type=UUID)
    parser.add_argument("--source-uid", type=UUID, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("report", help="List colliding emails and their People")
    remove = commands.add_parser(
        "remove-duplicate", help="Remove an email from one Person explicitly"
    )
    remove.add_argument("--email", required=True)
    for action in ("remove", "keep"):
        remove.add_argument(f"--{action}-uid", type=UUID, required=True)
        remove.add_argument(f"--{action}-version", type=int, required=True)
    args = parser.parse_args(argv)
    if args.local:
        configure_local_client()
    status = get_runtime_status()
    environment = status.get("hosted_environment") or {}
    bootstrap = status.get("bootstrap") or {}
    source = status.get("data_source") or {}
    if (
        status.get("local_mode") is not args.local
        or status.get("data_source_error")
        or source.get("uid") != str(args.source_uid)
        or bootstrap.get("active") is not True
        or bootstrap.get("status") != "ready"
        or (
            not args.local
            and (
                environment.get("status") != "verified"
                or environment.get("uid") != str(args.environment_uid)
            )
        )
    ):
        parser.exit(
            1, "MetaTables does not match the selected ready ERP DataSource and Environment.\n"
        )

    identity = User.get_authenticated_user_details()
    store = LegacyStore(local_only=args.local)
    service = Service(
        store,
        identity.uid,
        capabilities_for_person(identity, local=args.local),
        consumers=identity_consumers(store),
    )
    try:
        service.require("base.configure")
        if store.data_source_uid != str(args.source_uid):
            parser.exit(1, "Base revision 0003 must be active on the selected DataSource.\n")
        result = (
            report(service)
            if args.command == "report"
            else remove_duplicate(
                service,
                args.email,
                args.remove_uid,
                args.remove_version,
                args.keep_uid,
                args.keep_version,
            )
        )
    except (BaseError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
