"""Print the JSON body that connects the backend to the demo database.

The reader's login is read from demo/init.sql so it is defined in one place.
"""

import json
import re
import sys
from pathlib import Path

sql = Path(sys.argv[1]).read_text(encoding="utf-8")
match = re.search(r"CREATE ROLE (\w+) LOGIN PASSWORD '([^']*)'", sql)
if not match:
    sys.exit("demo reader role not found in init.sql")

print(
    json.dumps(
        {
            "kind": "postgresql",
            "host": "demo-db",
            "port": 5432,
            "database": "sales_demo",
            "username": match.group(1),
            "password": match.group(2),
            "schema_name": "public",
            "use_ssl": False,
        }
    )
)
