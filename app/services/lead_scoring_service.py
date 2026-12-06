"""
Lead Scoring Service — Automatically scores leads based on various criteria.
"""
import logging
from typing import Dict, Any
from app.models.lead import Lead

logger = logging.getLogger(__name__)


def calculate_lead_score(lead_data: Dict[str, Any]) -> int:
    """
    Calculate a lead score (0-100) based on various factors.
    
    Scoring criteria:
    - Email present: +10
    - Phone present: +10
    - Company name present: +15
    - Source quality: Website (+10), Referral (+20), Ads (+5), Other (+0)
    - Status progression: Contacted (+5), Qualified (+15), Proposal (+25)
    
    Returns:
        int: Lead score between 0 and 100
    """
    score = 0
    
    # Contact information completeness
    if lead_data.get("email"):
        score += 10
    if lead_data.get("phone"):
        score += 10
    if lead_data.get("company_name"):
        score += 15
    
    # Source quality
    source = lead_data.get("source", "").lower()
    source_scores = {
        "website": 10,
        "referral": 20,
        "ads": 5,
        "social": 8,
        "email": 7,
        "event": 15,
    }
    score += source_scores.get(source, 0)
    
    # Status progression (higher status = higher score)
    status = lead_data.get("status", "New").lower()
    status_scores = {
        "new": 0,
        "contacted": 5,
        "qualified": 15,
        "proposal": 25,
    }
    score += status_scores.get(status, 0)
    
    # Cap score at 100
    return min(score, 100)


async def update_lead_score(lead: Lead, lead_data: Dict[str, Any] = None) -> int:
    """
    Update a lead's score based on current data.
    
    Args:
        lead: Lead model instance
        lead_data: Optional dict with updated data (uses lead attributes if None)
    
    Returns:
        int: New lead score
    """
    if lead_data is None:
        lead_data = {
            "email": lead.email,
            "phone": lead.phone,
            "company_name": lead.company_name,
            "source": lead.source,
            "status": lead.status,
        }
    
    new_score = calculate_lead_score(lead_data)
    lead.score = new_score
    
    logger.info(f"Updated lead {lead.id} score to {new_score}")
    return new_score
