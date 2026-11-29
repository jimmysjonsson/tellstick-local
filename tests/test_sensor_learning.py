from email.message import Message
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock,patch

from controller.core import Store
from controller.receiver import recent_sensors
from controller.server import handler_for


def frame(sensor,temp=12.3,humidity=55):
    raw=round(abs(temp)*10)|(0x800 if temp<0 else 0)
    data=((4<<36)|(sensor<<28)|(raw<<16)|(humidity<<8)).to_bytes(5,'big')
    crc=0
    for byte in data[:4]:
        crc^=byte
        for _ in range(8):crc=((crc<<1)^0x31)&255 if crc&128 else (crc<<1)&255
    return int.from_bytes(data,'big')|crc


class SensorLearningTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)/'private/controller.sqlite')
        self.now=1800000000
        self.sensor=self.store.configure_sensor({'name':'Outside','protocol':'fineoffset','sensorId':'135'})

    def add(self,stamp,value,protocol='fineoffset'):
        with self.store.connect() as db:
            db.execute('INSERT INTO observations(received,kind,data) VALUES(?,?,?)',
                       (stamp,'RawData',json.dumps({'protocol':protocol,'data':value})))

    def test_recent_unassigned_and_assigned_ids_with_latest_values_and_range(self):
        self.add(self.now-90,frame(135,temp=-2))
        self.add(self.now-48,frame(199,temp=14.2,humidity=84))
        self.add(self.now,frame(199,temp=15,humidity=79))
        result=recent_sensors(self.store,self.now)
        new,old=result['candidates']
        self.assertEqual((new['sensorId'],new['temp'],new['humidity'],new['count']),('199',15,79,2))
        self.assertEqual((new['minTemp'],new['maxTemp'],new['firstReceived'],new['lastReceived']),
                         (14.2,15,self.now-48,self.now))
        self.assertEqual(new['assigned'],[])
        self.assertEqual(old['assigned'],[{'id':self.sensor['id'],'name':'Outside'}])
        self.assertNotIn('data',new)
        self.assertEqual(result['windowSeconds'],300)
        # Learning must not register sensors, change readings, create history or queue commands.
        self.assertEqual(self.store.list('sensors'),[self.sensor])
        with self.store.connect() as db:
            for table in ('actions','sensor_history'):
                self.assertEqual(db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0)

    def test_expiry_crc_protocol_and_malformed_frames_are_filtered(self):
        self.add(self.now-301,frame(1))
        self.add(self.now+1,frame(2))
        self.add(self.now,frame(3)^1)
        self.add(self.now,frame(4),'other')
        self.add(self.now,'not a frame')
        self.add(self.now,frame(5,humidity=101))
        with self.store.connect() as db:
            db.executemany('INSERT INTO observations(received,data) VALUES(?,?)',
                           [(self.now,'invalid'),(self.now,'[]'),(self.now,'null')])
        self.add(self.now-300,frame(6))
        self.assertEqual([s['sensorId'] for s in recent_sensors(self.store,self.now)['candidates']],['6'])
        self.assertEqual(recent_sensors(self.store,self.now+302)['candidates'],[])

    def test_missing_humidity_is_not_carried_forward(self):
        self.add(self.now-48,frame(199,humidity=84))
        self.add(self.now,frame(199,humidity=255))
        self.assertNotIn('humidity',recent_sensors(self.store,self.now)['candidates'][0])

    def test_selection_uses_existing_save_preserving_history_and_event_reference(self):
        ident=self.sensor['id']
        self.store.record_sensor_reading(ident,self.now-60,temp=-2)
        event={'id':'event','active':0,'trigger':[{'type':'sensor','sensorId':ident}], 'action':[]}
        event=self.store.save('events',event)
        self.add(self.now,frame(199))
        candidate=recent_sensors(self.store,self.now)['candidates'][0]
        self.store.configure_sensor({'id':ident,'name':'Outside','protocol':candidate['protocol'],'sensorId':candidate['sensorId']})
        self.assertEqual(self.store.get('sensors',ident)['sensorId'],'199')
        self.assertEqual(self.store.get('events','event'),event)
        self.assertEqual(len(self.store.sensor_history(ident,now=self.now)['points']),1)
        self.assertEqual(recent_sensors(self.store,self.now)['candidates'][0]['assigned'],[{'id':ident,'name':'Outside'}])

    def test_http_learning_is_read_only_and_requires_trusted_host(self):
        app=MagicMock();app.store=self.store
        self.add(self.now,frame(199))
        handler=object.__new__(handler_for(app,'127.0.0.1:8768'))
        handler.headers=Message();handler.headers['Host']='127.0.0.1:8768'
        handler.path='/api/sensors/learn';handler.send=MagicMock();handler.send_error=MagicMock()
        with patch('controller.receiver.time.time',return_value=self.now):handler.do_GET()
        self.assertEqual(handler.send.call_args.args[0],200)
        self.assertEqual(json.loads(handler.send.call_args.args[1])['candidates'][0]['sensorId'],'199')
        app.mutate.assert_not_called()
        handler.headers.replace_header('Host','untrusted.example')
        handler.do_GET();handler.send_error.assert_called_once_with(403)
