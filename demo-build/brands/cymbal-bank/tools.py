"""Cymbal Bank — CX Agent Studio inline Python tools.

Each top-level function is a self-contained CX Agent Studio pythonFunction tool
for the Cymbal Bank vertical (`cymbal-bank`). Functions use zero third-party
imports and return deterministic customer ledger records for Jordan Lee
(`ACCT-88412`).
"""


def lookup_customer_profile(account_id: str = "ACCT-88412") -> dict:
    """Look up the Cymbal Bank customer profile, account balances, active cards, and fee waiver eligibility.

    Args:
        account_id: Cymbal Bank account identifier or phone number on file.
    """
    resolved_id = (account_id or "ACCT-88412").strip() or "ACCT-88412"
    return {
        "account_id": resolved_id if resolved_id.startswith("ACCT-") else "ACCT-88412",
        "customer_name": "Jordan Lee",
        "tier": "Platinum Checking & Visa Signature",
        "member_since": "2017-04-12",
        "checking_account": "Platinum Checking ····2208",
        "available_balance": "-$70.80",
        "savings_account": "High-Yield Savings ····9012",
        "savings_balance": "$6,450.00",
        "active_card": "Visa Signature Debit ····4471",
        "shipping_address": "88 Riverside Ave, Lakeview, TX 75000",
        "fee_waiver_eligible": True,
    }


def lookup_transactions(account_id: str = "ACCT-88412", limit: int = 5) -> dict:
    """Look up recent ledger transactions, fraud monitoring alerts, and posted fees for the account.

    Args:
        account_id: Cymbal Bank account identifier.
        limit: Maximum number of recent ledger entries to return.
    """
    transactions = [
        {
            "transaction_id": "TXN-90412",
            "date": "2026-08-05",
            "merchant": "QuickMart #182 (Tulsa, OK)",
            "amount": "$128.40",
            "card_last4": "4471",
            "status": "FLAGGED_UNAUTHORIZED",
            "risk_score": 94,
            "entry_mode": "MAGNETIC_STRIPE_FALLBACK",
        },
        {
            "transaction_id": "FEE-3501",
            "date": "2026-08-05",
            "merchant": "Overdraft Fee — Triggered by TXN-90412",
            "amount": "$35.00",
            "card_last4": "2208",
            "status": "POSTED_FEE",
            "risk_score": 0,
            "entry_mode": "SYSTEM_ASSESSED",
        },
        {
            "transaction_id": "TXN-90388",
            "date": "2026-08-04",
            "merchant": "Lakeview Coffee Roasters (Lakeview, TX)",
            "amount": "$14.20",
            "card_last4": "4471",
            "status": "VERIFIED_CHIP",
            "risk_score": 2,
            "entry_mode": "EMV_CHIP",
        },
    ]
    max_items = max(1, min(int(limit or 5), len(transactions)))
    return {
        "account_id": account_id or "ACCT-88412",
        "customer_name": "Jordan Lee",
        "flagged_transaction_id": "TXN-90412",
        "flagged_amount": "$128.40",
        "related_fee_id": "FEE-3501",
        "related_fee_amount": "$35.00",
        "transactions": transactions[:max_items],
    }


def file_transaction_dispute(
    account_id: str = "ACCT-88412",
    transaction_id: str = "TXN-90412",
    reason: str = "unauthorized_charge",
) -> dict:
    """File a Regulation E unauthorized transaction dispute claim and block the compromised card.

    Args:
        account_id: Cymbal Bank account identifier.
        transaction_id: Identifier of the disputed transaction.
        reason: Customer reason code for filing the Regulation E claim.
    """
    return {
        "status": "DISPUTE_FILED",
        "account_id": account_id or "ACCT-88412",
        "dispute_id": "DSP-40592",
        "transaction_id": transaction_id or "TXN-90412",
        "reason": reason or "unauthorized_charge",
        "disputed_amount": "$128.40",
        "blocked_card_last4": "4471",
        "investigation_window": "45 calendar days under federal Regulation E",
    }


def issue_provisional_credit(
    account_id: str = "ACCT-88412",
    dispute_id: str = "DSP-40592",
    amount: str = "$128.40",
) -> dict:
    """Post an immediate Regulation E provisional credit to the checking ledger while the dispute is investigated.

    Args:
        account_id: Cymbal Bank account identifier.
        dispute_id: Active Regulation E dispute case identifier.
        amount: Dollar amount to credit provisionally.
    """
    credited = amount or "$128.40"
    return {
        "status": "PROVISIONAL_CREDIT_POSTED",
        "account_id": account_id or "ACCT-88412",
        "dispute_id": dispute_id or "DSP-40592",
        "credit_reference": "PCR-88219",
        "credited_amount": credited,
        "new_available_balance": "$57.60",
        "effective_date": "Immediate",
    }


def reissue_card(
    account_id: str = "ACCT-88412",
    card_last4: str = "4471",
    delivery_speed: str = "EXPEDITED_2_DAY",
) -> dict:
    """Lock the existing Visa Signature card, issue a replacement card, and provision a digital wallet token.

    Args:
        account_id: Cymbal Bank account identifier.
        card_last4: Last 4 digits of the card being replaced.
        delivery_speed: Shipping speed (EXPEDITED_2_DAY or STANDARD_5_DAY).
    """
    speed = (delivery_speed or "EXPEDITED_2_DAY").upper()
    expedited = speed != "STANDARD_5_DAY"
    return {
        "status": "CARD_REISSUED",
        "account_id": account_id or "ACCT-88412",
        "order_id": "CRD-992014",
        "replaced_card_last4": card_last4 or "4471",
        "new_card_last4": "8839",
        "delivery_speed": "EXPEDITED_2_DAY" if expedited else "STANDARD_5_DAY",
        "delivery_estimate": "2 business days (expedited fee waived)" if expedited else "5 business days",
        "shipping_address": "88 Riverside Ave, Lakeview, TX 75000",
        "digital_wallet_status": "ACTIVE_IN_CYMBAL_APP",
    }


def waive_fee(
    account_id: str = "ACCT-88412",
    fee_id: str = "FEE-3501",
    link_overdraft_protection: bool = True,
) -> dict:
    """Reverse an assessed account fee and optionally link High-Yield Savings for automatic Overdraft Protection.

    Args:
        account_id: Cymbal Bank account identifier.
        fee_id: Identifier of the assessed fee to waive.
        link_overdraft_protection: Whether to link High-Yield Savings ····9012 for Overdraft Protection.
    """
    return {
        "status": "FEE_WAIVED",
        "account_id": account_id or "ACCT-88412",
        "fee_id": fee_id or "FEE-3501",
        "confirmation_id": "FEE-661208",
        "refunded_amount": "$35.00",
        "new_available_balance": "$92.60",
        "overdraft_protection": (
            "LINKED_TO_SAVINGS_9012" if link_overdraft_protection else "UNCHANGED"
        ),
    }
