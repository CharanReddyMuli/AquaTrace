import csv,io,math
from datetime import datetime
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select,func,or_
from sqlalchemy.exc import IntegrityError
from pydantic import AwareDatetime
from .database import db
from .models import Reading,Device,Audit,Notification
from .schemas import Manual,Metadata
from .security import user,fail
from .access import accessible,device_access,device_perms,audit
router=APIRouter(prefix='/api/v1')
FIELDS=['id','device_id','capture_id','temperature','tds','turbidity','sample_count','captured_at','received_at','source','title','description','latitude','longitude','extra','created_by']
def out(s,u,r):
    d=s.get(Device,r.device_id); return {**{k:getattr(r,k) for k in FIELDS},'device_name':d.name,'permissions':sorted(device_perms(s,u,d))}
def query(s,u,permission,device_id=None,group_id=None,personal=False,start=None,end=None,search=None):
    ids=accessible(s,u,permission,group_id,personal)
    if permission!='readings.view': ids &= accessible(s,u,'readings.view',group_id,personal)
    q=select(Reading).where(Reading.device_id.in_(ids))
    if device_id: q=q.where(Reading.device_id==device_id)
    if start: q=q.where(Reading.captured_at>=start)
    if end: q=q.where(Reading.captured_at<=end)
    if search: q=q.where(or_(Reading.title.icontains(search,autoescape=True),Reading.description.icontains(search,autoescape=True)))
    return q
@router.get('/readings')
def records(device_id:str|None=None,group_id:str|None=None,personal:bool=False,start:AwareDatetime|None=None,end:AwareDatetime|None=None,search:str|None=Query(None,max_length=200),page:int=Query(1,ge=1,le=100000),size:int=Query(20,ge=1,le=100),u=Depends(user),s=Depends(db)):
    q=query(s,u,'readings.view',device_id,group_id,personal,start,end,search); total=s.scalar(select(func.count()).select_from(q.subquery())); rows=s.scalars(q.order_by(Reading.captured_at.desc(),Reading.id).offset((page-1)*size).limit(size))
    return {'total':total,'items':[out(s,u,r) for r in rows]}
@router.get('/readings/export')
def export(device_id:str|None=None,group_id:str|None=None,personal:bool=False,start:AwareDatetime|None=None,end:AwareDatetime|None=None,search:str|None=Query(None,max_length=200),u=Depends(user),s=Depends(db)):
    allowed=accessible(s,u,'readings.export',group_id,personal)&accessible(s,u,'readings.view',group_id,personal)
    if (device_id and device_id not in allowed) or not allowed: fail(403,'Export not permitted')
    q=query(s,u,'readings.export',device_id,group_id,personal,start,end,search).order_by(Reading.captured_at.desc()).limit(100001)
    def safe(v): return "'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v
    buf=io.StringIO(); w=csv.writer(buf); w.writerow(FIELDS)
    for n,r in enumerate(s.scalars(q)):
        if n>=100000: fail(413,'Choose a smaller date range')
        w.writerow([safe(getattr(r,k)) for k in FIELDS])
    return StreamingResponse(iter([buf.getvalue()]),media_type='text/csv',headers={'Content-Disposition':'attachment; filename=readings.csv'})
@router.get('/series')
def series(sensor:str,device_id:str|None=None,group_id:str|None=None,personal:bool=False,start:AwareDatetime|None=None,end:AwareDatetime|None=None,u=Depends(user),s=Depends(db)):
    if sensor not in ('temperature','tds','turbidity'): fail(422,'Unknown sensor')
    col=getattr(Reading,sensor); q=query(s,u,'readings.view',device_id,group_id,personal,start,end).where(col.is_not(None)); sub=q.subquery(); v=sub.c[sensor]; n,lo,hi,avg,first,last=s.execute(select(func.count(),func.min(v),func.max(v),func.avg(v),func.min(sub.c.captured_at),func.max(sub.c.captured_at))).one()
    if not n: return {'count':0,'points':[],'latest':None,'min':None,'max':None,'average':None,'recent':[]}
    latest=list(s.scalars(q.order_by(Reading.captured_at.desc(),Reading.id).limit(10)))
    if n<=400: points=[{'time':r.captured_at,'value':getattr(r,sensor)} for r in s.scalars(q.order_by(Reading.captured_at,Reading.id))]
    else:
        # Fixed time buckets calculated by database, at most ~400 points.
        from .security import aware
        seconds=max(1,math.ceil((aware(last)-aware(first)).total_seconds()/399))
        epoch=func.strftime('%s',sub.c.captured_at).cast(__import__('sqlalchemy').Float) if s.bind.dialect.name=='sqlite' else func.extract('epoch',sub.c.captured_at)
        bucket=func.floor(epoch/seconds)
        from datetime import timezone
        points=[{'time':datetime.fromtimestamp(float(b)*seconds,timezone.utc),'value':float(a)} for b,a in s.execute(select(bucket,func.avg(v)).group_by(bucket).order_by(bucket))]
    return {'count':n,'points':points,'latest':out(s,u,latest[0]),'min':lo,'max':hi,'average':avg,'recent':[out(s,u,r) for r in latest]}
