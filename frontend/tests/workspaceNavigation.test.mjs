import test from 'node:test';
import assert from 'node:assert/strict';
import {readWorkspaceLocation,workspaceUrl} from '../.test-build/workspaceNavigation.js';

const decision='a15bf8e4-7061-41da-9d14-93c5bf553908';
test('workspace links restore every case section and saved decision',()=>{
  for(const tab of ['summary','review','evidence','history','outcomes','audit']){
    assert.deepEqual(readWorkspaceLocation(workspaceUrl('case',decision,tab)),{view:'case',decision,tab});
  }
  for(const view of ['overview','history','queue','intake','sources','insights','ledger']){
    assert.equal(readWorkspaceLocation(workspaceUrl(view)).view,view);
  }
});
test('unrecognized locations and case links without a valid decision have safe destinations',()=>{
  assert.deepEqual(readWorkspaceLocation('?view=unknown&tab=unknown'),{view:'overview',tab:'summary',decision:''});
  for(const value of ['', '../other','123','<script>']){
    assert.deepEqual(readWorkspaceLocation(`?view=case&decision=${encodeURIComponent(value)}`),{view:'history',tab:'summary',decision:''});
  }
  assert.equal(readWorkspaceLocation(`?view=case&decision=${decision}&tab=unknown`).tab,'summary');
  assert.equal(readWorkspaceLocation(`?view=overview&decision=${decision}`).decision,'');
});
