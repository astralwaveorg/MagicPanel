import test from 'node:test'
import assert from 'node:assert/strict'
import {shifted} from '../src/reorder.ts'
test('nonadjacent selections move together without losing hidden entries or moving the catch-all',()=>{
 const ids=['a','b','c','d','e','f'],sel=['b','d'],fixed=['f']
 for(const [move,expected] of Object.entries({up:'badcef',down:'acbedf',top:'bdacef',bottom:'acebdf',before:'abdcef',after:'acbdef'})){
  assert.equal(shifted(ids,sel,fixed,move,'c').join(''),expected)
 }
 assert.deepEqual(shifted(ids,['b','f'],fixed,'after','b'),ids)
})