def get(s,u,rid,permission='readings.view'):
    r=s.get(Reading,rid)
    if not r: fail(404,'Record not found')
    d=device_access(s,u,r.device_id,permission); device_access(s,u,r.device_id,'readings.view'); return r,d
@router.get('/readings/{rid}')
def detail(rid:str,u=Depends(user),s=Depends(db)):
    r,d=get(s,u,rid); data=out(s,u,r); data['audit']=[{'action':a.action,'user_id':a.user_id,'created_at':a.created_at,'detail':a.detail} for a in s.scalars(select(Audit).where(Audit.device_id==d.id,Audit.action.in_(['reading.created','reading.edited'])).order_by(Audit.created_at.desc()).limit(500)) if a.detail.get('record_id')==rid]; return data
@router.post('/readings',status_code=201)
def manual(p:Manual,u=Depends(user),s=Depends(db)):
    d=device_access(s,u,p.device_id,'readings.create_manual'); device_access(s,u,d.id,'readings.view'); perms=device_perms(s,u,d)
    for f,perm in [('title','readings.edit_title'),('description','readings.edit_description'),('latitude','readings.set_location')]:
        if getattr(p,f) is not None and perm not in perms: fail(403,f'Cannot set {f}')
    vals=p.model_dump(exclude={'device_id'}); vals['title']=vals['title'] or ''; vals['description']=vals['description'] or ''
    r=Reading(device_id=d.id,source='manual',created_by=u.id,**vals); s.add(r)
    try: s.flush(); audit(s,'reading.created',u,d,record_id=r.id); s.commit()
    except IntegrityError: s.rollback(); fail(409,'Capture ID already exists')
    return out(s,u,r)
@router.patch('/readings/{rid}')
def edit(rid:str,p:Metadata,u=Depends(user),s=Depends(db)):
    r,d=get(s,u,rid); s.refresh(r,with_for_update=True); perms=device_perms(s,u,d); changes={}
    for f,v in p.model_dump(exclude_unset=True).items():
        perm={'title':'readings.edit_title','description':'readings.edit_description','latitude':'readings.set_location','longitude':'readings.set_location'}[f]
        if perm not in perms: fail(403,f'Cannot edit {f}')
        if f in ('title','description'): v=v or ''
        changes[f]={'before':getattr(r,f),'after':v}; setattr(r,f,v)
    if changes: audit(s,'reading.edited',u,d,record_id=rid,changes=changes)
    s.commit(); return out(s,u,r)
@router.delete('/readings/{rid}')
def remove(rid:str,u=Depends(user),s=Depends(db)):
    r,d=get(s,u,rid,'readings.delete'); audit(s,'reading.deleted',u,d,record_id=rid); s.delete(r); s.commit(); return {'ok':True}
@router.get('/notifications')
def notifications(u=Depends(user),s=Depends(db)):
    ids=accessible(s,u,'readings.view'); return [{'id':n.id,'device_id':n.device_id,'message':n.message,'active':n.active,'read':n.read,'created_at':n.created_at} for n in s.scalars(select(Notification).where(Notification.user_id==u.id,Notification.device_id.in_(ids)).order_by(Notification.created_at.desc()).limit(200))]
@router.post('/notifications/{nid}/read')
def read(nid:str,u=Depends(user),s=Depends(db)):
    n=s.get(Notification,nid)
    if not n or n.user_id!=u.id or n.device_id not in accessible(s,u,'readings.view'): fail(404,'Notification not found')
    n.read=True; s.commit(); return {'ok':True}
