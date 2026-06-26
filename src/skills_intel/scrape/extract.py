"""
Skill extraction from raw job description text.
Matches against O*NET skill taxonomy + a curated tech/cert/soft-skill list.
No LLM required — pure string matching.
"""
from __future__ import annotations
import re

# O*NET 35-skill taxonomy (all skills in the database)
ONET_SKILLS = [
    "Active Listening", "Speaking", "Reading Comprehension", "Writing",
    "Mathematics", "Science", "Critical Thinking", "Active Learning",
    "Learning Strategies", "Monitoring", "Social Perceptiveness",
    "Coordination", "Persuasion", "Negotiation", "Instructing",
    "Service Orientation", "Complex Problem Solving", "Operations Analysis",
    "Technology Design", "Equipment Selection", "Installation",
    "Programming", "Operations Monitoring", "Operation and Control",
    "Equipment Maintenance", "Troubleshooting", "Repairing",
    "Quality Control Analysis", "Judgment and Decision Making",
    "Systems Analysis", "Systems Evaluation", "Time Management",
    "Management of Financial Resources", "Management of Material Resources",
    "Management of Personnel Resources",
]

# Technology tools found in office job postings
TECH_TOOLS = [
    "Microsoft Office", "Excel", "Word", "PowerPoint", "Outlook",
    "Google Workspace", "Google Sheets", "Google Docs",
    "QuickBooks", "Xero", "Sage", "FreshBooks",
    "Salesforce", "HubSpot", "Zoho CRM",
    "SAP", "Oracle", "NetSuite", "Workday",
    "Slack", "Microsoft Teams", "Zoom",
    "Asana", "Trello", "Monday.com", "Notion",
    "DocuSign", "Adobe Acrobat", "PDF",
    "Zendesk", "Freshdesk", "ServiceNow",
    "ADP", "Paychex", "Gusto",
    "SharePoint", "OneDrive", "Google Drive",
    "Shopify", "Square", "Stripe",
    "Canva", "Adobe",
    "SQL", "Tableau", "Power BI",
    "Jira", "Confluence",
    "Dropbox", "Box",
    "VoIP", "RingCentral", "Dialpad",
    "Calendly", "Acuity",
]

# Certifications commonly required in office roles
CERTIFICATIONS = [
    "CPA", "CMA", "EA", "CPP", "PHR", "SPHR", "SHRM",
    "Notary", "Paralegal", "CAP", "PACE", "Microsoft Certified",
    "QuickBooks Certified", "Bookkeeper Certification",
    "Medical Billing Certified", "AAPC", "AHIMA",
    "Project Management", "PMP", "Six Sigma", "Lean",
]

# Soft skills / work-style terms
SOFT_SKILLS = [
    "communication", "organization", "multitask", "detail-oriented",
    "detail oriented", "time management", "problem solving",
    "teamwork", "collaboration", "customer service", "interpersonal",
    "written communication", "verbal communication", "adaptability",
    "prioritization", "self-motivated", "proactive", "fast-paced",
    "confidentiality", "discretion", "initiative", "follow-up",
    "follow through", "deadline", "accuracy", "efficiency",
]

# Education levels
EDU_PATTERNS = [
    (r"bachelor['’]?s?\s+degree|b\.?s\.?\b|b\.?a\.?\b", "Bachelor's degree"),
    (r"associate['’]?s?\s+degree|a\.?s\.?\b|a\.?a\.?\b", "Associate degree"),
    (r"high school diploma|ged", "High school diploma"),
    (r"master['’]?s?\s+degree|m\.?s\.?\b|m\.?b\.?a\.?\b", "Master's degree"),
]

# Experience year patterns
EXP_PATTERN = re.compile(
    r"(\d+)\s*(?:\+|or more|to \d+)?\s*years?\s+(?:of\s+)?(?:experience|exp)", re.IGNORECASE
)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower())


def extract_skills(description: str) -> dict:
    """
    Extract structured skills data from a raw job description.
    Returns a dict with keys: onet_skills, tech_tools, certifications,
    soft_skills, education, min_years_exp.
    """
    norm = _normalize(description)

    result: dict = {
        "onet_skills": [],
        "tech_tools": [],
        "certifications": [],
        "soft_skills": [],
        "education": None,
        "min_years_exp": None,
    }

    for skill in ONET_SKILLS:
        if skill.lower() in norm:
            result["onet_skills"].append(skill)

    for tool in TECH_TOOLS:
        if tool.lower() in norm:
            result["tech_tools"].append(tool)

    for cert in CERTIFICATIONS:
        if cert.lower() in norm:
            result["certifications"].append(cert)

    for soft in SOFT_SKILLS:
        if soft in norm:
            result["soft_skills"].append(soft)

    for pattern, label in EDU_PATTERNS:
        if re.search(pattern, norm):
            result["education"] = label
            break

    exp_matches = EXP_PATTERN.findall(description)
    if exp_matches:
        result["min_years_exp"] = min(int(y) for y in exp_matches)

    return result
