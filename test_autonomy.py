import unittest
from unittest.mock import Mock
from autonomy import run_encounter

class AutonomyTests(unittest.TestCase):
    def setUp(self):
        self.ally = {"id":1,"owner":"Player","hull":100}
        self.enemy = {"id":2,"owner":"RedJackals","hull":100,"distance":2}
        self.other = {"id":3,"owner":"RedJackals","hull":100,"distance":1}
        self.controller = Mock()
        self.controller.decide.side_effect = lambda a,b: {"action":"attack","ship_id":a["id"],"target_id":b["id"]}
        self.attack = Mock(return_value=True)

    def run_loop(self, ships, events, steps=2):
        return run_encounter(self.controller,lambda:ships,self.attack,lambda _:events,1,{2},steps)

    def test_authorized_target_only(self):
        result = self.run_loop([self.ally,self.enemy,self.other],[{"event":"ship_destroyed","ship":2}])
        self.assertEqual(result["status"],"complete")
        self.attack.assert_called_once_with(1,2)

    def test_wrong_event_not_success(self):
        self.assertEqual(self.run_loop([self.ally,self.enemy],[{"event":"ship_destroyed","ship":3}])["status"],"budget_exhausted")

    def test_low_hull_stops(self):
        self.ally["hull"]=20
        self.assertEqual(self.run_loop([self.ally,self.enemy],[])["status"],"low_hull")
        self.attack.assert_not_called()

    def test_missing_target_not_success(self):
        self.assertEqual(self.run_loop([self.ally],[])["status"],"budget_exhausted")
        self.attack.assert_not_called()

    def test_observe_is_not_attack(self):
        self.controller.decide.side_effect=lambda a,b: {"action":"observe","ship_id":1,"target_id":2}
        self.assertEqual(self.run_loop([self.ally,self.enemy],[{"event":"ship_destroyed","ship":2}])["status"],"budget_exhausted")
        self.attack.assert_not_called()

    def test_two_targets_prioritize_nearest_then_reassess(self):
        ships = [self.ally,self.enemy,self.other]
        def advance(_):
            target = self.attack.call_args.args[1]
            ships[:] = [s for s in ships if s["id"] != target]
            return [{"event":"ship_destroyed","ship":target}]
        result = run_encounter(self.controller,lambda:ships,self.attack,advance,1,{2,3},4)
        self.assertEqual(result["status"],"complete")
        self.assertEqual([c.args for c in self.attack.call_args_list],[(1,3),(1,2)])

    def test_partial_success_is_not_complete(self):
        result = run_encounter(self.controller,lambda:[self.ally,self.enemy,self.other],
                               self.attack,lambda _:[{"event":"ship_destroyed","ship":3}],1,{2,3},2)
        self.assertEqual(result["status"],"budget_exhausted")
