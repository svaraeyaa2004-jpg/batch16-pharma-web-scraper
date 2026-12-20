import configparser
import logging
from pathlib import Path
import re
from typing import Any

from bs4 import BeautifulSoup
import pandas as pd
import requests
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine


# Part A: Configuration, Logging & Schema Verification

# Part A.1: Resolve the project root folder so relative paths work from anywhere
def get_project_root() -> Path:
    return Path(__file__).resolve().parent.parent


# Part A.1: Read settings.ini using ConfigParser for DB, scraping, and path options
def load_config(config_path: Path) -> configparser.ConfigParser:
    parser = configparser.ConfigParser()
    if not config_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")
    parser.read(config_path, encoding="utf-8")
    return parser


# Part A.2: Configure timestamped logging without level tags to stdout and logs/web_scraper.log
def setup_logger(log_file_path: Path) -> logging.Logger:
    log_file_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("pharma_web_scraper")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    # Match the DD/MM/YYYY HH:MM:SS | <message> log format
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(message)s",
        datefmt="%d/%m/%Y %H:%M:%S",
    )

    file_handler = logging.FileHandler(log_file_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    return logger


# Part A.2: Build SQLAlchemy PostgreSQL engine (with optional SQLite fallback)
def build_db_engine(config: configparser.ConfigParser, project_root: Path) -> Engine:
    db_cfg = config["database"]
    db_url = db_cfg.get("url", "").strip()
    if db_url:
        return create_engine(db_url)

    use_sqlite = db_cfg.getboolean("use_sqlite_fallback", fallback=False)
    if use_sqlite:
        sqlite_path = project_root / "pharma_catalog.db"
        return create_engine(f"sqlite:///{sqlite_path}")

    host = db_cfg.get("host", "localhost").strip()
    port = db_cfg.get("port", "5432").strip()
    dbname = db_cfg.get("dbname", "pharma_ops_db").strip()
    user = db_cfg.get("user", "postgres").strip()
    password = db_cfg.get("password", "").strip()

    conn_str = f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{dbname}"
    return create_engine(conn_str)


# Part A.3: Execute create_scraped_catalog_table.sql on startup to verify table presence
def ensure_table_exists(engine: Engine, sql_file_path: Path, logger: logging.Logger) -> None:
    if not sql_file_path.exists():
        raise FileNotFoundError(f"SQL schema file not found: {sql_file_path}")

    sql_script = sql_file_path.read_text(encoding="utf-8")
    statements = [stmt.strip() for stmt in sql_script.split(";") if stmt.strip()]

    with engine.begin() as conn:
        for stmt in statements:
            conn.execute(text(stmt))

    logger.info("Table available: stg_scraped_drug_catalog")


# Part B: Multi-Page HTML Fetching

# Part B.1 & B.2: Fetch HTML from local disk (Path/UTF-8) or HTTP (requests.get + timeout + raise_for_status)
def fetch_page_html(
    page_name: str,
    use_local_files: bool,
    local_html_dir: Path,
    base_url: str,
    timeout_sec: int,
    logger: logging.Logger,
) -> str:
    if use_local_files:
        file_path = local_html_dir / page_name
        if not file_path.exists():
            raise FileNotFoundError(f"Local HTML file not found: {file_path}")
        return file_path.read_text(encoding="utf-8")

    url = f"{base_url.rstrip('/')}/{page_name}"
    try:
        response = requests.get(url, timeout=timeout_sec)
        response.raise_for_status()
        return response.text
    except requests.RequestException as exc:
        logger.error(f"HTTP fetch failed for {url}: {exc}")
        raise


# Part C: DOM Parsing, Cleansing & Normalization

# Part C.3: Strip currency symbols and commas, then cast unit_price_usd to 2-decimal float
def parse_price_usd(raw_price: str) -> float:
    cleaned = re.sub(r"[^0-9.]", "", raw_price or "")
    return round(float(cleaned), 2) if cleaned else 0.0


# Part C.1 - C.3: Parse div.drug-card elements with defensive lookups and field normalization
def parse_catalog_html(html_content: str, source_page: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_content, "html.parser")
    cards = soup.select("div.drug-card")
    records: list[dict[str, Any]] = []

    for card in cards:
        # Part C.3: Extract attributes and tags safely with fallbacks for missing elements
        sku_code = (card.get("data-sku") or "").strip().upper()

        name_tag = card.find("h2", class_="drug-name")
        area_tag = card.find("span", class_="therapeutic-area")
        form_tag = card.find("span", class_="dosage-form")
        price_tag = card.find("span", class_="unit-price")
        storage_tag = card.find("span", class_="storage-tag")
        stock_tag = card.find("span", class_="stock-status")
        manufacturer_tag = card.find("span", class_="manufacturer")

        storage_text = storage_tag.get_text(strip=True) if storage_tag else ""
        requires_cold_chain = "cold-chain" in storage_text.lower()

        records.append(
            {
                "sku_code": sku_code,
                "drug_name": name_tag.get_text(strip=True) if name_tag else "UNKNOWN",
                "therapeutic_area": area_tag.get_text(strip=True) if area_tag else "UNKNOWN",
                "dosage_form": form_tag.get_text(strip=True) if form_tag else "UNKNOWN",
                "unit_price_usd": parse_price_usd(price_tag.get_text(strip=True) if price_tag else ""),
                "requires_cold_chain": requires_cold_chain,
                "stock_status": (stock_tag.get_text(strip=True) if stock_tag else "UNKNOWN").upper(),
                "manufacturer": manufacturer_tag.get_text(strip=True) if manufacturer_tag else "UNKNOWN",
                "source_page": source_page,
            }
        )

    return records


# Part D: CSV Backup, Idempotent Load & Git Workflow

# Part D.1 - D.3: Deduplicate by sku_code, export CSV backup, and truncate/append in a transaction
def save_and_load_catalog(
    engine: Engine,
    records: list[dict[str, Any]],
    output_csv_path: Path,
    logger: logging.Logger,
) -> pd.DataFrame:
    columns = [
        "sku_code",
        "drug_name",
        "therapeutic_area",
        "dosage_form",
        "unit_price_usd",
        "requires_cold_chain",
        "stock_status",
        "manufacturer",
        "source_page",
    ]
    df = pd.DataFrame(records, columns=columns)
    # Part D.1: Keep first occurrence per sku_code
    df = df.drop_duplicates(subset=["sku_code"], keep="first").reset_index(drop=True)

    # Part D.2: Export normalized snapshot CSV without index
    output_csv_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_csv_path, index=False)
    logger.info(f"Exported CSV backup: {output_csv_path}")

    # Part D.3: Idempotent load into stg_scraped_drug_catalog inside engine.begin()
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE stg_scraped_drug_catalog;"))
        df.to_sql(
            name="stg_scraped_drug_catalog",
            con=conn,
            if_exists="append",
            index=False,
            method="multi",
        )

    return df


