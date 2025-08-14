#!/usr/bin/env python3
"""
Simple test to see what the production script is doing
"""

import requests
import pandas as pd
from datetime import datetime

def test_dallas_query():
    # Test the exact SOQL query the production script would use
    url = "https://www.dallasopendata.com/resource/e7gq-4sah.json"
    
    # Build the WHERE clause like the production script
    since_iso = "2020-01-01"
    
    # The production script's WHERE clause
    where = f"(issued_date >= '{since_iso}')"
    where += " AND (upper(work_description) not like '%ALTERATION%' AND upper(work_description) not like '%RENOVATION%' AND upper(work_description) not like '%REMODEL%' AND upper(work_description) not like '%INTERIOR FINISH%' AND upper(work_description) not like '%TENANT FINISH%' AND upper(work_description) not like '%ROOF%' AND upper(work_description) not like '%REROOF%' AND upper(work_description) not like '%REPAIR%' AND upper(work_description) not like '%FIRE ALARM%' AND upper(work_description) not like '%SPRINKLER%' AND upper(work_description) not like '%ELECTRICAL%' AND upper(work_description) not like '%PLUMBING%' AND upper(work_description) not like '%POOL%' AND upper(work_description) not like '%SIGN%' AND upper(work_description) not like '%DEMO%' AND upper(work_description) not like '%DEMOLITION%' AND upper(work_description) not like '%FENCE%' AND upper(work_description) not like '%GARAGE%' AND upper(work_description) not like '%CARPORT%')"
    where += " AND (upper(work_description) like '%APART%' OR upper(work_description) like '%MULTI%' OR upper(work_description) like '%MF%' OR upper(work_description) like '%R-2%')"
    where += " AND (upper(work_description) like '%NEW%' OR upper(work_description) like '%GROUND UP%' OR upper(work_description) like '%SHELL%')"
    
    print(f"Testing SOQL WHERE: {where}")
    
    params = {
        "$where": where,
        "$limit": 50
    }
    
    try:
        response = requests.get(url, params=params, timeout=30)
        print(f"Response status: {response.status_code}")
        
        if response.status_code == 200:
            data = response.json()
            print(f"Found {len(data)} records with SOQL filter")
            
            for i, record in enumerate(data[:5]):
                print(f"\n{i+1}. Permit: {record.get('permit_number')}")
                print(f"   Type: {record.get('permit_type')}")
                print(f"   Description: {record.get('work_description')}")
                print(f"   Date: {record.get('issued_date')}")
        else:
            print(f"Error: {response.text[:500]}")
            
    except Exception as e:
        print(f"Exception: {e}")

if __name__ == "__main__":
    test_dallas_query() 