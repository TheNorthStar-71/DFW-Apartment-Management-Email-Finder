#!/usr/bin/env python3
"""
Dallas Apartment Construction Data Extractor

Focuses on the working Dallas building permits dataset to extract
new apartment/multifamily construction projects.
"""

import pandas as pd
import requests
import json
from datetime import datetime
from typing import List, Dict

# Dallas building permit datasets
DALLAS_DATASETS = [
    {
        "id": "e7gq-4sah",
        "name": "Building Permits",
        "url": "https://www.dallasopendata.com/resource/e7gq-4sah.json"
    },
    {
        "id": "w2uy-zn9f", 
        "name": "Building Permits FY 2017-2018",
        "url": "https://www.dallasopendata.com/resource/w2uy-zn9f.json"
    }
]

# Keywords to identify apartment/multifamily projects
MULTIFAMILY_KEYWORDS = [
    "MULTI-FAMILY", "MULTIFAMILY", "MULTI FAMILY", "APARTMENT", "APARTMENTS",
    "MF", "GARDEN STYLE", "MIDRISE", "HIGHRISE", "CONDO", "CONDOMINIUM"
]

# Keywords to identify new construction
NEW_CONSTRUCTION_KEYWORDS = [
    "NEW CONSTRUCTION", "NEW CONST", "GROUND UP", "SHELL", "CORE AND SHELL"
]

def fetch_dallas_data(dataset_url: str) -> List[Dict]:
    """Fetch data from Dallas open data API"""
    try:
        response = requests.get(dataset_url, timeout=30)
        response.raise_for_status()
        return response.json()
    except Exception as e:
        print(f"Error fetching data from {dataset_url}: {e}")
        return []

def is_multifamily_project(permit_type: str, land_use: str, work_description: str) -> bool:
    """Check if a permit is for multifamily/apartment construction"""
    if not permit_type and not land_use and not work_description:
        return False
    
    text_to_check = f"{permit_type or ''} {land_use or ''} {work_description or ''}".upper()
    
    # Check for multifamily keywords
    for keyword in MULTIFAMILY_KEYWORDS:
        if keyword in text_to_check:
            return True
    
    return False

def is_new_construction(permit_type: str, work_description: str) -> bool:
    """Check if a permit is for new construction"""
    if not permit_type and not work_description:
        return False
    
    text_to_check = f"{permit_type or ''} {work_description or ''}".upper()
    
    # Check for new construction keywords
    for keyword in NEW_CONSTRUCTION_KEYWORDS:
        if keyword in text_to_check:
            return True
    
    return False

def parse_date(date_str: str) -> datetime:
    """Parse date string from Dallas format (MM/DD/YY)"""
    if not date_str or date_str == "NULL":
        return None
    try:
        # Handle various date formats
        if len(date_str.split('/')[2]) == 2:  # YY format
            return datetime.strptime(date_str, "%m/%d/%y")
        else:  # YYYY format
            return datetime.strptime(date_str, "%m/%d/%Y")
    except:
        return None

def extract_contact_info(contractor: str) -> Dict:
    """Extract contact information from contractor field"""
    if not contractor or contractor == "NULL":
        return {"name": "", "phone": "", "address": ""}
    
    # Try to extract phone number (pattern: (XXX) XXX-XXXX or XXX-XXX-XXXX)
    import re
    phone_match = re.search(r'\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}', contractor)
    phone = phone_match.group() if phone_match else ""
    
    # Try to extract company name (before the phone number)
    if phone:
        name_part = contractor.split(phone)[0].strip()
    else:
        name_part = contractor
    
    # Clean up name
    name = name_part.replace("  ", " ").strip()
    
    return {
        "name": name,
        "phone": phone,
        "address": contractor
    }

def process_dallas_permits(since_date: str = "2020-01-01") -> pd.DataFrame:
    """Process Dallas permits and extract apartment/multifamily projects"""
    
    all_projects = []
    since_dt = datetime.strptime(since_date, "%Y-%m-%d")
    
    for dataset in DALLAS_DATASETS:
        print(f"Processing {dataset['name']}...")
        
        data = fetch_dallas_data(dataset['url'])
        if not data:
            continue
        
        print(f"Found {len(data)} total permits")
        
        for permit in data:
            # Parse date
            issued_date = parse_date(permit.get('issued_date', ''))
            if not issued_date or issued_date < since_dt:
                continue
            
            # Check if it's multifamily
            if not is_multifamily_project(
                permit.get('permit_type', ''),
                permit.get('land_use', ''),
                permit.get('work_description', '')
            ):
                continue
            
            # Check if it's new construction
            is_new = is_new_construction(
                permit.get('permit_type', ''),
                permit.get('work_description', '')
            )
            
            # Extract contact info
            contact = extract_contact_info(permit.get('contractor', ''))
            
            project = {
                'Dataset': dataset['name'],
                'Permit_Number': permit.get('permit_number', ''),
                'Issued_Date': issued_date.strftime('%Y-%m-%d') if issued_date else '',
                'Permit_Type': permit.get('permit_type', ''),
                'Land_Use': permit.get('land_use', ''),
                'Work_Description': permit.get('work_description', ''),
                'Value': permit.get('value', ''),
                'Area': permit.get('area', ''),
                'Street_Address': permit.get('street_address', ''),
                'Zip_Code': permit.get('zip_code', ''),
                'Contractor_Name': contact['name'],
                'Contractor_Phone': contact['phone'],
                'Contractor_Address': contact['address'],
                'Is_New_Construction': is_new,
                'City': 'Dallas'
            }
            
            all_projects.append(project)
    
    return pd.DataFrame(all_projects)

def main():
    print("Dallas Apartment Construction Data Extractor")
    print("=" * 50)
    
    # Process permits since 2020
    df = process_dallas_permits("2020-01-01")
    
    if df.empty:
        print("No apartment/multifamily projects found in the specified date range.")
        return
    
    # Sort by date
    df = df.sort_values('Issued_Date', ascending=False)
    
    # Save to files
    csv_file = "dallas_apartments.csv"
    excel_file = "dallas_apartments.xlsx"
    
    df.to_csv(csv_file, index=False)
    
    with pd.ExcelWriter(excel_file, engine='openpyxl') as writer:
        df.to_excel(writer, sheet_name='Projects', index=False)
        
        # Create summary
        summary = df.groupby(['Is_New_Construction', df['Issued_Date'].str[:4]]).size().reset_index(name='Count')
        summary.to_excel(writer, sheet_name='Summary', index=False)
    
    print(f"\nFound {len(df)} apartment/multifamily projects")
    print(f"New construction projects: {len(df[df['Is_New_Construction'] == True])}")
    print(f"Saved to: {csv_file} and {excel_file}")
    
    # Show some examples
    print("\nRecent projects:")
    for _, row in df.head(5).iterrows():
        print(f"- {row['Issued_Date']}: {row['Work_Description'][:80]}...")
        print(f"  Address: {row['Street_Address']}")
        print(f"  Contractor: {row['Contractor_Name']}")
        print()

if __name__ == "__main__":
    main() 