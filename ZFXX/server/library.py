"""Contribution ownership, audience checks and versioned online access."""
import hashlib
import json
import re
import unicodedata

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import and_, delete, exists, func, or_, select, update

from . import content, db as d
from .auth import clean, fail, limit, member, points, public_member

router=APIRouter(prefix="/api")
RATES={"资料":10,"经验":10,"评价":5,"技术":30,"专利":30}
SUMMARY=[d.assets.c.id,d.assets.c.title,d.assets.c.summary,d.assets.c.kind,d.assets.c.status,
         d.assets.c.owner,d.assets.c.created,d.assets.c.expires,d.assets.c.revision]
MAX_BYTES=content.MAX_BYTES

def visible(m):
    allowed=exists(select(d.audiences.c.asset_id).where(d.audiences.c.asset_id==d.assets.c.id,
                                                       d.audiences.c.member_id==m.id))
    return and_(d.assets.c.status=="published",d.assets.c.expires>d.now(),
                or_(d.assets.c.audience=="members",allowed,d.assets.c.owner==m.id))

def asset(c,asset_id,lock=False):
    stmt=select(d.assets).where(d.assets.c.id==asset_id)
    a=d.one(c,stmt.with_for_update() if lock else stmt)
    if not a:
        fail(404,"找不到这项贡献。")
    return a

def accessible(c,m,asset_id,lock=False):
    stmt=select(d.assets).where(d.assets.c.id==asset_id,visible(m))
    a=d.one(c,stmt.with_for_update() if lock else stmt)
    if not a or not public_member(m)["qualified"]:
        fail(403,"当前没有这项内容的有效授权。")
    return a

def pack(a):
    return dict(id=a.id,title=a.title,summary=a.summary,type=a.kind,status=a.status,
                expiresAt=a.expires,revision=a.revision)

def unlocked_for(m):
    return exists(select(d.unlocks.c.asset_id).where(d.unlocks.c.member_id==m.id,
        d.unlocks.c.asset_id==d.assets.c.id,d.unlocks.c.revision==d.assets.c.revision)).label("unlocked")

def check_revision(body,a,required=True):
    if required or "revision" in body:
        if type(body.get("revision")) is not int or body["revision"]!=a.revision:
            fail(409,"稿件版本已变化，请刷新后重新核对。")

def reason_column():
    current=select(d.returns.c.reason).where(d.returns.c.asset_id==d.assets.c.id,
             d.returns.c.revision==d.assets.c.revision).scalar_subquery()
    # Previous releases recorded the optional reviewer explanation in the audit trail.
    legacy=select(d.audit.c.detail).where(d.audit.c.action=="rejected",d.audit.c.subject==d.assets.c.id
             ).order_by(d.audit.c.created.desc(),d.audit.c.id.desc()).limit(1).scalar_subquery()
    return func.coalesce(current,legacy,"").label("return_reason")

def ids(value):
    if isinstance(value,str):
        try:
            value=json.loads(value or "[]")
        except ValueError:
            fail(422,"委员名单格式错误。")
    if not isinstance(value,list) or len(value)>200 or not all(
        isinstance(n,str) and 0<len(n)<=64 for n in value):
        fail(422,"委员名单格式错误。")
    return sorted(set(value))

PENDING_LIMIT=30

def throttle(m):
    # Parsing and OCR are the costly steps, so count the request before they start.
    limit("submit:"+m.id,60,3600)

