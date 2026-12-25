import test from 'node:test';
import assert from 'node:assert/strict';
import {agenda,current,duties,local,rhythm,slotKey,slots,stateOf,until,when} from '../imagegen/static/publish-plan.mjs';

const at=text=>local(text),plan=(more={})=>({name:'К',channel:'',every:2,weekdays:[],first:'2026-12-20T18:00',since:'2026-12-01T00:00',marks:{},...more});
const keys=(...args)=>slots(...args).map(slotKey);
const upload=(text,more={})=>({video:text,title:text,at:at(text).toISOString(),public:true,short:false,...more});

test('dates of every rhythm',()=>{
  assert.deepEqual(keys(plan(),at('2026-12-01T00:00'),at('2026-12-24T18:00')),['2026-12-20T18:00','2026-12-22T18:00','2026-12-24T18:00']);
  assert.deepEqual(keys(plan({every:1}),at('2026-12-31T18:01'),at('2027-01-02T23:59')),['2027-01-01T18:00','2027-01-02T18:00']);
  assert.deepEqual(keys(plan({every:0,weekdays:[1,5]}),at('2026-12-21T00:00'),at('2026-12-31T00:00')),['2026-12-21T18:00','2026-12-25T18:00','2026-12-28T18:00']);
  assert.deepEqual(keys(plan({every:0}),at('2026-12-01T00:00'),at('2027-12-01T00:00')),[]);
  // The hour stays the same through the whole year, whatever the clock does.
  assert.ok(slots(plan({every:3}),at('2027-01-01T00:00'),at('2027-12-31T00:00')).every(item=>item.getHours()===18));
});
test('the nearest date, a missed one and marks',()=>{
  const now=at('2026-12-25T12:00'),base=plan({every:1,since:'2026-12-25T10:00'});
  assert.equal(slotKey(current(base,[],now).at),'2026-12-25T18:00');
  assert.equal(current(base,[],now).late,false);
  assert.equal(slotKey(current({...base,marks:{'2026-12-25T18:00':'done'}},[],now).at),'2026-12-26T18:00');
  assert.equal(current({...base,marks:{'2026-12-25T18:00':'ready'}},[],now).state,'ready');
  const evening=current(base,[],at('2026-12-25T19:00'));
  assert.deepEqual([slotKey(evening.at),evening.late],['2026-12-25T18:00',true]);
  assert.equal(slotKey(current({...base,marks:{'2026-12-25T18:00':'skip'}},[],at('2026-12-25T19:00')).at),'2026-12-26T18:00');
  assert.equal(current(plan({first:'2026-12-01T18:00',every:365}),[],now).late,false);            // an old miss is forgotten
});
test('YouTube closes the date itself',()=>{
  const now=at('2026-12-25T12:00'),state=(uploads,slot='2026-12-24T18:00',more)=>stateOf(plan(more),at(slot),uploads,now).state;
  assert.equal(state([upload('2026-12-24T18:01')]),'done');
  assert.equal(state([upload('2026-12-25T09:00')]),'done');                                          // late, still this one
  assert.equal(state([upload('2026-12-22T18:00')]),'open');
  assert.equal(state([upload('2026-12-26T18:00',{public:false})],'2026-12-26T18:00'),'waiting');
  assert.equal(state([upload('2026-12-24T18:00',{public:false})]),'done');                           // its hour has come since the last look
  assert.equal(state([upload('2026-12-24T18:00',{short:true}),upload('2026-12-10T18:00')]),'open');  // a Short does not stand for a video
  assert.equal(state([upload('2026-12-24T18:00',{short:true})]),'done');                             // on a channel of Shorts it does
  assert.equal(state([upload('2026-12-25T02:00')],'2026-12-25T18:00',{every:1}),'open');
  assert.equal(state([upload('2026-12-25T02:00')],'2026-12-24T18:00',{every:1}),'done');
});
test('words',()=>{
  const now=at('2026-12-25T12:00');
  assert.deepEqual(['2026-12-25T12:25','2026-12-25T15:20','2026-12-26T11:00','2026-12-26T18:00','2026-12-27T18:00','2026-12-30T18:00','2026-12-25T10:00'].map(text=>until(at(text),now)),
    ['через 25 мин','через 3 ч 20 мин','через 23 ч','через 1 день','через 2 дня','через 5 дней','опоздание 2 ч']);
  assert.equal(when(at('2026-12-25T18:00'),now),'Сегодня в 18:00');assert.equal(when(at('2026-12-26T09:05'),now),'Завтра в 09:05');
  assert.deepEqual([1,2,3,5,21,22].map(every=>rhythm({every})),['каждый день','через день','через два дня','каждые 5 дней','каждый 21 день','каждые 22 дня']);
  assert.equal(rhythm({every:0,weekdays:[1,3,5]}),'пн, ср, пт');
});
test('the whole list',()=>{
  const now=at('2026-12-25T19:00'),plans=[plan({name:'Завтра',first:'2026-12-26T18:00'}),plan({name:'Пропущен',first:'2026-12-25T18:00'}),
    plan({name:'Вышел',channel:'UC1',first:'2026-12-25T18:00'}),plan({name:'Вечером',first:'2026-12-25T21:00'}),plan({name:'Ждёт',channel:'UC2',first:'2026-12-25T22:00'})];
  const uploads={UC1:[upload('2026-12-25T18:00')],UC2:[upload('2026-12-25T22:00',{public:false})]},all=agenda(plans,uploads,now);
  assert.deepEqual(all.list.map(item=>item.plan.name),['Пропущен','Вечером','Ждёт','Завтра','Вышел']);
  assert.deepEqual([all.late,all.today,all.out,all.empty],[1,4,1,2]);
  assert.equal(duties(plans,uploads,now),2);
});
