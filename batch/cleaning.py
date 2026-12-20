"""Pure cleaning rules for the historical branch exports (no I/O, unit-tested).

clean_sales(raw, source_file, catalog, history_end) -> (clean, issues)
clean_inventory(raw, source_file, catalog)          -> (clean, issues)

`issues` has one row per problem found: issue, action (fixed | rejected),
row_number (line in the file, header = 1) and a short detail.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from batch.catalog import (CHANNEL_ALIASES, INGREDIENTS, KHR_PER_USD, PAYMENT_ALIASES, PRODUCT_ALIASES,
                           STATUS_ALIASES, STORE_NAMES)

ISSUE_COLUMNS = ["row_number", "issue", "action", "detail"]
SALES_COLUMNS = ["line_key", "order_ref", "branch_id", "product_id", "customer_id", "employee_id", "channel",
                 "payment_method", "order_status", "sold_at_utc", "quantity", "unit_price", "discount_amount",
                 "line_total"]


@dataclass
class Catalog:
    branches: dict                    # code -> branch_id
    products: dict                    # sku -> (product_id, current unit_price)
    ingredients: dict = field(default_factory=lambda: {k: v[0] for k, v in INGREDIENTS.items()})


def detect_format(columns):
    cols = [c.strip() for c in columns]
    if "TransactionID" in cols:
        return "B"
    if "receipt_no" in cols:
        return "A"
    raise ValueError(f"Unknown export layout: {cols[:5]}")


def _norm_text(s):
    return s.fillna("").astype(str).str.strip().str.lower().str.replace(r"\s+", " ", regex=True)


def _row_text(raw):
    """All columns of each row joined with '|' (vectorised; used for duplicates and details)."""
    text = raw.astype(str)
    out = text.iloc[:, 0]
    for col in text.columns[1:]:
        out = out + "|" + text[col]
    return out


def _num(s):
    return pd.to_numeric(s.astype(str).str.replace(r"[$,\s]", "", regex=True).replace("", np.nan), errors="coerce")


class _Issues:
    def __init__(self):
        self.parts = []

    def add(self, df, mask, issue, action, detail_col=None):
        if mask is None or not mask.any():
            return
        sub = df.loc[mask]
        detail = sub[detail_col].astype(str) if detail_col else pd.Series("", index=sub.index)
        self.parts.append(pd.DataFrame({"row_number": sub["_row"].astype(int).values, "issue": issue,
                                        "action": action, "detail": detail.str.slice(0, 200).values}))

    def frame(self):
        if not self.parts:
            return pd.DataFrame(columns=ISSUE_COLUMNS)
        return pd.concat(self.parts, ignore_index=True)


def _standardise(raw):
    """Map either export layout onto one set of columns (all still text)."""
    fmt = detect_format(raw.columns)
    df = pd.DataFrame({"_row": np.arange(2, len(raw) + 2)})
    df["_raw"] = _row_text(raw).values
    if fmt == "A":
        df["receipt"] = raw["receipt_no"].values
        df["when"] = (raw["date"].str.strip() + " " + raw["time"].str.strip()).values
        df["branch"] = raw["branch"].str.strip().str.upper().values
        df["name"] = raw["item"].values
        df["sku"] = raw["sku"].str.strip().str.upper().values
        df["qty"] = raw["qty"].values
        df["price"] = raw["price"].values
        df["discount"] = raw["discount"].values
        df["total"] = raw["total"].values
        df["payment"] = raw["payment"].values
        df["channel"] = raw["channel"].values
        df["staff"] = raw["staff_id"].values
        df["member"] = raw["member_card"].values
        df["status"] = raw["status"].values
        df["currency"] = "USD"
    else:
        df["receipt"] = raw["TransactionID"].values
        df["when"] = raw["DateTime"].str.strip().values
        df["branch"] = raw["Store"].str.strip().map(STORE_NAMES).fillna(raw["Store"].str.strip()).values
        df["name"] = raw["ProductName"].values
        df["sku"] = ""
        df["qty"] = raw["Quantity"].values
        df["price"] = raw["UnitPriceKHR"].values
        df["discount"] = raw["DiscountKHR"].values
        df["total"] = raw["LineTotalKHR"].values
        df["payment"] = raw["PaymentType"].values
        df["channel"] = ""
        df["staff"] = raw["Cashier"].values
        df["member"] = raw["LoyaltyNo"].values
        df["status"] = raw["Status"].values
        df["currency"] = "KHR"
    return df, fmt


def _parse_when(when):
    """Mixed layouts: dd/mm/yyyy HH:MM, dd/mm/yyyy hh:MM AM, ISO yyyy-mm-dd HH:MM:SS."""
    out = pd.Series(pd.NaT, index=when.index, dtype="datetime64[ns]")
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y %I:%M %p", "%Y-%m-%d %H:%M:%S"):
        todo = out.isna()
        if not todo.any():
            break
        out.loc[todo] = pd.to_datetime(when[todo], format=fmt, errors="coerce")
    return out


def clean_sales(raw, source_file, catalog, history_end):
    issues = _Issues()
    df, fmt = _standardise(raw)

    # 1. exact duplicate lines (the POS exported the same line twice)
    dup = df.duplicated(subset=["_raw"], keep="first")
    issues.add(df, dup, "duplicate_row", "rejected", "_raw")
    df = df.loc[~dup].copy()

    # 2. timestamps (local Phnom Penh time in every export)
    df["ts_local"] = _parse_when(df["when"])
    bad = df["ts_local"].isna()
    issues.add(df, bad, "bad_date", "rejected", "when")
    future = ~bad & (df["ts_local"].dt.date > history_end)
    issues.add(df, future, "future_date", "rejected", "when")
    df = df.loc[~bad & ~future].copy()

    # 3. branch
    df["branch_id"] = df["branch"].map(catalog.branches)
    unknown_branch = df["branch_id"].isna()
    issues.add(df, unknown_branch, "unknown_branch", "rejected", "branch")
    df = df.loc[~unknown_branch].copy()

    # 4. product: trust the SKU when it is valid, otherwise map the (messy) name
    valid_sku = df["sku"].isin(catalog.products.keys())
    by_name = _norm_text(df["name"]).map(PRODUCT_ALIASES)
    mapped = ~valid_sku & by_name.notna()
    if fmt == "A":
        issues.add(df, mapped & (df["sku"] != ""), "sku_corrected", "fixed", "sku")
        issues.add(df, mapped & (df["sku"] == ""), "sku_from_name", "fixed", "name")
    df.loc[mapped, "sku"] = by_name[mapped]
    unknown_product = ~df["sku"].isin(catalog.products.keys())
    issues.add(df, unknown_product, "unknown_product", "rejected", "name")
    df = df.loc[~unknown_product].copy()
    df["product_id"] = df["sku"].map({k: v[0] for k, v in catalog.products.items()})
    menu = df["sku"].map({k: float(v[1]) for k, v in catalog.products.items()})

    # 5. quantity
    df["quantity"] = _num(df["qty"])
    bad_qty = df["quantity"].isna() | (df["quantity"] == 0)
    issues.add(df, bad_qty, "zero_or_missing_quantity", "rejected", "qty")
    df, menu = df.loc[~bad_qty].copy(), menu[~bad_qty]
    negative = df["quantity"] < 0
    issues.add(df, negative, "negative_quantity_as_refund", "fixed", "qty")
    df["quantity"] = df["quantity"].abs().astype(int)

    # 6. money: riel -> USD, then repair prices that lost their decimal point
    price, disc, total = _num(df["price"]), _num(df["discount"]).fillna(0), _num(df["total"])
    khr = df["currency"] == "KHR"
    price = price.where(~khr, price / KHR_PER_USD)
    disc = disc.where(~khr, (disc / KHR_PER_USD).round(2))
    total = total.where(~khr, (total / KHR_PER_USD).round(2))
    ratio = price / menu
    too_big = ratio.between(50, 150)        # "350" for $3.50
    too_small = ratio.between(0.005, 0.02)  # riel figure divided by 100
    issues.add(df, too_big | too_small, "price_missing_decimal", "fixed", "price")
    price = price.where(~too_big, price / 100).where(~too_small, price * 100)
    # Menu prices are multiples of 5 cents; riel conversion leaves fractions of a cent.
    price = price.where(~khr, (price / 0.05).round() * 0.05)
    ratio = price / menu
    outlier = price.isna() | (ratio > 3) | (ratio < 0.3)
    issues.add(df, outlier, "price_outlier", "rejected", "price")
    keep = ~outlier
    df, price, disc, total = df.loc[keep].copy(), price[keep], disc[keep], total[keep].abs()
    expected = (df["quantity"] * price - disc).round(2)
    tolerance = np.where(df["currency"] == "KHR", 0.10, 0.011)
    mismatch = (total - expected).abs() > tolerance
    issues.add(df, mismatch, "line_total_recomputed", "fixed", "total")
    df["unit_price"], df["discount_amount"], df["line_total"] = price.round(2), disc.round(2), expected

    # 7. categorical fields
    pay = _norm_text(df["payment"]).map(PAYMENT_ALIASES)
    issues.add(df, pay.isna(), "unknown_payment", "fixed", "payment")
    df["payment_method"] = pay.fillna("cash")
    chan = _norm_text(df["channel"]).map(CHANNEL_ALIASES)
    chan = chan.where(chan.notna(), np.where(df["payment_method"] == "delivery_app", "delivery", "walk_in"))
    df["channel"] = chan
    status = _norm_text(df["status"]).map(STATUS_ALIASES)
    issues.add(df, status.isna(), "unknown_status", "fixed", "status")
    status = status.fillna("completed")
    df["order_status"] = status.where(~negative.loc[df.index], "refunded")

    # 8. people
    staff = pd.to_numeric(df["staff"], errors="coerce")
    issues.add(df, staff.isna(), "missing_staff_id", "fixed", "staff")
    df["employee_id"] = staff.fillna(0).astype(int)
    member = pd.to_numeric(df["member"].astype(str).str.extract(r"(\d+)", expand=False), errors="coerce")
    df["customer_id"] = member.where(member.between(1, 10_000_000)).fillna(0).astype(int)

    # 9. keys and time zone
    df["order_ref"] = df["branch"] + "-" + df["receipt"].astype(str)
    df["line_no"] = df.groupby("order_ref").cumcount() + 1
    df["line_key"] = "hist|" + df["order_ref"] + "|" + df["line_no"].astype(str)
    df["sold_at_utc"] = (df["ts_local"].dt.tz_localize("Asia/Phnom_Penh").dt.tz_convert("UTC")
                         .dt.tz_localize(None))
    df["branch_id"] = df["branch_id"].astype(int)
    out = df[SALES_COLUMNS].reset_index(drop=True)
    found = issues.frame()
    found.insert(0, "source_file", source_file)
    return out, found


INVENTORY_COLUMNS = ["snapshot_date", "branch_id", "ingredient_id", "opening_qty", "received_qty", "used_qty",
                     "wasted_qty", "closing_qty"]


def clean_inventory(raw, source_file, catalog):
    issues = _Issues()
    df = raw.copy()
    df["_row"] = np.arange(2, len(df) + 2)
    df["_raw"] = _row_text(raw).values
    dup = df.duplicated(subset=["_raw"], keep="first")
    issues.add(df, dup, "duplicate_row", "rejected", "_raw")
    df = df.loc[~dup].copy()

    df["snapshot_date"] = pd.to_datetime(df["date"], format="%Y-%m-%d", errors="coerce").dt.date
    df["branch_id"] = df["branch"].str.strip().str.upper().map(catalog.branches)
    df["ingredient_id"] = df["ingredient"].str.strip().map(catalog.ingredients)
    bad = df["snapshot_date"].isna() | df["branch_id"].isna() | df["ingredient_id"].isna()
    issues.add(df, bad, "unknown_date_branch_or_ingredient", "rejected", "_raw")
    df = df.loc[~bad].copy()

    qty_cols = ["opening", "received", "used", "wasted", "closing"]
    for c in qty_cols:
        df[c] = _num(df[c]).fillna(0)
    litres = df["unit"].str.strip().str.upper() == "L"
    issues.add(df, litres, "unit_litres_to_ml", "fixed", "unit")
    for c in qty_cols:
        df.loc[litres, c] = df.loc[litres, c] * 1000
    neg = df["wasted"] < 0
    issues.add(df, neg, "negative_waste", "fixed", "wasted")
    df["wasted"] = df["wasted"].abs()
    expected = (df["opening"] + df["received"] - df["used"] - df["wasted"]).round(2)
    off = (df["closing"] - expected).abs() > 0.5
    issues.add(df, off, "closing_recomputed", "fixed", "closing")
    df["closing"] = expected

    out = pd.DataFrame({
        "snapshot_date": df["snapshot_date"], "branch_id": df["branch_id"].astype(int),
        "ingredient_id": df["ingredient_id"].astype(int),
        "opening_qty": df["opening"].round(2), "received_qty": df["received"].round(2),
        "used_qty": df["used"].round(2), "wasted_qty": df["wasted"].round(2), "closing_qty": df["closing"].round(2),
    }).reset_index(drop=True)
    found = issues.frame()
    found.insert(0, "source_file", source_file)
    return out, found


def summarise(issues):
    if issues.empty:
        return {}
    return issues.groupby(["issue", "action"]).size().to_dict()

