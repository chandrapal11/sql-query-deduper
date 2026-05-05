from sympy import Matrix
from sklearn.feature_extraction.text import HashingVectorizer
import sqlparse,re
import pyodbc, json

PRE_RE = re.compile(
    r"--.*?$|/\*.*?\*/|"          # comments
    r"N'([^']|'')*'|'.*?'|"       # N'…' and '…'
    r"\b\d+(\.\d+)?\b|"           # numbers
    r"@\w+\s*=\s*[^,\)\s]+"       # @param = value
    , re.MULTILINE | re.DOTALL)

def preprocess(sql: str) -> str:
    s = sqlparse.format(sql, keyword_case="upper", strip_comments=True, reindent=False)
    s = PRE_RE.sub(" ", s)
    s = s.replace("[", "").replace("]", "")   # optional: drop SQL Server brackets
    return " ".join(s.split())  

VECT = HashingVectorizer(
    n_features=8,              # << small vector; adjust to 4/8/16 as you like
    analyzer="word",
    ngram_range=(1, 2),        # include some structure from bigrams
    norm=None,                 # leave raw counts (we’ll keep it tiny)
    alternate_sign=True        # signed hashing reduces bias
)

def sql_to_small_sympy_vector(sql: str):
    X = VECT.transform([preprocess(sql)]).toarray()[0]   # shape: (n_features,)
    return Matrix(X.astype(int))   





import pyodbc
import json

# --- SQL Server connection (SQL Auth) ---
cnx_str = (
    "DRIVER={ODBC Driver 18 for SQL Server};"
    "SERVER=10.108.72.69,1433;"
    "DATABASE=AvaInsight;"
    "UID=code_test;"
    "PWD=code_test;"
    "Encrypt=Yes;"
    "TrustServerCertificate=Yes;"
    "Connection Timeout=30;"
)

# --- SQL Queries ---
# Include RecommendationID in SELECT
select_sql = """
SELECT RecommendationID, QueryText
FROM [AvaInsight].[sqlserver].[HighCPUQueryRecommendation_Daily]
WHERE QueryText IS NOT NULL AND LTRIM(RTRIM(QueryText)) <> ''
ORDER BY RecommendationID;
"""

# Adjust target table insert statement
# Make sure your QueryVectors table has a column `RecommendationID INT`
insert_sql = """
INSERT INTO [sqlserver].[QueryVectors] (RecommendationID, VectorSize, VectorJson)
VALUES (?, ?, ?);
"""

BATCH_SIZE = 20  # commit every 20 rows

# --- Connect and process ---
with pyodbc.connect(cnx_str) as cnx:
    cur = cnx.cursor()
    cur.execute(select_sql)
    rows = cur.fetchall()

    batch = []
    total_inserted = 0

    print(f"Total rows fetched: {len(rows)}")

    for idx, (rec_id, query_text) in enumerate(rows, start=1):
        # convert SQL text to vector
        vec = sql_to_small_sympy_vector(query_text)
        vec_list = [int(x) for x in list(vec)]      # SymPy → list[int]
        vec_json = json.dumps(vec_list, separators=(",", ":"))

        # Append tuple (RecommendationID, VectorSize, VectorJson)
        batch.append((int(rec_id), len(vec_list), vec_json))

        # insert every 20 rows
        if len(batch) >= BATCH_SIZE:
            cur.fast_executemany = True
            cur.executemany(insert_sql, batch)
            cnx.commit()

            total_inserted += len(batch)
            print(f"Inserted {total_inserted} rows so far...")

            batch.clear()  # reset batch

    # insert any remaining rows
    if batch:
        cur.fast_executemany = True
        cur.executemany(insert_sql, batch)
        cnx.commit()
        total_inserted += len(batch)

    print(f"\n✅ Done. Total {total_inserted} SQL vectors inserted.")

##########################


import pyodbc
import json
from sympy import Matrix
import pandas as pd

def find_duplicate_sql_vectors(cnx_str, table='[sqlserver].[QueryVectors]'):
    """
    Reads RecommendationID + VectorJson from the given table,
    compares vectors using SymPy (exact equality), and returns a DataFrame
    of duplicates: Occurrences > 1 and the RecommendationIDs that share
    the same vector.
    """
    sql = f"""
        SELECT RecommendationID, VectorJson
        FROM {table}
        WHERE VectorJson IS NOT NULL
    """

    # map: normalized_vector_tuple -> list[RecommendationID]
    groups = {}

    with pyodbc.connect(cnx_str) as cnx:
        cur = cnx.cursor()
        cur.execute(sql)

        for rec_id, vec_json in cur.fetchall():
            # Parse JSON -> list[int]
            raw = json.loads(vec_json)
            # Ensure integers and create SymPy vector (column)
            v = Matrix([int(x) for x in raw])
            print (v)

            # Use tuple of entries as a stable, hashable key
            key = tuple(int(x) for x in list(v))

            print (key)

            groups.setdefault(key, []).append(int(rec_id))

            print (groups)

    # Build result rows only where repetitions > 1
    rows = []
    for key, ids in groups.items():
        if len(ids) > 1:
            rows.append({
                "Occurrences": len(ids),
                "RecommendationIDs": ids
            })

    # Sort by Occurrences desc, then by first RecommendationID
    rows.sort(key=lambda r: (-r["Occurrences"], r["RecommendationIDs"][0] if r["RecommendationIDs"] else 0))

    return pd.DataFrame(rows, columns=["Occurrences", "RecommendationIDs"])



cnx_str = (
    "DRIVER={ODBC Driver 18 for SQL Server};"
    "SERVER=*****;"
    "DATABASE=*****;"
    "UID=******;"
    "PWD=******;"
    "Encrypt=Yes;TrustServerCertificate=Yes;"
)

dupes_df = find_duplicate_sql_vectors(cnx_str)
print(dupes_df.head(20))



