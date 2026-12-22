"""AI-style compatibility matching for VolunteerMatch AI.

Pure-Python matching engine (conditions, loops, collections, filtering and
sorting) as required by the college brief. It scores how well a volunteer
profile fits an opportunity and explains *why* in plain language.

Score breakdown (100 points):
  Skills overlap ............ 40
  Interest / category ....... 20
  Availability (day + time) . 20
  Experience ................ 10
  Location .................. 10
"""
from datetime import datetime

CATEGORY_INTERESTS = {
    "Education": ["teaching", "education", "mentoring", "tutoring", "children"],
    "Environment": ["environment", "tree plantation", "cleanliness", "nature", "recycling"],
    "Health": ["health", "medical", "blood donation", "fitness", "yoga"],
    "Food & Hunger": ["food", "hunger", "cooking", "food donation"],
    "Animal Welfare": ["animals", "animal welfare", "dogs", "pets"],
    "Community": ["community", "elderly care", "social work", "awareness"],
    "Technology": ["technology", "coding", "computer", "digital literacy"],
    "Disaster Relief": ["disaster relief", "rescue", "relief work"],
}


def _split(value):
    """'Teaching, Coding , Yoga' -> {'teaching', 'coding', 'yoga'}"""
    if not value:
        return set()
    return {part.strip().lower() for part in str(value).split(",") if part.strip()}


def _weekday(date_str):
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").strftime("%A")
    except (ValueError, TypeError):
        return None


def compatibility(volunteer, opportunity):
    """Return (score:int 0-100, reasons:list[str]) for one pair."""
    score = 0
    reasons = []

    # --- Skills (40) -------------------------------------------------------
    vol_skills = _split(volunteer.get("skills"))
    required = _split(opportunity.get("required_skills"))
    if required:
        matched = vol_skills & required
        skill_points = round(40 * len(matched) / len(required))
        score += skill_points
        if matched:
            reasons.append(
                "Skills match: " + ", ".join(sorted(s.title() for s in matched))
                + f" ({len(matched)}/{len(required)} required)"
            )
        else:
            reasons.append("No required skills matched yet — a chance to learn")
    else:
        score += 25
        reasons.append("Open to all skill levels")

    # --- Interest / category (20) ------------------------------------------
    interests = _split(volunteer.get("interests"))
    category = (opportunity.get("category") or "").strip()
    keywords = set(CATEGORY_INTERESTS.get(category, [category.lower()]))
    if interests & keywords or category.lower() in interests:
        score += 20
        reasons.append(f"Matches your interest in {category}")
    elif interests:
        score += 5
        reasons.append(f"New area for you: {category}")

    # --- Availability (20) --------------------------------------------------
    days = _split(volunteer.get("availability_days"))
    weekday = _weekday(opportunity.get("date"))
    if weekday and weekday.lower() in days:
        score += 14
        reasons.append(f"You are free on {weekday}s")
    elif days:
        reasons.append(f"Falls on a {weekday}, outside your usual free days")
    pref_time = (volunteer.get("availability_time") or "").strip().lower()
    opp_time = (opportunity.get("time") or "").strip().lower()
    if pref_time and pref_time != "any" and pref_time in opp_time:
        score += 6
        reasons.append(f"Timing suits your {pref_time} preference")
    elif pref_time == "any":
        score += 6

    # --- Experience (10) -----------------------------------------------------
    years = volunteer.get("experience_years") or 0
    try:
        years = int(years)
    except (TypeError, ValueError):
        years = 0
    if years >= 2:
        score += 10
        reasons.append(f"{years} years of volunteering experience")
    elif years == 1:
        score += 7
        reasons.append("1 year of volunteering experience")
    else:
        score += 4
        reasons.append("Beginner friendly")

    # --- Location (10) --------------------------------------------------------
    vol_loc = (volunteer.get("location") or "").strip().lower()
    opp_loc = (opportunity.get("location") or "").strip().lower()
    if vol_loc and vol_loc in opp_loc:
        score += 10
        reasons.append(f"In your city ({volunteer.get('location')})")
    elif "online" in opp_loc or "remote" in opp_loc:
        score += 8
        reasons.append("Can be done online / remotely")
    elif vol_loc:
        score += 2

    return max(0, min(100, score)), reasons


def rank_opportunities(volunteer, opportunities):
    """Attach score+reasons to each opportunity dict, sorted best first."""
    ranked = []
    for opp in opportunities:
        item = dict(opp)
        item["score"], item["reasons"] = compatibility(volunteer, item)
        ranked.append(item)
    ranked.sort(key=lambda o: o["score"], reverse=True)
    return ranked
