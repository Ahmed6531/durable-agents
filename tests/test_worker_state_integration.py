import unittest
from service.store import MemoryStore
from service.queue import LocalQueue
from service.worker import Worker


class WorkerIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.store, self.q = MemoryStore(), LocalQueue()
        self.store.create_task({'taskId':'t1','ticketText':'test'})

    def process(self, worker, iteration=0):
        self.q.send({'taskId':'t1','iteration':iteration})
        worker.process(*self.q.receive()[0])

    def test_final_is_checkpointed_before_done(self):
        self.process(Worker(self.store,self.q,step=lambda t,i:'final'))
        self.assertEqual(self.store.get_task('t1')['status'],'DONE')
        self.assertEqual(self.store.state.get_checkpoint('t1').iteration,1)

    def test_send_failure_retries_without_reexecuting_iteration(self):
        calls=[]
        worker=Worker(self.store,self.q,step=lambda t,i:(calls.append(i) or 'continue'))
        self.q.send({'taskId':'t1','iteration':0})
        handle,message=self.q.receive()[0]
        send=self.q.send
        def fail(message): raise RuntimeError('queue unavailable')
        self.q.send=fail
        worker.process(handle,message)
        self.q.send=send
        worker.process(handle,message)
        self.assertEqual(calls,[0])
        self.assertEqual(self.q.receive()[0][1]['iteration'],1)

    def test_crash_after_final_checkpoint_finishes_without_step(self):
        worker=Worker(self.store,self.q,step=lambda t,i:self.fail('step replayed'))
        with worker.worker_state.task('t1') as session:
            session.checkpoint(1,[],{'workerOutcome':'final'})
        self.process(worker)
        self.assertEqual(self.store.get_task('t1')['status'],'DONE')

    def test_live_lease_blocks_competitor_and_does_not_ack(self):
        worker=Worker(self.store,self.q,step=lambda t,i:self.fail('competitor ran'))
        with worker.worker_state.task('t1'):
            self.process(worker)
            self.assertEqual(self.q.stats()['inFlight'],1)

    def test_ahead_message_does_not_skip_checkpoint(self):
        self.process(Worker(self.store,self.q,step=lambda t,i:self.fail('future ran')),3)
        self.assertEqual(self.store.get_task('t1')['iteration'],0)
        self.assertEqual(self.q.stats()['inFlight'],1)

    def test_invalid_step_result_does_not_commit(self):
        self.process(Worker(self.store,self.q,step=lambda t,i:'wrong'))
        self.assertIsNone(self.store.state.get_checkpoint('t1'))

    def test_guarded_tool_and_duplicate_final_delivery(self):
        calls=[]
        def step(task,iteration,session):
            session.call_tool(calls.append,iteration)
            return 'final'
        worker=Worker(self.store,self.q,session_step=step)
        self.process(worker)
        self.process(worker)
        self.assertEqual(calls,[0])


if __name__ == '__main__': unittest.main()
