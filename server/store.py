"""Almacenamiento: documentos JSON y archivos. SQLite por defecto; Postgres con DATABASE_URL."""
import json, os, time
from sqlalchemy import (Column, Integer, LargeBinary, MetaData, String, Table, Text,
                        create_engine, delete, insert, select, update)

def _url():
    u = os.getenv("DATABASE_URL", "").strip()
    if not u:
        if os.getenv("RENDER") and not os.getenv("ALLOW_EPHEMERAL"):
            raise RuntimeError("Falta DATABASE_URL: en Render el disco se borra y perdería sus datos. Cree una base Postgres gratuita (Neon o Supabase) y pegue su cadena de conexión.")
        os.makedirs("data", exist_ok=True)
        return "sqlite:///data/raices.db"
    if u.startswith("postgres://"):
        u = "postgresql+psycopg2://" + u[len("postgres://"):]
    elif u.startswith("postgresql://"):
        u = "postgresql+psycopg2://" + u[len("postgresql://"):]
    return u

meta = MetaData()
docs = Table("docs", meta, Column("col", String(40), primary_key=True), Column("id", String(80), primary_key=True),
             Column("data", Text, nullable=False), Column("updated", Integer, nullable=False))
assets = Table("assets", meta, Column("id", String(40), primary_key=True), Column("ctype", String(100), nullable=False),
               Column("size", Integer, nullable=False), Column("name", String(200)), Column("created", Integer, nullable=False),
               Column("data", LargeBinary, nullable=True))

class Store:
    def __init__(self, url=None):
        self.url = url or _url()
        kw = {"pool_pre_ping": True}
        if self.url.startswith("sqlite"):
            kw["connect_args"] = {"check_same_thread": False}
        self.engine = create_engine(self.url, **kw)
        meta.create_all(self.engine)
        self.s3 = None
        if os.getenv("S3_BUCKET") and os.getenv("S3_ACCESS_KEY_ID"):
            import boto3  # opcional: Cloudflare R2, Backblaze B2, Supabase Storage, AWS S3
            self.s3 = boto3.client("s3", endpoint_url=os.getenv("S3_ENDPOINT") or None,
                                   aws_access_key_id=os.getenv("S3_ACCESS_KEY_ID"),
                                   aws_secret_access_key=os.getenv("S3_SECRET_ACCESS_KEY"),
                                   region_name=os.getenv("S3_REGION", "auto"))
            self.bucket = os.environ["S3_BUCKET"]

    # documentos
    def list(self, col):
        with self.engine.connect() as c:
            rows = c.execute(select(docs.c.id, docs.c.data).where(docs.c.col == col)).all()
        return [{"id": r[0], "data": json.loads(r[1])} for r in rows]

    def get(self, col, id):
        with self.engine.connect() as c:
            r = c.execute(select(docs.c.data).where((docs.c.col == col) & (docs.c.id == id))).first()
        return json.loads(r[0]) if r else None

    def put(self, col, id, data):
        raw, now = json.dumps(data, ensure_ascii=False), int(time.time())
        with self.engine.begin() as c:
            n = c.execute(update(docs).where((docs.c.col == col) & (docs.c.id == id)).values(data=raw, updated=now)).rowcount
            if not n:
                c.execute(insert(docs).values(col=col, id=id, data=raw, updated=now))

    def merge(self, col, id, patch):
        cur = self.get(col, id)
        if cur is None:
            return False
        cur.update(patch)
        self.put(col, id, cur)
        return True

    def remove(self, col, id):
        with self.engine.begin() as c:
            c.execute(delete(docs).where((docs.c.col == col) & (docs.c.id == id)))

    # archivos
    def put_asset(self, id, ctype, name, blob):
        with self.engine.begin() as c:
            if self.s3:
                self.s3.put_object(Bucket=self.bucket, Key="assets/" + id, Body=blob, ContentType=ctype)
                data = None
            else:
                data = blob
            c.execute(insert(assets).values(id=id, ctype=ctype, size=len(blob), name=name, created=int(time.time()), data=data))

    def get_asset(self, id):
        with self.engine.connect() as c:
            r = c.execute(select(assets.c.ctype, assets.c.data).where(assets.c.id == id)).first()
        if not r:
            return None
        if r[1] is None and self.s3:
            o = self.s3.get_object(Bucket=self.bucket, Key="assets/" + id)
            return r[0], o["Body"].read()
        return r[0], bytes(r[1] or b"")

    def export(self):
        with self.engine.connect() as c:
            rows = c.execute(select(docs.c.col, docs.c.id, docs.c.data)).all()
        out = {}
        for col, id, data in rows:
            out.setdefault(col, {})[id] = json.loads(data)
        return out
