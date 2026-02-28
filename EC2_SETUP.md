# EC2 Setup Guide — DB Internals Experiments

## Recommended EC2 Instance

| Option | Instance | vCPU | RAM | Cost (on-demand) | Cost (spot) |
|--------|----------|------|-----|-------------------|-------------|
| Best value | r5.xlarge | 4 | 32GB | ~$0.25/hr | ~$0.05/hr |
| Faster | r5.2xlarge | 8 | 64GB | ~$0.50/hr | ~$0.10/hr |
| Budget | t3.2xlarge | 8 | 32GB | ~$0.33/hr | ~$0.07/hr |

**Recommended: r5.xlarge spot instance**
- 32GB RAM matches your local machine
- Spot price ~$0.05/hr = ~$1.20/day = affordable for experiments
- Stop instance when not running experiments

**Storage:** Add 60GB EBS gp3 volume (~$5/month)
```
IMDB dataset:    ~20GB
TPC-DS scale 10: ~10GB
PostgreSQL data: ~10GB
Buffer space:    ~20GB
Total:           ~60GB
```

---

## Step 1 — Launch EC2 Instance

```
1. Go to AWS Console → EC2 → Launch Instance
2. Name: db-internals-experiment
3. AMI: Ubuntu 22.04 LTS (free tier eligible for base)
4. Instance type: r5.xlarge
5. Key pair: Create new → download .pem file → save safely
6. Storage: 60GB gp3
7. Security group: Allow SSH (port 22) from your IP
8. Request spot instance: check "Spot instance" to save cost
9. Launch
```

---

## Step 2 — Connect to EC2

```bash
# From your local machine (Windows — use Git Bash or WSL)
chmod 400 your-key.pem
ssh -i your-key.pem ubuntu@<EC2-PUBLIC-IP>
```

---

## Step 3 — Install Everything on EC2

Run this full setup script (copy-paste all at once):

```bash
# Update system
sudo apt update && sudo apt upgrade -y

# Install PostgreSQL 14
sudo apt install -y postgresql-14 postgresql-client-14

# Install Python + dependencies
sudo apt install -y python3 python3-pip git curl wget

pip3 install psycopg2-binary pandas matplotlib seaborn

# Install Node.js (needed for Claude Code)
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs

# Install Claude Code
npm install -g @anthropic/claude-code

# Verify installs
psql --version
python3 --version
claude --version
```

---

## Step 4 — Configure PostgreSQL on EC2

```bash
# Start PostgreSQL
sudo systemctl start postgresql
sudo systemctl enable postgresql

# Set password for postgres user
sudo -u postgres psql -c "ALTER USER postgres PASSWORD 'postgres';"

# Find config file
sudo -u postgres psql -c "SHOW config_file;"
# Usually: /etc/postgresql/14/main/postgresql.conf

# Edit config (tuned for 32GB r5.xlarge)
sudo nano /etc/postgresql/14/main/postgresql.conf
```

Add/change these lines:
```ini
shared_buffers = 8GB
work_mem = 2GB
effective_cache_size = 24GB
from_collapse_limit = 1
join_collapse_limit = 1
geqo_threshold = 18
track_io_timing = on
max_parallel_workers_per_gather = 4
```

```bash
# Restart PostgreSQL
sudo systemctl restart postgresql
```

---

## Step 5 — Transfer Project Files to EC2

### Option A — Via GitHub (Recommended)

On your local machine first:
```bash
cd "C:\Files\Study\8th Sem\DB Internals\Project"
git init
git add .
git commit -m "Initial project setup with CLAUDE.md and research docs"
git remote add origin https://github.com/YOUR_USERNAME/db-internals-project.git
git push -u origin main
```

On EC2:
```bash
cd ~
git clone https://github.com/YOUR_USERNAME/db-internals-project.git
cd db-internals-project
```

### Option B — Via SCP (Direct file transfer)

```bash
# From your local machine (Git Bash)
scp -i your-key.pem -r \
  "C:/Files/Study/8th Sem/DB Internals/Project/" \
  ubuntu@<EC2-IP>:~/db-internals-project/
```

---

## Step 6 — Download Datasets on EC2

```bash
cd ~/db-internals-project

# Download IMDB dataset (~1GB — faster on EC2 than home internet)
wget -O imdb.tgz "http://homepages.cwi.nl/~boncz/job/imdb.tgz"
mkdir imdb_data
tar -xzf imdb.tgz -C imdb_data

# Clone JOB benchmark (schema + queries)
git clone https://github.com/gregrahn/join-order-benchmark.git

# Clone Simpli-Squared
git clone https://github.com/Asoke26/Simpli-Squared.git
```

