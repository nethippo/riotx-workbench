import unittest
from copy import deepcopy
from backend.comparison_results import from_logs, observe, verdict


def run(status='SUCCEEDED', code=0):
    return {'id':'r','snapshot':{'kind':'compare','options':{'quick':True}},'status':status,'exit_code':code}


def logs(*lines):
    return [{'origin':'riotx','message':s} for s in lines]


class ComparisonResultTests(unittest.TestCase):
    def test_same_requires_completed_positive_summary(self):
        self.assertEqual(from_logs(run(),logs('INFO done'))['status'],'UNDETERMINED')
        self.assertEqual(from_logs(run(),logs('Comparing 100% [==] 1/1 (0 / 0) ?/sOK 1'))['status'],'SAME')
        self.assertEqual(from_logs(run(),logs('Comparing 10% [==] 1/10 (0 / 0) ?/sOK 1'))['status'],'UNDETERMINED')
    def test_data_difference_is_not_runtime_error(self):
        for category in ['VALUE','TYPE','TTL','MISSING']:
            r=from_logs(run('FAILED',1),logs('Comparing 100% [==] 3/3 (0 / 0) ?/sOK 2'+category+' 1','Verification failed:',category+' 1'))
            self.assertEqual(r['status'],'DIFFERENT');self.assertEqual(r['different'],1)
    def test_same_exit_code_connection_error_and_no_evidence(self):
        self.assertEqual(from_logs(run('FAILED',1),logs('Unable to connect to example'))['status'],'ERROR')
        self.assertEqual(from_logs(run('FAILED',1),[])['status'],'ERROR')
    def test_empty_scope_does_not_mean_equal(self):
        self.assertEqual(from_logs(run(),logs('Comparing  ? % [] 0/0 (0 / ?) ?/s'))['status'],'EMPTY')
    def test_partial_cancelled_and_unknown_preserve_incomplete(self):
        for status in ['CANCELLED','UNKNOWN']:
            self.assertEqual(from_logs(run(status,143),logs('Comparing 100% [==] 1/1 (0 / 0) ?/sVALUE 1'))['status'],'INCOMPLETE')
        self.assertEqual(from_logs(run('RUNNING',None),[])['status'],'PENDING')
    def test_terminal_difference_marker_works_without_progress(self):
        self.assertEqual(from_logs(run('FAILED',1),logs('Verification failed:','VALUE 2'))['status'],'DIFFERENT')
    def test_error_after_difference_is_not_complete_comparison(self):
        lines=logs('Comparing 100% [==] 1/1 (0 / 0) ?/sVALUE 1','Verification failed:','VALUE 1','Connection refused')
        self.assertEqual(from_logs(run('FAILED',1),lines)['status'],'ERROR')
    def test_summary_repeat_is_not_double_counted_and_history_unchanged(self):
        r=run();before=deepcopy(r);line='Comparing 100% [==] 1,001/1,001 (0 / 0) ?/sOK 1,001'
        result=from_logs(r,logs(line,line));self.assertEqual(result['matching'],1001);self.assertEqual(r,before)
    def test_owned_logs_and_unknown_counter_cannot_assert_same(self):
        line='Comparing 100% [==] 1/1 (0 / 0) ?/sOK 1'
        self.assertEqual(from_logs(run(),[{'origin':'workbench','message':line}])['status'],'UNDETERMINED')
        self.assertEqual(from_logs(run(),logs(line+'OTHER 1'))['status'],'UNDETERMINED')
    def test_legacy_derivation_does_not_persist(self):
        from backend import main as wb
        from unittest.mock import patch
        r=run();before=deepcopy(r)
        wb.comparison_cache.clear()
        class DB:
            def execute(self,*a):return [{'body':'{"origin":"riotx","message":"Comparing 100% [==] 1/1 (0 / 0) ?/sOK 1"}'}]
        with patch.object(wb,'db',DB()):public=wb.public_run(r)
        self.assertEqual(public['comparison_result']['status'],'SAME');self.assertEqual(r,before)

if __name__=='__main__':unittest.main()
