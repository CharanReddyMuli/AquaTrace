from fastapi import APIRouter, Depends
from sqlalchemy import select, delete
from .database import db
from .models import Group,Member,Invitation,SharedDevice,User,Device
from .schemas import GroupInput,Invite,InviteAnswer,MemberPatch
from .security import user,fail
from .access import PERMS,DEFAULT,group_access,group_perms,audit
router=APIRouter(prefix='/api/v1')
def group_out(g,m): return {'id':g.id,'name':g.name,'description':g.description,'role':m.role,'permissions':sorted(group_perms(m))}
@router.get('/groups')
def groups(u=Depends(user),s=Depends(db)):
    return [group_out(g,m) for g,m in s.execute(select(Group,Member).join(Member,Member.group_id==Group.id).where(Member.user_id==u.id))]
@router.post('/groups',status_code=201)
def create(p:GroupInput,u=Depends(user),s=Depends(db)):
    g=Group(owner_id=u.id,**p.model_dump()); s.add(g); s.flush(); m=Member(group_id=g.id,user_id=u.id,role='owner',permissions=PERMS); s.add(m); audit(s,'group.created',u,group_id=g.id); s.commit(); return group_out(g,m)
@router.get('/groups/{gid}')
def detail(gid:str,u=Depends(user),s=Depends(db)):
    m=group_access(s,u,gid); g=s.get(Group,gid)
    members=[{'id':x.id,'user_id':a.id,'name':a.name,'email':a.email,'role':x.role,'permissions':sorted(group_perms(x))} for x,a in s.execute(select(Member,User).join(User,User.id==Member.user_id).where(Member.group_id==gid))] if m.role=='owner' or (m.role=='admin' and 'members.manage' in m.permissions) else []
    invitations=[{'id':i.id,'email':a.email,'status':i.status} for i,a in s.execute(select(Invitation,User).join(User,User.id==Invitation.user_id).where(Invitation.group_id==gid))] if m.role=='owner' or (m.role=='admin' and 'members.invite' in m.permissions) else []
    devices=list(s.scalars(select(SharedDevice.device_id).where(SharedDevice.group_id==gid))) if 'devices.view' in group_perms(m) or 'group.settings.manage' in group_perms(m) else []
    return {**group_out(g,m),'members':members,'invitations':invitations,'device_ids':devices}
@router.patch('/groups/{gid}')
def update(gid:str,p:GroupInput,u=Depends(user),s=Depends(db)):
    m=group_access(s,u,gid,'group.settings.manage'); g=s.get(Group,gid); g.name=p.name; g.description=p.description; audit(s,'group.updated',u,group_id=gid); s.commit(); return group_out(g,m)
@router.delete('/groups/{gid}')
def remove(gid:str,u=Depends(user),s=Depends(db)):
    m=group_access(s,u,gid)
    if m.role!='owner': fail()
    audit(s,'group.deleted',u,group_id=gid); s.delete(s.get(Group,gid)); s.commit(); return {'ok':True}
@router.post('/groups/{gid}/devices/{did}')
def share(gid:str,did:str,u=Depends(user),s=Depends(db)):
    group_access(s,u,gid,'group.settings.manage'); d=s.get(Device,did)
    if not d or d.owner_id!=u.id: fail(404,'Only device owners can share devices')
    if not s.scalar(select(SharedDevice).where(SharedDevice.group_id==gid,SharedDevice.device_id==did)):
        s.add(SharedDevice(group_id=gid,device_id=did)); audit(s,'device.shared',u,d,group_id=gid); s.commit()
    return {'ok':True}
@router.delete('/groups/{gid}/devices/{did}')
def unshare(gid:str,did:str,u=Depends(user),s=Depends(db)):
    d=s.get(Device,did)
    if not d or d.owner_id!=u.id: group_access(s,u,gid,'group.settings.manage')
    s.execute(delete(SharedDevice).where(SharedDevice.group_id==gid,SharedDevice.device_id==did)); audit(s,'device.unshared',u,d,group_id=gid); s.commit(); return {'ok':True}
