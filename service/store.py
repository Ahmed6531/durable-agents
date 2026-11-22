"""API adapter for the durable StateStore."""
import os
from state import InMemoryStore, Checkpoint

def task_dict(t):
    if t is None: return None
    fields = dict(task_id='taskId', ticket_text='ticketText', status='status', owner_region='ownerRegion', iteration='iteration', version='version', lease_owner='leaseOwner', lease_expires_at='leaseExpiresAt', lease_epoch='leaseEpoch', created_at='createdAt', updated_at='updatedAt')
    return {label:getattr(t,name) for name,label in fields.items()}

class StateStoreView:
    def __init__(self,state): self.state=state
    def create_task(self,task):
        tid=task['taskId']
        self.state.create_task(tid,task.get('ticketText',''))
        version=0
        if task.get('iteration',0): version=self.state.save_checkpoint(Checkpoint(tid,task['iteration']),version)
        if task.get('status','NEW')!='NEW': self.state.set_status(tid,task['status'],version)
    def get_task(self,tid): return task_dict(self.state.get_task(tid))
    def count_by_status(self):
        counts=dict.fromkeys(('NEW','RUNNING','DONE','FAILED'),0)
        if isinstance(self.state,InMemoryStore):
            with self.state._lock: statuses=[t.status for t in self.state._tasks.values()]
        else:
            # Dashboard aggregation only; recovery uses the status index.
            statuses=[i['status'] for i in self.state._scan(FilterExpression='#kind = :task',ExpressionAttributeNames={'#kind':'type'},ExpressionAttributeValues={':task':{'S':'task'}})]
        for status in statuses: counts[status]+=1
        return counts

class MemoryStore(StateStoreView):
    def __init__(self): super().__init__(InMemoryStore())

def make_store():
    backend=os.environ.get('STATE_BACKEND','dynamo' if os.environ.get('REGION','local')!='local' else 'memory')
    if backend=='memory': return MemoryStore()
    if backend!='dynamo': raise ValueError('Unknown STATE_BACKEND')
    from state.dynamo_store import DynamoStore
    return StateStoreView(DynamoStore(table_name=os.environ.get('STATE_TABLE',os.environ.get('TABLE_NAME','agent_state')),region=os.environ.get('AWS_REGION',os.environ.get('REGION','us-east-1'))))
