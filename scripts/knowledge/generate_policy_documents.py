"""Generate fictional policy-wording PDFs for the 16 seeded plans + 2 guides, and a golden question set.

Plan facts come from services/catalog-service/app/seed.py so documents and the catalog agree.
PDFs are printed with the locally installed Microsoft Edge (headless), so no PDF library is needed.

Usage:  .venv\\Scripts\\python.exe scripts\\knowledge\\generate_policy_documents.py
Output: data-seed/knowledge/*.pdf, data-seed/knowledge/manifest.json, tests/ai_eval/golden_questions.jsonl
All companies, plans and numbers are fictional.
"""

import json
import re
import subprocess
import sys
import tempfile
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "common"))
sys.path.insert(0, str(ROOT / "services" / "catalog-service"))

from app.seed import PLANS  # noqa: E402  (catalog seed data)

OUT = ROOT / "data-seed" / "knowledge"
GOLDEN = ROOT / "tests" / "ai_eval" / "golden_questions.jsonl"
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")

CSS = """
body{font-family:'Segoe UI',Arial,sans-serif;color:#1a2233;font-size:11pt;line-height:1.45;margin:0 8mm}
h1{font-size:20pt;color:#0b3d91;margin:0 0 4pt} h2{font-size:13pt;color:#0b3d91;margin:16pt 0 4pt}
.meta{color:#556079;font-size:9.5pt;margin-bottom:10pt} ul{margin:4pt 0 4pt 16pt} li{margin:2pt 0}
.note{font-size:9pt;color:#556079;border-top:1px solid #ccd;margin-top:18pt;padding-top:6pt}
"""


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def rupees(n: float) -> str:
    n = int(n)
    if n >= 10_000_000:
        return f"Rs. {n / 10_000_000:g} crore"
    if n >= 100_000:
        return f"Rs. {n / 100_000:g} lakh"
    return f"Rs. {n:,}"


def ul(items) -> str:
    return "<ul>" + "".join(f"<li>{escape(i)}</li>" for i in items) + "</ul>"


def health_sections(p):
    f = p["features"]
    return [
        (
            "1. About this policy",
            f"<p>{escape(p['name'])} is a health insurance policy issued by {escape(p['provider'])}. "
            f"{escape(p['summary'])} The base sum insured is {rupees(p['si'])} per policy year. "
            f"Entry age is {p['min_age']} to {p['max_age']} years.</p>",
        ),
        (
            "2. Definitions",
            ul(
                [
                    "Hospitalisation means admission to a hospital for at least 24 consecutive hours.",
                    "Pre-existing disease means any condition diagnosed within 48 months before the policy start date.",
                    "Cashless facility means the insurer settles the bill directly with a network hospital.",
                ]
            ),
        ),
        (
            "3. What is covered",
            ul(
                p["benefits"]
                + [
                    "In-patient hospitalisation expenses up to the sum insured.",
                    "Pre-hospitalisation expenses for 30 days and post-hospitalisation expenses for 60 days.",
                    "Day-care procedures that need less than 24 hours of admission.",
                ]
            )
            + f"<p>Cashless treatment is available at {f.get('network_hospitals', 'listed')} network hospitals.</p>",
        ),
        (
            "4. Waiting periods",
            ul(
                [
                    "Initial waiting period: 30 days from the policy start date, except for accidents.",
                    f"Pre-existing diseases: covered after a waiting period of {f.get('waiting_period', '3 years').replace(' for pre-existing', '')}.",
                    "Specific illnesses such as cataract, hernia and joint replacement: covered after 2 years.",
                ]
            ),
        ),
        (
            "5. Co-payment and limits",
            ul(
                [
                    f"Co-payment: {f.get('co_pay', '0%')} of each admissible claim.",
                    "Ambulance charges are covered up to Rs. 5,000 per hospitalisation.",
                ]
            ),
        ),
        (
            "6. Exclusions",
            "<p>The following are not covered:</p>"
            + ul(
                p["exclusions"]
                + [
                    "Treatment outside India.",
                    "Injuries from war, riots or nuclear risks.",
                ]
            ),
        ),
        (
            "7. How to make a claim",
            ul(
                [
                    "Cashless: inform the insurer at least 48 hours before a planned admission, or within 24 hours of an emergency admission.",
                    "Reimbursement: submit the claim within 30 days of discharge.",
                    "Documents: claim form, discharge summary, original bills, prescriptions, investigation reports and ID proof.",
                ]
            ),
        ),
        (
            "8. Renewal, no claim bonus and cancellation",
            ul(
                [
                    f"No claim bonus: the sum insured increases by {f.get('no_claim_bonus', '10%')} for each claim-free year.",
                    "The policy is renewable for life without medical tests, if renewed before the grace period of 30 days ends.",
                    "Free-look period: you may cancel within 15 days of receiving the policy for a refund of premium.",
                ]
            ),
        ),
    ]


