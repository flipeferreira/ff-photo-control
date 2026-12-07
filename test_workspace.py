import unittest
from ff_workspace import parallel_results

class WorkspaceTests(unittest.TestCase):
    def test_order_and_empty(self):
        self.assertEqual(list(parallel_results(list(range(100)),lambda i:i*i,4)),[i*i for i in range(100)])
        self.assertEqual(list(parallel_results([],lambda i:i,4)),[])
    def test_serial(self):
        self.assertEqual(list(parallel_results([1,2,3],lambda x:x+1,1)),[2,3,4])
