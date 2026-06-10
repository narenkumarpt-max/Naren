#@title 🚀 AUTONOMOUS JOB SWEEP ENGINE (v7.0)
#@markdown v7.0 — 3-stage funnel: Prelims (weighted Python-side scoring, zero API calls)
#@markdown → Mains (Gemini snippet scoring) → Interview (deep full-JD scoring).
#@markdown Multi-source harvest (Serper + LinkedIn guest API + Naukri internal API),
#@markdown URL canonicalization + fuzzy cross-board dedup, score cap @100,
#@markdown agency/consultant detection, visa-aware ranking, full rejection audit trail.
#@markdown Prelims eliminates ~60-70% of noise before any LLM call.

EXECUTION_MODE = "1. Full Auto (Harvest -> Score)" #@param ["1. Full Auto (Harvest -> Score)", "2. Harvest Only (Save Data)", "3. Score Only (Load Data)"]
DEEP_SCORE_COUNT = 35 #@param {type:"slider", min:10, max:60, step:5}

# ═══ SECTION: IMPORTS ═══

import datetime as _dt
WEEK_NUMBER = f"Week {int(_dt.datetime.now().strftime('%W'))}"
CURRENT_DATE = _dt.datetime.now().strftime("%B %d, %Y")

import os
import re
import asyncio
import aiohttp
import json
import urllib.parse
import tempfile
from collections import Counter
from datetime import datetime
from pydantic import BaseModel, Field
from typing import List, Optional
import nest_asyncio
from google import genai
from google.genai import types

# ═══ SECTION: CREDENTIALS ═══

SERPER_API_KEY = "efcb31470a1e241ac8afa31011848643ba8ad366"

# ── Vertex AI auth — Colab-native ────────────────────
AUTH_OK = False
try:
    from google.colab import auth as colab_auth
    colab_auth.authenticate_user()
    import google.auth
    _creds, _adc_project = google.auth.default()
    AUTH_OK = True
    print(f"✅ Google credentials OK (ADC project: {_adc_project or 'n/a'})")
except Exception as _auth_e:
    print("❌ Google authentication FAILED:", str(_auth_e)[:200])
    print("   → Runtime menu → Restart session, re-run this cell,")
    print("     and APPROVE the Google sign-in popup when it appears.")

# ─── MOUNT GOOGLE DRIVE ───
from google.colab import drive
drive.mount('/content/drive', force_remount=True)
BASE_DIR = '/content/drive/My Drive/Job_Search_Automation'
os.makedirs(BASE_DIR, exist_ok=True)

CHECKPOINT_FILE = f"{BASE_DIR}/checkpoint_v5_latest.json"
HARVEST_DATA_FILE = f"{BASE_DIR}/harvested_jobs_v5.json"
DIAGNOSTICS_FILE = f"{BASE_DIR}/diagnostics_{WEEK_NUMBER.replace(' ','_')}.json"

nest_asyncio.apply()
PROJECT_ID = "project-82f80f57-a636-4c12-902"
LOCATION = "us-central1"
client = genai.Client(vertexai=True, project=PROJECT_ID, location=LOCATION)


# ═══ SECTION: CONSTANTS ═══

CANDIDATE_COMPACT = """
NAME: Narendhara Kumar V | Chennai, India | 14yr experience
CURRENT: Lead Process Engineer — CFRP Pultrusion BU | Gurit Wind Pvt Ltd | May2022–present
PREV_1: Asst Manager NPD | Indocool Composites | Aug2021–Apr2022 | Wind/Auto/Rail | Ranipet
PREV_2: Officer/Sr Officer R&D | Grasim Industries (Aditya Birla Group) | Oct2017–Oct2021 | Chemicals/Resin | Mumbai
PREV_3: Senior Research Fellow Advanced Composites | DRDO Pune | Oct2013–Oct2017 | Defence/Aerospace
EDU: B.Tech Polymer Technology 2012 (Kamaraj College) | M.E. Polymer Engineering in progress (MIT Pune)
PROCESSES: pultrusion(expert,105d_Fiberline_Denmark_intensive), VARTM, RFI, filament_winding, autoclave, hand_layup, electrospinning
MATERIALS: epoxy, cyanate_ester, phenolic, BMI, polyolefin(inc_polyethylene), acrylic, glass_fiber, carbon_fiber, kevlar, nanocomposites, ceramic_matrix
TESTING: UTM, DSC, DMA, TGA, FTIR, SEM, rheometer, viscometer, tensile, compression, ILSS, flexural, impact, fatigue, SN_curves
QUALITY: Six_Sigma(Gurit_certified), APQP, PPAP, 8D, 5S, RCA, DOE(Minitab), ISO/ASTM/DNV-GL(13_methods_accredited)
DIGITAL: Power_BI(live_mfg_dashboards), D365_ERP, Minitab_SPC — domain_expert NOT software/coding
PUBLICATIONS: 5 peer-reviewed (Journal_of_Composite_Materials_2016, J_Institution_Engineers_India_2019, ISSS_2015, MACRO_2017x2)
KEY_METRICS:
  pultrusion_yield: 72→96% via DOE → est ₹10Cr savings
  R&D_programme: Led ₹5Cr epoxy development | 25 members | 14 nationalities
  OEM_qualifications: ₹400Cr+ annual orders (Nordex, Vestas, Suzlon)
  commercialised: 3 resin systems (flame-retardant epoxy, high-Tg epoxy >200C adopted by LM/SGRE, CFRP pultrusion epoxy)
  tech_transfers: RFI→BEL(defence serial production), PPAP→Nordex(wind serial production)
  lab: DNV-GL accreditation 13 test methods
  team: CHAMPS Master Trainer | 110 staff trained | 7 direct reports | 150 indirect influence
  defence: DRDO 4yr — EMI shielding, stealth/RAM composites, nanocomposites, security clearance background
  award: Best Performer — Structural Profiles BU
  business_roadmap: CFRP structural profiles — market analysis, costing, manpower, tech strategy → influenced multi-million investment decisions
LANGUAGES: English(professional), Hindi(fluent), Tamil(native), Marathi(professional), Malayalam(conversational)
TARGET_ROLES: Senior/Lead/Principal/Manager/Director — R&D, process engineering, NPD, technical leadership, application development, technical business development
TARGET_LOCATIONS: pan-India | Europe(Denmark,Finland,UK,France,Germany,Netherlands,Austria,Belgium) | China | NOT_USA | NOT_Middle_East
OEM_KNOWN: Nordex, Vestas, Suzlon, SGRE(Siemens_Gamesa), LM_Wind_Power, Enercon, Daimler, Ashok_Leyland, ICF
CONTACTS: René_Andersen(Exel_Composites,former_Fiberline), Kari_Loukola(Exel_EVP_ISBU), Santhosh(Kineco)
"""

SCORING_RULES_COMPACT = """
MATCH_LEVELS:
  L1_EXACT=100%: resume states exactly what JD requires
  L2_SEMANTIC=90%: different terms, same competency (fiber-reinforced polymer=composites, polyolefin=polyethylene, etc.)
  L3_TRANSFERABLE=75%: adjacent skill demonstrating clear capability
  L4_GAP=0%: no evidence — flag explicitly in gaps_to_address

BONUS_MULTIPLIERS (add each applicable % to overall_match_score):
  +15% pultrusion_specific_role
  +10% known_OEM_relationship (Nordex/Vestas/Suzlon/LM_Wind/SGRE)
  +10% referral_available
  +5%  india_based_role
  +5%  defence_security_clearance_valued
  +5%  industry_4_domain_expert_role (NOT pure software/data_science)

REAL-WORLD VISA RULES:
  - If Location is India = ELIGIBLE
  - If Location is Europe/UK/Asia = LIKELY ELIGIBLE (Assume eligible unless they explicitly state 'Citizens only' or 'No Visa Sponsorship')
  - If Location is USA = INELIGIBLE (Unless they explicitly state 'Visa Sponsorship Available' or 'H1B transferred')
  - If Location is Not Specified = LIKELY ELIGIBLE

HARD_EXCLUDES (score=0, flag as excluded):
  GE_Aerospace(ITAR), Henkel, ExxonMobil, Momentive,
  NCC_UK_LSIC_Bristol, Airbus_Helicopters_Paris, Nordex_NPI_Chennai, 3M_India

FRAMING_RULES:
  - OEM qualification IS technical business development (not a gap for commercial roles)
  - Industry 4.0 = domain expert (provides formulas/parameters; IT/vendor executes code)
  - Polyolefin experience covers polyethylene/polypropylene by definition
  - DRDO background = legitimate security clearance history
  - Fiberline 105-day Denmark training = rare global-level pultrusion credential
  - Window: ≤3 days=OPTIMAL | 4–14 days=ACCEPTABLE | >14 days=LATE
"""

EMPLOYER_RULES = """EMPLOYER IDENTIFICATION (fill hiring_company / posting_source / employer_type):
- posting_source = the entity whose name appears on the listing (company itself OR a staffing/consulting agency).
- If posted by a staffing agency / consultancy / recruiter, find the REAL employer in the text:
  * Named client (e.g. "hiring for Vestas") → hiring_company = "Vestas", employer_type = "AGENCY_NAMED_CLIENT".
  * Hidden client (e.g. "a leading wind energy OEM, Chennai") → hiring_company = a descriptive label like
    "Confidential wind energy OEM (Chennai)", employer_type = "AGENCY_CONFIDENTIAL".
- If the company posts for itself: hiring_company = posting_source, employer_type = "DIRECT_EMPLOYER".
- Apply the known_OEM bonus based on hiring_company, NEVER on the agency name.
- NEVER leave hiring_company vague like "Client" or "MNC" alone — always attach sector + location if known."""

ANTI_HALLUCINATION_RULE = """STRICT RULE: Score ONLY from the TITLE and SNIPPET provided below.
DO NOT invent, assume, or infer any job requirement not explicitly stated in the snippet.
If the snippet is a job-count page (e.g. "30,809 jobs available"), category listing,
or news article without actual job requirements, return skip=true and overall_match_score=0.
The apply_url in your JSON MUST equal the SOURCE URL exactly as given — never change it."""


# ═══ SECTION: SCHEMAS ═══

class RequirementAnalysis(BaseModel):
    jd_requirement: str
    candidate_evidence: str
    match_level: str
    score: int

class JobAssessment(BaseModel):
    company_name: str
    hiring_company: str = Field(default="", description="The REAL employer. If an agency posts for a named client, the client. If hidden, a descriptive label like 'Confidential wind OEM (Chennai)'.")
    posting_source: str = Field(default="", description="Who posted the listing — company itself or the staffing agency name")
    employer_type: str = Field(default="DIRECT_EMPLOYER", description="DIRECT_EMPLOYER / AGENCY_NAMED_CLIENT / AGENCY_CONFIDENTIAL")
    job_title: str
    location: str
    work_mode: str
    posted_date: str
    closing_date: str
    overall_match_score: int
    analysis: List[RequirementAnalysis]
    gaps_to_address: str
    bonus_multipliers_applied: List[str]
    adjusted_score: int
    visa_sponsorship_status: str
    eligibility: str = Field(description="ELIGIBLE / LIKELY ELIGIBLE / INELIGIBLE")
    why_this_role: str
    career_level: str
    sector_alignment: str
    days_since_posting: int
    window_assessment: str = Field(description="OPTIMAL / ACCEPTABLE / LATE")
    skip: bool = Field(default=False, description="True if snippet has no real job requirements to score")

class SkillGap(BaseModel):
    skill: str
    frequency: str
    recommended_action: str

class WatchList(BaseModel):
    company: str
    signal_observed: str
    recommended_action: str

class PostSearchIntelligence(BaseModel):
    active_sectors: str
    active_geographies: str
    emerging_companies: str
    industry_40_surge: str
    hiring_freezes_detected: str
    skill_gap_alerts: List[SkillGap]
    next_week_watch_list: List[WatchList]

