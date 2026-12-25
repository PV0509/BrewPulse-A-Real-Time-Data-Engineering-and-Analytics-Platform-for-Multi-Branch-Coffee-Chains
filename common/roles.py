"""Who can do what in BrewPulse. One place, used by the API and the setup script.

    super_admin     runs the chain: sees and manages every branch, takes orders in any of
                    them, and adds branches and their managers
    branch_manager  one per branch; sees and manages only their own branch: takes orders,
                    decides refund requests, adds and switches off its sellers
    seller          front-of-house staff; takes orders and asks for refunds; sees their own sales
                    today, their branch's best-selling drinks and its orders of the last 7 days, but
                    not the branch's revenue, trends or alerts
"""

ROLES = {
    "super_admin": "Super admin",
    "branch_manager": "Branch manager",
    "seller": "Seller",
}

PERMISSIONS = {
    "view_board": {"super_admin", "branch_manager"},
    "run_query": {"super_admin", "branch_manager"},
    "delete_orders": {"super_admin", "branch_manager"},
    "view_reports": {"super_admin", "branch_manager"},
    "all_branches": {"super_admin"},
    "view_orders": {"super_admin", "branch_manager", "seller"},
    "take_orders": {"super_admin", "branch_manager", "seller"},
    "take_orders_telegram": {"seller"},     # managers and the super admin order on the website
    "request_refund": {"seller"},
    "decide_refund": {"super_admin", "branch_manager"},
    "manage_staff": {"super_admin", "branch_manager"},
    "manage_branches": {"super_admin"},
}

# How far back a role may look, in days counting today. Roles not listed here see everything.
HISTORY_DAYS = {"seller": 7}


def can(role: str, permission: str) -> bool:
    return role in PERMISSIONS.get(permission, set())


def permissions_of(role: str) -> list[str]:
    return sorted(p for p, roles in PERMISSIONS.items() if role in roles)
