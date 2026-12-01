"""Fictional providers, categories and plans. Any resemblance to real insurers is coincidental."""

import re

from sqlalchemy import func, select

from coverwise_common.db import Database

from .models import Category, Plan, Provider

PROVIDERS = [
    ("Aster Health Assurance", 4.5, 97.8, 2006, "Health specialist with a large cashless hospital network."),
    ("Northwind Life", 4.6, 98.9, 1998, "Long-standing life insurer known for fast death-claim settlement."),
    ("Kestrel General", 4.2, 95.1, 2009, "General insurer covering motor, travel and home."),
    ("BlueHarbor Travel Cover", 4.3, 96.4, 2012, "Travel-first insurer with 24x7 global assistance."),
    ("Meridian Mutual", 4.4, 97.2, 2001, "Multi-line mutual insurer with customer-owned governance."),
    ("Solace Insurance", 4.1, 94.6, 2015, "Digital-first insurer focused on simple, affordable plans."),
]

CATEGORIES = [
    (
        "health",
        "Health Insurance",
        "Hospitalisation, day-care and critical illness cover for you and your family.",
        "heart",
    ),
    (
        "life",
        "Term Life Insurance",
        "Financial protection for your family with high cover at low premiums.",
        "umbrella",
    ),
    ("motor", "Motor Insurance", "Comprehensive and third-party cover for your car or two-wheeler.", "car"),
    (
        "travel",
        "Travel Insurance",
        "Medical emergencies, trip cancellation and baggage loss while travelling.",
        "plane",
    ),
]

