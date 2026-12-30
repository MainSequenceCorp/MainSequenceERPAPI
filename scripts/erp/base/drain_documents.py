"""One bounded local pass over eligible direct-document heads. No scheduling."""

import argparse
from collections import Counter
from uuid import UUID

import httpx

from metatables import configure_local_client
from src.erp.base.documents.contracts import Capabilities, History, Revision, configured
from src.erp.base.store import require_local_runtime

API = "http://127.0.0.1:38651/api/base/v1/"


def drain(client, company, *, first_page=0, pages=1):
    """Use only advertised actor-scoped actions, never a service identity."""
    capabilities = Capabilities.model_validate(
        client.get("documents/capabilities/").raise_for_status().json()
    )
    if (
        not capabilities.enabled
        or not capabilities.can_upload
        or company not in {item.uid for item in capabilities.companies}
    ):
        raise RuntimeError("The company is unavailable for direct documents")
    counts = Counter()
    for page in range(first_page, first_page + pages):
        response = client.get(
            "documents/",
            params=dict(operating_company_uid=str(company), page_index=page, page_size=25),
        )
        history = History.model_validate(response.raise_for_status().json())
        if history.page_index != page or history.page_size != 25:
            raise RuntimeError("Unexpected document page")
        for item in history.items:
            if item.operating_company_uid != company or not item.is_head:
                raise RuntimeError("Unexpected document scope")
            if not item.can_sync or item.retry_after:
                continue
            url = f"documents/{item.document_uid}/revisions/{item.revision}/sync/"
            try:
                reply = client.post(
                    url,
                    json=dict(operating_company_uid=str(company), expected_version=item.version),
                )
            except httpx.TransportError:
                counts["unconfirmed"] += 1
                continue
            if reply.status_code == 409:
                counts["changed"] += 1
                continue
            result = Revision.model_validate(reply.raise_for_status().json())
            if (result.operating_company_uid, result.document_uid, result.revision) != (
                company,
                item.document_uid,
                item.revision,
            ):
                raise RuntimeError("Unexpected document operation")
            counts[result.status] += 1
        if (page + 1) * 25 >= history.total:
            break
    return dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--company", type=UUID, required=True)
    parser.add_argument("--source", type=UUID, required=True)
    parser.add_argument("--first-page", type=int, default=0)
    parser.add_argument("--pages", type=int, choices=range(1, 11), default=1)
    args = parser.parse_args()
    if args.first_page < 0 or args.first_page + args.pages > 100001:
        parser.error("Choose a supported page range")
    configure_local_client()
    if UUID(str(require_local_runtime())) != args.source or not configured(local=True):
        raise SystemExit("Verify the local DataSource and explicit document binding")
    with httpx.Client(base_url=API, trust_env=False, follow_redirects=False, timeout=60) as client:
        ready = client.get("ready/").raise_for_status().json()
        if (
            ready.get("local") is not True
            or ready.get("status") != "ready"
            or ready.get("data_source_uid") != str(args.source)
        ):
            raise SystemExit("The Base API must use the same local DataSource")
        print(drain(client, args.company, first_page=args.first_page, pages=args.pages))


if __name__ == "__main__":
    main()
