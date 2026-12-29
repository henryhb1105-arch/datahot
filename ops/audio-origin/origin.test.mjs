import {test} from 'node:test'
import assert from 'node:assert/strict'
import {serve} from './index.mjs'
const name='abcdefabcdef-0123456789abcdef.mp3'
const key='audio/'+name
const url='https://datahot.xiahongbin.com/audio/2026/12/'+name
const meta={size:10,key,etag:'abc',httpEtag:'"abc"'}
const store={
  async head(k){return k===key?meta:null},
  async get(k,{range,onlyIf}={}){
    if(k==='publication/catalog.json')return {json:async()=>[{audio:'/'+key,sha256:'1'.repeat(64),bytes:10}]}
    assert.equal(onlyIf.etagMatches,meta.etag)
    return {body:range?'0123456789'.slice(range.offset,range.offset+range.length):'0123456789'}
  },
  async list({cursor}){return cursor?{objects:[meta]}:{objects:[{...meta,key:'audio/private'}],truncated:true,cursor:'2'}}
}
const pin={['audio/2026/12/'+name]:[10,'abc']}
const call=(headers={},method='GET',s=store,u=url,pins=pin)=>serve(
  new Request(u,{method,headers}),{RECORDINGS:s},r=>r.url.endsWith('/data/tts-mirrors.json')?
    Response.json(pins):new Response('Pages'))
test('versioned URLs play, seek, validate and reject bad ranges',async()=>{
  assert.equal(await (await call()).text(),'0123456789')
  const r=await call({Range:'bytes=3-6'})
  assert.equal(r.status,206)
  assert.equal(r.headers.get('Content-Range'),'bytes 3-6/10')
  assert.equal(await r.text(),'3456')
  assert.equal(await (await call({Range:'bytes=-2'})).text(),'89')
  assert.equal((await call({Range:'bytes=10-'})).status,416)
  assert.equal((await call({Range:'bytes=2-','If-Range':'old'})).status,200)
  assert.equal((await call({'If-None-Match':'"abc"'})).status,304)
  assert.equal((await call({},'HEAD')).body,null)
  assert.equal((await call({},'POST')).status,405)
})
test('new audio and R2 failure use Pages, other keys are not proxied',async()=>{
  for (const s of [{head:()=>null},{head(){throw Error()}},{...store,get:()=>null}]){
    assert.equal(await (await call({},'GET',s)).text(),'Pages')
  }
  assert.equal(await (await call({},'GET',store,url.replace(name,'other'))).text(),'Pages')
})
test('projection only includes objects also verified by the live catalog',async()=>{
 const response=await call({},'GET',store,'https://datahot.xiahongbin.com/audio/_mirrors.json')
 assert.deepEqual(Object.keys((await response.json()).files),[key])
})

test('unknown, damaged or replaced replicas cannot shadow a retained Pages original', async () => {
  for (const pins of [{}, {['audio/2026/12/'+name]:[7,'abc']}, {['audio/2026/12/'+name]:[10,'bad']}]){
    assert.equal(await (await call({Range:'bytes=2-'},'GET',store,url,pins)).text(),'Pages')
  }
  const legacy='https://datahot.xiahongbin.com/audio/2026/11/6a0f510f334c-ece08ca22211670f.mp3'
  const wrong={head:()=>({...meta,size:7}),get:()=>({body:'CORRUPT'})}
  assert.equal(await (await call({},'GET',wrong,legacy)).text(),'Pages')
})
