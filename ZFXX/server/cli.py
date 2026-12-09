"""Association-only provisioning console. Run from the project directory."""
import argparse
import csv
import json

import pyotp
from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from . import db as d
from .auth import PERMISSIONS, chief_phone, clean, phone_number

def parser():
    p=argparse.ArgumentParser(prog="python -m server.cli",description="浙服新享协会运营控制台")
    sub=p.add_subparsers(dest="command",required=True)
    sub.add_parser("init",help="创建空数据库结构")
    batch=sub.add_parser("roster-import",help="校验 UTF-8 CSV 名单，指定 --apply 后整批登记")
    batch.add_argument("--file",required=True)
    batch.add_argument("--apply",action="store_true")
    add=sub.add_parser("member-add",help="登记协会已核验的实名成员")
    add.add_argument("--phone",required=True)
    add.add_argument("--name",required=True)
    add.add_argument("--role",choices=["member","reviewer","admin"],default="member")
    add.add_argument("--permissions",nargs="+",choices=sorted(PERMISSIONS))
    add.add_argument("--organization",default="")
    add.add_argument("--representative",action="store_true")
    for command,help_text in [("renew-ready","确认新周期的名单复核"),
                              ("disable","停用账户并撤销登录"),
                              ("enable","恢复名单准入"),
                              ("rotate-mfa","在核验实名管理员后更换认证器"),
                              ("status","查看成员状态")]:
        s=sub.add_parser(command,help=help_text)
        s.add_argument("--phone",required=True)
    sub.add_parser("purge-expired",help="清理过期登录凭据、测试密文与限流记录")
    return p

def emit_secret(mfa,phone):
    # A protected operator terminal is the enrollment channel.
    print("请在受保护的终端将以下认证器配对凭据本人交付给管理员，仅此次显示。")
    print(pyotp.TOTP(mfa).provisioning_uri(name=phone,issuer_name="ZFXX"))

def import_roster(args,p):
    with open(args.file,encoding="utf-8-sig",newline="") as stream:
        reader=csv.DictReader(stream)
        if not {"name","phone"}<=set(reader.fieldnames or []):
            p.error("名单表头须包含 name,phone，可选 organization,representative。")
        rows=[]
        seen=set()
        for row in reader:
            if len(rows)>=20000:
                p.error("每批最多 20000 人。")
            phone=phone_number(row["phone"])
            if phone in seen:
                p.error(f"第 {reader.line_num} 行手机号在本表重复。")
            seen.add(phone)
            rep=(row.get("representative") or "").strip().lower()
            org=clean(row.get("organization") or "",180,"企业名称",False)
            if rep not in {"","0","false","1","true"} or (rep in {"1","true"} and not org):
                p.error(f"第 {reader.line_num} 行企业代表信息不完整。")
            rows.append((reader.line_num,phone,clean(row["name"],100,"姓名"),org,rep in {"1","true"}))
    added=0
    with d.transaction() as c:
        for line,phone,name,org,rep in rows:
            current=d.one(c,select(d.members).where(d.members.c.phone==phone).with_for_update())
            if current:
                if (current.name,current.organization,current.representative)!=(name,org,rep):
                    p.error(f"第 {line} 行与现有实名记录冲突，整批未写入。")
                continue
            added+=1
            if args.apply:
                mid=d.uid()
                c.execute(d.members.insert().values(id=mid,phone=phone,name=name,role="member",permissions="",
                    active=True,qualified=False,points=0,agreement_version="",agreement_hash="",
                    cycle_start=0,cycle_end=0,renewal_ready=False,representative=rep,organization=org,
                    mfa=b"",totp_step=-1))
                d.audit_event(c,"operator","roster-import",mid)
    print(f"{'已登记' if args.apply else '试运行拟登记'} {added} 人；已有一致记录 {len(rows)-added} 人。")

def main():
    p=parser()
    args=p.parse_args()
    d.init()
    if args.command=="init":
        print("数据库结构已就绪。")
        return
    if args.command=="roster-import":
        import_roster(args,p)
        return
    if args.command=="purge-expired":
        with d.transaction() as c:
            for table,expires in [(d.sessions,d.sessions.c.expires),(d.otps,d.otps.c.expires),
                                   (d.tickets,d.tickets.c.expires),(d.limits,d.limits.c.until),
                                   (d.transfers,d.transfers.c.expires),(d.codes_used,d.codes_used.c.expires)]:
                c.execute(delete(table).where(expires<=d.now()))
        print("已清理过期凭据。")
        return
    phone=phone_number(args.phone)
    output=None
    mfa=None
    with d.transaction() as c:
        if args.command=="member-add":
            perms=set(args.permissions or ({"review"} if args.role=="reviewer" else
                                    PERMISSIONS if args.role=="admin" else set()))
            if args.role=="member" and perms or args.role=="reviewer" and perms!={"review"}:
                p.error("权限与角色不匹配。")
            if phone==chief_phone():
                if args.role!="admin":
                    p.error("该手机号是部署配置指定的总管理员，请使用 --role admin 登记。")
                perms=set(PERMISSIONS)
            organization=clean(args.organization,180,"企业名称",False)
            if args.representative and not organization:
                p.error("企业授权代表须指定已核验的企业名称。")
            name=clean(args.name,100,"实名姓名")
            mfa=pyotp.random_base32() if perms else None
            member_id=d.uid()
            c.execute(d.members.insert().values(id=member_id,phone=phone,name=name,role=args.role,
                permissions=" ".join(sorted(perms)),active=True,qualified=False,points=0,
                agreement_version="",agreement_hash="",cycle_start=0,cycle_end=0,renewal_ready=False,
                representative=args.representative,organization=organization,
                mfa=d.cipher.encrypt(mfa.encode()) if mfa else b"",totp_step=-1))
            d.audit_event(c,"operator","roster-add",member_id," ".join(sorted(perms)))
            output=member_id
        else:
            m=d.one(c,select(d.members).where(d.members.c.phone==phone).with_for_update())
            if not m:
                p.error("名单中没有此成员。")
            if args.command=="status":
                output=json.dumps(dict(id=m.id,name=m.name,role=m.role,active=m.active,
                    signedVersion=m.agreement_version,points=m.points,qualified=m.qualified and m.cycle_end>d.now(),
                    cycleEndsAt=m.cycle_end),ensure_ascii=False)
            elif args.command in {"renew-ready","enable","disable"}:
                from .admin import change_member_status
                change_member_status(c,m,args.command,"operator")
            elif args.command=="rotate-mfa":
                if not m.permissions:
                    p.error("账户没有管理权限。")
                mfa=pyotp.random_base32()
                c.execute(update(d.members).where(d.members.c.id==m.id).values(mfa=d.cipher.encrypt(mfa.encode()),totp_step=-1))
                c.execute(delete(d.sessions).where(d.sessions.c.member_id==m.id))
                c.execute(delete(d.otps).where(d.otps.c.member_id==m.id))
                d.audit_event(c,"operator",args.command,m.id)
    if output:
        print(output)
    if mfa:
        emit_secret(mfa,phone)

if __name__=="__main__":
    try:
        main()
    except HTTPException as exc:
        raise SystemExit(exc.detail) from None
    except IntegrityError:
        raise SystemExit("实名成员已存在或数据冲突。") from None