# ═══ SECTION: NEW_FILTERS ═══
# ═══════════════════════════════════════════════════════════════
# v6.0 — observability (every rejection counted + sampled),
# URL canonicalization, employer/agency classifier, fuzzy
# cross-board dedup, visa-aware ranking helpers.
# ═══════════════════════════════════════════════════════════════

REJECT_COUNTS = Counter()
REJECT_SAMPLES = []

def _reject(reason: str, result=None):
    """Record WHY something was rejected — makes filters auditable."""
    REJECT_COUNTS[reason] += 1
    if result is not None and len(REJECT_SAMPLES) < 40:
        REJECT_SAMPLES.append({
            "reason": reason,
            "title": (result.get('title') or '')[:90],
            "link": (result.get('link') or '')[:140],
            "snippet": (result.get('snippet') or '')[:140],
        })


_TRACKING_KEYS = {'ref', 'refid', 'src', 'trk', 'trkinfo', 'trackingid',
                  'gclid', 'fbclid', 'cmpid', 'source', 'si', 'mkt_tok',
                  'campaign', 'utm'}

def _is_tracking_param(k: str) -> bool:
    k = k.lower()
    return k.startswith('utm_') or k in _TRACKING_KEYS


def canonical_url(url: str) -> str:
    """Normalize URL so the same job posted with different tracking
    params / mobile subdomains deduplicates correctly."""
    if not url:
        return url
    try:
        from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
        parts = urlsplit(url.strip())
        host = parts.netloc.lower()
        host = host.replace('m.naukri.com', 'www.naukri.com')
        host = host.replace('in.linkedin.com', 'www.linkedin.com')
        q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not _is_tracking_param(k)]
        path = parts.path.rstrip('/') or '/'
        return urlunsplit((parts.scheme.lower() or 'https', host, path,
                           urlencode(q), ''))
    except Exception:
        return url


_SKIP_URL_SUBSTRINGS = [
    "/news/", "/blog/", "/about/our-", "/press/", "/partnerships/",
    "/about/partners", "/en/about", "stateofgreen", "sustainableenergy",
    "wikipedia", "youtube", "facebook", "twitter.com", "researchgate",
    "scholar.google", "coursera", "udemy", "amazon", "flipkart",
    "linkedin.com/in/",
]

_POSTABLE_URL_SUBSTRINGS = [
    "job-listings", "job-detail", "viewjob", "/rc/clk", "/job/",
    "workday", "greenhouse.io", "lever.co", "smartrecruiters", "taleo",
    "wd1.", "wd3.", "wd5.", "wd108.",
    "jobs.vestas", "careers.nordex", "careers.siemensgamesa",
    "compositesworld.com/jobs", "jeccomposites.com/jobs",
    "linkedin.com/jobs/view", "icims.com", "workable.com",
]

_JOB_PATH_TERMS = ["jobs", "careers", "positions", "vacancies", "opening"]


def classify_url(url: str, result=None) -> str:
    u = (url or "").lower().strip()
    if not u:
        _reject("url:empty", result)
        return "SKIP"
    if any(p in u for p in _SKIP_URL_SUBSTRINGS):
        _reject("url:known_non_job_site", result)
        return "SKIP"
    if re.match(r'https?://[^/]+/?$', u):
        _reject("url:bare_homepage", result)
        return "SKIP"
    if re.match(r'https?://[^/]+/en/?$', u):
        _reject("url:en_homepage", result)
        return "SKIP"
    if re.match(r'https?://[^/]+/en/[^/]+/?$', u):
        if not any(t in u for t in _JOB_PATH_TERMS):
            _reject("url:en_non_job_page", result)
            return "SKIP"
    if re.search(r'/q-[a-z0-9-]+-jobs', u):
        _reject("url:category_page", result)
        return "SKIP"
    if re.search(r'[a-z]-jobs\.html', u):
        _reject("url:category_page", result)
        return "SKIP"
    if u.endswith('-jobs') or u.endswith('-jobs/'):
        _reject("url:category_page", result)
        return "SKIP"
    if any(p in u for p in _POSTABLE_URL_SUBSTRINGS):
        return "POSTABLE"
    return "POSTABLE"


_THIN_SNIPPET_PATTERNS = [
    r"jobs available on", r"job openings on", r"explore similar work",
    r"find [\w\s,'-]{1,40} job", r"browse [\w\s,'-]{1,40} opening",
    r"vacancies available", r"view all jobs", r"search for jobs", r"apply for jobs",
]


def has_real_job_content(result: dict) -> bool:
    # Direct-source structured cards (LinkedIn / Naukri API) carry
    # company+location+title — the aggregator-phrase gate is for
    # Google snippets only.
    if result.get('_source') in ('linkedin', 'naukri_api'):
        return True
    snippet = (result.get('snippet') or '').lower()
    if len(snippet) < 80:
        _reject("quality:thin_snippet", result)
        return False
    for pat in _THIN_SNIPPET_PATTERNS:
        if re.search(pat, snippet):
            _reject("quality:aggregator_phrase", result)
            return False
    return True


_HALLUCINATED_NAME_WORDS = [
    "hypothetical", "unknown company", "inferred", "(hypothetical", "n/a",
]

_INVALID_APPLY_URL_SUBSTRINGS = [
    "/about/our-", "stateofgreen", "/news/", "/blog/", "/partnerships/",
    "q-composites-jobs", "q-level-6", "-jobs.html",
]


def is_valid_scored_result(job: dict) -> bool:
    if not job:
        return False
    if job.get("skip") is True:
        REJECT_COUNTS["score:skip_flag"] += 1
        return False
    if job.get("adjusted_score", 0) > 115:
        REJECT_COUNTS["score:impossible_score"] += 1
        return False
    name = (job.get("company_name") or "").lower() + " " + (job.get("hiring_company") or "").lower()
    if any(w in name for w in _HALLUCINATED_NAME_WORDS):
        REJECT_COUNTS["score:fabricated_company"] += 1
        return False
    url = (job.get("apply_url") or "").lower()
    if any(p in url for p in _INVALID_APPLY_URL_SUBSTRINGS):
        REJECT_COUNTS["score:non_posting_url"] += 1
        return False
    if re.match(r'https?://[^/]+/en/?$', url):
        REJECT_COUNTS["score:homepage_url"] += 1
        return False
    if re.match(r'https?://[^/]+/?$', url):
        REJECT_COUNTS["score:homepage_url"] += 1
        return False
    return True


# ── Employer / agency classification (Python-side backup) ───────
_AGENCY_HINTS = [
    "consultant", "consultancy", "consulting", "staffing", "manpower",
    "placement", "recruit", "talent", "hr services", "hr solutions",
    "outsourc", "teamlease", "quess", "randstad", "adecco",
    "kelly services", "michael page", "hays", "gi group",
    "abc consultants", "ciel hr", "mancer", "antal", "korn ferry",
    "spectrum talent", "careernet", "xpheno", "hiring for",
]

def classify_employer(name: str) -> str:
    n = (name or '').lower()
    return "AGENCY" if any(h in n for h in _AGENCY_HINTS) else "DIRECT"


def eligibility_rank(job: dict) -> int:
    """0=Eligible, 1=Likely, 2=Ineligible — for visa-aware ordering."""
    e = (job.get('eligibility') or '').upper()
    if 'INELIGIBLE' in e:
        return 2
    if 'LIKELY' in e:
        return 1
    return 0


# ── Fuzzy cross-board dedup (same job on Naukri + Indeed + ATS) ──
_STOP_TOKENS = {'jobs', 'job', 'ltd', 'pvt', 'private', 'limited', 'inc',
                'llc', 'gmbh', 'the', 'of', 'and', 'for', 'in', 'at', 'a'}

def _tokens(s):
    return set(re.findall(r'[a-z0-9]+', (s or '').lower())) - _STOP_TOKENS

def _sim(a, b):
    A, B = _tokens(a), _tokens(b)
    if not A or not B:
        return 0.0
    return len(A & B) / len(A | B)

# Prefer the most authoritative copy of a duplicated job
_SOURCE_PRIORITY = ['workday', 'greenhouse', 'lever.co', 'smartrecruiters',
                    'icims', 'careers.', 'jobs.', 'linkedin.com/jobs',
                    'naukri.com', 'indeed']

def _source_rank(url):
    u = (url or '').lower()
    for i, p in enumerate(_SOURCE_PRIORITY):
        if p in u:
            return i
    return len(_SOURCE_PRIORITY)


def fuzzy_dedup(jobs: list) -> list:
    """Collapse the same job posted across boards/agencies.
    Duplicate when titles strongly match AND (company or location agrees).
    Keeps the copy with the best source (ATS > LinkedIn > board)."""
    kept = []
    ordered = sorted(jobs, key=lambda j: (_source_rank(j.get('apply_url')),
                                          -j.get('adjusted_score', 0)))
    for job in ordered:
        dup = False
        for k in kept:
            t = _sim(job.get('job_title'), k.get('job_title'))
            c = _sim(job.get('hiring_company') or job.get('company_name'),
                     k.get('hiring_company') or k.get('company_name'))
            l = _sim(job.get('location'), k.get('location'))
            if t >= 0.85 and (c >= 0.5 or l >= 0.6):
                dup = True
                break
        if not dup:
            kept.append(job)
    return kept


# ═══ SECTION: PRELIMS ═══
# ═══════════════════════════════════════════════════════════════
# v7.0 — Zero-cost Python-side weighted scoring. Every signal is
# assigned a weight derived from the candidate's actual profile
# strength in that area. Title matches weighted 2.5× over snippet.
# Structured sources (LinkedIn/Naukri API) get a source bonus
# because their own search already filtered for relevance.
#
# Weight rationale (from candidate profile):
#   TIER A (10): Candidate's identity — pultrusion(expert+105d),
#     CFRP(current role), composites(14yr), wind blade(current sector),
#     core processes(VARTM/RFI/filament winding)
#   TIER B (6): Strong match — epoxy/thermoset(3 resin systems
#     commercialised), FRP/prepreg, R&D/NPD(led programmes),
#     process/mfg engineer(current title), Six Sigma/APQP/PPAP,
#     technical leadership titles(target roles)
#   TIER C (3): Supporting — polymer(broad, could be packaging),
#     quality(has it but not primary), aerospace/defence(DRDO 4yr
#     but not current), materials(too generic alone), formulation,
#     Industry 4.0(domain expert not coder)
#   TIER D (1): Weak — could match unrelated industries
# ═══════════════════════════════════════════════════════════════

PRELIMS_THRESHOLD = 12  # minimum weighted score to reach Gemini
PRELIMS_SOURCE_BONUS = {'linkedin': 5, 'naukri_api': 5}

_PRELIMS_SIGNALS = {
    # ── TIER A (10) — candidate's core identity ──────────────
    "pultrusion": 10, "pultruded": 10,
    "cfrp": 10, "carbon fiber": 10, "carbon fibre": 10,
    "composite": 10,
    "wind blade": 10, "spar cap": 10, "rotor blade": 10,
    "vartm": 10, "resin infusion": 10, "resin transfer": 10,
    "rfi": 8, "filament winding": 10,

    # ── TIER B (6) — strong profile match ────────────────────
    "epoxy": 6, "thermoset": 6, "resin": 6, "cyanate ester": 6,
    "frp": 6, "gfrp": 6, "fiber reinforced": 6, "fibre reinforced": 6,
    "prepreg": 6, "autoclave": 6, "layup": 6, "lay-up": 6,
    "process engineer": 6, "manufacturing engineer": 6,
    "process development": 6,
    "r&d manager": 6, "r&d director": 6, "r&d lead": 6,
    "r&d engineer": 6, "head of r&d": 6,
    "new product development": 6, "npd": 6,
    "six sigma": 6, "apqp": 6, "ppap": 6,
    "technical director": 6, "technical manager": 6,
    "technical leader": 6, "engineering manager": 6,
    "engineering director": 6, "head of engineering": 6,
    "head of technology": 6,
    "wind energy": 6, "wind turbine": 6,
    "blade engineer": 6, "blade testing": 6,

    # ── TIER C (3) — supporting signals ──────────────────────
    "polymer": 3, "materials": 3, "formulation": 3,
    "characteris": 3,
    "quality engineer": 3, "quality manager": 3,
    "laboratory manager": 3, "lab manager": 3, "testing engineer": 3,
    "aerospace": 3, "aerostructure": 3,
    "defence": 3, "defense": 3,
    "advanced materials": 3, "fiber reinforced polymer": 3,
    "industry 4.0": 3, "smart manufactur": 3, "digital manufactur": 3,
    "m&p engineer": 3, "materials and processes": 3,
    "npi engineer": 3, "composites technologist": 3,
    "industrialization": 3, "industrialisation": 3,
    "laminate": 3, "nanocomposite": 3,

    # ── TIER D (1) — weak / ambiguous ────────────────────────
    "production engineer": 1, "lightweight": 1,
    "technical sales": 1, "key account": 1,
    "stress engineer": 1, "manufacturing technology": 1,
    "r&d": 1, "research": 1,
}

