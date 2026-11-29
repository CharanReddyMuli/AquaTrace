from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import String, Text, Float, Integer, Boolean, DateTime, ForeignKey, UniqueConstraint, Index, JSON, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column
from .database import Base

def now(): return datetime.now(timezone.utc)
def uid(): return str(uuid4())
def idcol(): return mapped_column(String(36), primary_key=True, default=uid)
def fk(table, delete='CASCADE'): return mapped_column(ForeignKey(f'{table}.id', ondelete=delete), index=True)
def stamp(): return mapped_column(DateTime(timezone=True), default=now)
class User(Base):
    __tablename__='users'
    id: Mapped[str]=idcol(); email: Mapped[str]=mapped_column(String(254), unique=True); name: Mapped[str]=mapped_column(String(100)); password_hash: Mapped[str]=mapped_column(Text); created_at: Mapped[datetime]=stamp()
    preferences: Mapped[dict]=mapped_column(JSON, default=dict)
class AuthSession(Base):
    __tablename__='auth_sessions'
    id: Mapped[str]=mapped_column(String(64), primary_key=True); user_id: Mapped[str]=fk('users'); expires: Mapped[datetime]=mapped_column(DateTime(timezone=True), index=True)
class Reset(Base):
    __tablename__='password_resets'
    id: Mapped[str]=mapped_column(String(64), primary_key=True); user_id: Mapped[str]=fk('users'); expires: Mapped[datetime]=mapped_column(DateTime(timezone=True))
class Device(Base):
    __tablename__='devices'
    id: Mapped[str]=idcol(); owner_id: Mapped[str]=fk('users'); identifier: Mapped[str]=mapped_column(String(100), unique=True); name: Mapped[str]=mapped_column(String(100)); active: Mapped[bool]=mapped_column(Boolean, default=True); key_hash: Mapped[str|None]=mapped_column(String(64), unique=True); last_seen: Mapped[datetime|None]=mapped_column(DateTime(timezone=True)); created_at: Mapped[datetime]=stamp(); offline_seconds: Mapped[int]=mapped_column(Integer, default=900); thresholds: Mapped[dict]=mapped_column(JSON, default=dict)
class Group(Base):
    __tablename__='groups'
    id: Mapped[str]=idcol(); owner_id: Mapped[str]=fk('users'); name: Mapped[str]=mapped_column(String(100)); description: Mapped[str]=mapped_column(Text, default=''); created_at: Mapped[datetime]=stamp()
class Member(Base):
    __tablename__='group_members'; __table_args__=(UniqueConstraint('group_id','user_id'),)
    id: Mapped[str]=idcol(); group_id: Mapped[str]=fk('groups'); user_id: Mapped[str]=fk('users'); role: Mapped[str]=mapped_column(String(10), default='member'); permissions: Mapped[list]=mapped_column(JSON, default=list)
class Invitation(Base):
    __tablename__='group_invitations'
    id: Mapped[str]=idcol(); group_id: Mapped[str]=fk('groups'); user_id: Mapped[str]=fk('users'); sender_id: Mapped[str|None]=fk('users','SET NULL'); status: Mapped[str]=mapped_column(String(12), default='pending'); created_at: Mapped[datetime]=stamp()
class SharedDevice(Base):
    __tablename__='group_devices'; __table_args__=(UniqueConstraint('group_id','device_id'),)
    id: Mapped[str]=idcol(); group_id: Mapped[str]=fk('groups'); device_id: Mapped[str]=fk('devices')


class Reading(Base):
    __tablename__ = 'sensor_readings'

    __table_args__ = (
        UniqueConstraint('device_id', 'capture_id'),
        Index(
            'ix_reading_device_capture_time',
            'device_id',
            'captured_at'
        ),
        CheckConstraint(
            'tds IS NULL OR tds >= 0',
            name='ck_reading_tds_nonnegative'
        ),
        CheckConstraint(
            'turbidity IS NULL OR turbidity >= 0',
            name='ck_reading_turbidity_nonnegative'
        ),
        CheckConstraint(
            'latitude IS NULL OR (latitude >= -90 AND latitude <= 90)'
        ),
        CheckConstraint(
            'longitude IS NULL OR (longitude >= -180 AND longitude <= 180)'
        ),
    )

    id: Mapped[str] = idcol()
    device_id: Mapped[str] = fk('devices')
    capture_id: Mapped[str] = mapped_column(String(128))

    temperature: Mapped[float | None] = mapped_column(Float)
    tds: Mapped[float | None] = mapped_column(Float)
    turbidity: Mapped[float | None] = mapped_column(Float)

    sample_count: Mapped[int] = mapped_column(Integer)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        index=True
    )
    received_at: Mapped[datetime] = stamp()

    source: Mapped[str] = mapped_column(String(10))
    title: Mapped[str] = mapped_column(String(200), default='')
    description: Mapped[str] = mapped_column(Text, default='')

    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)

    extra: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str | None] = fk('users', 'SET NULL')


class Notification(Base):
    __tablename__='notifications'
    id: Mapped[str]=idcol(); user_id: Mapped[str]=fk('users'); device_id: Mapped[str]=fk('devices'); condition: Mapped[str]=mapped_column(String(80)); message: Mapped[str]=mapped_column(Text); active: Mapped[bool]=mapped_column(Boolean, default=True); read: Mapped[bool]=mapped_column(Boolean, default=False); created_at: Mapped[datetime]=stamp()
    __table_args__=(Index('ix_notification_condition','user_id','device_id','condition','active'),)
class Audit(Base):
    __tablename__='audit_logs'
    id: Mapped[str]=idcol(); user_id: Mapped[str|None]=fk('users','SET NULL'); device_id: Mapped[str|None]=fk('devices','SET NULL'); action: Mapped[str]=mapped_column(String(100)); detail: Mapped[dict]=mapped_column(JSON, default=dict); created_at: Mapped[datetime]=stamp()
class RateBucket(Base):
    __tablename__='rate_buckets'
    id: Mapped[str]=mapped_column(String(100), primary_key=True); count: Mapped[int]=mapped_column(Integer); expires: Mapped[datetime]=mapped_column(DateTime(timezone=True), index=True)
