#!/usr/bin/env python3
# dfw_apartment_management.py
"""
DFW New Apartments + Management Companies (Open Data, no scraping)

- Finds each city's Building Permits, Certificates of Occupancy (CO),
  and Rental/Multi-tenant Registration datasets (when available).
- Filters STRICTLY to new apartment/multifamily projects.
- Pulls/infers Management Company, with confidence labels.
- Exports CSV + Excel.

Usage:
  python dfw_apartment_management.py --since 2023-01-01 --outfile dfw_new_apartments_mgmt
"""

import argparse
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import pandas as pd
import requests
from dateutil import parser as dparse
from rapidfuzz import process as rfprocess, fuzz
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

SOCRATA_DISCOVERY = "https://api.us.socrata.com/api/catalog/v1"

CITY_PORTALS = [
    ("www.dallasopendata.com", "Dallas"),
    ("data.fortworthtexas.gov", "Fort Worth"),
    ("data.arlingtontx.gov", "Arlington"),
    ("plano.data.socrata.com", "Plano"),
    ("data.irvingtexas.gov", "Irving"),
    ("data.garlandtx.gov", "Garland"),
    ("data.friscotexas.gov", "Frisco"),
    ("data.mckinneytexas.org", "McKinney"),
    ("data.cityofdenton.com", "Denton"),
    ("data.cor.gov", "Richardson"),
    ("data.addisontexas.net", "Addison"),
]

# strong "new MF" filters
APT_WORDS = ["APARTMENT", "APARTMENTS", "MULTI", "MULTI-FAMILY", "MULTIFAMILY", "MF", "R-2"]
NEW_WORDS = ["NEW", "NEW CONST", "NEW CONSTRUCTION", "GROUND UP", "CORE AND SHELL", "SHELL"]
ANTI_WORDS = [  # things to EXCLUDE
    "ALTERATION", "RENOVATION", "REMODEL", "INTERIOR FINISH", "TENANT FINISH",
    "ROOF", "REROOF", "REPAIR", "FIRE ALARM", "SPRINKLER", "ELECTRICAL", "PLUMBING",
    "POOL", "SIGN", "DEMO", "DEMOLITION", "FENCE", "GARAGE", "CARPORT"
]

# Known MF operators for inference (non-exhaustive; add as you learn)
MGMT_DICTIONARY = [
    "GREYSTAR", "LINCOLN PROPERTY", "LPC RESIDENTIAL", "RPM LIVING", "ZRS MANAGEMENT",
    "CORTLAND", "BELL PARTNERS", "CAMDEN", "GABLES RESIDENTIAL", "AMLI", "AVALONBAY",
    "CUSHMAN & WAKEFIELD", "MADERA RESIDENTIAL", "NORTHLAND", "BH MANAGEMENT",
    "S2 RESIDENTIAL", "RPM", "MAA", "WESTDALE", "TRAMMELL CROW RESIDENTIAL",
    "WOOD PARTNERS", "ALLIANCE RESIDENTIAL", "KETTLER", "WATERTON", "UDR",
    "ROSCOE PROPERTY MANAGEMENT", "CAF MANAGEMENT", "HIGHLAND PARKER", "PINNACLE",
    "HINES", "AVANTI", "RANGELAND", "HILLS PROPERTIES", "HARBOR GROUP", "KAIROS"
]

