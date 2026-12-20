# Pharma Web Scraper Pipeline

A Python-based ETL pipeline that parses pharmaceutical catalog HTML pages, normalizes and deduplicates product records by SKU, exports a CSV backup, and performs an idempotent `TRUNCATE`-and-load into PostgreSQL (`stg_scraped_drug_catalog`).

## Project Structure
- `config/settings.example.ini` – Configuration template for database and file paths
- `data/incoming/html_catalog/` – Sample HTML catalog pages (`page_1.html`, `page_2.html`)
- `sql/create_scraped_catalog_table.sql` – PostgreSQL table schema
- `src/scrape_pharma_catalog.py` – Main scraping and ETL script
- `requirements.txt` – Python dependencies

## Setup & Configuration
1. Install dependencies:
   ```bash
   pip install -r requirements.txt
