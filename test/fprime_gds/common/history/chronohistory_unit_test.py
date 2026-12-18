import os
import random
import sys
import time
import unittest

from fprime_gds.common.models.serialize.numerical_types import I32Type
from fprime_gds.common.models.serialize.time_type import TimeType
from fprime_gds.common.data_types.ch_data import ChData
from fprime_gds.common.history.chrono import ChronologicalHistory
from fprime_gds.common.templates.ch_template import ChTemplate
from fprime_gds.common.testing_fw import predicates

filename = os.path.dirname(__file__)
gdsName = os.path.join(filename, "../../../../src")
fprimeName = os.path.join(filename, "../../../../../Fw/Python/src")
sys.path.insert(0, gdsName)
sys.path.insert(0, fprimeName)


"""
These unit tests were quickly modified from the original tests on the predicate history.
They all run, but may not be written in an optimized way.
"""


class HistoryTestCases(unittest.TestCase):
    def setUp(self):
        self.cHistory = ChronologicalHistory()

    @staticmethod
    def get_range(length):
        temp1 = ChTemplate(1, "Test Channel 1", "Chrono_Hist_Tester", I32Type)
        chList = []
        ts0 = TimeType()
        for item in range(length):
            tsi = ts0 + time.time()
            chList.append(ChData(I32Type(item), tsi, temp1))
        return chList

    @staticmethod
    def assert_lists_equal(expected, actual):
        assert len(expected) == len(
            actual
        ), f"the given list should have had the length {len(expected)}, but instead had {len(actual)}"
        for i, item in enumerate(expected):
            assert (
                item is actual[i]
            ), f"the {i} element of the expected list should be {item}, but was {actual[i]}."

    def test_push_and_retrieve(self):
        self.assert_lists_equal([], self.cHistory.retrieve())
        tList = []
        for item in self.get_range(100):
            self.cHistory.data_callback(item)
            tList.append(item)
        self.assert_lists_equal(tList, self.cHistory.retrieve())

        self.cHistory.clear()
        rList = list(reversed(tList))
        for item in rList:
            self.cHistory.data_callback(item)
        self.assert_lists_equal(tList, self.cHistory.retrieve())

        self.cHistory.clear()
        self.assert_lists_equal([], self.cHistory.retrieve())

    def test_push_and_retrieve_at_index(self):
        tList = []
        for item in self.get_range(50):
            self.cHistory.data_callback(item)
            tList.append(item)
        for item in self.get_range(50):
            self.cHistory.data_callback(item)
            tList.append(item)
        self.assert_lists_equal(tList[10:], self.cHistory.retrieve(10))

        self.cHistory.clear()
        rList = list(reversed(tList))
        for item in rList:
            self.cHistory.data_callback(item)
        self.assert_lists_equal(tList[10:], self.cHistory.retrieve(10))

    def test_push_and_retrieve_from_predicate(self):
        tList = []
        for item in self.get_range(50):
            self.cHistory.data_callback(item)
            tList.append(item)
        for item in self.get_range(50):
            self.cHistory.data_callback(item)
            tList.append(item)
        start = predicates.equal_to(tList[45])
        self.assert_lists_equal(tList[45:], self.cHistory.retrieve(start))

    def test_push_and_clear(self):
        tList = []
        for item in self.get_range(200):
            self.cHistory.data_callback(item)
            tList.append(item)
        self.assert_lists_equal(tList, self.cHistory.retrieve())
        self.cHistory.clear()
        self.assert_lists_equal([], self.cHistory.retrieve())

    def test_push_and_clear_index(self):
        tList = []
        for item in self.get_range(200):
            self.cHistory.data_callback(item)
            tList.append(item)
        self.assert_lists_equal(tList, self.cHistory.retrieve())
        self.cHistory.clear(100)
        self.assert_lists_equal(tList[100:], self.cHistory.retrieve())

    def test_push_and_clear_predicate(self):
        tList = []
        for item in self.get_range(50):
            self.cHistory.data_callback(item)
            tList.append(item)
        for item in self.get_range(50):
            self.cHistory.data_callback(item)
            tList.append(item)
        self.assert_lists_equal(tList, self.cHistory.retrieve())
        start = predicates.equal_to(tList[45])
        self.cHistory.clear(start)
        self.assert_lists_equal(tList[45:], self.cHistory.retrieve())

    def test_history_size(self):
        assert self.cHistory.size() == 0, "starting history is empty"
        for item in self.get_range(50):
            self.cHistory.data_callback(item)
        assert self.cHistory.size() == 50, "starting history is empty"
        self.cHistory.clear(25)
        assert self.cHistory.size() == 25, "starting history is empty"

    def test_history_retrieve_new(self):
        tList = []
        for item in self.get_range(50):
            self.cHistory.data_callback(item)
            tList.append(item)

        self.assert_lists_equal(tList, self.cHistory.retrieve())
        tList.clear()

        for item in self.get_range(30):
            self.cHistory.data_callback(item)
            tList.append(item)

        self.assert_lists_equal(tList, self.cHistory.retrieve_new())
        tList.clear()

        for item in self.get_range(50):
            self.cHistory.data_callback(item)
            tList.append(item)

        self.assert_lists_equal(tList, self.cHistory.retrieve_new())
        self.assert_lists_equal([], self.cHistory.retrieve_new())

    def test_history_retrieve_new_repeat(self):
        tList = self.get_range(50)
        cHistory2 = ChronologicalHistory()
        for item in tList[1:]:
            self.cHistory.data_callback(item)
            cHistory2.data_callback(item)

        self.assert_lists_equal(tList[1:], self.cHistory.retrieve_new(True))
        self.assert_lists_equal(tList[1:], cHistory2.retrieve_new(False))

        self.cHistory.data_callback(tList[0])
        cHistory2.data_callback(tList[0])

        self.assert_lists_equal(tList, self.cHistory.retrieve_new(True))
        self.assert_lists_equal([tList[0]], cHistory2.retrieve_new(False))

    def test_history_retrieve_new_after_clear(self):
        tList = []
        for item in self.get_range(50):
            self.cHistory.data_callback(item)
            tList.append(item)

        self.assert_lists_equal(tList, self.cHistory.retrieve())
        tList.clear()

        for item in self.get_range(50):
            self.cHistory.data_callback(item)
            tList.append(item)

        self.cHistory.clear(75)

        self.assert_lists_equal(tList[25:], self.cHistory.retrieve_new())
        tList.clear()

    def test_history_iterable(self):
        for item in self.get_range(50):
            self.cHistory.data_callback(item)
        tList = list(self.cHistory)
        self.assert_lists_equal(tList, self.cHistory.retrieve_new())

    @staticmethod
    def get_timed(seconds, useconds=0, time_base=2):
        temp1 = ChTemplate(1, "Test Channel 1", "Chrono_Hist_Tester", I32Type)
        return ChData(I32Type(0), TimeType(time_base, 0, seconds, useconds), temp1)

    def test_out_of_order_insert_matches_stable_sort(self):
        """Arrivals in any order end up time ordered, equal times keeping arrival order"""
        rng = random.Random(4706)
        # Few distinct times, so many items tie; two time bases, so the base ordering is covered
        arrivals = [
            self.get_timed(rng.randrange(20), rng.randrange(3), rng.choice([1, 2]))
            for _ in range(500)
        ]
        indices = []
        for item in arrivals:
            self.cHistory.data_callback(item)
            indices.append(self.cHistory.retrieved_cursor)
            self.cHistory.retrieved_cursor = self.cHistory.size()
        expected = sorted(arrivals, key=lambda item: item.get_time())
        self.assert_lists_equal(expected, self.cHistory.retrieve())
        # The reported insertion index is where the item landed at the time of insertion
        replay = []
        for item, index in zip(arrivals, indices):
            replay.insert(index, item)
        self.assert_lists_equal(expected, replay)

    def test_out_of_order_insert_cost(self):
        """Inserting an item older than the whole history does not scan the whole history"""

        class CountingData:
            calls = 0

            def __init__(self, time_val):
                self.time_val = time_val

            def get_time(self):
                CountingData.calls += 1
                return self.time_val

        size = 4096
        for seconds in range(size):
            self.cHistory.data_callback(CountingData(TimeType(2, 0, seconds + 10, 0)))
        CountingData.calls = 0
        self.cHistory.data_callback(CountingData(TimeType(2, 0, 1, 0)))
        assert self.cHistory.retrieved_cursor == 0, "oldest item was not inserted first"
        # Two ordered lists are maintained; a binary search needs about log2(size) reads in each
        assert (
            CountingData.calls < 100
        ), f"inserting one old item read {CountingData.calls} timestamps of {size} items"

    def test_history_length(self):
        assert len(self.cHistory) == 0, "starting history is empty"
        for item in self.get_range(50):
            self.cHistory.data_callback(item)
        assert len(self.cHistory) == 50, "starting history is empty"
        self.cHistory.clear(25)
        assert len(self.cHistory) == 25, "starting history is empty"

    def test_history_filter(self):
        class is_even(predicates.predicate):
            def __call__(self, item):
                return item.get_val() % 2 == 0

            def __str__(self):
                return "Decides if a value is even"

        pred = is_even()
        self.cHistory = ChronologicalHistory(pred)
        for item in self.get_range(50):
            self.cHistory.data_callback(item)

        assert len(self.cHistory) == 25

        correct_error = False
        try:
            ChronologicalHistory("Not a predicate")
        except TypeError:
            correct_error = True
        assert correct_error, "The History should have raised a TypeError"


if __name__ == "__main__":
    unittest.main()
