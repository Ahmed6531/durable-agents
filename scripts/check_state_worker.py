"""Opt-in API/worker test on existing AWS table; removes only its own task."""
import json
import boto3
from fastapi.testclient import TestClient
from service.app import create_app
from service.queue import LocalQueue
from service.store import StateStoreView
from state.dynamo_store import DynamoStore, _enc

def main():
    db=boto3.client('dynamodb',region_name='us-east-1')
    store=StateStoreView(DynamoStore(table_name='agent_state',client=db))
    queue=LocalQueue()
    app=create_app(store,queue,start_worker=False,step=lambda t,i:'final' if i==2 else 'continue')
    tid=None
    try:
        with TestClient(app) as api:
            assert api.get('/health').status_code==200
            before=api.get('/status').json()['counts']['DONE']
            result=api.post('/tasks',json={'ticketText':'Integration probe: simulated placeholder, no payment tool'})
            assert result.status_code==202
            tid=result.json()['taskId']
            for _ in range(3): app.state.worker.process(*queue.receive()[0])
            body=api.get('/tasks/'+tid).json()
            assert body['status']=='DONE' and body['iteration']==3
            assert api.get('/status').json()['counts']['DONE']==before+1
        other=boto3.client('dynamodb',region_name='us-east-1')
        item=other.get_item(TableName='agent_state',Key=_enc({'PK':'TASK#'+tid,'SK':'META'}),ConsistentRead=True)['Item']
        assert item['status']['S']=='DONE'
        cp=store.state.get_checkpoint(tid)
        assert cp.iteration==3 and len(cp.history)==3
        print(json.dumps({'taskId':tid,'status':body['status'],'iteration':body['iteration'],'version':body['version'],'independentClientVerified':True,'queue':'LocalQueue','step':'placeholder; no payment tools','region':'us-east-1'}))
    finally:
        if tid:
            for page in db.get_paginator('query').paginate(TableName='agent_state',KeyConditionExpression='PK = :pk',ExpressionAttributeValues=_enc({':pk':'TASK#'+tid}),ConsistentRead=True):
                for item in page.get('Items',[]): db.delete_item(TableName='agent_state',Key={k:item[k] for k in ('PK','SK')})
            print('Exact integration task records cleaned up')

if __name__=='__main__': main()
