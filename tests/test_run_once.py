from copy import deepcopy
from datetime import datetime
from pathlib import Path
import tempfile
import threading
import unittest
from zoneinfo import ZoneInfo

from controller.core import Store,Engine


class RunOnceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)/'private/db.sqlite')
        self.store.set('timezone','Europe/Stockholm')
        self.store.save('devices',{'id':'lamp','name':'Lamp','protocol':'arctech','methods':'3'})
        self.now=datetime(2026,11,23,12,0,tzinfo=ZoneInfo('Europe/Stockholm')).timestamp()
        self.event={'id':'once','active':1,'runOnce':1,'minRepeatInterval':0,
            'trigger':[{'type':'time','hour':12,'minute':0},{'type':'time','hour':12,'minute':0}],
            'condition':[],'action':[{'deviceId':'lamp','method':1,'delay':60}]}
        self.sent=[]
        self.engine=Engine(self.store,lambda d,m,v,r:(self.sent.append(m) or ('sent','Test only')))

    def rows(self):
        with self.store.connect() as db:return [dict(r) for r in db.execute('SELECT * FROM actions ORDER BY due')]

    def test_one_occurrence_disables_and_keeps_delayed_action_through_restart(self):
        self.store.save('events',self.event)
        self.engine.tick(self.now)
        saved=self.store.get('events','once')
        self.assertEqual(saved['active'],0);self.assertEqual(saved['runOnce'],1)
        self.assertEqual(saved['runOnceTriggeredAt'],self.now)
        self.assertEqual(len(self.rows()),1);self.assertEqual(self.rows()[0]['status'],'pending')
        restart=Engine(self.store,self.engine.provider)
        restart.tick(self.now+60);restart.tick(self.now+86400)
        self.assertEqual(self.sent,[1]);self.assertEqual(len(self.rows()),1)

    def test_rearm_clears_marker_and_allows_next_occurrence(self):
        self.store.save('events',self.event);self.engine.tick(self.now)
        saved=self.store.get('events','once');saved['active']=1
        saved=self.store.save('events',saved)
        self.assertNotIn('runOnceTriggeredAt',saved)
        self.engine.tick(self.now+86400)
        self.assertEqual(self.store.get('events','once')['active'],0)
        self.assertEqual(len(self.rows()),2)

    def test_failed_conditions_disabled_and_missed_events_are_not_consumed(self):
        event=dict(self.event,condition=[{'type':'weekdays','weekdays':'7'}])
        self.store.save('events',event);self.engine.tick(self.now)
        self.assertEqual(self.store.get('events','once')['active'],1)
        self.store.save('events',dict(self.event,active=0));self.engine.tick(self.now)
        self.assertNotIn('runOnceTriggeredAt',self.store.get('events','once'))
        self.store.save('events',self.event);self.engine.tick(self.now+3600)
        self.assertEqual(self.store.get('events','once')['active'],1)
        self.assertEqual(self.rows(),[])

    def test_failed_queue_rolls_back_actions_marker_and_auto_disable(self):
        event=deepcopy(self.event);event['action'].append({'deviceId':'lamp','method':16})
        self.store.save('events',event);self.engine.tick(self.now)
        self.assertEqual(self.rows(),[])
        self.assertEqual(self.store.get('events','once')['active'],1)
        self.assertIsNone(self.store.setting('event_last:once'))
        with self.store.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM occurrences').fetchone()[0],0)

    def test_concurrent_trigger_keys_consume_only_one_occurrence(self):
        event=self.store.save('events',self.event);barrier=threading.Barrier(2);errors=[]
        def trigger(key):
            try:
                barrier.wait(timeout=5)
                Engine(self.store).fire_event(event,self.now,key)
            except Exception as exc:errors.append(exc)
        threads=[threading.Thread(target=trigger,args=('different-key:'+str(i),)) for i in range(2)]
        for t in threads:t.start()
        for t in threads:t.join(timeout=10)
        self.assertEqual(errors,[]);self.assertEqual(len(self.rows()),1)
        self.assertEqual(self.store.get('events','once')['active'],0)

    def test_blockheater_one_cycle_retains_off_and_warm_readings_do_not_consume(self):
        self.store.save('sensors',{'id':'outside','state_source':'local RF','data':[{'name':'temp','value':'11','lastUpdated':self.now}]})
        event=deepcopy(self.event);event['trigger']=[{'type':'blockheater','sensorId':'outside','hour':12,'minute':30}]
        event['action']=[{'deviceId':'lamp','method':1}]
        self.store.save('events',event);self.engine.tick(self.now)
        self.assertEqual(self.rows(),[]);self.assertEqual(self.store.get('events','once')['active'],1)
        self.store.save('sensors',{'id':'outside','state_source':'local RF','data':[{'name':'temp','value':'6','lastUpdated':self.now}]})
        self.engine.tick(self.now)
        self.assertEqual(self.store.get('events','once')['active'],0)
        self.assertEqual(self.sent,[1]);self.assertEqual(len(self.rows()),2)
        Engine(self.store,self.engine.provider).tick(self.now+45*60)
        self.assertEqual(self.sent,[1,2])

    def test_repeating_events_keep_existing_behavior(self):
        event=dict(self.event,runOnce=0,trigger=[self.event['trigger'][0]])
        self.store.save('events',event);self.engine.tick(self.now);self.engine.tick(self.now+86400)
        self.assertEqual(self.store.get('events','once')['active'],1)
        self.assertEqual(len(self.rows()),2)

    def test_stale_editor_cannot_accidentally_rearm_completed_event(self):
        stale=self.store.save('events',self.event)
        self.engine.tick(self.now)
        with self.assertRaisesRegex(ValueError,'Reopen the editor'):
            self.store.save('events',dict(stale,description='An old editor save'))
        self.assertEqual(self.store.get('events','once')['active'],0)
        self.store.save('events',dict(stale,active=0,description='Keep disabled'))
        fresh=self.store.get('events','once')
        self.assertEqual(fresh['runOnceTriggeredAt'],self.now)
        self.store.save('events',dict(fresh,active=1))
        self.assertEqual(self.store.get('events','once')['active'],1)

    def test_direct_arm_uses_saved_definition_and_rejects_active_events(self):
        saved=self.store.save('events',dict(self.event,active=0,runOnce=0))
        armed=self.store.arm_event_once('once')
        self.assertEqual((armed['active'],armed['runOnce']),(1,1))
        for field in ('trigger','condition','action'):self.assertEqual(armed[field],saved[field])
        self.assertEqual(self.rows(),[])
        with self.assertRaisesRegex(ValueError,'already enabled'):self.store.arm_event_once('once')

    def test_direct_arm_does_not_overwrite_concurrent_edits(self):
        from unittest.mock import patch
        self.store.save('events',dict(self.event,active=0))
        original_save=self.store.save
        def concurrent_save(kind,record,*,expected_record=None):
            original_save('events',dict(expected_record,description='Edited elsewhere'))
            return original_save(kind,record,expected_record=expected_record)
        with patch.object(self.store,'save',side_effect=concurrent_save):
            with self.assertRaisesRegex(ValueError,'event changed'):self.store.arm_event_once('once')
        current=self.store.get('events','once')
        self.assertEqual(current['description'],'Edited elsewhere')
        self.assertEqual(current['active'],0)

    def test_arm_endpoint_accepts_only_identity_not_configuration(self):
        from controller.server import Controller
        self.store.save('events',dict(self.event,active=0))
        app=Controller(self.store.path,provider=lambda *args:('blocked','Test only'))
        with self.assertRaises(ValueError):app.mutate('/api/events/once/arm-once',{'active':1})
        armed=app.mutate('/api/events/once/arm-once',{})
        self.assertEqual((armed['active'],armed['runOnce']),(1,1))
        self.assertEqual(self.rows(),[])
