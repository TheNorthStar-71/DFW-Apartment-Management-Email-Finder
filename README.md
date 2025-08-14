# DFW Apartment Management Email Finder

A Python script that discovers new apartment construction projects in the Dallas-Fort Worth area and extracts management company contact information from official city open data portals.

## 🎯 What This Does

1. **Discovers Building Permits** - Searches official city Socrata portals for building permit datasets
2. **Filters New Construction** - Identifies only NEW apartment/multifamily projects (excludes alterations, repairs, etc.)
3. **Extracts Management Info** - Finds property management companies from:
   - Certificates of Occupancy (CO) records
   - Rental/Multi-tenant registration datasets
   - Brand matching against known operators
   - Fallback to applicant/owner information
4. **Generates Email Addresses** - Creates contact emails for management companies
5. **Deduplicates Results** - Removes duplicate companies and keeps highest confidence records
6. **Exports Clean Data** - Produces CSV and Excel files ready for outreach campaigns

## 🏗️ Features

- **Multi-City Support**: Dallas, Fort Worth, Arlington, Plano, Irving, Garland, Frisco, McKinney, Denton, Richardson, Addison
- **Smart Filtering**: Aggressively excludes non-new work (alterations, roof repairs, fire alarms, etc.)
- **Confidence Levels**: High (registry/CO), Medium (brand match), Low (fallback owner)
- **Email Discovery**: Pre-built mappings + intelligent generation for unknown companies
- **Deduplication**: Normalizes company names to eliminate duplicates
- **Robust Error Handling**: Gracefully handles API failures and missing data

## 📋 Requirements

```bash
pip install pandas requests tenacity rapidfuzz openpyxl python-dateutil
```

## 🚀 Quick Start

### Basic Usage
```bash
# Get new apartment projects since 2023
python dfw_apartment_management.py --since 2023-01-01 --outfile dfw_new_apartments

# Target specific cities
python dfw_apartment_management.py --since 2020-01-01 --cities Dallas "Fort Worth" Plano --outfile dfw_targeted
```

### Example Output
```
Rows: 21
Saved: dfw_new_apartments.csv, dfw_new_apartments.xlsx

Unique Management Companies Found (21):
  - Greystar (info@greystar.com)
  - JPI Construction Services (info@jpi.com)
  - Billingsley Construction (info@billingsley.com)
  - Suffolk Construction (info@suffolk.com)
  - Hudson Street Construction (info@hudsonstreet.com)
  ...
```

## 📊 Output Format

The script generates two files:
- **CSV file**: Raw data for analysis
- **Excel file**: Formatted data with summary sheets

### Key Columns:
- `City`: Project location
- `Property_Name`: Extracted property name
- `Address`: Project address
- `Management_Company`: Identified management company
- `Management_Email`: Generated email address
- `Confidence`: Data quality level (high/medium/low)
- `Units`: Number of units (when available)
- `Most_Recent_Date`: Latest permit/CO date

## 🎯 Management Company Detection

### Priority Order:
1. **High Confidence**: Direct from CO records or rental registries
2. **Medium Confidence**: Brand matching (Greystar, Lincoln Property, etc.)
3. **Low Confidence**: Fallback to applicant/owner names

### Known Companies:
- Greystar, Lincoln Property, RPM Living, ZRS Management
- Cortland, Bell Partners, Camden, Gables Residential
- AMLI, AvalonBay, Cushman & Wakefield, Northland
- And many more...

## 🔧 Advanced Usage

### Custom Date Ranges
```bash
# Get projects from specific period
python dfw_apartment_management.py --since 2022-06-01 --outfile mid_2022_projects
```

### City-Specific Analysis
```bash
# Focus on specific cities
python dfw_apartment_management.py --since 2021-01-01 --cities Dallas Irving --outfile dallas_irving_2021
```

## 📁 Project Structure

```
DFWManagmentEmails/
├── dfw_apartment_management.py    # Main script
├── dfw_new_apartments.py          # Original version
├── dallas_apartments.py           # Dallas-specific version
├── debug_dallas.py                # Debugging script
├── find_dfw_data.py               # Domain discovery script
├── requirements.txt               # Dependencies
├── README.md                      # This file
└── .gitignore                     # Git ignore rules
```

## 🛠️ Technical Details

### Data Sources
- **Socrata Open Data API**: Official city data portals
- **Building Permits**: New construction permits only
- **Certificates of Occupancy**: Management company information
- **Rental Registries**: Property management details

### Filtering Logic
- **Multifamily Keywords**: APARTMENT, MULTI-FAMILY, MF, R-2
- **New Construction**: NEW, GROUND UP, CORE AND SHELL
- **Exclusion Words**: ALTERATION, REPAIR, ROOF, FIRE ALARM, etc.

### Email Generation
- **Pre-built Mappings**: Known company emails
- **Pattern Matching**: info@company.com format
- **Smart Cleaning**: Removes addresses, phone numbers, legal suffixes

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Add your improvements
4. Submit a pull request

## 📄 License

This project is open source and available under the MIT License.

## 🆘 Troubleshooting

### Common Issues:
- **No data found**: Check date range and city availability
- **API errors**: Some city portals may be temporarily unavailable
- **Email generation**: Generated emails are estimates, verify before use

### Debug Mode:
```bash
# Run with verbose output
python dfw_apartment_management.py --since 2023-01-01 --cities Dallas --outfile debug_test
```

## 📞 Support

For issues or questions, please open an issue on GitHub.

---

**Built for property management professionals who need to identify new apartment projects and their management companies for business development and outreach campaigns.**
