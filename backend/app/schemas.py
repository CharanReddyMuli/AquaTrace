from datetime import datetime
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, AwareDatetime, StringConstraints, model_validator
Name=Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=100)]
Password=Annotated[str,Field(min_length=12,max_length=128)]
Number=Annotated[float,Field(allow_inf_nan=False)]
class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=False)
class Register(Strict):
    email: EmailStr; name: Name; password: Password
class Login(Strict):
    email: EmailStr; password: Annotated[str,Field(max_length=128)]
class Forgot(Strict): email: EmailStr
class ResetPassword(Strict): token: Annotated[str,Field(max_length=128)]; password: Password
class Profile(Strict): name: Name
class ChangePassword(Strict): old_password: Annotated[str,Field(max_length=128)]; password: Password
class DeviceCreate(Strict):
    name: Name; identifier: Annotated[str,Field(min_length=1,max_length=100,pattern=r'^[A-Za-z0-9_.-]+$')]
class Threshold(Strict):
    cuts: Annotated[list[Number],Field(min_length=4,max_length=4)]
    @model_validator(mode='after')
    def ordered(self):
        if any(a>=b for a,b in zip(self.cuts,self.cuts[1:])): raise ValueError('Thresholds must strictly increase')
        return self
class DevicePatch(Strict):
    name: Name|None=None; active: bool|None=None; offline_seconds: Annotated[int,Field(ge=30,le=604800)]|None=None; thresholds: dict[Literal['temperature','tds','turbidity'],Threshold]|None=None
class Capture(Strict):
    device_id: Annotated[str,Field(max_length=100)]|None=None
    capture_id: Annotated[str,Field(min_length=1,max_length=128)]
    temperature: Number|None=None; tds: Annotated[float,Field(ge=0,allow_inf_nan=False)]|None=None; turbidity: Annotated[float,Field(ge=0,allow_inf_nan=False)]|None=None
    sample_count: Annotated[int,Field(ge=1,le=1000000)]=1; captured_at: AwareDatetime; extra: dict[str,Number|None]=Field(default_factory=dict,max_length=32)
    @model_validator(mode='after')
    def values(self):
        if all(x is None for x in [self.temperature,self.tds,self.turbidity]) and not any(v is not None for v in self.extra.values()): raise ValueError('At least one sensor value required')
        return self
class Metadata(Strict):
    title: Annotated[str,Field(max_length=200)]|None=None; description: Annotated[str,Field(max_length=4000)]|None=None; latitude: Annotated[float,Field(ge=-90,le=90,allow_inf_nan=False)]|None=None; longitude: Annotated[float,Field(ge=-180,le=180,allow_inf_nan=False)]|None=None
    @model_validator(mode='after')
    def coords(self):
        f=self.model_fields_set
        if bool('latitude' in f)!=bool('longitude' in f) or ((self.latitude is None)!=(self.longitude is None)): raise ValueError('Supply both coordinates or both null')
        return self
class Manual(Capture,Metadata): pass
class GroupInput(Strict): name: Name; description: Annotated[str,Field(max_length=2000)]=''
class Invite(Strict): email: EmailStr
class InviteAnswer(Strict): accept: bool
class MemberPatch(Strict): role: Literal['admin','member']; permissions: list[str]=Field(max_length=30)
class Preferences(Strict):
    theme: Literal['light','dark','system']='system'; widgets: list[Literal['temperature','tds','turbidity']]=Field(default_factory=lambda:['temperature','tds','turbidity'],max_length=3); device_ids: list[str]=Field(default_factory=list,max_length=100); days: Literal[1,7,30]=7; recent_count: Annotated[int,Field(ge=1,le=50)]=10; graph_style: Literal['line','area','bar']='line'; alerts: bool=True; offline_alerts: bool=True