# Management company email mappings (company name -> email)
MGMT_EMAILS = {
    "GREYSTAR": "info@greystar.com",
    "LINCOLN PROPERTY": "info@lpc.com",
    "LPC RESIDENTIAL": "info@lpc.com", 
    "RPM LIVING": "info@rpmliving.com",
    "ZRS MANAGEMENT": "info@zrsmgmt.com",
    "CORTLAND": "info@cortland.com",
    "BELL PARTNERS": "info@bellpartnersinc.com",
    "CAMDEN": "info@camdenliving.com",
    "GABLES RESIDENTIAL": "info@gables.com",
    "AMLI": "info@amli.com",
    "AVALONBAY": "info@avalonbay.com",
    "CUSHMAN & WAKEFIELD": "info@cushmanwakefield.com",
    "MADERA RESIDENTIAL": "info@maderaresidential.com",
    "NORTHLAND": "info@northland.com",
    "BH MANAGEMENT": "info@bhmanagement.com",
    "S2 RESIDENTIAL": "info@s2residential.com",
    "RPM": "info@rpmliving.com",
    "MAA": "info@maac.com",
    "WESTDALE": "info@westdale.com",
    "TRAMMELL CROW RESIDENTIAL": "info@tcr.com",
    "WOOD PARTNERS": "info@woodpartners.com",
    "ALLIANCE RESIDENTIAL": "info@allresco.com",
    "KETTLER": "info@kettler.com",
    "WATERTON": "info@waterton.com",
    "UDR": "info@udr.com",
    "ROSCOE PROPERTY MANAGEMENT": "info@roscoepm.com",
    "CAF MANAGEMENT": "info@cafmanagement.com",
    "HIGHLAND PARKER": "info@highlandparker.com",
    "PINNACLE": "info@pinnacle.com",
    "HINES": "info@hines.com",
    "AVANTI": "info@avantiproperties.com",
    "RANGELAND": "info@rangeland.com",
    "HILLS PROPERTIES": "info@hillsproperties.com",
    "HARBOR GROUP": "info@harborgroup.com",
    "KAIROS": "info@kairos.com",
    "JPI CONSTRUCTION SERVICES": "info@jpi.com",
    "BILLINGSLEY CONSTRUCTION": "info@billingsley.com",
    "SUFFOLK CONSTRUCTION": "info@suffolk.com",
    "HUDSON STREET CONSTRUCTION": "info@hudsonstreet.com",
    "WEIS BUILDERS": "info@weisbuilders.com",
    "TRUMONT CONSTRUCTION": "info@trumont.com",
    "YNS SERVICES": "info@ynsservices.com",
    "KALTERRA CONSTRUCTION": "info@katerra.com",
    "OHT CONSTRUCTION": "info@ohtconstruction.com",
    "PLUMMER DEVELOPMENT": "info@plummerdev.com",
    "BARRIERE CONSTRUCTION": "info@barriere.com",
    "CITIBLOK": "info@citiblok.com",
    "BBA COMMERCIAL CONSTRUCTION": "info@bbaconstruction.com"
}

# Column targets we'll fuzzy-map to across datasets
PERMIT_TARGETS = dict(
    permit_no=["permit", "permit_number", "permit id", "application number", "record id"],
    issue_date=["issue date", "date issued", "issuedate", "issue_dt"],
    apply_date=["apply date", "application date", "filed", "submitted", "applied"],
    status=["status", "current status"],
    type=["permit type", "work type", "review type", "work class", "category", "project type"],
    desc=["description", "work description", "scope", "project description"],
    occupancy=["occupancy", "use group", "use", "land use"],
    units=["units", "dwelling units", "num units", "no of units", "number of units"],
    project_name=["project name", "name", "business name", "dba"],
    addr=["address", "site address", "project address", "street address", "location"],
    city=["city", "municipality"],
    state=["state"],
    zip=["zip", "zipcode", "postal"],
    applicant=["applicant", "applicant name", "contact name", "primary contact"],
    owner=["owner", "owner name"],
    contractor=["contractor", "general contractor", "builder", "company name", "licensee"],
    phone=["phone", "contact phone", "telephone"],
    email=["email", "e-mail"],
    valuation=["valuation", "job value", "estimated value", "construction cost"],
    is_new=["is_new_construction", "new construction", "new_const"],
)

CO_TARGETS = dict(
    co_no=["record id", "co number", "certificate number", "case number", "permit"],
    co_date=["issue date", "issued", "certificate date", "finaled", "co date"],
    name=["business name", "project name", "dba", "name"],
    occupancy=["occupancy", "use group", "use", "land use"],
    addr=["address", "site address", "location", "street address"],
    city=["city"],
    state=["state"],
    zip=["zip", "zipcode", "postal"],
    applicant=["applicant", "contact", "agent", "owner rep"],
    manager=["manager", "management company", "property manager", "mgmt company"],
    phone=["phone"],
    email=["email"],
    units=["units", "dwelling units", "num units"],
)

