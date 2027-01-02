import unittest
from unittest.mock import Mock
from autonomy import run_encounter

class AutonomyTests(unittest.TestCase):
    def setUp(self):
        self.ally = {"id":1,"owner":"Player","hull":100}
        self.enemy = {"id":2,"owner":"RedJackals","hull":100,"distance":2}
        self.other = {"id":3,"owner":"RedJackals","hull":100,"distance":1}
        self.controller = Mock()
        self.controller.choose.side_effect = lambda a,b,c: {"action":"attack","ship_id":a["id"],"target_id":b[0]["id"]}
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
        self.controller.choose.side_effect=lambda a,b,c: {"action":"observe","ship_id":1,"target_id":2}
        self.assertEqual(self.run_loop([self.ally,self.enemy],[{"event":"ship_destroyed","ship":2}])["status"],"clear")
        self.attack.assert_not_called()

    def test_two_targets_offered_nearest_first_then_reassessed(self):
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

    def pick(self, *targets):
        picks = iter(targets)
        self.controller.choose.side_effect = lambda a,b,c: {"action":"attack","ship_id":1,"target_id":next(picks)}

    def both(self, advance=lambda _:[], steps=4, **more):
        return run_encounter(self.controller,lambda:[self.ally,self.enemy,self.other],self.attack,advance,1,{2,3},steps,**more)

    def test_model_may_choose_the_farther_target(self):
        self.pick(2)
        self.both(steps=1)
        self.attack.assert_called_once_with(1,2)

    def test_unoffered_target_is_never_attacked(self):
        self.pick(99, 1)
        result = self.both(steps=2)
        self.attack.assert_not_called()
        self.assertTrue(all("skipped" in h for h in result["history"]))

    def test_same_target_is_ordered_once(self):
        def advance(_):
            self.ally["order"] = "Attack"
            return []
        self.pick(3,3,3)
        self.both(advance,3)
        self.attack.assert_called_once_with(1,3)

    def test_order_given_again_when_ship_stopped_attacking(self):
        self.ally["order"] = "Follow"
        self.pick(3,3)
        self.both(steps=2)
        self.assertEqual(self.attack.call_count,2)

    def test_model_is_asked_again_only_when_the_fight_changes(self):
        ships = [self.ally,self.enemy,self.other]
        self.ally["order"] = "Attack"
        self.pick(3,2)
        late = {"id":4,"owner":"RedJackals","hull":100,"distance":3}
        def advance(_):
            if advance.calls == 2:
                ships.append(late)
            advance.calls += 1
            return []
        advance.calls = 0
        run_encounter(self.controller,lambda:ships,self.attack,advance,1,{2,3,4},5)
        self.assertEqual(self.controller.choose.call_count,2)
        self.assertEqual([c.args for c in self.attack.call_args_list],[(1,3),(1,2)])

    def test_refused_order_keeps_reason_and_tries_again(self):
        self.attack.side_effect = ["Too many orders", True]
        gone = lambda _: [{"event":"ship_destroyed","ship":2}] if self.attack.call_count == 2 else []
        result = run_encounter(self.controller,lambda:[self.ally,self.enemy],self.attack,gone,1,{2},3)
        self.assertIn("Too many orders", result["history"][0]["refused"])
        self.assertEqual(result["status"],"complete")

    def test_gives_up_when_always_refused(self):
        self.attack.return_value = "Not armed"
        self.assertEqual(self.both(steps=12)["status"],"orders_refused")
        self.assertEqual(self.attack.call_count,3)

    def test_target_gone_while_model_thinks(self):
        reads = iter([[self.ally,self.enemy],[self.ally],[self.ally]])
        result = run_encounter(self.controller,lambda:next(reads),self.attack,lambda _:[],1,{2},1)
        self.assertEqual(result["history"][0]["skipped"],"Stale tactical target")
        self.attack.assert_not_called()

    def test_retreats_repairs_and_returns(self):
        hulls = iter([20,50,79,80])
        self.ally["hull"] = 34
        retreat = Mock(return_value=True)
        def advance(_):
            if self.attack.called:
                return [{"event":"ship_destroyed","ship":2}]
            self.ally["hull"] = next(hulls)
            return []
        result = run_encounter(self.controller,lambda:[self.ally,self.enemy],self.attack,advance,1,{2},8,retreat=retreat)
        retreat.assert_called_once_with(1)
        self.assertEqual(result["status"],"complete")
        self.assertEqual([h["step"] for h in result["history"] if h["decision"]],[4])

    def test_shield_gone_against_two_breaks_off_before_the_hull_goes(self):
        self.ally["shield"] = 0
        retreat = Mock(return_value=True)
        result = self.both(steps=1,retreat=retreat)
        retreat.assert_called_once_with(1)
        self.attack.assert_not_called()
        self.assertTrue(result["history"][0]["retreat"])

    def test_shield_gone_against_one_keeps_fighting(self):
        self.ally["shield"] = 0
        retreat = Mock(return_value=True)
        run_encounter(self.controller,lambda:[self.ally,self.enemy],self.attack,lambda _:[],1,{2},1,retreat=retreat)
        retreat.assert_not_called()
        self.attack.assert_called_once_with(1,2)

    def test_does_not_return_before_the_shield_holds(self):
        self.ally["shield"] = 5
        retreat = Mock(return_value=True)
        def advance(_):
            self.ally["shield"] += 15
            return []
        result = self.both(advance,4,retreat=retreat)
        self.assertEqual([h["step"] for h in result["history"] if h.get("resumed")],[3])

    def test_docked_ship_launches_to_recharge_once_it_is_quiet(self):
        self.ally.update(shield=0)
        ships = [self.ally,self.enemy,self.other]
        def dock(_):
            self.ally["docked_at"] = 3
            return True
        def undock(_):
            self.ally["docked_at"] = None
            return True
        launch = Mock(side_effect=undock)
        steps = []
        def advance(_):
            steps.append(launch.called)
            if len(steps) == 3:
                ships.remove(self.other)
            if not self.ally.get("docked_at"):
                self.ally["shield"] += 30
            return []
        result = run_encounter(self.controller,lambda:ships,self.attack,advance,1,{2,3},6,retreat=dock,launch=launch)
        launch.assert_called_once_with(1)
        self.assertEqual(steps[:4],[False,False,False,True])
        self.assertEqual([h["step"] for h in result["history"] if h.get("resumed")],[5])

    def test_refused_launch_is_bounded(self):
        self.ally.update(shield=0)
        def dock(_):
            self.ally["docked_at"] = 3
            return True
        ships = [self.ally,self.enemy,self.other]
        def advance(_):
            ships[:] = [self.ally,self.enemy]
            return []
        launch = Mock(return_value="Docking clamps")
        result = run_encounter(self.controller,lambda:ships,self.attack,advance,1,{2,3},12,retreat=dock,launch=launch)
        self.assertEqual((result["status"],launch.call_count),("orders_refused",3))

    def test_targets_lost_to_others_while_retreating_wait_for_repair(self):
        self.ally["hull"] = 20
        def advance(_):
            self.ally["hull"] += 30
            return [{"event":"ship_destroyed","ship":i} for i in (2,3)]
        result = self.both(advance,9,retreat=Mock(return_value=True))
        self.assertEqual((result["status"],len(result["history"])),("clear",3))
        self.assertTrue(result["history"][-1]["resumed"])

    def test_looks_more_often_when_outnumbered_or_under_fire(self):
        advance = Mock(return_value=[])
        alone = lambda: run_encounter(self.controller,lambda:[self.ally,self.enemy],self.attack,advance,1,{2},1)
        alone()
        self.ally["shield"] = 60
        alone()
        self.ally["shield"] = 100
        self.both(advance,1)
        self.assertEqual([c.args[0] for c in advance.call_args_list],[5,2,2])

    def test_refused_retreat_is_bounded_and_never_attacks(self):
        self.ally["hull"] = 10
        retreat = Mock(return_value="Docking refused")
        self.assertEqual(self.both(steps=12,retreat=retreat)["status"],"orders_refused")
        self.assertEqual(retreat.call_count,3)
        self.attack.assert_not_called()

    def test_bad_thresholds(self):
        with self.assertRaises(ValueError):
            self.both(retreat_below=90,resume_at=80)


if __name__ == "__main__":
    unittest.main()
