#!/usr/bin/env python3
# dfw_new_apartments.py
"""
DFW New Apartment Projects Report (Permits-based)

What this does
--------------
1) Searches official city open-data portals (Socrata) for "building permits" datasets.
2) Queries each dataset for NEW construction that looks like apartments / multifamily.
3) Normalizes columns, extracts probable management/developer contact names from owner/applicant/contractor fields.
4) Exports a deduped, clean list (CSV + Excel) you can use for outreach.

Why this is accurate/safe
-------------------------
- Uses official city permit data (no scraping of listing sites).
- Filters by 'new' permits and apt/multifamily keywords.
- Avoids TOS issues with consumer property portals.

Extendable
----------
- Add optional geocoding (Nominatim/Google) or company enrichment (Clearbit/Hunter/etc.) where marked.
- Add more cities by including their Socrata portal domain below.

Requirements
------------
pip install pandas requests tenacity rapidfuzz openpyxl python-dateutil

Usage
-----
python dfw_new_apartments.py --since 2023-01-01 --outfile dfw_new_apartments
"""

import argparse
import datetime as dt
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import pandas as pd
import requests
from dateutil import parser as dateparser
from rapidfuzz import fuzz, process as rfprocess
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

# -------- Configuration --------

# Socrata discovery API
SOCRATA_DISCOVERY = "https://api.us.socrata.com/api/catalog/v1"

# DFW city Socrata portals to search
CITY_PORTALS = [
    # domain, city label
    ("www.dallasopendata.com", "Dallas"),
    ("data.fortworthtexas.gov", "Fort Worth"),
    ("data.arlingtontx.gov", "Arlington"),
    ("data.plano.gov", "Plano"),
    ("data.irvingtx.gov", "Irving"),
    ("data.garlandtx.gov", "Garland"),
    ("data.friscotexas.gov", "Frisco"),
    ("data.mckinneytexas.org", "McKinney"),
    ("data.cityofdenton.com", "Denton"),
    ("data.richardson.com", "Richardson"),
    ("data.addisontexas.net", "Addison"),
]

# Permit filtering heuristics
NEW_WORK_KEYWORDS = [
    "NEW", "NEW CONST", "NEW CONSTRUCTION", "SHELL",
    "CORE AND SHELL", "GROUND UP", "BLDG NEW"
]
APT_KEYWORDS = [
    "APARTMENT", "APARTMENTS", "APT", "MULTI-FAMILY", "MULTIFAMILY",
    "MF", "MULTI FAMILY", "GARDEN STYLE", "MIDRISE", "HIGHRISE"
]

# Column name mapping preference (we'll fuzzy-match to these targets)
TARGET_COLS = {
    "permit_number": ["permit", "permit_no", "permitnumber", "permit id", "application number"],
    "issue_date": ["issue date", "issuedate", "date issued", "permit issued", "issued"],
    "apply_date": ["apply date", "application date", "filed", "submitted", "applied"],
    "status": ["status", "permit status", "current status"],
    "work_class": ["work class", "work type", "permit type", "project type", "review type"],
    "desc": ["description", "project description", "scope", "work description"],
    "category": ["category", "use", "occupancy", "permit class", "group"],
    "owner": ["owner", "owner name", "project owner"],
    "applicant": ["applicant", "applicant name", "contact name", "primary contact"],
    "contractor": ["contractor", "general contractor", "builder", "company name", "licensee"],
    "company": ["company", "business name", "organization"],
    "addr1": ["address", "project address", "site address", "location", "street address"],
    "city": ["city", "municipality"],
    "state": ["state"],
    "zip": ["zip", "zipcode", "postal"],
    "units": ["units", "dwelling units", "no of units", "num units", "number of units"],
    "valuation": ["job value", "valuation", "estimated value", "construction cost"],
}

# -------- HTTP helpers --------

class SocrataError(Exception):
    pass

@retry(
    reraise=True,
    stop=stop_after_attempt(4),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    retry=retry_if_exception_type((requests.RequestException, SocrataError)),
)
def http_get_json(url: str, params: Optional[Dict] = None, headers: Optional[Dict] = None) -> dict:
    resp = requests.get(url, params=params or {}, headers=headers or {}, timeout=30)
    if resp.status_code != 200:
        raise SocrataError(f"HTTP {resp.status_code}: {resp.text[:300]}")
    try:
        return resp.json()
    except ValueError as e:
        raise SocrataError(f"Invalid JSON from {url}: {e}")

# -------- Discovery + Query --------

@dataclass
class DatasetRef:
    domain: str
    id: str
    name: str
    city: str