@router.post('/groups/{gid}/invitations',status_code=201)
def invite(gid:str,p:Invite,u=Depends(user),s=Depends(db)):
    group_access(s,u,gid,'members.invite'); s.scalar(select(Group).where(Group.id==gid).with_for_update()); a=s.scalar(select(User).where(User.email==p.email.lower()))
    if not a: fail(404,'Registered account not found')
    if s.scalar(select(Member).where(Member.group_id==gid,Member.user_id==a.id)): fail(409,'Already a member')
    if s.scalar(select(Invitation).where(Invitation.group_id==gid,Invitation.user_id==a.id,Invitation.status=='pending')): fail(409,'Invitation already pending')
    i=Invitation(group_id=gid,user_id=a.id,sender_id=u.id); s.add(i); audit(s,'group.invited',u,group_id=gid,target=a.id); s.commit(); return {'id':i.id}
@router.get('/invitations')
def inbox(u=Depends(user),s=Depends(db)):
    return [{'id':i.id,'group_id':g.id,'group':g.name,'status':i.status,'created_at':i.created_at} for i,g in s.execute(select(Invitation,Group).join(Group,Group.id==Invitation.group_id).where(Invitation.user_id==u.id).order_by(Invitation.created_at.desc()))]
@router.post('/invitations/{iid}')
def answer(iid:str,p:InviteAnswer,u=Depends(user),s=Depends(db)):
    i=s.scalar(select(Invitation).where(Invitation.id==iid,Invitation.user_id==u.id).with_for_update())
    if not i or i.status!='pending': fail(404,'Pending invitation not found')
    i.status='accepted' if p.accept else 'rejected'
    if p.accept and not s.scalar(select(Member).where(Member.group_id==i.group_id,Member.user_id==u.id)): s.add(Member(group_id=i.group_id,user_id=u.id,role='member',permissions=DEFAULT))
    audit(s,'invitation.'+i.status,u,group_id=i.group_id); s.commit(); return {'status':i.status}
@router.delete('/groups/{gid}/invitations/{iid}')
def revoke(gid:str,iid:str,u=Depends(user),s=Depends(db)):
    group_access(s,u,gid,'members.invite'); i=s.scalar(select(Invitation).where(Invitation.id==iid,Invitation.group_id==gid).with_for_update())
    if not i or i.status!='pending': fail(404,'Pending invitation not found')
    i.status='revoked'; audit(s,'invitation.revoked',u,group_id=gid); s.commit(); return {'ok':True}
@router.patch('/groups/{gid}/members/{mid}')
def member(gid:str,mid:str,p:MemberPatch,u=Depends(user),s=Depends(db)):
    actor=group_access(s,u,gid,'members.manage'); m=s.get(Member,mid)
    if not m or m.group_id!=gid or m.role=='owner' or m.user_id==u.id: fail()
    if not set(p.permissions)<=set(PERMS): fail(422,'Unknown permissions')
    if actor.role!='owner' and (m.role=='admin' or p.role=='admin' or not set(p.permissions)<=group_perms(actor)): fail(403,'Cannot elevate privileges')
    m.role=p.role; m.permissions=sorted(set(p.permissions)); audit(s,'member.permissions',u,group_id=gid,target=m.user_id,role=p.role,permissions=m.permissions); s.commit(); return {'ok':True}
@router.delete('/groups/{gid}/members/{mid}')
def kick(gid:str,mid:str,u=Depends(user),s=Depends(db)):
    actor=group_access(s,u,gid,'members.manage'); m=s.get(Member,mid)
    if not m or m.group_id!=gid or m.role=='owner' or (m.role=='admin' and actor.role!='owner'): fail()
    audit(s,'member.removed',u,group_id=gid,target=m.user_id); s.delete(m); s.commit(); return {'ok':True}
