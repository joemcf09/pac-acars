"""The shared browser format uses published clock snapshots and UTC date arithmetic."""
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

import schedule_calendar as cal


def epoch(value):
    return int(datetime.fromisoformat(value).timestamp())


def exercise():
    cases = []
    for instant, zone, utc, local in [
        ("2026-12-22T08:00:00+00:00", "America/New_York", "0800Z", "0300 EST"),
        ("2027-07-22T08:00:00+00:00", "America/New_York", "0800Z", "0400 EDT"),
        ("2026-12-22T02:00:00+00:00", "America/New_York", "0200Z", "2100 EST (−1)"),
        ("2026-12-23T04:30:00+00:00", "America/Anchorage", "0430Z (+1)", "1930 AKST"),
        ("2026-12-22T17:00:00+00:00", "Asia/Kathmandu", "1700Z", "2245 local"),
        ("2026-12-22T17:00:00+00:00", "Australia/Adelaide", "1700Z", "0330 ACDT (+1)"),
        ("2026-12-22T13:00:00+00:00", "Pacific/Auckland", "1300Z", "0200 NZDT (+1)"),
        ("2026-12-22T02:00:00+00:00", "Pacific/Honolulu", "0200Z", "1600 HST (−1)"),
        ("2026-12-22T08:00:00+00:00", None, "0800Z", "—"),
    ]:
        stamp=epoch(instant)
        saved = cal.local_label(stamp,zone)
        civil = [saved[:10], saved[11:16], saved.split()[-2]] if saved else None
        cases.append((stamp, saved, utc, local, zone, civil))
    command = """
const fs=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const scope=vm.createContext({S:{board:'all',me:{location:{icao:'KCVG'}}},setInterval:()=>{},window:{addEventListener:()=>{}},
  boardMatchTypes:()=>[],boardQualified:()=>false,boardAvailable:()=>false});
vm.runInContext(fs.readFileSync('static/app/00-aviation-time.js','utf8'),scope);
vm.runInContext(fs.readFileSync('static/app/02a-scheduled-network.js','utf8'),scope);
const aviation=vm.runInContext('aviation',scope);
for(const [stamp, local, expectedUtc, expectedLocal, zone, civil] of JSON.parse(process.argv[1])) {
  const reference=aviation.day(stamp)==='2027-07-22'?'2027-07-22':'2026-12-22';
  assert.equal(aviation.utc(stamp,reference),expectedUtc);
  assert.equal(aviation.local(local,reference),expectedLocal);
  const zoned=aviation.zoned(stamp, zone);
  if (civil) {
    const [day, time, offset]=civil;
    assert.equal(zoned.day, day);
    assert.equal(zoned.clock, time);
    assert.equal(zoned.offset, `UTC${offset.slice(0,3)}:${offset.slice(3)}`);
  } else {
    assert.equal(zoned,null);
  }
}
assert.equal(aviation.zoned(1,"Invalid/Airport"),null);
assert.equal(aviation.zoned(null,"Pacific/Honolulu"),null);
const clockHost={isConnected:true};
scope.esc=value=>String(value);
vm.runInContext(fs.readFileSync('static/app/09m-otto-summary.js','utf8'),scope);
vm.runInContext('ottoAirportTimes',scope)(clockHost,{
  origin:'ZZZZ',destination:'KSFO',out:1797926400,arrival:1797930000,
  zones:{KSFO:'America/Los_Angeles'},now:1797926400
});
assert.match(clockHost.innerHTML,/Local time unavailable/);
assert.match(clockHost.innerHTML,/0800Z/);
assert.equal(aviation.date('2026-12-22',true),'Tue, 22 Dec 2026');
assert.equal(aviation.shift('2026-12-31',1),'2027-01-01');
assert.equal(aviation.utc(null),'—');
assert.equal(aviation.block(420),'7h 00m');
assert.equal(aviation.block(undefined),'—');
const order=vm.runInContext('orderedFlights',scope);
const rows=[{id:'PAC103'},{id:'PAC23',soc:{dep:20,number:'PAC23'}},{id:'PAC9',soc:{dep:10,number:'PAC9'}},{id:'PAC2'}];
assert.deepEqual(Array.from(order(rows,'number'),r=>r.id),['PAC2','PAC9','PAC23','PAC103']);
assert.deepEqual(Array.from(order(rows,'earliest'),r=>r.id),['PAC9','PAC23','PAC103','PAC2']);
assert.deepEqual(Array.from(order(rows,'latest'),r=>r.id),['PAC23','PAC9','PAC103','PAC2']);
assert.deepEqual(Array.from(order(rows,'default'),r=>r.id),['PAC9','PAC23','PAC103','PAC2']);
"""
    node=shutil.which("node")
    assert node,"Node.js is required for testing shared browser formatters."
    subprocess.run([node,"-e",command,json.dumps(cases)],cwd=ROOT,check=True,
                   env={**os.environ,"TZ":"Pacific/Honolulu"})
    print("ok aviation formatting across UTC, DST, the date line, fractional offsets, missing times and mixed sorting")


if __name__ == "__main__":
    exercise()
