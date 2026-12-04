'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {SessionAgent} = require('../addons/playtime/plugin/public/agent.js');

function fixture() {
  let time=0, mono=0, fail=false;
  const requests=[];
  const agent=new SessionAgent({
    now:()=>time, mono:()=>mono, newSessionId:()=> 'session',
    rpc:async (_method,{raw})=>{
      const request=JSON.parse(raw); requests.push(request);
      if(fail)throw Error('offline');
      return {success:true};
    }
  });
  return {agent,requests,advance(ms){time+=ms;mono+=ms;},
    jumpWall(ms){time+=ms;},offline(value){fail=value;}};
}

test('outage retries identical sequence and stop at its observed time', async()=>{
  const f=fixture();
  await f.agent.start(123);
  f.advance(10000);f.offline(true);
  assert.equal(await f.agent.record(123,'pulse'),false);
  f.advance(5000);
  assert.equal(await f.agent.stop(123),false);
  f.advance(60000);f.offline(false);
  await f.agent.pulse();
  assert.deepEqual(f.requests.slice(1,4).map(r=>[r.kind,r.seq,r.elapsed]),
    [['pulse',1,10],['pulse',1,10],['pulse',1,10]]);
  assert.deepEqual([f.requests[4].kind,f.requests[4].seq,f.requests[4].elapsed],['stop',2,5]);
  assert.equal(f.agent.active.size,0);
});

test('suspend and long gaps never invent playing time', async()=>{
  const f=fixture();
  await f.agent.start(123);
  f.advance(10000);f.jumpWall(60000);
  await f.agent.pulse();
  f.advance(60000);
  await f.agent.pulse();
  assert.deepEqual(f.requests.slice(1).map(r=>r.elapsed),[0,0]);
});