# Signals that auto-pass when found in TITLE regardless of total score.
# These are so specific to the candidate that any title containing them
# is worth an LLM call no matter what.
_PRELIMS_AUTOPASS_TITLE = {
    "pultrusion", "pultruded", "cfrp", "spar cap",
    "wind blade", "rotor blade", "vartm",
    "composites technologist", "composites process",
}

# Negative signals — subtract weight for clearly off-domain roles
_PRELIMS_PENALTIES = {
    "software engineer": -8, "data scientist": -8, "data analyst": -8,
    "web developer": -8, "frontend": -8, "backend": -8, "full stack": -8,
    "machine learning engineer": -8, "devops": -8,
    "sales executive": -6, "marketing manager": -6,
    "accounts manager": -6, "finance manager": -6,
    "hr manager": -6, "human resources": -6,
    "civil engineer": -4, "electrical engineer": -4,
    "mechanical design": -3,
    "intern": -6, "trainee": -6, "fresher": -6,
    "junior": -4, "entry level": -4,
}

PRELIMS_AUDIT = []


def prelims_score(result: dict) -> dict:
    """Compute a weighted relevance score from title + snippet text.
    Returns {score, breakdown, autopass, source_bonus, pass}."""
    title = (result.get('title') or '').lower()
    snippet = (result.get('snippet') or '').lower()
    source = result.get('_source', 'serper')

    score = 0.0
    breakdown = []

    # Auto-pass check on title
    for term in _PRELIMS_AUTOPASS_TITLE:
        if term in title:
            return {"score": 999, "breakdown": [f"AUTOPASS:{term} in title"],
                    "autopass": True, "source_bonus": 0, "pass": True}

    # Weighted signal scoring
    matched_terms = set()
    for signal, weight in _PRELIMS_SIGNALS.items():
        # Avoid double-counting overlapping terms (e.g. "composite" and "composites technologist")
        in_title = signal in title
        in_snippet = signal in snippet

        if in_title:
            pts = weight * 2.5
            score += pts
            matched_terms.add(signal)
            breakdown.append(f"+{pts:.0f} {signal}(title)")
        elif in_snippet:
            pts = weight * 1.0
            score += pts
            matched_terms.add(signal)
            breakdown.append(f"+{pts:.0f} {signal}(snippet)")

    # Penalties for off-domain
    for signal, penalty in _PRELIMS_PENALTIES.items():
        if signal in title:
            score += penalty * 2.0
            breakdown.append(f"{penalty*2.0:+.0f} {signal}(title penalty)")
        elif signal in snippet:
            score += penalty * 0.5
            breakdown.append(f"{penalty*0.5:+.0f} {signal}(snippet penalty)")

    # Source bonus
    src_bonus = PRELIMS_SOURCE_BONUS.get(source, 0)
    if src_bonus:
        score += src_bonus
        breakdown.append(f"+{src_bonus} source:{source}")

    passed = score >= PRELIMS_THRESHOLD
    return {"score": round(score, 1), "breakdown": breakdown,
            "autopass": False, "source_bonus": src_bonus, "pass": passed}


def run_prelims(jobs: list) -> tuple:
    """Run prelims on a list of harvested jobs.
    Returns (passed, failed) — failed list kept for audit."""
    passed = []
    failed = []
    for r in jobs:
        result = prelims_score(r)
        r['_prelims_score'] = result['score']
        r['_prelims_pass'] = result['pass']
        if result['pass']:
            passed.append(r)
        else:
            _reject("prelims:below_threshold", r)
            failed.append(r)
            if len(PRELIMS_AUDIT) < 100:
                PRELIMS_AUDIT.append({
                    "title": (r.get('title') or '')[:100],
                    "link": (r.get('link') or '')[:140],
                    "score": result['score'],
                    "breakdown": result['breakdown'][:6],
                    "source": r.get('_source', 'serper'),
                })
    passed.sort(key=lambda x: -x.get('_prelims_score', 0))
    return passed, failed


# ═══ SECTION: FETCH ═══
# ═══════════════════════════════════════════════════════════════
# v6.0 — three harvest sources:
#  1. Serper organic   (qdr:m — 1 month; qdr:w silently dropped
#                       undated live postings)
#  2. LinkedIn guest jobs API (free, structured cards, no key)
#  3. Naukri internal search API (free, structured JSON)
# Sources 2 & 3 are best-effort: if rate-limited, the engine
# continues on Serper alone.
# ═══════════════════════════════════════════════════════════════

async def fetch_job_results(session, query: str) -> list:
    url = "https://google.serper.dev/search"
    payload = {"q": query, "num": 10, "tbs": "qdr:m"}
    headers = {'X-API-KEY': SERPER_API_KEY, 'Content-Type': 'application/json'}
    try:
        async with session.post(url, json=payload, headers=headers) as response:
            if response.status == 200:
                data = await response.json()
                results = data.get('organic', [])
                for r in results:
                    r['_query'] = query
                    r['_source'] = 'serper'
                return results
            else:
                text = await response.text()
                print(f"    ⚠️ HTTP {response.status}: {query[:45]} → {text[:50]}")
                return []
    except Exception as e:
        print(f"    ⚠️ Request failed: {query[:45]} → {e}")
        return []


# ── LinkedIn guest jobs API ──────────────────────────────────────
LINKEDIN_SEARCHES = [
    ("composites engineer", "India"),
    ("composites process engineer", "India"),
    ("pultrusion engineer", ""),
    ("pultrusion", "India"),
    ("polymer R&D manager", "India"),
    ("FRP engineer", "India"),
    ("epoxy resin engineer", "India"),
    ("wind blade engineer", ""),
    ("wind blade composites", "India"),
    ("composites engineer", "Denmark"),
    ("composites engineer", "Germany"),
    ("composites process engineer", "Netherlands"),
    ("CFRP engineer", "United Kingdom"),
    ("composites R&D manager", "Finland"),
    ("composites technologist", ""),
    ("materials and processes engineer composites", ""),
]

async def harvest_linkedin(session) -> list:
    """LinkedIn guest endpoint: returns job cards (title, company,
    location, posted date, direct /jobs/view/ URL) without login.
    f_TPR=r2592000 = posted within 30 days."""
    results = []
    base = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
    for kw, loc in LINKEDIN_SEARCHES:
        for start in (0, 25):
            params = {"keywords": kw, "start": start, "f_TPR": "r2592000"}
            if loc:
                params["location"] = loc
            try:
                async with session.get(base, params=params, headers=_BROWSER_HEADERS,
                                       timeout=aiohttp.ClientTimeout(total=20)) as resp:
                    if resp.status in (429, 999):
                        print(f"    ⚠️ LinkedIn rate-limited (HTTP {resp.status}) — "
                              f"keeping {len(results)} cards, stopping LinkedIn harvest.")
                        return results
                    if resp.status != 200:
                        break
                    html = await resp.text(errors='ignore')
            except Exception as e:
                print(f"    ⚠️ LinkedIn fetch failed ({kw}): {str(e)[:50]}")
                break
            cards = re.findall(r'<li>([\s\S]*?)</li>', html)
            added = 0
            for card in cards:
                m_url = re.search(r'href="(https://[^"]*linkedin\.com/jobs/view/[^"]+)"', card)
                m_title = re.search(r'base-search-card__title[^>]*>([\s\S]*?)<', card)
                m_co = re.search(r'base-search-card__subtitle[^>]*>\s*(?:<a[^>]*>)?([\s\S]*?)<', card)
                m_loc = re.search(r'job-search-card__location[^>]*>([\s\S]*?)<', card)
                m_time = re.search(r'datetime="([^"]+)"', card)
                if not (m_url and m_title):
                    continue
                title = re.sub(r'\s+', ' ', m_title.group(1)).strip()
                comp = re.sub(r'\s+', ' ', m_co.group(1)).strip() if m_co else ''
                locn = re.sub(r'\s+', ' ', m_loc.group(1)).strip() if m_loc else ''
                posted = m_time.group(1) if m_time else ''
                results.append({
                    'link': m_url.group(1).split('?')[0],
                    'title': f"{title} — {comp}",
                    'snippet': (f"LinkedIn job posting. Company: {comp}. "
                                f"Location: {locn}. Posted: {posted}. Role: {title}."),
                    'date': posted,
                    '_query': f"linkedin:{kw}|{loc or 'global'}",
                    '_source': 'linkedin',
                })
                added += 1
            if added == 0:
                break  # no more pages for this keyword
            await asyncio.sleep(2.5)
    return results


# ── Naukri internal search API ───────────────────────────────────
NAUKRI_SEARCHES = [
    "composites engineer", "pultrusion", "polymer r&d",
    "frp engineer", "wind blade composites", "epoxy resin",
    "npd manager polymer", "carbon fiber process",
]

