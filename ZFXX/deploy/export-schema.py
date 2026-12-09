"""Export contract metadata without connecting to a live member database."""
import json
import os
import sys
import tempfile
from pathlib import Path
from sqlalchemy.schema import CreateTable, CreateIndex
from sqlalchemy.dialects import postgresql

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
with tempfile.TemporaryDirectory() as tmp:
    os.environ.update(ZFXX_ENV="local",ZFXX_DATA_DIR=tmp)
    os.environ.pop("ZFXX_DATABASE_URL",None)
    from server.app import app
    from server.db import meta
    target=root/"deploy"
    (target/"openapi.json").write_text(json.dumps(app.openapi(),ensure_ascii=False,indent=2),encoding="utf8")
    dialect=postgresql.dialect()
    ddl=[str(CreateTable(table).compile(dialect=dialect)).strip()+";" for table in meta.sorted_tables]
    ddl.extend(str(CreateIndex(idx).compile(dialect=dialect))+";" for t in meta.sorted_tables for idx in t.indexes)
    (target/"schema.postgresql.sql").write_text("-- Reference schema. Service initialization also creates configuration rows.\n"+"\n\n".join(ddl)+"\n",encoding="utf8")
