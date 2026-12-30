"""Loads subscription_logs.csv into SQLite and runs every query in sql/queries.sql."""
import re
import sqlite3

import pandas as pd

db = sqlite3.connect(":memory:")
pd.read_csv("subscription_logs.csv").to_sql("logs", db, index=False)
text = open("sql/queries.sql").read()
for block in re.split(r"^-- name: ", text, flags=re.M)[1:]:
    name, query = block.split("\n", 1)
    print(f"\n== {name}")
    print(pd.read_sql(query, db).to_string(index=False))
