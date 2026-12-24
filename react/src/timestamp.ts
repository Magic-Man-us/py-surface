import limits from "./generated/limits.json";

/** Python defines the shared calendar fields, optional separators and UTC offsets. */
const calendar = new RegExp(limits.calendar);

/** Use UTC for unzoned input, retaining all six Pydantic fractional digits for queries. */
export function timestamp(text: string, dateOnly = false) {
  const match = calendar.exec(text);
  if (!match) return null;
  const [
    ,
    year,
    ,
    month,
    day,
    hour,
    ,
    minute = "00",
    second = "00",
    fraction = "",
    zone = "Z",
  ] = match;
  if (year === "0000" || (dateOnly && hour)) return null;
  const date = `${year}-${month}-${day}`;
  const local = Date.parse(`${date}T${hour ?? "00"}:${minute}:${second}Z`);
  // Date.parse otherwise normalizes impossible dates such as February 30.
  if (
    !Number.isFinite(local) ||
    !new Date(local).toISOString().startsWith(date)
  )
    return null;
  const hours = Number(zone.slice(1, 3));
  const minutes = Number(zone.length > 3 ? zone.slice(-2) : "0");
  const offset = (zone.startsWith("-") ? -1 : 1) * (hours * 60 + minutes);
  const micros = Number(fraction.slice(0, 6).padEnd(6, "0"));
  const milliseconds = local - offset * 60_000 + Math.floor(micros / 1000);
  return {
    date,
    dateOnly: hour === undefined,
    milliseconds,
    remainder: micros % 1000,
  };
}

/** A native date input requires hyphens even for valid compact calendar dates. */
export function calendarInput(text: string) {
  return timestamp(text, true)?.date ?? text;
}
