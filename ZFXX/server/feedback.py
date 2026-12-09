"""Approved peer ratings, private bookmarks and independent use confirmations."""
import hashlib
import json
import re
import unicodedata
from datetime import date

from fastapi import APIRouter, Request
from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, Table, UniqueConstraint
from sqlalchemy import cast, delete, func, select, update

from . import db as d
from .auth import clean, fail, member
from .library import SUMMARY, accessible, pack, unlocked_for, visible

router = APIRouter(prefix="/api")
ratings = Table("asset_ratings", d.meta,
    Column("asset_id", String(64), ForeignKey("assets.id"), primary_key=True),
    d.col("product"), d.col("version"), d.col("scenario"), d.col("period", String(7)),
    d.col("score", Integer), d.col("would_choose", Boolean), d.col("organization_key"),
    d.col("group_key", String(64), index=True), d.col("duplicate_key", String(64)))
claims = Table("published_rating_keys", d.meta,
    d.col("duplicate_key", String(64), primary_key=True), d.fk("asset_id", "assets"))
favorites = Table("member_favorites", d.meta, d.fk("member_id"), d.fk("asset_id", "assets"),
    d.col("created", Integer), UniqueConstraint("member_id", "asset_id"))
feedback = Table("member_asset_feedback", d.meta, d.fk("member_id"), d.fk("asset_id", "assets"),
    d.col("kind", String(12)), d.col("organization_key"), d.col("created", Integer),
    UniqueConstraint("member_id", "asset_id", "kind"))


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())


