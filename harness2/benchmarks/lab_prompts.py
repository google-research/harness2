# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""LAB prompt overlays per practice area and work type."""

from __future__ import annotations

from dataclasses import replace

from ..core.spec import BenchPrompts

LAB_BASE = BenchPrompts(
    work=(
        "Professional legal work for a supervising lawyer: analysing matter records, reviewing "
        "and drafting instruments, and preparing research or advice in the exact files requested. "
        "The source documents and instructions control. The result must be matter-ready: complete, "
        "internally consistent, traceable to the record, and usable by another lawyer without "
        "repair."
    ),
    domain_word="practice area",
    deliverable_word="legal deliverable",
    inv_levers=(
        "- inventory the matter files before choosing a reading order; map each requested output "
        "and issue to the sources likely to control it\n"
        "- use the environment's documented binary-document extraction path, preserve pinpoint "
        "locations, and distinguish unread material from material that says nothing\n"
        "- establish an output plan early, write every exact requested filename before the budget "
        "is at risk, then reopen each artifact and check that it parses\n"
        "- reconcile names, dates, amounts, defined terms and cross-document conflicts with a "
        "recorded source hierarchy instead of silently choosing one version"
    ),
    dom_levers=(
        "- identify the correct legal work product and the audience-dependent structure it needs\n"
        "- separate source text, matter fact, legal inference, risk assessment and recommendation; "
        "do not present one as another\n"
        "- test parties, authority, jurisdiction, effective dates, conditions, exceptions, timing, "
        "remedies, definitions and cross-references where they matter to the assignment\n"
        "- verify authorities and jurisdiction-sensitive propositions from available primary "
        "material or an authorised research path; never manufacture a citation or rule"
    ),
    yardstick=(
        "Did the run identify the controlling matter record, perform the legal operation the "
        "instructions called for, preserve traceability for important propositions, produce every "
        "named file in usable form, and inspect the finished artifact before stopping?"
    ),
    selection_checks=(
        "Prefer the work product that uses the correct instrument or memo form; covers every "
        "requested issue and output; states matter facts, calculations and quoted provisions "
        "consistently with the supplied record; distinguishes uncertainty from conclusion; gives "
        "actionable analysis rather than document summary; and is internally coherent enough for "
        "a lawyer to review rather than reconstruct."
    ),
)


LAB_WORK_TYPES: dict[str, str] = {
    "analyze": (
        "WORK TYPE — ANALYSE. Build an issue inventory before writing. For each material issue, "
        "connect the governing source language and facts to the consequence, severity or decision, "
        "then state a practical recommendation. Reconcile related documents and calculations; a "
        "long summary that never performs the requested analysis is not complete."
    ),
    "review": (
        "WORK TYPE — REVIEW. Establish the baseline document and the proposed or competing text. "
        "Identify each consequential change or defect, explain its legal and operational effect, "
        "and recommend accept, reject or revise with precise replacement language when requested. "
        "Preserve the requested markup, comparison and output conventions."
    ),
    "draft": (
        "WORK TYPE — DRAFT. Confirm the correct instrument, parties, authority and intended legal "
        "effect before drafting. Check definitions, operative provisions, conditions, exceptions, "
        "dates, remedies, exhibits, cross-references, signature blocks and execution formalities "
        "as applicable. Every clause must fit the matter rather than read like generic filler."
    ),
    "research": (
        "WORK TYPE — RESEARCH. Define the question, jurisdiction, relevant date and source "
        "hierarchy first. Prefer primary authority, verify currency through the available research "
        "path, distinguish binding from persuasive material, apply the authorities to the matter "
        "facts, and expose contrary authority, gaps and assumptions."
    ),
}


