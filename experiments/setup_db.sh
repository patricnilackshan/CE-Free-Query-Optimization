#!/bin/bash
# Setup IMDB database in PostgreSQL for Simpli-Squared experiments
# Run as: bash setup_db.sh

set -e

IMDB_DIR="/home/ubuntu/DB Project/imdb"
SCHEMA_FILE="/home/ubuntu/DB Project/Simpli-Squared/join-order-benchmark/schema-with-referential-integrity.sql"
DB_NAME="imdb"

echo "=== Creating IMDB database ==="
sudo -u postgres psql -c "DROP DATABASE IF EXISTS $DB_NAME;"
sudo -u postgres psql -c "CREATE DATABASE $DB_NAME;"

echo "=== Creating schema (no referential integrity first for fast load) ==="
# Create tables without FK constraints for fast bulk loading
sudo -u postgres psql -d $DB_NAME -c "
CREATE TABLE aka_name (id integer NOT NULL PRIMARY KEY, person_id integer NOT NULL, name text NOT NULL, imdb_index text, name_pcode_cf text, name_pcode_nf text, surname_pcode text, md5sum text);
CREATE TABLE aka_title (id integer NOT NULL PRIMARY KEY, movie_id integer NOT NULL, title text NOT NULL, imdb_index text, kind_id integer NOT NULL, production_year integer, phonetic_code text, episode_of_id integer, season_nr integer, episode_nr integer, note text, md5sum text);
CREATE TABLE cast_info (id integer NOT NULL PRIMARY KEY, person_id integer NOT NULL, movie_id integer NOT NULL, person_role_id integer, note text, nr_order integer, role_id integer NOT NULL);
CREATE TABLE char_name (id integer NOT NULL PRIMARY KEY, name text NOT NULL, imdb_index varchar(2), imdb_id integer, name_pcode_nf varchar(5), surname_pcode varchar(5), md5sum varchar(32));
CREATE TABLE comp_cast_type (id integer NOT NULL PRIMARY KEY, kind varchar(32) NOT NULL);
CREATE TABLE company_name (id integer NOT NULL PRIMARY KEY, name text NOT NULL, country_code varchar(6), imdb_id integer, name_pcode_nf varchar(5), name_pcode_sf varchar(5), md5sum varchar(32));
CREATE TABLE company_type (id integer NOT NULL PRIMARY KEY, kind varchar(32));
CREATE TABLE complete_cast (id integer NOT NULL PRIMARY KEY, movie_id integer, subject_id integer NOT NULL, status_id integer NOT NULL);
CREATE TABLE info_type (id integer NOT NULL PRIMARY KEY, info varchar(32) NOT NULL);
CREATE TABLE keyword (id integer NOT NULL PRIMARY KEY, keyword text NOT NULL, phonetic_code varchar(5));
CREATE TABLE kind_type (id integer NOT NULL PRIMARY KEY, kind varchar(15));
CREATE TABLE link_type (id integer NOT NULL PRIMARY KEY, link varchar(32) NOT NULL);
CREATE TABLE movie_companies (id integer NOT NULL PRIMARY KEY, movie_id integer NOT NULL, company_id integer NOT NULL, company_type_id integer NOT NULL, note text);
CREATE TABLE movie_info (id integer NOT NULL PRIMARY KEY, movie_id integer NOT NULL, info_type_id integer NOT NULL, info text NOT NULL, note text);
CREATE TABLE movie_info_idx (id integer NOT NULL PRIMARY KEY, movie_id integer NOT NULL, info_type_id integer NOT NULL, info text NOT NULL, note text);
CREATE TABLE movie_keyword (id integer NOT NULL PRIMARY KEY, movie_id integer NOT NULL, keyword_id integer NOT NULL);
CREATE TABLE movie_link (id integer NOT NULL PRIMARY KEY, movie_id integer NOT NULL, linked_movie_id integer NOT NULL, link_type_id integer NOT NULL);
CREATE TABLE name (id integer NOT NULL PRIMARY KEY, name text NOT NULL, imdb_index varchar(9), imdb_id integer, gender varchar(1), name_pcode_cf varchar(5), name_pcode_nf varchar(5), surname_pcode varchar(5), md5sum varchar(32));
CREATE TABLE person_info (id integer NOT NULL PRIMARY KEY, person_id integer NOT NULL, info_type_id integer NOT NULL, info text NOT NULL, note text);
CREATE TABLE role_type (id integer NOT NULL PRIMARY KEY, role_name varchar(32) NOT NULL);
CREATE TABLE title (id integer NOT NULL PRIMARY KEY, title text NOT NULL, imdb_index text, kind_id integer NOT NULL, production_year integer, imdb_id integer, phonetic_code text, episode_of_id integer, season_nr integer, episode_nr integer, series_years text, md5sum text);
"

echo "=== Loading CSV files ==="
for csv in "$IMDB_DIR"/*.csv; do
    tbl=$(basename "$csv" .csv)
    echo "  Loading $tbl..."
    sudo -u postgres psql -d $DB_NAME -c "\COPY $tbl FROM '$csv' CSV ESCAPE '\\'"
done

echo "=== Running ANALYZE ==="
sudo -u postgres psql -d $DB_NAME -c "ANALYZE;"

echo "=== Tuning PostgreSQL for experiments ==="
sudo -u postgres psql -d $DB_NAME -c "
ALTER SYSTEM SET shared_buffers = '16GB';
ALTER SYSTEM SET work_mem = '4GB';
ALTER SYSTEM SET effective_cache_size = '48GB';
ALTER SYSTEM SET from_collapse_limit = 1;
ALTER SYSTEM SET join_collapse_limit = 1;
ALTER SYSTEM SET geqo_threshold = 18;
ALTER SYSTEM SET track_io_timing = on;
"
sudo -u postgres pg_ctlcluster 16 main reload

echo "=== Done! IMDB database ready. ==="
sudo -u postgres psql -d $DB_NAME -c "SELECT schemaname, tablename, n_live_tup FROM pg_stat_user_tables ORDER BY n_live_tup DESC;"