async def harvest_naukri(session) -> list:
    """Naukri's own JSON search API — the same one its website uses.
    One query returns up to 40 structured postings with real company
    names, locations, experience bands and JD snippets."""
    results = []
    base = "https://www.naukri.com/jobapi/v3/search"
    headers = {**_BROWSER_HEADERS,
               'appid': '109', 'systemid': '109',
               'Accept': 'application/json',
               'Referer': 'https://www.naukri.com/'}
    for kw in NAUKRI_SEARCHES:
        params = {"noOfResults": 40, "urlType": "search_by_keyword",
                  "searchType": "adv", "keyword": kw, "pageNo": 1,
                  "seoKey": kw.replace(' ', '-') + "-jobs",
                  "src": "jobsearchDesk"}
        try:
            async with session.get(base, params=params, headers=headers,
                                   timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status != 200:
                    print(f"    ⚠️ Naukri API HTTP {resp.status} for '{kw}' — skipping.")
                    continue
                data = await resp.json(content_type=None)
        except Exception as e:
            print(f"    ⚠️ Naukri fetch failed ('{kw}'): {str(e)[:50]}")
            continue
        for jd in (data.get('jobDetails') or []):
            url = jd.get('jdURL') or ''
            if url.startswith('/'):
                url = 'https://www.naukri.com' + url
            desc = re.sub(r'<[^>]+>', ' ', jd.get('jobDescription') or '')
            desc = re.sub(r'\s+', ' ', desc).strip()
            ph = {p.get('type'): p.get('label')
                  for p in (jd.get('placeholders') or [])}
            results.append({
                'link': url,
                'title': f"{jd.get('title','')} — {jd.get('companyName','')}",
                'snippet': (f"Company: {jd.get('companyName','')}. "
                            f"Location: {ph.get('location','')}. "
                            f"Experience: {ph.get('experience','')}. "
                            f"Posted: {jd.get('footerPlaceholderLabel','')}. "
                            f"{desc}")[:450],
                'date': jd.get('footerPlaceholderLabel', ''),
                '_query': f"naukri:{kw}",
                '_source': 'naukri_api',
            })
        await asyncio.sleep(2)
    return results

# ═══ SECTION: TRIAGE ═══

def triage_result(result: dict, exclusion_text: str) -> bool:
    title   = (result.get('title') or '').lower()
    snippet = (result.get('snippet') or '').lower()
    link    = (result.get('link') or '').lower()
    combined = f"{title} {snippet}"

    non_job_urls = [
        'wikipedia', 'linkedin.com/in/', 'facebook.com', 'twitter.com',
        'youtube.com', 'amazon', 'flipkart', 'coursera', 'udemy',
        'researchgate', 'scholar.google', 'patents.google',
        '/composite-manufacturing-jobs', '/frp-resin-jobs',
        '/glass-hardware-jobs', '/polyethylene-jobs',
        '/polymer-jobs', '/plastics-jobs', '/engineering-jobs',
    ]
    if any(p in link for p in non_job_urls):
        _reject("triage:non_job_url", result)
        return False

    if 'naukri.com' in link and result.get('_source') != 'naukri_api':
        path = link.split('naukri.com')[-1]
        if re.match(r'^/[a-z0-9-]+-jobs(/|$|\?)', path):
            if 'job-listings' not in path and 'job-detail' not in path:
                _reject("triage:naukri_category_page", result)
                return False

    hard_exclusions = [
        "pharma", "biotech", "biologics", "dental",
        "printed circuit board", "pcb fabrication",
        "us citizen", "u.s. citizen", "lawful permanent resident",
        "itar", "must be a u.s. person",
    ]
    if any(excl in combined for excl in hard_exclusions):
        _reject("triage:hard_exclusion_term", result)
        return False

    for line in exclusion_text.lower().split('\n'):
        line = line.strip()
        if len(line) > 5 and line in combined:
            _reject("triage:user_exclusion_list", result)
            return False

    domain_signals = [
        "composite", "polymer", "resin", "epoxy", "thermoset",
        "pultrusion", "vartm", "infusion", "filament winding",
        "fibre reinforced", "fiber reinforced", "frp", "cfrp", "gfrp",
        "carbon fiber", "carbon fibre", "glass fiber", "glass fibre",
        "laminate", "prepreg", "autoclave", "layup",
        "process engineer", "manufacturing engineer", "production engineer",
        "process development", "six sigma", "apqp", "ppap",
        "quality engineer", "quality manager",
        "r&d", "research", "new product development", "npd",
        "materials", "formulation", "characteris",
        "laboratory manager", "lab manager", "testing engineer",
        "wind blade", "spar cap", "wind turbine", "wind energy",
        "aerostructure", "aerospace", "defence", "defense", "lightweight",
        "technical director", "technical manager", "technical leader",
        "engineering manager", "engineering director", "head of r&d",
        "head of engineering", "head of technology",
        "smart manufactur", "industry 4.0", "digital manufactur",
        "technical sales", "key account",
        "blade engineer", "blade testing",
        "advanced materials", "fiber reinforced polymer",
        "m&p engineer", "materials and processes", "npi engineer",
        "industrialization", "industrialisation", "composites technologist",
        "stress engineer", "manufacturing technology",
    ]
    if any(signal in combined for signal in domain_signals):
        return True
    _reject("triage:no_domain_signal", result)
    return False


# ═══ SECTION: SCORING ═══

def build_scoring_text(result: dict) -> str:
    return f"""
SOURCE: {result.get('link', 'N/A')}
TITLE: {result.get('title', 'N/A')}
DATE: {result.get('date', 'Not specified')}
SNIPPET: {result.get('snippet', 'No description available')}
SEARCH QUERY THAT FOUND THIS: {result.get('_query', '')}
""".strip()


def _normalize_employer_fields(scored: dict):
    """Backstop the LLM: guarantee employer fields are filled and
    agency posts are classified even if the model missed it."""
    if not scored.get('hiring_company'):
        scored['hiring_company'] = scored.get('company_name', '')
    if not scored.get('posting_source'):
        scored['posting_source'] = scored.get('company_name', '')
    etype = (scored.get('employer_type') or 'DIRECT_EMPLOYER').upper()
    if classify_employer(scored.get('posting_source', '')) == "AGENCY" and 'AGENCY' not in etype:
        same = (scored['hiring_company'].strip().lower()
                == scored['posting_source'].strip().lower())
        etype = 'AGENCY_CONFIDENTIAL' if same else 'AGENCY_NAMED_CLIENT'
    scored['employer_type'] = etype


async def assess_job_with_gemini(result: dict, master_profile: str,
                                 exclusion_list: str, master_rules: str,
                                 retries: int = 3):
    job_text = build_scoring_text(result)
    if not job_text or len(job_text) < 50:
        return None

    prompt = f"""{ANTI_HALLUCINATION_RULE}

You are a job match scorer for a senior composites engineering professional.

CANDIDATE PROFILE:
{CANDIDATE_COMPACT}

SCORING RULES:
{SCORING_RULES_COMPACT}

{EMPLOYER_RULES}

JOB TO SCORE:
{job_text}

Score each JD requirement against the candidate profile using match levels.
Calculate overall_match_score, apply relevant bonuses to get adjusted_score.
Assess visa eligibility. Return valid JSON matching the JobAssessment schema.
"""

    for attempt in range(retries):
        try:
            response = await asyncio.to_thread(
                client.models.generate_content,
                model='gemini-2.5-flash',
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=JobAssessment,
                    temperature=0.0
                )
            )
            scored = json.loads(response.text)
            if scored.get('skip') is True:
                REJECT_COUNTS["score:skip_flag"] += 1
                return None
            scored['apply_url'] = result.get('link', '')
            scored['raw_snippet'] = result.get('snippet', '')
            scored['_source'] = result.get('_source', 'serper')
            _normalize_employer_fields(scored)
            return scored
        except Exception as e:
            err_str = str(e)
            low = err_str.lower()
            if ('metadata.google.internal' in low or 'credential' in low
                    or 'reauthentication' in low or 'permission' in low
                    or '401' in err_str or '403' in err_str):
                return "AUTH_ERR"
            if ('503' in err_str or '429' in err_str) and attempt < retries - 1:
                wait = 60 * (attempt + 1)
                print(f"    ⚠️ Rate limit (attempt {attempt+1}/{retries}). Waiting {wait}s...")
                await asyncio.sleep(wait)
            else:
                if '503' not in err_str and '429' not in err_str:
                    print(f"    ⚠️ Gemini error: {err_str[:80]}")
                return "ERR"
    return "ERR"


# ═══ SECTION: INTELLIGENCE ═══

async def generate_intelligence_brief(all_job_data: str):
    prompt = f"""Analyse this set of job matches for a senior composites engineer
and output a market intelligence JSON matching the PostSearchIntelligence schema.
Focus on: which sectors and geographies are most active, emerging companies,
Industry 4.0 hiring trends, skill gaps observed across JDs, and companies to watch next week.
Dataset: {all_job_data}"""
    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model='gemini-2.5-flash',
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=PostSearchIntelligence,
                    temperature=0.2
                )
            )
            return response.text
        except Exception as e:
            if ('503' in str(e) or '429' in str(e)) and attempt < 2:
                await asyncio.sleep(30)
            else:
                return None
    return None


# ═══ SECTION: REPORT HELPERS ═══

def score_badge(score: int) -> str:
    if score >= 90: return "🟢"
    if score >= 80: return "🟡"
    if score >= 70: return "🟠"
    return "🔴"

def visa_badge(eligibility: str) -> str:
    e = eligibility.upper()
    if "INELIGIBLE" in e: return "❌ Ineligible"
    if "LIKELY" in e:     return "⚠️ Likely Eligible"
    return "✅ Eligible"

def window_badge(window: str) -> str:
    w = window.upper()
    if "OPTIMAL" in w:    return "🟢 Optimal"
    if "ACCEPTABLE" in w: return "🟡 Acceptable"
    return "🟠 Late"

def match_level_fmt(level: str) -> str:
    l = level.upper()
    if "L1" in l or "EXACT" in l:       return "L1 — Exact"
    if "L2" in l or "SEMANTIC" in l:     return "L2 — Semantic"
    if "L3" in l or "TRANSFER" in l:     return "L3 — Transferable"
    return "L4 — Gap"

def company_display(job: dict) -> str:
    """Honest company naming: real employer first, agency labelled."""
    name = job.get('hiring_company') or job.get('company_name') or '—'
    src = job.get('posting_source') or ''
    etype = (job.get('employer_type') or '').upper()
    if 'AGENCY_NAMED_CLIENT' in etype and src and src.lower() not in name.lower():
        return f"{name} *(via {src})*"
    if 'AGENCY_CONFIDENTIAL' in etype:
        tag = f" *(agency: {src})*" if src else " *(agency post)*"
        return f"{name}{tag}"
    return name

def score_display(job: dict) -> str:
    sc = job.get('adjusted_score', 0)
    raw = job.get('raw_adjusted', sc)
    return f"**{sc}%**" + (" ⬆*capped*" if raw > 100 else "")

def source_tag(job: dict) -> str:
    u = (job.get('apply_url') or '').lower()
    if 'linkedin.com/jobs' in u: return "LinkedIn"
    if 'naukri.com' in u:        return "Naukri"
    if 'indeed' in u:            return "Indeed"
    if any(p in u for p in ('workday', 'greenhouse', 'lever.co',
                            'smartrecruiters', 'icims', 'careers.', 'jobs.')):
        return "Company ATS"
    return "Web"


# ═══ SECTION: CHECKPOINT ═══

def save_checkpoint(to_score: list, scored_so_far: list, completed: bool = False):
    try:
        payload = {
            "ts": datetime.now().isoformat(),
            "to_score": to_score,
            "scored_so_far": scored_so_far,
            "completed": completed,
        }
        fd, tmp_path = tempfile.mkstemp(dir=BASE_DIR, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        os.replace(tmp_path, CHECKPOINT_FILE)
    except Exception as e:
        print(f"    ⚠️ Checkpoint save failed: {e}")


def check_checkpoint():
    if not os.path.exists(CHECKPOINT_FILE):
        return None
    try:
        with open(CHECKPOINT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"    ⚠️ Checkpoint unreadable ({e}) — ignoring.")
        return None
    if data.get("completed"):
        return None
    try:
        age_hours = (datetime.now() - datetime.fromisoformat(data["ts"])).total_seconds() / 3600
    except Exception:
        return None
    if age_hours >= 8:
        print(f"[CHECKPOINT] Found stale checkpoint ({age_hours:.1f}h old) — ignoring.")
        return None
    print(f"[CHECKPOINT] Found: {len(data.get('scored_so_far', []))} scored, "
          f"{len(data.get('to_score', []))} queued, {age_hours:.1f}h old.")
    ans = input("Resume from checkpoint? (y/n): ").strip().lower()
    if ans == "y":
        return data.get("to_score", []), data.get("scored_so_far", [])
    os.remove(CHECKPOINT_FILE)
    return None


# ═══ SECTION: PREFLIGHT ═══

def preflight_gemini() -> bool:
    print("[-] Gemini preflight test...")
    try:
        resp = client.models.generate_content(
            model='gemini-2.5-flash',
            contents='Reply with exactly one word: OK'
        )
        if resp and resp.text:
            print(f"    ✅ Vertex AI reachable — model responded: {resp.text.strip()[:20]}")
            return True
        print("    ❌ Empty response from Gemini.")
        return False
    except Exception as e:
        err = str(e)
        print(f"    ❌ Gemini preflight FAILED: {err[:160]}")
        if 'metadata.google.internal' in err.lower() or 'credential' in err.lower():
            print("    → Credentials missing. Restart the runtime, re-run this cell,")
            print("      and approve the Google sign-in popup.")
        elif '403' in err or 'permission' in err.lower():
            print("    → Permission denied. Check that the Vertex AI API is ENABLED")
            print(f"      for project '{PROJECT_ID}' and your account has access:")
            print(f"      https://console.cloud.google.com/apis/library/aiplatform.googleapis.com?project={PROJECT_ID}")
        return False


# ═══ SECTION: DEEP_SCORE ═══
# ═══════════════════════════════════════════════════════════════
# v6.0 — THE INVERSION: snippet scores are only a coarse pre-rank.
# The top DEEP_SCORE_COUNT candidates (visa-aware ordering) get
# their FULL posting page fetched and re-scored — tiers are then
# computed from these high-signal deep scores, so a great job with
# a weak snippet can no longer be silently lost.
# ═══════════════════════════════════════════════════════════════

_BROWSER_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
    'Sec-Ch-Ua': '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
    'Sec-Ch-Ua-Mobile': '?0',
    'Sec-Ch-Ua-Platform': '"Windows"',
    'Sec-Fetch-Dest': 'document',
    'Sec-Fetch-Mode': 'navigate',
    'Sec-Fetch-Site': 'none',
    'Sec-Fetch-User': '?1',
    'Upgrade-Insecure-Requests': '1'
}