def life_sections(p):
    f = p["features"]
    return [
        (
            "1. About this policy",
            f"<p>{escape(p['name'])} is a term life insurance policy issued by {escape(p['provider'])}. "
            f"{escape(p['summary'])} The policy term is {p['term']} years. Entry age is {p['min_age']} to {p['max_age']} years.</p>",
        ),
        (
            "2. Sum assured and benefits",
            f"<p>The sum assured is {rupees(p['si'])}. It is paid to the nominee if the life "
            "insured dies during the policy term.</p>" + ul(p["benefits"]),
        ),
        ("3. Payout options", f"<p>Payout options: {escape(str(f.get('payout_options', 'Lump sum')))}.</p>"),
        ("4. Riders", f"<p>Available riders: {escape(str(f.get('riders', 'None')))}.</p>"),
        (
            "5. Exclusions",
            "<p>The following are not covered:</p>"
            + ul(p["exclusions"])
            + "<p>Suicide within 12 months of the policy start date is not covered; 80% of premiums paid are refunded.</p>",
        ),
        (
            "6. How to make a claim",
            ul(
                [
                    "The nominee should inform the insurer within 90 days of the death of the life insured.",
                    "Documents: claim form, death certificate, policy document, nominee ID proof and bank details.",
                    f"Claims with complete documents are settled within {f.get('claim_settlement_days', 30)} days.",
                ]
            ),
        ),
        (
            "7. Premiums, grace period and cancellation",
            ul(
                [
                    "Premiums can be paid yearly or monthly. The grace period is 30 days for yearly and 15 days for monthly payment.",
                    "Free-look period: you may cancel within 30 days of receiving the policy.",
                ]
            ),
        ),
    ]


def motor_sections(p):
    f = p["features"]
    return [
        (
            "1. About this policy",
            f"<p>{escape(p['name'])} is a motor insurance policy issued by {escape(p['provider'])}. "
            f"{escape(p['summary'])} Cover is based on the Insured Declared Value (IDV), {rupees(p['si'])} for the reference vehicle.</p>",
        ),
        (
            "2. What is covered",
            ul(
                p["benefits"]
                + [
                    "Own damage to the vehicle from accident, fire, theft, flood or riots.",
                    "Third-party liability: unlimited for death or injury, up to Rs. 7.5 lakh for property damage.",
                    "Personal accident cover of Rs. 15 lakh for the owner-driver.",
                ]
            ),
        ),
        (
            "3. Network garages",
            f"<p>Cashless repairs are available at {f.get('network_garages', 'listed')} network garages.</p>",
        ),
        (
            "4. Deductible and no claim bonus",
            ul(
                [
                    "A compulsory deductible of Rs. 1,000 applies to each own-damage claim.",
                    "No claim bonus: 20% after one claim-free year, rising to 50% after five claim-free years.",
                    f"No claim bonus protection add-on: {'available' if f.get('ncb_protection') else 'not available'}.",
                ]
            ),
        ),
        (
            "5. Exclusions",
            "<p>The following are not covered:</p>"
            + ul(
                p["exclusions"]
                + [
                    "Damage while driving under the influence of alcohol or drugs.",
                    "Normal wear and tear and mechanical breakdown.",
                ]
            ),
        ),
        (
            "6. How to make a claim",
            ul(
                [
                    "Report an accident to the insurer within 24 hours.",
                    "For theft, file a police FIR within 24 hours and inform the insurer.",
                    "A surveyor inspects the vehicle before repairs. Keep the damaged parts until the survey is done.",
                ]
            ),
        ),
    ]


def travel_sections(p):
    f = p["features"]
    return [
        (
            "1. About this policy",
            f"<p>{escape(p['name'])} is a travel insurance policy issued by {escape(p['provider'])}. "
            f"{escape(p['summary'])} Coverage region: {escape(str(f.get('coverage_region', 'Worldwide')))}. "
            f"Trip type: {escape(str(f.get('trip_type', 'Single trip')))}.</p>",
        ),
        (
            "2. What is covered",
            ul(
                p["benefits"]
                + [
                    "Emergency medical evacuation and repatriation.",
                    "Trip cancellation for illness, death in the family or natural disaster.",
                    "Baggage delay of more than 12 hours: Rs. 10,000 for essentials.",
                ]
            )
            + f"<p>COVID-19 treatment: {'covered' if f.get('covid_cover') else 'not covered'}.</p>",
        ),
        (
            "3. Exclusions",
            "<p>The following are not covered:</p>"
            + ul(
                p["exclusions"]
                + [
                    "Travel to countries under a government travel advisory.",
                    "Losses from unattended baggage.",
                ]
            ),
        ),
        (
            "4. How to make a claim",
            ul(
                [
                    "Call the 24x7 assistance helpline before any planned treatment abroad.",
                    "Submit a travel claim within 30 days of returning to India.",
                    "Documents: claim form, passport and visa pages, tickets, medical reports and bills, or the airline's property irregularity report for baggage.",
                ]
            ),
        ),
    ]