# Part A - D Orchestrator: Execute steps 1-6 with clean Step-based log messages
def main() -> None:
    project_root = get_project_root()
    config_path = project_root / "config" / "settings.ini"

    # Part A.2: Initialize timestamped logger early from settings.ini
    temp_parser = configparser.ConfigParser()
    temp_parser.read(config_path, encoding="utf-8")
    log_file = project_root / temp_parser["paths"]["log_file"].strip()
    logger = setup_logger(log_file)

    logger.info("scrape_pharma_catalog.py started")

    # Part A.1: Load configuration file
    logger.info("Step 1: Reading configuration file started.")
    config = load_config(config_path)
    logger.info("Step 1 completed successfully.")

    # Part A.1 & Part B.1: Resolve scraping targets, paths, and timeouts
    logger.info("Step 2: Resolving scraping and output paths started.")
    scraping_cfg = config["scraping"]
    paths_cfg = config["paths"]
    use_local_files = scraping_cfg.getboolean("use_local_files", fallback=True)
    local_html_dir = project_root / scraping_cfg.get("local_html_dir", "data/incoming/html_catalog").strip()
    base_url = scraping_cfg.get("base_url", "http://localhost:8000/data/incoming/html_catalog").strip()
    timeout_sec = scraping_cfg.getint("request_timeout_sec", fallback=10)
    page_files = [p.strip() for p in scraping_cfg.get("page_files", "").split(",") if p.strip()]
    sql_file = project_root / paths_cfg["sql_init_file"].strip()
    output_csv = project_root / paths_cfg["output_csv"].strip()
    logger.info(f"Processing pages: {', '.join(page_files)}")
    logger.info("Step 2 completed successfully.")

    # Part A.2: Build SQLAlchemy engine and connect to database
    logger.info("Step 3: Connecting to PostgreSQL started.")
    engine = build_db_engine(config, project_root)
    logger.info(f"Connected to database: {config['database'].get('dbname', 'pharma_ops_db')}")
    logger.info("Step 3 completed successfully.")

    # Part A.3: Verify target staging table exists before ingestion
    logger.info("Step 4: Initializing database tables started.")
    ensure_table_exists(engine, sql_file, logger)
    logger.info("Step 4 completed successfully.")

    # Part B & Part C: Fetch multi-page HTML and parse/normalize drug cards
    logger.info("Step 5: Fetching and parsing HTML catalog pages started.")
    all_records: list[dict[str, Any]] = []
    for page_name in page_files:
        html_content = fetch_page_html(
            page_name=page_name,
            use_local_files=use_local_files,
            local_html_dir=local_html_dir,
            base_url=base_url,
            timeout_sec=timeout_sec,
            logger=logger,
        )
        page_records = parse_catalog_html(html_content, page_name)
        all_records.extend(page_records)
        logger.info(f"Parsed {len(page_records)} records from {page_name}")
    logger.info("Step 5 completed successfully.")

    # Part D.1 - D.4: Deduplicate, export CSV, load PostgreSQL idempotently, and log summary
    logger.info("Step 6: Deduplicating, exporting CSV, and loading stg_scraped_drug_catalog started.")
    df = save_and_load_catalog(engine, all_records, output_csv, logger)
    cold_chain_count = int(df["requires_cold_chain"].sum()) if not df.empty else 0
    logger.info(f"Pages parsed: {len(page_files)}")
    logger.info(f"Rows loaded: {len(df)}")
    logger.info(f"Cold-chain items: {cold_chain_count}")
    logger.info("Step 6 completed successfully.")


if __name__ == "__main__":
    main()