def store(c,m,body,text,filename="",data=b"",source_text="",existing=None):
    if body.get("consent") is not True:
        fail(403,"请确认提交权属及 AI 审核、共享用途。")
    if not existing and c.scalar(select(func.count()).select_from(d.assets).where(
            d.assets.c.owner==m.id,d.assets.c.status=="pending"))>=PENDING_LIMIT:
        fail(429,f"待审核的投稿已达 {PENDING_LIMIT} 份，请等审核后再提交。")
    title=clean(body.get("title"),180,"标题")
    summary=clean(body.get("summary"),2000,"摘要")
    kind=body.get("type")
    if not isinstance(kind,str) or kind not in RATES:
        fail(422,"请选择有效的贡献类型。")
    text=clean(text,600000,"正文")
    source=clean(body.get("source",""),300,"来源",False)
    holder=clean(body.get("rightsHolder",""),180,"权利主体",False) or m.name
    contact=clean(body.get("contact",""),300,"对接方式",False)
    enterprise=body.get("enterprise",False)
    if not isinstance(enterprise,bool):
        fail(422,"企业成果标记格式错误。")
    if existing and existing.enterprise and not enterprise:
        fail(422,"企业成果重提仍须企业代表重新确认。")
    selected=ids(body.get("memberIds",[]))
    designated=ids(body.get("designatedIds",[]))
    audience=body.get("audience","members")
    if audience not in ("members","selected") or (audience=="selected" and not selected):
        fail(422,"请指定共享受众。")
    stamp=d.now()
    try:
        expires=int(body.get("expiresAt") or d.three_years(stamp))
    except (TypeError,ValueError,OverflowError):
        fail(422,"授权截止日期格式错误。")
    if not stamp<expires<=d.three_years(stamp)+86400:
        fail(422,"授权期限须在未来三年内。")
    rep=None
    org=""
    if enterprise:
        rep=body.get("representativeId")
        r=d.current_member(c,rep) if isinstance(rep,str) else None
        if not r or not r.representative or not r.active or r.agreement_hash!=m.agreement_hash or not r.organization:
            fail(422,"企业成果须指定协会已核验的签约企业代表。")
        if m.id not in designated:
            fail(422,"指定委员须包含本次实名提交人。")
        org=r.organization
        if existing and existing.enterprise and existing.organization!=org:
            fail(422,"重提时须使用同一权属企业的已核验代表。")
    if selected or designated:
        eligible=set(c.scalars(select(d.members.c.id).where(d.members.c.id.in_(set(selected+designated)),
                          d.members.c.active.is_(True),d.members.c.agreement_hash==m.agreement_hash)))
        if set(selected+designated)-eligible:
            fail(422,"受众或指定委员中包含未签约成员。")
    asset_id=existing.id if existing else d.uid()
    normalized=re.sub(r"\s+","",unicodedata.normalize("NFKC",source_text or text)).encode()
    fingerprint=hashlib.sha256(data if source_text.startswith("图片资料（未识别到") else normalized).hexdigest()
    values=dict(title=title,summary=summary,kind=kind,content=text,fingerprint=fingerprint,expires=expires,
        status="awaiting_representative" if enterprise else "pending",source=source,rights_holder=holder,
        contact=contact,audience=audience,enterprise=enterprise,organization=org,representative=rep,
        rep_confirmed=0,review_notes="",auth_version=m.agreement_version,revision=existing.revision+1 if existing else 1,
        filename=filename,original=data)
    from .feedback import ratings,store_rating
    if existing:
        c.execute(update(d.assets).where(d.assets.c.id==asset_id).values(**values))
        for table in (d.audiences,d.designations,d.attachment_parts,ratings):
            c.execute(delete(table).where(table.c.asset_id==asset_id))
    else:
        c.execute(d.assets.insert().values(id=asset_id,owner=m.id,created=stamp,**values))
    if data:
        length=len(text)-len(source_text)
        c.execute(d.attachment_parts.insert().values(asset_id=asset_id,description_length=max(0,length-2)))
    for table,member_ids in [(d.audiences,selected),(d.designations,designated)]:
        if member_ids:
            c.execute(table.insert(),[dict(asset_id=asset_id,member_id=value) for value in member_ids])
    store_rating(c,m,asset_id,kind,body.get("rating"))
    d.audit_event(c,m.id,"resubmit-and-consent" if existing else "submit-and-consent",asset_id,
                  f"{m.agreement_version} / v{values['revision']}")
    return {"id":asset_id,"revision":values["revision"],"status":values["status"]}

