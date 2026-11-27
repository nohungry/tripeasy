"""權限預期表：照抄 P6a spec §2.1、§2.2，不讀後端檔案（改錯後端表時測試才會紅）。"""

ROLES = ["admin", "product_manager", "marketing", "support", "User"]

_ALL = [
    "product:read", "product:write", "changeinfo:read", "changeinfo:write",
    "promotion:read", "promotion:write", "coupon:read", "coupon:write",
    "member:read", "order:read", "order:refund", "order:cancel",
    "role:write", "service:reply",
]  # fmt: skip

ALL_PERMISSIONS = frozenset(_ALL)

EXPECTED: dict[str, frozenset[str]] = {
    "admin": frozenset(_ALL),
    "product_manager": frozenset({
        "product:read", "product:write", "changeinfo:read", "changeinfo:write",
    }),
    "marketing": frozenset({
        "promotion:read", "promotion:write", "coupon:read", "coupon:write", "member:read",
    }),
    "support": frozenset({
        "product:read", "changeinfo:read", "promotion:read", "coupon:read", "member:read",
        "order:read", "order:refund", "order:cancel", "service:reply",
    }),
    "User": frozenset(),
}  # fmt: skip
