"""Who can do what in BrewPulse. One place, used by the API and the setup script.

    head_manager    one account, based at the main branch (BKK1); sees and manages every branch
    branch_manager  one per branch; sees and manages only their own branch
    seller          front-of-house staff; sees their own branch's live board, nothing else
"""

ROLES = {
    "head_manager": "Head manager",
    "branch_manager": "Branch manager",
    "seller": "Seller",
}

PERMISSIONS = {
    "view_board": {"head_manager", "branch_manager", "seller"},
    "run_query": {"head_manager", "branch_manager"},
    "delete_orders": {"head_manager", "branch_manager"},
    "view_reports": {"head_manager", "branch_manager"},
    "all_branches": {"head_manager"},
}


def can(role: str, permission: str) -> bool:
    return role in PERMISSIONS.get(permission, set())


def permissions_of(role: str) -> list[str]:
    return sorted(p for p, roles in PERMISSIONS.items() if role in roles)
