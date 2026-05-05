# vector_comparision.py

A small utility for **detecting near-duplicate / similar SQL queries** by converting each query into a fixed-size numeric vector and comparing those vectors in SQL Server.

The script does three things end-to-end:

1. **Preprocess + vectorize** raw SQL text into a small integer vector.
2. **Persist** every query's vector into a SQL Server table (`sqlserver.QueryVectors`).
3. **Find duplicates** — group `RecommendationID`s whose vectors are identical and return them as a pandas DataFrame.

---

## How it works

### 1. SQL preprocessing

Before vectorizing, each SQL string is normalized so that cosmetic differences (literal values, casing, comments, parameter values, brackets) don't produce different vectors.

The `preprocess()` function:

- Uppercases keywords and strips comments via `sqlparse`.
- Removes string literals (`'...'`, `N'...'`), numeric literals, single-line / block comments, and `@param = value` fragments via a single compiled regex (`PRE_RE`).
- Drops SQL Server identifier brackets (`[`, `]`).
- Collapses whitespace.

### 2. Vectorization

A `HashingVectorizer` from scikit-learn turns the cleaned SQL into a tiny **8-dimensional integer vector**:

- `n_features=8` — intentionally small; tune to `4`, `16`, etc.
- `ngram_range=(1, 2)` — captures a bit of structural context via bigrams.
- `alternate_sign=True` — reduces hashing collision bias.
- `norm=None` — keeps raw signed counts so we can store integers.

The result is wrapped in a `sympy.Matrix` for exact (symbolic) equality comparisons later.

### 3. Persisting vectors to SQL Server

The script connects to SQL Server via `pyodbc`, reads queries from:

```sql
SELECT RecommendationID, QueryText
FROM [AvaInsight].[sqlserver].[HighCPUQueryRecommendation_Daily]
WHERE QueryText IS NOT NULL AND LTRIM(RTRIM(QueryText)) <> ''
ORDER BY RecommendationID;
```

For each row it computes the vector, serializes it as compact JSON, and inserts:

```sql
INSERT INTO [sqlserver].[QueryVectors] (RecommendationID, VectorSize, VectorJson)
VALUES (?, ?, ?);
```

Inserts are batched (`BATCH_SIZE = 20`) using `cur.fast_executemany = True` and committed every batch.

### 4. Finding duplicates

`find_duplicate_sql_vectors(cnx_str)`:

- Reads `RecommendationID` + `VectorJson` from `[sqlserver].[QueryVectors]`.
- Rebuilds each vector as a `sympy.Matrix`, then groups `RecommendationID`s by the vector tuple (exact equality).
- Returns a pandas DataFrame of groups whose `Occurrences > 1`, sorted by `Occurrences` descending:

| Column              | Description                                      |
| ------------------- | ------------------------------------------------ |
| `Occurrences`       | How many queries share the same vector.          |
| `RecommendationIDs` | List of `RecommendationID`s in that duplicate group. |

---

## Required SQL Server schema

The script expects (or you must create) a target table:

```sql
CREATE TABLE [sqlserver].[QueryVectors] (
    RecommendationID INT          NOT NULL,
    VectorSize       INT          NOT NULL,
    VectorJson       NVARCHAR(MAX) NOT NULL
);
```

And a source table named `[AvaInsight].[sqlserver].[HighCPUQueryRecommendation_Daily]` with at least `RecommendationID` and `QueryText` columns.

---

## Requirements

- Python 3.9+
- [ODBC Driver 18 for SQL Server](https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server) installed on the host machine.
- Python packages:

```bash
pip install sympy scikit-learn sqlparse pyodbc pandas
```

---

## Configuration

The connection string is hardcoded in the script (twice — once for inserting vectors, once for reading them back):

```python
cnx_str = (
    "DRIVER={ODBC Driver 18 for SQL Server};"
    "SERVER=<host>,<port>;"
    "DATABASE=<db>;"
    "UID=<user>;"
    "PWD=<password>;"
    "Encrypt=Yes;"
    "TrustServerCertificate=Yes;"
    "Connection Timeout=30;"
)
```

Update both occurrences before running. Consider moving credentials to environment variables (`os.environ`) or a `.env` file rather than committing them to source.

Other tunables:

| Variable            | Where             | Purpose                                           |
| ------------------- | ----------------- | ------------------------------------------------- |
| `n_features`        | `VECT = HashingVectorizer(...)` | Dimensionality of the SQL vector. |
| `ngram_range`       | `VECT = HashingVectorizer(...)` | Token n-gram window.              |
| `BATCH_SIZE`        | top of the insert block         | Rows per `executemany` commit.    |
| `select_sql` / `insert_sql` | top of insert block      | Source / target SQL.              |

---

## Usage

Run end-to-end:

```bash
python vector_comparision.py
```

This will:

1. Fetch all non-empty `QueryText` rows from the source table.
2. Vectorize each one and insert into `QueryVectors` in batches of 20.
3. Print `Inserted N rows so far...` progress lines.
4. Re-read the vector table and print up to the top 20 duplicate groups:

```text
Total rows fetched: 1234
Inserted 20 rows so far...
...
Done. Total 1234 SQL vectors inserted.

   Occurrences        RecommendationIDs
0           7  [101, 204, 318, 412, ...]
1           3  [55, 901, 1023]
...
```

---

## Notes & caveats

- **Exact match only.** Duplicate detection compares vectors with strict equality. Two semantically similar queries that hash to slightly different vectors will _not_ be flagged. For fuzzy matching, swap the equality check for cosine similarity / Hamming distance over the vectors.
- **Hash collisions.** With only `n_features=8`, unrelated queries can collide. Increase `n_features` for higher fidelity at the cost of storage.
- **Verbose printing.** `find_duplicate_sql_vectors()` prints each vector, key, and the running `groups` dict — useful while debugging, noisy in production. Remove the `print(...)` calls inside the loop when you're done iterating.
- **Credentials.** The committed connection strings (including the second redacted one) are placeholders / examples — do **not** check real credentials into version control.
- **Idempotency.** Re-running the script will insert duplicates of the same `RecommendationID` into `QueryVectors`. Either truncate the table first, add a `MERGE` / upsert, or place a unique constraint on `RecommendationID` if you want to re-run safely.

---

## File layout

```text
vector_comparision.py  # this script (preprocess → vectorize → insert → dedupe)
README.md              # this file
```