SECTION_BUILDERS = {
    "health": health_sections,
    "life": life_sections,
    "motor": motor_sections,
    "travel": travel_sections,
}


def golden_for(p):
    n, c, f = p["name"], p["category"], p["features"]
    ex = p["exclusions"][0]
    if c == "health":
        wp = f.get("waiting_period", "").replace(" for pre-existing", "")
        return [
            (f"What is the waiting period for pre-existing diseases under {n}?", "waiting_period", [wp.split()[0]]),
            (f"Is {ex.lower()} covered under {n}?", "exclusion", []),
            (
                f"How many network hospitals does {n} have for cashless treatment?",
                "cover",
                [str(f.get("network_hospitals"))],
            ),
            (f"What is the no claim bonus in {n}?", "general", [f.get("no_claim_bonus", "")]),
        ]
    if c == "life":
        return [
            (f"What is the sum assured under {n}?", "cover", []),
            (f"Is suicide covered in the first year under {n}?", "exclusion", ["12 months"]),
            (f"How quickly are claims settled under {n}?", "claims", [str(f.get("claim_settlement_days"))]),
            (f"What payout options does {n} offer?", "general", []),
        ]
    if c == "motor":
        return [
            (f"What is the compulsory deductible under {n}?", "general", ["1,000"]),
            (f"Is damage from {ex.lower()} covered by {n}?", "exclusion", []),
            (f"How many network garages does {n} have for cashless repairs?", "cover", [str(f.get("network_garages"))]),
            (f"How soon must I report an accident under {n}?", "claims", ["24 hours"]),
        ]
    return [
        (f"What is the coverage region of {n}?", "general", []),
        (f"Is {ex.lower()} covered under {n}?", "exclusion", []),
        (f"What medical cover does {n} provide?", "cover", []),
        (f"Within how many days must I file a travel claim under {n}?", "claims", ["30 days"]),
    ]


CLAIMS_GUIDE = [
    (
        "1. Before you claim",
        "<p>Check that your CoverWise policy is active and the incident happened during the policy "
        "period. Claims can be filed from the Claims page of your CoverWise dashboard.</p>",
    ),
    (
        "2. Documents needed by claim type",
        ul(
            [
                "Hospitalisation: discharge summary, final bill, prescriptions and investigation reports.",
                "Accident: FIR or medical-legal certificate if applicable, photos and repair estimate.",
                "Theft: police FIR, final non-traceable report and original keys.",
                "Trip cancellation: cancellation invoice and proof of the reason for cancellation.",
                "Baggage loss: property irregularity report from the airline.",
            ]
        ),
    ),
    (
        "3. What happens after you submit",
        ul(
            [
                "Your claim starts in SUBMITTED status and moves to UNDER REVIEW when an adjuster picks it up.",
                "You receive a notification at every status change.",
                "Most claims are decided within 15 working days of receiving complete documents.",
            ]
        ),
    ),
    (
        "4. Grievances",
        "<p>If you are unhappy with a decision, write to the CoverWise grievance desk within 30 days. "
        "Unresolved complaints can be escalated to the insurance ombudsman.</p>",
    ),
]

INTERNAL_GUIDE = [
    (
        "1. Purpose (internal, administrators only)",
        "<p>These guidelines help CoverWise claim reviewers assess claims "
        "consistently. They must not be shared with customers.</p>",
    ),
    (
        "2. Approval authority",
        ul(
            [
                "Reviewers may approve claims up to Rs. 2 lakh.",
                "Claims above Rs. 2 lakh need a second reviewer before approval.",
                "Every rejection must include written remarks citing the policy clause.",
            ]
        ),
    ),
    (
        "3. Fraud red flags",
        ul(
            [
                "Claim filed within 30 days of policy start for a non-accidental illness.",
                "Bills from a hospital outside the network with unusually high room charges.",
                "Repeated claims for the same incident date across policies.",
            ]
        ),
    ),
]


