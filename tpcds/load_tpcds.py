"""Load all TPC-DS .dat files into PostgreSQL using COPY."""
import psycopg2, os, time

TPCDS_DIR = "/home/ubuntu/tpcds-data"
DB = {"dbname": "tpcds", "user": os.environ.get("PGUSER", "postgres"), "host": os.environ.get("PGHOST", "localhost"), "port": int(os.environ.get("PGPORT", "5432")), "password": os.environ.get("PGPASSWORD", "postgres")}

# TPC-DS tables in load order (dimension tables first, then fact tables)
TABLES = [
    "dbgen_version",
    "customer_address",
    "customer_demographics",
    "date_dim",
    "warehouse",
    "ship_mode",
    "time_dim",
    "reason",
    "income_band",
    "item",
    "store",
    "call_center",
    "customer",
    "web_site",
    "store_returns",
    "household_demographics",
    "web_page",
    "promotion",
    "catalog_page",
    "inventory",
    "catalog_returns",
    "web_returns",
    "web_sales",
    "catalog_sales",
    "store_sales",
]

conn = psycopg2.connect(**DB)
conn.autocommit = True
cur = conn.cursor()

total_start = time.time()
for tbl in TABLES:
    dat_path = os.path.join(TPCDS_DIR, tbl + ".dat")
    if not os.path.exists(dat_path):
        print(f"  SKIP {tbl} (no .dat file)")
        continue
    print(f"Loading {tbl}...", end=" ", flush=True)
    t = time.time()
    # TPC-DS .dat files have exactly one trailing | on every line — strip only that one
    import io
    def strip_one_trailing_pipe(line):
        line = line.rstrip('\n')
        if line.endswith('|'):
            line = line[:-1]
        return line
    with open(dat_path, "r", encoding="utf-8", errors="replace") as f:
        cleaned = io.StringIO("\n".join(strip_one_trailing_pipe(line) for line in f))
    cur.copy_expert(f"COPY {tbl} FROM STDIN WITH DELIMITER '|' NULL ''", cleaned)
    elapsed = time.time() - t
    cur.execute(f"SELECT COUNT(*) FROM {tbl}")
    count = cur.fetchone()[0]
    print(f"{count:,} rows  ({elapsed:.1f}s)")

print(f"\nAll tables loaded in {time.time()-total_start:.1f}s")
print("Running ANALYZE...")
cur.execute("ANALYZE;")
print("Done.")
conn.close()
