"""Database schema and short, retry-safe write transactions."""
import os
import secrets
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.fernet import Fernet
from sqlalchemy import (
    Boolean, CheckConstraint, Column, ForeignKey, Integer, LargeBinary, MetaData,
    String, Table, Text, UniqueConstraint, create_engine, event, select,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parent
if not os.getenv("ZFXX_ENV", "").strip():
    # An unset mode used to mean local: SQLite, test agreement text and no HTTPS requirement.
    raise RuntimeError("请设置 ZFXX_ENV：服务器为 production，开发与测试为 local。")
PROD = os.environ["ZFXX_ENV"].strip().lower() == "production"
DATA = Path(os.getenv("ZFXX_DATA_DIR", Path.home() / ".zfxx")).resolve()
DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
URL = os.getenv("ZFXX_DATABASE_URL") or f"sqlite:///{(DATA / 'zfxx.db').as_posix()}"
if PROD and not URL.startswith("postgresql+psycopg://"):
    raise RuntimeError("生产环境需要 PostgreSQL。")
engine = create_engine(URL, pool_pre_ping=True, hide_parameters=True, **(
    {"connect_args": {"timeout": 30}, "poolclass": NullPool} if URL.startswith("sqlite") else {}
))
SQLITE = engine.dialect.name == "sqlite"
if SQLITE:
    @event.listens_for(engine, "connect")
    def sqlite_options(conn, record):
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")

key = os.getenv("ZFXX_MASTER_KEY")
if not key:
    if PROD:
        raise RuntimeError("生产环境需要注入 ZFXX_MASTER_KEY。")
    path = DATA / "master.key"
    if not path.exists():
        # Publish only a fully written key even when multiple workers start together.
        with tempfile.NamedTemporaryFile(dir=DATA,delete=False) as output:
            output.write(Fernet.generate_key())
            temp_path=Path(output.name)
        try:
            os.link(temp_path,path)
        except FileExistsError:
            pass
        finally:
            temp_path.unlink()
    key = path.read_bytes().strip()
cipher = Fernet(key)
meta = MetaData()

def pk():
    return Column("id", String(64), primary_key=True)

def fk(name, table="members", nullable=False):
    return Column(name, String(64), ForeignKey(f"{table}.id"), nullable=nullable)

def col(name, kind=Text, **kwargs):
    return Column(name, kind, nullable=False, **kwargs)

members = Table("members", meta, pk(), col("phone", String(32), unique=True), col("name"),
    col("role"), col("permissions"), col("active", Boolean), col("qualified", Boolean),
    col("points", Integer), col("agreement_version"), col("agreement_hash"),
    col("cycle_start", Integer), col("cycle_end", Integer), col("renewal_ready", Boolean),
    col("representative", Boolean), col("organization"), col("mfa", LargeBinary),
    col("totp_step", Integer), Column("openid", String(128), unique=True),
    CheckConstraint("points >= 0"))
otps = Table("login_otps", meta, fk("member_id"), col("digest"), col("expires", Integer),
    col("attempts", Integer), UniqueConstraint("member_id"))
phone_challenges = Table("phone_login_challenges", meta, pk(),
    Column("member_id", String(64), ForeignKey("login_otps.member_id", ondelete="CASCADE"),
           nullable=False, unique=True),
    col("phone_hash"), col("agreement_version"), col("agreement_hash"),
    col("channel"), col("sent", Boolean))
phone_decoys = Table("phone_login_decoys", meta, pk(), col("phone_hash",String(64),unique=True),
    col("expires",Integer), col("attempts",Integer), col("channel"))
sessions = Table("auth_sessions", meta, pk(), fk("member_id"), col("expires", Integer),
    col("mfa", Boolean), col("agreement_hash"))
devices=Table("session_devices",meta,pk(),Column("session_id",String(64),
    ForeignKey("auth_sessions.id",ondelete="CASCADE"),nullable=False,unique=True),
    col("label"),col("created",Integer))
bindings=Table("wechat_member_bindings",meta,pk(),fk("member_id"),col("appid",String(128)),
    col("identity_hash",String(64),unique=True),col("created",Integer),UniqueConstraint("member_id"))
proofs=Table("wechat_session_proofs",meta,Column("session_id",String(64),
    ForeignKey("auth_sessions.id",ondelete="CASCADE"),primary_key=True),
    fk("binding_id","wechat_member_bindings"),col("anchor_hash"),col("channel"))
phone_proofs = Table("phone_session_proofs", meta,
    Column("session_id", String(64), ForeignKey("auth_sessions.id", ondelete="CASCADE"), primary_key=True),
    col("phone_hash"))
codes_used=Table("wechat_code_replays",meta,pk(),col("expires",Integer))
transfers=Table("wechat_device_requests",meta,pk(),col("display_hash",String(64),unique=True),
    col("proof_hash"),col("channel"),col("label"),col("agreement_version"),col("agreement_hash"),
    col("appid"),col("created",Integer),col("expires",Integer),col("status"),
    Column("member_id",String(64),ForeignKey("members.id")),
    Column("binding_id",String(64),ForeignKey("wechat_member_bindings.id")),
    Column("source_session",String(64)),col("mfa",Boolean))
inspections=Table("wechat_device_inspections",meta,Column("request_id",String(64),
    ForeignKey("wechat_device_requests.id",ondelete="CASCADE"),nullable=False),
    Column("session_id",String(64),ForeignKey("auth_sessions.id",ondelete="CASCADE"),nullable=False),
    UniqueConstraint("request_id","session_id"))
consents = Table("member_consents", meta, pk(), fk("member_id"), col("version"),
    col("digest"), col("method"), col("created", Integer), col("auth_ref"))
legal_versions = Table("legal_versions", meta, col("version",String(100),primary_key=True),
    col("digest"),col("body"),col("privacy"),col("created",Integer))
legal_digests=Table("legal_document_digests",meta,
    Column("version",String(100),ForeignKey("legal_versions.version"),primary_key=True),
    col("body_hash"),col("privacy_hash"))
assets = Table("assets", meta, pk(), fk("owner"), col("title"), col("summary"), col("kind"),
    col("content"), col("fingerprint", String(64)), col("created", Integer),
    col("status"), col("source"), col("rights_holder"), col("contact"), col("audience"),
    col("expires", Integer), col("enterprise", Boolean), col("organization"),
    fk("representative", nullable=True), col("rep_confirmed", Integer), col("review_notes"),
    col("auth_version"), col("revision", Integer), col("filename"), col("original", LargeBinary))
audiences = Table("asset_grants", meta, fk("asset_id", "assets"), fk("member_id"),
    UniqueConstraint("asset_id","member_id"))
returns=Table("asset_review_returns",meta,fk("asset_id","assets"),col("revision",Integer),
    col("reason"),fk("reviewer"),col("created",Integer),UniqueConstraint("asset_id","revision"))
attachment_parts=Table("asset_attachment_parts",meta,fk("asset_id","assets"),
    col("description_length",Integer),UniqueConstraint("asset_id"))
designations = Table("enterprise_designations", meta, fk("asset_id","assets"), fk("member_id"),
    UniqueConstraint("asset_id","member_id"))
rewards = Table("content_rewards", meta, col("fingerprint", String(64), primary_key=True),
    fk("asset_id","assets"))
ledger = Table("point_entries", meta, pk(), fk("member_id"), col("delta", Integer),
    col("reason"), col("created", Integer), col("reference", String(200), unique=True))
unlocks = Table("version_unlocks", meta, fk("member_id"), fk("asset_id","assets"),
    col("revision", Integer), UniqueConstraint("member_id","asset_id","revision"))
answers = Table("answers", meta, pk(), fk("member_id"), col("request_id",String(120)),
    col("question_hash"), col("answer"), col("sources"), col("charged",Integer),
    UniqueConstraint("member_id","request_id"))
grants = Table("manual_grants", meta, pk(), fk("member_id"), col("amount", Integer),
    col("reason"), fk("creator"), fk("approver", nullable=True), col("created", Integer),
    col("status"))
grant_requests=Table("manual_grant_requests",meta,pk(),fk("grant_id","manual_grants"),
    col("payload_hash"))
model = Table("model_config", meta, pk(), col("provider"), col("base"), col("name"),
    col("secret", LargeBinary), col("version",Integer), col("updated",Integer))
tickets = Table("model_tests", meta, pk(), fk("creator"), col("provider"), col("base"),
    col("name"), col("secret", LargeBinary), col("version",Integer), col("expires",Integer),
    col("change_type"))
audit = Table("audit_events", meta, pk(), col("actor"), col("action"), col("subject"),
    col("detail"), col("created", Integer))
limits = Table("attempt_buckets", meta, pk(), col("count",Integer), col("until",Integer))

def uid():
    return secrets.token_hex(16)

def now():
    return int(time.time())

def stamp_text():
    """Beijing time for marks that people read."""
    return datetime.fromtimestamp(now(), timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")

def three_years(start):
    date = datetime.fromtimestamp(start, timezone.utc)
    try:
        return int(date.replace(year=date.year + 3).timestamp())
    except ValueError:
        return int(date.replace(year=date.year + 3, day=28).timestamp())

@contextmanager
def transaction():
    with engine.connect() as conn:
        if SQLITE:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            conn.begin()
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise

def one(conn, stmt):
    return conn.execute(stmt).mappings().first()

def insert_once(conn, tbl, values, keys):
    stmt = (sqlite_insert if SQLITE else pg_insert)(tbl).values(**values)
    attempt=stmt.on_conflict_do_nothing(index_elements=keys).returning(tbl.c[keys[0]])
    return conn.execute(attempt).scalar_one_or_none() is not None

def audit_event(c, actor, action, subject="", detail=""):
    event_id=uid()
    c.execute(audit.insert().values(id=event_id,actor=actor,action=action,subject=subject,
                                    detail=detail,created=now()))
    return event_id

def init():
    from . import feedback  # register the contribution feedback tables for CLI bootstrap
    # Schema creation is also safe at simultaneous first boot in PostgreSQL.
    with transaction() as c:
        if not SQLITE:
            c.exec_driver_sql("SELECT pg_advisory_xact_lock(835761204)")
        meta.create_all(c)
        insert_once(c, model, dict(id="current", provider="", base="", name="", secret=b"",
                    version=0,updated=0), ["id"])

def current_member(c, member_id, lock=False):
    stmt = select(members).where(members.c.id==member_id)
    return one(c,stmt.with_for_update() if lock else stmt)

