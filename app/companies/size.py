def estimate_size(employees: float, turnover_eur: float, balance_sheet_eur: float) -> str:
    """Same thresholds as the company form: headcount and either turnover or balance sheet."""

    def fits(max_employees: float, max_turnover: float, max_balance: float) -> bool:
        return employees < max_employees and (
            turnover_eur <= max_turnover or balance_sheet_eur <= max_balance
        )

    if fits(10, 2_000_000, 2_000_000):
        return "MICRO"
    if fits(50, 10_000_000, 10_000_000):
        return "SMALL"
    if fits(250, 50_000_000, 43_000_000):
        return "MEDIUM"
    return "LARGE"
