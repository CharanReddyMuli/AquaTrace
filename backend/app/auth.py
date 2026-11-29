from datetime import timedelta
from fastapi import APIRouter, Depends, Request, Response, BackgroundTasks
from sqlalchemy import select, delete
from sqlalchemy.exc import IntegrityError
from .database import db
from .models import User, AuthSession, Reset, now
from .schemas import Register, Login, Forgot, ResetPassword, Profile, ChangePassword, Preferences
from .security import PH,DUMMY,verify,fail,limit,token,digest,aware,set_session,send_reset,user,COOKIE
from .access import accessible,audit
router=APIRouter(prefix='/api/v1/auth')
def public(u): return {'id':u.id,'email':u.email,'name':u.name,'preferences':Preferences(**u.preferences).model_dump()}
def ip(r): return r.client.host if r.client else 'unknown'
@router.post('/register',status_code=201)
def register(p:Register,r:Request,response:Response,s=Depends(db)):
    limit('register:'+ip(r),10,3600)
    u=User(email=p.email.lower(),name=p.name,password_hash=PH.hash(p.password),preferences=Preferences().model_dump()); s.add(u)
    try: s.flush(); set_session(s,response,u)
    except IntegrityError: s.rollback(); fail(409,'Account already exists')
    return public(u)
@router.post('/login')
def login(p:Login,r:Request,response:Response,s=Depends(db)):
    limit('login:'+ip(r),30,300); limit('login-account:'+p.email.lower(),10,300)
    u=s.scalar(select(User).where(User.email==p.email.lower()))
    if not verify(u.password_hash if u else DUMMY,p.password) or not u: fail(401,'Invalid email or password')
    old=r.cookies.get(COOKIE)
    if old: s.execute(delete(AuthSession).where(AuthSession.id==digest(old)))
    set_session(s,response,u); return public(u)
@router.post('/logout')
def logout(r:Request,response:Response,s=Depends(db)):
    raw=r.cookies.get(COOKIE)
    if raw: s.execute(delete(AuthSession).where(AuthSession.id==digest(raw))); s.commit()
    response.delete_cookie(COOKIE,path='/'); return {'ok':True}
@router.get('/me')
def me(u=Depends(user)): return public(u)
@router.patch('/profile')
def profile(p:Profile,u=Depends(user),s=Depends(db)):
    u.name=p.name; s.commit(); return public(u)
@router.put('/preferences')
def prefs(p:Preferences,u=Depends(user),s=Depends(db)):
    allowed=accessible(s,u,'readings.view') & accessible(s,u,'dashboard.customize')
    if not set(p.device_ids)<=allowed: fail(403,'Device customization not permitted')
    if len(set(p.widgets))!=len(p.widgets): fail(422,'Duplicate widgets')
    u.preferences=p.model_dump(); s.commit(); return public(u)
@router.post('/change-password')
def change(p:ChangePassword,r:Request,response:Response,u=Depends(user),s=Depends(db)):
    limit('change:'+u.id,5,300)
    if not verify(u.password_hash,p.old_password): fail(400,'Current password is incorrect')
    u.password_hash=PH.hash(p.password); s.execute(delete(AuthSession).where(AuthSession.user_id==u.id)); s.execute(delete(Reset).where(Reset.user_id==u.id)); audit(s,'password.changed',u); set_session(s,response,u); return {'ok':True}
@router.post('/forgot')
def forgot(p:Forgot,r:Request,tasks:BackgroundTasks,s=Depends(db)):
    limit('forgot:'+ip(r),10,3600); limit('forgot-account:'+p.email.lower(),3,3600)
    u=s.scalar(select(User).where(User.email==p.email.lower()))
    if u:
        raw=token(); s.execute(delete(Reset).where(Reset.user_id==u.id)); s.add(Reset(id=digest(raw),user_id=u.id,expires=now()+timedelta(minutes=30))); s.commit(); tasks.add_task(send_reset,u.email,raw)
    return {'message':'If an account exists, a reset link will be sent.'}
@router.post('/reset')
def reset(p:ResetPassword,r:Request,s=Depends(db)):
    limit('reset:'+ip(r),10,300); a=s.scalar(select(Reset).where(Reset.id==digest(p.token)).with_for_update())
    if not a or aware(a.expires)<=now(): fail(400,'Invalid or expired reset link')
    u=s.get(User,a.user_id); u.password_hash=PH.hash(p.password); s.execute(delete(AuthSession).where(AuthSession.user_id==u.id)); s.execute(delete(Reset).where(Reset.user_id==u.id)); audit(s,'password.reset',u); s.commit(); return {'ok':True}
