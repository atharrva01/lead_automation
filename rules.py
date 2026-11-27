"""Which roles to target, by employee count. Edit POC_RULES after manager review."""

# (smallest size, largest size, roles)
POC_RULES = [
    (1, 10, ["Founder", "Co-founder"]),
    (11, 50, ["Founder", "Co-founder", "CEO", "Finance Manager"]),
    (51, 200, ["CFO", "Finance Head", "Finance Manager", "Founder"]),
    (201, 999, ["CFO", "Finance Director", "Finance Controller", "Finance Manager"]),
]


# LinkedIn's company size ranges, by the smallest size in each.
SIZE_RANGES = [(1, "0–1"), (2, "2–10"), (11, "11–50"), (51, "51–200"), (201, "201–500"),
               (501, "501–1,000"), (1001, "1,001–5,000"), (5001, "5,001–10,000"),
               (10001, "10,001+")]


def size_label(employees):
    """For example 30 -> "11–50 employees". Empty if the size is not known."""
    if employees is None:
        return ""
    labels = [label for start, label in SIZE_RANGES if start <= employees]
    return f"{labels[-1]} employees" if labels else ""


def roles_for(employees):
    """Return the target roles. Empty for unknown sizes and for 1,000+."""
    if employees is None:
        return []
    for low, high, roles in POC_RULES:
        if low <= employees <= high:
            return list(roles)
    return []