@router.get("/assets")
def search(req:Request,q:str=""):
    q=clean(q,200,"搜索词",False)
    with d.engine.connect() as c:
        m=member(c,req)
        if not m.cycle_end>d.now():
            return {"items":[]}
        stmt=select(*SUMMARY,unlocked_for(m)).where(visible(m))
        if q:
            matches=[d.assets.c.title.contains(q,autoescape=True),d.assets.c.summary.contains(q,autoescape=True)]
            if public_member(m)["qualified"]:
                # Matching locked text would reveal it without the unlock charge.
                readable=or_(d.assets.c.owner==m.id,unlocked_for(m).element)
                matches.append(and_(readable,d.assets.c.content.contains(q,autoescape=True)))
            stmt=stmt.where(or_(*matches))
        rows=c.execute(stmt.order_by(d.assets.c.created.desc()).limit(200)).mappings()
        return {"items":[dict(**pack(a),unlocked=a.unlocked) for a in rows]}

@router.get("/assets/mine")
def mine(req:Request):
    with d.engine.connect() as c:
        m=member(c,req)
        rows=c.execute(select(*SUMMARY,reason_column()).where(d.assets.c.owner==m.id)
                            .order_by(d.assets.c.created.desc())).mappings()
        return {"items":[dict(**pack(a),reviewReason=a.return_reason if a.status=="rejected" else "") for a in rows]}

def returned_asset(c,m,asset_id,lock=False):
    a=asset(c,asset_id,lock)
    if a.owner!=m.id:
        fail(403,"仅实名提交人可查看或修改本人的退回原稿。")
    if a.status!="rejected":
        fail(409,"仅已退回且尚未重提的稿件可修改。")
    return a

def editable_fields(c,a):
    from .feedback import rating_fields
    text,attachment=a.content,""
    if a.original:
        n=c.scalar(select(d.attachment_parts.c.description_length).where(d.attachment_parts.c.asset_id==a.id))
        if n is not None:
            text=a.content[:n]
            attachment=a.content[n+2:] if n else a.content
        else:
            # Earlier uploads stored description and extracted text together. Keep every
            # character if the original parser is unavailable or its output changed.
            try:
                original=content.extract(a.original,a.filename)
            except Exception:
                original=""
            if original and (a.content==original or a.content.endswith("\n\n"+original)):
                text=a.content[:-len(original)].rstrip()
                attachment=original
            else:
                text,attachment="",a.content
    return dict(**pack(a),content=text,filename=a.filename,hasAttachment=bool(a.original),attachmentText=attachment,
                reviewReason=c.scalar(select(reason_column()).select_from(d.assets).where(d.assets.c.id==a.id)) or "",
                source=a.source,rightsHolder=a.rights_holder,contact=a.contact,audience=a.audience,
                enterprise=a.enterprise,representativeId=a.representative or "",rating=rating_fields(c,a.id),
                memberIds=list(c.scalars(select(d.audiences.c.member_id).where(d.audiences.c.asset_id==a.id))),
                designatedIds=list(c.scalars(select(d.designations.c.member_id).where(d.designations.c.asset_id==a.id))))

@router.get("/assets/{asset_id}/edit")
def read_returned(asset_id:str,req:Request):
    with d.engine.connect() as c:
        a=returned_asset(c,member(c,req),asset_id)
        return dict(**editable_fields(c,a),pages=pages(a))

@router.get("/assets/{asset_id}/edit/pages/{page}")
def preview_returned(asset_id:str,page:int,req:Request):
    with d.engine.connect() as c:
        m=member(c,req)
        return page_image(returned_asset(c,m,asset_id),page,m)

def resubmit(asset_id,req,body,replacement=None):
    with d.transaction() as c:
        m=member(c,req)
        a=returned_asset(c,m,asset_id,True)
        check_revision(body,a)
        if body.get("consent") is not True:
            fail(403,"修改后须重新确认本次完整稿件的权属及使用授权。")
        fields=editable_fields(c,a)
        source_text=fields.pop("attachmentText")
        fields.update(body)
        filename,data=a.filename,a.original
        if replacement:
            filename,data,source_text=replacement
        if data:
            description=clean(fields.get("content",""),180000,"补充说明",False)
            text=description+"\n\n"+source_text if description else source_text
        else:
            text=fields.get("content")
        return store(c,m,fields,text,filename,data,source_text,existing=a)

