from sqlalchemy import select
from .models import Device, Group, Member, SharedDevice, Audit
from .security import fail
PERMS=['readings.view','readings.create_manual','readings.edit_title','readings.edit_description','readings.set_location','readings.delete','readings.export','devices.view','devices.manage','dashboard.customize','members.invite','members.manage','group.settings.manage']
DEVICE_PERMS=set(PERMS[:10])
DEFAULT=['readings.view','devices.view','dashboard.customize']
def membership(s,u,g): return s.scalar(select(Member).where(Member.group_id==g,Member.user_id==u.id))
def group_access(s,u,g,permission=None):
    m=membership(s,u,g)
    if not m: fail(404,'Group not found')
    if permission and m.role!='owner' and (m.role!='admin' or permission not in m.permissions): fail()
    return m

def group_perms(m): return set(PERMS if m.role=='owner' else m.permissions)
def device_perms(s,u,d,group_id=None):
    if group_id is None and d.owner_id==u.id: return set(PERMS)
    q=select(Member).join(SharedDevice,SharedDevice.group_id==Member.group_id).where(Member.user_id==u.id,SharedDevice.device_id==d.id)
    if group_id: q=q.where(Member.group_id==group_id)
    result=set()
    for m in s.scalars(q): result |= group_perms(m)&DEVICE_PERMS
    return result

def device_access(s,u,id,permission,group_id=None):
    d=s.get(Device,id)
    if not d or permission not in device_perms(s,u,d,group_id): fail(404,'Device not found or permission denied')
    return d

def accessible(s,u,permission,group_id=None,personal=False):
    q=select(SharedDevice.device_id,Member).join(Member,Member.group_id==SharedDevice.group_id).where(Member.user_id==u.id)
    if group_id: q=q.where(Member.group_id==group_id)
    ids=set() if group_id else set(s.scalars(select(Device.id).where(Device.owner_id==u.id)))
    if not personal:
        for d,m in s.execute(q):
            if permission in group_perms(m): ids.add(d)
    return ids

def audit(s,action,u=None,d=None,**detail): s.add(Audit(user_id=u.id if u else None,device_id=d.id if d else None,action=action,detail=detail))
