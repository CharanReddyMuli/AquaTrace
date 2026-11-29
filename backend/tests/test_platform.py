import os
import tempfile
from pathlib import Path
test_url=os.getenv('TEST_DATABASE_URL')
if test_url and not test_url.split('?')[0].endswith('_test'): raise RuntimeError('TEST_DATABASE_URL must target a dedicated database ending in _test')
os.environ['DATABASE_URL']=test_url or 'sqlite:///'+str(Path(tempfile.mkdtemp())/'tests.db')
os.environ['COOKIE_SECURE']='false'
os.environ['APP_ORIGIN']='http://testserver'
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.database import Base,engine,Session
from app.models import Device,Reading,User,Audit
from app.main import app
from app.security import digest
import pytest

@pytest.fixture(autouse=True)
def schema():
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)

def client(): return TestClient(app,headers={'X-AquaTrace-CSRF':'1','Origin':'http://testserver'})
def register(c,name):
    r=c.post('/api/v1/auth/register',json={'email':name+'@example.com','name':name,'password':'strong-password-123'}); assert r.status_code==201,r.text; return r.json()
def dev(c):
    r=c.post('/api/v1/devices',json={'name':'Test device','identifier':'WEMOS_001'}); assert r.status_code==201,r.text; return r.json()
def upload(c,d,capture='capture1',**kwargs):
    return c.post('/api/v1/device/readings',headers={'X-Device-Key':d['api_key']},json={'device_id':'WEMOS_001','capture_id':capture,'temperature':28.5,'tds':420.5,'turbidity':65.2,'sample_count':10,'captured_at':'2026-11-29T10:00:00Z',**kwargs})
def test_auth_and_csrf():
    c=client(); a=register(c,'alice'); assert c.get('/api/v1/auth/me').json()['id']==a['id']; assert c.post('/api/v1/auth/logout',headers={'X-AquaTrace-CSRF':'0'}).status_code==403
    assert c.post('/api/v1/auth/logout').status_code==200; assert c.get('/api/v1/auth/me').status_code==401
    assert c.post('/api/v1/auth/login',json={'email':'alice@example.com','password':'wrong'}).status_code==401
    assert c.post('/api/v1/auth/login',json={'email':'alice@example.com','password':'strong-password-123'}).status_code==200
    with Session() as s: assert s.get(User,a['id']).password_hash.startswith('$argon2id$')
def test_ingest_idempotency_and_revoke():
    c=client(); register(c,'alice'); d=dev(c)
    assert upload(c,{**d,'api_key':'invalid'}).status_code==401
    assert upload(c,d,device_id='OTHER').status_code==403
    a=upload(c,d); assert a.status_code==201,a.text
    b=upload(c,d); assert b.status_code==200 and b.json()['id']==a.json()['id']
    assert upload(c,d,'capture2',turbidity=None).status_code==201
    with Session() as s:
        assert s.get(Device,d['id']).key_hash==digest(d['api_key']); assert len(s.scalars(select(Reading)).all())==2
    assert c.delete('/api/v1/devices/'+d['id']+'/key').status_code==200
    assert upload(c,d,'capture3').status_code==401
    assert c.get('/api/v1/series?sensor=tds').json()['count']==2

def test_group_permissions_and_preferences():
    a,b,c=client(),client(),client(); register(a,'alice'); bob=register(b,'bob'); register(c,'charlie'); d=dev(a); rid=upload(a,d).json()['id']
    assert b.get('/api/v1/readings/'+rid).status_code==404
    assert b.get('/api/v1/readings').json()['total']==0
    g=a.post('/api/v1/groups',json={'name':'Lab','description':'Research'}).json(); gid=g['id']; assert a.post(f'/api/v1/groups/{gid}/devices/{d["id"]}').status_code==200
    i=a.post(f'/api/v1/groups/{gid}/invitations',json={'email':'bob@example.com'}).json()['id']; assert c.post('/api/v1/invitations/'+i,json={'accept':True}).status_code==404
    assert b.post('/api/v1/invitations/'+i,json={'accept':True}).status_code==200
    assert b.get('/api/v1/readings/'+rid).status_code==200; assert b.patch('/api/v1/readings/'+rid,json={'title':'New'}).status_code==403; assert b.get('/api/v1/readings/export').status_code==403
    m=next(x for x in a.get('/api/v1/groups/'+gid).json()['members'] if x['user_id']==bob['id']); mid=m['id']; p=m['permissions']+['readings.edit_title','readings.export']
    assert a.patch(f'/api/v1/groups/{gid}/members/{mid}',json={'role':'member','permissions':p}).status_code==200
    assert b.patch('/api/v1/readings/'+rid,json={'title':'New'}).status_code==200
    assert b.patch('/api/v1/readings/'+rid,json={'description':'No'}).status_code==403
    assert b.get('/api/v1/readings/export').status_code==200
    assert b.put('/api/v1/auth/preferences',json={'theme':'dark','widgets':['tds'],'device_ids':[d['id']]}).status_code==200
    assert a.get('/api/v1/auth/me').json()['preferences']['theme']=='system'
    assert a.delete(f'/api/v1/groups/{gid}/members/{mid}').status_code==200
    assert b.get('/api/v1/readings/'+rid).status_code==404

def test_manual_and_thresholds():
    a=client(); register(a,'alice'); d=dev(a); assert a.patch('/api/v1/devices/'+d['id'],json={'thresholds':{'tds':{'cuts':[100,200,300,400]}}}).status_code==200
    assert upload(a,d).status_code==201; assert upload(a,d,'next').status_code==201; assert len(a.get('/api/v1/notifications').json())==1
    data={'device_id':d['id'],'capture_id':'manual1','tds':10,'captured_at':'2026-11-29T10:00:00Z','latitude':23,'longitude':77,'title':'Manual sample'}
    r=a.post('/api/v1/readings',json=data); assert r.status_code==201,r.text; assert r.json()['source']=='manual'; rid=r.json()['id']
    assert a.patch('/api/v1/readings/'+rid,json={'latitude':90}).status_code==422
    assert a.patch('/api/v1/readings/'+rid,json={'latitude':None,'longitude':None}).status_code==200
    assert a.delete('/api/v1/readings/'+rid).status_code==200
