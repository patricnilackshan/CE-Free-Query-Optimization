"""Load all IMDB CSV files into PostgreSQL using COPY."""
import psycopg2, os, time

IMDB_DIR = "/home/ubuntu/DB Project/imdb"
DB = {"dbname":"imdb","user":os.environ.get("PGUSER", "postgres"),"host":os.environ.get("PGHOST", "localhost"),"port":int(os.environ.get("PGPORT", "5432")),"password":os.environ.get("PGPASSWORD", "postgres")}

TABLES = [
    "aka_name","aka_title","cast_info","char_name","comp_cast_type",
    "company_name","company_type","complete_cast","info_type","keyword",
    "kind_type","link_type","movie_companies","movie_info","movie_info_idx",
    "movie_keyword","movie_link","name","person_info","role_type","title",
]

conn = psycopg2.connect(**DB)
conn.autocommit = True
cur = conn.cursor()

total_start = time.time()
for tbl in TABLES:
    csv_path = os.path.join(IMDB_DIR, tbl + ".csv")
    print(f"Loading {tbl}...", end=" ", flush=True)
    t = time.time()
    with open(csv_path, "r", encoding="utf-8", errors="replace") as f:
        cur.copy_expert(f"COPY {tbl} FROM STDIN CSV ESCAPE '\\'", f)
    elapsed = time.time() - t
    cur.execute(f"SELECT COUNT(*) FROM {tbl}")
    count = cur.fetchone()[0]
    print(f"{count:,} rows  ({elapsed:.1f}s)")

print(f"\nAll tables loaded in {time.time()-total_start:.1f}s")
print("Running ANALYZE...")
cur.execute("ANALYZE;")
print("Done.")
conn.close()