REG_TARGETS = dict(
    name=["property name", "complex name", "site name"],
    addr=["address", "location", "street address"],
    city=["city"],
    zip=["zip"],
    manager=["management company", "property manager", "manager name", "mgmt company", "company"],
    phone=["phone", "contact phone"],
    email=["email"],
)

class SocrataError(Exception): pass

@retry(reraise=True, stop=stop_after_attempt(4),
       wait=wait_exponential(multiplier=1, min=1, max=8),
       retry=retry_if_exception_type((requests.RequestException, SocrataError)))
def _get_json(url, params=None):
    r = requests.get(url, params=params or {}, timeout=30)
    if r.status_code != 200:
        raise SocrataError(f"{r.status_code}: {r.text[:300]}")
    try:
        return r.json()
    except Exception as e:
        raise SocrataError(f"Bad JSON: {e}")

@dataclass
class DatasetRef:
    domain: str
    id: str
    name: str
    city: str
    kind: str  # "permits" | "co" | "registry"

def discover_one(domain: str, city: str, q_terms: List[str]) -> Optional[DatasetRef]:
    params = {"domains": domain, "only": "datasets", "limit": 10, "q": " ".join(q_terms)}
    data = _get_json(SOCRATA_DISCOVERY, params=params)
    best = None
    score_best = -1
    for item in data.get("results", []):
        res = item.get("resource", {})
        cls = item.get("classification", {})
        title = (res.get("name") or "").lower()
        tags = " ".join((cls.get("tags") or []))
        rows = res.get("rows", 0) or 0
        score = 0
        for t in q_terms:
            if t.lower() in title: score += 30
        if "permit" in title: score += 10
        if "occupancy" in title or "certificate" in title: score += 20
        if "rental" in title or "multi-tenant" in title or "multitenant" in title: score += 25
        score += min(rows // 5000, 15)
        if score > score_best:
            best = DatasetRef(domain, res.get("id"), res.get("name"), city, kind="")
            score_best = score
    return best

def fuzzy_pick(cols: List[str], targets: List[str]) -> Optional[str]:
    if not cols: return None
    match = rfprocess.extractOne("|".join(targets), cols, scorer=fuzz.WRatio)
    if match and match[1] >= 70:
        return match[0]
    return None

def map_columns(cols: List[str], targets: Dict[str, List[str]]) -> Dict[str, Optional[str]]:
    return {k: fuzzy_pick(cols, v) for k, v in targets.items()}

def pull_rows(ref: DatasetRef, where: Optional[str], select: Optional[str], limit=50000) -> List[dict]:
    url = f"https://{ref.domain}/resource/{ref.id}.json"
    params = {"$limit": limit}
    if where: params["$where"] = where
    if select: params["$select"] = select
    return _get_json(url, params=params)

def clean_text(x: Optional[str]) -> str:
    if not x: return ""
    return re.sub(r"\s+", " ", str(x)).strip()

def is_new_mf(desc: str, typ: str, occ: str, is_new_flag: Optional[str]) -> bool:
    U = lambda s: s.upper() if s else ""
    
    # Check if it's multifamily first
    occ_txt = U(occ) + " " + U(typ) + " " + U(desc)
    is_multifamily = any(w in occ_txt for w in APT_WORDS)
    
    if not is_multifamily:
        return False
    
    # Check if it's new construction
    if is_new_flag and str(is_new_flag).lower() in ("true", "t", "1", "yes"):  # explicit flag
        return True
    
    txt = " ".join([U(desc), U(typ)])
    
    # Must have new construction keywords
    has_new = any(w in txt for w in NEW_WORDS)
    if not has_new:
        return False
    
    # Must NOT have anti-words (alterations, repairs, etc.)
    has_anti = any(w in txt for w in ANTI_WORDS)
    if has_anti:
        return False
    
    return True

def pick_property_name(name: str, desc: str) -> str:
    base = clean_text(name) or ""
    if base and len(base) > 2: return base
    # try to squeeze something like "... OF 430 UNIT APARTMENTS" -> "430 Unit Apartments"
    m = re.search(r"NEW CONSTRUCTION OF (.+?)(?:\(|$)", (desc or "").upper())
    if m:
        guess = m.group(1).title().strip()
        return guess[:140]
    return clean_text(desc)[:140]

def brand_infer(*fields: str) -> Optional[str]:
    blob = " ".join([clean_text(f).upper() for f in fields if f])
    best = None; best_len = 0
    for brand in MGMT_DICTIONARY:
        if brand in blob and len(brand) > best_len:
            best = brand; best_len = len(brand)
    return best

def find_company_email(company_name: str) -> str:
    """Find email for a management company"""
    if not company_name:
        return ""
    
    # Clean company name
    clean_name = clean_text(company_name).upper()
    
    # Check our email mapping first
    for mgmt_name, email in MGMT_EMAILS.items():
        if mgmt_name in clean_name:
            return email
    
    # Try to extract email from company name if it contains one
    email_match = re.search(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', company_name)
    if email_match:
        return email_match.group()
    
    # Try to generate a common email pattern
    if clean_name:
        # Remove common words and clean up
        name_parts = re.sub(r'\b(INC|LLC|LTD|CORP|CORPORATION|COMPANY|CO|LP|LLP|CONSTRUCTION|SERVICES|MANAGEMENT|PROPERTY|RESIDENTIAL|DEVELOPMENT|GROUP|LLC|LLP)\b', '', clean_name)
        name_parts = re.sub(r'\s+', '', name_parts).strip()
        
        # Remove phone numbers and addresses
        name_parts = re.sub(r'\([^)]*\)', '', name_parts)  # Remove phone numbers
        name_parts = re.sub(r'\d+', '', name_parts)  # Remove numbers
        name_parts = re.sub(r'[^\w]', '', name_parts)  # Keep only letters
        
        if len(name_parts) > 2:  # Only generate if we have a reasonable company name
            # Try common email patterns
            potential_email = f"info@{name_parts.lower()}.com"
            return potential_email
    
    return ""

def normalize_company_name(company_name: str) -> str:
    """Normalize company name to remove duplicates"""
    if not company_name:
        return ""
    
    # Clean and standardize
    name = clean_text(company_name).upper()
    
    # Remove common suffixes and prefixes
    name = re.sub(r'\b(INC|LLC|LTD|CORP|CORPORATION|COMPANY|CO|LP|LLP)\b', '', name)
    name = re.sub(r'\s+', ' ', name).strip()
    
    # Standardize common variations
    name_mappings = {
        "GREYSTAR DEVELOPMENT": "GREYSTAR",
        "GREYSTAR DEVELOPMENT & CONSTRUCTION": "GREYSTAR",
        "LPC RESIDENTIAL": "LINCOLN PROPERTY",
        "JPI CONSTRUCTION SERVICES": "JPI",
        "BILLINGSLEY CONSTRUCTION": "BILLINGSLEY",
        "SUFFOLK CONSTRUCTION COMPANY": "SUFFOLK CONSTRUCTION",
        "HUDSON STREET CONSTRUCTION": "HUDSON STREET",
        "WEIS BUILDERS": "WEIS BUILDERS",
        "TRUMONT CONSTRUCTION": "TRUMONT",
        "YNS SERVICES": "YNS SERVICES",
        "KALTERRA CONSTRUCTION": "KALTERRA",
        "OHT CONSTRUCTION": "OHT CONSTRUCTION",
        "PLUMMER DEVELOPMENT": "PLUMMER DEVELOPMENT",
        "BARRIERE CONSTRUCTION": "BARRIERE CONSTRUCTION",
        "CITIBLOK": "CITIBLOK",
        "BBA COMMERCIAL CONSTRUCTION": "BBA CONSTRUCTION"
    }
    
    for pattern, replacement in name_mappings.items():
        if pattern in name:
            return replacement
    
    return name

def deduplicate_management_companies(df: pd.DataFrame) -> pd.DataFrame:
    """Deduplicate management companies and consolidate their information"""
    if df.empty:
        return df
    
    # Normalize company names
    df = df.copy()
    df['Management_Company_Normalized'] = df['Management_Company'].apply(normalize_company_name)
    
    # Group by normalized company name and take the best record for each
    deduplicated = []
    
    for company_name, group in df.groupby('Management_Company_Normalized'):
        if not company_name:
            # Keep all records with no management company
            deduplicated.extend(group.to_dict('records'))
            continue
        
        # For each company, take the record with highest confidence
        best_record = None
        best_confidence_score = 0
        
        for _, record in group.iterrows():
            confidence = record.get('Confidence', 'low')
            confidence_score = {'high': 3, 'medium': 2, 'low': 1}.get(confidence, 0)
            
            if confidence_score > best_confidence_score:
                best_confidence_score = confidence_score
                best_record = record
        
        if best_record is not None:
            # Add email for the company
            best_record['Management_Email'] = find_company_email(best_record['Management_Company'])
            deduplicated.append(best_record)
    
    return pd.DataFrame(deduplicated)

def parse_date(x):
    if not x: return pd.NaT
    try: return pd.to_datetime(dparse.parse(str(x), fuzzy=True))
    except Exception: return pd.NaT

# ---------- Pull & normalize per portal ----------

def fetch_permits(ref: DatasetRef, since_iso: str) -> pd.DataFrame:
    meta = _get_json(f"https://{ref.domain}/api/views/{ref.id}.json")
    cols = [c.get("fieldName") for c in meta.get("columns", []) if c.get("fieldName")]
    cm = map_columns(cols, PERMIT_TARGETS)

    # Try SOQL first, fall back to Python filtering if it fails
    try:
        # Build a strict WHERE for new MF and date
        date_col = cm.get("issue_date") or cm.get("apply_date")
        if not date_col:
            date_col = cm.get("issue_date") or cm.get("apply_date") or cols[0]
        # exclude obvious non-new words
        anti_like = " AND ".join([f"upper({cm.get('desc') or cm.get('type')}) not like '%{w}%'" for w in ANTI_WORDS if (cm.get('desc') or cm.get('type'))])
        where = f"({date_col} >= '{since_iso}')"
        if anti_like: where += f" AND {anti_like}"
        # must mention apartments/multifamily somewhere
        key_col = cm.get("desc") or cm.get("type") or cm.get("occupancy") or cols[0]
        mf_like = " OR ".join([f"upper({key_col}) like '%{w}%'" for w in ["APART", "MULTI", "MF", "R-2"]])
        where += f" AND ({mf_like})"
        # strong 'new' signal
        new_col = cm.get("type") or cm.get("desc") or key_col
        new_like = " OR ".join([f"upper({new_col}) like '%{w}%'" for w in ["NEW", "GROUND UP", "SHELL"]])
        where += f" AND ({new_like})"

        select = ", ".join(sorted({v for v in cm.values() if v})) if any(cm.values()) else None
        rows = pull_rows(ref, where, select)
        if not rows: 
            # SOQL failed, try without WHERE
            rows = pull_rows(ref, None, select)
            if not rows: return pd.DataFrame()
    except Exception as e:
        print(f"[INFO] SOQL failed for {ref.city}, using Python filtering: {e}")
        # Fall back to getting all data and filtering in Python
        select = ", ".join(sorted({v for v in cm.values() if v})) if any(cm.values()) else None
        rows = pull_rows(ref, None, select)
        if not rows: return pd.DataFrame()

    df = pd.DataFrame(rows)
    for k, v in cm.items():
        if v and v not in df.columns: df[v] = None

    df_out = pd.DataFrame({
        "City": ref.city,
        "Source": "Permits",
        "Permit_Number": df.get(cm.get("permit_no")),
        "Apply_Date": df.get(cm.get("apply_date")),
        "Issue_Date": df.get(cm.get("issue_date")),
        "Status": df.get(cm.get("status")),
        "Type": df.get(cm.get("type")),
        "Description": df.get(cm.get("desc")),
        "Occupancy": df.get(cm.get("occupancy")),
        "Units": df.get(cm.get("units")),
        "Project_Name": df.get(cm.get("project_name")),
        "Address": df.get(cm.get("addr")),
        "Zip": df.get(cm.get("zip")),
        "Applicant": df.get(cm.get("applicant")),
        "Owner": df.get(cm.get("owner")),
        "Contractor": df.get(cm.get("contractor")),
        "Phone": df.get(cm.get("phone")),
        "Email": df.get(cm.get("email")),
        "Valuation": df.get(cm.get("valuation")),
        "Is_New_Flag": df.get(cm.get("is_new")),
    })

    # Filter by date in Python if SOQL didn't work
    if since_iso:
        df_out["Most_Recent_Date"] = pd.to_datetime(df_out["Issue_Date"].apply(parse_date)).fillna(pd.to_datetime(df_out["Apply_Date"].apply(parse_date)))
        df_out = df_out[df_out["Most_Recent_Date"] >= pd.to_datetime(since_iso)]

    # Hard new-MF test
    mask = df_out.apply(lambda r: is_new_mf(r["Description"], r["Type"], r["Occupancy"], r["Is_New_Flag"]), axis=1)
    df_out = df_out[mask].copy()
    
    if "Most_Recent_Date" not in df_out.columns:
        df_out["Most_Recent_Date"] = pd.to_datetime(df_out["Issue_Date"].apply(parse_date)).fillna(pd.to_datetime(df_out["Apply_Date"].apply(parse_date)))
    
    df_out["Property_Name"] = df_out.apply(lambda r: pick_property_name(r["Project_Name"], r["Description"]), axis=1)
    return df_out

def fetch_co(ref: DatasetRef, since_iso: str) -> pd.DataFrame:
    meta = _get_json(f"https://{ref.domain}/api/views/{ref.id}.json")
    cols = [c.get("fieldName") for c in meta.get("columns", []) if c.get("fieldName")]
    cm = map_columns(cols, CO_TARGETS)

    date_col = cm.get("co_date") or cols[0]
    where = f"({date_col} >= '{since_iso}')"
    key_col = cm.get("occupancy") or cm.get("name") or cm.get("addr") or cols[0]
    mf_like = " OR ".join([f"upper({key_col}) like '%{w}%'" for w in ["APART", "MULTI", "MF", "R-2"]])
    where += f" AND ({mf_like})"

    select = ", ".join(sorted({v for v in cm.values() if v})) if any(cm.values()) else None
    rows = pull_rows(ref, where, select)
    if not rows: return pd.DataFrame()
    df = pd.DataFrame(rows)
    for k, v in cm.items():
        if v and v not in df.columns: df[v] = None

    out = pd.DataFrame({
        "City": ref.city,
        "Source": "CO",
        "CO_Number": df.get(cm.get("co_no")),
        "CO_Date": df.get(cm.get("co_date")),
        "Property_Name": df.get(cm.get("name")),
        "Occupancy": df.get(cm.get("occupancy")),
        "Address": df.get(cm.get("addr")),
        "Zip": df.get(cm.get("zip")),
        "Manager_from_CO": df.get(cm.get("manager")),
        "Applicant": df.get(cm.get("applicant")),
        "Phone": df.get(cm.get("phone")),
        "Email": df.get(cm.get("email")),
        "Units": df.get(cm.get("units")),
    })
    out["Most_Recent_Date"] = pd.to_datetime(out["CO_Date"].apply(parse_date))
    return out

def fetch_registry(ref: DatasetRef) -> pd.DataFrame:
    meta = _get_json(f"https://{ref.domain}/api/views/{ref.id}.json")
    cols = [c.get("fieldName") for c in meta.get("columns", []) if c.get("fieldName")]
    cm = map_columns(cols, REG_TARGETS)
    select = ", ".join(sorted({v for v in cm.values() if v})) if any(cm.values()) else None
    rows = pull_rows(ref, where=None, select=select, limit=100000)
    if not rows: return pd.DataFrame()
    df = pd.DataFrame(rows)
    for k, v in cm.items():
        if v and v not in df.columns: df[v] = None
    out = pd.DataFrame({
        "City": ref.city,
        "Property_Name_reg": df.get(cm.get("name")),
        "Address_norm": df.get(cm.get("addr")),
        "Zip": df.get(cm.get("zip")),
        "Mgmt_Company_reg": df.get(cm.get("manager")),
        "Phone_reg": df.get(cm.get("phone")),
        "Email_reg": df.get(cm.get("email")),
    })
    return out

def normalize_address(s: str) -> str:
    s = clean_text(s).upper()
    s = re.sub(r"\b(ST|STREET)\b", "ST", s)
    s = re.sub(r"\b(AVE|AVENUE)\b", "AVE", s)
    s = re.sub(r"\b(BLVD|BOULEVARD)\b", "BLVD", s)
    s = re.sub(r"\b(DR|DRIVE)\b", "DR", s)
    s = re.sub(r"[^\w\s#]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def join_with_registry(df: pd.DataFrame, reg: pd.DataFrame) -> pd.DataFrame:
    if df.empty: 
        # If no registry data, still create management company from available data
        df = df.copy()
        mgmt, conf = [], []
        for _, r in df.iterrows():
            # dictionary inference
            guess = brand_infer(r.get("Applicant"), r.get("Owner"), r.get("Contractor"), r.get("Property_Name"))
            if guess: 
                mgmt.append(guess.title())
                conf.append("medium")
            else:
                # fallback: owner/applicant
                found = False
                for f in ["Applicant", "Owner", "Contractor"]:
                    val = clean_text(r.get(f))
                    if val: 
                        mgmt.append(val)
                        conf.append("low")
                        found = True
                        break
                if not found:
                    mgmt.append("")
                    conf.append("low")
        df["Management_Company"] = mgmt
        df["Confidence"] = conf
        return df
    
    if reg.empty: 
        # Same logic as above for when registry is empty
        df = df.copy()
        mgmt, conf = [], []
        for _, r in df.iterrows():
            guess = brand_infer(r.get("Applicant"), r.get("Owner"), r.get("Contractor"), r.get("Property_Name"))
            if guess: 
                mgmt.append(guess.title())
                conf.append("medium")
            else:
                found = False
                for f in ["Applicant", "Owner", "Contractor"]:
                    val = clean_text(r.get(f))
                    if val: 
                        mgmt.append(val)
                        conf.append("low")
                        found = True
                        break
                if not found:
                    mgmt.append("")
                    conf.append("low")
        df["Management_Company"] = mgmt
        df["Confidence"] = conf
        return df
    
    df = df.copy()
    reg = reg.copy()
    df["Address_norm"] = df["Address"].apply(normalize_address)
    reg["Address_norm"] = reg["Address_norm"].apply(normalize_address)
    merged = pd.merge(df, reg, on=["City","Address_norm"], how="left")
    # Management & confidence
    def choose_mgmt(row):
        if clean_text(row.get("Mgmt_Company_reg")):
            return clean_text(row.get("Mgmt_Company_reg")), "high"
        if clean_text(row.get("Manager_from_CO")):
            return clean_text(row.get("Manager_from_CO")), "high"
        # dictionary inference
        guess = brand_infer(row.get("Applicant"), row.get("Owner"), row.get("Contractor"), row.get("Property_Name"))
        if guess: return guess.title(), "medium"
        # fallback: owner/applicant
        for f in ["Applicant", "Owner", "Contractor"]:
            val = clean_text(row.get(f))
            if val: return val, "low"
        return "", "low"
    mgmt, conf = [], []
    for _, r in merged.iterrows():
        m, c = choose_mgmt(r)
        mgmt.append(m); conf.append(c)
    merged["Management_Company"] = mgmt
    merged["Confidence"] = conf
    return merged

def discover_all_for_city(domain: str, city: str):
    refs = {}
    p = discover_one(domain, city, ["building", "permit"])
    if p: p.kind = "permits"; refs["permits"] = p
    co = discover_one(domain, city, ["certificate", "occupancy"])
    if co: co.kind = "co"; refs["co"] = co
    reg = discover_one(domain, city, ["rental", "multi-tenant", "multitenant", "apartment", "registration"])
    if reg: reg.kind = "registry"; refs["registry"] = reg
    return refs

def build(since_iso: str, cities_limit: Optional[List[str]] = None) -> Tuple[pd.DataFrame, Dict[str, Dict[str, DatasetRef]]]:
    frames = []
    discovered: Dict[str, Dict[str, DatasetRef]] = {}

    for domain, city in CITY_PORTALS:
        if cities_limit and city not in cities_limit: continue
        
        try:
            refs = discover_all_for_city(domain, city)
            if not refs: 
                print(f"[INFO] No datasets found for {city}")
                continue
        except Exception as e:
            print(f"[WARN] {city} discovery failed: {e}")
            continue
            
        discovered[city] = refs
        permits = pd.DataFrame(); co = pd.DataFrame(); registry = pd.DataFrame()

        try:
            if "permits" in refs:
                permits = fetch_permits(refs["permits"], since_iso)
        except Exception as e:
            print(f"[WARN] {city} permits: {e}")

        try:
            if "co" in refs:
                co = fetch_co(refs["co"], since_iso)
        except Exception as e:
            print(f"[WARN] {city} CO: {e}")

        try:
            if "registry" in refs:
                registry = fetch_registry(refs["registry"])
        except Exception as e:
            print(f"[WARN] {city} registry: {e}")

        # unify rows
        base = pd.concat([permits, co], ignore_index=True) if not permits.empty or not co.empty else pd.DataFrame()
        if base.empty: 
            print(f"[INFO] No new apartment projects found for {city}")
            continue
        result = join_with_registry(base, registry)
        frames.append(result)

    if frames:
        all_df = pd.concat(frames, ignore_index=True)
    else:
        all_df = pd.DataFrame(columns=[
            "City","Property_Name","Address","Zip","Units","Permit_Number","CO_Number",
            "Most_Recent_Date","Management_Company","Confidence","Applicant","Owner","Contractor","Phone","Email","Source"
        ])

    # Final tidy
    all_df["Most_Recent_Date"] = pd.to_datetime(all_df["Most_Recent_Date"])
    
    # Deduplicate management companies and add emails
    all_df = deduplicate_management_companies(all_df)
    
    # primary, human-friendly columns
    cols = [
        "City","Property_Name","Address","Zip","Units","Most_Recent_Date",
        "Management_Company","Management_Email","Confidence","Phone","Email",
        "Permit_Number","CO_Number","Status","Type","Occupancy","Applicant","Owner","Contractor","Valuation","Source"
    ]
    for c in cols:
        if c not in all_df.columns: all_df[c] = None
    all_df = all_df[cols].sort_values(["Most_Recent_Date","City","Property_Name"], ascending=[False, True, True])
    return all_df, discovered

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", required=True, help="ISO date, e.g., 2023-01-01")
    ap.add_argument("--outfile", default="dfw_new_apartments_mgmt")
    ap.add_argument("--cities", nargs="*", help="Optional whitelist, e.g. Dallas 'Fort Worth'")
    args = ap.parse_args()

    since_iso = pd.to_datetime(args.since).date().isoformat()
    df, refs = build(since_iso, args.cities)

    # Export
    csv = f"{args.outfile}.csv"
    xlsx = f"{args.outfile}.xlsx"
    df.to_csv(csv, index=False)
    with pd.ExcelWriter(xlsx, engine="openpyxl") as xl:
        df.to_excel(xl, index=False, sheet_name="New Apts + Mgmt")
        summary = (
            df.assign(Year=df["Most_Recent_Date"].dt.year)
              .groupby(["City","Year","Confidence"], dropna=False).size()
              .reset_index(name="Count")
              .sort_values(["Year","City","Confidence"], ascending=[False, True, True])
        )
        summary.to_excel(xl, index=False, sheet_name="Summary")

    print(f"Rows: {len(df)}")
    print(f"Saved: {csv}, {xlsx}")
    
    # Show unique management companies found
    if not df.empty and 'Management_Company' in df.columns:
        unique_companies = df[df['Management_Company'].notna() & (df['Management_Company'] != '')]['Management_Company'].unique()
        print(f"\nUnique Management Companies Found ({len(unique_companies)}):")
        for company in sorted(unique_companies):
            email = df[df['Management_Company'] == company]['Management_Email'].iloc[0] if 'Management_Email' in df.columns else ""
            print(f"  - {company} ({email})")
    
    print("\nDatasets picked per city:")
    for city, d in refs.items():
        for k, v in d.items():
            print(f" - {city} [{k}]: https://{v.domain}/resource/{v.id}.json  ({v.name})")

if __name__ == "__main__":
    main() 