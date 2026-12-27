/* PAC presentation only. Application timestamps are Unix seconds and calendar dates are ISO dates. */
const aviation = (() => {
  const missing = "—";
  const months = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
  const weekdays = ["Sun","Mon","Tue","Wed","Thu","Fri","Sat"];
  const daySeconds = 86400;
  const clock = value => typeof value === "number" && Number.isFinite(value) ? new Date(value * 1000)
    : typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(value + "T00:00:00Z") : null;
  const valid = value => value && Number.isFinite(value.getTime());
  const day = value => {
    const instant = clock(value);
    return valid(instant) ? instant.toISOString().slice(0,10) : "";
  };
  const shift = (value, days) => {
    const instant = clock(value);
    return valid(instant) ? day(instant.getTime()/1000 + days*daySeconds) : "";
  };
  function date(value, weekday = false) {
    const instant = clock(value);
    if (!valid(instant)) return missing;
    return (weekday ? weekdays[instant.getUTCDay()] + ", " : "") +
      instant.getUTCDate() + " " + months[instant.getUTCMonth()] + " " + instant.getUTCFullYear();
  }
  function rollover(value, reference) {
    if (!value || !reference || value === reference) return "";
    const offset = (Date.parse(value) - Date.parse(reference)) / 86400000;
    if (!Number.isInteger(offset)) return "";
    return Math.abs(offset) === 1 ? (offset > 0 ? " (+1)" : " (−1)") : " (" + date(value) + ")";
  }
  function utc(value, reference) {
    const instant = clock(value);
    if (!valid(instant) || typeof value !== "number") return missing;
    return instant.toISOString().slice(11,16).replace(":","") + "Z" + rollover(day(value), reference);
  }
  function storedLocal(value) {
    const match = /^(\d{4}-\d{2}-\d{2})[ T](\d{2}):(\d{2})\s+(.*?)\s+[+-]\d{4}\s+\[([^\]]+)\]$/.exec(value || "");
    if (!match) return null;
    return {day:match[1], clock:match[2]+match[3], zone:/^[A-Za-z]{1,8}$/.test(match[4]) ? match[4] : "local", timezone:match[5]};
  }
  function local(value, reference) {
    const parts = storedLocal(value);
    return parts ? parts.clock + " " + parts.zone + rollover(parts.day, reference) : missing;
  }
  const zonedClocks = new Map();
  function zoned(value, timeZone) {
    const instant = clock(value);
    if (!timeZone || typeof value !== "number" || !valid(instant)) return null;
    try {
      if (!zonedClocks.has(timeZone)) {
        zonedClocks.set(timeZone, [
          new Intl.DateTimeFormat("en-US", {timeZone, year:"numeric", month:"2-digit", day:"2-digit",
            hour:"2-digit", minute:"2-digit", hourCycle:"h23", timeZoneName:"short"}),
          new Intl.DateTimeFormat("en-US", {timeZone, timeZoneName:"longOffset"})
        ]);
      }
      const [localClock, offsetClock] = zonedClocks.get(timeZone);
      const parts = Object.fromEntries(localClock.formatToParts(instant).map(({type,value}) => [type,value]));
      const offset = offsetClock.formatToParts(instant).find(part => part.type === "timeZoneName")?.value;
      return {day:`${parts.year}-${parts.month}-${parts.day}`, clock:`${parts.hour}:${parts.minute}`,
        zone:parts.timeZoneName, offset:offset === "GMT" ? "UTC+00:00" : offset?.replace("GMT","UTC")};
    } catch (error) {
      if (error instanceof RangeError) return null;
      throw error;
    }
  }
  function block(minutes) {
    if (minutes == null || !Number.isFinite(minutes) || minutes < 0) return missing;
    const rounded = Math.round(minutes);
    return Math.floor(rounded/60) + "h " + String(rounded%60).padStart(2,"0") + "m";
  }
  return {day, shift, date, utc, local, storedLocal, zoned, rollover, block,
    stamp:value => typeof value === "number" && valid(clock(value)) ? date(value) + " " + utc(value) : missing};
})();
