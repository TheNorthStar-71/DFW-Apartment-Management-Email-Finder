#!/usr/bin/env python3
"""
Debug script to see what's happening with Dallas filtering
"""

import pandas as pd
import requests
import json
from datetime import datetime

def fetch_dallas_data():
    url = "https://www.dallasopendata.com/resource/e7gq-4sah.json"
    response = requests.get(url, timeout=30)
    return response.json()

def parse_date(date_str):
    if not date_str or date_str == "NULL":
        return None
    try:
        if len(date_str.split('/')[2]) == 2:  # YY format
            return datetime.strptime(date_str, "%m/%d/%y")
        else:  # YYYY format
            return datetime.strptime(date_str, "%m/%d/%Y")
    except:
        return None

def main():
    print("Fetching Dallas data...")
    data = fetch_dallas_data()
    print(f"Total permits: {len(data)}")
    
    # Filter for 2020+ and multifamily
    since_date = datetime(2020, 1, 1)
    multifamily_projects = []
    
    for permit in data:
        issued_date = parse_date(permit.get('issued_date', ''))
        if not issued_date or issued_date < since_date:
            continue
            
        permit_type = permit.get('permit_type', '').upper()
        land_use = permit.get('land_use', '').upper()
        work_desc = permit.get('work_description', '').upper()
        
        # Check if it's multifamily
        is_multifamily = any(word in f"{permit_type} {land_use} {work_desc}" for word in 
                           ["MULTI-FAMILY", "MULTIFAMILY", "MULTI FAMILY", "APARTMENT", "APARTMENTS"])
        
        if is_multifamily:
            multifamily_projects.append({
                'permit_number': permit.get('permit_number'),
                'issued_date': permit.get('issued_date'),
                'permit_type': permit.get('permit_type'),
                'land_use': permit.get('land_use'),
                'work_description': permit.get('work_description'),
                'contractor': permit.get('contractor'),
                'value': permit.get('value'),
                'street_address': permit.get('street_address')
            })
    
    print(f"\nMultifamily projects since 2020: {len(multifamily_projects)}")
    
    # Show all multifamily projects
    for i, project in enumerate(multifamily_projects[:10]):  # Show first 10
        print(f"\n{i+1}. {project['permit_type']}")
        print(f"   Date: {project['issued_date']}")
        print(f"   Description: {project['work_description']}")
        print(f"   Address: {project['street_address']}")
        print(f"   Contractor: {project['contractor']}")
        
        # Check if it's new construction
        desc = project['work_description'].upper()
        is_new = any(word in desc for word in ["NEW CONSTRUCTION", "NEW CONST", "GROUND UP"])
        print(f"   Is New Construction: {is_new}")

if __name__ == "__main__":
    main() 