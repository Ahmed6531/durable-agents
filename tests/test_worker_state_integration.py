import unittest
from service.store import MemoryStore
from service.queue import LocalQueue
from service.worker import Worker
from service.recovery import RecoveryJob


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

    def test_send_failure_retry_is_dropped_and_recovery_resends(self):
        calls=[]
        worker=Worker(self.store,self.q,step=lambda t,i:(calls.append(i) or 'continue'))
        self.q.send({'taskId':'t1','iteration':0})
        handle,message=self.q.receive()[0]
        send=self.q.send
        def fail(message): raise RuntimeError('queue unavailable')
        self.q.send=fail
        worker.process(handle,message)
        self.q.send=send
        worker.process(handle,message)  # the retry is stale now: dropped, not re-sent
        self.assertEqual(calls,[0])
        self.assertEqual(self.q.stats()['ready']+self.q.stats()['inFlight'],0)
        # The lost next message is the recovery job's job (quiet period treated as over).
        RecoveryJob(self.store.state,self.q,'local',quiet_ms=0).scan_once()
        self.assertEqual(self.q.receive()[0][1]['iteration'],1)
        self.assertEqual(calls,[0])

    def test_stale_duplicate_is_dropped_without_new_message(self):
        worker=Worker(self.store,self.q,step=lambda t,i:'continue')
        self.process(worker)  # iteration 0 done, message for 1 queued
        h,m=self.q.receive()[0]
        self.q.delete(h)  # take the iteration-1 message out of the way
        self.process(worker,0)  # an old duplicate of iteration 0 arrives
        self.assertEqual(self.q.stats()['ready']+self.q.stats()['inFlight'],0)
        self.assertEqual(self.store.get_task('t1')['iteration'],1)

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
            session.checkpoint(iteration+1,[{'answer':'done'}],{'workerOutcome':'final'})
            return 'final'
        worker=Worker(self.store,self.q,session_step=step)
        self.process(worker)
        self.process(worker)
        self.assertEqual(calls,[0])

    def test_agent_checkpoint_history_is_not_overwritten(self):
        history=[{'thought':'agent result','action':None,'observation':None,'answer':'done'}]
        def step(task,iteration,session):
            session.checkpoint(iteration+1,history,{'workerOutcome':'final'})
            return 'final'
        self.process(Worker(self.store,self.q,session_step=step))
        cp=self.store.state.get_checkpoint('t1')
        self.assertEqual(cp.history,history)
        self.assertEqual(cp.version,2)
        self.assertEqual(self.store.get_task('t1')['status'],'DONE')

    def test_real_agent_loop_refund_preserves_history(self):
        import json
        from pathlib import Path
        from agent.loop import LocalToolClient, make_step
        ticket=json.loads((Path(__file__).parents[1]/'data/tickets-v0.jsonl').read_text().splitlines()[0])
        self.store,self.q=MemoryStore(),LocalQueue()
        self.store.create_task({'taskId':ticket['taskId'],'ticketText':ticket['ticketText']})
        worker=Worker(self.store,self.q,session_step=make_step(LocalToolClient(self.store.state)))
        self.q.send({'taskId':ticket['taskId'],'iteration':0})
        for _ in range(10):
            deliveries=self.q.receive()
            if not deliveries: break
            worker.process(*deliveries[0])
        task=self.store.get_task(ticket['taskId'])
        cp=self.store.state.get_checkpoint(ticket['taskId'])
        self.assertEqual(task['status'],'DONE')
        self.assertEqual(cp.history[-1]['answer'],ticket['expectedOutcome']['finalAction'])
        self.assertEqual([h['action']['tool'] for h in cp.history if h['action']],ticket['expectedTools'])
        rows=self.store.state.list_outbox()
        self.assertEqual(sum(r['tool']=='issue_refund' for r in rows),1)
        self.assertEqual(sum(r['tool']=='notify_customer' for r in rows),1)


if __name__ == '__main__': unittest.main()
