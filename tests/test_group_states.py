from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from controller.core import devices_with_group_states
from controller.server import Controller


def lamp(ident,state='2',**extra):
    return dict(id=ident,name=ident,protocol='arctech',state=state,**extra)


def group(ident,members,state='1'):
    return dict(id=ident,name=ident,protocol='group',devices=members,state=state,statevalue=255)


class GroupStateTests(unittest.TestCase):
    def state(self,records,ident='group'):
        return next(d for d in devices_with_group_states(records) if d['id']==ident)

    def test_all_off_overrides_stale_group_on_without_mutating_input(self):
        records=[lamp('a'),lamp('b'),group('group','a,b')]
        before=deepcopy(records)
        actual=self.state(records)
        self.assertEqual(actual['state'],'2')
        self.assertNotIn('statevalue',actual)
        self.assertEqual(records,before)

    def test_on_mixed_dim_and_zero_brightness(self):
        for a,b,expected in [
                (lamp('a','1'),lamp('b','1'),'1'),
                (lamp('a','1'),lamp('b','2'),'mixed'),
                (lamp('a','16',statevalue=0),lamp('b','2'),'2'),
                (lamp('a','16',statevalue=120),lamp('b','1'),'1'),
                (lamp('a','16',statevalue=120),lamp('b','16',statevalue=200),'1')]:
            with self.subTest(expected=expected):
                self.assertEqual(self.state([a,b,group('group','a,b','2')])['state'],expected)
        result=self.state([lamp('a','16',statevalue=120),lamp('b','16',statevalue=120),group('group','a,b')])
        self.assertEqual((result['state'],result['statevalue']),('16',120))

    def test_nested_groups_and_duplicate_members(self):
        records=[lamp('a'),lamp('b'),group('inner','a,b,a'),group('group','inner,a')]
        self.assertEqual(self.state(records)['state'],'2')
        records[0]['state']='1'
        self.assertEqual(self.state(records)['state'],'mixed')

    def test_empty_missing_unknown_and_cyclic_members_are_unknown(self):
        cases=[
            [group('group','')],
            [group('group','missing')],
            [lamp('a','unknown'),group('group','a')],
            [lamp('a','16',statevalue='invalid'),group('group','a')],
            [group('group','inner'),group('inner','group')],
            [lamp('a'),group('group','a,missing')]]
        for records in cases:
            with self.subTest(records=records):self.assertEqual(self.state(records)['state'],'unknown')

    def test_live_snapshot_recalculates_after_member_change(self):
        with tempfile.TemporaryDirectory() as temp:
            app=Controller(Path(temp)/'db.sqlite',provider=lambda *args:('blocked','Test only'))
            app.store.save('devices',lamp('a'))
            app.store.save('devices',lamp('b'))
            app.store.save('devices',group('group','a,b'))
            states=lambda:{d['id']:d['state'] for d in app.snapshot()['devices']}
            self.assertEqual(states()['group'],'2')
            app.store.save('devices',lamp('a','1'))
            self.assertEqual(states()['group'],'mixed')
            app.store.save('devices',lamp('b','1'))
            self.assertEqual(states()['group'],'1')
            self.assertEqual(app.store.get('devices','group')['state'],'1')
            with app.store.connect() as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM actions').fetchone()[0],0)
