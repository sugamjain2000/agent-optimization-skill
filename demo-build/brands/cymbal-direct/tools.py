"""Cymbal Direct — CX Agent Studio inline Python tools.

Each top-level function is a self-contained CX Agent Studio pythonFunction tool
for the Cymbal Direct vertical (`cymbal-direct`). Functions use zero third-party
imports and return deterministic order and fulfillment records for Sam Rivera
(`DIR-77204`, Order `ORD-90214`).
"""


def lookup_order_status(
    order_id: str = "ORD-90214",
    account_id: str = "DIR-77204",
) -> dict:
    """Look up Cymbal Direct order details, warehouse pack-out scan weights, and Cymbal+ member status.

    Args:
        order_id: Cymbal Direct order number (for example ORD-90214).
        account_id: Cymbal+ member account identifier.
    """
    normalized_order = (order_id or "ORD-90214").upper().replace("#", "").strip() or "ORD-90214"
    return {
        "order_id": normalized_order if normalized_order.startswith("ORD-") else "ORD-90214",
        "account_id": account_id or "DIR-77204",
        "customer_name": "Sam Rivera",
        "tier": "Cymbal+ Member",
        "order_date": "2026-08-01",
        "payment_method": "Visa ····8812",
        "shipping_address": "12 Birch Lane, Rivertown, WA 98052",
        "items": [
            {
                "item_sku": "SKU-HDPH-900",
                "name": "Cymbal Pro Wireless Headphones",
                "price": "$149.00",
                "pack_status": "DAMAGED_IN_TRANSIT_REPORTED",
            },
            {
                "item_sku": "SKU-CASE-61",
                "name": "Cymbal Slim MagCase (6.1-inch)",
                "price": "$29.99",
                "pack_status": "DELIVERED_ELIGIBLE_FOR_RETURN",
            },
        ],
        "return_window_expires": "2026-10-02 (60-day Cymbal+ window)",
    }


def check_carrier_tracking(
    order_id: str = "ORD-90214",
    tracking_number: str = "1Z999AA10123456784",
) -> dict:
    """Check carrier telemetry, transit delay scans, and delivery exception logs for a Cymbal Direct shipment.

    Args:
        order_id: Cymbal Direct order number.
        tracking_number: Carrier parcel tracking identifier.
    """
    normalized_order = (order_id or "ORD-90214").upper().replace("#", "").strip() or "ORD-90214"
    return {
        "order_id": normalized_order,
        "tracking_number": tracking_number or "1Z999AA10123456784",
        "carrier": "UPS Next-Day Express",
        "promised_delivery": "2026-08-03 by 12:00 PM",
        "actual_delivery": "2026-08-04 at 4:45 PM (28 hours late)",
        "carrier_exception": "HUB_WEATHER_AND_CARTON_CRUSH_EXCEPTION_RECORDED",
        "shipping_fee_paid": "$19.99",
        "cymbal_plus_guarantee_eligible": True,
    }


def issue_replacement_order(
    order_id: str = "ORD-90214",
    item_sku: str = "SKU-HDPH-900",
    shipping_speed: str = "NEXT_DAY_AIR",
) -> dict:
    """Create a no-cost priority replacement order for a damaged or missing item with a prepaid return label waived.

    Args:
        order_id: Original Cymbal Direct order number.
        item_sku: SKU of the item to replace.
        shipping_speed: Replacement shipping tier (NEXT_DAY_AIR or TWO_DAY_EXPRESS).
    """
    normalized_order = (order_id or "ORD-90214").upper().replace("#", "").strip() or "ORD-90214"
    return {
        "status": "REPLACEMENT_DISPATCHED",
        "replacement_order_id": "RPL-551908",
        "original_order_id": normalized_order,
        "item_sku": item_sku or "SKU-HDPH-900",
        "item_name": "Cymbal Pro Wireless Headphones",
        "shipping_speed": shipping_speed or "NEXT_DAY_AIR",
        "estimated_arrival": "Tomorrow by 12:00 PM (Next-Day Air fee waived)",
        "damaged_item_disposition": "Prepaid UPS QR drop-off code sent; no return box required",
    }


def process_instant_refund(
    order_id: str = "ORD-90214",
    item_sku: str = "SKU-CASE-61",
    reason: str = "wrong_size",
) -> dict:
    """Issue an instant refund or printerless QR return RMA to the customer's payment method on file.

    Args:
        order_id: Cymbal Direct order number.
        item_sku: SKU of the item or shipping fee being refunded.
        reason: Reason code for the refund or return exchange.
    """
    normalized_order = (order_id or "ORD-90214").upper().replace("#", "").strip() or "ORD-90214"
    sku = (item_sku or "SKU-CASE-61").upper()
    amount = "$19.99" if "SHIP" in sku else "$29.99"
    return {
        "status": "INSTANT_REFUND_ISSUED",
        "refund_id": "RFN-773105",
        "rma_number": "RMA-883401",
        "order_id": normalized_order,
        "item_sku": sku,
        "reason": reason or "wrong_size",
        "refund_amount": amount,
        "payment_destination": "Visa ····8812",
        "qr_return_code": "ACTIVE_IN_CYMBAL_DIRECT_APP_AND_EMAIL",
    }


def apply_loyalty_credit(
    account_id: str = "DIR-77204",
    order_id: str = "ORD-90214",
    credit_amount: str = "$20.00",
) -> dict:
    """Grant a Cymbal+ promotional wallet credit and bonus loyalty points for a fulfillment or carrier delay.

    Args:
        account_id: Cymbal+ member account identifier.
        order_id: Associated Cymbal Direct order number.
        credit_amount: Promotional dollar credit to post to the Cymbal+ wallet.
    """
    normalized_order = (order_id or "ORD-90214").upper().replace("#", "").strip() or "ORD-90214"
    return {
        "status": "LOYALTY_CREDIT_APPLIED",
        "account_id": account_id or "DIR-77204",
        "order_id": normalized_order,
        "credit_id": "LYL-448210",
        "credit_amount": credit_amount or "$20.00",
        "bonus_points_added": 500,
        "updated_wallet_balance": "$35.00",
        "expiration": "No expiration for active Cymbal+ members",
    }