async def fetch_page_text(session, url: str, max_chars: int = 40000):
    if not url:
        return None
    try:
        async with session.get(url, headers=_BROWSER_HEADERS, allow_redirects=True,
                               timeout=aiohttp.ClientTimeout(total=20)) as resp:
            if resp.status != 200:
                return None
            html = await resp.text(errors='ignore')

        body_match = re.search(r'<body[^>]*>(.*?)</body>', html, flags=re.I | re.S)
        if body_match:
            html = body_match.group(1)

        text = re.sub(r'<script[\s\S]*?</script>', ' ', html, flags=re.I)
        text = re.sub(r'<style[\s\S]*?</style>', ' ', text, flags=re.I)
        text = re.sub(r'<[^>]+>', ' ', text)
        text = re.sub(r'&[a-z#0-9]+;', ' ', text)
        text = re.sub(r'\s+', ' ', text).strip()
        return text[:max_chars] if len(text) >= 500 else None
    except Exception:
        return None


async def deep_score_jobs(jobs: list, profile: str, exclusions: str, master_rules: str):
    """Fetch full JD pages for the given jobs and re-score in place."""
    if not jobs:
        return
    print(f"[-] Deep scoring: full JD pages for top {len(jobs)} candidates...")
    sem = asyncio.Semaphore(2)
    stats = {"verified": 0, "blocked": 0, "not_posting": 0}

    async def one(job):
        async with sem:
            url = job.get('apply_url', '')
            job.setdefault('jd_source', 'Snippet only')
            async with aiohttp.ClientSession() as session:
                page_text = await fetch_page_text(session, url)
            if not page_text:
                stats["blocked"] += 1
                print(f"    ✗ {company_display(job)[:45]}: page blocked/JS — snippet score kept.")
                return

            prompt = f"""{ANTI_HALLUCINATION_RULE}

You are a job match scorer for a senior composites engineering professional.
The text below is the FULL job posting page (HTML stripped).

⚠️ CRITICAL WARNING: Job pages often contain sidebars with "Similar Jobs" or "People Also Viewed".
You MUST isolate and score ONLY the primary job description. Ignore requirements, locations, or
visa rules belonging to other jobs listed on the page.

Extract the actual job requirements from the primary posting and re-assess the candidate.
If the page does not contain a real, specific job posting, return skip=true.

CANDIDATE PROFILE:
{CANDIDATE_COMPACT}

SCORING RULES:
{SCORING_RULES_COMPACT}

{EMPLOYER_RULES}

SOURCE URL: {url}
FULL PAGE TEXT:
{page_text}
"""
            try:
                response = await asyncio.to_thread(
                    client.models.generate_content,
                    model='gemini-2.5-flash',
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=JobAssessment,
                        temperature=0.0
                    )
                )
                full = json.loads(response.text)
                if full.get('skip') is True:
                    job['jd_source'] = '⚠️ Page did not confirm a live posting — verify manually'
                    stats["not_posting"] += 1
                    print(f"    ⚠️ {company_display(job)[:45]}: page is not a specific posting — flagged.")
                    return
                for k in ('company_name', 'hiring_company', 'posting_source',
                          'employer_type', 'job_title', 'location', 'work_mode',
                          'posted_date', 'closing_date', 'overall_match_score',
                          'analysis', 'gaps_to_address', 'bonus_multipliers_applied',
                          'adjusted_score', 'visa_sponsorship_status', 'eligibility',
                          'why_this_role', 'career_level', 'sector_alignment',
                          'days_since_posting', 'window_assessment'):
                    if full.get(k) not in (None, '', []):
                        job[k] = full[k]
                _normalize_employer_fields(job)
                job['raw_adjusted'] = job.get('adjusted_score', 0)
                job['adjusted_score'] = min(job['raw_adjusted'], 100)
                job['jd_source'] = '✅ Full JD page (verified)'
                stats["verified"] += 1
                print(f"    ✅ {company_display(job)[:45]}: deep-scored {job['adjusted_score']}%.")
            except Exception as e:
                print(f"    ⚠️ Deep scoring failed for {company_display(job)[:45]}: {str(e)[:50]}")
            await asyncio.sleep(3)

    await asyncio.gather(*[one(j) for j in jobs])
    print(f"[-] Deep scoring done — {stats['verified']} verified from full JD, "
          f"{stats['blocked']} bot-walled (snippet kept), "
          f"{stats['not_posting']} flagged as non-postings.")

# ═══ SECTION: PIPELINE ═══

