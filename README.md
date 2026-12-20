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
```
2. Copy `config/settings.example.ini` to `config/settings.ini` and update it with your local PostgreSQL credentials and paths.
3. Run `sql/create_scraped_catalog_table.sql` in PostgreSQL (optional; the script also ensures the table exists).

## Running the Pipeline
```bash
python src/scrape_pharma_catalog.py
```
Logs are written to `logs/web_scraper.log` and the CSV backup is saved to `output/`.