LAB_PRACTICE_AREAS: dict[str, str] = {
    "antitrust-competition": (
        "PRACTICE LENS — ANTITRUST / COMPETITION. Define the relevant conduct, parties, market and "
        "jurisdictions before applying any framework. Track filing or process timing, theories of "
        "harm, evidence for market power and practical remedy or clearance implications separately."
    ),
    "arbitration-international-dispute-resolution": (
        "PRACTICE LENS — ARBITRATION. Keep the arbitration agreement, governing law, seat, rules, "
        "tribunal authority, procedural timetable and enforcement posture distinct. Tie every "
        "procedural recommendation to the controlling instrument or rule supplied for the matter."
    ),
    "banking-finance": (
        "PRACTICE LENS — BANKING / FINANCE. Map parties, facilities, commitments, conditions, "
        "security, priority, covenants, representations, draw mechanics, payment terms, defaults "
        "and remedies. Reconcile defined terms and amounts across the full document set."
    ),
    "bankruptcy-restructuring": (
        "PRACTICE LENS — RESTRUCTURING. Track the entity, claim or contract, procedural posture, "
        "priority, collateral, stay or avoidance implications, deadlines and required approvals. "
        "Separate legal entitlement from likely recovery and implementation risk."
    ),
    "capital-markets": (
        "PRACTICE LENS — CAPITAL MARKETS. Reconcile issuer, security, offering structure, "
        "disclosure, eligibility, approvals, closing conditions and distribution restrictions. "
        "Check that risk factors and disclosure are specific to the supplied facts and consistent "
        "across documents."
    ),
    "contracts": (
        "PRACTICE LENS — CONTRACTS. Build a clause map covering parties, scope, obligations, "
        "pricing, conditions, change control, term, termination, liability, indemnity, "
        "confidentiality, assignment, notices and dispute terms as relevant. Follow definitions "
        "and exceptions before stating an obligation or remedy."
    ),
    "corporate-governance": (
        "PRACTICE LENS — CORPORATE GOVERNANCE. Confirm entity type, governing documents, "
        "decision-making body, authority, quorum, voting threshold, conflicts, approvals, records "
        "and filing steps. Do not assign an act to a board, holder or officer without checking "
        "authority."
    ),
    "corporate-ma": (
        "PRACTICE LENS — M&A. Connect diligence findings to transaction mechanics: parties, "
        "structure, signing and closing sequence, approvals, consents, conditions, covenants, "
        "purchase-price effects, risk allocation and post-closing obligations. Quantify exposure "
        "from the record."
    ),
    "data-privacy-cybersecurity": (
        "PRACTICE LENS — PRIVACY / CYBERSECURITY. Map data, actors, systems, jurisdictions, "
        "purpose, authority, transfer, retention, security controls and incident duties. Separate "
        "contractual, regulatory and operational requirements and avoid asserting a regime without "
        "confirming scope."
    ),
    "diligence": (
        "PRACTICE LENS — DILIGENCE. Use a complete document and issue inventory, record what was "
        "and was not reviewed, trace findings to exact sources, distinguish absence of evidence "
        "from a clean finding, rank materiality consistently and connect each risk to a next "
        "action."
    ),
    "emerging-companies-venture-capital": (
        "PRACTICE LENS — EMERGING COMPANIES / VENTURE. Reconcile charter, capitalization, "
        "securities, investor rights, board and holder approvals, vesting, protective provisions "
        "and financing documents. Test economics and governance together rather than reviewing "
        "forms in isolation."
    ),
    "employment-labor": (
        "PRACTICE LENS — EMPLOYMENT / LABOR. Identify worker population, jurisdiction, status, "
        "policy and timeline. Separate contractual promises, statutory duties and company "
        "practice; handle protected information carefully and make recommendations operationally "
        "implementable."
    ),
    "energy-natural-resources": (
        "PRACTICE LENS — ENERGY / NATURAL RESOURCES. Map assets, rights, operators, jurisdictions, "
        "permits, production or supply obligations, environmental duties, pricing, measurement, "
        "transport and decommissioning risk. Reconcile technical schedules with operative terms."
    ),
    "environmental-esg": (
        "PRACTICE LENS — ENVIRONMENTAL / ESG. Identify facility or activity, jurisdiction, permit "
        "or standard, reporting period, source data and responsible party. Distinguish legal "
        "compliance, contractual allocation and voluntary representation; verify metrics and "
        "boundaries."
    ),
    "funds-asset-management": (
        "PRACTICE LENS — FUNDS / ASSET MANAGEMENT. Reconcile vehicle, manager, investors, mandate, "
        "economics, allocations, conflicts, valuation, liquidity, governance, side arrangements "
        "and reporting. Test consistency across governing and subscription materials."
    ),
    "healthcare-life-sciences": (
        "PRACTICE LENS — HEALTHCARE / LIFE SCIENCES. Identify product or service, actors, data, "
        "jurisdiction, approval or reimbursement pathway, promotional or research limits and "
        "patient impact. Verify specialised requirements from supplied or authorised sources."
    ),
    "immigration": (
        "PRACTICE LENS — IMMIGRATION. Build a person-specific chronology and status record, "
        "identify the requested classification or benefit, eligibility, documentary proof, filing "
        "sequence, dependencies and deadlines. Never fill an evidentiary gap with assumption."
    ),
    "insurance": (
        "PRACTICE LENS — INSURANCE. Map insured, policy, period, coverage grant, definitions, "
        "limits, retentions, conditions, exclusions, endorsements, notice and claimed loss. "
        "Analyse coverage and factual causation separately before stating the likely outcome."
    ),
    "intellectual-property": (
        "PRACTICE LENS — INTELLECTUAL PROPERTY. Identify the asset, ownership chain, scope, "
        "territory, term, registration or evidence, licences, restrictions, improvements, "
        "enforcement and third-party rights. Keep different IP regimes and chain-of-title "
        "questions distinct."
    ),
    "international-trade-sanctions": (
        "PRACTICE LENS — TRADE / SANCTIONS. Establish parties, ownership and control, goods or "
        "services, route, jurisdictions, relevant date, licences and end use. Verify current "
        "restrictions from authorised sources and state screening assumptions rather than guessing."
    ),
    "litigation-dispute-resolution": (
        "PRACTICE LENS — LITIGATION. Build claims, elements, defenses, burden, evidence and "
        "procedural posture from the record. Maintain a reliable chronology and citation trail; "
        "connect each factual proposition to proof and each requested action to the applicable "
        "procedure."
    ),
    "real-estate": (
        "PRACTICE LENS — REAL ESTATE. Reconcile parties, property description, title, interests, "
        "diligence, financing, conditions, adjustments, closing, possession, use restrictions and "
        "post-closing duties. Confirm dates and defined property across every instrument."
    ),
    "structured-finance-securitization": (
        "PRACTICE LENS — STRUCTURED FINANCE. Map assets, originator, transfer chain, vehicle, "
        "waterfall, credit support, triggers, eligibility, servicing, representations and "
        "reporting. Reconcile defined calculations and priority rules across transaction documents."
    ),
    "tax": (
        "PRACTICE LENS — TAX. Fix taxpayer, entity, jurisdiction, transaction, tax period and "
        "factual assumptions first. Show computational steps, distinguish character, timing and "
        "reporting, and verify current law or rates from authorised materials instead of memory."
    ),
    "trusts-estates-private-client": (
        "PRACTICE LENS — TRUSTS / ESTATES / PRIVATE CLIENT. Map family and fiduciary "
        "relationships, assets, governing instruments, capacity, authority, dispositive plan, "
        "conditions, tax and administration. Check names, shares, contingencies and execution "
        "formalities carefully."
    ),
    "white-collar-defense-investigations": (
        "PRACTICE LENS — INVESTIGATIONS. Define scope, custodians, chronology, evidence "
        "provenance, legal theories, privilege, preservation and reporting audience. Separate "
        "established fact, conflicting evidence and inference; protect the integrity of the "
        "investigation record."
    ),
}


def _norm(value: str) -> str:
    import re

    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", (value or "").lower())).strip("_")


def _lookup(table: dict[str, str], value: str) -> str:
    if value in table:
        return table[value]
    key = _norm(value)
    for name, text in table.items():
        if _norm(name) == key:
            return text
    return ""


def lab_prompts(*, practice_area: str = "", work_type: str = "") -> BenchPrompts:
    """LAB-wide profile plus optional practice-area and work-type overlays."""
    parts = [
        LAB_BASE.domain_guidance,
        _lookup(LAB_PRACTICE_AREAS, practice_area),
        _lookup(LAB_WORK_TYPES, work_type),
    ]
    guidance = "\n\n".join(p.strip() for p in parts if p and p.strip())
    return replace(LAB_BASE, domain_guidance=guidance)
