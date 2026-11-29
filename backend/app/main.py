import asyncio, logging, hashlib, json
from contextlib import asynccontextmanager,suppress
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from sqlalchemy import select,func
from . import auth,devices,groups,readings
from .database import Session
from .models import Reading,Device,Audit,Invitation,Notification,Member
from .access import accessible,audit
from .security import ORIGIN,COOKIE,session_user,limit
from .alerts import sweep
async def worker():
    while True:
        try: await asyncio.to_thread(sweep)
        except Exception: logging.exception('Alert sweep failed')
        await asyncio.sleep(30)
@asynccontextmanager
async def lifespan(app):
    task=asyncio.create_task(worker())
    try: yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError): await task
app=FastAPI(title='AquaTrace',version='1.0.0',lifespan=lifespan)
@app.middleware('http')
async def security(request:Request,call_next):
    path=request.url.path
    if request.method not in ('GET','HEAD','OPTIONS') and path.startswith('/api/') and path!='/api/v1/device/readings':
        if request.headers.get('origin') not in (None,ORIGIN) or request.headers.get('x-aquatrace-csrf')!='1': return JSONResponse({'detail':'CSRF check failed'},403)
    if request.method=='POST' and path=='/api/v1/device/readings':
        try: await asyncio.to_thread(limit,'ingest-ip:'+(request.client.host if request.client else 'unknown'),300,60)
        except HTTPException as exc: return JSONResponse({'detail':exc.detail},exc.status_code)
    try:
        if int(request.headers.get('content-length','0'))>131072: return JSONResponse({'detail':'Request too large'},413)
    except ValueError: return JSONResponse({'detail':'Invalid content length'},400)
    response=await call_next(request); response.headers['Cache-Control']='no-store'; response.headers['X-Content-Type-Options']='nosniff'; response.headers['Referrer-Policy']='strict-origin-when-cross-origin'; response.headers['X-Frame-Options']='DENY'; return response
@app.exception_handler(RequestValidationError)
async def validation(request,exc):
    if request.url.path=='/api/v1/device/readings':
        def log():
            with Session.begin() as s: audit(s,'upload.rejected',reason='payload validation')
        await asyncio.to_thread(log)
    return JSONResponse({'detail':[{'loc':e['loc'],'msg':e['msg'],'type':e['type']} for e in exc.errors()]},422)
for r in (auth.router,devices.router,groups.router,readings.router): app.include_router(r)
@app.get('/api/health')
def health(): return {'status':'ok'}
def snapshot(raw):
    with Session() as s:
        u=session_user(s,raw)
        if not u: return None
        ids=accessible(s,u,'readings.view'); dids=accessible(s,u,'devices.view'); r=s.execute(select(func.count(),func.max(Reading.received_at)).where(Reading.device_id.in_(ids))).one(); a=s.execute(select(func.count(),func.max(Audit.created_at)).where(Audit.device_id.in_(ids|dids))).one(); inv=s.execute(select(Invitation.id,Invitation.status).where(Invitation.user_id==u.id)).all(); n=s.execute(select(func.count(),func.max(Notification.created_at)).where(Notification.user_id==u.id,Notification.device_id.in_(ids))).one()
        membership=s.execute(select(Member.group_id,Member.role,Member.permissions).where(Member.user_id==u.id).order_by(Member.group_id)).all()
        return hashlib.sha256(repr((sorted(ids),sorted(dids),r,a,inv,n,membership)).encode()).hexdigest()
@app.websocket('/api/v1/live')
async def live(ws:WebSocket):
    if ws.headers.get('origin')!=ORIGIN: await ws.close(code=1008); return
    raw=ws.cookies.get(COOKIE); current=await asyncio.to_thread(snapshot,raw)
    if current is None: await ws.close(code=1008); return
    await ws.accept()
    try:
        while True:
            await asyncio.sleep(3); next_state=await asyncio.to_thread(snapshot,raw)
            if next_state is None: await ws.close(code=1008); return
            if current!=next_state: await ws.send_json({'type':'refresh'}); current=next_state
    except (WebSocketDisconnect,RuntimeError): pass