# Tuple fields: provider, category, name, base_premium, sum_insured, term,
#               summary, benefits, exclusions, features, min_age, max_age, popular
PLANS = [
    (
        "Aster Health Assurance",
        "health",
        "Aster Care Plus",
        9800,
        500000,
        1,
        "Comprehensive individual & family floater health cover.",
        ["Cashless at 9,500+ hospitals", "No room-rent capping", "Free annual health check-up", "Restore benefit 100%"],
        ["Cosmetic surgery", "Self-inflicted injuries", "First 30 days except accidents"],
        {
            "waiting_period": "2 years for pre-existing",
            "network_hospitals": 9500,
            "co_pay": "0%",
            "no_claim_bonus": "50%",
        },
        18,
        65,
        True,
    ),
    (
        "Aster Health Assurance",
        "health",
        "Aster Supreme Shield",
        16500,
        1500000,
        1,
        "High sum insured plan with global second opinion and OPD cover.",
        ["OPD cover up to ₹10,000", "Global second opinion", "Maternity cover after 2 years", "Unlimited restore"],
        ["Experimental treatments", "War and nuclear risks"],
        {
            "waiting_period": "1 year for pre-existing",
            "network_hospitals": 9500,
            "co_pay": "0%",
            "no_claim_bonus": "100%",
        },
        18,
        70,
        True,
    ),
    (
        "Meridian Mutual",
        "health",
        "Meridian Family Floater",
        12400,
        1000000,
        1,
        "One sum insured shared by the whole family.",
        ["Covers up to 6 members", "Day-care procedures", "Ambulance cover ₹5,000", "AYUSH treatment"],
        ["Dental unless due to accident", "Infertility treatment"],
        {
            "waiting_period": "3 years for pre-existing",
            "network_hospitals": 7200,
            "co_pay": "10% above 60",
            "no_claim_bonus": "25%",
        },
        18,
        65,
        False,
    ),
    (
        "Solace Insurance",
        "health",
        "Solace Essential Health",
        6200,
        300000,
        1,
        "Affordable starter health plan for young professionals.",
        ["Cashless at 6,000+ hospitals", "Pre & post hospitalisation 30/60 days", "Tele-consultations"],
        ["Pre-existing diseases for 4 years", "Room rent above 1% of sum insured"],
        {
            "waiting_period": "4 years for pre-existing",
            "network_hospitals": 6000,
            "co_pay": "0%",
            "no_claim_bonus": "10%",
        },
        18,
        50,
        False,
    ),
    (
        "Kestrel General",
        "health",
        "Kestrel Senior Care",
        21000,
        500000,
        1,
        "Health cover designed for senior citizens.",
        ["Entry up to age 75", "Domiciliary treatment", "Pre-existing covered after 1 year"],
        ["Hearing aids", "Spectacles and contact lenses"],
        {
            "waiting_period": "1 year for pre-existing",
            "network_hospitals": 5800,
            "co_pay": "20%",
            "no_claim_bonus": "10%",
        },
        55,
        80,
        False,
    ),
    (
        "Northwind Life",
        "life",
        "Northwind iSecure Term",
        11200,
        10000000,
        30,
        "Pure term cover with optional terminal illness benefit.",
        [
            "₹1 Cr cover",
            "Terminal illness payout",
            "Tax benefits as per prevailing law",
            "Special rates for non-smokers",
        ],
        ["Suicide within first 12 months"],
        {
            "claim_settlement_days": 7,
            "payout_options": "Lump sum / monthly",
            "riders": "Accidental death, waiver of premium",
        },
        18,
        60,
        True,
    ),
    (
        "Meridian Mutual",
        "life",
        "Meridian Life Guard",
        9400,
        7500000,
        25,
        "Affordable term plan with return-of-premium option.",
        ["₹75 L cover", "Accidental death rider", "Premium waiver on disability"],
        ["Death due to hazardous sports", "Suicide within first 12 months"],
        {"claim_settlement_days": 10, "payout_options": "Lump sum", "riders": "Critical illness"},
        18,
        55,
        False,
    ),
    (
        "Solace Insurance",
        "life",
        "Solace Smart Term",
        7600,
        5000000,
        20,
        "Online term plan with instant policy issuance.",
        ["₹50 L cover", "Instant e-policy", "Life-stage cover increase"],
        ["Suicide within first 12 months", "Undisclosed pre-existing conditions"],
        {"claim_settlement_days": 14, "payout_options": "Lump sum / staggered", "riders": "None"},
        18,
        50,
        False,
    ),
    (
        "Northwind Life",
        "life",
        "Northwind Legacy Max",
        18900,
        20000000,
        35,
        "High-cover term plan for long-term family security.",
        ["₹2 Cr cover", "Whole-life option up to age 99", "Critical illness rider", "Spouse cover add-on"],
        ["Suicide within first 12 months"],
        {"claim_settlement_days": 5, "payout_options": "Lump sum / income", "riders": "All riders available"},
        21,
        55,
        False,
    ),
    (
        "Kestrel General",
        "motor",
        "Kestrel DriveSafe Comprehensive",
        8900,
        600000,
        1,
        "Own damage + third-party cover for private cars.",
        ["Zero depreciation add-on", "24x7 roadside assistance", "Cashless at 4,500+ garages", "Engine protection"],
        ["Drunk driving", "Driving without valid licence", "Consequential damage"],
        {"idv_basis": "Insured Declared Value", "network_garages": 4500, "ncb_protection": True},
        18,
        75,
        True,
    ),
    (
        "Meridian Mutual",
        "motor",
        "Meridian Car Secure",
        7400,
        500000,
        1,
        "Value comprehensive car insurance with quick claims.",
        ["Cashless at 3,200 garages", "Personal accident cover ₹15 L", "Key replacement"],
        ["Wear and tear", "Electrical breakdown"],
        {"idv_basis": "Insured Declared Value", "network_garages": 3200, "ncb_protection": False},
        18,
        75,
        False,
    ),
    (
        "Solace Insurance",
        "motor",
        "Solace Two-Wheeler Plus",
        2100,
        90000,
        1,
        "Comprehensive cover for bikes and scooters.",
        ["Instant policy", "Pillion rider cover", "Doorstep claim inspection"],
        ["Racing or speed testing", "Commercial use"],
        {"idv_basis": "Insured Declared Value", "network_garages": 2800, "ncb_protection": False},
        18,
        75,
        False,
    ),
    (
        "BlueHarbor Travel Cover",
        "travel",
        "BlueHarbor Globe Trotter",
        1450,
        4000000,
        1,
        "International travel medical cover per trip (up to 7 days base).",
        ["Medical cover $50,000", "Trip cancellation", "Baggage loss", "24x7 global assistance"],
        ["Adventure sports", "Pre-existing conditions"],
        {"coverage_region": "Worldwide excl. USA/Canada", "trip_type": "Single trip", "covid_cover": True},
        18,
        70,
        True,
    ),
    (
        "BlueHarbor Travel Cover",
        "travel",
        "BlueHarbor Americas Elite",
        2600,
        8000000,
        1,
        "Premium cover including USA & Canada.",
        ["Medical cover $100,000", "Flight delay compensation", "Passport loss", "Emergency evacuation"],
        ["Travel against medical advice", "War zones"],
        {"coverage_region": "Worldwide incl. USA/Canada", "trip_type": "Single trip", "covid_cover": True},
        18,
        70,
        False,
    ),
    (
        "Kestrel General",
        "travel",
        "Kestrel Asia Explorer",
        890,
        2000000,
        1,
        "Budget travel cover for Asian destinations.",
        ["Medical cover $25,000", "Baggage delay", "Personal liability"],
        ["Adventure sports", "Pregnancy-related claims"],
        {"coverage_region": "Asia", "trip_type": "Single trip", "covid_cover": False},
        18,
        65,
        False,
    ),
    (
        "Aster Health Assurance",
        "travel",
        "Aster Student Abroad",
        3900,
        6000000,
        1,
        "Study-abroad medical and tuition protection.",
        ["Medical cover $75,000", "Study interruption", "Sponsor protection", "Compassionate visit"],
        ["Pre-existing conditions", "Self-inflicted injury"],
        {"coverage_region": "Worldwide", "trip_type": "Student", "covid_cover": True},
        16,
        35,
        False,
    ),
]


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def seed(database: Database) -> None:
    with database.SessionLocal() as db:
        if db.scalar(select(func.count()).select_from(Plan)):
            return
        providers = {}
        for name, rating, csr, year, desc in PROVIDERS:
            p = Provider(
                name=name,
                slug=_slug(name),
                rating=rating,
                claim_settlement_ratio=csr,
                founded_year=year,
                description=desc,
            )
            db.add(p)
            providers[name] = p
        categories = {}
        for slug, name, desc, icon in CATEGORIES:
            c = Category(slug=slug, name=name, description=desc, icon=icon)
            db.add(c)
            categories[slug] = c
        db.flush()
        for prov, cat, name, premium, si, term, summary, benefits, exclusions, features, mn, mx, popular in PLANS:
            db.add(
                Plan(
                    provider_id=providers[prov].id,
                    category_id=categories[cat].id,
                    name=name,
                    slug=_slug(name),
                    base_premium=premium,
                    sum_insured=si,
                    term_years=term,
                    coverage_summary=summary,
                    benefits=benefits,
                    exclusions=exclusions,
                    features=features,
                    min_age=mn,
                    max_age=mx,
                    is_popular=popular,
                )
            )
        db.commit()
