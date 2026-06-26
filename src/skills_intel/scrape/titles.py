"""
Clerical/office job titles to scrape, grouped by SOC cluster.
Covers all 23 sub-groups of SOC 43 (Office & Administrative Support)
plus adjacent white-collar roles that show up in real job boards.
"""

TITLES: list[str] = [
    # 43-1xxx Management
    "office manager", "administrative services manager",

    # 43-2xxx Communications
    "switchboard operator", "receptionist", "information clerk",

    # 43-3xxx Financial clerks
    "billing clerk", "bookkeeper", "accounts payable clerk",
    "accounts receivable clerk", "payroll clerk", "bank teller",
    "brokerage clerk", "credit clerk", "loan interviewer",
    "procurement clerk", "tax preparer",

    # 43-4xxx Information & record clerks
    "customer service representative", "file clerk",
    "human resources assistant", "correspondence clerk",
    "court clerk", "eligibility interviewer",
    "hotel front desk clerk", "library assistant",
    "license clerk", "order clerk", "patient services representative",
    "reservation agent",

    # 43-5xxx Material recording / scheduling
    "dispatch clerk", "inventory clerk", "mail clerk",
    "office clerk", "production planner", "shipping clerk",
    "stock clerk", "weigher",

    # 43-6xxx Secretaries & admin assistants
    "administrative assistant", "executive assistant",
    "legal secretary", "medical secretary", "secretary",
    "office coordinator", "virtual assistant",

    # 43-7xxx Computer operators
    "data entry clerk", "word processor", "typist",

    # 43-9xxx Other office support
    "desktop publisher", "insurance policy clerk",
    "mail sorter", "office machine operator",
    "proofreader", "statistical assistant",

    # Adjacent white-collar (high demand, skill-adjacent)
    "scheduling coordinator", "project coordinator",
    "operations coordinator", "office administrator",
    "hr coordinator", "payroll administrator",
    "collections specialist", "billing specialist",
    "intake coordinator", "claims processor",
    "document controller", "contract administrator",
    "compliance clerk", "data analyst entry level",
    "accounts clerk", "finance assistant",
]