async def run_master_pipeline():
    print("=" * 62)
    print(f"🚀 JOB SWEEP ENGINE v7.0 — {WEEK_NUMBER} | {CURRENT_DATE}")
    print(f"   Mode: {EXECUTION_MODE} | Deep-score top: {DEEP_SCORE_COUNT}")
    print(f"   Prelims threshold: {PRELIMS_THRESHOLD} | 3-stage funnel active")
    print("=" * 62)

    try:
        with open(f"{BASE_DIR}/master_profile.txt", "r", encoding="utf-8") as f:
            profile = f.read()
        with open(f"{BASE_DIR}/exclusions.txt", "r", encoding="utf-8") as f:
            exclusions = f.read()
        with open(f"{BASE_DIR}/search_instructions.txt", "r", encoding="utf-8") as f:
            master_rules = f.read()
    except FileNotFoundError as e:
        print(f"❌ ERROR: Missing input file: {e}")
        return

    if not AUTH_OK:
        print("❌ ABORTING: Google authentication did not complete.")
        return
    if not preflight_gemini():
        print("❌ ABORTING: Gemini is unreachable.")
        return

    # THE FULL 177 SEARCH QUERIES + v6.0 SECTIONS 16–17
    search_queries = [
        # ── SECTION 1: PULTRUSION ───────────────────────────────
        "pultrusion engineer jobs site:naukri.com",
        "pultrusion engineer jobs site:indeed.com",
        "pultrusion engineer jobs site:indeed.co.uk",
        "pultrusion process engineer jobs",
        "CFRP pultrusion engineer jobs",
        "pultrusion R&D manager jobs",
        "pultrusion technical director jobs",
        "pultruded profiles engineer jobs",
        "pultrusion engineer Germany jobs site:de.indeed.com",
        "pultrusion engineer Finland Denmark jobs",
        "Exel Composites engineer director jobs",
        "Fiberline composites engineer jobs Denmark",
        "Kineco Exel composites pultrusion engineer jobs site:naukri.com",
        "Strongwell Creative Pultrusions engineer jobs",
        "carbon fibre pultrusion engineer jobs site:reed.co.uk",

        # ── SECTION 2: WIND ENERGY ──────────────────────────────
        "wind blade engineer composites jobs site:indeed.com",
        "spar cap process engineer CFRP jobs",
        "blade structures engineer composites jobs",
        "blade testing engineer wind energy jobs site:indeed.co.uk",
        "wind turbine composites engineer jobs site:naukri.com",
        "wind blade R&D engineer jobs",
        "rotor blade engineer fibre composite jobs",
        "wind energy composites engineer jobs India site:naukri.com",
        "Vestas composites blade engineer jobs",
        "Nordex blade structures engineer jobs Hamburg",
        "Siemens Gamesa composites engineer jobs",
        "LM Wind Power engineer jobs Denmark",
        "TPI Composites engineer jobs India site:naukri.com",
        "Suzlon Inox wind blade engineer jobs site:naukri.com",
        "wind energy materials engineer Chennai Pune jobs site:naukri.com",
        "Enercon GE Vernova composites engineer jobs",

        # ── SECTION 3: PROCESS ENGINEERING ─────────────────────
        "lead process engineer composites jobs site:naukri.com",
        "senior process engineer composites FRP jobs site:naukri.com",
        "principal process engineer polymer jobs site:naukri.com",
        "process engineer CFRP carbon fibre jobs site:indeed.com",
        "process engineer VARTM resin infusion jobs",
        "process engineer filament winding autoclave jobs",
        "manufacturing engineer composites FRP jobs site:naukri.com",
        "process development engineer thermoset composites jobs",
        "industrialisation engineer composites jobs site:indeed.co.uk",
        "ingénieur industrialisation composites emploi",
        "Fertigungsingenieur Verbundwerkstoffe Stellenangebote",
        "composites process engineer jobs Pune Bangalore site:naukri.com",
        "composites process engineer jobs site:reed.co.uk",
        "senior process engineer composites jobs site:cwjobs.co.uk",
        "composites manufacturing engineer jobs Chennai site:naukri.com",

        # ── SECTION 4: R&D, TECHNOLOGY & INNOVATION ────────────
        "R&D manager composites polymer jobs site:naukri.com",
        "R&D lead advanced materials composites jobs site:naukri.com",
        "R&D director composites jobs site:indeed.com",
        "R&D engineer thermoset resin composites jobs site:naukri.com",
        "research scientist composites senior jobs site:naukri.com",
        "technology development manager composites jobs site:indeed.com",
        "head of R&D composites polymer jobs site:reed.co.uk",
        "technology and innovation leader composites jobs",
        "innovation manager advanced composites jobs site:indeed.com",
        "materials development engineer polymer resin jobs site:naukri.com",
        "application development manager composites jobs site:indeed.com",
        "Leiter Forschung Entwicklung Verbundwerkstoffe Stellenangebote",
        "responsable R&D matériaux composites emploi",
        "head of technology engineering composites jobs site:reed.co.uk",
        "senior research fellow composites India jobs site:naukri.com",

        # ── SECTION 5: NPD ──────────────────────────────────────
        "new product development manager composites jobs site:naukri.com",
        "NPD manager polymer FRP jobs site:naukri.com",
        "product development manager resin composites jobs site:naukri.com",
        "NPD lead composites materials jobs site:indeed.co.uk",
        "product development director composites jobs site:indeed.com",
        "product commercialisation engineer composites jobs",

        # ── SECTION 6: QUALITY, TESTING & LABORATORY ───────────
        "quality manager composites FRP jobs site:naukri.com",
        "quality engineer composites senior jobs site:naukri.com",
        "laboratory manager composites materials jobs site:naukri.com",
        "materials testing engineer composites jobs site:indeed.com",
        "materials characterisation engineer composites jobs site:reed.co.uk",
        "quality assurance manager FRP wind energy jobs site:naukri.com",
        "DNV ISO laboratory manager composites jobs",
        "six sigma quality manager composites jobs site:naukri.com",

        # ── SECTION 7: TECHNICAL LEADERSHIP ────────────────────
        "technical director composites advanced materials jobs site:indeed.com",
        "technical manager composites FRP jobs site:naukri.com",
        "engineering manager composites jobs site:indeed.co.uk",
        "engineering director composites jobs site:indeed.com",
        "head of engineering composites FRP jobs site:reed.co.uk",
        "VP engineering composites jobs site:indeed.com",
        "plant manager composites manufacturing jobs site:naukri.com",
        "operations manager FRP composites jobs site:naukri.com",
        "manufacturing manager composites wind jobs site:naukri.com",
        "Technischer Leiter Verbundwerkstoffe Stellenangebote",
        "directeur technique composites emploi",
        "programme manager composites R&D jobs site:cwjobs.co.uk",
        "CFRP business unit technical leader jobs",
        "technical director advanced materials jobs site:reed.co.uk",
        "engineering manager composites jobs site:totaljobs.com",

        # ── SECTION 8: TECHNICAL BUSINESS DEVELOPMENT ──────────
        "technical sales manager composites jobs site:naukri.com",
        "business development manager composites jobs site:naukri.com",
        "business development manager advanced materials jobs site:indeed.com",
        "key account manager composites jobs site:naukri.com",
        "OEM account manager composites wind jobs site:indeed.com",
        "market development manager composites jobs site:indeed.com",
        "technical business development composites jobs site:reed.co.uk",

        # ── SECTION 9: POLYMER / CHEMICAL ──────────────────────
        "polymer engineer senior lead jobs site:naukri.com",
        "polymer technologist manager jobs site:naukri.com",
        "resin development engineer epoxy thermoset jobs site:naukri.com",
        "formulation engineer thermoset epoxy jobs site:naukri.com",
        "epoxy resin R&D engineer jobs site:naukri.com",
        "thermoset engineer composites jobs site:indeed.com",
        "adhesives engineer composites structural bonding jobs",
        "chemical engineer polymer resin jobs site:naukri.com",
        "resin formulation wind energy jobs site:naukri.com",
        "flame retardant polymer engineer jobs site:naukri.com",
        "polymer chemist senior composites jobs site:indeed.co.uk",
        "plastics engineer senior jobs site:naukri.com",
        "bismaleimide cyanate ester engineer jobs site:indeed.com",
        "high performance epoxy engineer jobs",
        "formulation chemist epoxy resin India jobs site:naukri.com",

        # ── SECTION 10: SECTOR-SPECIFIC ─────────────────────────
        "aerospace composites engineer jobs site:naukri.com",
        "aerostructures composites engineer jobs site:cwjobs.co.uk",
        "defence materials scientist composites jobs site:naukri.com",
        "EMI shielding composites engineer jobs India",
        "FRP structural engineer infrastructure jobs site:indeed.com",
        "pultruded profiles composite rebar engineer jobs",
        "GRP FRP engineer infrastructure jobs site:reed.co.uk",
        "lightweight materials automotive composites engineer jobs",
        "marine naval composites engineer jobs site:indeed.co.uk",

        # ── SECTION 11: INDUSTRY 4.0 ────────────────────────────
        "Industry 4.0 composites manufacturing engineer jobs site:naukri.com",
        "digital manufacturing engineer composites jobs site:naukri.com",
        "smart manufacturing process engineer composites jobs",
        "MES engineer composites manufacturing jobs site:naukri.com",
        "digital twin composites manufacturing engineer jobs",

        # ── SECTION 12: SPECIALIST BOARDS ───────────────────────
        "composites engineer manager jobs site:compositesworld.com",
        "composites engineer jobs site:jeccomposites.com",
        "composites engineer jobs site:totaljobs.com",
        "composites engineer jobs site:cwjobs.co.uk",
        "composites engineer jobs site:reed.co.uk",
        "polymer engineer jobs site:reed.co.uk",
        "composites engineer jobs site:timesjobs.com",
        "composites engineer jobs site:iimjobs.com",

        # ── SECTION 13: TARGET COMPANIES ────────────────────────
        "Vestas composites engineer R&D manager jobs",
        "Vestas technology innovation leader engineering jobs",
        "Nordex blade engineer composites R&D jobs Germany",
        "Siemens Gamesa composites process engineer jobs",
        "GE Vernova LM Wind Power composites engineer jobs",
        "Hexcel composites process R&D engineer jobs",
        "Solvay composites engineer manager jobs Europe",
        "SGL Carbon Toray composites engineer jobs",
        "Owens Corning Scott Bader composites engineer jobs",
        "Airbus Safran composites materials process engineer jobs",
        "GKN BAE Rolls-Royce composites engineer jobs UK",
        "Tata Advanced Materials HAL BEL composites engineer jobs India",
        "Godrej Bharat Forge composites engineer jobs India",
        "Huntsman BASF DuPont Dow polymer epoxy engineer jobs",
        "Henkel structural adhesives composites engineer jobs",
        "Aditya Birla Grasim polymer composites engineer India",
        "L&T Reliance composites advanced materials engineer jobs India",
        "DRDO CSIR ISRO composites materials scientist jobs India",
        "NCC UK composites technology engineer researcher jobs Bristol",
        "Fraunhofer VTT TNO composites researcher engineer jobs",
        "Gurit composites engineer process R&D jobs",

        # ── SECTION 14: SYNONYM UMBRELLA ────────────────────────
        "fiber reinforced polymer engineer manager jobs site:indeed.com",
        "fibre reinforced polymer engineer jobs site:reed.co.uk",
        "FRP engineer manager senior jobs site:naukri.com",
        "advanced materials engineer manager director jobs site:indeed.com",
        "lightweight materials engineer manager jobs site:indeed.co.uk",
        "carbon fibre engineer manager jobs site:reed.co.uk",
        "thermoset prepreg resin systems engineer manager jobs",
        "reinforced plastics process engineer jobs site:naukri.com",
        "high performance materials engineer manager jobs",

        # ── SECTION 15: GEOGRAPHY SWEEPS ────────────────────────
        "composites polymer engineer manager jobs Chennai site:naukri.com",
        "composites polymer engineer manager jobs Pune site:naukri.com",
        "composites engineer manager jobs Mumbai site:naukri.com",
        "composites engineer jobs Bangalore Hyderabad site:naukri.com",
        "FRP composites engineer jobs Vadodara Rajkot site:naukri.com",
        "engineering manager technical director composites jobs Copenhagen",
        "engineering manager composites jobs Hamburg site:de.indeed.com",
        "technical manager R&D composites jobs Finland",
        "technical director composites jobs Bristol Coventry site:reed.co.uk",
        "engineering manager composites jobs Netherlands Belgium",
        "Faserverbund Ingenieur Manager jobs Hamburg Munich",
        "ingénieur composites manager emploi France",
        "composites engineer manager jobs China Nanjing Shanghai",

        # ── SECTION 16: ATS DIRECT (v6.0 NEW) ───────────────────
        # Company ATS pages have FULL JDs and no bot walls —
        # deep scoring succeeds on nearly all of these.
        "site:myworkdayjobs.com composites engineer",
        "site:myworkdayjobs.com pultrusion",
        "site:myworkdayjobs.com wind blade composites",
        "site:myworkdayjobs.com polymer process engineer",
        "site:boards.greenhouse.io composites engineer",
        "site:boards.greenhouse.io polymer materials engineer",
        "site:jobs.lever.co composites",
        "site:jobs.lever.co materials engineer polymer",
        "site:jobs.smartrecruiters.com composites engineer",
        "site:jobs.smartrecruiters.com wind energy engineer",
        "site:careers.icims.com composites engineer",
        "site:apply.workable.com composites engineer",
        "site:linkedin.com/jobs/view composites engineer India",
        "site:linkedin.com/jobs/view pultrusion engineer",
        "site:linkedin.com/jobs/view wind blade composites engineer",

        # ── SECTION 17: TITLE SYNONYMS (v6.0 NEW) ───────────────
        # Aerospace & European employers use these titles for
        # exactly your role — previously invisible to the engine.
        "materials and processes engineer composites jobs",
        "M&P engineer composites jobs site:indeed.com",
        "composites technologist jobs",
        "NPI engineer composites jobs",
        "industrialization engineer composites jobs site:indeed.com",
        "manufacturing technology engineer composites jobs",
        "process owner composites manufacturing jobs",
        "stress engineer composites jobs site:indeed.co.uk",
        "composite materials specialist jobs",
        "composites application engineer jobs",
        "senior composites design engineer manufacturing jobs",
        "technology manager pultrusion profiles jobs",
    ]

    resumed = check_checkpoint()
    jobs_to_score = []
    pre_scored = []
    force_score_resume = False
    run_stats = {}

    if resumed:
        to_score, pre_scored = resumed
        scored_urls = {(j.get("apply_url") or "") for j in pre_scored}
        remaining = [r for r in to_score if (r.get("link") or "") not in scored_urls]
        jobs_to_score = to_score
        print(f"[CHECKPOINT] Resuming: {len(pre_scored)} already scored, "
              f"{len(remaining)} remaining → skipping Harvest phase.")
        force_score_resume = True

    # ═══════════════════════════════════════════════════════════
    # PHASE 1: HARVEST — Serper + LinkedIn + Naukri
    # ═══════════════════════════════════════════════════════════
    if not force_score_resume and ("Harvest" in EXECUTION_MODE or "Full Auto" in EXECUTION_MODE):
        print("[-] API diagnostic (1 query)...")
        async with aiohttp.ClientSession() as ts:
            test = await fetch_job_results(ts, "senior composites engineer jobs site:naukri.com")
        if test:
            print(f"    ✅ Serper OK — {len(test)} results.")
        else:
            print("    ❌ 0 results. Check API key. Continuing...")

        print(f"[-] Fetching Serper results ({len(search_queries)} queries, batched 5, qdr:m)...")
        all_raw = []
        async with aiohttp.ClientSession() as session:
            for i in range(0, len(search_queries), 5):
                batch = search_queries[i:i+5]
                tasks = [fetch_job_results(session, q) for q in batch]
                results = await asyncio.gather(*tasks)
                for rl in results:
                    all_raw.extend(rl or [])
                total = (len(search_queries) + 4) // 5
                print(f"    -> Batch {(i//5)+1}/{total} done ({len(all_raw)} results)...")
                await asyncio.sleep(1.5)
        serper_count = len(all_raw)
        print(f"[-] Serper: {serper_count} raw results.")

        # ── Source 2: LinkedIn guest jobs API ────────────────────
        print(f"[-] Harvesting LinkedIn guest jobs API ({len(LINKEDIN_SEARCHES)} searches)...")
        async with aiohttp.ClientSession() as ls:
            li_results = await harvest_linkedin(ls)
        print(f"    ✅ LinkedIn: {len(li_results)} job cards.")
        all_raw.extend(li_results)

        # ── Source 3: Naukri internal API ────────────────────────
        print(f"[-] Harvesting Naukri internal API ({len(NAUKRI_SEARCHES)} searches)...")
        async with aiohttp.ClientSession() as ns:
            nk_results = await harvest_naukri(ns)
        print(f"    ✅ Naukri API: {len(nk_results)} postings.")
        all_raw.extend(nk_results)

        print(f"[-] {len(all_raw)} raw results across all sources.")

        # ── Canonical dedup (tracking params / mobile hosts) ─────
        seen_urls = set()
        unique = []
        for r_ in all_raw:
            cu = canonical_url(r_.get('link', ''))
            if cu and cu not in seen_urls:
                seen_urls.add(cu)
                r_['link'] = cu
                unique.append(r_)
        print(f"[-] {len(unique)} unique results after canonical deduplication.")

        postable = [r_ for r_ in unique if classify_url(r_.get('link', ''), r_) == "POSTABLE"]
        print(f"[-] URL classify: {len(unique) - len(postable)} non-posting URLs rejected, {len(postable)} postable.")

        clean = [r_ for r_ in postable if triage_result(r_, exclusions)]
        print(f"[-] Triage: {len(postable) - len(clean)} dropped, {len(clean)} relevant.")

        quality = [r_ for r_ in clean if has_real_job_content(r_)]
        print(f"[-] Quality gate: {len(clean) - len(quality)} thin/job-count snippets rejected, {len(quality)} remain.")

        # ── PRELIMS: weighted Python-side scoring (v7.0) ─────────
        print(f"[-] PRELIMS: weighted scoring {len(quality)} jobs (zero API calls)...")
        prelims_passed, prelims_failed = run_prelims(quality)
        auto_count = sum(1 for r_ in prelims_passed if r_.get('_prelims_score', 0) >= 999)
        print(f"    ✅ {len(prelims_passed)} passed prelims "
              f"({auto_count} auto-pass, {len(prelims_passed) - auto_count} scored above threshold)")
        print(f"    ✗ {len(prelims_failed)} eliminated (below threshold {PRELIMS_THRESHOLD})")
        if prelims_passed:
            scores = [r_.get('_prelims_score', 0) for r_ in prelims_passed if r_.get('_prelims_score', 0) < 999]
            if scores:
                print(f"    📊 Passed score range: {min(scores):.0f} – {max(scores):.0f} "
                      f"(median: {sorted(scores)[len(scores)//2]:.0f})")
        if prelims_failed:
            fail_scores = [r_.get('_prelims_score', 0) for r_ in prelims_failed]
            print(f"    📊 Failed score range: {min(fail_scores):.0f} – {max(fail_scores):.0f}")
            borderline = [r_ for r_ in prelims_failed
                         if r_.get('_prelims_score', 0) >= PRELIMS_THRESHOLD * 0.7]
            if borderline:
                print(f"    ⚠️ {len(borderline)} borderline rejects (≥{PRELIMS_THRESHOLD * 0.7:.0f}) — "
                      "review in diagnostics if tuning needed")

        # ── Diagnostics: per-query yield + rejection audit ───────
        yield_counter = Counter(r_.get('_query', '?') for r_ in prelims_passed)
        all_query_tags = list(search_queries) \
            + [f"linkedin:{k}|{l or 'global'}" for k, l in LINKEDIN_SEARCHES] \
            + [f"naukri:{k}" for k in NAUKRI_SEARCHES]
        zero_yield = [q for q in all_query_tags if yield_counter.get(q, 0) == 0]
        src_counts = Counter(r_.get('_source', 'serper') for r_ in quality)
        run_stats = {
            "Raw results (all sources)": len(all_raw),
            "— from Serper organic": serper_count,
            "— from LinkedIn guest API": len(li_results),
            "— from Naukri API": len(nk_results),
            "Unique after canonical dedup": len(unique),
            "Postable URLs": len(postable),
            "Passed triage": len(clean),
            "Passed quality gate": len(quality),
            "🆕 Passed PRELIMS": len(prelims_passed),
            "🆕 Eliminated by PRELIMS": len(prelims_failed),
            "🆕 PRELIMS auto-pass": auto_count,
            "🆕 Gemini calls saved": len(prelims_failed),
            "Survivors from LinkedIn": src_counts.get('linkedin', 0),
            "Survivors from Naukri API": src_counts.get('naukri_api', 0),
            "Zero-yield queries (candidates to cull)": len(zero_yield),
        }
        try:
            with open(DIAGNOSTICS_FILE, "w", encoding="utf-8") as f:
                json.dump({"reject_counts": dict(REJECT_COUNTS),
                           "reject_samples": REJECT_SAMPLES,
                           "prelims_audit": PRELIMS_AUDIT,
                           "prelims_threshold": PRELIMS_THRESHOLD,
                           "query_yield": dict(yield_counter),
                           "zero_yield_queries": zero_yield,
                           "run_stats": run_stats}, f, indent=2)
            print(f"[-] Diagnostics saved: {DIAGNOSTICS_FILE}")
            top_rej = REJECT_COUNTS.most_common(6)
            print("    Top rejection reasons: " + ", ".join(f"{k}={v}" for k, v in top_rej))
            print(f"    Zero-yield queries: {len(zero_yield)} (full list in diagnostics file)")
        except Exception as e:
            print(f"    ⚠️ Diagnostics save failed: {e}")

        try:
            with open(HARVEST_DATA_FILE, "w", encoding="utf-8") as f:
                json.dump(prelims_passed, f)
            print(f"[-] Harvested data saved to: {HARVEST_DATA_FILE}")
        except Exception as e:
            print(f"    ⚠️ Warning: Failed to save harvest data: {e}")

        jobs_to_score = prelims_passed

        if "Harvest Only" in EXECUTION_MODE:
            print("\n" + "=" * 62)
            print("✅ HARVEST ONLY MODE COMPLETE. Data is ready for 'Score Only' mode later.")
            print("=" * 62)
            return

    # ═══════════════════════════════════════════════════════════
    # PHASE 2: SCORE (snippet pre-rank, NO CAP) → DEEP SCORE → TIERS
    # ═══════════════════════════════════════════════════════════
    if "Score" in EXECUTION_MODE or "Full Auto" in EXECUTION_MODE or force_score_resume:

        if not force_score_resume and "Score Only" in EXECUTION_MODE:
            try:
                with open(HARVEST_DATA_FILE, "r", encoding="utf-8") as f:
                    jobs_to_score = json.load(f)
                print(f"[-] Loaded {len(jobs_to_score)} jobs from {HARVEST_DATA_FILE}.")
            except FileNotFoundError:
                print(f"❌ ERROR: {HARVEST_DATA_FILE} not found. Run 'Harvest Only' or 'Full Auto' first.")
                return

        remaining = []
        if resumed:
            remaining = [r for r in jobs_to_score if (r.get("link") or "") not in scored_urls]
        else:
            remaining = jobs_to_score
            save_checkpoint(jobs_to_score, [], completed=False)

        print(f"[-] Snippet scoring {len(remaining)} jobs (concurrent ×3, 4s pacing)...")
        semaphore = asyncio.Semaphore(3)
        ckpt_lock = asyncio.Lock()
        scored_accum = list(pre_scored)
        progress = {"done": 0}
        breaker = {"consecutive_fail": 0, "tripped": False}

        async def score_one(result):
            if breaker["tripped"]:
                return None
            async with semaphore:
                if breaker["tripped"]:
                    return None
                res = await assess_job_with_gemini(result, profile, exclusions, master_rules)
                await asyncio.sleep(4)
            scored = res if isinstance(res, dict) else None
            is_error = res in ("ERR", "AUTH_ERR")
            async with ckpt_lock:
                progress["done"] += 1
                if scored:
                    scored_accum.append(scored)
                    breaker["consecutive_fail"] = 0
                elif is_error:
                    breaker["consecutive_fail"] += 1
                    if (res == "AUTH_ERR" or breaker["consecutive_fail"] >= 15) and not breaker["tripped"]:
                        breaker["tripped"] = True
                        save_checkpoint(jobs_to_score, scored_accum, completed=False)
                        print("    🛑 CIRCUIT BREAKER TRIPPED. Remaining jobs skipped.")
                if progress["done"] % 10 == 0 or progress["done"] == len(remaining):
                    save_checkpoint(jobs_to_score, scored_accum, completed=False)
                    print(f"    -> {progress['done']}/{len(remaining)} scored | "
                          f"{len(scored_accum)} kept | checkpoint updated")
            return scored

        if remaining:
            await asyncio.gather(*[score_one(r_) for r_ in remaining])

        scored_jobs = [j for j in scored_accum
                       if j and j.get("overall_match_score", 0) > 0
                       and is_valid_scored_result(j)]
        discarded = len(scored_accum) - len(scored_jobs)
        print(f"[-] Validation: {discarded} invalid/hallucinated results discarded, "
              f"{len(scored_jobs)} verified.")

        if not scored_jobs:
            print("\n" + "=" * 62)
            print("🛑 PIPELINE HALTED — 0 jobs were successfully scored.")
            print("=" * 62)
            return

        # ── Score cap @100 (raw kept for audit) ──────────────────
        for j in scored_jobs:
            j['raw_adjusted'] = j.get('adjusted_score', 0)
            j['adjusted_score'] = min(j['raw_adjusted'], 100)

        # ── Fuzzy cross-board dedup ──────────────────────────────
        before_dd = len(scored_jobs)
        scored_jobs = fuzzy_dedup(scored_jobs)
        print(f"[-] Fuzzy dedup: {before_dd - len(scored_jobs)} cross-board duplicates merged, "
              f"{len(scored_jobs)} distinct jobs.")
        run_stats["Cross-board duplicates merged"] = before_dd - len(scored_jobs)

        # ── THE INVERSION: deep-score top N before tiering ───────
        scored_jobs.sort(key=lambda j: (eligibility_rank(j), -j.get('adjusted_score', 0)))
        deep_targets = scored_jobs[:DEEP_SCORE_COUNT]
        await deep_score_jobs(deep_targets, profile, exclusions, master_rules)

        # ── Visa-aware final ranking + tiers ─────────────────────
        eligible_pool = [j for j in scored_jobs if eligibility_rank(j) <= 1]
        blocked_pool  = [j for j in scored_jobs if eligibility_rank(j) == 2]
        eligible_pool.sort(key=lambda x: -x.get('adjusted_score', 0))
        blocked_pool.sort(key=lambda x: -x.get('adjusted_score', 0))
        tier_1 = [j for j in eligible_pool if j.get('adjusted_score', 0) >= 80][:5]
        tier_2 = [j for j in eligible_pool if 70 <= j.get('adjusted_score', 0) < 80]
        blocked_high = [j for j in blocked_pool if j.get('adjusted_score', 0) >= 80]
        all_ranked = sorted(scored_jobs,
                            key=lambda j: (eligibility_rank(j), -j.get('adjusted_score', 0)))

        print(f"[-] Complete — Distinct jobs: {len(scored_jobs)} | "
              f"Tier 1: {len(tier_1)} | Tier 2: {len(tier_2)} | "
              f"Visa-blocked high matches: {len(blocked_high)}")

        print("[-] Generating intelligence brief...")
        intel_json = await generate_intelligence_brief(json.dumps(scored_jobs))
        intel = json.loads(intel_json) if intel_json else {}

        # ═══════════════════════════════════════════════════════
        # REPORT GENERATION
        # ═══════════════════════════════════════════════════════
        r = []

        r.append(f"# 🚀 WEEKLY CAREER SWEEP REPORT — {WEEK_NUMBER.upper()}")
        r.append(f"### {CURRENT_DATE} &nbsp;·&nbsp; Engine v7.0 (3-stage funnel)")
        r.append("")
        r.append("---")
        r.append("")

        # ── RUN STATISTICS ───────────────────────────────────────
        r.append("## 📊 Run Summary")
        r.append("")
        r.append("| Metric | Value |")
        r.append("|:--|--:|")
        for label, val in run_stats.items():
            r.append(f"| {label} | {val} |")
        r.append(f"| 🤖 Snippet-scored by Gemini | {len(scored_jobs)} |")
        r.append(f"| 🔬 Deep-scored from full JD | {sum(1 for j in scored_jobs if '✅' in (j.get('jd_source') or ''))} |")
        r.append(f"| 🎯 **Tier 1 (≥80%, visa-eligible)** | **{len(tier_1)}** |")
        r.append(f"| 🥈 **Tier 2 (70–79%, visa-eligible)** | **{len(tier_2)}** |")
        r.append(f"| 🚫 High match but visa-blocked | {len(blocked_high)} |")
        r.append("")
        r.append("---")
        r.append("")

        # ── EXECUTIVE SUMMARY MASTER TABLE (visa-eligible first) ─
        r.append("## 🏆 Executive Summary: Master Scored Jobs List")
        r.append("")
        r.append("> Ordered by **visa eligibility first, then score** — eligible jobs always on top.")
        r.append("> Visa-ineligible jobs remain listed below in full (scores intact) for market awareness.")
        r.append("")
        r.append("> **⚠️ Action required:** Verify every Apply link is still active before submitting.")
        r.append("")

        if all_ranked:
            r.append("| # | Company | Role | Score | Bonuses | Visa | Source | Apply |")
            r.append("|:--:|:--|:--|:--:|:--|:--:|:--:|:--|")
            for idx, job in enumerate(all_ranked, 1):
                sc = job.get('adjusted_score', 0)
                erank = eligibility_rank(job)
                tier_icon = ("🚫" if erank == 2 else
                             "🥇" if sc >= 80 else "🥈" if sc >= 70 else "⚪")
                mults = job.get('bonus_multipliers_applied', [])
                breakup = "<br>".join(f"+ {m.replace('_', ' ')}" for m in mults) if mults else "None"
                url = job.get('apply_url', '')
                r.append(
                    f"| {tier_icon} {idx} "
                    f"| **{company_display(job)}** "
                    f"| {job.get('job_title','—')}<br>*{job.get('location','—')}* "
                    f"| {score_badge(sc)} {score_display(job)} "
                    f"| {breakup} "
                    f"| {visa_badge(job.get('eligibility',''))} "
                    f"| {source_tag(job)} "
                    f"| [Apply Here]({url}) |"
                )
        else:
            r.append("> *No matches scored this week.*")

        r.append("")
        r.append("---")
        r.append("")

        # ── TIER 1 DEEP DIVES ────────────────────────────────────
        r.append("## 🎯 Tier 1 — Priority Applications (visa-eligible, ≥80%)")
        r.append("")

        if not tier_1:
            r.append("> *No Tier 1 matches this week (adjusted score ≥ 80%).*")
            r.append("")
        else:
            for idx, job in enumerate(tier_1, 1):
                url = job.get('apply_url', '')
                sc = job.get('adjusted_score', 0)
                overall = job.get('overall_match_score', 0)
                multipliers = job.get('bonus_multipliers_applied', [])
                mult_str = " · ".join(multipliers) if multipliers else "None"

                r.append(f"---")
                r.append("")
                r.append(f"### {score_badge(sc)} Opportunity {idx} of {len(tier_1)}")
                r.append("")
                r.append(f"## {job.get('job_title','—')}")
                r.append(f"### {company_display(job)}")
                r.append("")
                r.append("| Field | Detail |")
                r.append("|:--|:--|")
                r.append(f"| 🏢 Posting Source | {job.get('posting_source','—')} ({(job.get('employer_type') or 'DIRECT_EMPLOYER').replace('_',' ').title()}) |")
                r.append(f"| 📍 Location | {job.get('location','—')} |")
                r.append(f"| 🏭 Work Mode | {job.get('work_mode','—')} |")
                r.append(f"| 📅 Posted | {job.get('posted_date','—')} |")
                r.append(f"| ⏱️ Apply Window | {window_badge(job.get('window_assessment',''))} |")
                r.append(f"| 🛂 Visa | {visa_badge(job.get('eligibility',''))} — {job.get('visa_sponsorship_status','—')} |")
                r.append(f"| 📊 Score | {overall}% overall → {score_display(job)} adjusted |")
                r.append(f"| ⚡ Multipliers | {mult_str} |")
                r.append(f"| 📈 Career Level | {job.get('career_level','—')} |")
                r.append(f"| 🏗️ Sector Fit | {job.get('sector_alignment','—')} |")
                r.append(f"| 🔬 JD Source | {job.get('jd_source','Snippet only')} |")
                r.append("")

                r.append("#### 📋 Match Analysis")
                r.append("")
                r.append("| JD Requirement | Your Evidence | Match Level | Score |")
                r.append("|:--|:--|:--:|--:|")
                for req in job.get('analysis', []):
                    level = match_level_fmt(req.get('match_level', ''))
                    sc_req = req.get('score', 0)
                    sc_icon = "✅" if sc_req >= 75 else "⚠️" if sc_req > 0 else "❌"
                    r.append(
                        f"| {req.get('jd_requirement','—')} "
                        f"| {req.get('candidate_evidence','—')} "
                        f"| {level} "
                        f"| {sc_icon} {sc_req}% |"
                    )

                r.append("")
                r.append("#### 🧠 Why This Role Fits")
                r.append("")
                r.append(f"> {job.get('why_this_role','—')}")
                r.append("")
                r.append("#### 🚧 Gaps to Address")
                r.append("")
                r.append(f"> {job.get('gaps_to_address','None identified.')}")
                r.append("")

        # ── TIER 2 TABLE ─────────────────────────────────────────
        r.append("")
        r.append("---")
        r.append("")
        r.append("## 🥈 Tier 2 — Alternative Track (visa-eligible, 70–79%)")
        r.append("")

        if not tier_2:
            r.append("> *No Tier 2 matches this week.*")
        else:
            r.append("| # | Company | Role | Location | Score | Window | Visa | Apply |")
            r.append("|:--:|:--|:--|:--|:--:|:--:|:--:|:--|")
            for idx, job in enumerate(tier_2, len(tier_1)+1):
                sc = job.get('adjusted_score', 0)
                url = job.get('apply_url', '')
                r.append(
                    f"| {idx} "
                    f"| **{company_display(job)}** "
                    f"| {job.get('job_title','—')} "
                    f"| {job.get('location','—')} "
                    f"| {score_badge(sc)} {sc}% "
                    f"| {window_badge(job.get('window_assessment',''))} "
                    f"| {visa_badge(job.get('eligibility',''))} "
                    f"| [Apply]({url}) |"
                )
            r.append("")
            r.append("**Gaps summary:**")
            r.append("")
            for idx, job in enumerate(tier_2, len(tier_1)+1):
                r.append(f"- **#{idx} {company_display(job)}:** {job.get('gaps_to_address','—')}")

        r.append("")
        r.append("---")
        r.append("")

        # ── VISA-BLOCKED HIGH MATCHES (awareness only) ───────────
        r.append("## 🚫 High Match — Visa Blocked (awareness only)")
        r.append("")
        r.append("> Strong technical matches you currently cannot pursue — useful as market signal")
        r.append("> (which companies value your profile) and for future visa-route planning.")
        r.append("")
        if not blocked_high:
            r.append("> *None this week.*")
        else:
            r.append("| Company | Role | Location | Score | Why blocked |")
            r.append("|:--|:--|:--|:--:|:--|")
            for job in blocked_high:
                r.append(
                    f"| **{company_display(job)}** "
                    f"| {job.get('job_title','—')} "
                    f"| {job.get('location','—')} "
                    f"| {score_badge(job.get('adjusted_score',0))} {job.get('adjusted_score',0)}% "
                    f"| {job.get('visa_sponsorship_status','—')} |"
                )

        r.append("")
        r.append("---")
        r.append("")

        # ── INTELLIGENCE BRIEF ───────────────────────────────────
        if intel:
            r.append("## 🌐 Market Intelligence Brief")
            r.append("")
            r.append("### 9A — Market Pulse")
            r.append("")
            r.append(f"| | |")
            r.append(f"|:--|:--|")
            r.append(f"| 🏭 Active Sectors | {intel.get('active_sectors','—')} |")
            r.append(f"| 🌍 Active Geographies | {intel.get('active_geographies','—')} |")
            r.append(f"| 🚀 Emerging Companies | {intel.get('emerging_companies','—')} |")
            r.append(f"| 🤖 Industry 4.0 Surge | {intel.get('industry_40_surge','—')} |")
            r.append(f"| ⚠️ Freeze Signals | {intel.get('hiring_freezes_detected','—')} |")
            r.append("")
            r.append("### 9B — Skill Gap Alerts")
            r.append("")
            gaps = intel.get('skill_gap_alerts', [])
            if gaps:
                r.append("| Skill Gap | Observed Frequency | Recommended Action |")
                r.append("|:--|:--|:--|")
                for gap in gaps:
                    r.append(f"| **{gap.get('skill','—')}** | {gap.get('frequency','—')} | {gap.get('recommended_action','—')} |")
            else:
                r.append("> *No significant skill gaps detected this week.*")
            r.append("")
            r.append("### 9C — LinkedIn Network Routing")
            r.append("")
            for job in tier_1:
                comp_name = job.get('hiring_company') or job.get('company_name') or ''
                comp = urllib.parse.quote(f'"{comp_name}"')
                r.append(f"**{company_display(job)}**")
                r.append(
                    f"- [🔍 Find Hiring Manager](https://www.linkedin.com/search/results/people/"
                    f"?keywords={comp}%20%22engineering%20manager%22%20OR%20%22technical%20director%22)"
                )
                r.append(
                    f"- [🔍 Find Recruiter](https://www.linkedin.com/search/results/people/"
                    f"?keywords={comp}%20%22talent%20acquisition%22%20OR%20%22recruiter%22)"
                )
                r.append("")
            r.append("### 9D — Next Week Watch List")
            r.append("")
            watchlist = intel.get('next_week_watch_list', [])
            if watchlist:
                r.append("| Company | Signal | Recommended Action |")
                r.append("|:--|:--|:--|")
                for item in watchlist:
                    r.append(
                        f"| **{item.get('company','—')}** "
                        f"| {item.get('signal_observed','—')} "
                        f"| {item.get('recommended_action','—')} |"
                    )
            r.append("")

        # ── ENGINE DIAGNOSTICS (v7.0) ────────────────────────────
        r.append("---")
        r.append("")
        r.append("## 🔬 Engine Diagnostics")
        r.append("")
        r.append("> Audit trail — review monthly: are filters rejecting good jobs? Which queries earn their keep?")
        r.append("")

        r.append("### Prelims Funnel (v7.0)")
        r.append("")
        r.append(f"| Metric | Value |")
        r.append(f"|:--|--:|")
        r.append(f"| Input to prelims | {run_stats.get('Passed quality gate', '—')} |")
        r.append(f"| Passed prelims → Gemini | {run_stats.get('🆕 Passed PRELIMS', '—')} |")
        r.append(f"| Eliminated by prelims | {run_stats.get('🆕 Eliminated by PRELIMS', '—')} |")
        r.append(f"| Auto-pass (title match) | {run_stats.get('🆕 PRELIMS auto-pass', '—')} |")
        r.append(f"| **Gemini API calls saved** | **{run_stats.get('🆕 Gemini calls saved', '—')}** |")
        r.append(f"| Threshold used | {PRELIMS_THRESHOLD} |")
        r.append("")

        if PRELIMS_AUDIT:
            r.append("#### Borderline Prelims Rejects (top 10 by score)")
            r.append("")
            r.append("> Review these — if good jobs appear here, lower the threshold or add signals.")
            r.append("")
            r.append("| Score | Title | Top Signals |")
            r.append("|--:|:--|:--|")
            borderline_sorted = sorted(PRELIMS_AUDIT, key=lambda x: -x['score'])[:10]
            for item in borderline_sorted:
                signals = " · ".join(item.get('breakdown', [])[:3]) or "none"
                r.append(f"| {item['score']:.0f} | {item['title'][:70]} | {signals} |")
            r.append("")

        r.append("### Rejection Counts (all stages)")
        r.append("")
        top_rej = REJECT_COUNTS.most_common(10)
        if top_rej:
            r.append("| Rejection Reason | Count |")
            r.append("|:--|--:|")
            for reason, cnt in top_rej:
                r.append(f"| {reason} | {cnt} |")
        r.append("")
        r.append(f"*Full prelims audit + rejection samples + per-query yield saved to:* `{DIAGNOSTICS_FILE}`")
        r.append("")
        r.append("---")
        r.append("")
        r.append(f"*Generated by Job Sweep Engine v7.0 · {CURRENT_DATE}*")

        # ── SAVE ─────────────────────────────────────────────────
        timestamp = datetime.now().strftime("%Y_%m_%d_%H%M")
        out_path = f"{BASE_DIR}/Sweep_{WEEK_NUMBER.replace(' ','_')}_{timestamp}.md"
        with open(out_path, "w", encoding="utf-8") as f:
            f.write("\n".join(r))

        # ── CLEANUP ─────────────────────────────────────────────
        save_checkpoint(jobs_to_score, scored_accum, completed=True)

        print("\n" + "=" * 62)
        print("✅ PIPELINE COMPLETE")
        print("=" * 62)
        print(f"📂 Report      : {out_path}")
        print(f"📂 Diagnostics : {DIAGNOSTICS_FILE}")
        print(f"\n📊 Final Summary:")
        print(f"   Distinct jobs      : {len(scored_jobs)}")
        print(f"   Tier 1 (≥80%, OK)  : {len(tier_1)}")
        print(f"   Tier 2 (70-79%, OK): {len(tier_2)}")
        print(f"   Visa-blocked ≥80%  : {len(blocked_high)}")


# ═══ SECTION: RUN ═══

asyncio.run(run_master_pipeline())
