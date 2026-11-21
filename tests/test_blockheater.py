from copy import deepcopy
from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from zoneinfo import ZoneInfo

from controller.core import Store,Engine,heating_minutes,blockheater_config,validate_event
from controller.server import Controller


class BlockheaterTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)/'private/controller.sqlite')
        self.store.set('timezone','Europe/Stockholm')
        self.store.save('devices',{'id':'heater','name':'Heater','protocol':'arctech','methods':'3'})
        self.departure=self.at('2026-11-23 07:45')
        self.event={'id':'heat','active':1,'minRepeatInterval':30,
            'trigger':[{'type':'blockheater','sensorId':'outdoor','hour':7,'minute':45}],
            'condition':[{'type':'weekdays','weekdays':'1,2,3,4,5','group':'work'},
                         {'type':'time','fromHour':4,'fromMinute':0,'toHour':8,'toMinute':0,'group':'work'}],
            'action':[{'deviceId':'heater','method':1,'delay':0,'repeats':1}]}
        self.sent=[]
        self.engine=Engine(self.store,lambda device,method,value,repeats:(self.sent.append(method) or ('sent','Test only')))
        self.reading(-10,self.departure-90*60)

    def at(self,value):return datetime.strptime(value,'%Y-%m-%d %H:%M').replace(tzinfo=ZoneInfo('Europe/Stockholm')).timestamp()
    def reading(self,temp,now,source='local RF'):
        self.store.save('sensors',{'id':'outdoor','name':'Outside','protocol':'fineoffset','sensorId':'42',
            'state_source':source,'lastUpdated':now,'data':[{'name':'temp','value':str(temp),'lastUpdated':now}]})
    def save(self,event=None):return self.store.save('events',event or self.event)
    def actions(self):
        with self.store.connect() as db:return [dict(r) for r in db.execute('SELECT * FROM actions ORDER BY due')]

    def test_exact_temperature_boundaries_and_editable_values(self):
        for temperature,minutes in [(10.1,0),(10,30),(5,30),(4.9,45),(0,45),(-.1,60),(-5,60),(-5.1,90),(-10,90),(-10.1,120),(-15,120),(-15.1,150)]:
            with self.subTest(temperature=temperature):self.assertEqual(heating_minutes(temperature,{}),minutes)
        config=blockheater_config({});config['bands'][4]['minutes']=110
        self.assertEqual(heating_minutes(-10,config),110)
        self.assertEqual(blockheater_config({})['offMinutes'],15)

    def test_invalid_tables_and_off_delays_rejected(self):
        bands=blockheater_config({})['bands']
        bad=[]
        for change in ({'minTemp':11},{'minTemp':float('nan')},{'minutes':-1}):
            value=deepcopy(bands);value[1].update(change);bad.append(value)
        value=deepcopy(bands);value[-1]['minTemp']=-20;bad.append(value)
        for table in bad:
            with self.assertRaises(ValueError):blockheater_config({'bands':table})
        for delay in (-1,1441,True):
            with self.assertRaises(ValueError):blockheater_config({'offMinutes':delay})

    def test_start_and_delayed_off_are_atomic_once_per_departure(self):
        self.save();start=self.departure-90*60
        self.engine.tick(start);self.engine.tick(start+1)
        self.assertEqual(self.sent,[1])
        rows=self.actions();self.assertEqual(len(rows),2)
        self.assertEqual(rows[1]['due'],self.departure+15*60)
        self.assertTrue(rows[1]['source'].startswith('blockheater-off:'))
        # Restart deduplication still works with a newer temperature reading.
        self.reading(-20,start+60)
        Engine(self.store,self.engine.provider).tick(start+60)
        self.assertEqual(self.sent,[1])
        self.engine.tick(self.departure+15*60)
        self.assertEqual(self.sent,[1,2])

    def test_custom_off_delay(self):
        self.event['trigger'][0]['offMinutes']=35
        self.save();self.engine.tick(self.departure-90*60)
        self.assertEqual(self.actions()[1]['due'],self.departure+35*60)

    def test_no_heat_above_ten_or_from_stale_exported_missing_values(self):
        self.save();now=self.departure-30*60
        for temperature,stamp,source in [(11,now,'local RF'),(-20,now-901,'local RF'),(-20,now,'export'),(float('nan'),now,'local RF')]:
            self.reading(temperature,stamp,source);self.engine.tick(now)
            self.assertEqual(self.actions(),[])
        self.store.save('sensors',{'id':'outdoor','data':[]})
        self.engine.tick(now);self.assertEqual(self.actions(),[])

    def test_disabled_weekend_window_and_departure_have_no_start(self):
        self.save(dict(self.event,active=0));self.engine.tick(self.departure-90*60)
        self.assertEqual(self.actions(),[])
        self.save();saturday=self.at('2026-11-28 06:15');self.reading(-10,saturday);self.engine.tick(saturday)
        self.assertEqual(self.actions(),[])
        self.event['condition'][1]['fromHour']=7;self.save();self.reading(-10,self.departure-90*60)
        self.engine.tick(self.departure-90*60);self.assertEqual(self.actions(),[])
        self.engine.tick(self.departure);self.assertEqual(self.actions(),[])

    def test_fresh_late_temperature_decision_starts_now_not_after_departure(self):
        self.save();now=self.departure-20*60;self.reading(-15,now)
        self.engine.tick(now)
        self.assertEqual(self.sent,[1]);self.assertEqual(self.actions()[0]['due'],now)

    def test_off_survives_pause_rule_edit_deletion_stale_sensor_and_outage(self):
        self.save();self.engine.tick(self.departure-90*60)
        app=Controller(self.store.path,provider=self.engine.provider)
        app.mutate('/api/settings',{'scheduler_enabled':False})
        self.store.save('events',dict(self.event,active=0))
        self.store.delete('events','heat')
        self.store.delete('sensors','outdoor')
        self.engine.tick(self.departure+3600)
        self.assertEqual(self.sent,[1,2])
        self.assertEqual(self.actions()[1]['status'],'sent')

    def test_target_cannot_disappear_before_switch_off(self):
        self.save();self.engine.tick(self.departure-90*60)
        self.store.delete('events','heat')
        with self.assertRaisesRegex(ValueError,'switch-off'):self.store.delete('devices','heater')

    def test_on_and_off_roll_back_together_when_target_cannot_turn_off(self):
        self.save()
        self.store.save('devices',{'id':'heater','name':'Only ON','protocol':'arctech','methods':'1'})
        self.engine.tick(self.departure-90*60)
        self.assertEqual(self.actions(),[]);self.assertEqual(self.sent,[])

    def test_departure_weekday_is_used_for_previous_evening_start(self):
        self.event['trigger'][0].update(hour=0,minute=30)
        self.event['condition']= [{'type':'weekdays','weekdays':'1'}]
        self.save();now=self.at('2026-11-22 22:00');self.reading(-20,now)
        self.engine.tick(now);self.assertEqual(self.sent,[1])

    def test_dst_gap_is_skipped_and_sensor_link_protects_deletion(self):
        self.event['trigger'][0].update(hour=2,minute=30)
        self.event['condition']=[];self.save()
        now=self.at('2026-03-29 01:30');self.reading(-20,now)
        self.engine.tick(now);self.assertEqual(self.actions(),[])
        with self.assertRaisesRegex(ValueError,'linked sensor'):self.store.delete('sensors','outdoor')

    def test_validation_requires_heater_on_without_extra_delay(self):
        for change in ({'method':2},{'delay':60}):
            value=deepcopy(self.event);value['action'][0].update(change)
            with self.assertRaises(ValueError):validate_event(value)

    def test_bad_table_cannot_be_saved_even_while_disabled(self):
        value=deepcopy(self.event);value['active']=0
        value['trigger'][0]['bands']=blockheater_config({})['bands']
        value['trigger'][0]['bands'][1]['minTemp']=20
        with self.assertRaises(ValueError):self.store.save('events',value)

    def test_enable_requires_target_that_can_switch_off(self):
        self.store.save('devices',{'id':'heater','name':'Only ON','protocol':'arctech','methods':'1'})
        with self.assertRaisesRegex(ValueError,'ON and OFF'):self.save()

    def test_uncertain_transmissions_are_not_replayed(self):
        calls=[]
        engine=Engine(self.store,lambda d,m,v,r:(calls.append(m) or ('unknown','No completion ACK')))
        self.save();start=self.departure-90*60
        engine.tick(start);engine.tick(start+1)
        self.assertEqual(calls,[1])
        engine.tick(self.departure+15*60);engine.tick(self.departure+16*60)
        self.assertEqual(calls,[1,2])
        self.assertTrue(all(row['status']=='unknown' for row in self.actions()))

    def test_autumn_fold_has_one_departure_cycle(self):
        self.event['trigger'][0].update(hour=2,minute=30)
        self.event['condition']=[];self.save()
        departure=self.at('2026-10-25 02:30')
        self.reading(6,departure-30*60);self.engine.tick(departure-30*60)
        folded=datetime(2026,10,25,2,0,tzinfo=ZoneInfo('Europe/Stockholm'),fold=1).timestamp()
        self.reading(6,folded);self.engine.tick(folded);self.engine.tick(folded+1)
        self.assertEqual(self.sent,[1,2])
        self.assertEqual(len(self.actions()),2)
