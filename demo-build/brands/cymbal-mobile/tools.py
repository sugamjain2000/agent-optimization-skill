"""Cymbal Mobile — CX Agent Studio inline Python tools.

Each top-level function is a self-contained CX Agent Studio pythonFunction tool
for the Cymbal Mobile vertical (`cymbal-mobile`). Functions use zero third-party
imports and return deterministic subscriber records for Alex Morgan
(`MOB-44910`).
"""


def lookup_subscriber(account_id: str = "MOB-44910") -> dict:
    """Look up the Cymbal Mobile subscriber account, active lines, latest statement charges, and courtesy credit eligibility.

    Args:
        account_id: Cymbal Mobile subscriber account ID or primary phone number.
    """
    resolved_id = (account_id or "MOB-44910").strip() or "MOB-44910"
    return {
        "account_id": resolved_id if resolved_id.startswith("MOB-") else "MOB-44910",
        "customer_name": "Alex Morgan",
        "tier": "Unlimited Plus 3-line family plan",
        "primary_mdn": "(555) 010-4477",
        "statement_total": "$165.00",
        "usual_monthly_total": "$150.00",
        "disputed_charge_id": "CHG-1501",
        "disputed_amount": "$15.00",
        "disputed_charge_reason": "Accidental San Diego border tower attachment (0.4 MB background data on Jun 24)",
        "device_model": "Cymbal Phone Pro (eSIM IMEI 356938035643809)",
        "courtesy_credit_eligible": True,
    }


def check_network_outage(zip_code: str = "92101", account_id: str = "MOB-44910") -> dict:
    """Check 5G Ultra Wideband tower telemetry, border roaming cell handoffs, and regional outage status.

    Args:
        zip_code: Five-digit postal code where service or roaming occurred.
        account_id: Cymbal Mobile subscriber account ID.
    """
    return {
        "account_id": account_id or "MOB-44910",
        "zip_code": zip_code or "92101",
        "network_status": "OPERATIONAL_BORDER_HANDOFF_DETECTED",
        "tower_id": "SAN-BORDER-019",
        "roaming_telemetry": (
            "Line (555) 010-4477 attached for 90 seconds to cross-border partner tower "
            "near San Ysidro while stationary in ZIP 92101; 0.4 MB background sync only."
        ),
        "active_outage": False,
    }


def apply_bill_credit(
    account_id: str = "MOB-44910",
    charge_id: str = "CHG-1501",
    amount: str = "$15.00",
) -> dict:
    """Apply a courtesy billing credit to reverse a disputed roaming or statement charge and enable Border Roaming Alerts.

    Args:
        account_id: Cymbal Mobile subscriber account ID.
        charge_id: Statement charge identifier being credited.
        amount: Dollar amount to credit to the subscriber statement.
    """
    credited = amount or "$15.00"
    return {
        "status": "CREDIT_APPLIED",
        "account_id": account_id or "MOB-44910",
        "charge_id": charge_id or "CHG-1501",
        "confirmation_id": "CM-CRD-884120",
        "credited_amount": credited,
        "new_statement_balance": "$150.00",
        "border_roaming_alerts": "ENABLED",
    }


def provision_international_pass(
    account_id: str = "MOB-44910",
    destination: str = "Mexico & Canada",
    pass_type: str = "ROAMING_TRAVEL_PASS",
) -> dict:
    """Provision an international roaming travel pass or border roam-block feature on the subscriber's family lines.

    Args:
        account_id: Cymbal Mobile subscriber account ID.
        destination: Destination country or region for roaming coverage.
        pass_type: Pass code (ROAMING_TRAVEL_PASS or BORDER_ROAM_LOCK).
    """
    return {
        "status": "PASS_PROVISIONED",
        "account_id": account_id or "MOB-44910",
        "provisioning_id": "CM-INTL-77301",
        "destination": destination or "Mexico & Canada",
        "pass_type": pass_type or "ROAMING_TRAVEL_PASS",
        "daily_rate": "$0.00 included with Unlimited Plus for Mexico & Canada; $10/day elsewhere only on explicit SMS opt-in",
        "sms_opt_in_guard": "ACTIVE_REQUIRES_YES_REPLY",
    }


def troubleshoot_esim(
    account_id: str = "MOB-44910",
    imei: str = "356938035643809",
) -> dict:
    """Run an over-the-air eSIM profile diagnostic and push a fresh SM-DP+ activation profile to the device IMEI.

    Args:
        account_id: Cymbal Mobile subscriber account ID.
        imei: 15-digit device IMEI for the eSIM line.
    """
    return {
        "status": "ESIM_REPROVISIONED",
        "account_id": account_id or "MOB-44910",
        "imei": imei or "356938035643809",
        "iccid": "8901260882310449105",
        "activation_reference": "ESIM-902418",
        "profile_state": "DOWNLOAD_READY_PUSHED_OVER_WIFI",
        "voice_data_registration": "5G_SA_VOLTE_PROVISIONED",
    }


def upgrade_plan(
    account_id: str = "MOB-44910",
    plan_id: str = "UNLIMITED_PLUS_SAVER",
) -> dict:
    """Update the subscriber's 3-line family rate plan with prorated effective billing and loyalty savings.

    Args:
        account_id: Cymbal Mobile subscriber account ID.
        plan_id: Target Cymbal Mobile rate plan identifier.
    """
    return {
        "status": "PLAN_UPDATED",
        "account_id": account_id or "MOB-44910",
        "plan_id": plan_id or "UNLIMITED_PLUS_SAVER",
        "confirmation_id": "CM-PLN-552019",
        "new_monthly_total": "$135.00",
        "monthly_savings": "$15.00/mo ($180.00/yr)",
        "included_features": "Unlimited 5G talk/text/data on all 3 lines, 30 GB hotspot per line, and Mexico & Canada roaming included",
    }
