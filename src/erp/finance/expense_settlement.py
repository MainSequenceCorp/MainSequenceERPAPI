"""Versioned expense decisions. These operations never initiate a bank transfer."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, update

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.metatables import Currency, OperatingCompany, Party

from .bank_charges import BankCharges
from .employee_expenses import EmployeeExpenses, fingerprint
from .errors import FinanceError
from .metatables import EmployeeExpense, Invoice
from .ledger import Book
from .service import exact, now


def require(allowed, message):
    if not allowed:
        raise FinanceError(409, "expense_conflict", message)


def guard(query):
    return GuardedStatement(query.with_for_update(), expect_rows=1, label="expense_reference")


def reserve(bank, row, command, company, total, outstanding, currency):
    movement = bank.movement(command.movement_uid)
    account = bank.account(movement["bank_account_uid"])
    transaction = bank.validate_movement(movement, account, command.expected_movement_version)
    company_paid = command.action == "company_paid"
    payee = row["supplier_uid"] if company_paid else row["person_uid"]
    require(
        str(company) == str(account["company_uid"])
        and str(payee) == str(command.payee_uid)
        and movement["party_uid"] in (None, str(payee))
        and movement["state"] in ("unmatched", "needs_review")
        and not movement["payment_uid"]
        and transaction.currency_code == row["currency_code"] == movement["currency_code"]
        and Decimal(transaction.signed_amount) == Decimal(movement["signed_amount"])
        and transaction.booking_date <= now().date(),
        "Verify the payee, booking, operating company and currency",
    )
    bank.finance.dependencies.get("parties", command.payee_uid)
    amount = bank.finance.quantize(-Decimal(movement["signed_amount"]), currency, strict=True)
    require(
        0 < amount <= outstanding and (not company_paid or amount == total),
        "Use the full company charge or a reimbursement within the open balance",
    )
    return (
        amount,
        movement,
        bank.movement_guard(movement, state="expense_settled", version=movement["version"] + 1),
    )


@exact
def settle(finance, scope, uid, command, *, plan_employee=None):
    finance.require("finance.post")
    uid = UUID(str(uid))
    expenses = EmployeeExpenses(finance, scope=scope)
    row = expenses._row(uid)
    current = row["settlement"] or {}
    history = list(current.get("history", []))
    proof = fingerprint(
        str(uid), str(scope), str(finance.actor_uid), command.model_dump(mode="json")
    )
    for receipt in history:
        if receipt["request_uid"] == str(command.request_uid):
            require(receipt["proof"] == proof, "Request already used for a different action")
            return expenses.get(uid)
    require(row["version"] == command.expected_version, "Reload the current expense")
    company = UUID(str(row["operating_company_uid"]))
    bank = BankCharges(finance, scope, local=finance.store.local_only)
    active = list(current.get("active", []))
    action = command.action
    steps = []
    receipt = {
        "request_uid": str(command.request_uid),
        "action": action,
        "actor_uid": str(finance.actor_uid),
        "proof": proof,
        "evidence_reference": command.evidence_reference,
    }
    book = Book(finance,company)
    if action == "reverse":
        require(active and current["scope"] == str(scope), "No matching settlement to reverse")
        for item in active:
            posting_id = UUID(item["request_uid"])
            originals=book.origin("expenses",posting_id)
            require(len(originals)==1, "Verify the original expense journal")
            book.reverse(originals[0],"Expense settlement reversal",now().date(),command.request_uid)
            if item.get("movement_uid"):
                movement = bank.movement(UUID(item["movement_uid"]))
                require(
                    movement["state"] == "expense_settled"
                    and movement["version"] == item["claimed_version"],
                    "Review the changed bank movement before reversing",
                )
                steps.append(
                    bank.movement_guard(
                        movement, state=item["previous_state"], version=movement["version"] + 1
                    )
                )
        state = "draft"
        result = {}
    else:
        require(
            row["person_uid"] and row["employee_uid"] and plan_employee,
            "Verify the Person and Employee before approval",
        )
        person = UUID(str(row["person_uid"]))
        directory = finance.dependencies.get("parties", person)
        require(directory["kind"] == "person", "Verify the Person")
        employee, employee_steps = plan_employee(
            person_uid=person,
            operating_company_uid=company,
            data_source_uid=finance.store.data_source_uid,
        )
        require(
            employee and str(employee) == str(row["employee_uid"]),
            "Verify employment in this operating company",
        )
        company_row = finance.dependencies.get("operating-companies", company)
        currency_uid = UUID(str(company_row["currency_uid"]))
        currency = finance.dependencies.get("currencies", currency_uid)
        require(
            row["currency_code"] == currency["code"]
            and row["total"]
            and row["document_date"]
            and str(row["document_date"]) <= now().date().isoformat(),
            "Verify the original amount, date and company currency",
        )
        total = finance.quantize(row["total"], currency, strict=True)
        require(total > 0, "Only positive expenses can settle")
        expenses.files.read_bytes(row["original_document"])
        steps.extend(
            [
                guard(
                    select(OperatingCompany.uid).where(
                        OperatingCompany.uid == company,
                        OperatingCompany.version == company_row["version"],
                    )
                ),
                guard(
                    select(Party.uid).where(
                        Party.uid == person, Party.version == directory["version"]
                    )
                ),
                guard(
                    select(Currency.uid).where(
                        Currency.uid == currency_uid, Currency.version == currency["version"]
                    )
                ),
                *employee_steps,
            ]
        )
        digest = row["original_document"]["sha256"]
        duplicates = [
            select(Invoice.uid).where(
                Invoice.operating_company_uid == company,
                Invoice.kind == "vendor",
                Invoice.state != "void",
                Invoice.invoice_file["sha256"].as_string() == digest,
            ),
            select(EmployeeExpense.uid).where(
                EmployeeExpense.operating_company_uid == company,
                EmployeeExpense.uid != uid,
                EmployeeExpense.state != "draft",
                EmployeeExpense.original_document["sha256"].as_string() == digest,
            ),
        ]
        for query in duplicates:
            steps.append(
                GuardedStatement(query.with_for_update(), expect_rows=0, label="duplicate_bill")
            )
        if action == "reimburse":
            require(
                row["state"] in ("reimbursable", "partial")
                and current.get("scope") == str(scope)
                and current.get("currency_uid") == str(currency_uid),
                "Approve a personal outlay before reimbursement",
            )
            outstanding = Decimal(current["outstanding"])
        else:
            require(row["state"] == "draft", "Reverse approval before changing the payer")
            outstanding = total
        if action == "personal_outlay":
            entries = [("expense", total), ("employee_payable", -total)]
            state = "reimbursable"
        else:
            amount, movement, claim = reserve(
                bank, row, command, company, total, outstanding, currency
            )
            # Reversal must still fit a single 32-statement governed transaction.
            require(
                len(active) < 11 or amount == outstanding,
                "Use the full remaining balance for the last reimbursement",
            )
            steps.append(claim)
            receipt.update(
                movement_uid=str(command.movement_uid),
                payee_uid=str(command.payee_uid),
                previous_state=movement["state"],
                claimed_version=movement["version"] + 1,
            )
            entries = [
                ("expense" if action == "company_paid" else "employee_payable", amount),
                ("bank", -amount),
            ]
            outstanding -= amount
            state = "partial" if outstanding else "settled"
        selected=(row.get("accounting") or {}).get("rows",[])
        account=selected[0]["account"] if selected else None
        parts=[book.part(role,value,account=account if role=="expense" else None,
                         bank=movement["bank_account_uid"] if role=="bank" else None,party=person)
               for role,value in entries]
        book.add("expenses",command.request_uid,parts,reference=row.get("supplier_reference") or "Employee expense",description=action.replace("_"," "),
                 date_value=movement["booking_date"] if action!="personal_outlay" else row["document_date"],
                 source=uid,version=row["version"])
        result = dict(
            scope=str(scope),
            currency_uid=str(currency_uid),
            funding="company" if action == "company_paid" else "personal",
            outstanding=str(outstanding),
            active=[*active, receipt],
        )
    result["history"] = [*history, receipt]
    version = row["version"] + 1
    steps.extend(
        [
            GuardedStatement(
                update(EmployeeExpense)
                .where(
                    EmployeeExpense.uid == uid,
                    EmployeeExpense.version == command.expected_version,
                )
                .values(version=version, state=state, settlement=result)
                .returning(EmployeeExpense.uid),
                expect_rows=1,
                label="expense_version",
            ),
            finance.audit("expenses", uid, action, version, ["state", "settlement"]),
        ]
    )
    finance.transact([*steps,*book.steps()])
    return expenses.get(uid)