def digest(*fields):
    encoded = json.dumps([normalized(x) for x in fields], ensure_ascii=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def store_rating(c, m, asset_id, kind, raw):
    if kind != "评价":
        return
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            fail(422, "请填写结构化评价。")
    if not isinstance(raw, dict):
        fail(422, "请填写产品、版本、场景、使用月份、评分和再选意愿。")
    product = clean(raw.get("product"), 120, "供应商或产品名")
    version = clean(raw.get("version"), 80, "型号或版本")
    scenario = clean(raw.get("scenario"), 150, "使用场景")
    period = clean(raw.get("period"), 7, "实际使用月份")
    if not re.fullmatch(r"[1-9]\d{3}-(0[1-9]|1[0-2])", period) or period > date.today().strftime("%Y-%m"):
        fail(422, "请提供已实际使用的月份，格式为 YYYY-MM。")
    score, choice = raw.get("score"), raw.get("wouldChoose")
    if type(score) is not int or not 1 <= score <= 5 or type(choice) is not bool:
        fail(422, "请选 1 至 5 星并确认再选意愿。")
    # For enterprise-owned work the association-verified representative determines the organization.
    organization = c.scalar(select(d.assets.c.organization).where(d.assets.c.id == asset_id))
    org = normalized(organization or m.organization)
    # Personal submissions remain eligible for review but cannot count as a verified enterprise.
    subject = "org:" + org if org else "member:" + m.id
    duplicate = digest("rating", subject, product, version, period)
    c.execute(ratings.insert().values(asset_id=asset_id, product=product, version=version,
        scenario=scenario, period=period, score=score, would_choose=choice, organization_key=org,
        group_key=digest(product, version, scenario, period), duplicate_key=duplicate))
    c.execute(update(d.assets).where(d.assets.c.id == asset_id).values(fingerprint=duplicate))


def rating_fields(c, asset_id):
    row = d.one(c, select(ratings).where(ratings.c.asset_id == asset_id))
    if row is None:
        return None
    return dict(product=row.product, version=row.version, scenario=row.scenario,
                period=row.period, score=row.score, wouldChoose=row.would_choose)


def publish_rating(c, a):
    row = d.one(c, select(ratings).where(ratings.c.asset_id == a.id))
    if row is None:
        return
    values = dict(duplicate_key=row.duplicate_key, asset_id=a.id)
    if d.insert_once(c, claims, values, ["duplicate_key"]):
        return
    prior = d.one(c, select(claims).where(claims.c.duplicate_key == row.duplicate_key).with_for_update())
    if prior.asset_id == a.id:
        return
    status = c.scalar(select(d.assets.c.status).where(d.assets.c.id == prior.asset_id))
    if status == "published":
        fail(409, "同一主体在此产品版本和月份已有已发布评价。请先处理原评价。")
    c.execute(update(claims).where(claims.c.duplicate_key == row.duplicate_key).values(asset_id=a.id))


def directory_member(c, req):
    m = member(c, req)
    if m.cycle_end <= d.now():
        fail(403, "请先完成本周期续期。")
    return m


@router.get("/ratings")
def summary(assetId: str, req: Request):
    with d.engine.connect() as c:
        m = directory_member(c, req)
        source = ratings.join(d.assets, d.assets.c.id == ratings.c.asset_id)
        ref = d.one(c, select(ratings).select_from(source).where(d.assets.c.id == assetId, visible(m)))
        if not ref:
            fail(404, "暂无可用的结构化评价汇总。")
        # Give each independently verified enterprise one vote within the authorized cohort.
        org_votes = select(
            func.avg(ratings.c.score).label("score"),
            func.avg(cast(ratings.c.would_choose, Integer)).label("choice")
        ).select_from(source).where(visible(m), ratings.c.group_key == ref.group_key,
            ratings.c.organization_key != "").group_by(ratings.c.organization_key).subquery()
        count, mean, choice = c.execute(select(func.count(), func.avg(org_votes.c.score),
                                               func.avg(org_votes.c.choice)).select_from(org_votes)).one()
        return dict(product=ref.product, version=ref.version, scenario=ref.scenario, period=ref.period,
                    sampleCount=count, mean=round(float(mean), 1) if count >= 3 else None,
                    wouldChoosePercent=round(100*float(choice)) if count >= 3 else None)


@router.post("/assets/{asset_id}/favorite")
def set_favorite(asset_id: str, body: dict, req: Request):
    saved = body.get("saved")
    if type(saved) is not bool:
        fail(422, "请选择收藏或取消收藏。")
    with d.transaction() as c:
        m = directory_member(c, req)
        if saved:
            allowed = c.scalar(select(d.assets.c.id).where(d.assets.c.id == asset_id, visible(m)).with_for_update())
            if not allowed:
                fail(404, "找不到已获授权的此项成果。")
            d.insert_once(c, favorites, dict(member_id=m.id, asset_id=asset_id, created=d.now()), ["member_id","asset_id"])
        else:
            c.execute(delete(favorites).where(favorites.c.member_id == m.id, favorites.c.asset_id == asset_id))
        return {"saved": saved}


@router.get("/favorites")
def get_favorites(req: Request):
    with d.engine.connect() as c:
        m = directory_member(c, req)
        source = d.assets.join(favorites, d.assets.c.id == favorites.c.asset_id)
        rows = c.execute(select(*SUMMARY,unlocked_for(m)).select_from(source).where(favorites.c.member_id == m.id,
            visible(m)).order_by(favorites.c.created.desc())).mappings()
        return {"items": [dict(**pack(r),unlocked=r.unlocked) for r in rows]}


@router.post("/assets/{asset_id}/feedback")
def record_feedback(asset_id: str, body: dict, req: Request):
    kind = body.get("kind")
    if kind not in ("helpful", "applied"):
        fail(422, "请选择有帮助或已实际应用。")
    with d.transaction() as c:
        m = member(c, req, qualified=True)
        a = accessible(c, m, asset_id, lock=True)
        owner = d.current_member(c, a.owner)
        org = normalized(m.organization)
        owner_org = normalized(a.organization or owner.organization)
        if a.owner == m.id or not org or not owner_org or org in (owner_org, normalized(owner.organization)):
            fail(403, "独立反馈仅供协会已确认所属企业的其他企业会员提交。")
        unlocked = c.scalar(select(d.unlocks.c.asset_id).where(d.unlocks.c.member_id == m.id,
            d.unlocks.c.asset_id == a.id, d.unlocks.c.revision == a.revision))
        if not unlocked:
            fail(403, "请先阅读此版本，再确认使用反馈。")
        created = d.insert_once(c, feedback, dict(member_id=m.id, asset_id=a.id, kind=kind,
            organization_key=org, created=d.now()), ["member_id", "asset_id", "kind"])
        if created:
            d.audit_event(c, m.id, "confirm-" + kind, a.id)
        return {"recorded": True, "kind": kind}


@router.get("/feedback/mine")
def own_feedback(req: Request):
    with d.engine.connect() as c:
        m = directory_member(c, req)
        rows = c.execute(select(d.assets.c.id, d.assets.c.title).where(d.assets.c.owner == m.id,
            visible(m)).order_by(d.assets.c.created.desc())).mappings().all()
        if not rows:
            return {"items": []}
        totals = c.execute(select(feedback.c.asset_id, feedback.c.kind,
            func.count(func.distinct(feedback.c.member_id)).label("members"),
            func.count(func.distinct(feedback.c.organization_key)).label("orgs"))
            .where(feedback.c.asset_id.in_([r.id for r in rows]))
            .group_by(feedback.c.asset_id, feedback.c.kind)).mappings()
        counts = {(r.asset_id, r.kind): r.members if r.kind == "helpful" else r.orgs for r in totals}
        return {"items": [dict(id=r.id, title=r.title, helpful=counts.get((r.id,"helpful"),0),
                              applied=counts.get((r.id,"applied"),0)) for r in rows]}
