from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime, date, time as daytime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import os
import sqlite3
import time
import threading
import uuid
import unicodedata
from zoneinfo import ZoneInfo

UTC = timezone.utc
METHODS = {1: 'On', 2: 'Off', 16: 'Dim'}
KINDS = {'devices', 'sensors', 'schedules', 'events'}
DEFAULT_BLOCKHEATER_BANDS=((10,0),(5,30),(0,45),(-5,60),(-10,90),(-15,120),(None,150))


def blockheater_config(trigger):
    bands=trigger.get('bands',[{'minTemp':t,'minutes':m} for t,m in DEFAULT_BLOCKHEATER_BANDS])
    if not isinstance(bands,list) or not 2<=len(bands)<=20:raise ValueError('A heating table needs 2 to 20 bands')
    normalized=[];previous=math.inf
    for index,band in enumerate(bands):
        if not isinstance(band,dict) or set(band)!={'minTemp','minutes'}:raise ValueError('Invalid heating band')
        threshold=band['minTemp']
        if index==len(bands)-1:
            if threshold is not None:raise ValueError('The final heating band must cover colder temperatures')
        else:
            if isinstance(threshold,bool):raise ValueError('Invalid heating threshold')
            try:threshold=float(threshold)
            except (ValueError,TypeError):raise ValueError('Invalid heating threshold') from None
            if not math.isfinite(threshold) or not -100<=threshold<=100 or threshold>=previous:
                raise ValueError('Heating thresholds must decrease from warmest to coldest')
            previous=threshold
        normalized.append({'minTemp':threshold,'minutes':integer(band['minutes'],0,1440,'heating minutes')})
    return {'bands':normalized,'offMinutes':integer(trigger.get('offMinutes',15),0,1440,'switch-off delay')}


def heating_minutes(temperature, trigger):
    if not math.isfinite(temperature):raise ValueError('Invalid temperature')
    bands=blockheater_config(trigger)['bands']
    for index,band in enumerate(bands):
        threshold=band['minTemp']
        if threshold is None or (temperature>threshold if index==0 else temperature>=threshold):return band['minutes']



def integer(value, low, high, label):
    if isinstance(value, bool):raise ValueError('Invalid '+label)
    try:n = int(str(value))
    except (ValueError, TypeError):raise ValueError('Invalid '+label) from None
    if not low <= n <= high:raise ValueError('Invalid '+label)
    return n


def enabled(value):return value in (1, '1', True)


def devices_with_group_states(devices):
    """Derive display-only group state from deduplicated physical members."""
    records={str(d['id']):d for d in devices}

    def leaves(ident,path=()):
        if ident in path or len(path)>20 or ident not in records:return None
        device=records[ident]
        if device.get('protocol')!='group':return {ident}
        members=device.get('devices','')
        if isinstance(members,str):members=[part.strip() for part in members.split(',') if part.strip()]
        if not isinstance(members,list) or not members:return None
        result=set()
        for child in members:
            found=leaves(str(child),path+(ident,))
            if found is None:return None
            result.update(found)
        return result or None

    def recorded_state(device):
        state=str(device.get('state',''))
        if state in ('1','2'):return (state,None)
        if state=='16':
            value=device.get('statevalue')
            if value is None:return ('16',None)
            try:value=integer(value,0,255,'dim level')
            except ValueError:return None
            return ('2',None) if value==0 else ('16',value)
        return None

    result=[]
    for original in devices:
        device=dict(original)
        if device.get('protocol')=='group':
            members=leaves(str(device['id']))
            states=[recorded_state(records[ident]) for ident in members] if members else []
            device['state']='unknown';device.pop('statevalue',None)
            device['state_source']='member states (unconfirmed)'
            if states and all(state is not None for state in states):
                if all(state[0]=='2' for state in states):device['state']='2'
                elif any(state[0]=='2' for state in states):device['state']='mixed'
                elif len(set(states))==1 and states[0][0]=='16':
                    device['state']='16'
                    if states[0][1] is not None:device['statevalue']=states[0][1]
                else:device['state']='1'
        result.append(device)
    return result