def discover_building_permit_dataset(domain: str, city: str) -> Optional[DatasetRef]:
    """
    Use Socrata discovery API to find a likely Building Permits dataset on a portal.
    Preference order: title/tag relevance, recency, row count.
    """
    params = {
        "domains": domain,
        "q": "building permit",
        "only": "datasets",
        "limit": 10,
        "offset": 0,
    }
    data = http_get_json(SOCRATA_DISCOVERY, params=params)
    candidates = []
    for item in data.get("results", []):
        r = item.get("resource", {})
        classification = item.get("classification", {})
        title = r.get("name", "").lower()
        tags = [t.lower() for t in classification.get("tags", [])]
        rows = r.get("rows", 0)
        updated = r.get("updatedAt", "")
        score = 0
        if "building" in title and "permit" in title:
            score += 50
        if "permits" in tags or "building" in tags:
            score += 15
        score += min(rows // 5000, 20)
        # prefer updates in last ~3 years
        try:
            if updated:
                y = int(str(updated)[:4])
                score += max(0, (2027 - y))  # rough bias to recent updates
        except Exception:
            pass
        candidates.append((score, r.get("id"), r.get("name"), domain))
    if not candidates:
        return None
    candidates.sort(reverse=True, key=lambda x: x[0])
    top = candidates[0]
    return DatasetRef(domain=top[3], id=top[1], name=top[2], city=city)

def soql_where_since_and_apartments(since_iso: str) -> str:
    """
    Build a SOQL where clause that:
    - filters dates since 'since_iso' (matches typical date columns heuristically);
    - requires apartment/multifamily keywords;
    - prefers 'new' construction words when present.
    We'll OR across likely date columns inside the dataset query to maximize recall.
    """
    kw_apts = " OR ".join([f"upper({{desc_col}}) like '%{k}%'" for k in APT_KEYWORDS])
    kw_new = " OR ".join([f"upper({{work_col}}) like '%{k}%'" for k in NEW_WORK_KEYWORDS])

    # date col candidates to try in the query; we'll pass concrete names per dataset
    date_pred = "({date_col} >= '{since}')"

    # We will later replace placeholders based on what columns exist.
    where_template = f"""
    (
      ({kw_apts})
      OR (upper({{category_col}}) like '%APART%')
    )
    AND (
      ({kw_new})
      OR upper({{desc_col}}) like '%NEW%'
      OR upper({{category_col}}) like '%MULTI%'
    )
    AND (
      {date_pred}
      OR {date_pred.replace('{date_col}', '{apply_col}')}
      OR {date_pred.replace('{date_col}', '{issue_col}')}
    )
    """.replace("\n", " ").strip()

    return where_template.replace("{since}", since_iso)

@retry(
    reraise=True,
    stop=stop_after_attempt(4),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    retry=retry_if_exception_type((requests.RequestException, SocrataError)),
)
def query_dataset(ref: DatasetRef, where: str, select: Optional[str] = None, limit: int = 50000) -> List[dict]:
    url = f"https://{ref.domain}/resource/{ref.id}.json"
    params = {
        "$limit": limit,
        "$where": where,
    }
    if select:
        params["$select"] = select
    return http_get_json(url, params=params)

# -------- Normalization --------

def fuzzy_pick(colnames: List[str], targets: List[str]) -> Optional[str]:
    """
    Fuzzy-pick the best column name from colnames given target candidates.
    """
    if not colnames:
        return None
    choices = rfprocess.extractOne(
        query="|".join(targets),
        choices=colnames,
        scorer=fuzz.WRatio
    )
    if choices and choices[1] >= 70:
        return choices[0]
    return None

def pick_columns(cols: List[str]) -> Dict[str, Optional[str]]:
    """
    Given actual dataset columns, map to our normalized names using fuzzy matching.
    """
    mapping = {}
    lowercols = [c for c in cols]
    for k, targets in TARGET_COLS.items():
        pick = fuzzy_pick(lowercols, targets)
        mapping[k] = pick
    return mapping

def coalesce(row, keys: List[str]) -> Optional[str]:
    for k in keys:
        v = row.get(k)
        if v:
            return str(v)
    return None

def extract_best_contact(row: dict, mapping: Dict[str, str]) -> str:
    """
    Heuristic: prefer applicant -> owner -> contractor -> company
    """
    fields = [mapping.get("applicant"), mapping.get("owner"), mapping.get("contractor"), mapping.get("company")]
    vals = [row.get(f, "") for f in fields if f]
    # Clean and join unique
    cleaned = []
    for v in vals:
        if not v:
            continue
        s = str(v).strip()
        if s and s.upper() not in [c.upper() for c in cleaned]:
            cleaned.append(s)
    return "; ".join(cleaned)[:300]

def parse_date_safe(s: Optional[str]) -> Optional[pd.Timestamp]:
    if not s:
        return None
    try:
        return pd.to_datetime(dateparser.parse(s, fuzzy=True))
    except Exception:
        return None

# -------- Main ETL --------

def process_portal(ref: DatasetRef, since_iso: str) -> pd.DataFrame:
    """
    For a given dataset, figure out viable columns, build a SOQL query, fetch, normalize.
    """
    # Inspect dataset columns
    meta = http_get_json(f"https://{ref.domain}/api/views/{ref.id}.json")
    cols = [c.get("fieldName") for c in meta.get("columns", []) if c.get("fieldName")]
    colmap = pick_columns(cols)

    # Fill placeholders for desc/work/category/date columns (fallback to any)
    desc_col = colmap.get("desc") or colmap.get("category") or colmap.get("work_class") or cols[0]
    work_col = colmap.get("work_class") or colmap.get("category") or desc_col
    category_col = colmap.get("category") or work_col
    # date candidates
    date_col = colmap.get("apply_date") or colmap.get("issue_date")
    apply_col = colmap.get("apply_date") or date_col or cols[0]
    issue_col = colmap.get("issue_date") or apply_col

    where = soql_where_since_and_apartments(since_iso)
    where = (where
             .replace("{desc_col}", desc_col)
             .replace("{work_col}", work_col)
             .replace("{category_col}", category_col)
             .replace("{date_col}", date_col or apply_col)
             .replace("{apply_col}", apply_col)
             .replace("{issue_col}", issue_col))

    # Select only the needed fields if possible (keeps payload small)
    select_fields = list(set(filter(None, [
        colmap.get("permit_number"),
        colmap.get("issue_date"),
        colmap.get("apply_date"),
        colmap.get("status"),
        colmap.get("work_class"),
        colmap.get("desc"),
        colmap.get("category"),
        colmap.get("owner"),
        colmap.get("applicant"),
        colmap.get("contractor"),
        colmap.get("company"),
        colmap.get("addr1"),
        colmap.get("city"),
        colmap.get("state"),
        colmap.get("zip"),
        colmap.get("units"),
        colmap.get("valuation"),
    ])))
    # Some portals require at least one select; if empty, let it fetch all
    select = ", ".join(select_fields) if select_fields else None

    rows = query_dataset(ref, where=where, select=select, limit=50000)

    if not rows:
        return pd.DataFrame()

    # Normalize into a DataFrame
    df = pd.DataFrame(rows)

    # Ensure expected columns exist
    for k, v in colmap.items():
        if v and v not in df.columns:
            df[v] = None

    # Build normalized output
    out = pd.DataFrame({
        "City": ref.city,
        "Dataset": ref.name,
        "Permit_Number": df.get(colmap.get("permit_number")),
        "Apply_Date": df.get(colmap.get("apply_date")),
        "Issue_Date": df.get(colmap.get("issue_date")),
        "Status": df.get(colmap.get("status")),
        "Work_Class": df.get(colmap.get("work_class")),
        "Category": df.get(colmap.get("category")),
        "Description": df.get(colmap.get("desc")),
        "Owner_Name": df.get(colmap.get("owner")),
        "Applicant_Name": df.get(colmap.get("applicant")),
        "Contractor_Name": df.get(colmap.get("contractor")),
        "Company_Name": df.get(colmap.get("company")),
        "Address": df.get(colmap.get("addr1")),
        "Address_City": df.get(colmap.get("city")),
        "Address_State": df.get(colmap.get("state")),
        "Address_Zip": df.get(colmap.get("zip")),
        "Units": df.get(colmap.get("units")),
        "Valuation": df.get(colmap.get("valuation")),
    })

    # Best contact heuristic
    out["Best_Contact_Name"] = df.apply(lambda r: extract_best_contact(r, colmap), axis=1)

    # Parse dates for sorting
    out["Apply_Date_parsed"] = out["Apply_Date"].apply(parse_date_safe)
    out["Issue_Date_parsed"] = out["Issue_Date"].apply(parse_date_safe)

    # Clean address city/state if missing
    out["Address_City"] = out["Address_City"].fillna(ref.city)

    # Dedupe by (Address, City, Issue/Apply date, Description)
    out["__key"] = (
        out["Address"].fillna("").str.upper().str.strip()
        + "|"
        + out["Address_City"].fillna("").str.upper().str.strip()
        + "|"
        + out["Description"].fillna("").str.upper().str.slice(0, 80)
        + "|"
        + out["Issue_Date"].fillna(out["Apply_Date"]).fillna("")
    )
    out = out.drop_duplicates("__key").drop(columns="__key")

    return out

def build_report(since: str, outfile_base: str, limit_cities: Optional[List[str]] = None) -> Tuple[pd.DataFrame, Dict[str, DatasetRef]]:
    since_iso = pd.to_datetime(since).date().isoformat()

    discovered: Dict[str, DatasetRef] = {}
    frames: List[pd.DataFrame] = []

    for domain, city in CITY_PORTALS:
        if limit_cities and city not in limit_cities:
            continue
        try:
            ref = discover_building_permit_dataset(domain, city)
            if not ref:
                print(f"[WARN] No permits dataset found for {city} ({domain})")
                continue
            print(f"[OK] {city}: using dataset {ref.id} on {ref.domain} - {ref.name}")
            discovered[city] = ref
            df = process_portal(ref, since_iso=since_iso)
            if not df.empty:
                frames.append(df)
            else:
                print(f"[INFO] No rows after filtering for {city}.")
        except Exception as e:
            print(f"[ERROR] {city}: {e}")

    if frames:
        all_df = pd.concat(frames, ignore_index=True)
    else:
        all_df = pd.DataFrame(columns=[
            "City","Dataset","Permit_Number","Apply_Date","Issue_Date","Status",
            "Work_Class","Category","Description","Owner_Name","Applicant_Name",
            "Contractor_Name","Company_Name","Address","Address_City","Address_State",
            "Address_Zip","Units","Valuation","Best_Contact_Name","Apply_Date_parsed","Issue_Date_parsed"
        ])

    # Final clean + sort
    all_df["Most_Recent_Date"] = all_df["Issue_Date_parsed"].fillna(all_df["Apply_Date_parsed"])
    all_df = all_df.sort_values(["Most_Recent_Date", "City", "Address"], ascending=[False, True, True])

    # Output CSV
    csv_path = f"{outfile_base}.csv"
    all_df.drop(columns=["Apply_Date_parsed","Issue_Date_parsed"], errors="ignore").to_csv(csv_path, index=False)

    # Output Excel + Summary sheet
    xlsx_path = f"{outfile_base}.xlsx"
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as xlw:
        all_df.drop(columns=["Apply_Date_parsed","Issue_Date_parsed"], errors="ignore").to_excel(xlw, index=False, sheet_name="Projects")
        # summary - only if we have data
        if not all_df.empty and "Most_Recent_Date" in all_df.columns:
            try:
                summary = (
                    all_df
                    .assign(Year=lambda d: d["Most_Recent_Date"].dt.year)
                    .groupby(["City","Year"], dropna=False)
                    .size()
                    .reset_index(name="New_Apt_Permits")
                    .sort_values(["Year","City"], ascending=[False, True])
                )
                summary.to_excel(xlw, index=False, sheet_name="Summary")
            except Exception as e:
                print(f"[WARN] Could not create summary sheet: {e}")
        else:
            # Create empty summary if no data
            empty_summary = pd.DataFrame(columns=["City", "Year", "New_Apt_Permits"])
            empty_summary.to_excel(xlw, index=False, sheet_name="Summary")

    return all_df, discovered

# -------- Optional enrichment hooks (implement later if you want) --------
# def enrich_with_geocoding(df: pd.DataFrame) -> pd.DataFrame:
#     ...
# def enrich_with_company_emails(df: pd.DataFrame, api_key: str) -> pd.DataFrame:
#     ...

# -------- CLI --------

def main():
    ap = argparse.ArgumentParser(description="Build a DFW new apartments report from official permit data.")
    ap.add_argument("--since", type=str, required=True, help="ISO date to start from (e.g., 2023-01-01)")
    ap.add_argument("--outfile", type=str, default="dfw_new_apartments", help="Base path for CSV/XLSX outputs")
    ap.add_argument("--cities", type=str, nargs="*", help="Optional city list to include (e.g., Dallas 'Fort Worth' Plano)")
    args = ap.parse_args()

    # Validate date
    try:
        _ = pd.to_datetime(args.since)
    except Exception:
        print("ERROR: --since must be a valid date like 2023-01-01")
        sys.exit(1)

    df, discovered = build_report(since=args.since, outfile_base=args.outfile, limit_cities=args.cities)
    print(f"\nDone. Rows: {len(df)}")
    print(f"Saved: {args.outfile}.csv and {args.outfile}.xlsx")
    if discovered:
        print("\nDatasets selected per city:")
        for city, ref in discovered.items():
            print(f" - {city}: https://{ref.domain}/resource/{ref.id}.json   ({ref.name})")

if __name__ == "__main__":
    main() 