@router.post("/assets/{asset_id}/resubmit")
def revise(asset_id:str,body:dict,req:Request):
    return resubmit(asset_id,req,body)

@router.post("/assets/{asset_id}/resubmit/upload")
def revise_file(asset_id:str,req:Request,file:UploadFile=File(...),metadata:str=Form(...),filename:str=Form("")):
    try:
        fields=json.loads(metadata)
    except ValueError:
        fail(422,"修改字段格式无效。")
    if not isinstance(fields,dict):
        fail(422,"修改字段格式无效。")
    with d.engine.connect() as c:
        author=member(c,req)
        a=returned_asset(c,author,asset_id)
        check_revision(fields,a)
        throttle(author)
        if fields.get("consent") is not True:
            fail(403,"请重新确认修改稿及新附件的使用授权。")
    return resubmit(asset_id,req,fields,parse_upload(file,filename))

@router.get("/assets/confirmations")
def confirmations(req:Request):
    from .feedback import rating_fields
    with d.engine.connect() as c:
        m=member(c,req)
        rows=c.execute(select(*SUMMARY,d.assets.c.organization,d.assets.c.audience,
            d.assets.c.rights_holder,d.assets.c.source,d.assets.c.content,d.assets.c.owner.label("owner_id"),
            d.members.c.name.label("submitter")).join(d.members,d.members.c.id==d.assets.c.owner).where(
            d.assets.c.representative==m.id,d.assets.c.status=="awaiting_representative")).mappings()
        return {"items":[dict(**pack(a),organization=a.organization,source=a.source,ownerId=a.owner_id,submitter=a.submitter,
                rightsHolder=a.rights_holder,audience=a.audience,content=a.content,rating=rating_fields(c,a.id),
                memberIds=list(c.scalars(select(d.audiences.c.member_id).where(d.audiences.c.asset_id==a.id))),
                designatedIds=list(c.scalars(select(d.designations.c.member_id).where(
                                      d.designations.c.asset_id==a.id)))) for a in rows]}

@router.post("/assets/{asset_id}/confirm")
def confirm(asset_id:str,body:dict,req:Request):
    with d.transaction() as c:
        m=member(c,req)
        a=asset(c,asset_id,True)
        check_revision(body,a,required=a.revision>1)
        if not m.representative or m.organization!=a.organization or a.representative!=m.id:
            fail(403,"仅登记的企业授权代表可确认该成果。")
        if a.status!="awaiting_representative" or body.get("confirmed") is not True:
            fail(409,"成果状态或代表确认无效。")
        c.execute(update(d.assets).where(d.assets.c.id==a.id).values(status="pending",rep_confirmed=d.now()))
        d.audit_event(c,m.id,"confirm-enterprise-rights",a.id,a.organization)
        return {"status":"pending"}

@router.post("/assets")
def submit(body:dict,req:Request):
    with d.engine.connect() as c:
        throttle(member(c,req))
    with d.transaction() as c:
        return store(c,member(c,req),body,body.get("content"))

@router.post("/assets/upload")
def upload(req:Request,file:UploadFile=File(...),title:str=Form(...),summary:str=Form(...),
           type:str=Form(...),consent:bool=Form(False),source:str=Form(""),rightsHolder:str=Form(""),
           contact:str=Form(""),audience:str=Form("members"),memberIds:str=Form("[]"),
           enterprise:bool=Form(False),representativeId:str=Form(""),designatedIds:str=Form("[]"),
           expiresAt:str=Form(""),filename:str=Form(""),contentText:str=Form("",alias="content"),rating:str=Form("")):
    body=locals().copy()
    with d.engine.connect() as c:
        uploader=member(c,req)
    if not consent:
        fail(403,"请确认文件权属及 AI 审核、共享用途。")
    throttle(uploader)
    filename,data,source_text=parse_upload(file,filename)
    description=clean(contentText,180000,"补充说明",False)
    text=description+"\n\n"+source_text if description else source_text
    with d.transaction() as c:
        return store(c,member(c,req),body,text,filename,data,source_text)