def profile_name(value):
    if not isinstance(value,str):raise ValueError('Enter a name of 1 to 60 characters')
    name=unicodedata.normalize('NFKC',value).strip()
    if not name or len(name)>60 or not name.isprintable():raise ValueError('Enter a name of 1 to 60 printable characters')
    name=' '.join(name.split())
    return name,name.casefold()


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.path.parent.chmod(0o700)
        with self.connect() as db:
            db.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS items(kind TEXT,id TEXT,data TEXT,PRIMARY KEY(kind,id));
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
            CREATE TABLE IF NOT EXISTS occurrences(key TEXT PRIMARY KEY,created REAL);
            CREATE TABLE IF NOT EXISTS actions(id TEXT PRIMARY KEY,source TEXT,device TEXT,method INTEGER,value INTEGER,
              due REAL,status TEXT,attempts INTEGER,retries INTEGER,interval INTEGER,repeats INTEGER,message TEXT,updated REAL);
            CREATE INDEX IF NOT EXISTS due_actions ON actions(status,due);
            CREATE TABLE IF NOT EXISTS observations(id INTEGER PRIMARY KEY,received REAL,kind TEXT,data TEXT);
            CREATE TABLE IF NOT EXISTS sensor_history(sensor TEXT,recorded INTEGER,temp REAL,humidity REAL,
              PRIMARY KEY(sensor,recorded));
            CREATE INDEX IF NOT EXISTS sensor_history_time ON sensor_history(recorded);
            CREATE TABLE IF NOT EXISTS dashboard_profiles(name_key TEXT PRIMARY KEY,name TEXT NOT NULL,items TEXT NOT NULL);
            ''')
            # Preserve the existing shared selection as Jimmy's profile. Never
            # overwrite a later personal edit or assign it to every new visitor.
            db.execute('''INSERT OR IGNORE INTO dashboard_profiles(name_key,name,items)
              SELECT 'jimmy','Jimmy',value FROM settings WHERE key='dashboard_items' ''')
        self.path.chmod(0o600)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:yield db
        finally:db.close()

    def backup(self):
        directory=self.path.parent/'backups'
        directory.mkdir(mode=0o700,exist_ok=True)
        name='auto-'+datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')+'.sqlite'
        destination=directory/name
        fd=os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)
        target=sqlite3.connect(destination)
        try:
            with self.connect() as source:source.backup(target)
        finally:target.close()
        for old in sorted(directory.glob('auto-*.sqlite'))[:-7]:old.unlink()
        return destination

    def get(self, kind, ident):
        with self.connect() as db:r = db.execute('SELECT data FROM items WHERE kind=? AND id=?',(kind,str(ident))).fetchone()
        if not r:raise ValueError('Record not found')
        return json.loads(r[0])

    def list(self, kind):
        with self.connect() as db:return [json.loads(r[0]) for r in db.execute('SELECT data FROM items WHERE kind=? ORDER BY id',(kind,))]

    def setting(self, key, default=None):
        with self.connect() as db:r = db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
        return json.loads(r[0]) if r else default

    def set(self, key, value):
        with self.connect() as db:db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,json.dumps(value)))

    def profiles(self):
        with self.connect() as db:
            return [{'name':row['name']} for row in db.execute('SELECT name FROM dashboard_profiles ORDER BY name_key')]

    def profile(self, name):
        if name is None:return None
        _,key=profile_name(name)
        with self.connect() as db:
            row=db.execute('SELECT name FROM dashboard_profiles WHERE name_key=?',(key,)).fetchone()
        return {'name':row['name']} if row else None

    def choose_profile(self, name):
        name,key=profile_name(name)
        with self.connect() as db:
            db.execute('INSERT OR IGNORE INTO dashboard_profiles VALUES(?,?,?)',(key,name,'[]'))
        return self.profile(name)

    def dashboard(self, profile=None):
        if profile is None:return []
        _,key=profile_name(profile)
        with self.connect() as db:
            row=db.execute('SELECT items FROM dashboard_profiles WHERE name_key=?',(key,)).fetchone()
        if not row:return []
        # Deleting a device must not leave a broken tile or reorder other tiles.
        available={kind:{str(item['id']) for item in self.list(kind)} for kind in ('devices','sensors')}
        return [item for item in json.loads(row['items'])
                if item['id'] in available.get(item['kind'],set())]

    def save_dashboard(self, items, profile=None):
        if profile is None or not self.profile(profile):raise ValueError('Choose a user before saving a dashboard')
        _,profile_key=profile_name(profile)
        if not isinstance(items,list) or len(items)>500:raise ValueError('Invalid dashboard selection')
        selection=[];seen=set()
        for item in items:
            if not isinstance(item,dict) or set(item)!={'kind','id'}:raise ValueError('Invalid dashboard item')
            kind=item['kind'];ident=item['id']
            if kind not in ('devices','sensors') or not isinstance(ident,str):raise ValueError('Invalid dashboard item')
            self.get(kind,ident)
            key=(kind,ident)
            if key in seen:raise ValueError('Duplicate dashboard item')
            seen.add(key);selection.append({'kind':kind,'id':ident})
        with self.connect() as db:
            db.execute('UPDATE dashboard_profiles SET items=? WHERE name_key=?',(json.dumps(selection),profile_key))
        return selection

    def record_sensor_reading(self, sensor, received, temp=None, humidity=None):
        """Keep the latest real reading per minute, for ninety days."""
        with self.connect() as db:self._archive_sensor_reading(db,sensor,received,temp,humidity)

    def _archive_sensor_reading(self, db, sensor, received, temp=None, humidity=None):
        if not math.isfinite(received):raise ValueError('Invalid reading time')
        for value in (temp,humidity):
            if value is not None and (isinstance(value,bool) or not math.isfinite(value)):
                raise ValueError('Invalid sensor reading')
        if temp is None and humidity is None:return
        minute=int(received)//60*60
        db.execute('''INSERT INTO sensor_history VALUES(?,?,?,?)
              ON CONFLICT(sensor,recorded) DO UPDATE SET
              temp=COALESCE(excluded.temp,sensor_history.temp),
              humidity=COALESCE(excluded.humidity,sensor_history.humidity)''',
              (str(sensor),minute,temp,humidity))
        db.execute('DELETE FROM sensor_history WHERE recorded<?',(minute-90*86400,))

    def configure_sensor(self, record):
        if set(record)-{'id','name','protocol','sensorId'}:raise ValueError('Only sensor configuration can be edited')
        name=record.get('name','')
        if not isinstance(name,str) or not name.strip() or len(name)>100 or not name.isprintable():
            raise ValueError('Enter a sensor name of 1 to 100 printable characters')
        ident=str(record.get('id') or 'local-'+uuid.uuid4().hex)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute("SELECT data FROM items WHERE kind='sensors' AND id=?",(ident,)).fetchone()
            if record.get('id') and not row:raise ValueError('Sensor not found')
            previous=json.loads(row[0]) if row else {}
            protocol=record.get('protocol','fineoffset')
            if protocol!='fineoffset' and (not previous or protocol!=previous.get('protocol')):
                raise ValueError('New sensors must use the supported Fine Offset protocol')
            sensor_id=record.get('sensorId','')
            if protocol=='fineoffset':sensor_id=str(integer(sensor_id,0,255,'RF sensor ID'))
            elif not isinstance(sensor_id,str) or not sensor_id.strip():raise ValueError('An RF sensor ID is required')
            for other in db.execute("SELECT data FROM items WHERE kind='sensors' AND id!=?",(ident,)):
                candidate=json.loads(other[0]);other_id=str(candidate.get('sensorId',''))
                if protocol=='fineoffset':
                    try:other_id=str(int(other_id))
                    except ValueError:continue
                if candidate.get('protocol')==protocol and other_id==sensor_id:
                    raise ValueError('That RF sensor ID is already registered')
            sensor=dict(previous,id=ident,name=name.strip(),protocol=protocol,sensorId=sensor_id)
            if not previous or (previous.get('protocol'),str(previous.get('sensorId')))!=(protocol,sensor_id):
                sensor.update(data=[],state_source='waiting for RF')
                sensor.pop('lastUpdated',None)
            db.execute("INSERT OR REPLACE INTO items VALUES('sensors',?,?)",(ident,json.dumps(sensor)))
        return sensor

    def update_sensor_readings(self, ident, decoded, received):
        # Re-read under the write lock so a concurrent edit is preserved and a
        # deleted or reassigned sensor cannot be recreated by an old RF frame.
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute("SELECT data FROM items WHERE kind='sensors' AND id=?",(str(ident),)).fetchone()
            if not row:return None
            previous=json.loads(row[0])
            if previous.get('protocol')!=decoded.get('protocol') or str(previous.get('sensorId'))!=decoded.get('sensorId'):
                return None
            readings={r['name']:r for r in previous.get('data',[])}
            for field in ('temp','humidity'):
                if field in decoded:
                    readings[field]=dict(readings.get(field,{}),name=field,value=str(decoded[field]),lastUpdated=int(received),scale='0')
            sensor=dict(previous,data=list(readings.values()),lastUpdated=int(received),state_source='local RF')
            db.execute("UPDATE items SET data=? WHERE kind='sensors' AND id=?",(json.dumps(sensor),str(ident)))
            self._archive_sensor_reading(db,ident,received,decoded.get('temp'),decoded.get('humidity'))
        return previous,sensor

    def sensor_history(self, sensor, hours=24, now=None):
        self.get('sensors',sensor)
        if hours not in (24,168,720,2160):raise ValueError('Choose 24 hours, 7 days, 30 days or 90 days')
        now=time.time() if now is None else now
        # At most 1441 time buckets per response, including partial edge buckets.
        interval=max(60,math.ceil(hours*3600/1440/60)*60)
        with self.connect() as db:
            rows=db.execute('''SELECT CAST(recorded / ? AS INTEGER)*? AS time,
              AVG(temp) AS temp, AVG(humidity) AS humidity
              FROM sensor_history WHERE sensor=? AND recorded>=? AND recorded<=?
              GROUP BY CAST(recorded / ? AS INTEGER) ORDER BY time''',
              (interval,interval,str(sensor),now-hours*3600,now,interval)).fetchall()
        return {'sensorId':str(sensor),'hours':hours,'interval':interval,
                'from':now-hours*3600,'until':now,'points':[dict(row) for row in rows]}

    def arm_event_once(self, ident):
        event=self.get('events',ident)
        if enabled(event.get('active')):raise ValueError('This event is already enabled')
        return self.save('events',dict(event,active=1,runOnce=1),expected_record=event)

    def save(self, kind, record, *, expected_record=None):
        if kind not in KINDS:raise ValueError('Unknown record type')
        record = dict(record)
        submitted_once_marker=record.get('runOnceTriggeredAt')
        ident = str(record.get('id') or 'local-'+uuid.uuid4().hex)
        record['id'] = ident
        if kind == 'devices':
            if not str(record.get('name','')).strip():raise ValueError('A device name is required')
            if record.get('protocol') == 'group':
                members = record.get('devices', '')
                if isinstance(members,list):members = ','.join(map(str,members))
                if ident in str(members).split(','):raise ValueError('Group cannot include itself')
                record['devices'] = str(members)
        elif kind == 'schedules':
            self.get('devices',record.get('deviceId',''))
            record['method'] = str(integer(record.get('method',1),1,16,'action'))
            if int(record['method']) not in METHODS:raise ValueError('Unknown action')
            record['methodValue'] = str(integer(record.get('methodValue',0),0,255,'dim level'))
            if record.get('type') not in ('time','sunrise','sunset'):raise ValueError('Unknown schedule type')
            for k,lo,hi,default in [('hour',0,23,0),('minute',0,59,0),('offset',-1440,1440,0),
                    ('randomInterval',0,1440,0),('retries',0,10,3),('retryInterval',1,1440,5),('reps',1,10,1)]:
                record[k] = integer(record.get(k,default),lo,hi,k)
            days = str(record.get('weekdays','1,2,3,4,5,6,7')).split(',')
            record['weekdays'] = ','.join(str(d) for d in sorted({integer(x,1,7,'weekday') for x in days}))
            record['active'] = int(enabled(record.get('active',0)))
        elif kind == 'events':
            record['active'] = int(enabled(record.get('active',0)))
            record['runOnce'] = int(enabled(record.get('runOnce',0)))
            if record['active']:record.pop('runOnceTriggeredAt',None)
            record['minRepeatInterval'] = integer(record.get('minRepeatInterval',30),0,86400,'repeat interval')
            for key in ('trigger','condition','action'):
                if not isinstance(record.get(key,[]),list):raise ValueError('Invalid event '+key)
            for trigger in record.get('trigger',[]):
                if trigger.get('type')=='blockheater' and ('bands' in trigger or 'offMinutes' in trigger):blockheater_config(trigger)
            if record['active']:
                validate_event(record)
                for action in record.get('action',[]):self.get('devices',action.get('deviceId',''))
                for trigger in record.get('trigger',[]):
                    if trigger.get('type') in ('sensor','blockheater'):self.get('sensors',trigger.get('sensorId',''))
                    if trigger.get('type')=='blockheater':
                        for action in record['action']:
                            if any(int(device.get('methods',3))&3!=3 for device in Engine(self).members(str(action['deviceId']))):
                                raise ValueError('Heater devices must support both ON and OFF')
        with self.connect() as db:
            if kind=='events':
                db.execute('BEGIN IMMEDIATE')
                current=db.execute("SELECT data FROM items WHERE kind='events' AND id=?",(ident,)).fetchone()
                current=json.loads(current[0]) if current else {}
                if expected_record is not None and current!=expected_record:
                    raise ValueError('This event changed. Refresh and try again')
                marker=current.get('runOnceTriggeredAt')
                if enabled(current.get('runOnce')) and not enabled(current.get('active')) and marker is not None:
                    if record['active'] and submitted_once_marker!=marker:
                        raise ValueError('This event already ran once. Reopen the editor to arm it again')
                    if not record['active']:record['runOnceTriggeredAt']=marker
            db.execute('INSERT OR REPLACE INTO items VALUES(?,?,?)',(kind,ident,json.dumps(record)))
            if kind in ('schedules','events'):
                # Edits cancel old queued/retry actions; history remains intact.
                db.execute("UPDATE actions SET status='cancelled',message='Automation changed' WHERE source=? AND status='pending'",(('schedule:' if kind=='schedules' else 'event:')+ident,))
        return record

    def delete(self,kind,ident):
        if kind not in KINDS:raise ValueError('Unknown record type')
        self.get(kind,ident)
        if kind=='devices':
            with self.connect() as db:
                cleanup=db.execute("SELECT 1 FROM actions WHERE device=? AND source LIKE 'blockheater-off:%' AND status IN ('pending','running')",(ident,)).fetchone()
            if cleanup:raise ValueError('Wait for the active block-heater switch-off before deleting this device')
            if any(str(s.get('deviceId'))==ident for s in self.list('schedules')):raise ValueError('Remove linked schedules first')
            for d in self.list('devices'):
                if ident in str(d.get('devices','')).split(','):raise ValueError('Remove device from groups first')
            for e in self.list('events'):
                if any(str(a.get('deviceId'))==ident for a in e.get('action',[])):raise ValueError('Remove linked event actions first')
        if kind=='sensors':
            for event in self.list('events'):
                if any(part.get('type') in ('sensor','blockheater') and str(part.get('sensorId'))==ident
                       for part in event.get('trigger',[])+event.get('condition',[])):
                    raise ValueError('Remove linked sensor triggers and conditions first')
        with self.connect() as db:
            db.execute('DELETE FROM items WHERE kind=? AND id=?',(kind,ident))
            if kind=='sensors':db.execute('DELETE FROM sensor_history WHERE sensor=?',(ident,))
            db.execute("UPDATE actions SET status='cancelled',message='Record deleted' WHERE source=? AND status='pending'",(kind.rstrip('s')+':'+ident,))

    def import_export(self,path):
        data = json.loads(Path(path).read_text())
        if not data.get('complete'):raise ValueError('A complete export is required')
        if self.setting('imported'):return False
        sections = data['sections']
        # One transaction: interrupted imports never leave a half-imported database.
        with self.connect() as db:
            if db.execute("SELECT 1 FROM settings WHERE key='imported'").fetchone():return False
            for kind in KINDS:
                for item in sections[kind]['details']:
                    record = dict(item['response'])
                    if 'failure' in record:raise ValueError('Export contains incomplete details')
                    record['imported'] = True
                    if kind in ('devices','sensors'):record['state_source'] = 'export'
                    db.execute('INSERT INTO items VALUES(?,?,?)',(kind,str(record['id']),json.dumps(record)))
            client = sections['clients']['details'][0]['response']
            settings={'timezone':client.get('timezone','Europe/Stockholm'),'latitude':client['latitude'],
                      'longitude':client['longitude'],'location_name':client.get('name','Home'),
                      'target':'192.168.1.193','bind':'192.168.1.149','scheduler_enabled':True,
                      'imported':datetime.now(UTC).isoformat(),'hardware_mode':'receive-only'}
            ZoneInfo(settings['timezone'])
            for key,value in settings.items():db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,json.dumps(value)))
        return True


def local_occurrence(day, hour, minute, tz):
    """One run on a repeated wall time (fold=0); nonexistent spring times are skipped."""
    local = datetime.combine(day,daytime(hour,minute),tzinfo=tz)
    if local.astimezone(UTC).astimezone(tz).replace(tzinfo=None)!=local.replace(tzinfo=None):return None
    return local


def schedule_time(schedule, day, settings):
    tz = ZoneInfo(settings['timezone'])
    if day.isoweekday() not in {int(x) for x in str(schedule.get('weekdays','1,2,3,4,5,6,7')).split(',')}:return None
    kind = schedule['type']
    if kind == 'time':base = local_occurrence(day,int(schedule['hour']),int(schedule['minute']),tz)
    else:
        from astral import Observer
        from astral.sun import sunrise,sunset
        try:base = {'sunrise':sunrise,'sunset':sunset}[kind](Observer(settings['latitude'],settings['longitude']),date=day,tzinfo=tz)
        except ValueError:return None  # Polar day/night: no fabricated solar event.
    if base is None:return None
    random_minutes = int(schedule.get('randomInterval',0))
    # Stable per job/day: restarts and UI refresh never move the occurrence.
    seed = hashlib.sha256((str(schedule['id'])+':'+day.isoformat()).encode()).digest()
    jitter = int.from_bytes(seed[:8],'big') % (random_minutes*60+1) if random_minutes else 0
    return base.timestamp()+int(schedule.get('offset',0))*60+jitter


def next_run(schedule, now, settings):
    if not enabled(schedule.get('active',0)):return None
    day = datetime.fromtimestamp(now,ZoneInfo(settings['timezone'])).date()
    for delta in range(-2,370):
        value = schedule_time(schedule,day+timedelta(days=delta),settings)
        if value is not None and value>now:return value
    return None


def validate_event(event):
    if not event.get('trigger') or not event.get('action'):raise ValueError('An event needs a trigger and action')
    for trigger in event['trigger']:
        kind = trigger.get('type')
        if kind not in ('time','sunrise','sunset','sensor','device','blockheater'):
            raise ValueError('Unsupported event trigger')
        if kind in ('time','blockheater'):integer(trigger.get('hour',0),0,23,'hour');integer(trigger.get('minute',0),0,59,'minute')
        if kind in ('sunrise','sunset'):integer(trigger.get('offset',0),-1440,1440,'solar offset')
        if kind=='blockheater':
            if not trigger.get('sensorId'):raise ValueError('Choose a temperature sensor for the block heater')
            blockheater_config(trigger)
            for action in event['action']:
                if int(action.get('method',1))!=1 or int(action.get('delay',0))!=0:
                    raise ValueError('Block-heater actions must turn ON without an extra delay')
        if kind=='sensor':
            if trigger.get('operator','above') not in ('above','below','equals'):raise ValueError('Unknown sensor comparison')
            if not math.isfinite(float(trigger.get('value',0))):raise ValueError('Invalid sensor threshold')
    for condition in event.get('condition',[]):
        if condition.get('type') not in ('time','weekdays','sensor','device'):raise ValueError('Unsupported event condition')
    for action in event['action']:
        if action.get('type','device')!='device' or int(action.get('method',1)) not in METHODS:raise ValueError('Unsupported event action')
        integer(action.get('delay',0),0,86400,'action delay')
        integer(action.get('repeats',1),1,10,'action repeats')


class Engine:
    def __init__(self,store,provider=None):
        self.store=store
        self.provider=provider or self.blocked_provider
        self.event_lock=threading.RLock()

    @staticmethod
    def blocked_provider(device,method,value,repeats):
        return 'blocked','X-RX1 is receive-only; physical RF control is not enabled'

    def settings(self):
        return {k:self.store.setting(k,d) for k,d in [('timezone','Europe/Stockholm'),('latitude',0),('longitude',0)]}

    def members(self,ident,path=()):
        if ident in path or len(path)>20:raise ValueError('Cyclic or excessively nested group')
        device=self.store.get('devices',ident)
        if device.get('protocol')!='group':return [device]
        members=[]
        for child in str(device.get('devices','')).split(','):
            if child:members.extend(self.members(child,path+(ident,)))
        return list({str(d['id']):d for d in members}.values())

    def enqueue(self,device,method,value=0,*,source='manual',due=None,repeats=1,retries=0,interval=5,key=None,db=None):
        method=integer(method,1,16,'action');value=integer(value,0,255,'dim level')
        if method not in METHODS:raise ValueError('Unknown action')
        targets=self.members(str(device))
        for target in targets:
            if not (int(target.get('methods',19)) & method):raise ValueError('Device does not support requested action')
        due=time.time() if due is None else due
        ids=[]
        def insert(db):
            for target in targets:
                ident=(key+':'+str(target['id'])) if key else uuid.uuid4().hex
                db.execute('INSERT OR IGNORE INTO actions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (ident,source,str(target['id']),method,value,due,'pending',0,retries,interval,repeats,'Queued',time.time()))
                ids.append(ident)
        if db is None:
            with self.store.connect() as connection:insert(connection)
        else:insert(db)
        return ids

    def claim_occurrence(self,key,now):
        with self.store.connect() as db:
            return db.execute('INSERT OR IGNORE INTO occurrences VALUES(?,?)',(key,now)).rowcount==1

    def plan_schedule(self,job,day,now):
        due=schedule_time(job,day,self.settings())
        if due is None or due>now:return
        key='schedule:'+str(job['id'])+':'+day.isoformat()
        # Deterministic action IDs make restart re-planning idempotent, including
        # the case where a process died between enqueue and the occurrence marker.
        with self.store.connect() as db:
            if db.execute('SELECT 1 FROM occurrences WHERE key=?',(key,)).fetchone():return
        if now-due<=300:
            self.enqueue(job['deviceId'],job['method'],job.get('methodValue',0),source='schedule:'+str(job['id']),due=due,
                         repeats=int(job.get('reps',1)),retries=int(job.get('retries',3)),interval=int(job.get('retryInterval',5)),key=key)
        self.claim_occurrence(key,now)

    def condition(self,condition,now):
        local=datetime.fromtimestamp(now,ZoneInfo(self.settings()['timezone']))
        kind=condition['type']
        if kind=='weekdays':return local.isoweekday() in {int(x) for x in str(condition.get('weekdays','')).split(',')}
        if kind=='time':
            current=local.hour*60+local.minute
            start=int(condition.get('fromHour',0))*60+int(condition.get('fromMinute',0))
            end=int(condition.get('toHour',23))*60+int(condition.get('toMinute',59))
            return start<=current<=end if start<=end else current>=start or current<=end
        if kind=='device':
            try:return int(self.store.get('devices',condition['deviceId']).get('state',0))==int(condition.get('method',1))
            except (ValueError,KeyError):return False
        if kind=='sensor':
            try:
                sensor=self.store.get('sensors',condition['sensorId'])
                reading=next(x for x in sensor.get('data',[]) if x['name']==condition.get('field','temp'))
                if now-float(reading.get('lastUpdated',0))>900:return False
                value=float(reading['value']);threshold=float(condition['value'])
                return {'above':value>threshold,'below':value<threshold,'equals':value==threshold}[condition.get('operator','above')]
            except (ValueError,KeyError,StopIteration):return False
        return False

    def conditions(self,event,now,weekday_at=None):
        groups={}
        for c in event.get('condition',[]):groups.setdefault(str(c.get('group','default')),[]).append(c)
        return not groups or any(all(self.condition(c,weekday_at if weekday_at is not None and c.get('type')=='weekdays' else now) for c in group) for group in groups.values())

    def plan_blockheater(self,event,trigger,index,now):
        config=blockheater_config(trigger)
        try:
            sensor=self.store.get('sensors',trigger['sensorId'])
            reading=next(r for r in sensor.get('data',[]) if r['name']=='temp')
            age=now-float(reading.get('lastUpdated',0))
            if sensor.get('state_source')!='local RF' or not 0<=age<=900:return
            temperature=float(reading['value'])
        except (ValueError,KeyError,TypeError,StopIteration):return
        minutes=heating_minutes(temperature,trigger)
        if not minutes:return
        tz=ZoneInfo(self.settings()['timezone']);today=datetime.fromtimestamp(now,tz).date()
        for delta in (-1,0,1):
            day=today+timedelta(days=delta)
            departure=local_occurrence(day,int(trigger.get('hour',0)),int(trigger.get('minute',0)),tz)
            if departure is None:continue
            departure=departure.timestamp()
            if not departure-minutes*60<=now<departure:continue
            if not self.conditions(event,now,weekday_at=departure):continue
            key='blockheater:'+str(event['id'])+':'+str(index)+':'+day.isoformat()
            with self.event_lock,self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                current=db.execute("SELECT data FROM items WHERE kind='events' AND id=?",(str(event['id']),)).fetchone()
                paused=db.execute("SELECT value FROM settings WHERE key='scheduler_enabled'").fetchone()
                if not current or json.loads(current[0])!=event or (paused and not json.loads(paused[0])):continue
                if db.execute('SELECT 1 FROM occurrences WHERE key=?',(key,)).fetchone():continue
                for action_index,action in enumerate(event['action']):
                    target=action['deviceId'];repeats=int(action.get('repeats',1))
                    # Both legs and their occurrence are atomic. An already-started
                    # cycle retains its OFF even when paused, edited or deleted.
                    self.enqueue(target,1,source='event:'+str(event['id']),due=now,repeats=repeats,
                                 key=key+':on:'+str(action_index),db=db)
                    self.enqueue(target,2,source='blockheater-off:'+str(event['id']),
                                 due=departure+config['offMinutes']*60,repeats=repeats,retries=10,interval=1,
                                 key=key+':off:'+str(action_index),db=db)
                self.complete_event_occurrence(db,event,key,now)

    def complete_event_occurrence(self,db,event,key,now):
        db.execute('INSERT INTO occurrences VALUES(?,?)',(key,now))
        db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('event_last:'+str(event['id']),json.dumps(now)))
        if enabled(event.get('runOnce')):
            completed=dict(event,active=0,runOnceTriggeredAt=now)
            # Do not use Store.save here: that would cancel the actions just queued.
            db.execute("UPDATE items SET data=? WHERE kind='events' AND id=?",(json.dumps(completed),str(event['id'])))

    def fire_event(self,event,now,key):
        with self.event_lock:
            return self._fire_event(event,now,key)

    def _fire_event(self,event,now,key):
        if not self.store.setting('scheduler_enabled',True):return
        if not enabled(event.get('active')):return
        validate_event(event)
        if not self.conditions(event,now):return
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            current=db.execute("SELECT data FROM items WHERE kind='events' AND id=?",(str(event['id']),)).fetchone()
            paused=db.execute("SELECT value FROM settings WHERE key='scheduler_enabled'").fetchone()
            if not current or json.loads(current[0])!=event or (paused and not json.loads(paused[0])):return
            last=db.execute("SELECT value FROM settings WHERE key=?",('event_last:'+str(event['id']),)).fetchone()
            if now-(json.loads(last[0]) if last else 0)<int(event.get('minRepeatInterval',30)):return
            if db.execute('SELECT 1 FROM occurrences WHERE key=?',(key,)).fetchone():return
            queued=[]
            for index,action in enumerate(event['action']):
                source='event:'+str(event['id'])
                if action.get('delayPolicy')=='restart':
                    db.execute("UPDATE actions SET status='cancelled',message='Event delay restarted' WHERE source=? AND device=? AND status='pending'",(source,str(action['deviceId'])))
                queued.extend(self.enqueue(action['deviceId'],action.get('method',1),action.get('methodValue',0),source=source,
                             due=now+int(action.get('delay',0)),repeats=int(action.get('repeats',1)),key=key+':'+str(index),db=db))
            if not queued:raise ValueError('Event action has no target devices')
            self.complete_event_occurrence(db,event,key,now)

    def signal(self,kind,record,previous,now):
        if not self.store.setting('scheduler_enabled',True):return
        for event in self.store.list('events'):
            if not enabled(event.get('active')):continue
            for index,trigger in enumerate(event.get('trigger',[])):
                if trigger.get('type')!=kind:continue
                if kind=='sensor' and str(trigger.get('sensorId'))==str(record['id']):
                    c=dict(trigger,type='sensor')
                    if self.condition(c,now):
                        old=dict(c)
                        # Fire threshold crossings; repeated in-range samples don't flood actions.
                        field=c.get('field','temp')
                        old_reading=next((x for x in previous.get('data',[]) if x['name']==field),{})
                        old_value=old_reading.get('value') if now-float(old_reading.get('lastUpdated',0))<=900 else None
                        new_value=next((x.get('value') for x in record.get('data',[]) if x['name']==field),None)
                        threshold=float(c['value']);op=c.get('operator','above')
                        old_match=old_value is not None and {'above':float(old_value)>threshold,'below':float(old_value)<threshold,'equals':float(old_value)==threshold}[op]
                        if new_value is not None and not old_match:self.fire_event(event,now,'signal:'+event['id']+':'+str(index)+':'+str(now))
                elif kind=='device' and str(trigger.get('deviceId'))==str(record['id']) and int(trigger.get('method',1))==int(record.get('state',0)) and previous.get('state')!=record.get('state'):
                    self.fire_event(event,now,'signal:'+event['id']+':'+str(index)+':'+str(now))

    def tick(self,now=None):
        now=time.time() if now is None else now
        errors=[]
        if self.store.setting('scheduler_enabled',True):
            day=datetime.fromtimestamp(now,ZoneInfo(self.settings()['timezone'])).date()
            for job in self.store.list('schedules'):
                if not enabled(job.get('active')):continue
                try:
                    for delta in (-2,-1,0,1):self.plan_schedule(job,day+timedelta(days=delta),now)
                except (ValueError,KeyError,TypeError,OverflowError):
                    errors.append({'kind':'schedule','id':str(job['id']),'message':'Review rule or device configuration'})
            for event in self.store.list('events'):
                if not enabled(event.get('active')):continue
                try:
                    validate_event(event)
                    for index,trigger in enumerate(event.get('trigger',[])):
                        if trigger.get('type')=='blockheater':
                            self.plan_blockheater(event,trigger,index,now);continue
                        if trigger.get('type') not in ('time','sunrise','sunset'):continue
                        job=dict(trigger,id='event:'+event['id']+':'+str(index),weekdays='1,2,3,4,5,6,7')
                        for delta in (-1,0,1):
                            anchor=day+timedelta(days=delta);due=schedule_time(job,anchor,self.settings())
                            if due is not None and 0<=now-due<=300:
                                self.fire_event(event,now,'event:'+event['id']+':'+str(index)+':'+anchor.isoformat())
                except (ValueError,KeyError,TypeError,OverflowError):
                    errors.append({'kind':'event','id':str(event['id']),'message':'Review event configuration'})
        self.execute(now)
        self.store.set('rule_errors',errors)
        self.store.set('scheduler_heartbeat',now)

    def execute(self,now):
        with self.store.connect() as db:
            db.execute("UPDATE actions SET status='missed',message='Missed during outage; not replayed',updated=? WHERE status='pending' AND due<? AND source NOT LIKE 'blockheater-off:%'",(now,now-300))
        for _ in range(100):
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                row=db.execute("SELECT * FROM actions WHERE status='pending' AND due<=? ORDER BY due LIMIT 1",(now,)).fetchone()
                if not row:return
                db.execute("UPDATE actions SET status='running',attempts=attempts+1,updated=? WHERE id=?",(now,row['id']))
            try:
                device=self.store.get('devices',row['device'])
                status,message=self.provider(device,row['method'],row['value'],row['repeats'])
            except OSError:
                status,message='offline','Device unavailable'
            except Exception:
                status,message='failed','Action failed; inspect device configuration'
            due=row['due']
            if status=='offline' and row['attempts']<row['retries']:
                status='pending';due=now+row['interval']*60
            with self.store.connect() as db:
                db.execute('UPDATE actions SET status=?,due=?,message=?,updated=? WHERE id=?',(status,due,message,now,row['id']))
            if status in ('simulated','sent'):
                previous=device.copy();device.update(state=str(row['method']),statevalue=row['value'],state_source='simulation' if status=='simulated' else 'RF command (unconfirmed)')
                self.store.save('devices',device);self.signal('device',device,previous,now)
