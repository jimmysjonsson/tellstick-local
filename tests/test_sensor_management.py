from pathlib import Path
import tempfile
import time
import unittest

from controller.core import Store
from controller.server import Controller


class SensorManagementTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)/'private/controller.sqlite')
        self.now=int(time.time())//60*60
        self.sensor=self.store.configure_sensor({'name':'Room','protocol':'fineoffset','sensorId':'42'})
        self.decoded={'protocol':'fineoffset','sensorId':'42','temp':21.5,'humidity':50}

    def test_create_validate_and_reject_duplicate_rf_identity(self):
        self.assertEqual(self.sensor['data'],[])
        self.assertEqual(self.sensor['state_source'],'waiting for RF')
        for changes in ({'name':''},{'sensorId':'256'},{'sensorId':'-1'},{'protocol':'unsupported'},
                        {'sensorId':'1.5'},{'name':'x'*101},{'name':'A\nB'},{'data':[]}):
            payload={'name':'New','protocol':'fineoffset','sensorId':'43',**changes}
            with self.subTest(changes=changes),self.assertRaises(ValueError):self.store.configure_sensor(payload)
        with self.assertRaises(ValueError):
            self.store.configure_sensor({'name':'Duplicate','protocol':'fineoffset','sensorId':'042'})
        self.assertEqual(len(self.store.list('sensors')),1)

    def test_rename_preserves_newest_reading_and_history(self):
        stale=dict(self.sensor)
        self.store.update_sensor_readings(self.sensor['id'],self.decoded,self.now)
        renamed=self.store.configure_sensor({k:v for k,v in dict(stale,name='Kitchen').items() if k in ('id','name','protocol','sensorId')})
        self.assertEqual(renamed['name'],'Kitchen')
        self.assertEqual(renamed['data'][0]['value'],'21.5')
        self.assertEqual(renamed['lastUpdated'],self.now)
        self.store.update_sensor_readings(self.sensor['id'],dict(self.decoded,temp=22),self.now+60)
        self.assertEqual(self.store.get('sensors',self.sensor['id'])['name'],'Kitchen')
        self.assertEqual(len(self.store.sensor_history(self.sensor['id'],now=self.now+60)['points']),2)

    def test_reassign_id_keeps_history_and_rejects_old_frame(self):
        self.store.update_sensor_readings(self.sensor['id'],self.decoded,self.now)
        payload={'id':self.sensor['id'],'name':'Room','protocol':'fineoffset','sensorId':'43'}
        changed=self.store.configure_sensor(payload)
        self.assertEqual(changed['data'],[])
        self.assertNotIn('lastUpdated',changed)
        self.assertEqual(len(self.store.sensor_history(self.sensor['id'],now=self.now)['points']),1)
        self.assertIsNone(self.store.update_sensor_readings(self.sensor['id'],self.decoded,self.now+60))
        self.assertIsNotNone(self.store.update_sensor_readings(self.sensor['id'],dict(self.decoded,sensorId='43'),self.now+60))

    def test_delete_clears_history_and_tiles_without_radio_resurrection(self):
        self.store.update_sensor_readings(self.sensor['id'],self.decoded,self.now)
        for name in ('Jimmy','Anna'):
            self.store.choose_profile(name)
            self.store.save_dashboard([{'kind':'sensors','id':self.sensor['id']}],name)
        self.store.delete('sensors',self.sensor['id'])
        self.assertIsNone(self.store.update_sensor_readings(self.sensor['id'],self.decoded,self.now+60))
        self.assertEqual(self.store.list('sensors'),[])
        for name in ('Jimmy','Anna'):self.assertEqual(self.store.dashboard(name),[])
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM sensor_history').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM actions').fetchone()[0],0)

    def test_linked_event_trigger_or_condition_prevents_deletion(self):
        for part in ('trigger','condition'):
            event={'id':'event','active':0,'trigger':[],'condition':[],'action':[]}
            event[part]=[{'type':'sensor','sensorId':self.sensor['id'],'field':'temp','operator':'above','value':20}]
            self.store.save('events',event)
            with self.assertRaisesRegex(ValueError,'linked sensor'):
                self.store.delete('sensors',self.sensor['id'])
            self.assertEqual(self.store.get('sensors',self.sensor['id'])['name'],'Room')
            self.store.delete('events','event')
        self.store.delete('sensors',self.sensor['id'])

    def test_api_uses_configuration_validation_without_overwriting_readings(self):
        app=Controller(self.store.path,provider=lambda *args:('blocked','Test only'))
        app.store.update_sensor_readings(self.sensor['id'],self.decoded,self.now)
        result=app.mutate('/api/items/sensors',{'id':self.sensor['id'],'name':'Renamed','protocol':'fineoffset','sensorId':'42'})
        self.assertEqual(result['name'],'Renamed')
        self.assertEqual(result['data'][0]['value'],'21.5')
        with self.assertRaises(ValueError):
            app.mutate('/api/items/sensors',{'id':self.sensor['id'],'name':'Bad edit','data':[]})