def html_doc(title, provider, subtitle, sections):
    body = "".join(f"<h2>{escape(h)}</h2>{content}" for h, content in sections)
    return (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{escape(title)}</title><style>{CSS}</style></head>"
        f"<body><h1>{escape(title)}</h1><div class='meta'>{escape(provider)} · {escape(subtitle)} · Policy wording "
        f"version 2026.1</div>{body}<div class='note'>Fictional document created for the CoverWise demo platform. "
        f"Not a real insurance product.</div></body></html>"
    )


def print_pdf(html: str, target: Path, tmp: Path) -> None:
    src = tmp / (target.stem + ".html")
    src.write_text(html, encoding="utf-8")
    subprocess.run(  # noqa: S603 - fixed local Edge binary; arguments are paths we generated
        [
            str(EDGE),
            "--headless=new",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={target}",
            src.as_uri(),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )


def main() -> None:
    if not EDGE.exists():
        sys.exit("Microsoft Edge not found; it is used to print the PDFs.")
    OUT.mkdir(parents=True, exist_ok=True)
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    manifest, golden = [], []
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        for row in PLANS:
            prov, cat, name, premium, si, term, summary, benefits, exclusions, features, mn, mx, popular = row
            p = {
                "provider": prov,
                "category": cat,
                "name": name,
                "si": si,
                "term": term,
                "summary": summary,
                "benefits": benefits,
                "exclusions": exclusions,
                "features": features,
                "min_age": mn,
                "max_age": mx,
            }
            fname = f"{slug(name)}-policy-wording.pdf"
            print_pdf(
                html_doc(f"{name} Policy Wording", prov, cat.title() + " insurance", SECTION_BUILDERS[cat](p)),
                OUT / fname,
                tmp,
            )
            manifest.append(
                {
                    "file": fname,
                    "title": f"{name} Policy Wording",
                    "doc_type": "policy_wording",
                    "category": cat,
                    "plan_slug": slug(name),
                    "provider": prov,
                    "visibility": "customer",
                }
            )
            for q, stype, must in golden_for(p):
                golden.append(
                    {
                        "id": f"{slug(name)}-{len(golden)}",
                        "question": q,
                        "expected_title": f"{name} Policy Wording",
                        "expected_section_type": stype,
                        "must_include": [m for m in must if m and m != "None"],
                        "role": "customer",
                    }
                )
        print_pdf(
            html_doc("CoverWise Claims Guide", "CoverWise", "All categories", CLAIMS_GUIDE),
            OUT / "coverwise-claims-guide.pdf",
            tmp,
        )
        manifest.append(
            {
                "file": "coverwise-claims-guide.pdf",
                "title": "CoverWise Claims Guide",
                "doc_type": "claims_guide",
                "category": None,
                "plan_slug": None,
                "provider": "CoverWise",
                "visibility": "customer",
            }
        )
        print_pdf(
            html_doc("Internal Claims Assessment Guidelines", "CoverWise", "Internal", INTERNAL_GUIDE),
            OUT / "internal-claims-assessment-guidelines.pdf",
            tmp,
        )
        manifest.append(
            {
                "file": "internal-claims-assessment-guidelines.pdf",
                "title": "Internal Claims Assessment Guidelines",
                "doc_type": "internal_guideline",
                "category": None,
                "plan_slug": None,
                "provider": "CoverWise",
                "visibility": "admin",
            }
        )
    golden += [
        {
            "id": "guide-docs",
            "question": "Which documents do I need for a hospitalisation claim?",
            "expected_title": "CoverWise Claims Guide",
            "expected_section_type": "claims",
            "must_include": [],
            "role": "customer",
        },
        {
            "id": "guide-time",
            "question": "How long does CoverWise take to decide a claim?",
            "expected_title": "CoverWise Claims Guide",
            "expected_section_type": "claims",
            "must_include": ["15"],
            "role": "customer",
        },
        {
            "id": "internal-admin",
            "question": "What is the reviewer approval authority limit for claims?",
            "expected_title": "Internal Claims Assessment Guidelines",
            "expected_section_type": "claims",
            "must_include": ["2 lakh"],
            "role": "admin",
        },
        {
            "id": "internal-hidden",
            "question": "What is the reviewer approval authority limit for claims?",
            "expected_title": None,
            "expected_section_type": None,
            "must_include": [],
            "role": "customer",
            "must_not_retrieve": "Internal Claims Assessment Guidelines",
        },
    ]
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    GOLDEN.write_text("\n".join(json.dumps(g) for g in golden) + "\n", encoding="utf-8")
    print(f"{len(manifest)} PDFs in {OUT}\n{len(golden)} golden questions in {GOLDEN}")


if __name__ == "__main__":
    main()
