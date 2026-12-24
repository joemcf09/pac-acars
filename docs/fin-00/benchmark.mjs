// FIN-00 synthetic benchmark. Never accepts or opens an existing database.
// Run with Node 24+: node docs/fin-00/benchmark.mjs
import { DatabaseSync } from 'node:sqlite';
import { mkdtempSync, rmSync, statSync, readdirSync, rmdirSync } from 'node:fs';
import { tmpdir, cpus } from 'node:os';
import { join, resolve, dirname, basename } from 'node:path';
import { performance } from 'node:perf_hooks';
const dir = mkdtempSync(join(tmpdir(),'pac-fin00-'));
const end = Date.UTC(2027,0,1)/1000, start = Date.UTC(2026,9,1)/1000;
const history = Date.UTC(2025,0,1)/1000;
const detail = JSON.stringify({economics:{costs:{fuel:4300,crew:2400,maintenance:1900,ownership:1400,landing_fees:500,navigation:600,handling:900}},track:'x'.repeat(3500)});
const sum = `SELECT COUNT(*) n,SUM(revenue) rev,SUM(cost) cost,SUM(COALESCE(profit,revenue-COALESCE(cost,0))) profit,SUM(block_min) minutes,SUM(payload_lbs) weight
FROM flight_operations WHERE filed_at>=? AND filed_at<? AND (source='system' OR (demo=0 AND review_status='Accepted' AND revenue IS NOT NULL))`;
const bounded = `WITH ops AS (
SELECT aircraft,dep,arr,revenue,cost,profit,block_min,detail,'human' source FROM pireps WHERE demo=0 AND review_status='Accepted' AND revenue IS NOT NULL AND filed_at>=? AND filed_at<?
UNION ALL SELECT aircraft,dep,arr,revenue,cost,-cost,block_min,detail,'system' FROM system_flights WHERE status='Completed' AND completed_at>=? AND completed_at<?)
SELECT aircraft,dep,arr,COUNT(*) n,SUM(revenue) rev,SUM(cost) cost,SUM(COALESCE(profit,revenue-COALESCE(cost,0))) profit,SUM(block_min) minutes,
SUM(CASE WHEN json_valid(detail) THEN CASE source WHEN 'human' THEN json_extract(detail,'$.economics.costs.fuel') ELSE json_extract(detail,'$.costs.fuel') END END) fuel
FROM ops GROUP BY aircraft,dep,arr`;
const direct = `WITH ops AS (
SELECT revenue,cost,profit,block_min,payload_lbs FROM pireps WHERE demo=0 AND review_status='Accepted' AND revenue IS NOT NULL AND filed_at>=? AND filed_at<?
UNION ALL SELECT revenue,cost,-cost,block_min,payload_lbs FROM system_flights WHERE status='Completed' AND completed_at>=? AND completed_at<?)
SELECT COUNT(*) n,SUM(revenue) rev,SUM(cost) cost,SUM(COALESCE(profit,revenue-COALESCE(cost,0))) profit,SUM(block_min) minutes,SUM(payload_lbs) weight FROM ops`;
const wallet = "SELECT kind,SUM(amount) amount FROM wallet WHERE time>=? AND time<? GROUP BY kind";
const ledger = "SELECT kind,SUM(amount) amount FROM company_ledger WHERE time>=? AND time<? GROUP BY kind";
const bounds = [start,end,start,end];
function measure(fn, repeats=5) {
 const times=[], cpu=[]; let count=0;
 for(let i=0;i<repeats;i++){const before=process.cpuUsage(), t=performance.now();count=fn();times.push(performance.now()-t);const u=process.cpuUsage(before);cpu.push((u.user+u.system)/1000);}
 const mid=a=>a.sort((x,y)=>x-y)[Math.floor(a.length/2)];
 return {median_ms:+mid(times).toFixed(2),max_ms:+Math.max(...times).toFixed(2),median_cpu_ms:+mid(cpu).toFixed(2),rows:count};
}
try {
 console.log(JSON.stringify({node:process.version,sqlite:new DatabaseSync(':memory:').prepare('select sqlite_version() v').get().v,platform:process.platform,cpu:cpus()[0].model,logical:cpus().length}));
 for(const n of [5000,25000,100000]){
  const path=join(dir,'synthetic-'+n+'.sqlite');const d=new DatabaseSync(path);
  d.exec(`CREATE TABLE pireps(id INTEGER PRIMARY KEY,filed_at REAL,demo INTEGER,review_status TEXT,revenue REAL,cost REAL,profit REAL,block_min REAL,payload_lbs REAL,aircraft TEXT,dep TEXT,arr TEXT,detail TEXT);
  CREATE INDEX idx_pireps_feed ON pireps(demo,review_status,filed_at);
  CREATE TABLE system_flights(id TEXT PRIMARY KEY,completed_at REAL,status TEXT,revenue REAL,cost REAL,block_min REAL,payload_lbs REAL,aircraft TEXT,dep TEXT,arr TEXT,detail TEXT);
  CREATE INDEX idx_system_flight_time ON system_flights(completed_at,id);
  CREATE TABLE wallet(id INTEGER PRIMARY KEY,time REAL,kind TEXT,amount REAL);
  CREATE TABLE company_ledger(id INTEGER PRIMARY KEY,time REAL,kind TEXT,amount REAL);
  CREATE VIEW flight_operations AS SELECT 'human' source,filed_at,demo,review_status,revenue,cost,profit,block_min,payload_lbs FROM pireps UNION ALL
  SELECT 'system',completed_at,0,NULL,revenue,cost,-cost,block_min,payload_lbs FROM system_flights WHERE status='Completed';`);
  const p=d.prepare('INSERT INTO pireps VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)'), f=d.prepare('INSERT INTO system_flights VALUES(?,?,?,?,?,?,?,?,?,?,?)'), w=d.prepare('INSERT INTO wallet VALUES(?,?,?,?)'), l=d.prepare('INSERT INTO company_ledger VALUES(?,?,?,?)');
  d.exec('BEGIN');
  for(let i=0;i<n;i++){
    const t=history+(end-history)*i/n, ac='AC'+i%8, dep='AP'+i%61, arr='AP'+(i*7+1)%61;
    p.run(i,t,+(i%53===0),i%17===0?'Pending':'Accepted',22000,12000,10000,240,42000,ac,dep,arr,detail);
    w.run(i,t,'profit_share',500);
    if(i%5===0)w.run(n+i,t,'base_pay',120);
    if(i%25===0)f.run('F'+i,t,'Completed',0,8000,160,0,ac,dep,arr,'{"costs":{"fuel":4000}}');
    if(i%50===0)l.run(i,t,'lease',-10000);
  }
  d.exec('COMMIT; ANALYZE;');
  const results = {n,db_mib:+(statSync(path).size/1048576).toFixed(1)};
  results.view=measure(()=>d.prepare(sum).all(start,end).length);
  results.overview=measure(()=>{d.exec('BEGIN');try{return d.prepare(direct).all(...bounds).length+d.prepare(wallet).all(start,end).length+d.prepare(ledger).all(start,end).length;}finally{d.exec('COMMIT');}});
  const check1=d.prepare(sum).get(start,end), check2=d.prepare(direct).get(...bounds);
  if(JSON.stringify(check1)!==JSON.stringify(check2))throw Error('scope mismatch');
  results.detail=measure(()=>d.prepare(bounded).all(...bounds).length);
  results.eight_quarters_detail=measure(()=>d.prepare(bounded).all(history,end,history,end).length,3);
  results.plan=d.prepare('EXPLAIN QUERY PLAN '+bounded).all(...bounds).map(r=>r.detail);
  results.wallet_plan=d.prepare('EXPLAIN QUERY PLAN '+wallet).all(start,end).map(r=>r.detail);
  if(n===100000){
   // Isolate index benefit without modifying any application schema.
   const q=()=>d.prepare(wallet).all(start,end).length;
   results.wallet_no_index=measure(q);d.exec('CREATE INDEX idx_demo_wallet_time ON wallet(time,kind,amount)');
   results.wallet_covering_index=measure(q);results.indexed_db_mib=+(statSync(path).size/1048576).toFixed(1);
   // Explicit overlapping snapshot and short writer, not a throughput or latency load test.
   const modes={};
   for(const mode of ['DELETE','WAL']){
    d.exec('PRAGMA journal_mode='+mode);const writer=new DatabaseSync(path);writer.exec('PRAGMA busy_timeout=50');
    d.exec('BEGIN');d.prepare(direct).get(...bounds);
    const t=performance.now();let outcome;
    try{writer.prepare('INSERT INTO company_ledger(time,kind,amount) VALUES(?,?,?)').run(end-1,'other',1);outcome='committed';}
    catch(e){outcome=e.message;}
    modes[mode]={outcome,ms:+(performance.now()-t).toFixed(2)};d.exec('COMMIT');writer.close();
   }
   results.reader_writer=modes;
  }
  results.process_rss_mib=+(process.memoryUsage.rss()/1048576).toFixed(1);results.process_max_rss_mib=+(process.resourceUsage().maxRSS/1024).toFixed(1);
  console.log(JSON.stringify(results));d.close();
 }
}finally{
 // Only delete the fixture files created inside the verified temporary directory.
 const absolute=resolve(dir);
 if(dirname(absolute)!==resolve(tmpdir()) || !basename(absolute).startsWith('pac-fin00-')) throw Error('Unexpected benchmark directory; refusing cleanup');
 for(const entry of readdirSync(absolute,{withFileTypes:true})){
  if(!entry.isFile() || !/^synthetic-\d+\.sqlite(?:-wal|-shm|-journal)?$/.test(entry.name)) throw Error('Unexpected fixture entry; refusing cleanup');
  rmSync(join(absolute,entry.name));
 }
 rmdirSync(absolute);
}
