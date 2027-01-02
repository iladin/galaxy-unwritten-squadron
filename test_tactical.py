import unittest
from unittest.mock import Mock
import io, json, urllib.error
from unittest.mock import patch
from tactical import LocalTactics, OrderRejected, execute, validate

class TacticalTests(unittest.TestCase):
    def setUp(self):
        self.ally = {"id":1,"owner":"Player","class":"Lancer","name":"Wing"}
        self.enemy = {"id":2,"owner":"RedJackals","class":"Corsair","name":"Target"}
        self.decision = {"action":"attack","ship_id":1,"target_id":2}
        self.attack = Mock(return_value=True)

    def run_order(self, ships):
        return execute(self.decision,self.ally,self.enemy,lambda:ships,self.attack)

    def test_attack(self):
        self.assertTrue(self.run_order([self.ally,self.enemy]))
        self.attack.assert_called_once_with(1,2)

    def test_stale_target(self):
        with self.assertRaises(ValueError):
            self.run_order([self.ally])
        self.attack.assert_not_called()

    def test_changed_owner(self):
        with self.assertRaises(ValueError):
            self.run_order([self.ally,{**self.enemy,"owner":"Player"}])
        self.attack.assert_not_called()

    def test_observe(self):
        self.decision["action"]="observe"
        self.assertFalse(self.run_order([]))
        self.attack.assert_not_called()

    def test_rejected_order(self):
        self.attack.return_value="Not armed"
        with self.assertRaisesRegex(OrderRejected,"Not armed"):
            self.run_order([self.ally,self.enemy])

    def test_invalid_decisions(self):
        for patch in ({"ship_id":True},{"target_id":3},{"action":"lua"},{"extra":1}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate({**self.decision,**patch},1,[2])

    def choose(self, target_id, hostiles):
        brain = LocalTactics("test")
        answer = {"action":"attack","ship_id":1,"target_id":target_id}
        brain.opener = Mock()
        brain.opener.open.return_value = io.BytesIO(json.dumps({"choices":[{"finish_reason":"stop",
                                                    "message":{"content":json.dumps(answer)}}]}).encode())
        decision = brain.choose(self.ally,hostiles,2)
        return decision, json.loads(brain.opener.open.call_args.args[0].data)

    def test_model_picks_among_all_offered(self):
        decision, sent = self.choose(3,[self.enemy,{**self.enemy,"id":3}])
        self.assertEqual(decision["target_id"],3)
        self.assertEqual(sent["response_format"]["json_schema"]["schema"]["properties"]["target_id"]["enum"],[2,3])
        self.assertEqual(json.loads(sent["messages"][1]["content"])["current_target"],2)

    def ask(self, *answers):
        brain = LocalTactics("test")
        brain.opener = Mock()
        brain.opener.open.side_effect = answers
        with patch("tactical.time.sleep"):
            try:
                return brain.ask(Mock()), brain.opener.open.call_count
            except OSError as error:
                return error, brain.opener.open.call_count

    def test_stalled_model_is_asked_again(self):
        self.assertEqual(self.ask(TimeoutError(),io.BytesIO(b"{}")),({},2))
        self.assertEqual(self.ask(*[TimeoutError()]*3)[1],3)

    def test_wrong_key_is_not_retried(self):
        self.assertEqual(self.ask(urllib.error.HTTPError("x",401,"no",{},None))[1],1)

    def test_model_cannot_pick_outside_the_offer(self):
        with self.assertRaises(ValueError):
            self.choose(4,[self.enemy,{**self.enemy,"id":3}])

    def test_own_or_duplicate_ships_are_not_offered(self):
        for hostiles in ([],[self.ally],[self.enemy,self.enemy],[{**self.enemy,"owner":"Player"}]):
            with self.subTest(hostiles=hostiles), self.assertRaises(ValueError):
                self.choose(2,hostiles)

if __name__ == "__main__":
    unittest.main()
