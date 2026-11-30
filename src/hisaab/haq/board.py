"""The Delhi construction workers' welfare board: who can register, what it needs, what it pays.

Copied from the board's own pages and kept as data, with the date it was checked, so every
answer Hisaab gives can be traced to a source and updated in one place. Hisaab explains and
prepares; the board decides.
"""

from dataclasses import dataclass, field

SOURCE_RULES = "https://bocw.delhi.gov.in/bocw/procedure-registration-and-renewal-membership"
SOURCE_SCHEMES = "https://bocw.delhi.gov.in/bocw/welfare-schemes"
CHECKED_ON = "30 Nov 2026"


@dataclass(frozen=True)
class Document:
    id: str
    name_hi: str
    name_en: str
    accepted_en: str


@dataclass(frozen=True)
class Benefit:
    id: str
    name_hi: str  # spoken: amounts are in words, written by hand, never by a model
    name_en: str
    amount_en: str
    condition_en: str
    applies_when: frozenset[str] = field(default_factory=frozenset)  # profile tags; empty = all
    years_of_membership: int = 0


@dataclass(frozen=True)
class Board:
    state: str
    name_en: str
    min_days: int
    min_age: int
    max_age: int
    first_fee: int
    renewal_fee: int
    documents: tuple[Document, ...]
    benefits: tuple[Benefit, ...]


DELHI = Board(
    state="Delhi",
    name_en="Delhi Building and Other Construction Workers Welfare Board",
    min_days=90,
    min_age=18,
    max_age=60,
    first_fee=25,
    renewal_fee=20,
    documents=(
        Document(
            "age",
            "उम्र का सबूत",
            "Proof of age",
            "Voter ID, ration card, driving licence or another government document; "
            "else a notarised affidavit",
        ),
        Document(
            "address",
            "दिल्ली के पते का सबूत",
            "Proof of local (Delhi) address",
            "Aadhaar, ration card, bank or post office passbook with photo, voter ID, "
            "electricity or water bill, registered rent agreement, among others",
        ),
        Document(
            "work",
            "90 दिन काम का प्रमाण",
            "Certificate of 90 days' employment",
            "From the employer or contractor; for labour-chowk workers, from a registered "
            "construction union; if neither, the worker's own signed self-certificate",
        ),
    ),
    benefits=(
        Benefit(
            "maternity",
            "बच्चे के जन्म पर तीस हज़ार रुपये",
            "Maternity benefit",
            "₹30,000",
            "Women members and wives of members, up to 2 children",
            frozenset({"pregnancy"}),
        ),
        Benefit(
            "education",
            "बच्चों की पढ़ाई के लिए हर महीने पाँच सौ से दस हज़ार रुपये तक",
            "Education assistance",
            "₹500 to ₹10,000 a month by class and course",
            "For members' children: from class I to engineering, medicine or MBA",
            frozenset({"children_in_school"}),
        ),
        Benefit(
            "medical",
            "पाँच दिन अस्पताल में भर्ती होने पर दस हज़ार रुपये तक",
            "Medical assistance",
            "Up to ₹10,000",
            "When hospitalised for 5 days or more after an accident or illness",
        ),
        Benefit(
            "pension",
            "साठ साल के बाद हर महीने तीन हज़ार रुपये पेंशन",
            "Pension",
            "₹3,000 a month",
            "At 60, for members; ₹300 a month more for each year of membership beyond 5",
        ),
        Benefit(
            "disability",
            "स्थायी विकलांगता पर एक लाख रुपये और हर महीने तीन हज़ार की पेंशन",
            "Disability ex-gratia and pension",
            "₹1,00,000 and ₹3,000 a month",
            "On permanent disability",
        ),
        Benefit(
            "accident_death",
            "काम पर दुर्घटना में मृत्यु होने पर परिवार को दो लाख रुपये",
            "Accidental death benefit",
            "₹2,00,000",
            "To nominees if a member dies in an accident at work",
        ),
        Benefit(
            "tools",
            "औज़ार खरीदने के लिए पाँच हज़ार रुपये",
            "Tool grant",
            "₹5,000 once in 5 years",
            "After 3 years of membership, under 55",
            years_of_membership=3,
        ),
        Benefit(
            "marriage",
            "शादी पर पैंतीस से इक्यावन हज़ार रुपये",
            "Marriage assistance",
            "₹35,000 to ₹51,000",
            "For the member or 2 children, after 3 years of membership",
            frozenset({"children"}),
            years_of_membership=3,
        ),
    ),
)
