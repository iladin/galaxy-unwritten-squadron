import unittest
from unittest.mock import Mock
from tactical import execute, validate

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
        self.attack.return_value=False
        with self.assertRaises(RuntimeError):
            self.run_order([self.ally,self.enemy])

    def test_invalid_decisions(self):
        for patch in ({"ship_id":True},{"target_id":3},{"action":"lua"},{"extra":1}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate({**self.decision,**patch},1,2)

if __name__ == "__main__":
    unittest.main()
