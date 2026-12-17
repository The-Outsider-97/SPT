import { test } from 'node:test';
import assert from 'node:assert/strict';
import { assignSections, moveSection, orderedSections, sectionNeighbor } from '../dist/js/spt/src/client/section-plan.js';
import { formatCategories, formatTargets, planFormat } from '../dist/js/spt/src/client/format-attributes.js';
import { readWorkspace } from '../dist/js/spt/src/client/workspace.js';

const order = ['a', 'b', 'c', 'd', 'e'];
const sections = [{ id: 'one', name: 'One', slide_ids: ['b', 'd'] }, { id: 'two', name: 'Two', slide_ids: ['a'] }];
const update = (id, ids) => ({ op: 'update_section', section_id: id, updates: { slide_ids: ids } });
const object = (id, style = {}, props = {}) => ({ id, kind: 'shape', locked: false, style, ...props });

test('Section reassignment changes membership without touching the original records', () => {
  const old = structuredClone(sections);
  assert.deepEqual(assignSections(order, sections, ['d', 'c'], 'two'), [update('one', ['b']), update('two', ['a', 'c', 'd'])]);
  assert.deepEqual(sections, old);
});
test('Create or unassign section membership', () => {
  assert.deepEqual(assignSections(order, sections, ['d', 'c'], 'new', { id: 'new', name: ' Chapter ' }), [update('one', ['b']), { op: 'add_section', section_id: 'new', name: 'Chapter', slide_ids: ['c', 'd'] }]);
  assert.deepEqual(assignSections(order, sections, ['a'], null), [update('two', [])]);
  assert.deepEqual(assignSections(order, sections, ['a'], 'two'), []);
});
test('Reject missing and duplicate slides or section destinations', () => {
  for (const [ids, target, create] of [[[], 'one'], [['a', 'a'], 'one'], [['unknown'], 'one'], [['a'], 'missing'], [['a'], 'new', {id:'new',name:' '}], [['a'], 'one', {id:'one',name:'Collision'}]]) {
    assert.throws(() => assignSections(order, sections, ids, target, create));
  }
});
test('Section navigation preserves member and non-member ordering', () => {
  assert.deepEqual(orderedSections(order, sections).map(s => s.id), ['two','one']);
  assert.equal(sectionNeighbor(order, sections[0], -1), 'a');
  assert.equal(sectionNeighbor(order, sections[0], 1), 'e');
  assert.deepEqual(moveSection(order, sections[0], 'e', true), ['a','c','e','b','d']);
  assert.deepEqual(moveSection(order, sections[0], 'a', false), ['b','d','a','c','e']);
  assert.throws(() => moveSection(order, sections[0], 'd', false));
  assert.throws(() => moveSection(order, sections[0], 'missing', false));
});
test('Every nonempty proper subset of a five-slide deck reorders without loss or duplication', () => {
  for (let mask = 1; mask < 31; mask++) {
    const members = order.filter((_, i) => mask & (1 << i));
    const rest = order.filter(id => !members.includes(id));
    const section = {id:'test',name:'Test',slide_ids:members};
    for (const target of rest) for (const after of [false,true]) {
      const result = moveSection(order, section, target, after);
      assert.deepEqual([...result].sort(), [...order].sort());
      assert.deepEqual(result.filter(id => members.includes(id)), members);
      assert.deepEqual(result.filter(id => rest.includes(id)), rest);
      assert.equal(result.indexOf(members[0]), result.indexOf(target) + (after ? 1 : -members.length));
    }
  }
});
test('Format painter copies only requested style categories and preserves unrelated attributes', () => {
  const source = object('s', { fill: '#112233', fill_paint: {kind:'solid',color:'#112233'}, opacity: .7 });
  const target = object('t', {fill:'#abcdef', stroke:'#ffffff', opacity: .4, custom:'keep'}, { payload: { text:'do not copy' } });
  const old = structuredClone([source, target]);
  const [op] = planFormat(source, [target], ['paint']);
  assert.deepEqual(op, {op:'update_element',element_id:'t',updates:{style:{fill:'#112233',fill_paint:{kind:'solid',color:'#112233'},stroke:'#ffffff',opacity:.4,custom:'keep'}}});
  op.updates.style.fill_paint.color = '#000000';
  assert.deepEqual([source,target],old);
});
test('Missing authored overrides are removed; reset leaves unselected categories untouched', () => {
  const source = object('s', {fill:'#112233'});
  const target = object('t', {fill:'#112233',fill_paint:{kind:'solid'},stroke:'#ffffff'});
  assert.deepEqual(planFormat(source,[target],['paint'])[0].updates.style,{fill:'#112233',stroke:'#ffffff'});
  assert.deepEqual(planFormat(null,[target],['paint'])[0].updates.style,{stroke:'#ffffff'});
  assert.deepEqual(planFormat(source,[object('t',{fill:'#112233'})],['paint']),[]);
});
test('Incompatible, duplicate, hidden, locked and source targets are rejected before planning', () => {
  const source = object('s',{fill:'#112233'});
  const target = object('t');
  for (const items of [[],[target,target],[source],[target,object('u',{}, {locked:true})],[object('t',{}, {edit_hidden:true})],[object('t',{}, {visible:false})],[object('t',{}, {kind:'text'})]]) {
    assert.ok(formatTargets('shape',items,'s'));
    assert.throws(() => planFormat(source,items,['paint']));
  }
  assert.throws(() => planFormat(source,[target],['picture']));
  assert.throws(() => planFormat(source,[target],['paint','paint']));
  assert.throws(() => planFormat(source,[target],[]));
  assert.ok(formatCategories('image').includes('picture'));
});
test('Workspace preferences are validated and bounded, with safe independent defaults', () => {
  const clean = readWorkspace(null);
  assert.equal(clean.left.width,208);
  assert.equal(clean.right.width,288);
  assert.deepEqual(readWorkspace({left:{width:999,open:false},right:{width:1,open:'bad'},sections:{geometry:true,'bad key':true,notes:false,invalid:0}}),{left:{width:480,open:false},right:{width:180,open:true},sections:{geometry:true,notes:false}});
  assert.equal(readWorkspace({left:{width:Infinity}}).left.width,208);
  clean.left.width=1;
  assert.equal(readWorkspace(null).left.width,208);
});
