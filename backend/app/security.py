import os, hashlib, secrets, time, logging, smtplib
from email.message import EmailMessage
from datetime import timedelta, timezone
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from .database import db, Session
from .models import User, AuthSession, RateBucket, now
PH=PasswordHasher(time_cost=3,memory_cost=65536,parallelism=2)
DUMMY=PH.hash(secrets.token_hex(32))
COOKIE='aquatrace_session'
SECURE=os.getenv('COOKIE_SECURE','true').lower()=='true'
ORIGIN=os.getenv('APP_ORIGIN','http://localhost:8080').rstrip('/')
def digest(v): return hashlib.sha256(v.encode()).hexdigest()
def token(): return secrets.token_urlsafe(32)
def aware(dt): return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
def verify(encoded, raw):
    try: return PH.verify(encoded,raw)
    except VerificationError: return False

def fail(code=403,detail='Access denied'): raise HTTPException(code,detail)
def session_user(s, raw):
    if not raw: return None
    a=s.get(AuthSession,digest(raw))
    return s.get(User,a.user_id) if a and aware(a.expires)>now() else None

def user(request: Request,s=Depends(db)):
    u=session_user(s,request.cookies.get(COOKIE))
    if not u: fail(401,'Sign in required')
    return u

def set_session(s,response,u):
    raw=token(); s.add(AuthSession(id=digest(raw),user_id=u.id,expires=now()+timedelta(days=7))); s.commit()
    response.set_cookie(COOKIE,raw,max_age=604800,httponly=True,secure=SECURE,samesite='strict',path='/')

def limit(key, maximum, seconds=60):
    # Atomic database UPSERT shared by processes; does not commit caller's transaction.
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    bucket=f'{digest(key)}:{int(time.time())//seconds}:{seconds}'
    with Session.begin() as s:
        ins=sqlite_insert if s.bind.dialect.name=='sqlite' else pg_insert
        q=ins(RateBucket).values(id=bucket,count=1,expires=now()+timedelta(seconds=seconds*2))
        count=s.execute(q.on_conflict_do_update(index_elements=['id'],set_={'count':RateBucket.count+1}).returning(RateBucket.count)).scalar_one()
    if count>maximum: fail(429,'Rate limit exceeded')
def send_reset(email,raw):
    host=os.getenv('SMTP_HOST')
    if not host: return
    msg=EmailMessage(); msg['Subject']='AquaTrace password reset'; msg['From']=os.getenv('SMTP_FROM','aquatrace@localhost'); msg['To']=email
    msg.set_content(f'Reset your password within 30 minutes: {ORIGIN}/reset?token={raw}\nIgnore if not requested.')
    try:
        with smtplib.SMTP(host,int(os.getenv('SMTP_PORT','587')),timeout=8) as smtp:
            if os.getenv('SMTP_TLS','true')=='true': smtp.starttls()
            if os.getenv('SMTP_USER'): smtp.login(os.environ['SMTP_USER'],os.environ['SMTP_PASSWORD'])
            smtp.send_message(msg)
    except Exception: logging.warning('Password reset mail delivery failed')