def parse_upload(file,filename):
    data=file.file.read(MAX_BYTES+1)
    if not data:
        fail(422,"文件为空（0 字节），请选择已保存的文件。")
    if len(data)>MAX_BYTES:
        fail(413,"文件超过 10 MiB（10,485,760 字节），请压缩或拆分后提交。")
    filename=clean(filename or file.filename or "",255,"文件名").replace("\\","/").rsplit("/",1)[-1]
    # Parsing is local. The authorized representative must confirm before model review.
    try:
        source_text=content.extract(data,filename)
    except content.FileProblem as exc:
        fail(422,str(exc))
    except content.Busy:
        raise
    except Exception:
        fail(422,"无法读取文件，请检查格式、清晰度及文字识别服务。")
    return filename,data,source_text

@router.post("/assets/{asset_id}/withdraw")
def withdraw(asset_id:str,req:Request):
    with d.transaction() as c:
        m=member(c,req)
        a=asset(c,asset_id,True)
        if m.id not in (a.owner,a.representative) and "review" not in m.permissions.split():
            fail(403,"仅提交人、授权代表或审核员可撤回。")
        c.execute(update(d.assets).where(d.assets.c.id==a.id).values(status="withdrawn"))
        d.audit_event(c,m.id,"withdraw",a.id)
        return {"status":"withdrawn"}

def pages(a):
    return content.page_count(a.content, a.original or None, a.filename)

def page_image(a,page,m):
    if not 1<=page<=pages(a):
        fail(404,"页码超出范围。")
    data=content.render_page(a.content,page,f"{m.name} · 会员 {m.id} · {d.stamp_text()}",a.original or None,a.filename)
    return Response(data,media_type="image/png",headers={"Cache-Control":"private, no-store",
                                                      "X-Content-Type-Options":"nosniff"})

@router.post("/assets/{asset_id}/unlock")
def unlock(asset_id:str,body:dict,req:Request):
    with d.transaction() as c:
        m=member(c,req,qualified=True,lock=True)
        a=accessible(c,m,asset_id,True)
        check_revision(body,a,required=False)
        if body.get("confirmed") is not True:
            fail(422,"请确认本次首次解锁 2 积分。")
        charge=d.insert_once(c,d.unlocks,dict(member_id=m.id,asset_id=a.id,revision=a.revision),
                             ["member_id","asset_id","revision"])
        if charge:
            points(c,m.id,-2,"首次解锁："+a.title,f"unlock:{m.id}:{a.id}:{a.revision}")
        return {"pages":pages(a),"charged":2 if charge else 0}

@router.get("/assets/{asset_id}/access")
def read_price(asset_id:str,req:Request):
    with d.engine.connect() as c:
        m=member(c,req,qualified=True)
        row=d.one(c,select(d.assets.c.id,d.assets.c.revision,unlocked_for(m)).where(d.assets.c.id==asset_id,visible(m)))
        if not row:
            fail(403,"当前没有这项内容的有效授权。")
        return dict(id=row.id,revision=row.revision,unlocked=row.unlocked,price=0 if row.unlocked else 2)

@router.get("/assets/{asset_id}/pages/{page}")
def read(asset_id:str,page:int,req:Request):
    with d.engine.connect() as c:
        m=member(c,req,qualified=True)
        a=accessible(c,m,asset_id)
        if not d.one(c,select(d.unlocks).where(d.unlocks.c.member_id==m.id,
                     d.unlocks.c.asset_id==a.id,d.unlocks.c.revision==a.revision)):
            fail(403,"请先确认并解锁当前版本。")
        return page_image(a,page,m)

@router.get("/assets/{asset_id}/contact")
def contact_info(asset_id:str,req:Request):
    with d.engine.connect() as c:
        m=member(c,req,qualified=True)
        a=accessible(c,m,asset_id)
        if a.kind not in {"技术","专利"}:
            fail(404,"该类型没有技术对接方式。")
        return {"contact":a.contact or "尚未登记对接方式，请联系协会。","charged":0}

