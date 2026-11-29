from sqlalchemy import select, delete
from .models import User, Device, Member, SharedDevice, Notification, RateBucket, AuthSession, Reset, now
from .access import device_perms
from .security import aware
from .database import Session
SENSORS=('temperature','tds','turbidity')
def online(d): return bool(d.active and d.last_seen and (now()-aware(d.last_seen)).total_seconds()<d.offline_seconds)
def recipients(s,d):
    ids={d.owner_id}|set(s.scalars(select(Member.user_id).join(SharedDevice,SharedDevice.group_id==Member.group_id).where(SharedDevice.device_id==d.id)))
    return [u for u in (s.get(User,i) for i in ids) if u and 'readings.view' in device_perms(s,u,d)]
def condition(s,u,d,key,active,message):
    existing=s.scalar(select(Notification).where(Notification.user_id==u.id,Notification.device_id==d.id,Notification.condition==key,Notification.active.is_(True)))
    if active and not existing: s.add(Notification(user_id=u.id,device_id=d.id,condition=key,message=message))
    elif not active and existing: existing.active=False

def upload_alerts(s,d,r):
    for u in recipients(s,d):
        condition(s,u,d,'offline',False,'')
        for field in SENSORS:
            cuts=d.thresholds.get(field,{}).get('cuts'); v=getattr(r,field)
            if v is None: continue
            for key,violates in [('low',bool(cuts and v<cuts[0])),('high',bool(cuts and v>=cuts[-1]))]:
                condition(s,u,d,f'{field}:{key}',u.preferences.get('alerts',True) and violates,f'{d.name}: {field} {v:g} outside configured {key} threshold')
def sweep():
    with Session.begin() as s:
        for d in s.scalars(select(Device).with_for_update()):
            for u in recipients(s,d):
                condition(s,u,d,'offline',bool(d.active and d.last_seen and not online(d) and u.preferences.get('offline_alerts',True)),f'{d.name} is offline')
        for model,col in [(RateBucket,RateBucket.expires),(AuthSession,AuthSession.expires),(Reset,Reset.expires)]: s.execute(delete(model).where(col<now()))
