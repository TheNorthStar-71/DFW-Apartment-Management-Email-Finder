#!/usr/bin/env python3
"""
Simple script to discover working DFW city data portals
"""

import requests
import json
from typing import List, Dict

# Test various DFW city data portal domains
TEST_DOMAINS = [
    "www.dallasopendata.com",
    "data.fortworthtexas.gov", 
    "data.arlingtontx.gov",
    "data.plano.gov",
    "data.irvingtx.gov",
    "data.garlandtx.gov",
    "data.friscotexas.gov",
    "data.mckinneytexas.org",
    "data.cityofdenton.com",
    "data.richardson.com",
    "data.addisontexas.net",
    "opendata.dallascityhall.com",
    "data.cityofdallas.com",
    "data.fortworth.com",
    "data.plano.gov",
    "data.irving.com",
    "data.garland.com",
    "data.frisco.com",
    "data.mckinney.com",
    "data.denton.com",
    "data.richardson.com",
    "data.addison.com"
]

def test_domain(domain: str) -> Dict:
    """Test if a domain is accessible and has data"""
    result = {
        "domain": domain,
        "accessible": False,
        "has_data": False,
        "error": None,
        "datasets": []
    }
    
    try:
        # Test basic connectivity
        resp = requests.get(f"https://{domain}", timeout=10)
        result["accessible"] = resp.status_code == 200
        
        if result["accessible"]:
            # Try to find datasets
            try:
                # Try Socrata discovery API
                discovery_url = f"https://api.us.socrata.com/api/catalog/v1"
                params = {
                    "domains": domain,
                    "q": "building permit",
                    "only": "datasets",
                    "limit": 5
                }
                resp = requests.get(discovery_url, params=params, timeout=10)
                if resp.status_code == 200:
                    data = resp.json()
                    datasets = data.get("results", [])
                    result["datasets"] = [
                        {
                            "id": item.get("resource", {}).get("id"),
                            "name": item.get("resource", {}).get("name"),
                            "rows": item.get("resource", {}).get("rows", 0)
                        }
                        for item in datasets
                    ]
                    result["has_data"] = len(datasets) > 0
            except Exception as e:
                result["error"] = f"Discovery API error: {str(e)}"
                
    except Exception as e:
        result["error"] = str(e)
    
    return result

def main():
    print("Testing DFW city data portals...")
    print("=" * 50)
    
    working_domains = []
    
    for domain in TEST_DOMAINS:
        print(f"Testing {domain}...")
        result = test_domain(domain)
        
        if result["accessible"]:
            print(f"  ✓ Accessible")
            if result["has_data"]:
                print(f"  ✓ Has building permit datasets")
                working_domains.append(result)
                for dataset in result["datasets"]:
                    print(f"    - {dataset['name']} (ID: {dataset['id']}, Rows: {dataset['rows']})")
            else:
                print(f"  ✗ No building permit datasets found")
        else:
            print(f"  ✗ Not accessible: {result['error']}")
        print()
    
    print("=" * 50)
    print(f"Found {len(working_domains)} working domains with building permit data:")
    for domain in working_domains:
        print(f"- {domain['domain']}")

if __name__ == "__main__":
    main() 