---

## Step 7 — Load IMDB into PostgreSQL

```bash
# Create database
sudo -u postgres createdb imdb

# Load schema
sudo -u postgres psql -d imdb \
  -f join-order-benchmark/schema-with-referential-integrity.sql

# Load data (run as postgres user)
sudo -u postgres psql -d imdb << 'EOF'
\COPY aka_name FROM 'imdb_data/aka_name.csv' CSV ESCAPE '\';
\COPY aka_title FROM 'imdb_data/aka_title.csv' CSV ESCAPE '\';
\COPY cast_info FROM 'imdb_data/cast_info.csv' CSV ESCAPE '\';
\COPY char_name FROM 'imdb_data/char_name.csv' CSV ESCAPE '\';
\COPY comp_cast_type FROM 'imdb_data/comp_cast_type.csv' CSV ESCAPE '\';
\COPY company_name FROM 'imdb_data/company_name.csv' CSV ESCAPE '\';
\COPY company_type FROM 'imdb_data/company_type.csv' CSV ESCAPE '\';
\COPY complete_cast FROM 'imdb_data/complete_cast.csv' CSV ESCAPE '\';
\COPY info_type FROM 'imdb_data/info_type.csv' CSV ESCAPE '\';
\COPY keyword FROM 'imdb_data/keyword.csv' CSV ESCAPE '\';
\COPY kind_type FROM 'imdb_data/kind_type.csv' CSV ESCAPE '\';
\COPY link_type FROM 'imdb_data/link_type.csv' CSV ESCAPE '\';
\COPY movie_companies FROM 'imdb_data/movie_companies.csv' CSV ESCAPE '\';
\COPY movie_info FROM 'imdb_data/movie_info.csv' CSV ESCAPE '\';
\COPY movie_info_idx FROM 'imdb_data/movie_info_idx.csv' CSV ESCAPE '\';
\COPY movie_keyword FROM 'imdb_data/movie_keyword.csv' CSV ESCAPE '\';
\COPY movie_link FROM 'imdb_data/movie_link.csv' CSV ESCAPE '\';
\COPY name FROM 'imdb_data/name.csv' CSV ESCAPE '\';
\COPY person_info FROM 'imdb_data/person_info.csv' CSV ESCAPE '\';
\COPY role_type FROM 'imdb_data/role_type.csv' CSV ESCAPE '\';
\COPY title FROM 'imdb_data/title.csv' CSV ESCAPE '\';
EOF

# Run ANALYZE so PostgreSQL knows table sizes
sudo -u postgres psql -d imdb -c "ANALYZE;"
```

---

## Step 8 — Start Claude Code on EC2

```bash
cd ~/db-internals-project

# Set your Anthropic API key
export ANTHROPIC_API_KEY="your-api-key-here"

# Start Claude Code — it auto-reads CLAUDE.md
claude
```

Claude will immediately read `CLAUDE.md` and know:
- What the project is about
- What paper you're working on
- What gaps you found
- What experiments to run
- Current status of tasks

---

## Cost Management Tips

```bash
# Check how long instance has been running
uptime

# ALWAYS stop instance when not working (saves ~$0.25/hr)
# AWS Console → EC2 → Instances → Stop (not Terminate)

# Stopping vs Terminating:
# Stop     → data preserved, no compute cost, small EBS cost
# Terminate → everything deleted permanently

# Estimated total cost for all experiments (~20 hours compute):
# r5.xlarge spot: 20hrs × $0.05 = ~$1.00
# EBS storage:    1 month × $5  = ~$5.00
# Total:          ~$6 for the whole project
```

---

## Reconnect After Stopping EC2

```bash
# EC2 gets a new public IP after stop/start
# Check new IP in AWS Console each time

ssh -i your-key.pem ubuntu@<NEW-EC2-IP>
cd ~/db-internals-project

# PostgreSQL needs to be started again after stop
sudo systemctl start postgresql

# Resume Claude Code
export ANTHROPIC_API_KEY="your-key"
claude
```

---

## Sync Results Back to Local Machine

```bash
# After experiments finish, sync results back
# Run from your LOCAL machine (Git Bash)

# Option A — via Git
# On EC2:
git add results/
git commit -m "Add experiment results"
git push

# On local machine:
git pull

# Option B — via SCP
scp -i your-key.pem -r \
  ubuntu@<EC2-IP>:~/db-internals-project/results/ \
  "C:/Files/Study/8th Sem/DB Internals/Project/results/"
```
