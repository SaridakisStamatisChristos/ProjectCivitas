"""Necessary ecological capacity gate, separate from finite economic survival."""

def resource_gate(*, final_stock: int, capacity: int, extraction_total: int, periods: int = 100) -> bool:
    """Rate 0.025 is frozen in E5/E6; logistic maximum is floor(K/160).
    
    Passing is not sufficient for indefinite sustainability. Exclude extinct
    resources even when observed extraction is zero. Compare exact integers.
    """
    if any(type(x) is not int for x in (final_stock, capacity, extraction_total, periods)):
        raise ValueError("resource gate expects integer stocks and flows")
    if capacity <= 0 or periods <= 0 or not 0 <= final_stock <= capacity or extraction_total < 0:
        raise ValueError("invalid resource gate domain")
    return final_stock > 0 and extraction_total <= periods * (capacity // 160)
