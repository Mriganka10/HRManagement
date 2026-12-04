"""Role-knowledge interview questions for non-technical openings (HR, sales, finance, BA).

The general bank (``interview_questions``) is written for engineering roles. For a
non-technical opening the interview uses these questions instead of the system-design,
code and troubleshooting groups, so an HR executive is asked about hiring, payroll and
grievances, not about production incidents. Every question carries its model key points.
"""
from __future__ import annotations

import re

from .interview_keypoints import KeyPoint, _p

Question = tuple[str, list[KeyPoint]]

FAMILIES: dict[str, dict] = {
    "hr": {
        "match": r"\b(?:hr|human resources?|recruit\w*|talent|people (?:ops|operations|partner)|payroll|hrbp|onboarding)\b",
        "title": "HR Practice", "tag": "HR knowledge",
        "questions": [
            ("Walk me through how you would fill an urgent opening for a role you have never hired for before.", [
                _p("Starts with an intake meeting with the hiring manager: must-haves vs nice-to-haves, level, budget",
                   r"\b(?:intake|hiring manager|must-?haves?|nice to have|job description|jd|requirements?|budget|level)\b", "reasoning"),
                _p("Uses several sourcing channels (job boards, LinkedIn, referrals, agencies, campus)",
                   r"\b(?:linkedin|naukri|job boards?|portals?|referrals?|agenc\w*|campus|sourcing|database|headhunt\w*)\b"),
                _p("Screens with structured interviews and a scorecard",
                   r"\b(?:screen\w*|structured|scorecard|assessment|interview panel|shortlist\w*|criteria)\b"),
                _p("Sets a timeline and tracks metrics (time-to-fill, pipeline, offer acceptance)",
                   r"\b(?:timeline|time[- ]to[- ](?:fill|hire)|pipeline|offer acceptance|tracker|daily update|sla)\b", "reasoning"),
            ]),
            ("A new joiner wants to leave in their first month. How would you find out why and reduce early attrition?", [
                _p("Talks to the employee (stay or exit conversation) and their manager to learn the real reason",
                   r"\b(?:talk\w*|conversation|stay interview|exit interview|one-on-one|1:1|manager|feedback|listen)\b", "reasoning"),
                _p("Checks onboarding gaps: buddy, 30-60-90 plan, manager check-ins, induction",
                   r"\b(?:onboarding|induction|buddy|30[- ]60[- ]90|check-?ins?|orientation|training)\b"),
                _p("Checks for a mismatch between the job, the offer and what was promised",
                   r"\b(?:mismatch|expectation\w*|job description|role clarity|offer|promised|salary|culture)\b"),
                _p("Measures early attrition and acts on the pattern (surveys, data, process changes)",
                   r"\b(?:attrition|survey|data|trend|pattern|metric|rate|improve\w*|action plan)\b", "reasoning"),
            ]),
            ("A candidate accepted your offer but has gone silent two weeks before joining. What do you do?", [
                _p("Keeps engaging before joining (pre-boarding calls, welcome mail, team connect)",
                   r"\b(?:pre-?boarding|engag\w*|welcome|regular (?:calls?|touch)|connect with the team|check in)\b"),
                _p("Reaches out through several channels and involves the hiring manager",
                   r"\b(?:call\w*|email|whatsapp|message|linkedin|hiring manager|reference)\b"),
                _p("Keeps backup candidates warm in case of a no-show",
                   r"\b(?:backup|back-?up|pipeline|second choice|shortlist\w*|plan b|other candidates?)\b", "reasoning"),
                _p("Learns from it (counter-offers, reasons) and adjusts the process",
                   r"\b(?:counter[- ]?offer|reason|learn\w*|process|document\w*|notice period)\b", "reasoning", 0.5),
            ]),
            ("Explain the main statutory deductions and contributions on an Indian employee's payslip.", [
                _p("Provident Fund (EPF): employee and employer each contribute 12% of basic (plus DA)",
                   r"\b(?:provident fund|epf|pf)\b"),
                _p("ESI for employees whose wages are within the ESI wage limit",
                   r"\b(?:esi|esic|employees'? state insurance)\b"),
                _p("Professional tax, set by the state",
                   r"\bprofessional tax\b|\bpt\b"),
                _p("Income tax deducted at source (TDS) as per the employee's tax regime and declarations",
                   r"\b(?:tds|income tax|tax deducted|tax regime)\b"),
            ]),
            ("An employee complains that their manager is harassing them. What steps do you take?", [
                _p("Listens, documents the complaint and keeps it confidential",
                   r"\b(?:listen\w*|document\w*|record\w*|in writing|confidential\w*|written complaint)\b"),
                _p("Follows the policy and the right forum (Internal Committee under the POSH Act for sexual harassment)",
                   r"\b(?:posh|internal (?:complaints? )?committee|\bic\b|\bicc\b|policy|grievance procedure)\b"),
                _p("Protects the employee from retaliation and takes interim measures if needed",
                   r"\b(?:retaliat\w*|interim|separate|reporting line|protect\w*|safe)\b", "reasoning"),
                _p("Runs a fair, timely investigation and closes with an outcome and follow-up",
                   r"\b(?:investigat\w*|both sides|evidence|witness\w*|timeline|outcome|action|follow[- ]?up)\b", "reasoning"),
            ]),
            ("How would you measure whether an employee engagement initiative is working?", [
                _p("Sets a baseline and clear metrics (eNPS, survey scores, attrition, absenteeism)",
                   r"\b(?:baseline|enps|survey|pulse|attrition|absentee\w*|participation|metrics?)\b"),
                _p("Compares before and after, by team or segment",
                   r"\b(?:before and after|compare|segment\w*|by team|department|control|trend)\b", "reasoning"),
                _p("Collects qualitative feedback (focus groups, comments)",
                   r"\b(?:focus groups?|feedback|comments|interviews?|conversations?)\b"),
                _p("Acts on the results and reports back to employees and leaders",
                   r"\b(?:act\w*|action plan|report\w*|share\w*|leadership|iterate|improve)\b", "reasoning"),
            ]),
            ("Which HR metrics would you report to leadership every month, and why?", [
                _p("Headcount, joiners and attrition (voluntary vs involuntary)",
                   r"\b(?:headcount|attrition|turnover|joiners?|exits?|voluntary)\b"),
                _p("Hiring metrics: time-to-hire, cost per hire, offer acceptance, open positions",
                   r"\b(?:time[- ]to[- ]hire|cost per hire|offer acceptance|open positions|requisitions?|time[- ]to[- ]fill)\b"),
                _p("Engagement, absenteeism or performance distribution",
                   r"\b(?:engagement|absentee\w*|performance|enps|leave|productivity)\b"),
                _p("Links each metric to a business decision or action",
                   r"\b(?:decision|action|because|business|cost|risk|so that|why)\b", "reasoning"),
            ]),
            ("How do you make interviews fair and reduce bias in hiring?", [
                _p("Structured interviews: the same job-related questions and a scorecard for every candidate",
                   r"\b(?:structured|same questions|scorecard|rubric|rating scale|criteria)\b"),
                _p("Diverse, trained interview panels",
                   r"\b(?:panel|divers\w*|train\w*|unconscious bias|interviewers?)\b"),
                _p("Decisions based on evidence, independently scored before discussion",
                   r"\b(?:evidence|independent\w*|before (?:discussing|discussion)|calibrat\w*|notes)\b", "reasoning"),
                _p("Reviews hiring data for patterns",
                   r"\b(?:data|audit|pattern|review|track\w*|metrics?)\b", "reasoning", 0.5),
            ]),
        ],
    },
    "sales": {
        "match": r"\b(?:sales|business development|bde|bdm|account (?:executive|manager)|inside sales|pre-?sales|key account)\b",
        "title": "Sales Practice", "tag": "Sales knowledge",
        "questions": [
            ("Walk me through how you qualify a new lead.", [
                _p("Uses a qualification framework (BANT, MEDDIC or similar): budget, authority, need, timeline",
                   r"\b(?:bant|meddi\w*|budget|authority|decision[- ]maker|need|timeline|pain)\b"),
                _p("Runs discovery questions to understand the problem",
                   r"\b(?:discovery|questions?|understand|pain points?|challenges?|current process)\b", "reasoning"),
                _p("Disqualifies poor-fit leads early",
                   r"\b(?:disqualif\w*|not a fit|walk away|drop|poor fit|ideal customer|icp)\b", "reasoning"),
                _p("Records it in the CRM with a clear next step",
                   r"\b(?:crm|salesforce|hubspot|zoho|next step|follow[- ]?up|log\w*)\b"),
            ]),
            ("A prospect says your price is too high. How do you respond?", [
                _p("Asks questions to understand the real objection (budget, value, comparison)",
                   r"\b(?:ask\w*|understand|clarif\w*|compar\w*|what (?:do|are) you|why)\b", "reasoning"),
                _p("Shows value and return on investment, not just features",
                   r"\b(?:value|roi|return|sav\w*|cost of (?:doing nothing|inaction)|business case|outcomes?)\b"),
                _p("Offers options (scope, terms, phasing) before discounting",
                   r"\b(?:options?|scope|terms|phas\w*|payment plan|package|tier)\b"),
                _p("Protects margin and agrees a next step",
                   r"\b(?:margin|discount\w* (?:last|only)|not discount|next step|close|agree\w*)\b", "reasoning"),
            ]),
            ("How do you manage and forecast your sales pipeline?", [
                _p("Defines pipeline stages with exit criteria and probabilities",
                   r"\b(?:stages?|probabilit\w*|exit criteria|weighted|funnel)\b"),
                _p("Keeps the CRM updated and reviews it every week",
                   r"\b(?:crm|update\w*|weekly|review\w*|hygiene)\b"),
                _p("Uses conversion rates and pipeline coverage against quota",
                   r"\b(?:conversion|win rate|coverage|quota|target|\d+x)\b"),
                _p("Separates commit from best case and acts on deals at risk",
                   r"\b(?:commit|best case|at risk|slipp\w*|stalled|forecast\w*)\b", "reasoning"),
            ]),
            ("How would you plan your first 90 days in a new sales territory?", [
                _p("Researches the territory and target accounts (ideal customer profile)",
                   r"\b(?:research|accounts?|icp|ideal customer|market|segment\w*|map\w*)\b"),
                _p("Prioritises accounts and builds an outreach plan with targets",
                   r"\b(?:priorit\w*|outreach|cadence|plan|targets?|tier)\b", "reasoning"),
                _p("Learns the product and builds internal relationships",
                   r"\b(?:product|training|pre-?sales|marketing|team|relationships?)\b"),
                _p("Measures early indicators (meetings, pipeline) and adjusts",
                   r"\b(?:meetings|pipeline|metrics?|measure|adjust|review)\b", "reasoning"),
            ]),
            ("Which sales metrics do you track every week?", [
                _p("Activity: calls, emails, meetings booked",
                   r"\b(?:calls?|emails?|meetings?|activit\w*|demos?)\b"),
                _p("Pipeline value and movement between stages",
                   r"\b(?:pipeline|stages?|opportunit\w*|value)\b"),
                _p("Conversion or win rate and sales cycle length",
                   r"\b(?:conversion|win rate|cycle|velocity|close rate)\b"),
                _p("Revenue against quota (and deal size)",
                   r"\b(?:revenue|quota|target|deal size|acv|bookings)\b"),
            ]),
            ("How do you handle a customer who is unhappy after the sale?", [
                _p("Listens and acknowledges the problem quickly",
                   r"\b(?:listen\w*|acknowledg\w*|apolog\w*|understand|empath\w*)\b"),
                _p("Works with internal teams to fix it and sets expectations",
                   r"\b(?:support|team|escalat\w*|fix|resolv\w*|timeline|expectations?)\b", "reasoning"),
                _p("Follows up until it is resolved",
                   r"\b(?:follow[- ]?up|check in|update\w*|close the loop)\b"),
                _p("Uses it to strengthen the relationship and prevent a repeat",
                   r"\b(?:relationship|trust|renew\w*|prevent|feedback|process)\b", "reasoning", 0.5),
            ]),
            ("Explain the difference between a lead, an opportunity and a customer in a CRM.", [
                _p("A lead is a contact or company that has shown interest but is not yet qualified",
                   r"\blead\b.{0,120}\b(?:not (?:yet )?qualified|unqualified|interest|enquir\w*|prospect|raw)\b"),
                _p("An opportunity is a qualified potential deal with a value, stage and expected close date",
                   r"\bopportunit\w*\b.{0,140}\b(?:qualified|deal|value|stage|close date|amount)\b"),
                _p("A customer has bought (closed-won)",
                   r"\bcustomer\b.{0,100}\b(?:bought|purchas\w*|closed|won|paying|signed)\b"),
            ]),
        ],
    },
    "finance": {
        "match": r"\b(?:financ\w*|accountant|accounts?|accounting|audit\w*|tax|treasury|fp&a|controller|bookkeep\w*|ca\b)\b",
        "title": "Finance and Accounting", "tag": "Finance knowledge",
        "questions": [
            ("Explain the difference between accrual and cash accounting.", [
                _p("Accrual records revenue when earned and expenses when incurred, regardless of cash",
                   r"\baccrual\b.{0,160}\b(?:earned|incurred|regardless|when the (?:service|sale|work)|matching)\b"),
                _p("Cash basis records only when cash is received or paid",
                   r"\bcash\b.{0,120}\b(?:received|paid|comes in|goes out|bank)\b"),
                _p("Accrual follows the matching principle and is required for company financial reporting",
                   r"\b(?:matching|required|companies act|ind as|gaap|ifrs|standard)\b", "reasoning"),
            ]),
            ("Walk me through how the three financial statements are linked.", [
                _p("Net profit from the P&L flows into retained earnings (equity) on the balance sheet",
                   r"\b(?:net (?:profit|income))\b.{0,120}\b(?:retained earnings|reserves|equity|balance sheet)\b"),
                _p("The cash flow statement starts from net profit and adjusts for non-cash items like depreciation",
                   r"\b(?:cash flow)\b.{0,160}\b(?:net (?:profit|income)|non-?cash|depreciation|add(?:ed)? back)\b"),
                _p("Working-capital changes link the balance sheet to operating cash flow",
                   r"\b(?:working capital|receivables?|payables?|inventor\w*)\b"),
                _p("Closing cash on the cash flow statement equals cash on the balance sheet",
                   r"\b(?:closing|ending) (?:cash|balance)\b|\bcash (?:on|in) the balance sheet\b"),
            ]),
            ("How do you perform a bank reconciliation, and what differences are common?", [
                _p("Compares the cash book/ledger with the bank statement for the period",
                   r"\b(?:compare|match\w*|ledger|cash book|bank statement|books?)\b"),
                _p("Timing differences: cheques issued but not presented, deposits in transit",
                   r"\b(?:timing|outstanding cheques?|not (?:yet )?presented|in transit|uncleared|unpresented)\b"),
                _p("Items only the bank has recorded: charges, interest, direct debits, errors",
                   r"\b(?:bank charges|interest|direct debits?|errors?|ecs|nach|fees)\b"),
                _p("Posts adjusting entries and investigates unexplained items",
                   r"\b(?:adjust\w*|journal entr\w*|investigat\w*|follow up|unexplained|clear)\b", "reasoning"),
            ]),
            ("How does input tax credit work under GST?", [
                _p("GST paid on purchases is set off against GST payable on sales",
                   r"\b(?:set off|offset|adjust\w*|credit)\b.{0,140}\b(?:output|payable|sales|liabilit\w*)\b"),
                _p("Conditions: a valid tax invoice, goods/services received, supplier has filed and it appears in GSTR-2B",
                   r"\b(?:invoice|received|gstr-?2b|gstr-?2a|supplier (?:has )?filed|return)\b"),
                _p("Intra-state supplies carry CGST + SGST, inter-state supplies carry IGST",
                   r"\b(?:cgst|sgst|igst|intra-?state|inter-?state)\b"),
                _p("Credit is not available on blocked items",
                   r"\b(?:blocked|ineligible|17\(5\)|not (?:allowed|available))\b", "reasoning", 0.5),
            ]),
            ("What is working capital, and how would you improve a company's cash position?", [
                _p("Working capital = current assets minus current liabilities",
                   r"\bcurrent assets\b.{0,60}\b(?:minus|less|-)\b.{0,40}\bcurrent liabilities\b"),
                _p("Collect receivables faster (credit terms, follow-up, early-payment incentives)",
                   r"\b(?:receivables?|debtors?|collect\w*|credit terms|dso)\b"),
                _p("Manage payables and inventory (supplier terms, stock levels)",
                   r"\b(?:payables?|creditors?|suppliers?|inventor\w*|stock|dpo)\b"),
                _p("Forecasts cash regularly",
                   r"\b(?:forecast\w*|cash flow (?:plan|projection)|budget\w*)\b", "reasoning"),
            ]),
            ("How do you handle the month-end close?", [
                _p("Works from a close checklist with owners and deadlines",
                   r"\b(?:checklist|calendar|deadlines?|owners?|timeline|day \d)\b", "reasoning"),
                _p("Books accruals, prepayments and provisions",
                   r"\b(?:accruals?|prepa\w*|provisions?|depreciation)\b"),
                _p("Reconciles bank, receivables, payables and intercompany balances",
                   r"\b(?:reconcil\w*|bank|receivables?|payables?|intercompany|sub-?ledger)\b"),
                _p("Reviews variances before reporting",
                   r"\b(?:variance|review\w*|analy[sz]\w*|budget vs|reporting|flux)\b", "reasoning"),
            ]),
            ("A vendor payment was made twice. What do you do?", [
                _p("Confirms the duplicate from the ledger and bank statement",
                   r"\b(?:confirm\w*|verify|ledger|bank statement|check\w*)\b", "reasoning"),
                _p("Recovers it: refund or adjustment against the next invoice (credit/debit note)",
                   r"\b(?:refund|recover\w*|adjust\w*|next invoice|credit note|debit note)\b"),
                _p("Corrects the accounting entries",
                   r"\b(?:entr(?:y|ies)|journal|reverse|correct\w*|books)\b"),
                _p("Prevents it: duplicate-invoice checks, three-way match, approval controls",
                   r"\b(?:duplicate (?:check|invoice)|three[- ]way|3-way|control\w*|approval|maker[- ]checker|prevent\w*)\b", "reasoning"),
            ]),
        ],
    },
    "business_analyst": {
        "match": r"\b(?:business analyst|\bba\b|product analyst|functional (?:analyst|consultant)|requirements analyst)\b",
        "title": "Business Analysis", "tag": "BA knowledge",
        "questions": [
            ("Write acceptance criteria for a login feature.", [
                _p("Uses a testable format such as Given / When / Then",
                   r"\b(?:given|when|then|acceptance criteria|scenario)\b"),
                _p("Covers successful login with valid credentials",
                   r"\b(?:valid (?:credentials|password|user)|successful(?:ly)? log|redirect\w* to|dashboard)\b"),
                _p("Covers failures: wrong password, locked account, error messages",
                   r"\b(?:invalid|wrong|incorrect|lock\w*|error message|attempts)\b"),
                _p("Covers edge cases: forgot password, session timeout, security",
                   r"\b(?:forgot|reset|session|timeout|remember me|captcha|mfa|otp)\b", "reasoning"),
            ]),
            ("How would you map and improve an existing business process?", [
                _p("Maps the current (as-is) process with a flowchart or BPMN swimlanes",
                   r"\b(?:as-?is|current (?:state|process)|flowchart|bpmn|swim ?lanes?|process map)\b"),
                _p("Finds bottlenecks and waste with data from the people who do the work",
                   r"\b(?:bottlenecks?|waste|delays?|rework|handoffs?|data|interview\w*|observe)\b", "reasoning"),
                _p("Designs the to-be process with stakeholders",
                   r"\b(?:to-?be|future (?:state|process)|redesign|automat\w*|stakeholders?)\b"),
                _p("Measures the improvement with KPIs",
                   r"\b(?:kpis?|metrics?|measure\w*|cycle time|cost|before and after)\b", "reasoning"),
            ]),
            ("How do you decide which features to build first?", [
                _p("Uses a prioritisation method (MoSCoW, RICE, value vs effort)",
                   r"\b(?:moscow|rice|value vs\.? effort|impact|effort|prioriti[sz]ation)\b"),
                _p("Ties priority to business goals and stakeholders' needs",
                   r"\b(?:business (?:goals?|value)|objectives?|stakeholders?|customers?|okrs?)\b", "reasoning"),
                _p("Considers dependencies, risk and constraints",
                   r"\b(?:dependenc\w*|risks?|constraints?|regulat\w*|deadline)\b", "reasoning"),
                _p("Uses data where it exists",
                   r"\b(?:data|usage|analytics|feedback|evidence)\b", "content", 0.5),
            ]),
            ("Explain the difference between functional and non-functional requirements, with examples.", [
                _p("Functional requirements describe what the system must do (features, behaviour)",
                   r"\bfunctional\b.{0,120}\b(?:what the system|features?|behaviou?r|must do|functions?)\b"),
                _p("Non-functional requirements describe how well: performance, security, usability, availability",
                   r"\b(?:performance|security|usability|availability|scalab\w*|reliab\w*|response time)\b"),
                _p("Gives concrete, measurable examples",
                   r"\b(?:for example|e\.g\.|such as|\d+ ?(?:seconds?|ms|%|users))\b", "reasoning"),
            ]),
            ("How do you confirm that a delivered feature meets the requirement?", [
                _p("Traces test cases back to the acceptance criteria",
                   r"\b(?:test cases?|traceab\w*|acceptance criteria|rtm|requirements? traceability)\b"),
                _p("Runs or supports user acceptance testing (UAT)",
                   r"\b(?:uat|user acceptance|business users? test)\b"),
                _p("Gets stakeholder sign-off",
                   r"\b(?:sign-?off|approv\w*|stakeholders?|demo)\b"),
                _p("Checks outcomes after release with metrics or feedback",
                   r"\b(?:after release|metrics?|kpis?|feedback|adoption|monitor\w*)\b", "reasoning", 0.5),
            ]),
            ("Which SQL query would you write to find customers who placed no order last month?", [
                _p("Uses LEFT JOIN with a NULL check, or NOT EXISTS / NOT IN against the orders table",
                   r"\b(?:left (?:outer )?join|not exists|not in|is null|except)\b"),
                _p("Filters orders to last month's date range",
                   r"\b(?:date|month|between|>=|interval|date_trunc|last month)\b"),
                _p("Selects the customer columns from the customers table",
                   r"\b(?:select)\b.{0,80}\b(?:customer\w*)\b"),
            ]),
            ("How do you document requirements so developers and testers understand them the same way?", [
                _p("Writes user stories or a BRD/FRD in clear language",
                   r"\b(?:user stor\w*|brd|frd|srs|requirements? document)\b"),
                _p("Adds acceptance criteria for every requirement",
                   r"\b(?:acceptance criteria|given|definition of done)\b"),
                _p("Uses visuals: process flows, wireframes, data definitions",
                   r"\b(?:wireframes?|mock-?ups?|diagrams?|flows?|data dictionary|examples?)\b"),
                _p("Keeps it versioned and traceable, and walks the team through it",
                   r"\b(?:version\w*|traceab\w*|walk-?through|review\w*|confluence|jira)\b", "reasoning"),
            ]),
        ],
    },
}

TECHNICAL_TOPICS = {"technical_judgment", "system_design", "quality_and_incidents", "coding_exercise",
                    "data_engineering", "cloud_operations", "ml_and_ai", "technical_leadership"}


def family_for(title: str) -> str | None:
    """The non-technical family of a role title, or None for technical roles."""
    lowered = (title or "").casefold()
    if re.search(r"\b(?:engineer|developer|programmer|devops|sre|data scientist|architect|qa|tester)\b", lowered):
        return None
    for key, family in FAMILIES.items():
        if re.search(family["match"], lowered):
            return key
    return None


def role_group(family: str) -> dict:
    data = FAMILIES[family]
    return {"title": data["title"], "tag": data["tag"], "topic": f"role_{family}", "questions": [q for q, _ in data["questions"]]}


def question_points() -> dict[str, list[KeyPoint]]:
    """Key points of every question here, keyed like ``interview_keypoints.QUESTION_POINTS``."""
    return {re.sub(r"\s+", " ", question.strip().lower()): points
            for family in FAMILIES.values() for question, points in family["questions"]}
