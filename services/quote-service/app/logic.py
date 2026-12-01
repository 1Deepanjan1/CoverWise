"""Premium estimation engine (simple, transparent rating factors)."""

from coverwise_common.errors import ApiError

TAX_RATE = 0.18  # GST on insurance premiums (simulated)

TERM_LIMITS = {"health": (1, 3), "life": (10, 40), "motor": (1, 1), "travel": (1, 1)}


def age_factor(category: str, age: int) -> float:
    if category == "motor":
        return 1.15 if age < 25 else 1.0  # young drivers are higher risk
    if category == "travel":
        return 1.8 if age >= 60 else 1.0
    if category == "life":
        bands = [(30, 1.0), (40, 1.35), (50, 2.0), (200, 3.2)]
    else:
        bands = [(25, 0.9), (35, 1.0), (45, 1.25), (55, 1.6), (200, 2.1)]
    return next(f for limit, f in bands if age <= limit)


def calculate_premium(plan: dict, inputs: dict) -> dict:
    category = plan["category"]["slug"]
    age = inputs["age"]
    if not plan["min_age"] <= age <= plan["max_age"]:
        raise ApiError(400, f"This plan is available for ages {plan['min_age']}-{plan['max_age']}")

    base_si = float(plan["sum_insured"])
    sum_insured = float(inputs.get("sum_insured") or base_si)
    if not 0.5 * base_si <= sum_insured <= 2 * base_si:
        raise ApiError(400, f"Sum insured must be between {0.5 * base_si:,.0f} and {2 * base_si:,.0f}")

    lo, hi = TERM_LIMITS[category]
    term = int(inputs.get("term_years") or (plan["term_years"] if category == "life" else 1))
    if not lo <= term <= hi:
        raise ApiError(400, f"Term must be between {lo} and {hi} years for {category} plans")

    base = float(plan["base_premium"])
    factors: list[tuple[str, float]] = [("Age factor", age_factor(category, age))]
    factors.append(("Sum insured factor", round((sum_insured / base_si) ** 0.8, 4)))

    if category in ("health", "life") and inputs.get("smoker"):
        factors.append(("Smoker loading", 1.5))
    if category in ("health", "travel"):
        members = int(inputs.get("members") or 1)
        if members > 1:
            factors.append((f"{members} members", round(1 + 0.45 * (members - 1), 2)))
    if category == "motor":
        vehicle_age = int(inputs.get("vehicle_age") or 0)
        factors.append(("Vehicle age factor", round(max(0.6, 1 - 0.07 * vehicle_age), 2)))
    if category == "travel":
        days = int(inputs.get("trip_days") or 7)
        factors.append((f"Trip length ({days} days)", round(max(1.0, days / 7) ** 0.85, 4)))
    if category == "life":
        # Base premium is quoted for the plan's default term; scale annual premium mildly with term.
        factors.append(("Policy term factor", round((term / plan["term_years"]) ** 0.3, 4)))

    annual = base
    for _, f in factors:
        annual *= f
    annual = round(annual, 2)

    # Health multi-year: pay upfront with a discount. Life: annual premium (first year collected now).
    payable_years = term if category == "health" else 1
    discount = 0.95 if payable_years >= 2 else 1.0
    net = round(annual * payable_years * discount, 2)
    tax = round(net * TAX_RATE, 2)
    total = round(net + tax, 2)

    # kind: "amount" (rupees) or "factor" (multiplier) so clients can format each line correctly.
    breakdown = [{"label": "Base premium", "value": base, "kind": "amount"}]
    breakdown += [{"label": label, "value": f, "kind": "factor"} for label, f in factors]
    breakdown.append({"label": "Annual premium", "value": annual, "kind": "amount"})
    if payable_years > 1:
        breakdown.append({"label": f"{payable_years}-year upfront (5% discount)", "value": net, "kind": "amount"})
    breakdown += [
        {"label": "GST (18%)", "value": tax, "kind": "amount"},
        {"label": "Total payable", "value": total, "kind": "amount"},
    ]

    return {
        "sum_insured": sum_insured,
        "term_years": term,
        "annual_premium": annual,
        "tax_amount": tax,
        "total_premium": total,
        "breakdown": breakdown,
    }


def compare_highlights(plans: list[dict]) -> dict:
    def best(key, reverse=True):
        chosen = sorted(plans, key=key, reverse=reverse)[0]
        return chosen["id"]

    return {
        "lowest_premium": best(lambda p: p["base_premium"], reverse=False),
        "highest_cover": best(lambda p: p["sum_insured"]),
        "best_claim_ratio": best(lambda p: p["provider"]["claim_settlement_ratio"]),
        "best_rating": best(lambda p: p["provider"]["rating"]),
    }
