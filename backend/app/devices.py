from fastapi import APIRouter, Depends, Request, Header, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select,func
from sqlalchemy.exc import IntegrityError
from .database import db,Session
from .models import Device,Reading,Audit,now
from .schemas import DeviceCreate,DevicePatch,Capture
from .security import user,token,digest,fail,limit
from .access import accessible,device_perms,device_access,audit
from .alerts import online,upload_alerts
router=APIRouter(prefix='/api/v1')
def out(s,u,d):
    return {'id':d.id,'identifier':d.identifier,'name':d.name,'owned':d.owner_id==u.id,'active':d.active,'key_active':bool(d.key_hash),'last_seen':d.last_seen,'online':online(d),'offline_seconds':d.offline_seconds,'thresholds':d.thresholds,'permissions':sorted(device_perms(s,u,d))}
@router.get('/devices')
def devices(group_id:str|None=None,personal:bool=False,u=Depends(user),s=Depends(db)):
    ids=accessible(s,u,'devices.view',group_id,personal); return [out(s,u,d) for d in s.scalars(select(Device).where(Device.id.in_(ids)).order_by(Device.name))]
@router.post('/devices',status_code=201)
def create(p:DeviceCreate,u=Depends(user),s=Depends(db)):
    raw=token(); d=Device(owner_id=u.id,identifier=p.identifier,name=p.name,key_hash=digest(raw)); s.add(d)
    try: s.flush(); audit(s,'device.created',u,d); s.commit()
    except IntegrityError: s.rollback(); fail(409,'Device identifier already registered')
    return {**out(s,u,d),'api_key':raw}
@router.get('/devices/{did}')
def detail(did:str,u=Depends(user),s=Depends(db)):
    d=device_access(s,u,did,'devices.view'); data=out(s,u,d)
    data['last_upload']=s.scalar(select(func.max(Reading.received_at)).where(Reading.device_id==did,Reading.source=='device'))
    if d.owner_id==u.id or 'devices.manage' in device_perms(s,u,d):
        data['activity']=[{'action':a.action,'created_at':a.created_at} for a in s.scalars(select(Audit).where(Audit.device_id==did).order_by(Audit.created_at.desc()).limit(30))]
    return data
@router.patch('/devices/{did}')
def patch(did:str,p:DevicePatch,u=Depends(user),s=Depends(db)):
    d=device_access(s,u,did,'devices.manage'); s.refresh(d,with_for_update=True)
    for k,v in p.model_dump(exclude_none=True).items(): setattr(d,k,v)
    audit(s,'device.updated',u,d,fields=list(p.model_fields_set)); s.commit(); return out(s,u,d)
def owned(s,u,did):
    d=s.scalar(select(Device).where(Device.id==did,Device.owner_id==u.id).with_for_update())
    if not d: fail(404,'Owned device not found')
    return d
@router.post('/devices/{did}/key')
def rotate(did:str,u=Depends(user),s=Depends(db)):
    d=owned(s,u,did); raw=token(); d.key_hash=digest(raw); audit(s,'key.rotated',u,d); s.commit(); return {'api_key':raw}
@router.delete('/devices/{did}/key')
def revoke(did:str,u=Depends(user),s=Depends(db)):
    d=owned(s,u,did); d.key_hash=None; audit(s,'key.revoked',u,d); s.commit(); return {'ok':True}
@router.delete('/devices/{did}')
def remove(did:str,u=Depends(user),s=Depends(db)):
    d=owned(s,u,did); audit(s,'device.deleted',u,d,identifier=d.identifier); s.flush(); s.delete(d); s.commit(); return {'ok':True}
@router.post('/device/readings',status_code=201)
def ingest(p:Capture,r:Request,x_device_key:str|None=Header(default=None),s=Depends(db)):
    if x_device_key and len(x_device_key)<=128: limit('ingest-key:'+digest(x_device_key),120,60)
    d=s.scalar(select(Device).where(Device.key_hash==digest(x_device_key)).with_for_update()) if x_device_key and len(x_device_key)<=128 else None
    if not d or not d.active:
        audit(s,'upload.rejected',d=d,reason='authentication'); s.commit(); fail(401,'Invalid or inactive device credential')
    if p.device_id is not None and p.device_id!=d.identifier:
        audit(s,'upload.rejected',d=d,reason='identifier mismatch'); s.commit(); fail(403,'Device identifier mismatch')
    old=s.scalar(select(Reading).where(Reading.device_id==d.id,Reading.capture_id==p.capture_id))
    d.last_seen=now()
    if old:
        s.commit(); return JSONResponse({'id':old.id,'duplicate':True},status_code=200)
    row=Reading(device_id=d.id,source='device',**p.model_dump(exclude={'device_id'})); s.add(row); s.flush(); upload_alerts(s,d,row); audit(s,'upload.accepted',d=d,record_id=row.id); s.commit(); return {'id':row.id,'duplicate':False,'received_at':row.received_at}
